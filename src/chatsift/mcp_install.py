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
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import tomlkit
from tomlkit.items import Table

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
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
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


def configured_env(agent: str, path: Path) -> dict[str, str] | None:
    """读 agent 配置里 ``chatsift-wiki`` 的 env；没注册或读不出来返回 None。

    只用于体检比对：注册项存在但 env 为空也会返回 ``{}``，交给调用方判断。
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    if not text.strip():
        return None

    if agent == "codex":
        try:
            doc = tomlkit.parse(text)
        except Exception:  # tomlkit 的异常类型较杂，统一按「读不出来」处理
            return None
        servers = doc.get("mcp_servers")
        entry = servers.get(SERVER_NAME) if servers is not None else None
        if entry is None:
            return None
        raw = entry.get("env")
        return {str(key): str(value) for key, value in (raw or {}).items()} if raw is not None else {}

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    container = data.get("mcp" if agent == "opencode" else "mcpServers")
    if not isinstance(container, dict):
        return None
    entry = container.get(SERVER_NAME)
    if not isinstance(entry, dict):
        return None
    key = "environment" if agent == "opencode" else "env"
    raw = entry.get(key)
    if not isinstance(raw, dict):
        return {}
    return {str(item): str(value) for item, value in raw.items()}


# ---------------------------------------------------------------------------
# 合并写入
# ---------------------------------------------------------------------------

BACKUP_DIR_NAME = ".codex-backups"
MAX_BACKUPS = 20


@dataclass(frozen=True)
class Plan:
    """一次注册计划：写成前后文本，便于 dry-run、测试与备份判断。"""

    agent: str
    path: Path
    before: str
    after: str
    action: str = "upsert"

    @property
    def changed(self) -> bool:
        return self.after != self.before


def _backup(path: Path) -> Path | None:
    """写前备份到同目录 ``.codex-backups/``，只保留最近 MAX_BACKUPS 份。"""
    if not path.is_file():
        return None
    folder = path.parent / BACKUP_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{path.name}.{datetime.now():%Y%m%d-%H%M%S}"
    shutil.copy2(path, target)
    for old in sorted(folder.glob(f"{path.name}.*"))[:-MAX_BACKUPS]:
        old.unlink(missing_ok=True)
    return target


def _dump_json(data: dict, *, trailing_newline: bool) -> str:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    return text + ("\n" if trailing_newline else "")


def _load_json(path: Path, before: str) -> dict:
    if not before.strip():
        return {}
    try:
        payload = json.loads(before)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path} 不是合法 JSON，无法安全合并：{exc}") from exc
    if not isinstance(payload, dict):
        raise SystemExit(f"{path} 顶层不是 JSON 对象，无法安全合并")
    return payload


def _json_container(agent: str, data: dict) -> tuple[str, dict]:
    key = "mcp" if agent == "opencode" else "mcpServers"
    container = data.get(key)
    if not isinstance(container, dict):
        container = {}
        data[key] = container
    return key, container


def _upsert_json(agent: str, before: str, *, transport: str, url: str | None) -> str:
    path = config_path(agent)
    data = _load_json(path, before)
    _, container = _json_container(agent, data)
    container[SERVER_NAME] = json_entry(agent, transport=transport, url=url)
    return _dump_json(data, trailing_newline=before.endswith("\n") or not before)


def _remove_json(agent: str, before: str) -> str:
    path = config_path(agent)
    data = _load_json(path, before)
    _, container = _json_container(agent, data)
    container.pop(SERVER_NAME, None)
    return _dump_json(data, trailing_newline=before.endswith("\n") or not before)


def _toml_servers(doc: tomlkit.TOMLDocument, *, create: bool):
    servers = doc.get("mcp_servers")
    if isinstance(servers, (Table, tomlkit.container.OutOfOrderTableProxy)):
        return servers
    if not create:
        return None
    servers = tomlkit.table()
    doc["mcp_servers"] = servers
    return servers


def _upsert_toml(before: str, *, transport: str, url: str | None) -> str:
    doc = tomlkit.parse(before) if before.strip() else tomlkit.document()
    servers = _toml_servers(doc, create=True)

    table = tomlkit.table()
    mode = _check_transport(transport)
    if mode == "http":
        table["url"] = url or DEFAULT_HTTP_URL
    else:
        argv = stdio_argv()
        table["command"] = argv[0]
        if len(argv) > 1:
            table["args"] = argv[1:]
        env = inherited_env()
        if env:
            env_table = tomlkit.table()
            for key, value in env.items():
                env_table[key] = value
            table["env"] = env_table

    servers[SERVER_NAME] = table
    return tomlkit.dumps(doc)


def _remove_toml(before: str) -> str:
    if not before.strip():
        return before
    doc = tomlkit.parse(before)
    servers = _toml_servers(doc, create=False)
    if servers is not None and SERVER_NAME in servers:
        del servers[SERVER_NAME]
    return tomlkit.dumps(doc)


def plan_agent(
    agent: str,
    *,
    transport: str = "stdio",
    url: str | None = None,
    remove: bool = False,
) -> Plan:
    """算出写入前后的文本，不落盘。"""
    path = config_path(agent)
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    if agent == "codex":
        after = _remove_toml(before) if remove else _upsert_toml(before, transport=transport, url=url)
    else:
        after = _remove_json(agent, before) if remove else _upsert_json(
            agent, before, transport=transport, url=url
        )
    return Plan(
        agent=agent,
        path=path,
        before=before,
        after=after,
        action="remove" if remove else "upsert",
    )


def apply(plan: Plan, *, dry_run: bool = False) -> Plan:
    """按计划写盘；无变化或 dry-run 时不动文件。"""
    if not plan.changed or dry_run:
        return plan
    plan.path.parent.mkdir(parents=True, exist_ok=True)
    _backup(plan.path)
    plan.path.write_text(plan.after, encoding="utf-8")
    return plan


def install(
    agents: tuple[str, ...] = AGENTS,
    *,
    transport: str = "stdio",
    url: str | None = None,
    remove: bool = False,
    dry_run: bool = False,
) -> list[Plan]:
    """依次处理每个 agent，返回各自计划（写入后 ``before`` 仍是旧内容）。"""
    plans = [
        plan_agent(agent, transport=transport, url=url, remove=remove) for agent in agents
    ]
    return [apply(plan, dry_run=dry_run) for plan in plans]
