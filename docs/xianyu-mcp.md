# 闲鱼自动回复 MCP

在运行 AI 客户端的电脑上启动 [MCP 脚本](../scripts/xianyu_mcp.py)。它使用站点已有的登录令牌和 HTTP 接口，适用于当前已部署的 `1f60e2f`。

## 可以交给 AI 的操作

| 任务 | MCP 工具 | 现有站点接口（统一前缀 `/api/v1`） |
| --- | --- | --- |
| 查账号 | `list_accounts` | `GET /cookies/options` |
| 找素材并核对描述、图片、类目和库存 | `list_materials`、`get_material` | `GET /product-publish/materials`、`GET /product-publish/materials/{material_id}` |
| 同步指定账号的商品，查询商品列表 | `sync_listings`、`list_listings` | `POST /items/get-all-from-account`、`GET /items/paginated` |
| 用站点 AI 生成文案、图片并保存素材 | `list_ai_listing_configs`、`start_ai_material`、`get_ai_material_task` | `GET /ai-listing/configs`、`POST /ai-listing/tasks`、`GET /ai-listing/tasks/{task_id}` |
| 保存 AI 拟定的文案和图片，或自动排版文字封面 | `create_listing_material` | `POST /product-publish/upload/images`、`POST /product-publish/materials` |
| 预览、发布单品、查发布记录 | `publish_listing`、`list_publish_history` | `GET /product-publish/materials/{material_id}`、`POST /product-publish/publish/single`、`GET /product-publish/logs` |
| 预览、提交批量发布、查批次结果 | `publish_batch`、`get_publish_batch_status` | `POST /product-publish/publish/batch`、`GET /product-publish/publish/batch/{batch_id}/status`、`GET /product-publish/logs` |
| 查找或创建网盘链接卡券 | `list_cards`、`create_link_card` | `GET /cards`、`POST /cards` |
| 查看或配置商品发货卡券 | `get_delivery_cards`、`bind_delivery_card` | `GET /items/{account_id}/{item_id}`、`GET /cards/item/{item_id}`、`GET /cards/{card_id}`、`POST /cards/batch-bind` |
| 查看回复、设置默认回复 | `get_reply_rules`、`set_default_reply` | `GET/PUT /default-replies/{account_id}`、`GET/PUT /items/{account_id}/{item_id}/default-reply` |
| 设置文字关键词回复 | `set_keyword_reply` | `GET/POST /keywords-with-item-id/{account_id}`、`PUT /keywords-with-item-id/{account_id}/{keyword}` |

发布复用素材里的图片、类目、发货方式和地址，可传新的标题、描述和价格。如果平台要求类目或所在地，可以通过 `category_material_id` 沿用一条已知同类素材的类目，并传入 `address`。随机价格素材需明确传入本次价格，带独立规格价格的素材沿用原有规格价。

`create_listing_material` 默认使用「学习资料定制」，`platform_category_id` 为 `50023914`，`platform_channel_category_id` 为 `202148156`。需要其他类目时可显式传入这三个字段。自动文字封面的页脚为「电子版资料·自整理」。已有封面和内容清单图可以一起放入图片目录，再按展示顺序通过 `image_files` 传入。

卡券绑定调用站点现有的商品关联功能。商品成交后，平台消息、确认发货和发送时机由站点现有的自动发货配置控制。检测到其他已关联卡券时，工具会返回当前关联供核对。仅绑定相同卡券可重复调用。

关键词可按账号通用或指定商品设置。现有接口可以单条修改，也能在账号只有图片规则或尚无规则时创建首条文字规则。账号已有其他非图片规则时，新增接口会重建整批非图片规则，规则 ID 和接口未返回的设置可能丢失。这种情况下请先在网页新增，后续用 MCP 修改。避免同时从网页修改同一账号的关键词。

## 连接方法

1. 准备支持本地 stdio MCP 的 AI 客户端和 `uv`。
2. 在已登录的闲鱼站点打开浏览器开发者工具，在「应用」里的「本地存储」复制该站点的 `refresh_token`。保存到客户端的私密环境变量 `XIANYU_REFRESH_TOKEN`，或写到仓库外的私密文件。也可以提供短期的 `XIANYU_ACCESS_TOKEN`。令牌按站点的会话有效期过期，过期后重新登录站点获取。
3. 给 MCP 启动进程设置 `XIANYU_BASE_URL` 为站点 HTTPS 根地址。使用 `.ts.net` 域名时，运行 MCP 的电脑需连接同一个 Tailscale 网络。
4. 在客户端添加下面的本地服务器，替换为脚本的绝对路径。客户端不能单独设置私密变量时，在 `run` 后加入 `--env-file` 和仓库外私密文件的绝对路径。

```json
{
  "mcpServers": {
    "xianyu": {
      "command": "uv",
      "args": ["run", "--script", "E:/github/xianyuwo/scripts/xianyu_mcp.py"],
      "env": {
        "XIANYU_BASE_URL": "https://your-node.example.ts.net"
      }
    }
  }
}
```

启动后先让 AI 调用 `list_accounts` 和 `list_materials`，确认返回账号与素材。令牌只放在本地配置中。

## Muse App 通过 SSH

在闲鱼服务器上使用 `~/.local/bin/xianyu`。这条命令以 JSON 返回结果，退出码 `0` 表示调用成功。默认连接服务器本机的 `http://127.0.0.1:9000`。

第一次接入时，你在自己的 SSH 终端运行 `~/.local/bin/xianyu auth`，按提示粘贴已登录闲鱼网页本地存储里的 `refresh_token`。输入不回显，验证通过后保存到服务器当前用户的私密配置文件。令牌过期时重复此步骤。

Muse 通过现有 SSH 连接执行这些命令：

```bash
~/.local/bin/xianyu whoami
~/.local/bin/xianyu tools
~/.local/bin/xianyu tools create_listing_material
~/.local/bin/xianyu call list_accounts --json '{}'
~/.local/bin/xianyu call create_listing_material --json '{"title":"摄影入门资料","description":"含构图练习与案例，付款后在聊天窗口领取。","price":3.90,"keywords":["摄影入门","构图练习"]}'
~/.local/bin/xianyu call publish_listing --json '{"account_id":"<闲鱼账号ID>","material_id":123}'
```

示例由 Muse 拟定文案，服务器自动排版中文文字封面，素材生成可直接运行。也可以把 Muse 生成的图片传到服务器上的 `~/.local/share/xianyu-cli/images`，再给 `create_listing_material` 传入 `image_files` 文件名。素材 ID 以工具返回为准。发布调用省略 `publish` 时，只返回预览。确认上架后传 `"publish":true`。商品同步后，用 `item_id` 调用 `bind_delivery_card` 和 `set_default_reply`。给 `create_link_card` 的 JSON 从标准输入传入，避免把网盘链接或提取码放进进程参数和终端历史。

### 批量发布和同步

```bash
~/.local/bin/xianyu call get_material --json '{"material_id":123}'
~/.local/bin/xianyu call publish_batch --json '{"account_ids":["<闲鱼账号ID>"],"material_ids":[123]}'
~/.local/bin/xianyu call get_publish_batch_status --json '{"batch_id":"<批次ID>"}'
~/.local/bin/xianyu call sync_listings --json '{"account_id":"<闲鱼账号ID>"}'
```

批量发布也默认预览。确认发布范围后，传入 `"publish":true` 提交。每个账号会发布所指定的每条素材。默认最多轮询 30 秒，传入 `"wait_seconds":0` 可立即取得批次 ID。收到 `running` 或 `check_batch_status` 时，用原来的 `batch_id` 继续查询。完成后的 `results` 和 `failures` 来自匹配该批次的发布日志。如果 `missing_log_count` 大于零，可稍后重新查询批次状态。同步跳过时会返回 `skipped`，可以稍后再拉取该账号。

## 从网盘链接到上架

1. 把分享链接、提取码、资源名称或一句内容说明、售价及目标账号发给 AI。链接本身看不出内容时，AI 需要你提供资源主题。分享地址和提取码用于卡券。
2. AI 根据资源说明拟定标题、描述和搜索关键词，调用 `create_listing_material`，可自动排版中文文字封面，也可指定 AI 客户端生成的图片。上传图片时，把 `XIANYU_IMAGE_DIR` 设为专用图片目录的绝对路径，支持 PNG、JPEG、WebP，每张最多 5 MB。站点已有可用的文案和生图模型配置时，也可使用 `start_ai_material` 发起生成，再用 `get_ai_material_task` 查询并取得已保存的素材 ID。
3. AI 用素材 ID 和目标账号调用 `publish_listing`。先展示预览，确认后传 `publish=true` 上架。新建的虚拟资源素材默认采用「无需邮寄」。
4. 商品同步后，AI 用返回的商品 ID 关联保存了链接的卡券，将默认回复设在这件商品上。买家付款后由站点的自动发货配置决定发送时机。

这里的搜索关键词用于商品文案。关键词自动回复是单独的设置，使用 `set_keyword_reply`。

> 这是摄影入门教程，包含构图练习和案例。链接是我的网盘分享链接，提取码是 abcd。帮我拟定标题、描述和关键词，生成封面并存进素材库。售价 3.90 元，发到「网盘资料店」。先给我看预览，确认后上架并关联卡券。商品默认回复设为「付款后，下载链接会发到聊天窗口」。

发布响应中断时，让 AI 先通过 `list_publish_history` 或 `list_listings` 核对。商品已发布但尚未同步到商品列表时，等待站点同步，再用发布结果中的 `item_id` 绑定卡券。
