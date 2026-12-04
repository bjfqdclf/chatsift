"""把 ``sift mcp`` 注册进 Claude Code / Codex / OpenCode / Gemini CLI。

这里只负责「生成配置片段」；真正合并写入、备份与卸载在后续函数里，
与 ``hook_setup.py`` 保持同一套规则：保留第三方条目、写前备份到同目录
``.codex-backups/``（遵循 AGENTS.md，保留最近 20 份）。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

SERVER_NAME = "chatsift-wiki"
AGENTS = ("claude", "codex", "opencode", "gemini")
AGENT_LABELS = {
    "claude": "Claude Code",
    "codex": "Codex",
    "opencode": "OpenCode",
    "gemini": "Gemini CLI",
}

_PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_HTTP_URL = "http://127.0.0.1:8765/mcp"


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------


def config_path(agent: str) -> Path:
    """各 agent 的 MCP 配置落点。"""
    home = Path.home()
    if agent == "claude":
        return home / ".claude.json"
    if agent == "codex":
        return home / ".codex" / "config.toml"
    if agent == "opencode":
        return home / ".config" / "opencode" / "opencode.json"
    if agent == "gemini":
        return home / ".gemini" / "settings.json"
    raise ValueError(f"未知 agent：{agent}")


# ---------------------------------------------------------------------------
# 启动命令
# ---------------------------------------------------------------------------


def sift_argv() -> list[str]:
    """解析启动 ``sift`` 的可执行命令。

    优先复用「正在运行的这个 sift」：它一定带 ``mcp`` 子命令，也不会和 PATH 上
    可能过期的全局安装混淆；其次才找 PATH / 仓库 venv / ``uv run``。
    """
    current = sys.argv[0] if sys.argv else ""
    if current and Path(current).name == "sift" and Path(current).is_file():
        return [str(Path(current).resolve())]
    exe = shutil.which("sift")
    if exe:
        return [exe]
    venv_sift = _PROJECT_ROOT / ".venv" / "bin" / "sift"
    if venv_sift.is_file():
        return [str(venv_sift)]
    return ["uv", "run", "--project", str(_PROJECT_ROOT), "sift"]


def stdio_argv() -> list[str]:
    """stdio 模式的完整命令行。"""
    return [*sift_argv(), "mcp", "serve"]


def inherited_env() -> dict[str, str]:
    """把库路径写进配置，避免 GUI 启动的 agent 读不到 shell 环境变量。"""
    env: dict[str, str] = {}
    for key in ("SIFT_WIKI_DIR", "SIFT_VAULT"):
        value = os.getenv(key)
        if value:
            env[key] = value
    return env


# ---------------------------------------------------------------------------
# 配置片段
# ---------------------------------------------------------------------------


def _check_transport(transport: str) -> str:
    normalized = transport.strip().lower()
    if normalized in ("http", "streamable-http", "streamable_http"):
        return "http"
    if normalized == "stdio":
        return "stdio"
    raise ValueError(f"不支持的传输方式：{transport}（可选 stdio / http）")


def json_entry(agent: str, *, transport: str = "stdio", url: str | None = None) -> dict:
    """生成 JSON 配置里 ``mcpServers`` / ``mcp`` 下的一项。"""
    mode = _check_transport(transport)
    env = inherited_env() if mode == "stdio" else {}
    argv = stdio_argv() if mode == "stdio" else []

    if agent == "claude":
        if mode == "http":
            return {"type": "http", "url": url or DEFAULT_HTTP_URL}
        entry: dict = {"type": "stdio", "command": argv[0], "args": argv[1:]}
        if env:
            entry["env"] = env
        return entry

    if agent == "opencode":
        if mode == "http":
            return {"type": "remote", "url": url or DEFAULT_HTTP_URL, "enabled": True}
        entry = {"type": "local", "command": argv, "enabled": True}
        if env:
            entry["environment"] = env
        return entry

    if agent == "gemini":
        if mode == "http":
            return {"httpUrl": url or DEFAULT_HTTP_URL, "timeout": 60000}
        entry = {"command": argv[0], "args": argv[1:], "timeout": 60000}
        if env:
            entry["env"] = env
        return entry

    raise ValueError(f"{agent} 不用 JSON 配置")


def toml_snippet(*, transport: str = "stdio", url: str | None = None) -> str:
    """Codex 的 ``config.toml`` 片段。"""
    mode = _check_transport(transport)
    if mode == "http":
        return f'[mcp_servers.{SERVER_NAME}]\nurl = "{url or DEFAULT_HTTP_URL}"\n'

    argv = stdio_argv()
    lines = [f"[mcp_servers.{SERVER_NAME}]"]
    lines.append(f'command = "{argv[0]}"')
    if len(argv) > 1:
        args = ", ".join(json.dumps(arg, ensure_ascii=False) for arg in argv[1:])
        lines.append(f"args = [{args}]")
    env = inherited_env()
    if env:
        lines.append("")
        lines.append(f"[mcp_servers.{SERVER_NAME}.env]")
        lines.extend(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in env.items())
    return "\n".join(lines) + "\n"


def render(agent: str, *, transport: str = "stdio", url: str | None = None) -> str:
    """一段带文件路径说明的配置文本，供 ``sift mcp print`` 直接粘贴。"""
    path = config_path(agent)
    if agent == "codex":
        body = toml_snippet(transport=transport, url=url).rstrip()
    else:
        payload = {("mcp" if agent == "opencode" else "mcpServers"): {SERVER_NAME: json_entry(agent, transport=transport, url=url)}}
        body = json.dumps(payload, ensure_ascii=False, indent=2)
    return f"# {AGENT_LABELS[agent]} → {path}\n{body}"


def render_all(*, transport: str = "stdio", url: str | None = None, agents: tuple[str, ...] = AGENTS) -> str:
    return "\n\n".join(render(agent, transport=transport, url=url) for agent in agents)
