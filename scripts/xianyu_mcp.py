# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27,<1", "mcp>=1.20,<2", "pillow>=11,<13"]
# ///
"""Run the local Xianyu MCP adapter with uv run --script."""

import asyncio
import os
import re
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field


class XianyuError(Exception):
    """An error that can be shown to the MCP caller."""


class XianyuAPI:
    def __init__(self, client, access_token="", refresh_token=""):
        self.client = client
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.refresh_lock = asyncio.Lock()
        self.write_lock = asyncio.Lock()

    async def _refresh(self, expired_token):
        async with self.refresh_lock:
            if self.access_token and self.access_token != expired_token:
                return
            if not self.refresh_token:
                raise XianyuError("访问令牌不可用，请更新 XIANYU_ACCESS_TOKEN 或配置 XIANYU_REFRESH_TOKEN。")
            response = await self._send("POST", "/auth/refresh", self.refresh_token)
            data = self._body(response)
            if response.is_error or not isinstance(data, dict) or not data.get("token"):
                raise XianyuError("刷新令牌不可用，请重新登录站点并更新 XIANYU_REFRESH_TOKEN。")
            self.access_token = data["token"]
            self.refresh_token = data.get("refresh_token") or self.refresh_token

    async def _send(self, method, path, token, **options):
        try:
            return await self.client.request(
                method, f"/api/v1{path}", headers={"Authorization": f"Bearer {token}"}, **options
            )
        except httpx.RequestError as exc:
            if method == "GET" or path == "/auth/refresh":
                raise XianyuError("连接闲鱼站点失败，请检查站点地址和网络连接。") from exc
            raise XianyuError("写入响应未返回，结果待核对。先查询对应记录再决定是否重试。") from exc

    @staticmethod
    def _body(response):
        try:
            return response.json()
        except ValueError:
            raise XianyuError(f"闲鱼站点返回了非 JSON 响应（HTTP {response.status_code}）。") from None

    @staticmethod
    def _decode(response, data, *, unwrap=True):
        if response.is_error or isinstance(data, dict) and data.get("success") is False:
            detail = (data.get("detail") or data.get("message")) if isinstance(data, dict) else None
            if isinstance(detail, list):
                detail = "；".join(
                    f"{'.'.join(map(str, error.get('loc', [])))} {error.get('msg', '')}"
                    for error in detail if isinstance(error, dict)
                )
            raise XianyuError(str(detail) if isinstance(detail, str) and detail else f"请求失败（HTTP {response.status_code}）。")
        if unwrap and isinstance(data, dict) and data.get("success") is True and "data" in data:
            return data["data"]
        return data

    async def request(self, method, path, *, unwrap=True, **options):
        if not self.access_token:
            await self._refresh("")
        token = self.access_token
        response = await self._send(method, path, token, **options)
        if response.status_code == 401:
            data = None
        else:
            data = self._body(response)
        if response.status_code == 401 or (
            isinstance(data, dict) and data.get("success") is False and data.get("code") == 401
        ):
            await self._refresh(token)
            response = await self._send(method, path, self.access_token, **options)
            data = self._body(response)
        return self._decode(response, data, unwrap=unwrap)


api: XianyuAPI


@asynccontextmanager
async def lifespan(_server):
    global api
    url = httpx.URL(os.environ.get("XIANYU_BASE_URL", ""))
    local_http = url.scheme == "http" and url.host in {"localhost", "127.0.0.1", "::1"}
    if (
        not url.host or not (url.scheme == "https" or local_http)
        or url.userinfo or url.query or url.fragment or url.path not in {"", "/"}
    ):
        raise XianyuError("请设置 XIANYU_BASE_URL 为站点根地址，例如 https://your-node.example.ts.net。")
    async with httpx.AsyncClient(
        base_url=url, timeout=httpx.Timeout(20, connect=5), trust_env=False
    ) as client:
        api = XianyuAPI(
            client,
            os.environ.get("XIANYU_ACCESS_TOKEN", "").strip(),
            os.environ.get("XIANYU_REFRESH_TOKEN", "").strip(),
        )
        yield {}


mcp = FastMCP(
    "xianyu",
    instructions=(
        "先确认资源主题、价格和目标账号。网盘链接及提取码只用于 create_link_card。"
        "站点已配置 AI 铺货时，可调用 start_ai_material 后用 get_ai_material_task 取得素材 ID；"
        "也可拟定标题、描述和关键词后调用 create_listing_material，省略 image_files 会自动排版文字封面。"
        "用 get_material 核对素材。单品或批量发布先预览，明确要上架后再传 publish=true。"
        "批量发布返回 batch_id 后可用 get_publish_batch_status 继续查询。"
        "预绑卡券失败时使用 retry_publish_card_binding 和原发布日志 ID。"
        "商品列表未出现时用 sync_listings 拉取指定账号，再用 item_id 绑定卡券、设置默认回复。"
        "写入结果不明时先查询确认，避免重复发布、创建卡券。"
    ),
    lifespan=lifespan,
)
READ = ToolAnnotations(readOnlyHint=True)
CREATE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False)
UPDATE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True)

AccountID = Annotated[str, Field(min_length=1, description="list_accounts 返回的闲鱼账号 ID")]
ItemID = Annotated[str, Field(min_length=1, max_length=64, description="商品 ID，保持为字符串")]
RecordID = Annotated[int, Field(gt=0)]
BatchID = Annotated[str, Field(min_length=1, max_length=64)]
CategoryID = Annotated[str, Field(min_length=1, max_length=64)]
Page = Annotated[int, Field(ge=1)]
PageSize = Annotated[int, Field(ge=1, le=50)]
Price = Annotated[float, Field(gt=0, allow_inf_nan=False, description="商品价格，单位为元")]
Title = Annotated[str, Field(min_length=1, max_length=200)]
Description = Annotated[str, Field(min_length=1, max_length=1500)]
Keywords = Annotated[list[Annotated[str, Field(min_length=1, max_length=30)]], Field(max_length=10)]
Quantity = Annotated[int, Field(ge=1, le=999999)]
Address = Annotated[str, Field(min_length=1, max_length=200)]

CARD_FIELDS = "name type enabled is_multi_spec use_no_logistics_form card_source".split()
ITEM_FIELDS = "item_id title item_price item_status_desc has_card is_multi_spec default_reply_enabled".split()
MATERIAL_FIELDS = "title price price_mode price_min price_max category delivery_card_id".split()
CARD_BIND_FIELDS = ("delivery_card_id", "card_bind_status", "card_bind_error")
PUBLISH_FIELDS = (
    "title description price original_price category images platform_category_id platform_category_name "
    "platform_channel_category_id platform_channel_category_name platform_leaf_id platform_tb_category_id "
    "platform_category_path platform_attributes category_source category_confidence videos quantity "
    "specifications sku_rows address address_expected_text shipping_method support_pickup postage brand condition"
).split()
CATEGORY_FIELDS = ["category", *(field for field in PUBLISH_FIELDS if field.startswith("platform_")),
                   "category_source", "category_confidence"]
MAX_IMAGE_BYTES = 5 * 1024 * 1024
COVER_TITLE_FILTER = re.compile(r"网盘|[《》]|K盘|B盘|视频|电影|4K|自动发货|发货", re.IGNORECASE)


def listing_text(value):
    text = value.strip()
    if not text or re.search(r"https?://", text, flags=re.IGNORECASE):
        raise XianyuError("素材文案应为非空文字。请把网盘链接和提取码放在发货卡券里。")
    return text


def read_listing_image(root, filename):
    if Path(filename).name != filename or filename in {"", ".", ".."} or ":" in filename or "\\" in filename:
        raise XianyuError("图片只需填写 XIANYU_IMAGE_DIR 下的文件名。")
    try:
        path = (root / filename).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise XianyuError("图片必须是指定图片目录中的普通文件。")
        with path.open("rb") as stream:
            data = stream.read(MAX_IMAGE_BYTES + 1)
    except OSError as exc:
        raise XianyuError(f"找不到或无法读取图片：{filename}") from exc
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise XianyuError("每张图片必须非空且不超过 5 MB。")
    suffix = path.suffix.lower()
    if suffix == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n"):
        media_type = "image/png"
    elif suffix in {".jpg", ".jpeg"} and data.startswith(b"\xff\xd8\xff"):
        media_type = "image/jpeg"
    elif suffix == ".webp" and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        media_type = "image/webp"
    else:
        raise XianyuError("只支持内容与扩展名匹配的 PNG、JPEG 或 WebP 图片。")
    return ("files", (filename, data, media_type))


def make_listing_cover(title):
    from PIL import Image, ImageDraw, ImageFont

    candidates = (
        os.environ.get("XIANYU_COVER_FONT"),
        str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc") if os.name == "nt" else None,
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    )
    font_path = next((path for path in candidates if path and Path(path).is_file()), None)
    if font_path is None:
        raise XianyuError("文字封面缺少中文字体。请配置 XIANYU_COVER_FONT 或传入封面文件。")

    title = " ".join(COVER_TITLE_FILTER.sub(" ", title).split()) or "学习资料"
    if len(title) > 60:
        title = title[:59] + "…"
    image = Image.new("RGB", (1080, 1080), "#E9F2EF")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((64, 64, 1016, 1016), radius=52, fill="#F9FCF8")
    draw.rounded_rectangle((126, 153, 330, 218), radius=32, fill="#D2EBDD")
    label_font = ImageFont.truetype(font_path, 32)
    draw.text((228, 185), "数字资料", anchor="mm", font=label_font, fill="#165741")
    draw.rounded_rectangle((790, 145, 942, 245), radius=18, fill="#90C6AF")
    draw.rounded_rectangle((790, 138, 865, 182), radius=12, fill="#90C6AF")
    draw.rounded_rectangle((790, 174, 942, 251), radius=16, fill="#25694F")

    for size in range(100, 43, -4):
        font = ImageFont.truetype(font_path, size)
        lines = [""]
        for character in title:
            if lines[-1] and draw.textlength(lines[-1] + character, font=font) > 824:
                lines.append("")
            lines[-1] += character
        if len(lines) <= 4:
            break
    draw.multiline_text(
        (128, 345), "\n".join(lines), font=font, fill="#183B31",
        spacing=20, stroke_width=1, stroke_fill="#183B31",
    )
    draw.line((127, 881, 946, 881), fill="#C0D8CB", width=3)
    draw.text((128, 911), "电子版资料·自整理", font=label_font, fill="#366752")
    encoded = BytesIO()
    image.save(encoded, format="JPEG", quality=90, optimize=True)
    return ("files", ("cover.jpg", encoded.getvalue(), "image/jpeg"))


def select_fields(data, fields):
    return {field: data[field] for field in fields if field in data}


def part(value):
    if value in {"", ".", ".."} or "/" in value or "\\" in value:
        raise XianyuError("该标识不能用于现有接口的路径参数。")
    return quote(value, safe="")


def item_path(account_id, item_id):
    return f"/items/{part(account_id)}/{part(item_id)}"


def page_result(data, fields, rows_key="list", id_key=None):
    return {
        **select_fields(data, ("page", "page_size", "total")),
        "items": [
            {**({id_key: row["id"]} if id_key else {}), **select_fields(row, fields)}
            for row in data[rows_key]
        ],
    }


@mcp.tool(annotations=READ)
async def list_accounts() -> dict[str, Any]:
    """列出当前登录用户可见的闲鱼账号。用返回的 account_id 确认发布及回复所属账号。"""
    accounts = await api.request("GET", "/cookies/options")
    return {"accounts": [
        {"account_id": account["id"], "remark": account.get("remark"), "enabled": account["enabled"]}
        for account in accounts
    ]}


@mcp.tool(annotations=READ)
async def list_listings(account_id: AccountID, query: str = "", page: Page = 1, page_size: PageSize = 20) -> dict[str, Any]:
    """按账号搜索已同步的商品。query 可用标题或商品 ID，结果包含可用于绑定卡券的 item_id。"""
    # 商品分页 API 的 data 是数组，分页字段在外层。
    result = await api.request("GET", "/items/paginated", unwrap=False, params={
        "cookie_id": account_id, "keyword": query, "page": page, "page_size": page_size,
    })
    return {"account_id": account_id, **page_result(result, ITEM_FIELDS, rows_key="data")}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
async def sync_listings(account_id: AccountID) -> dict[str, Any]:
    """从单个闲鱼账号拉取商品并同步到本地列表。返回拉取数和保存数。"""
    account_id = account_id.strip()
    if not account_id:
        raise XianyuError("请指定要同步的闲鱼账号。")
    data = await api.request(
        "POST", "/items/get-all-from-account", json={"cookie_id": account_id}, timeout=180,
    )
    return {
        "account_id": account_id,
        "status": "skipped" if data.get("skipped") else "synced",
        **select_fields(data, ("total_count", "saved_count", "total_pages", "message")),
    }


@mcp.tool(annotations=READ)
async def list_materials(query: str = "", page: Page = 1, page_size: PageSize = 20) -> dict[str, Any]:
    """按标题查找站点已有商品素材。返回的素材 id 可用于发布并复用图片、分类和地址。"""
    data = await api.request("GET", "/product-publish/materials", params={
        "title": query, "page": page, "page_size": page_size,
    })
    return page_result(data, MATERIAL_FIELDS, id_key="material_id")


@mcp.tool(annotations=READ)
async def get_material(material_id: RecordID) -> dict[str, Any]:
    """查询单条素材，包括完整描述、图片、价格、类目、库存数量及独立规格库存。"""
    material = await api.request("GET", f"/product-publish/materials/{material_id}")
    return {
        "material_id": material["id"],
        **select_fields(material, (*PUBLISH_FIELDS, "price_mode", "price_min", "price_max", "delivery_card_id")),
    }


@mcp.tool(annotations=READ)
async def list_ai_listing_configs(query: str = "", page: Page = 1, page_size: PageSize = 20) -> dict[str, Any]:
    """查找站点已有的 AI 铺货配置。用 config_id 生成素材；has_image_api_key 表示已设置图片模型密钥。"""
    data = await api.request("GET", "/ai-listing/configs", params={
        "name": query, "page": page, "page_size": page_size,
    })
    return page_result(
        data, ("name", "text_model", "image_enabled", "has_image_api_key", "image_model"), id_key="config_id"
    )


@mcp.tool(annotations=CREATE)
async def start_ai_material(
    config_id: RecordID,
    topic: Annotated[str, Field(min_length=1, max_length=200, description="资源名称及已知内容，排除网盘链接与提取码")],
    price: Annotated[Price, Field(le=999999)],
    keywords: Keywords | None = None,
    address: Address | None = None,
    quantity: Quantity = 1,
) -> dict[str, Any]:
    """用站点配置的文案和图片模型生成一条无需邮寄的素材。通过 get_ai_material_task 取得素材 ID。"""
    prompt = listing_text(topic)
    if keywords:
        prompt += "。相关搜索词：" + "、".join(listing_text(word) for word in keywords)
    if len(prompt) > 200:
        raise XianyuError("资源主题与关键词合计最多 200 个字，请精简。")
    defaults = {"shipping_method": "none", "quantity": quantity}
    if address:
        defaults["address"] = address
    result = await api.request("POST", "/ai-listing/tasks", json={
        "config_id": config_id, "keyword": prompt, "count": 1, "price_mode": "fixed", "price": price,
        "image_enabled": True, "material_defaults": defaults,
    })
    return {"status": "submitted", "task_id": result["task_id"]}


@mcp.tool(annotations=READ)
async def get_ai_material_task(task_id: Annotated[str, Field(min_length=1, max_length=64)]) -> dict[str, Any]:
    """查询 AI 素材生成状态。finished 为 true 且条目有 material_id 时，可用该 ID 预览发布。"""
    data = await api.request("GET", f"/ai-listing/tasks/{part(task_id)}")
    return {
        **select_fields(data, ("task_id", "status", "finished", "progress_percent", "error_message")),
        "items": [
            select_fields(row, ("status", "material_id", "title", "image_count", "error_message"))
            for row in data["items"]
        ],
    }


@mcp.tool(annotations=CREATE)
async def create_listing_material(
    title: Title,
    description: Description,
    price: Price,
    image_files: Annotated[list[str] | None, Field(
        min_length=1, max_length=9, description="XIANYU_IMAGE_DIR 下的图片文件名；留空自动生成文字封面"
    )] = None,
    keywords: Keywords | None = None,
    address: Address | None = None,
    quantity: Quantity = 1,
    cover_title: Annotated[str | None, Field(min_length=1, max_length=60)] = None,
    platform_category_id: CategoryID = "50023914",
    platform_channel_category_id: CategoryID = "202148156",
    category: Annotated[str, Field(min_length=1, max_length=100)] = "学习资料定制",
    delivery_card_id: RecordID | None = None,
) -> dict[str, Any]:
    """保存标题、描述、关键词和图片。类目默认学习资料定制，可指定其他适用的类目。"""
    title = listing_text(title)
    description = listing_text(description)
    if keywords:
        description += "\n相关关键词：" + "、".join(listing_text(word) for word in keywords)
    if len(description) > 1500:
        raise XianyuError("描述和关键词合计最多 1500 个字，请精简。")
    if image_files:
        configured_dir = os.environ.get("XIANYU_IMAGE_DIR")
        if not configured_dir or not Path(configured_dir).is_absolute():
            raise XianyuError("请把 XIANYU_IMAGE_DIR 设置为接收生成图片的专用目录的绝对路径。")
        try:
            root = Path(configured_dir).resolve(strict=True)
        except OSError as exc:
            raise XianyuError("配置的图片目录不存在或无法读取。") from exc
        files = [read_listing_image(root, filename) for filename in image_files]
    else:
        cover_text = listing_text(cover_title) if cover_title else title
        files = [await asyncio.to_thread(make_listing_cover, cover_text)]
    uploaded = await api.request("POST", "/product-publish/upload/images", files=files, timeout=60)
    if len(uploaded.get("urls", [])) != len(files):
        raise XianyuError("上传返回的图片数量不完整，请检查素材图片。")
    result = await api.request("POST", "/product-publish/materials", json={
        "title": title, "description": description, "price": price, "images": uploaded["urls"],
        "shipping_method": "none", "address": address, "quantity": quantity,
        "platform_category_id": platform_category_id,
        "platform_channel_category_id": platform_channel_category_id,
        "category": category,
        "delivery_card_id": delivery_card_id,
    })
    return {
        "status": "saved", "material_id": result["id"], "title": title, "image_count": len(files),
        "image_source": "uploaded" if image_files else "text_cover",
    }


@mcp.tool(annotations=READ)
async def list_publish_history(
    account_id: AccountID, page: Page = 1, page_size: Literal[10, 20, 50] = 20,
) -> dict[str, Any]:
    """查询账号的发布记录。发布响应中断时，用标题、状态和 item_id 核对结果。"""
    data = await api.request("GET", "/product-publish/logs", params={
        "account_id": account_id, "page": page, "page_size": page_size,
    })
    return page_result(
        data, ("title", "price", "status", "item_id", "item_url", "error_message", "created_at", "batch_id", "material_id", *CARD_BIND_FIELDS),
        id_key="log_id",
    )


async def batch_progress(batch_id):
    try:
        data = await api.request("GET", f"/product-publish/publish/batch/{part(batch_id)}/status")
    except XianyuError as exc:
        if str(exc) != "批量任务状态已失效，请到发布日志查看执行结果":
            raise
        return {"batch_id": batch_id, "status": "status_unavailable", "finished": None, "message": str(exc)}
    return {
        "batch_id": batch_id, "status": "finished" if data["finished"] else "running",
        **select_fields(data, ("finished", "total", "success", "failed", "publishing", "pending", "account_statuses")),
    }


async def batch_results(progress):
    page = 1
    expected = progress.get("total")
    rows = {}
    while True:
        data = await api.request("GET", "/product-publish/logs", params={"page": page, "page_size": 100})
        for row in data["list"]:
            if row["batch_id"] == progress["batch_id"]:
                rows[row["id"]] = row
        if (expected is not None and len(rows) >= expected) or page >= data["total_pages"]:
            break
        page += 1

    fields = ("account_id", "material_id", "item_id", "item_url", "status", "error_message", *CARD_BIND_FIELDS)
    results = [{"log_id": row["id"], **select_fields(row, fields)} for row in rows.values()]
    return {
        **progress,
        "results": [row for row in results if row["status"] == "success"],
        "failures": [row for row in results if row["status"] == "failed"],
        "pending_results": [row for row in results if row["status"] not in {"success", "failed"}],
        "missing_log_count": max(0, expected - len(rows)) if expected is not None else None,
    }


@mcp.tool(annotations=READ)
async def get_publish_batch_status(batch_id: BatchID) -> dict[str, Any]:
    """查询批量发布进度。结束后从发布日志返回每个账号和素材的商品 ID、链接与失败原因。"""
    progress = await batch_progress(batch_id)
    return progress if progress["finished"] is False else await batch_results(progress)


@mcp.tool(annotations=CREATE)
async def publish_batch(
    account_ids: Annotated[list[AccountID], Field(min_length=1)],
    material_ids: Annotated[list[RecordID], Field(min_length=1)],
    publish: Annotated[bool, Field(description="默认只预览。确认批量上架时传 true。")] = False,
    wait_seconds: Annotated[int, Field(ge=0, le=120, description="轮询时限；0 表示提交后立即返回。")] = 30,
) -> dict[str, Any]:
    """预览或提交按账号和素材组合批量上架。后续凭 batch_id 查询，避免重复提交。"""
    account_ids = [account_id.strip() for account_id in account_ids]
    if not all(account_ids) or len(set(account_ids)) != len(account_ids) or len(set(material_ids)) != len(material_ids):
        raise XianyuError("账号 ID 和素材 ID 须非空且不能重复。")
    accounts = await api.request("GET", "/cookies/options")
    if set(account_ids) - {account["id"] for account in accounts}:
        raise XianyuError("有账号不存在或无权访问，请核对 list_accounts 的结果。")
    identity = await api.request("GET", "/auth/verify")
    materials = []
    for material_id in material_ids:
        material = await api.request("GET", f"/product-publish/materials/{material_id}")
        if not identity.get("authenticated") or material["user_id"] != identity.get("user_id"):
            raise XianyuError(f"素材 {material_id} 不属于当前用户，无法参与批量发布。")
        if not material["images"]:
            raise XianyuError(f"素材 {material_id} 缺少图片。")
        materials.append({"material_id": material_id, **select_fields(material, MATERIAL_FIELDS)})
    total = len(account_ids) * len(material_ids)
    if not publish:
        return {"status": "preview", "account_ids": account_ids, "materials": materials, "total": total}

    submitted = await api.request(
        "POST", "/product-publish/publish/batch", json={"account_ids": account_ids, "material_ids": material_ids},
    )
    batch_id = submitted["batch_id"]
    progress = {"batch_id": batch_id, "status": "submitted", "finished": False, "total": submitted["total"]}
    if wait_seconds == 0:
        return progress
    try:
        async with asyncio.timeout(wait_seconds):
            while progress["finished"] is False:
                progress = await batch_progress(batch_id)
                if progress["finished"] is False:
                    await asyncio.sleep(2)
            return await batch_results(progress)
    except TimeoutError:
        return {**progress, "status": "check_batch_status", "message": "等待超时，请使用 batch_id 继续查询。"}
    except XianyuError as exc:
        return {**progress, "status": "check_batch_status", "message": str(exc)}


@mcp.tool(annotations=CREATE)
async def publish_listing(
    account_id: AccountID,
    material_id: RecordID,
    title: Title | None = None,
    description: Description | None = None,
    price: Price | None = None,
    publish: Annotated[bool, Field(description="默认只预览。明确要上架时传 true。")] = False,
    category_material_id: Annotated[int | None, Field(gt=0, description="可选，用于沿用同类已知素材的平台类目")] = None,
    address: Address | None = None,
) -> dict[str, Any]:
    """从现有素材预览或发布单个闲鱼商品，可改标题、描述、价格。成功后使用 item_id 配置发货。"""
    material = await api.request("GET", f"/product-publish/materials/{material_id}")
    if not material.get("images"):
        raise XianyuError("素材缺少图片，请换用带图片的素材。")
    if material.get("price_mode") == "random" and price is None:
        raise XianyuError("该素材采用随机价格，请传入本次要发布的明确价格。")
    if price is not None and material.get("sku_rows"):
        raise XianyuError("该素材有独立规格价格，请在网页上分别调整规格价。")
    payload = select_fields(material, PUBLISH_FIELDS)
    if category_material_id is not None:
        reference = await api.request("GET", f"/product-publish/materials/{category_material_id}")
        payload.update(select_fields(reference, CATEGORY_FIELDS))
    payload["account_id"] = account_id
    payload.update({
        key: value for key, value in {
            "title": title, "description": description, "price": price, "address": address,
        }.items() if value is not None
    })
    if not payload.get("price") or payload["price"] <= 0:
        raise XianyuError("请提供大于 0 元的商品价格。")
    if not publish:
        accounts = await api.request("GET", "/cookies/options")
        if not any(account["id"] == account_id for account in accounts):
            raise XianyuError("找不到指定账号，请先调用 list_accounts。")
        return {
            "status": "preview", "account_id": account_id, "material_id": material_id,
            **select_fields(payload, (
                "title", "description", "price", "quantity", "shipping_method", "platform_category_name", "address",
            )),
            "image_count": len(payload["images"]),
            "delivery_card_id": material.get("delivery_card_id"),
        }
    try:
        result = await api.request(
            "POST", "/product-publish/publish/single", json={**payload, "material_id": material_id}, timeout=180,
        )
    except XianyuError as exc:
        raise XianyuError(f"{exc} 请先核对发布记录和商品列表，再决定是否重新提交。") from exc
    return {
        "status": "published" if result.get("item_id") else "check_publish_history",
        "account_id": account_id, "material_id": material_id, **result,
    }


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
async def retry_publish_card_binding(log_id: RecordID) -> dict[str, Any]:
    """重试原发布记录的绑卡，沿用记录里的商品和卡券。"""
    return await api.request("POST", f"/product-publish/logs/{log_id}/retry-card-binding")


@mcp.tool(annotations=READ)
async def list_cards(query: str = "", page: Page = 1, page_size: PageSize = 20) -> dict[str, Any]:
    """按名称搜索当前可见的卡券。返回卡券 ID 和状态，不把卡券里的网盘链接作为查询结果返回。"""
    data = await api.request("GET", "/cards", params={
        "search": query, "page": page, "page_size": page_size, "lite": True, "type": "text",
    })
    return page_result(data, CARD_FIELDS, id_key="card_id")


@mcp.tool(annotations=CREATE)
async def create_link_card(
    name: Annotated[str, Field(min_length=1, max_length=120)],
    delivery_text: Annotated[str, Field(min_length=1, description="成交后发出的完整文字，包含网盘链接和提取码")],
    use_no_logistics_form: Annotated[bool, Field(description="启用站点现有的无需邮寄表单发货")] = False,
) -> dict[str, Any]:
    """创建启用的固定文字卡券。用返回的 card_id 绑定商品，创建时不会给买家发送消息。"""
    name = name.strip()
    if not name or not delivery_text.strip():
        raise XianyuError("请填写卡券名称和发货内容。")
    result = await api.request("POST", "/cards", json={
        "name": name, "type": "text", "text_content": delivery_text,
        "use_no_logistics_form": use_no_logistics_form,
    })
    return {"card_id": result["id"], "name": name, "enabled": True}


@mcp.tool(annotations=READ)
async def get_delivery_cards(account_id: AccountID, item_id: ItemID) -> dict[str, Any]:
    """查看商品当前关联的发货卡券，包括启用状态。需要指定账号和商品 ID。"""
    await api.request("GET", item_path(account_id, item_id))
    cards = await api.request("GET", f"/cards/item/{part(item_id)}")
    return {
        "item_id": item_id, "cards": [
            {"card_id": card["id"], **select_fields(card, CARD_FIELDS)} for card in cards
        ],
    }


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
async def bind_delivery_card(account_id: AccountID, item_id: ItemID, card_id: RecordID) -> dict[str, Any]:
    """给商品绑定一张已有的固定文字卡。已绑同一张时可重复调用。若存在其他卡券，先返回待处理信息。"""
    async with api.write_lock:
        state = await get_delivery_cards(account_id, item_id)
        identity = await api.request("GET", "/auth/verify")
        card = await api.request("GET", f"/cards/{card_id}")
        if not identity.get("authenticated") or card.get("user_id") != identity.get("user_id"):
            raise XianyuError("只能绑定当前站点用户自有的卡券。")
        if card["type"] != "text" or not card.get("enabled") or card.get("is_multi_spec") or not card.get("text_content"):
            raise XianyuError("请选择已启用、有内容的普通固定文字卡券。")
        linked = state["cards"]
        if any(row["card_id"] != card_id or row.get("card_source") not in {None, "own"} for row in linked):
            return {"status": "existing_cards", **state}
        if not linked:
            result = await api.request("POST", "/cards/batch-bind", json={
                "card_ids": [card_id], "item_ids": [item_id],
            })
            if result["fail_count"]:
                raise XianyuError("卡券绑定失败，请先核对商品现有的卡券关联。")
            state = await get_delivery_cards(account_id, item_id)
            if {(row["card_id"], row.get("card_source") or "own") for row in state["cards"]} != {(card_id, "own")}:
                return {"status": "check_binding", **state}
        return {"status": "bound", "item_id": item_id, "card_id": card_id}


def default_reply_path(account_id, item_id):
    return f"{item_path(account_id, item_id)}/default-reply" if item_id else f"/default-replies/{part(account_id)}"


@mcp.tool(annotations=READ)
async def get_reply_rules(account_id: AccountID, item_id: ItemID | None = None) -> dict[str, Any]:
    """查询默认回复和关键词规则。传 item_id 查询该商品设置，并列出同时适用的账号通用关键词。"""
    if item_id:
        await api.request("GET", item_path(account_id, item_id))
    default = await api.request("GET", default_reply_path(account_id, item_id))
    keywords = await api.request("GET", f"/keywords-with-item-id/{part(account_id)}")
    return {
        "account_id": account_id, "item_id": item_id,
        "default_reply": select_fields(default, ("enabled", "reply_type", "reply_content", "reply_once", "reply_image")),
        "keywords": [
            select_fields(rule, ("keyword", "reply", "type", "item_id"))
            for rule in keywords if not item_id or not rule.get("item_id") or rule["item_id"] == item_id
        ],
    }


@mcp.tool(annotations=UPDATE)
async def set_default_reply(
    account_id: AccountID,
    text: Annotated[str, Field(min_length=1, description="没有关键词命中时使用的文本")],
    item_id: ItemID | None = None,
    enabled: bool = True,
    reply_once: Annotated[bool | None, Field(description="留空沿用原有设置")] = None,
) -> dict[str, Any]:
    """设置账号通用或单商品默认文字回复。商品范围需传 item_id，现有图片附件会保留。"""
    path = default_reply_path(account_id, item_id)
    async with api.write_lock:
        if item_id:
            await api.request("GET", item_path(account_id, item_id))
        current = await api.request("GET", path)
        if current.get("reply_type") not in {None, "text"}:
            raise XianyuError("当前默认回复使用其他类型，请在网页上切换成文字类型后再修改。")
        payload = {
            "reply_type": "text", "reply_content": text, "enabled": enabled,
            "reply_image": current.get("reply_image") or "",
            "reply_once": bool(current.get("reply_once")) if reply_once is None else reply_once,
        }
        await api.request("PUT", path, json=payload)
    return {"status": "saved", "account_id": account_id, "item_id": item_id, **payload}


@mcp.tool(annotations=UPDATE)
async def set_keyword_reply(
    account_id: AccountID,
    keyword: Annotated[str, Field(min_length=1, max_length=120)],
    reply: Annotated[str, Field(min_length=1)],
    item_id: ItemID | None = None,
) -> dict[str, Any]:
    """更新指定范围内已有文字关键词；账号没有非图片关键词时可创建首条。留空 item_id 表示账号通用。"""
    keyword = keyword.strip()
    reply = reply.strip()
    if not keyword or not reply or len(keyword.splitlines()) != 1:
        raise XianyuError("请输入单行关键词和非空回复文字。")
    path = f"/keywords-with-item-id/{part(account_id)}"
    async with api.write_lock:
        if item_id:
            await api.request("GET", item_path(account_id, item_id))
        rules = await api.request("GET", path)
        matches = [
            rule for rule in rules
            if (rule.get("item_id") or None) == item_id
            and keyword.lower() in {line.strip().lower() for line in rule["keyword"].splitlines()}
        ]
        if len(matches) > 1 or matches and matches[0]["type"] != "text":
            raise XianyuError("目标词匹配到多条规则或非文字规则，请在网页确认后处理。")
        payload = {"keyword": keyword, "reply": reply, "item_id": item_id, "type": "text"}
        if matches:
            saved = matches[0]
            if len(saved["keyword"].splitlines()) > 1:
                raise XianyuError("目标词与其他词共用一条规则，请在网页中修改整组规则。")
            payload["keyword"] = saved["keyword"]
            await api.request("PUT", f"{path}/{part(saved['keyword'])}", json={
                **payload, "account_id": account_id,
            }, params={"old_item_id": item_id or ""})
        else:
            if any(rule["type"] != "image" for rule in rules):
                raise XianyuError("现有新增接口会重建账号的非图片规则。请在网页新增这一条，已有规则可通过 MCP 更新。")
            await api.request("POST", path, json={"keywords": [payload]})
    return {"status": "saved", "account_id": account_id, "item_id": item_id, "keyword": payload["keyword"]}


if __name__ == "__main__":
    mcp.run(transport="stdio")
