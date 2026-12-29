"""把 `sift hook` 一键配置到各 agent 的 hook 文件。

只做合并（保留已有 hook），不覆盖；修改前自动备份到同目录 ``.codex-backups/``
（遵循 AGENTS.md 的备份规则，保留最近 20 份）。
"""

from __future__ import annotations

import json
import shlex
import shutil
from datetime import datetime
from pathlib import Path

from chatsift.collect import OPENCODE_INTERNAL_TITLE

CLAUDE_SETTINGS = Path.home() / ".claude" / "settings.json"
CODEX_HOOKS = Path.home() / ".codex" / "hooks.json"
GEMINI_SETTINGS = Path.home() / ".gemini" / "settings.json"
ANTIGRAVITY_HOOKS = Path.home() / ".gemini" / "config" / "hooks.json"
OPENCODE_PLUGIN = Path.home() / ".config" / "opencode" / "plugins" / "chatsift-hook.js"

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKUP_DIR_NAME = ".codex-backups"
MAX_BACKUPS = 20


def resolve_sift_command() -> str:
    """解析 hook 里要执行的 sift 命令：优先 PATH 上的 sift，其次 .venv/bin/sift，最后 uv run。"""
    exe = shutil.which("sift")
    if exe:
        return shlex.join([exe, "hook"])
    venv_sift = _PROJECT_ROOT / ".venv" / "bin" / "sift"
    if venv_sift.is_file():
        return shlex.join([str(venv_sift), "hook"])
    return shlex.join(["uv", "run", "--project", str(_PROJECT_ROOT), "sift", "hook"])


def _backup(path: Path) -> None:
    """修改前备份到同目录 .codex-backups/，保留最近 20 份。"""
    if not path.is_file():
        return
    backup_dir = path.parent / BACKUP_DIR_NAME
    backup_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, backup_dir / f"{path.name}.{stamp}")
    _prune_backups(backup_dir, path.name)


def _prune_backups(backup_dir: Path, name: str) -> None:
    """只保留 name 最新的 MAX_BACKUPS 份备份，删除更旧的。"""
    backups = sorted(backup_dir.glob(f"{name}.*"))
    for old in backups[:-MAX_BACKUPS]:
        old.unlink()


def _load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"{path} 不是合法 JSON，无法安全合并：{e}") from e
    return data if isinstance(data, dict) else {}


def _entry_has_sift(entry) -> bool:
    """判断一个 Stop 条目里是否已包含 sift hook。"""
    if not isinstance(entry, dict):
        return False
    entry_hooks = entry.get("hooks")
    if not isinstance(entry_hooks, list):
        return False
    return any(
        isinstance(h, dict)
        and "sift" in h.get("command", "")
        and "hook" in h.get("command", "")
        for h in entry_hooks
    )


def _sift_command(entry: dict) -> str:
    """取出条目里 sift hook 的命令。"""
    for hook in entry.get("hooks") or []:
        if isinstance(hook, dict) and "sift" in hook.get("command", ""):
            return hook.get("command", "")
    return ""


def _resync_entry(entry: dict, command: str) -> tuple[dict, bool]:
    """把条目内 sift hook 的命令改成 ``command``，结构不变。返回 (新条目, 是否变更)。"""
    hooks = entry.get("hooks")
    if not isinstance(hooks, list):
        return entry, False

    changed = False
    new_hooks = []
    for hook in hooks:
        if (
            isinstance(hook, dict)
            and "sift" in hook.get("command", "")
            and "hook" in hook.get("command", "")
            and hook.get("command") != command
        ):
            hook = {**hook, "command": command}
            changed = True
        new_hooks.append(hook)
    return ({**entry, "hooks": new_hooks}, changed) if changed else (entry, False)


def _merge_stop(stop: list, new_entry: dict, remove: bool) -> tuple[list, bool]:
    """在 Stop 数组里增删 sift 条目，返回 (新数组, 是否变更)。

    已存在时**原地更新命令**（不改变数组位置）：这样 sift 从仓库 venv 换成
    全局安装后，跑一次 setup-hooks 就能同步路径，也不会打乱 Codex 的信任键
    （信任键按数组位置计算）。
    """
    has_sift = any(_entry_has_sift(e) for e in stop)
    if remove:
        if not has_sift:
            return stop, False
        return [e for e in stop if not _entry_has_sift(e)], True
    if has_sift:
        command = _sift_command(new_entry)
        changed = False
        updated: list = []
        for entry in stop:
            if _entry_has_sift(entry):
                entry, touched = _resync_entry(entry, command)
                changed = changed or touched
            updated.append(entry)
        return updated, changed
    return stop + [new_entry], True


def _write_json(path: Path, data: dict) -> None:
    _backup(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _claude_entry(command: str) -> dict:
    return {"matcher": "", "hooks": [{"type": "command", "command": command}]}


def _codex_entry(command: str) -> dict:
    return {"hooks": [{"command": command, "timeout": 30, "type": "command"}]}


def _gemini_entry(command: str) -> dict:
    """Gemini CLI 的 AfterAgent hook；超时单位是毫秒。"""
    return {
        "matcher": "*",
        "hooks": [
            {"name": "sift", "type": "command", "command": command, "timeout": 60_000}
        ],
    }


def _antigravity_entry(command: str) -> dict:
    """Antigravity 的 Stop handler；超时单位是秒，Stop 直接列 handler 不包 matcher。"""
    return {"type": "command", "command": command, "timeout": 60}


ANTIGRAVITY_HOOK_NAME = "sift"


def _antigravity_handler_has_sift(handler) -> bool:
    """Antigravity 原生 hooks.json 里的一条 Stop handler 是否是 sift hook。"""
    if not isinstance(handler, dict):
        return False
    command = handler.get("command")
    return isinstance(command, str) and "sift" in command and "hook" in command


def antigravity_hook_configured(data: dict) -> bool:
    """Antigravity hooks.json 里是否已有 sift hook。"""
    if not isinstance(data, dict):
        return False
    for definition in data.values():
        if not isinstance(definition, dict):
            continue
        stop = definition.get("Stop")
        if isinstance(stop, list) and any(
            _antigravity_handler_has_sift(handler) for handler in stop
        ):
            return True
    return False


def _configure_antigravity(command: str, remove: bool, dry_run: bool) -> tuple[bool, str]:
    """配置 Antigravity 原生 hooks.json（顶层是「hook 名 → 事件」映射）。"""
    data = _load_json(ANTIGRAVITY_HOOKS)

    if remove:
        removed = False
        for name, definition in list(data.items()):
            if not isinstance(definition, dict):
                continue
            stop = definition.get("Stop")
            if not isinstance(stop, list):
                continue
            kept = [h for h in stop if not _antigravity_handler_has_sift(h)]
            if len(kept) == len(stop):
                continue
            removed = True
            if kept:
                definition["Stop"] = kept
            else:
                definition.pop("Stop", None)
                if set(definition) <= {"enabled"}:
                    data.pop(name, None)
        if not removed:
            return False, f"{ANTIGRAVITY_HOOKS}：sift hook 未配置，无需移除"
        if not dry_run:
            _write_json(ANTIGRAVITY_HOOKS, data)
        verb = "将移除" if dry_run else "已移除"
        note = "（dry-run，未写盘）" if dry_run else ""
        return True, f"{ANTIGRAVITY_HOOKS}：{verb} sift hook{note}"

    existing = False
    changed = False
    for definition in data.values():
        if not isinstance(definition, dict):
            continue
        stop = definition.get("Stop")
        if not isinstance(stop, list):
            continue
        for handler in stop:
            if not _antigravity_handler_has_sift(handler):
                continue
            existing = True
            if handler.get("command") != command:
                handler["command"] = command
                changed = True

    if not existing:
        definition = data.get(ANTIGRAVITY_HOOK_NAME)
        if not isinstance(definition, dict):
            definition = {}
            data[ANTIGRAVITY_HOOK_NAME] = definition
        stop = definition.get("Stop")
        if not isinstance(stop, list):
            stop = []
            definition["Stop"] = stop
        stop.append(_antigravity_entry(command))
        changed = True
        existing = False

    if not changed:
        return False, f"{ANTIGRAVITY_HOOKS}：sift hook 已配置，无变更"

    if not dry_run:
        _write_json(ANTIGRAVITY_HOOKS, data)

    if existing:
        verb = "将更新" if dry_run else "已更新"
        verb += " sift hook 命令"
    else:
        verb = "将追加" if dry_run else "已追加"
        verb += " sift hook"
    note = "（dry-run，未写盘）" if dry_run else ""
    return True, f"{ANTIGRAVITY_HOOKS}：{verb}{note}"


def _configure_file(
    path: Path, new_entry: dict, remove: bool, dry_run: bool, event: str = "Stop"
) -> tuple[bool, str]:
    """通用配置：读文件、合并指定事件、写回。返回 (是否变更, 描述)。"""
    data = _load_json(path)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    stop = hooks.get(event)
    if not isinstance(stop, list):
        stop = []

    had_sift = any(_entry_has_sift(e) for e in stop)
    new_stop, changed = _merge_stop(stop, new_entry, remove)
    if not changed:
        state = "已移除" if remove else "已配置"
        return False, f"{path}：sift hook {state}，无变更"

    hooks[event] = new_stop
    data["hooks"] = hooks
    if not dry_run:
        _write_json(path, data)

    if remove:
        verb = "将移除" if dry_run else "已移除"
    elif had_sift:
        verb = "将更新" if dry_run else "已更新"
        verb += " sift hook 命令"
    else:
        verb = "将追加" if dry_run else "已追加"
    note = "（dry-run，未写盘）" if dry_run else ""
    text = verb if "sift hook" in verb else f"{verb} sift hook"
    return True, f"{path}：{text}{note}"


_OPENCODE_PLUGIN_TEMPLATE = """\
// Generated by `sift setup-hooks`; remove with `sift setup-hooks --remove --opencode`.
// 在 opencode 每轮结束时把最后一条助手回复交给 `sift hook`。
import { spawnSync } from "node:child_process"

const COMMAND = __COMMAND__
const INTERNAL_TITLE = "__TITLE__"

function runHook(text, cwd) {
  try {
    const payload = { last_assistant_message: text }
    if (typeof cwd === "string" && cwd.length > 0) payload.cwd = cwd
    // 同步调用：opencode 不保证等待 event handler，异步子进程可能在退出时被带走
    spawnSync(COMMAND[0], COMMAND.slice(1), {
      input: JSON.stringify(payload),
      stdio: ["pipe", "ignore", "ignore"],
    })
  } catch {
    // 不让 hook 影响 opencode 本身
  }
}

function lastAssistantText(messages) {
  let start = 0
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i]?.info?.role === "user") {
      start = i + 1
      break
    }
  }
  for (let i = messages.length - 1; i >= start; i -= 1) {
    const message = messages[i]
    if (message?.info?.role !== "assistant") continue
    const text = (message.parts || [])
      .filter((part) => part?.type === "text" && typeof part.text === "string")
      .map((part) => part.text)
      .join("\\n")
      .trim()
    if (text) return text
  }
  return ""
}

export const ChatsiftHook = async ({ client }) => ({
  event: async ({ event }) => {
    if (event.type !== "session.idle") return
    const sessionID = event.properties?.sessionID
    if (!sessionID) return
    try {
      const session = await client.session.get({ path: { id: sessionID } })
      const title = session?.data?.title || ""
      if (title.startsWith(INTERNAL_TITLE)) return
      const response = await client.session.messages({ path: { id: sessionID } })
      const text = lastAssistantText(response?.data || [])
      const cwd = session?.data?.directory
      if (text) runHook(text, typeof cwd === "string" ? cwd : "")
    } catch {
      // 不让 hook 影响 opencode 本身
    }
  },
})
"""


def _configure_opencode(command: str, remove: bool, dry_run: bool) -> tuple[bool, str]:
    """OpenCode 没有 shell hook，用一个自动加载的 plugin 代替。"""
    if remove:
        if not OPENCODE_PLUGIN.is_file():
            return False, f"{OPENCODE_PLUGIN}：sift plugin 未安装，无需移除"
        if not dry_run:
            OPENCODE_PLUGIN.unlink()
        verb = "将移除" if dry_run else "已移除"
        return True, f"{OPENCODE_PLUGIN}：{verb}"

    content = (
        _OPENCODE_PLUGIN_TEMPLATE.replace("__COMMAND__", json.dumps(shlex.split(command), ensure_ascii=False))
        .replace("__TITLE__", OPENCODE_INTERNAL_TITLE)
    )
    if OPENCODE_PLUGIN.is_file() and OPENCODE_PLUGIN.read_text(encoding="utf-8") == content:
        return False, f"{OPENCODE_PLUGIN}：已是最新，无变更"

    if not dry_run:
        _backup(OPENCODE_PLUGIN)
        OPENCODE_PLUGIN.parent.mkdir(parents=True, exist_ok=True)
        OPENCODE_PLUGIN.write_text(content, encoding="utf-8")

    verb = "将写入" if dry_run else "已写入"
    note = "（dry-run，未写盘）" if dry_run else ""
    return True, f"{OPENCODE_PLUGIN}：{verb} sift plugin{note}"


def _with_source(command: str, source: str) -> str:
    """给 hook 命令补上来源，避免 agent 把 skill 里的「本来源名」原样写进 frontmatter。"""
    if "--source" in command:
        return command
    return f"{command} --source {source}"


def configure(agents: set[str], command: str | None, remove: bool, dry_run: bool) -> list[str]:
    """把 sift hook 配置到指定 agent，返回结果描述行列表。"""
    cmd = command or resolve_sift_command()
    results: list[str] = []

    if "claude" in agents:
        _, msg = _configure_file(
            CLAUDE_SETTINGS, _claude_entry(_with_source(cmd, "claude")), remove, dry_run
        )
        results.append(msg)
    if "codex" in agents:
        _, msg = _configure_file(
            CODEX_HOOKS, _codex_entry(_with_source(cmd, "codex")), remove, dry_run
        )
        results.append(msg)
    if "gemini" in agents:
        _, msg = _configure_file(
            GEMINI_SETTINGS,
            _gemini_entry(_with_source(cmd, "gemini")),
            remove,
            dry_run,
            event="AfterAgent",
        )
        results.append(msg)
    if "opencode" in agents:
        _, msg = _configure_opencode(_with_source(cmd, "opencode"), remove, dry_run)
        results.append(msg)
    if "antigravity" in agents:
        _, msg = _configure_antigravity(_with_source(cmd, "antigravity"), remove, dry_run)
        results.append(msg)

    results.append(f"hook 命令：{cmd}")
    return results
