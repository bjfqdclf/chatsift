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

CLAUDE_SETTINGS = Path.home() / ".claude" / "settings.json"
CODEX_HOOKS = Path.home() / ".codex" / "hooks.json"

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


def _merge_stop(stop: list, new_entry: dict, remove: bool) -> tuple[list, bool]:
    """在 Stop 数组里增删 sift 条目，返回 (新数组, 是否变更)。"""
    has_sift = any(_entry_has_sift(e) for e in stop)
    if remove:
        if not has_sift:
            return stop, False
        return [e for e in stop if not _entry_has_sift(e)], True
    if has_sift:
        return stop, False
    return stop + [new_entry], True


def _write_json(path: Path, data: dict) -> None:
    _backup(path)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _claude_entry(command: str) -> dict:
    return {"matcher": "", "hooks": [{"type": "command", "command": command}]}


def _codex_entry(command: str) -> dict:
    return {"hooks": [{"command": command, "timeout": 30, "type": "command"}]}


def _configure_file(
    path: Path, new_entry: dict, remove: bool, dry_run: bool
) -> tuple[bool, str]:
    """通用配置：读文件、合并 Stop、写回。返回 (是否变更, 描述)。"""
    data = _load_json(path)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    stop = hooks.get("Stop")
    if not isinstance(stop, list):
        stop = []

    new_stop, changed = _merge_stop(stop, new_entry, remove)
    if not changed:
        state = "已移除" if remove else "已配置"
        return False, f"{path}：sift hook {state}，无变更"

    hooks["Stop"] = new_stop
    data["hooks"] = hooks
    if not dry_run:
        _write_json(path, data)

    if dry_run:
        verb = "将移除" if remove else "将追加"
    else:
        verb = "已移除" if remove else "已追加"
    note = "（dry-run，未写盘）" if dry_run else ""
    return True, f"{path}：{verb} sift hook{note}"


def configure(agents: set[str], command: str | None, remove: bool, dry_run: bool) -> list[str]:
    """把 sift hook 配置到指定 agent，返回结果描述行列表。"""
    cmd = command or resolve_sift_command()
    results: list[str] = []

    if "claude" in agents:
        _, msg = _configure_file(CLAUDE_SETTINGS, _claude_entry(cmd), remove, dry_run)
        results.append(msg)
    if "codex" in agents:
        _, msg = _configure_file(CODEX_HOOKS, _codex_entry(cmd), remove, dry_run)
        results.append(msg)

    results.append(f"hook 命令：{cmd}")
    return results
