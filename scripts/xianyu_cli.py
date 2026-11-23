"""Noninteractive CLI for calling the same Xianyu tools over SSH."""

import argparse
import asyncio
import getpass
import json
import logging
import os
from pathlib import Path
import stat
import sys
import tempfile

from jsonschema import Draft202012Validator
from mcp.server.fastmcp.exceptions import ToolError

import xianyu_mcp as xianyu


def token_path():
    config_root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config_root / "xianyu-cli" / "refresh-token"


def load_token():
    if os.environ.get("XIANYU_ACCESS_TOKEN") or os.environ.get("XIANYU_REFRESH_TOKEN"):
        return
    path = token_path()
    if not path.exists():
        return
    if os.name == "posix":
        metadata = path.stat()
        if metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise xianyu.XianyuError("令牌文件需归当前用户所有，权限需为 600。请使用 xianyu auth 重新配置。")
    os.environ.setdefault("XIANYU_REFRESH_TOKEN", path.read_text(encoding="utf-8").strip())


def save_token(refresh_token):
    path = token_path()
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as handle:
        temp_path = Path(handle.name)
        try:
            handle.write(refresh_token + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            temp_path.unlink(missing_ok=True)
            raise
    try:
        if os.name == "posix":
            temp_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def read_arguments(raw):
    if raw is None and not sys.stdin.isatty():
        raw = sys.stdin.read()
    data = json.loads(raw or "{}")
    if not isinstance(data, dict):
        raise xianyu.XianyuError("工具参数必须是 JSON 对象。")
    return data


async def identify():
    identity = await xianyu.api.request("GET", "/auth/verify")
    if not identity.get("authenticated"):
        raise xianyu.XianyuError("站点登录未通过。请登录网页版后运行 xianyu auth。")
    return {"authenticated": True, **xianyu.select_fields(identity, ("username", "user_id", "is_admin"))}


async def authenticate():
    if not sys.stdin.isatty():
        raise xianyu.XianyuError("请用交互终端运行 xianyu auth。通过 SSH 时使用 ssh -t。")
    token = getpass.getpass("请输入闲鱼站点的 refresh_token（不回显）: ").strip()
    if not token:
        raise xianyu.XianyuError("请输入非空的 refresh_token。")
    async with xianyu.lifespan(xianyu.mcp):
        xianyu.api.access_token = ""
        xianyu.api.refresh_token = token
        identity = await identify()
        save_token(xianyu.api.refresh_token)
    return identity


async def run(options):
    if options.command == "auth":
        return await authenticate()
    if options.command == "whoami":
        load_token()
        async with xianyu.lifespan(xianyu.mcp):
            return await identify()

    tools = {tool.name: tool for tool in await xianyu.mcp.list_tools()}
    if options.command == "tools" and options.tool is None:
        return {"instructions": xianyu.mcp.instructions, "tools": [{
            "name": tool.name, "description": tool.description, "read_only": tool.annotations.readOnlyHint,
        } for tool in tools.values()]}
    if options.tool not in tools:
        raise xianyu.XianyuError("工具不存在。运行 xianyu tools 查看可用工具。")
    tool = tools[options.tool]
    if options.command == "tools":
        return tool.model_dump(mode="json", exclude_none=True)
    arguments = read_arguments(options.json)
    properties = tool.inputSchema.get("properties", {})
    if arguments.keys() - properties.keys():
        raise xianyu.XianyuError("参数包含未知字段。请用 xianyu tools 工具名 查看参数。")
    error = next(Draft202012Validator(tool.inputSchema).iter_errors(arguments), None)
    if error:
        if error.validator == "required":
            missing = [name for name in error.validator_value if name not in arguments]
            raise xianyu.XianyuError(f"缺少必填参数：{', '.join(missing)}。")
        raise xianyu.XianyuError(f"参数 {error.json_path} 不符合要求（{error.validator}）。")

    load_token()
    async with xianyu.lifespan(xianyu.mcp):
        _, structured = await xianyu.mcp.call_tool(tool.name, arguments)
        return structured


def main():
    parser = argparse.ArgumentParser(description="Manage Xianyu listings over SSH using JSON.")
    actions = parser.add_subparsers(dest="command", required=True)
    tools = actions.add_parser("tools", help="List tools or print the schema for one tool")
    tools.add_argument("tool", nargs="?")
    call = actions.add_parser("call", help="Call one tool; supply a JSON object on stdin or with --json")
    call.add_argument("tool")
    call.add_argument("--json")
    actions.add_parser("auth", help="Verify and save a refresh token from a private terminal prompt")
    actions.add_parser("whoami", help="Verify the current site login")
    options = parser.parse_args()

    os.environ.setdefault("XIANYU_BASE_URL", "http://127.0.0.1:9000")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        result = asyncio.run(run(options))
    except json.JSONDecodeError:
        print(json.dumps({"ok": False, "error": "参数不是有效的 JSON。"}, ensure_ascii=False))
        return 1
    except (xianyu.XianyuError, ToolError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    except (KeyboardInterrupt, EOFError):
        return 130

    print(json.dumps({"ok": True, "result": result}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
