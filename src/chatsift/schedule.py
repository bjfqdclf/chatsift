"""定时任务：按设定时间自动跑总结流水线（总结来源 → 汇总 → 编译 Wiki）。

配置存在用户级 ``schedule.json``（与 ``~/.config/chatsift/.env`` 同目录），
真正触发交给操作系统的调度器：

* macOS：``~/Library/LaunchAgents/ai.flkj.chatsift.schedule.plist``（launchd）
* Linux：当前用户 crontab 里的一段托管块（``# >>> chatsift-schedule >>>``）

到点后系统调用 ``sift schedule run``：按原定执行时间重新计算目标日期
（``today`` 取当天，``yesterday`` 取前一天，均为 Asia/Shanghai），并借
每 15 分钟的心跳在休眠 / 关机 / 未登录恢复后自动补跑最近 3 天内漏掉的时段；
失败最多自动尝试 2 次（首次 + 一次心跳重试）。执行记录保存在
``schedule-state.json``，供历史展示与手动重跑。

这个模块里只放纯逻辑与少量文件 / 子进程操作，命令行、交互界面和桌面端
都复用它，避免把时间解析和调度器细节散落到各处。
"""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from chatsift import api, compile as wiki_compile, digest, summarize, todo_ledger, todo_reconcile
from chatsift.config import (
    _backup_config,
    schedule_config_path,
    schedule_last_run_path,
    schedule_lock_path,
    schedule_log_path,
    schedule_state_path,
    user_config_path,
)
from chatsift.locking import (
    BUSY_MESSAGE,
    OperationLockError,
    operation_lock,
)
from chatsift.vault import compiled_dir, day_dir, note_path, todo_summary_path

TZ_NAME = "Asia/Shanghai"
TZ = ZoneInfo(TZ_NAME)

# launchd 的 Label，同时用作 plist 文件名；与 app bundle id 保持同一前缀
LABEL = "ai.flkj.chatsift.schedule"

# macOS 应用未运行时的通知旁路唤醒：固定 URL、无业务数据、fail-closed。
MACOS_NOTIFY_WAKE_BIN = "/usr/bin/open"
MACOS_NOTIFY_WAKE_URL = "chatsift://schedule/result"
MACOS_NOTIFY_WAKE_TIMEOUT_SECONDS = 1.5
MACOS_NOTIFY_WAKE_DISABLE_ENV = "CHATSIFT_NO_MACOS_NOTIFY_WAKE"
NOTIFICATIONS_FILE_NAME = "notifications.json"

# crontab 托管块标记：只改自己这一段，不碰用户其他定时任务
CRON_BEGIN = "# >>> chatsift-schedule >>>"
CRON_END = "# <<< chatsift-schedule <<<"

TARGET_TODAY = "today"
TARGET_YESTERDAY = "yesterday"
TARGETS = (TARGET_TODAY, TARGET_YESTERDAY)
TARGET_LABELS = {
    TARGET_TODAY: "当天执行（总结今天）",
    TARGET_YESTERDAY: "当天时间执行前一天的总结（总结昨天）",
}
TARGET_SHORT = {TARGET_TODAY: "今天", TARGET_YESTERDAY: "昨天"}

DEFAULT_TIME = "23:30"
DEFAULT_SOURCE_ORDER = ("claude", "codex", "opencode", "gemini", "antigravity")

# 漏跑补跑策略：只补最近 3 天；每个目标日期最多自动尝试 2 次（首次 + 1 次重试）；
# 执行记录保留 30 天；心跳每 15 分钟检查一次（launchd StartInterval / cron */15）。
CATCH_UP_WINDOW_DAYS = 3
AUTO_ATTEMPTS_MAX = 2
RECORD_RETENTION_DAYS = 30
HEARTBEAT_MINUTES = 15
HEARTBEAT_SECONDS = HEARTBEAT_MINUTES * 60
ATTEMPT_HISTORY_MAX = 5
MANUAL_RECORDS_MAX = 50
ARCHIVED_TARGETS_MAX = 500
STATE_VERSION = 1
LAST_RUN_VERSION = 1
LAST_RUN_ERRORS_MAX = 20
LAST_RUN_ERROR_CHARS = 2000
LAST_RUN_CONFLICTS_MAX = 50

TRIGGER_SCHEDULED = "scheduled"
TRIGGER_CATCHUP = "catchup"
TRIGGER_RETRY = "retry"
TRIGGER_MANUAL = "manual"
TRIGGER_NOW = "now"
_AUTO_TRIGGERS = (TRIGGER_SCHEDULED, TRIGGER_CATCHUP, TRIGGER_RETRY)

TRIGGER_LABELS = {
    TRIGGER_SCHEDULED: "到点执行",
    TRIGGER_CATCHUP: "自动补跑",
    TRIGGER_RETRY: "自动重试",
    TRIGGER_MANUAL: "手动重跑",
    TRIGGER_NOW: "立即运行",
}

DISPLAY_STATE_LABELS = {
    "ok": "成功",
    "running": "执行中",
    "failed_retry_pending": "失败（等待自动重试）",
    "failed_retry_exhausted": "失败（自动重试已用尽）",
    "failed_window_expired": "失败（已超出补跑窗口）",
    "missed_window": "错过补跑窗口",
    "preexisting": "已有总结",
}

# 写进 launchd / cron 环境里的 SIFT_* 键：shell 里显式导出的覆盖值要带上，
# 否则定时任务读不到（例如用户没写进 .env，只 export 了 SIFT_HOME）
_ENV_PASSTHROUGH = (
    "SIFT_HOME",
    "SIFT_KB_DIR",
    "SIFT_VAULT",
    "SIFT_WIKI_DIR",
    "XDG_CONFIG_HOME",
)


class ScheduleError(RuntimeError):
    """定时任务配置、安装或执行失败。"""


class ScheduleBusyError(ScheduleError):
    """公共操作锁被其他任务占用；不是业务失败，CLI 据此返回退出码 5。"""


# 启用前预检问题类型
PREFLIGHT_MISSING_AGENT = "missing_agent"
PREFLIGHT_MISSING_API = "missing_api"
PREFLIGHT_PROBE_ERROR = "probe_error"

_API_FIELD_LABELS = (
    ("base_url", "接口地址"),
    ("api_key", "API Key"),
    ("model", "模型"),
)


@dataclass(frozen=True)
class PreflightIssue:
    """启用定时任务前发现的一项配置缺失或探测失败。"""

    code: str
    message: str
    hint: str = ""

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "hint": self.hint}


def format_preflight_lines(issues: Sequence[PreflightIssue]) -> list[str]:
    """把预检问题压成每项一行的中文说明（含修复提示）。"""
    lines: list[str] = []
    for issue in issues:
        line = issue.message
        if issue.hint:
            line += f"（{issue.hint}）"
        lines.append(line)
    return lines


# ---------------------------------------------------------------- 基础校验


def parse_time(value: str) -> tuple[int, int]:
    """把 ``HH:MM`` 解析成 ``(hour, minute)``；格式不对抛 ``ValueError``。"""
    raw = str(value).strip()
    parts = raw.split(":")
    if len(parts) != 2 or not all(part.isdigit() for part in parts):
        raise ValueError(f"时间格式应为 HH:MM（24 小时制），收到：{value}")
    hour, minute = int(parts[0]), int(parts[1])
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"时间超出范围：{value}（00:00–23:59）")
    return hour, minute


def normalize_time(value: str) -> str:
    """规范成两位的 ``HH:MM``。"""
    hour, minute = parse_time(value)
    return f"{hour:02d}:{minute:02d}"


def normalize_sources(value: str | Iterable[str]) -> tuple[str, ...]:
    """把 ``claude,codex`` 或列表规范化成固定顺序、去重后的来源元组。"""
    if isinstance(value, str):
        raw = value.split(",")
    else:
        raw = list(value)
    picked = {str(chunk).strip().lower() for chunk in raw if str(chunk).strip()}
    if not picked:
        raise ValueError("至少选择一个总结来源")
    unknown = sorted(picked - set(summarize.AGENTS))
    if unknown:
        valid = " / ".join(DEFAULT_SOURCE_ORDER)
        raise ValueError(f"不认识的来源：{', '.join(unknown)}（可选：{valid}）")
    return tuple(key for key in DEFAULT_SOURCE_ORDER if key in picked)


def default_sources() -> tuple[str, ...]:
    """本机检测到的 agent；一个都没有时退回 claude，和 ``sift summarize`` 一致。"""
    ready = summarize.available_agents()
    return tuple(ready) if ready else ("claude",)


@dataclass(frozen=True)
class Schedule:
    """一份定时任务配置。"""

    time: str
    target: str = TARGET_TODAY
    sources: tuple[str, ...] = ()
    model: str = ""
    pipeline: bool = True
    enabled: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "time", normalize_time(self.time))
        if self.target not in TARGETS:
            raise ValueError(f"target 只能是 {' / '.join(TARGETS)}，收到：{self.target}")
        chosen = self.sources if self.sources else default_sources()
        object.__setattr__(self, "sources", normalize_sources(chosen))
        object.__setattr__(self, "model", (self.model or "").strip())

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "time": self.time,
            "target": self.target,
            "sources": list(self.sources),
            "model": self.model,
            "pipeline": self.pipeline,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Schedule:
        if not isinstance(data, dict):
            raise ValueError("配置应为 JSON 对象")
        raw_time = data.get("time")
        if not isinstance(raw_time, str) or not raw_time.strip():
            raise ValueError("配置缺少 time")
        target = data.get("target", TARGET_TODAY)
        if target not in TARGETS:
            raise ValueError(f"target 只能是 {' / '.join(TARGETS)}，收到：{target}")
        raw_sources = data.get("sources")
        if isinstance(raw_sources, str):
            sources = normalize_sources(raw_sources)
        elif isinstance(raw_sources, list) and raw_sources:
            sources = normalize_sources(raw_sources)
        else:
            sources = ()
        model = data.get("model") if isinstance(data.get("model"), str) else ""
        pipeline = data.get("pipeline", True)
        enabled = data.get("enabled", True)
        return cls(
            time=normalize_time(raw_time),
            target=target,
            sources=sources,
            model=model or "",
            pipeline=bool(pipeline),
            enabled=bool(enabled),
        )


def preflight(schedule: Schedule) -> list[PreflightIssue]:
    """只读检查启用定时任务所需的来源 agent 与汇总模型接口。

    不发起网络请求、不写任何文件、不输出 API Key / 凭据；探测异常会转成问题项，
    让 ``show`` / 保存流程可以继续展示而不是直接崩溃。
    """
    issues: list[PreflightIssue] = []
    for source in schedule.sources:
        agent = summarize.AGENTS.get(source)
        if agent is None:
            issues.append(
                PreflightIssue(
                    PREFLIGHT_MISSING_AGENT,
                    f"来源 {source} 不可用（不认识的来源）",
                    "运行 sift schedule set 重新选择已安装的来源",
                )
            )
            continue
        try:
            available = summarize.agent_available(source)
        except Exception as exc:  # noqa: BLE001 - 探测失败转成问题项
            issues.append(
                PreflightIssue(
                    PREFLIGHT_PROBE_ERROR,
                    f"检查来源 {agent.label}（{agent.executable}）失败：{exc}",
                    "稍后重试，或在终端运行 sift schedule preflight 复查",
                )
            )
            continue
        if not available:
            issues.append(
                PreflightIssue(
                    PREFLIGHT_MISSING_AGENT,
                    f"来源 {agent.label}（{agent.executable}）命令不可用",
                    f"先安装 {agent.label}，或把 {agent.executable} 加入 PATH；也可临时改用已安装的来源",
                )
            )

    if schedule.pipeline:
        try:
            info = api.current()
            absent = [label for key, label in _API_FIELD_LABELS if not info.get(key)]
        except Exception:  # noqa: BLE001 - 不暴露异常里可能夹带的凭据
            issues.append(
                PreflightIssue(
                    PREFLIGHT_PROBE_ERROR,
                    "检查汇总模型接口失败，请确认环境变量配置可读",
                    "运行 sift model show 查看配置，或稍后重试",
                )
            )
        else:
            if absent:
                issues.append(
                    PreflightIssue(
                        PREFLIGHT_MISSING_API,
                        f"汇总模型接口没配齐：缺{'、'.join(absent)}",
                        "运行 sift model set 补齐；不需要汇总 / 编译时可改用 --only-summary",
                    )
                )
    return issues


# ---------------------------------------------------------------- 配置读写


def load_schedule(path: Path | None = None) -> Schedule | None:
    """读取定时任务配置；没配过返回 ``None``，文件损坏抛 ``ScheduleError``。"""
    target = Path(path) if path is not None else schedule_config_path()
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ScheduleError(f"读取定时任务配置失败：{target}（{exc}）") from exc
    try:
        return Schedule.from_dict(data)
    except ValueError as exc:
        raise ScheduleError(f"定时任务配置无效：{target}（{exc}）") from exc


def save_schedule(schedule: Schedule, path: Path | None = None) -> Path:
    """写入定时任务配置；改前备份到同目录 ``.codex-backups/``。"""
    target = Path(path) if path is not None else schedule_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    _backup_config(target)
    target.write_text(
        json.dumps(schedule.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target


def delete_schedule_config(path: Path | None = None) -> bool:
    """删除配置文件（先备份）；本来不存在返回 False。"""
    target = Path(path) if path is not None else schedule_config_path()
    if not target.is_file():
        return False
    _backup_config(target)
    target.unlink()
    return True


# ---------------------------------------------------------------- 执行记录（状态文件）

# 每次执行按「目标日期」记一条记录，用于：
# * 避免重复执行同一目标日期；
# * 自动补跑 / 有限重试；
# * 执行记录展示失败原因与每次补偿时间；
# * 错过窗口或重试失败后的手动重跑。


def _state_path(path: Path | None = None) -> Path:
    return Path(path) if path is not None else schedule_state_path()


def _empty_state() -> dict:
    return {
        "version": STATE_VERSION,
        "fingerprint": "",
        "anchor": "",
        "targets": {},
        "archived_targets": [],
        "last_success": None,
        "last_catchup": None,
        "manual_records": [],
    }


def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _iso(moment: datetime) -> str:
    return _shanghai(moment).isoformat(timespec="seconds")


def _parse_iso(raw) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=TZ)
    return parsed.astimezone(TZ)


def _normalize_reused_sources(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, str)]


def _normalize_source_fingerprints(raw) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {
        key: value
        for key, value in raw.items()
        if isinstance(key, str) and isinstance(value, str)
    }


def _normalize_record(raw: dict) -> dict:
    history: list[dict] = []
    raw_history = raw.get("history")
    if isinstance(raw_history, list):
        for item in raw_history:
            if not isinstance(item, dict):
                continue
            attempt = dict(item)
            attempt["reused_sources"] = _normalize_reused_sources(
                item.get("reused_sources")
            )
            if "source_fingerprints" in item:
                attempt["source_fingerprints"] = _normalize_source_fingerprints(
                    item.get("source_fingerprints")
                )
            history.append(attempt)
    slot_at = raw.get("slot_at") if isinstance(raw.get("slot_at"), str) else None
    state = raw.get("state") if isinstance(raw.get("state"), str) else "failed"
    if state not in (
        "ok",
        "failed",
        "running",
        "missed_window",
        "preexisting",
    ):
        state = "failed"
    return {
        "slot_at": slot_at,
        "target": str(raw.get("target") or ""),
        "state": state,
        "auto_attempts": max(0, _as_int(raw.get("auto_attempts"))),
        "attempts_total": max(
            len(history), _as_int(raw.get("attempts_total"), len(history))
        ),
        "history": history[-ATTEMPT_HISTORY_MAX:],
        "last_error": str(raw.get("last_error") or ""),
        "updated_at": str(raw.get("updated_at") or ""),
    }


def _normalize_manual_record(raw) -> dict | None:
    """把一条立即运行记录归一化为固定结构；无法识别的条目返回 ``None``。"""
    if not isinstance(raw, dict):
        return None
    known = {
        "id",
        "target",
        "started_at",
        "finished_at",
        "trigger",
        "exit_code",
        "sources",
        "digest_status",
        "compile_status",
        "errors",
        "conflicts",
        "dry_run",
    }
    if not any(key in raw for key in known):
        return None

    def text_value(key: str) -> str:
        value = raw.get(key)
        return value if isinstance(value, str) else ""

    target = text_value("target")
    started_at = text_value("started_at")
    finished_at = text_value("finished_at")
    exit_code = raw.get("exit_code")
    if not isinstance(exit_code, int) or isinstance(exit_code, bool):
        exit_code = 1
    sources: dict[str, str] = {}
    raw_sources = raw.get("sources")
    if isinstance(raw_sources, dict):
        for key, value in raw_sources.items():
            if isinstance(key, str) and isinstance(value, str):
                sources[key] = value
    raw_errors = raw.get("errors")
    errors = (
        _limit_last_run_errors(item for item in raw_errors if isinstance(item, str))
        if isinstance(raw_errors, list)
        else []
    )
    raw_conflicts = raw.get("conflicts")
    conflicts = (
        _limit_last_run_conflicts(
            item for item in raw_conflicts if isinstance(item, str)
        )
        if isinstance(raw_conflicts, list)
        else []
    )
    record_id = text_value("id") or f"legacy-{target or 'unknown'}-{started_at or finished_at or '0'}"
    return {
        "id": record_id,
        "target": target,
        "started_at": started_at,
        "finished_at": finished_at,
        "trigger": text_value("trigger") or TRIGGER_NOW,
        "exit_code": exit_code,
        "sources": sources,
        "digest_status": text_value("digest_status"),
        "compile_status": text_value("compile_status"),
        "errors": errors,
        "conflicts": conflicts,
        "dry_run": raw.get("dry_run") is True,
    }


def _prune_manual_records(
    records: Iterable[object], *, now: datetime | None = None
) -> list[dict]:
    """归一化、去重、按 30 天保留窗口与条数上限裁剪立即运行记录。"""
    moment = _shanghai(now)
    cutoff = moment.date() - timedelta(days=RECORD_RETENTION_DAYS)
    kept: list[dict] = []
    seen: dict[str, int] = {}
    for raw in records or []:
        record = _normalize_manual_record(raw)
        if record is None:
            continue
        started = _parse_iso(record.get("started_at")) or _parse_iso(
            record.get("finished_at")
        )
        if started is not None and started.date() < cutoff:
            continue
        key = record["id"]
        if key in seen:
            kept[seen[key]] = record
        else:
            seen[key] = len(kept)
            kept.append(record)
    kept.sort(
        key=lambda item: (
            item.get("started_at") or "",
            item.get("finished_at") or "",
            item.get("id") or "",
        )
    )
    if len(kept) > MANUAL_RECORDS_MAX:
        kept = kept[-MANUAL_RECORDS_MAX:]
    return kept


def _normalize_archived_record(raw) -> dict | None:
    """归一化一条归档记录；损坏到无法识别目标日期的条目返回 ``None``。"""
    if not isinstance(raw, dict):
        return None
    raw_archived_at = raw.get("archived_at")
    archived_at = raw_archived_at if isinstance(raw_archived_at, str) else ""
    raw_reason = raw.get("archive_reason")
    reason = raw_reason if isinstance(raw_reason, str) else ""
    if not archived_at and not any(
        key in raw for key in ("target", "slot_at", "state", "history")
    ):
        return None
    record = _normalize_record(raw)
    if not record["target"] and not archived_at:
        return None
    record["archived_at"] = archived_at
    record["archive_reason"] = reason
    return record


def _prune_archived_targets(
    records: Iterable[object], *, now: datetime | None = None
) -> list[dict]:
    """归一化归档记录并按 30 天保留窗口与条数上限裁剪最旧记录。"""
    moment = _shanghai(now)
    cutoff = moment.date() - timedelta(days=RECORD_RETENTION_DAYS)
    kept: list[dict] = []
    for raw in records or []:
        record = _normalize_archived_record(raw)
        if record is None:
            continue
        archived_at = _parse_iso(record.get("archived_at"))
        if archived_at is not None and archived_at.date() < cutoff:
            continue
        kept.append(record)
    kept.sort(
        key=lambda item: (
            str(item.get("archived_at") or ""),
            str(item.get("target") or ""),
        )
    )
    if len(kept) > ARCHIVED_TARGETS_MAX:
        kept = kept[-ARCHIVED_TARGETS_MAX:]
    return kept


def _state_from_data(data: dict) -> dict:
    state = _empty_state()
    state["version"] = _as_int(data.get("version"), STATE_VERSION)
    if isinstance(data.get("fingerprint"), str):
        state["fingerprint"] = data["fingerprint"]
    if isinstance(data.get("anchor"), str):
        state["anchor"] = data["anchor"]
    for field_name in ("last_success", "last_catchup"):
        if isinstance(data.get(field_name), dict):
            state[field_name] = data[field_name]
    raw_targets = data.get("targets")
    if isinstance(raw_targets, dict):
        for key, raw in raw_targets.items():
            if not isinstance(raw, dict):
                continue
            record = _normalize_record(raw)
            if not record["target"]:
                record["target"] = str(key)
            state["targets"][str(key)] = record
    raw_archived = data.get("archived_targets")
    if isinstance(raw_archived, list):
        for raw in raw_archived:
            record = _normalize_archived_record(raw)
            if record is None:
                continue
            state["archived_targets"].append(record)
    raw_manual = data.get("manual_records")
    if isinstance(raw_manual, list):
        seen_manual: set[str] = set()
        for raw in raw_manual:
            record = _normalize_manual_record(raw)
            if record is None or record["id"] in seen_manual:
                continue
            seen_manual.add(record["id"])
            state["manual_records"].append(record)
    return state


def load_state(path: Path | None = None) -> dict:
    """读取执行记录；文件不存在或损坏时返回空状态（不让调度器因此卡死）。"""
    target = _state_path(path)
    if not target.is_file():
        return _empty_state()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return _empty_state()
    if not isinstance(data, dict):
        return _empty_state()
    return _state_from_data(data)


def _load_state_strict(path: Path) -> dict:
    """读取执行记录；文件损坏时抛 ``ScheduleError``，用于重置前避免覆盖数据。"""
    if not path.is_file():
        return _empty_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ScheduleError(
            f"执行记录文件损坏或不可读，未重置规划状态：{path}（{exc}）"
        ) from exc
    if not isinstance(data, dict):
        raise ScheduleError(f"执行记录文件格式异常，未重置规划状态：{path}")
    return _state_from_data(data)


def save_state(
    state: dict,
    path: Path | None = None,
    *,
    now: datetime | None = None,
    prune_manual: bool = True,
) -> Path:
    """原子写入执行记录（临时文件 + ``os.replace``，权限 0600）。"""
    target = _state_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if prune_manual and "manual_records" in state:
        state["manual_records"] = _prune_manual_records(
            state.get("manual_records") or [], now=now
        )
    if "archived_targets" in state:
        state["archived_targets"] = _prune_archived_targets(
            state.get("archived_targets") or [], now=now
        )
    payload = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    fd, staging = tempfile.mkstemp(
        dir=target.parent, prefix=".schedule-state.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
        try:
            os.chmod(staging, 0o600)
        except OSError:
            pass
        os.replace(staging, target)
    except BaseException:
        try:
            os.unlink(staging)
        except OSError:
            pass
        raise
    return target


def _last_run_path(path: Path | None = None) -> Path:
    return Path(path) if path is not None else schedule_last_run_path()


def _limit_last_run_errors(errors: Iterable[object]) -> list[str]:
    limited: list[str] = []
    for raw in errors:
        if len(limited) >= LAST_RUN_ERRORS_MAX:
            break
        text = "" if raw is None else str(raw)
        limited.append(text[:LAST_RUN_ERROR_CHARS])
    return limited


def _limit_last_run_conflicts(conflicts: Iterable[object]) -> list[str]:
    limited: list[str] = []
    for raw in conflicts:
        if len(limited) >= LAST_RUN_CONFLICTS_MAX:
            break
        limited.append("" if raw is None else str(raw))
    return limited


def build_last_run(
    result: RunResult, *, started_at: datetime, finished_at: datetime
) -> dict:
    """把一次执行结果组装成固定结构的最近执行摘要。"""
    trigger = result.trigger or TRIGGER_NOW
    return {
        "version": LAST_RUN_VERSION,
        "started_at": _iso(started_at),
        "finished_at": _iso(finished_at),
        "date": result.day.isoformat(),
        "target": result.target,
        "trigger": trigger,
        "trigger_label": TRIGGER_LABELS.get(trigger, trigger),
        "exit_code": int(result.exit_code),
        "sources": {str(key): str(value) for key, value in result.sources.items()},
        "reused_sources": _normalize_reused_sources(result.reused_sources),
        "digest_status": str(result.digest_status),
        "compile_status": str(result.compile_status),
        "errors": _limit_last_run_errors(result.errors),
        "conflicts": _limit_last_run_conflicts(result.conflicts),
    }


def save_last_run(payload: dict, path: Path | None = None) -> Path:
    """原子写入最近一次执行摘要（同目录临时文件 + ``os.replace``，权限 0600）。"""
    target = _last_run_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, staging = tempfile.mkstemp(
        dir=target.parent, prefix=".schedule-last-run.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        try:
            os.chmod(staging, 0o600)
        except OSError:
            pass
        os.replace(staging, target)
    except BaseException:
        try:
            os.unlink(staging)
        except OSError:
            pass
        raise
    return target


def _normalize_last_run(data: dict) -> dict | None:
    known = {
        "version",
        "started_at",
        "finished_at",
        "date",
        "target",
        "trigger",
        "trigger_label",
        "exit_code",
        "sources",
        "reused_sources",
        "digest_status",
        "compile_status",
        "errors",
        "conflicts",
    }
    if not any(key in data for key in known):
        return None

    def text_value(key: str) -> str:
        value = data.get(key)
        return value if isinstance(value, str) else ""

    version = data.get("version")
    if not isinstance(version, int) or isinstance(version, bool):
        version = LAST_RUN_VERSION
    exit_code = data.get("exit_code")
    if not isinstance(exit_code, int) or isinstance(exit_code, bool):
        exit_code = None
    raw_sources = data.get("sources")
    sources: dict[str, str] = {}
    if isinstance(raw_sources, dict):
        for key, value in raw_sources.items():
            if isinstance(key, str) and isinstance(value, str):
                sources[key] = value
    raw_reused = data.get("reused_sources")
    if isinstance(raw_reused, list):
        reused_sources = _normalize_reused_sources(raw_reused)
    else:
        reused_sources = sorted(
            key for key, value in sources.items() if value == "reused"
        )
    raw_errors = data.get("errors")
    errors = (
        _limit_last_run_errors(item for item in raw_errors if isinstance(item, str))
        if isinstance(raw_errors, list)
        else []
    )
    raw_conflicts = data.get("conflicts")
    conflicts = (
        _limit_last_run_conflicts(
            item for item in raw_conflicts if isinstance(item, str)
        )
        if isinstance(raw_conflicts, list)
        else []
    )
    return {
        "version": version,
        "started_at": text_value("started_at"),
        "finished_at": text_value("finished_at"),
        "date": text_value("date"),
        "target": text_value("target"),
        "trigger": text_value("trigger"),
        "trigger_label": text_value("trigger_label"),
        "exit_code": exit_code,
        "sources": sources,
        "reused_sources": reused_sources,
        "digest_status": text_value("digest_status"),
        "compile_status": text_value("compile_status"),
        "errors": errors,
        "conflicts": conflicts,
    }


def load_last_run(path: Path | None = None) -> dict | None:
    """读取最近执行摘要；文件不存在、损坏或顶层不是对象时返回 ``None``。"""
    target = _last_run_path(path)
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return _normalize_last_run(data)


def notifications_preference_path() -> Path:
    """应用偏好的共享文件：与 ``schedule.json`` 同目录，仅含布尔开关。"""
    return user_config_path().parent / NOTIFICATIONS_FILE_NAME


def _macos_notifications_enabled(path: Path | None = None) -> bool:
    """CLI 侧 fail-closed：文件缺失、损坏或 ``enabled`` 不是布尔 true 一律视为关闭。"""
    target = path if path is not None else notifications_preference_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    except Exception:  # noqa: BLE001 - 任何读取异常都按关闭处理
        return False
    if not isinstance(data, dict):
        return False
    return data.get("enabled") is True


def _macos_notify_wake_platform() -> str:
    return sys.platform


def _macos_notify_wake_stdout_is_tty() -> bool:
    try:
        return bool(sys.stdout.isatty())
    except Exception:  # noqa: BLE001 - 无法判断是否交互时保守不唤醒
        return True


def _maybe_macos_notify_wake(
    *,
    platform: str | None = None,
    disabled_by_env: bool | None = None,
    stdout_is_tty: bool | None = None,
    preference_path: Path | None = None,
    open_bin: str | None = None,
    url: str | None = None,
    runner: Callable[[Sequence[str]], object] | None = None,
) -> bool:
    """macOS 后台通知的旁路唤醒；所有失败都静默吞掉，不改变调用方行为。

    条件：darwin、共享偏好明确 enabled、非 App 子进程、非交互 TTY。
    只执行固定 ``/usr/bin/open -g -j chatsift://schedule/result``，不带任何业务数据。
    """
    try:
        current_platform = platform if platform is not None else _macos_notify_wake_platform()
        if current_platform != "darwin":
            return False
        if disabled_by_env is not None:
            disabled = disabled_by_env
        else:
            disabled = bool(os.environ.get(MACOS_NOTIFY_WAKE_DISABLE_ENV))
        if disabled:
            return False
        is_tty = stdout_is_tty if stdout_is_tty is not None else _macos_notify_wake_stdout_is_tty()
        if is_tty:
            return False
        if not _macos_notifications_enabled(preference_path):
            return False
        argv = [
            open_bin if open_bin is not None else MACOS_NOTIFY_WAKE_BIN,
            "-g",
            "-j",
            url if url is not None else MACOS_NOTIFY_WAKE_URL,
        ]
        if runner is not None:
            runner(argv)
            return True
        subprocess.run(
            argv,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=MACOS_NOTIFY_WAKE_TIMEOUT_SECONDS,
            close_fds=True,
        )
        return True
    except Exception:  # noqa: BLE001 - 通知旁路不能影响任务结果与输出
        return False


def _record_last_run(
    result: RunResult,
    *,
    started_at: datetime,
    finished_at: datetime,
    emit: Callable[[str], None],
) -> bool:
    """写摘要失败只警告，不影响本次执行结果与退出码。

    摘要成功落盘后才触发 macOS 后台通知唤醒；唤醒失败静默忽略。
    """
    try:
        payload = build_last_run(result, started_at=started_at, finished_at=finished_at)
        save_last_run(payload)
    except Exception as exc:  # noqa: BLE001 - 摘要故障不能改变任务结果
        try:
            emit(f"最近执行摘要写入失败：{exc}")
        except Exception:  # noqa: BLE001
            pass
        return False
    try:
        _maybe_macos_notify_wake()
    except Exception:  # noqa: BLE001
        pass
    return True


def schedule_fingerprint(schedule: Schedule) -> str:
    """配置指纹：时间 / target / 来源 / 模型 / pipeline 变化时重置补跑起点。"""
    return json.dumps(
        {
            "time": schedule.time,
            "target": schedule.target,
            "sources": list(schedule.sources),
            "model": schedule.model,
            "pipeline": schedule.pipeline,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def _anchor_of(state: dict) -> datetime | None:
    return _parse_iso(state.get("anchor"))


def _prepare_state(
    schedule: Schedule,
    *,
    now: datetime | None = None,
    config_path: Path | None = None,
    state_path: Path | None = None,
) -> tuple[dict, bool]:
    """同步配置指纹与 anchor；返回 ``(state, 是否老用户首次升级引导)``。

    * 配置变化：重置 ``anchor = now``，不追溯配置变化前的时段；
    * 首次生成状态文件：以 ``schedule.json`` 的修改时间为起点；若这份配置
      已存在超过 1 小时（升级前未记录过状态），返回 ``legacy=True``，让补跑
      规划对已有总结文件的目标日只记 ``preexisting`` 而不重跑。
    """
    moment = _shanghai(now)
    state = load_state(state_path)
    fingerprint = schedule_fingerprint(schedule)
    legacy = False
    anchor = _anchor_of(state)
    if anchor is None:
        config = Path(config_path) if config_path is not None else schedule_config_path()
        mtime: datetime | None = None
        try:
            mtime = datetime.fromtimestamp(config.stat().st_mtime, tz=TZ)
        except OSError:
            mtime = None
        if mtime is not None and mtime <= moment:
            anchor = mtime
            legacy = (moment - mtime) > timedelta(hours=1)
        else:
            anchor = moment
        state["anchor"] = _iso(anchor)
        state["fingerprint"] = fingerprint
    elif state.get("fingerprint") != fingerprint:
        state["anchor"] = _iso(moment)
        state["fingerprint"] = fingerprint
    elif not state.get("fingerprint"):
        state["fingerprint"] = fingerprint
    state["version"] = STATE_VERSION
    return state, legacy


@contextmanager
def schedule_lock(
    *,
    blocking: bool = False,
    path: Path | None = None,
    state_path: Path | None = None,
) -> Iterator[bool]:
    """跨进程独占锁；yield 是否拿到锁。

    兼容旧接口：统一转发到公共操作锁（``config.operation_lock_path()``），
    不再使用 ``schedule-state.lock``；``state_path`` 仅保留参数兼容。
    默认非阻塞：拿不到说明已有任务在跑，调用方应跳过本次触发。
    进程被终止时内核自动释放锁，不会留下死锁。
    """
    del state_path
    lock_path = Path(path) if path is not None else schedule_lock_path()
    with operation_lock(lock_path, blocking=blocking) as acquired:
        yield acquired


@contextmanager
def _schedule_operation_lock(
    *, state_path: Path | None = None
) -> Iterator[bool]:
    """调度入口包装：只把拿锁阶段的系统错误转成 ``ScheduleError``。"""
    try:
        ctx = schedule_lock(state_path=state_path, blocking=False)
        acquired = ctx.__enter__()
    except (OperationLockError, OSError) as exc:
        raise ScheduleError(f"无法获取执行锁：{exc}") from exc
    try:
        yield acquired
    except BaseException:
        ctx.__exit__(*sys.exc_info())
        raise
    else:
        ctx.__exit__(None, None, None)


# ---------------------------------------------------------------- 日期与下一次执行


def _shanghai(now: datetime | None = None) -> datetime:
    """统一到 Asia/Shanghai；naive 时间按上海时区理解。"""
    if now is None:
        return datetime.now(TZ)
    if now.tzinfo is None:
        return now.replace(tzinfo=TZ)
    return now.astimezone(TZ)


def resolve_target(target: str, now: datetime | None = None) -> date:
    """按 target 规则算出这次要总结哪一天。"""
    moment = _shanghai(now)
    if target == TARGET_TODAY:
        return moment.date()
    if target == TARGET_YESTERDAY:
        return moment.date() - timedelta(days=1)
    raise ValueError(f"未知的 target：{target}")


def next_run(schedule: Schedule, now: datetime | None = None) -> datetime:
    """下一次触发的上海本地时间（严格晚于 ``now``）。"""
    moment = _shanghai(now)
    hour, minute = parse_time(schedule.time)
    candidate = moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= moment:
        candidate += timedelta(days=1)
    return candidate


def next_target(schedule: Schedule, now: datetime | None = None) -> date:
    """下一次触发时会总结哪一天。"""
    return resolve_target(schedule.target, now=next_run(schedule, now))


# ---------------------------------------------------------------- 调度器落点与命令


def platform_name() -> str:
    if sys.platform == "darwin":
        return "launchd"
    if sys.platform.startswith("linux"):
        return "cron"
    return sys.platform


def launch_agents_dir() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def plist_path() -> Path:
    return launch_agents_dir() / f"{LABEL}.plist"


def scheduler_path() -> str:
    if sys.platform == "darwin":
        return str(plist_path())
    if sys.platform.startswith("linux"):
        return "crontab"
    return ""


def sift_command() -> list[str]:
    """解析出启动 ``sift`` 的命令前缀（launchd / cron 都按它写）。"""
    exe = shutil.which("sift")
    if exe:
        return [exe]
    root = Path(__file__).resolve().parents[2]
    venv_sift = root / ".venv" / "bin" / "sift"
    if venv_sift.is_file():
        return [str(venv_sift)]
    return [sys.executable, "-m", "chatsift"]


def job_path_env(raw_path: str | None = None) -> str:
    """定时任务子进程的 PATH：保留当前 PATH，再补常见的本机安装目录。"""
    source = os.getenv("PATH", "") if raw_path is None else raw_path
    parts: list[str] = []
    for item in source.split(":"):
        if item and item not in parts:
            parts.append(item)
    extras = (
        str(Path.home() / ".local" / "bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    )
    for item in extras:
        if item not in parts:
            parts.append(item)
    return ":".join(parts)


def _job_environment(env_path: str | None = None) -> dict[str, str]:
    env = {"PATH": job_path_env(env_path)}
    for key in _ENV_PASSTHROUGH:
        value = os.getenv(key)
        if value:
            env[key] = value
    return env


def launchd_payload(
    schedule: Schedule,
    *,
    program_arguments: Sequence[str] | None = None,
    log_path: Path | str | None = None,
    env_path: str | None = None,
) -> dict:
    """生成 launchd plist 的数据结构（纯函数，方便测试）。"""
    hour, minute = parse_time(schedule.time)
    args = list(program_arguments or [*sift_command(), "schedule", "run"])
    log = str(log_path if log_path is not None else schedule_log_path())
    return {
        "Label": LABEL,
        "ProgramArguments": args,
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        # 到点精确触发之外，再用心跳与登录/加载时检查补上休眠、关机、未登录期间漏掉的时段
        "StartInterval": HEARTBEAT_SECONDS,
        "RunAtLoad": True,
        "WorkingDirectory": str(Path.home()),
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "EnvironmentVariables": _job_environment(env_path),
    }


def render_launchd_plist(
    schedule: Schedule,
    *,
    program_arguments: Sequence[str] | None = None,
    log_path: Path | str | None = None,
    env_path: str | None = None,
) -> str:
    payload = launchd_payload(
        schedule,
        program_arguments=program_arguments,
        log_path=log_path,
        env_path=env_path,
    )
    return plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=False).decode("utf-8")


def _cron_command(
    *,
    program_arguments: Sequence[str] | None = None,
    log_path: Path | str | None = None,
    env_path: str | None = None,
) -> str:
    args = list(program_arguments or [*sift_command(), "schedule", "run"])
    command = " ".join(shlex.quote(part) for part in args)
    log = shlex.quote(str(log_path if log_path is not None else schedule_log_path()))
    path = shlex.quote(job_path_env(env_path))
    return f"PATH={path} {command} >> {log} 2>&1"


def cron_entries(
    schedule: Schedule,
    *,
    program_arguments: Sequence[str] | None = None,
    log_path: Path | str | None = None,
    env_path: str | None = None,
) -> list[str]:
    """生成 crontab 托管块里的所有行：准点行 + 每 15 分钟心跳行。"""
    hour, minute = parse_time(schedule.time)
    command = _cron_command(
        program_arguments=program_arguments,
        log_path=log_path,
        env_path=env_path,
    )
    return [
        f"{minute} {hour} * * * {command}",
        f"*/{HEARTBEAT_MINUTES} * * * * {command}",
    ]


def cron_line(
    schedule: Schedule,
    *,
    program_arguments: Sequence[str] | None = None,
    log_path: Path | str | None = None,
    env_path: str | None = None,
) -> str:
    """生成 crontab 里准点触发的那一行（心跳行见 ``cron_entries``）。"""
    return cron_entries(
        schedule,
        program_arguments=program_arguments,
        log_path=log_path,
        env_path=env_path,
    )[0]


def merge_crontab(existing: str, entry: str | None) -> str:
    """在现有 crontab 文本里替换（或移除）chatsift 托管块，其他行原样保留。"""
    kept: list[str] = []
    inside = False
    for raw in existing.splitlines():
        stripped = raw.strip()
        if stripped == CRON_BEGIN:
            inside = True
            continue
        if inside:
            if stripped == CRON_END:
                inside = False
            continue
        kept.append(raw)
    while kept and not kept[-1].strip():
        kept.pop()
    if entry:
        if kept:
            kept.append("")
        kept.extend([CRON_BEGIN, entry, CRON_END])
    return "\n".join(kept) + ("\n" if kept else "")


# ---------------------------------------------------------------- 安装 / 移除


@dataclass
class InstallResult:
    """一次安装 / 移除的结果。"""

    backend: str
    path: str
    changed: bool
    content: str = ""
    dry_run: bool = False
    messages: list[str] = field(default_factory=list)


def _run_command(runner, args: Sequence[str], **kwargs):
    try:
        return runner(list(args), **kwargs)
    except OSError as exc:
        raise ScheduleError(f"无法运行 {args[0]}：{exc}") from exc


def _install_launchd(
    schedule: Schedule, *, dry_run: bool, runner
) -> InstallResult:
    path = plist_path()
    content = render_launchd_plist(schedule)
    old = path.read_text(encoding="utf-8") if path.is_file() else None
    changed = old != content
    if dry_run:
        return InstallResult("launchd", str(path), changed, content, True)

    log = schedule_log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        _backup_config(path)
        path.write_text(content, encoding="utf-8")

    uid = os.getuid()
    # 先卸载旧定义（没装过会返回非 0，忽略），再按新 plist 注册
    _run_command(
        runner,
        ["launchctl", "bootout", f"gui/{uid}/{LABEL}"],
        capture_output=True,
        text=True,
    )
    result = _run_command(
        runner,
        ["launchctl", "bootstrap", f"gui/{uid}", str(path)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        fallback = _run_command(
            runner, ["launchctl", "load", "-w", str(path)], capture_output=True, text=True
        )
        if fallback.returncode != 0:
            detail = (result.stderr or fallback.stderr or "").strip()
            raise ScheduleError(f"注册 launchd 定时任务失败：{detail or 'launchctl 返回非零'}")
    return InstallResult(
        "launchd",
        str(path),
        changed,
        content,
        False,
        [f"launchd 已加载：{path}"],
    )


def _read_crontab(runner) -> str:
    result = _run_command(runner, ["crontab", "-l"], capture_output=True, text=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").lower()
        if "no crontab" in detail:
            return ""
        raise ScheduleError(f"读取 crontab 失败：{(result.stderr or '').strip()}")
    return result.stdout or ""


def _install_cron(schedule: Schedule, *, dry_run: bool, runner) -> InstallResult:
    entries = "\n".join(cron_entries(schedule))
    existing = _read_crontab(runner) if not dry_run else ""
    content = merge_crontab(existing, entries)
    if dry_run:
        return InstallResult("cron", "crontab", True, entries, True)
    log = schedule_log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    if content != existing:
        result = _run_command(
            runner, ["crontab", "-"], input=content, capture_output=True, text=True
        )
        if result.returncode != 0:
            raise ScheduleError(f"写入 crontab 失败：{(result.stderr or '').strip()}")
    return InstallResult(
        "cron", "crontab", content != existing, entries, False, ["crontab 已更新"]
    )


def install(
    schedule: Schedule,
    *,
    dry_run: bool = False,
    runner=None,
) -> InstallResult:
    """把定时任务注册到系统调度器（覆盖旧定义）。"""
    runner = runner or subprocess.run
    if sys.platform == "darwin":
        return _install_launchd(schedule, dry_run=dry_run, runner=runner)
    if sys.platform.startswith("linux"):
        return _install_cron(schedule, dry_run=dry_run, runner=runner)
    raise ScheduleError(
        f"当前系统（{sys.platform}）暂不支持定时任务：只支持 macOS（launchd）与 Linux（cron）"
    )


def _uninstall_launchd(*, dry_run: bool, runner) -> bool:
    path = plist_path()
    existed = path.is_file()
    if dry_run:
        return existed
    uid = os.getuid()
    _run_command(
        runner,
        ["launchctl", "bootout", f"gui/{uid}/{LABEL}"],
        capture_output=True,
        text=True,
    )
    if existed:
        _backup_config(path)
        path.unlink()
    return existed


def _uninstall_cron(*, dry_run: bool, runner) -> bool:
    existing = _read_crontab(runner)
    content = merge_crontab(existing, None)
    changed = content != existing
    if dry_run or not changed:
        return changed
    result = _run_command(
        runner, ["crontab", "-"], input=content, capture_output=True, text=True
    )
    if result.returncode != 0:
        raise ScheduleError(f"写入 crontab 失败：{(result.stderr or '').strip()}")
    return True


def uninstall(*, dry_run: bool = False, runner=None) -> bool:
    """从系统调度器移除定时任务（保留 schedule.json）。返回是否真的有改动。"""
    runner = runner or subprocess.run
    if sys.platform == "darwin":
        return _uninstall_launchd(dry_run=dry_run, runner=runner)
    if sys.platform.startswith("linux"):
        return _uninstall_cron(dry_run=dry_run, runner=runner)
    raise ScheduleError(
        f"当前系统（{sys.platform}）暂不支持定时任务：只支持 macOS（launchd）与 Linux（cron）"
    )


def is_installed() -> bool:
    """系统调度器里是否已有 chatsift 定时任务（只读，不执行写操作）。"""
    if sys.platform == "darwin":
        return plist_path().is_file()
    if sys.platform.startswith("linux"):
        try:
            result = subprocess.run(
                ["crontab", "-l"], capture_output=True, text=True, check=False
            )
        except OSError:
            return False
        return CRON_BEGIN in (result.stdout or "")
    return False


def heartbeat_installed() -> bool:
    """已安装的系统调度是否包含补跑心跳（旧版 plist / crontab 没有）。"""
    if sys.platform == "darwin":
        try:
            data = plistlib.loads(plist_path().read_bytes())
        except (OSError, plistlib.InvalidFileException, ValueError):
            return False
        interval = data.get("StartInterval")
        return isinstance(interval, int) and interval > 0
    if sys.platform.startswith("linux"):
        try:
            result = subprocess.run(
                ["crontab", "-l"], capture_output=True, text=True, check=False
            )
        except OSError:
            return False
        if result.returncode != 0:
            return False
        inside = False
        for raw in (result.stdout or "").splitlines():
            stripped = raw.strip()
            if stripped == CRON_BEGIN:
                inside = True
                continue
            if stripped == CRON_END:
                inside = False
                continue
            if inside and stripped.startswith(f"*/{HEARTBEAT_MINUTES} * * * *"):
                return True
        return False
    return False


# ---------------------------------------------------------------- 状态与计划


def format_schedule(schedule: Schedule) -> list[str]:
    """把一份配置压成几行中文说明（CLI / TUI / 体检共用）。"""
    steps = "总结 → 汇总 → 编译 Wiki" if schedule.pipeline else "仅总结，不汇总 / 编译"
    return [
        f"执行时间：每天 {schedule.time}（{TZ_NAME}）",
        f"总结日期：{TARGET_LABELS[schedule.target]}",
        f"总结来源：{'、'.join(schedule.sources)}",
        f"运行步骤：{steps}",
    ]


def status_payload(now: datetime | None = None) -> dict:
    """给 CLI ``--json`` 与桌面端用的完整状态。"""
    payload: dict = {
        "configured": False,
        "enabled": False,
        "installed": False,
        "catch_up_installed": False,
        "platform": platform_name(),
        "scheduler_path": scheduler_path(),
        "log_path": str(schedule_log_path()),
        "config_path": str(schedule_config_path()),
        "state_path": str(schedule_state_path()),
        "last_run_path": str(schedule_last_run_path()),
        "last_run": load_last_run(),
        "timezone": TZ_NAME,
        "records": history_records(now=now),
        "manual_records": manual_records(now=now),
        "archived_records": archived_records(now=now),
        "preflight": [],
    }
    try:
        schedule = load_schedule()
    except ScheduleError as exc:
        payload["error"] = str(exc)
        return payload
    try:
        installed = is_installed()
    except Exception:  # noqa: BLE001 - 状态查询失败不该把整个命令打挂
        installed = False
    try:
        catch_up_installed = heartbeat_installed() if installed else False
    except Exception:  # noqa: BLE001
        catch_up_installed = False
    payload["installed"] = installed
    payload["catch_up_installed"] = catch_up_installed
    if schedule is None:
        return payload

    try:
        payload["preflight"] = [issue.to_dict() for issue in preflight(schedule)]
    except Exception as exc:  # noqa: BLE001 - 状态查询不该因探测异常打挂
        payload["preflight"] = [
            PreflightIssue(
                PREFLIGHT_PROBE_ERROR,
                f"启用前检查失败：{exc}",
                "稍后重试，或在终端运行 sift schedule preflight 复查",
            ).to_dict()
        ]

    next_at = next_run(schedule, now)
    payload.update(
        {
            "configured": True,
            "enabled": schedule.enabled,
            "time": schedule.time,
            "target": schedule.target,
            "target_label": TARGET_LABELS[schedule.target],
            "sources": list(schedule.sources),
            "model": schedule.model,
            "pipeline": schedule.pipeline,
            "next_run": next_at.isoformat(timespec="minutes"),
            "next_target": resolve_target(schedule.target, next_at).isoformat(),
        }
    )
    return payload


def _last_attempt(record: dict | None) -> dict | None:
    if not isinstance(record, dict):
        return None
    history = record.get("history")
    if not isinstance(history, list) or not history:
        return None
    last = history[-1]
    return last if isinstance(last, dict) else None


def _source_fingerprint(source: str, day: date) -> str | None:
    """当天来源会话素材的稳定指纹；读取失败返回 None（视为无法确认未变化）。"""
    try:
        materials = summarize.collect.extract(source, day)
    except Exception:  # noqa: BLE001 - 会话读取异常不拖垮复用判定
        return None
    text = getattr(materials, "text", None)
    if not isinstance(text, str):
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def reusable_sources(
    schedule: Schedule, target: date, previous_attempt: dict | None
) -> set[str]:
    """上次已成功且每日笔记仍存在、可读、非空的来源可复用。

    若上次 attempt 记录了来源会话指纹，则只有当前会话素材指纹仍一致才复用；
    旧 state 无指纹时保持原有复用行为（向后兼容）。
    """
    if not isinstance(previous_attempt, dict):
        return set()
    raw_sources = previous_attempt.get("sources")
    if not isinstance(raw_sources, dict):
        return set()
    previous_fps = previous_attempt.get("source_fingerprints")
    previous_fps = (
        previous_fps if isinstance(previous_fps, dict) else {}
    )
    reusable: set[str] = set()
    for source in schedule.sources:
        if raw_sources.get(source) not in ("ok", "reused"):
            continue
        try:
            path = note_path(target, source)
            with path.open("rb") as handle:
                non_empty = bool(handle.read(1))
        except (OSError, SystemExit):
            continue
        except Exception:  # noqa: BLE001 - 路径 / 元数据异常按不可复用处理
            continue
        if not non_empty:
            continue
        recorded = previous_fps.get(source)
        if isinstance(recorded, str):
            current = _source_fingerprint(source, target)
            if current is None or current != recorded:
                continue
        reusable.add(source)
    return reusable


def plan_commands(
    schedule: Schedule,
    day: date,
    *,
    skip_sources: Iterable[str] | None = None,
) -> list[list[str]]:
    """这次定时任务会依次执行的等价 sift 命令（展示 / dry-run 用）。"""
    iso = day.isoformat()
    skipped = set(skip_sources or ())
    commands: list[list[str]] = []
    for source in schedule.sources:
        if source in skipped:
            continue
        cmd = ["sift", "summarize", "--source", source, "--date", iso]
        if schedule.model:
            cmd += ["--model", schedule.model]
        commands.append(cmd)
    if schedule.pipeline:
        commands.append(["sift", "digest", "--date", iso])
        commands.append(["sift", "compile", "--date", iso])
    return commands


# ---------------------------------------------------------------- 执行一次


@dataclass
class RunResult:
    """定时任务一次执行的结果。"""

    day: date
    target: str
    sources: dict[str, str] = field(default_factory=dict)
    digest_status: str = "skipped"
    compile_status: str = "skipped"
    errors: list[str] = field(default_factory=list)
    planned: list[list[str]] = field(default_factory=list)
    reused_sources: list[str] = field(default_factory=list)
    source_fingerprints: dict[str, str] = field(default_factory=dict)
    exit_code: int = 0
    dry_run: bool = False
    trigger: str = ""
    conflicts: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DueSlot:
    """一个到点或漏跑待补的时段。"""

    slot_at: datetime
    day: date
    trigger: str


@dataclass
class TickResult:
    """一次调度入口（含补跑 / 重试）的结果。"""

    due: list[DueSlot] = field(default_factory=list)
    results: list[RunResult] = field(default_factory=list)
    exit_code: int = 0
    dry_run: bool = False
    busy: bool = False


def _has_notes(day: date) -> bool:
    try:
        folder = day_dir(day)
    except SystemExit:
        return False
    return folder.is_dir() and any(folder.glob("*.md"))


def _error_text(exc: BaseException) -> str:
    if isinstance(exc, SystemExit):
        return str(exc.code) if exc.code is not None else "退出"
    return str(exc)


# ---------------------------------------------------------------- 补跑规划与执行


def _format_delay(delta: timedelta) -> str:
    seconds = max(0, int(delta.total_seconds()))
    if seconds >= 86400:
        days, rest = divmod(seconds, 86400)
        hours, rest = divmod(rest, 3600)
        minutes = rest // 60
        return f"{days} 天 {hours} 小时 {minutes} 分钟"
    if seconds >= 3600:
        hours, rest = divmod(seconds, 3600)
        return f"{hours} 小时 {rest // 60} 分钟"
    if seconds >= 60:
        return f"{seconds // 60} 分钟"
    return f"{seconds} 秒"


def _new_record(slot_at: datetime | None, target: date) -> dict:
    return {
        "slot_at": _iso(slot_at) if slot_at is not None else None,
        "target": target.isoformat(),
        "state": "failed",
        "auto_attempts": 0,
        "attempts_total": 0,
        "history": [],
        "last_error": "",
        "updated_at": "",
    }


def plan_due(
    schedule: Schedule,
    state: dict,
    now: datetime | None = None,
    *,
    legacy_bootstrap: bool = False,
) -> list[DueSlot]:
    """计算当前需要执行的时段，并维护状态里的跳过 / 已有 / 过期记录。

    * 只用原定执行时间 ``slot_at`` 计算目标日期，跨午夜补跑不会算错天；
    * 窗口外且从未执行的时段记 ``missed_window``（可一键重跑），不自动执行；
    * 已失败且还有自动重试次数、仍在窗口内的时段排入 ``retry``；
    * 上次进程中断残留的 ``running`` 在持有锁时视为失效，按失败处理。
    """
    moment = _shanghai(now)
    anchor = _anchor_of(state) or moment
    hour, minute = parse_time(schedule.time)
    targets = state.setdefault("targets", {})

    # 清理过期记录
    cutoff = moment.date() - timedelta(days=RECORD_RETENTION_DAYS)
    for key in list(targets):
        try:
            day = date.fromisoformat(key)
        except ValueError:
            continue
        if day < cutoff:
            targets.pop(key, None)

    due: list[DueSlot] = []
    seen: set[str] = set()
    retention_start = moment.date() - timedelta(days=RECORD_RETENTION_DAYS - 1)
    start_day = max(anchor.date(), retention_start)
    window = timedelta(days=CATCH_UP_WINDOW_DAYS)
    cur = start_day
    while cur <= moment.date():
        slot_at = datetime.combine(cur, dt_time(hour, minute), tzinfo=TZ)
        cur += timedelta(days=1)
        if slot_at < anchor or slot_at > moment:
            continue
        target_day = resolve_target(schedule.target, slot_at)
        key = target_day.isoformat()
        if key in seen:
            continue
        record = targets.get(key)
        if record is not None:
            state_value = record.get("state")
            if state_value == "running":
                record["state"] = "failed"
                record["last_error"] = "上次执行被中断（未正常结束）"
                record["updated_at"] = _iso(moment)
                state_value = "failed"
            if state_value in ("ok", "preexisting", "missed_window"):
                continue
            if state_value == "failed":
                if slot_at < moment - window:
                    continue
                if _as_int(record.get("auto_attempts")) >= AUTO_ATTEMPTS_MAX:
                    continue
                due.append(DueSlot(slot_at=slot_at, day=target_day, trigger=TRIGGER_RETRY))
                seen.add(key)
            continue

        if legacy_bootstrap and _has_notes(target_day):
            record = _new_record(slot_at, target_day)
            record["state"] = "preexisting"
            record["updated_at"] = _iso(moment)
            targets[key] = record
            continue
        if slot_at < moment - window:
            record = _new_record(slot_at, target_day)
            record["state"] = "missed_window"
            record["last_error"] = (
                f"超出 {CATCH_UP_WINDOW_DAYS} 天补跑窗口，未自动执行，可手动重跑"
            )
            record["updated_at"] = _iso(moment)
            targets[key] = record
            continue
        trigger = (
            TRIGGER_SCHEDULED
            if moment - slot_at <= timedelta(minutes=HEARTBEAT_MINUTES)
            else TRIGGER_CATCHUP
        )
        due.append(DueSlot(slot_at=slot_at, day=target_day, trigger=trigger))
        seen.add(key)
    return due


def _begin_attempt(
    state: dict,
    *,
    slot_at: datetime | None,
    target_day: date,
    trigger: str,
    started_at: datetime,
) -> dict:
    key = target_day.isoformat()
    record = state.setdefault("targets", {}).get(key)
    if record is None:
        record = _new_record(slot_at, target_day)
    if record.get("slot_at") is None and slot_at is not None:
        record["slot_at"] = _iso(slot_at)
    record["target"] = key
    record["state"] = "running"
    record["updated_at"] = _iso(started_at)
    record["attempts_total"] = _as_int(record.get("attempts_total")) + 1
    if trigger in _AUTO_TRIGGERS:
        record["auto_attempts"] = _as_int(record.get("auto_attempts")) + 1
    attempt = {
        "started_at": _iso(started_at),
        "finished_at": None,
        "trigger": trigger,
        "exit_code": None,
        "sources": {},
        "reused_sources": [],
        "source_fingerprints": {},
        "digest_status": "",
        "compile_status": "",
        "errors": [],
    }
    history = list(record.get("history") or [])
    history.append(attempt)
    record["history"] = history[-ATTEMPT_HISTORY_MAX:]
    state["targets"][key] = record
    return attempt


def _finish_attempt(
    state: dict,
    *,
    target_day: date,
    attempt: dict,
    result: RunResult,
    finished_at: datetime,
) -> None:
    record = state["targets"][target_day.isoformat()]
    attempt["finished_at"] = _iso(finished_at)
    attempt["exit_code"] = result.exit_code
    attempt["sources"] = dict(result.sources)
    attempt["reused_sources"] = list(result.reused_sources)
    attempt["source_fingerprints"] = _normalize_source_fingerprints(
        result.source_fingerprints
    )
    attempt["digest_status"] = result.digest_status
    attempt["compile_status"] = result.compile_status
    attempt["errors"] = list(result.errors)
    if result.exit_code == 0:
        record["state"] = "ok"
        record["last_error"] = ""
    else:
        record["state"] = "failed"
        reason = "；".join(result.errors) if result.errors else f"退出码 {result.exit_code}"
        record["last_error"] = reason
    record["updated_at"] = _iso(finished_at)


def _safe_run(
    schedule: Schedule,
    *,
    day: date,
    now: datetime,
    trigger: str,
    slot_at: datetime | None,
    dry_run: bool,
    emit: Callable[[str], None],
    reuse_sources: Iterable[str] | None = None,
) -> RunResult:
    try:
        return run_scheduled(
            schedule,
            day=day,
            now=now,
            dry_run=dry_run,
            emit=emit,
            trigger=trigger,
            slot_at=slot_at,
            reuse_sources=reuse_sources,
        )
    except Exception as exc:  # noqa: BLE001 - 记录失败原因后继续执行后面的日期
        detail = f"{type(exc).__name__}: {_error_text(exc)}"
        emit(f"  失败：{detail}")
        return RunResult(
            day=day,
            target=schedule.target,
            errors=[detail],
            exit_code=1,
            dry_run=dry_run,
            trigger=trigger,
        )


def run_tick(
    schedule: Schedule,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
    emit: Callable[[str], None] | None = None,
    state_path: Path | None = None,
    config_path: Path | None = None,
) -> TickResult:
    """调度入口：处理到点时段、漏跑补跑与失败的有限重试。

    ``now`` 显式给定时用于测试 / dry-run；实际运行时每个时段重新取当前时间。
    """
    out = emit or print
    fixed = _shanghai(now) if now is not None else None

    def clock() -> datetime:
        return fixed if fixed is not None else _shanghai()

    if not schedule.enabled:
        return TickResult()

    if dry_run:
        state, legacy = _prepare_state(
            schedule, now=clock(), config_path=config_path, state_path=state_path
        )
        due = plan_due(schedule, state, clock(), legacy_bootstrap=legacy)
        results: list[RunResult] = []
        for item in due:
            previous = (
                _last_attempt(state.get("targets", {}).get(item.day.isoformat()))
                if item.trigger == TRIGGER_RETRY
                else None
            )
            reuse_sources = reusable_sources(schedule, item.day, previous)
            result = _safe_run(
                schedule,
                day=item.day,
                now=clock(),
                trigger=item.trigger,
                slot_at=item.slot_at,
                dry_run=True,
                emit=out,
                reuse_sources=reuse_sources,
            )
            results.append(result)
        return TickResult(due=due, results=results, exit_code=0, dry_run=True)

    with _schedule_operation_lock(state_path=state_path) as acquired:
        if not acquired:
            moment = clock()
            out(f"[{moment:%Y-%m-%d %H:%M:%S}] 已有任务正在运行，跳过本次触发")
            return TickResult(busy=True)
        started = clock()
        state, legacy = _prepare_state(
            schedule, now=started, config_path=config_path, state_path=state_path
        )
        due = plan_due(schedule, state, started, legacy_bootstrap=legacy)
        save_state(state, state_path)
        results = []
        for item in due:
            started_at = clock()
            previous = (
                _last_attempt(state.get("targets", {}).get(item.day.isoformat()))
                if item.trigger == TRIGGER_RETRY
                else None
            )
            reuse_sources = reusable_sources(schedule, item.day, previous)
            attempt = _begin_attempt(
                state,
                slot_at=item.slot_at,
                target_day=item.day,
                trigger=item.trigger,
                started_at=started_at,
            )
            save_state(state, state_path)
            result = _safe_run(
                schedule,
                day=item.day,
                now=started_at,
                trigger=item.trigger,
                slot_at=item.slot_at,
                dry_run=False,
                emit=out,
                reuse_sources=reuse_sources,
            )
            finished_at = clock()
            _finish_attempt(
                state,
                target_day=item.day,
                attempt=attempt,
                result=result,
                finished_at=finished_at,
            )
            results.append(result)
            if result.exit_code == 0:
                state["last_success"] = {
                    "target": item.day.isoformat(),
                    "slot_at": _iso(item.slot_at),
                    "at": _iso(finished_at),
                }
            if item.trigger in (TRIGGER_CATCHUP, TRIGGER_RETRY):
                state["last_catchup"] = {
                    "at": _iso(finished_at),
                    "target": item.day.isoformat(),
                    "slot_at": _iso(item.slot_at),
                    "trigger": item.trigger,
                }
            save_state(state, state_path)
        exit_code = 1 if any(result.exit_code for result in results) else 0
        return TickResult(due=due, results=results, exit_code=exit_code)


def retry_target(
    schedule: Schedule,
    day: date,
    *,
    trigger: str = TRIGGER_MANUAL,
    now: datetime | None = None,
    dry_run: bool = False,
    emit: Callable[[str], None] | None = None,
    state_path: Path | None = None,
    config_path: Path | None = None,
    fresh: bool = False,
) -> RunResult:
    """强制重跑指定目标日期：绕过补跑窗口与自动重试上限，记一次手动尝试。"""
    out = emit or print
    fixed = _shanghai(now) if now is not None else None
    key = day.isoformat()
    if dry_run:
        existing = load_state(state_path).get("targets", {}).get(key)
        previous = None if fresh else _last_attempt(existing)
        return _safe_run(
            schedule,
            day=day,
            now=fixed or _shanghai(),
            trigger=trigger,
            slot_at=None,
            dry_run=True,
            emit=out,
            reuse_sources=reusable_sources(schedule, day, previous),
        )
    with _schedule_operation_lock(state_path=state_path) as acquired:
        if not acquired:
            raise ScheduleBusyError(BUSY_MESSAGE)
        started_at = fixed if fixed is not None else _shanghai()
        state, _ = _prepare_state(
            schedule, now=started_at, config_path=config_path, state_path=state_path
        )
        existing = state.setdefault("targets", {}).get(key)
        previous = None if fresh else _last_attempt(existing)
        reuse_sources = reusable_sources(schedule, day, previous)
        slot_at = _parse_iso(existing.get("slot_at")) if existing else None
        attempt = _begin_attempt(
            state,
            slot_at=slot_at,
            target_day=day,
            trigger=trigger,
            started_at=started_at,
        )
        save_state(state, state_path)
        result = _safe_run(
            schedule,
            day=day,
            now=started_at,
            trigger=trigger,
            slot_at=slot_at,
            dry_run=False,
            emit=out,
            reuse_sources=reuse_sources,
        )
        finished_at = fixed if fixed is not None else _shanghai()
        _finish_attempt(
            state,
            target_day=day,
            attempt=attempt,
            result=result,
            finished_at=finished_at,
        )
        if result.exit_code == 0:
            state["last_success"] = {
                "target": key,
                "slot_at": _iso(slot_at) if slot_at is not None else None,
                "at": _iso(finished_at),
            }
        save_state(state, state_path)
        return result


# ---------------------------------------------------------------- 执行记录展示


def _display_state(record: dict, now: datetime) -> str:
    state_value = record.get("state")
    if state_value == "failed":
        slot_at = _parse_iso(record.get("slot_at"))
        if slot_at is not None and slot_at < now - timedelta(days=CATCH_UP_WINDOW_DAYS):
            return "failed_window_expired"
        if _as_int(record.get("auto_attempts")) >= AUTO_ATTEMPTS_MAX:
            return "failed_retry_exhausted"
        return "failed_retry_pending"
    if state_value == "running":
        return "running"
    if state_value == "ok":
        return "ok"
    if state_value == "missed_window":
        return "missed_window"
    if state_value == "preexisting":
        return "preexisting"
    return "failed_window_expired"


def archive_and_reset_planning_state(
    *,
    now: datetime | None = None,
    state_path: Path | None = None,
    reason: str = "schedule_remove",
) -> dict:
    """归档当前活跃 targets 并重置补跑规划字段，保留 manual_records。

    state 文件不存在或没有可重置的规划数据时不创建 / 不写入文件；state 损坏或
    写入失败抛 ``ScheduleError``，不静默丢弃活跃 targets。
    """
    moment = _shanghai(now)
    path = _state_path(state_path)
    state = _load_state_strict(path)
    has_targets = bool(state.get("targets"))
    has_planning = bool(
        has_targets
        or state.get("anchor")
        or state.get("fingerprint")
        or state.get("last_success")
        or state.get("last_catchup")
    )
    if not has_planning:
        return {
            "changed": False,
            "archived_count": 0,
            "archived_total": len(state.get("archived_targets") or []),
            "state_path": str(path),
        }

    archived = list(state.get("archived_targets") or [])
    archived_at = _iso(moment)
    archived_count = 0
    for key, raw in (state.get("targets") or {}).items():
        if not isinstance(raw, dict):
            continue
        record = _normalize_record(raw)
        if not record["target"]:
            record["target"] = str(key)
        record["archived_at"] = archived_at
        record["archive_reason"] = str(reason)
        archived.append(record)
        archived_count += 1
    state["archived_targets"] = _prune_archived_targets(archived, now=moment)
    state["targets"] = {}
    state["last_success"] = None
    state["last_catchup"] = None
    state["anchor"] = ""
    state["fingerprint"] = ""
    state["version"] = STATE_VERSION
    try:
        save_state(state, path, now=moment, prune_manual=False)
    except Exception as exc:  # noqa: BLE001 - 包装成 ScheduleError 供调用方明确报错
        raise ScheduleError(f"重置规划状态失败：{path}（{exc}）") from exc
    return {
        "changed": True,
        "archived_count": archived_count,
        "archived_total": len(state["archived_targets"]),
        "state_path": str(path),
    }


def archive_and_reset_state(
    *,
    now: datetime | None = None,
    state_path: Path | None = None,
    reason: str = "schedule_remove",
) -> dict:
    """``archive_and_reset_planning_state`` 的别名。"""
    return archive_and_reset_planning_state(
        now=now, state_path=state_path, reason=reason
    )


reset_planning_state = archive_and_reset_planning_state


def archived_records(
    now: datetime | None = None,
    *,
    state_path: Path | None = None,
    limit: int | None = None,
) -> list[dict]:
    """按目标日期倒序返回移除前归档的只读执行记录。"""
    del now  # 保留与 history_records 一致的调用接口
    state = load_state(state_path)
    records: list[dict] = []
    for raw in state.get("archived_targets") or []:
        record = _normalize_archived_record(raw)
        if record is None:
            continue
        records.append(record)
    records.sort(
        key=lambda item: (
            str(item.get("target") or ""),
            str(item.get("archived_at") or ""),
        ),
        reverse=True,
    )
    if limit is not None and limit >= 0:
        records = records[:limit]
    return records


def _record_view(target: str, record: dict, now: datetime) -> dict:
    display = _display_state(record, now)
    history: list[dict] = []
    for item in record.get("history") or []:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry["reused_sources"] = _normalize_reused_sources(item.get("reused_sources"))
        history.append(entry)
    latest = history[-1] if history else {}
    slot_at = record.get("slot_at")
    slot_dt = _parse_iso(slot_at)
    delay_seconds = None
    if slot_dt is not None and latest.get("started_at"):
        started = _parse_iso(latest.get("started_at"))
        if started is not None:
            delay_seconds = max(0, int((started - slot_dt).total_seconds()))
    return {
        "target": record.get("target") or target,
        "slot_at": slot_at,
        "state": record.get("state", ""),
        "status": display,
        "status_label": DISPLAY_STATE_LABELS.get(display, display),
        "attempts": _as_int(record.get("attempts_total"), len(history)),
        "auto_attempts": _as_int(record.get("auto_attempts")),
        "started_at": latest.get("started_at"),
        "finished_at": latest.get("finished_at"),
        "delay_seconds": delay_seconds,
        "last_error": record.get("last_error", ""),
        "retryable": display
        in ("failed_retry_pending", "failed_retry_exhausted", "failed_window_expired", "missed_window"),
        "history": history,
        "updated_at": record.get("updated_at", ""),
    }


def history_records(
    now: datetime | None = None,
    *,
    state_path: Path | None = None,
    limit: int | None = None,
) -> list[dict]:
    """按目标日期倒序返回执行记录视图（含派生状态、失败原因与补偿时间）。"""
    moment = _shanghai(now)
    state = load_state(state_path)
    views = [
        _record_view(key, record, moment)
        for key, record in state.get("targets", {}).items()
        if isinstance(record, dict)
    ]
    views.sort(key=lambda item: str(item.get("target") or ""), reverse=True)
    if limit is not None and limit >= 0:
        views = views[:limit]
    return views


def manual_records(
    now: datetime | None = None,
    *,
    state_path: Path | None = None,
    limit: int | None = None,
) -> list[dict]:
    """按开始时间倒序返回立即运行记录（与自动执行的 targets 记录隔离）。"""
    del now  # 保留与 history_records 一致的调用接口，便于后续按时间过滤
    state = load_state(state_path)
    records = [
        dict(item)
        for item in state.get("manual_records", [])
        if isinstance(item, dict)
    ]
    records.sort(
        key=lambda item: (
            str(item.get("started_at") or ""),
            str(item.get("finished_at") or ""),
            str(item.get("id") or ""),
        ),
        reverse=True,
    )
    if limit is not None and limit >= 0:
        records = records[:limit]
    return records


def history_payload(
    now: datetime | None = None,
    *,
    state_path: Path | None = None,
    limit: int | None = None,
) -> dict:
    path = _state_path(state_path)
    records = history_records(now=now, state_path=state_path)
    all_manual = manual_records(now=now, state_path=state_path)
    manual = all_manual if limit is None or limit < 0 else all_manual[:limit]
    all_archived = archived_records(now=now, state_path=state_path)
    archived = all_archived if limit is None or limit < 0 else all_archived[:limit]
    return {
        "records": records if limit is None or limit < 0 else records[:limit],
        "manual_records": manual,
        "archived_records": archived,
        "total": len(records),
        "manual_total": len(all_manual),
        "archived_total": len(all_archived),
        "state_path": str(path),
        "window_days": CATCH_UP_WINDOW_DAYS,
        "auto_attempts_max": AUTO_ATTEMPTS_MAX,
        "heartbeat_minutes": HEARTBEAT_MINUTES,
    }


def run_scheduled(
    schedule: Schedule,
    *,
    day: date | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
    emit: Callable[[str], None] | None = None,
    trigger: str = "",
    slot_at: datetime | None = None,
    reuse_sources: Iterable[str] | None = None,
) -> RunResult:
    """按配置执行一次：逐个来源总结，再（可选）汇总、编译。

    ``day`` 显式给定时忽略 ``now`` / ``target`` 规则（调试或手动补跑用）。
    ``reuse_sources`` 中的来源直接复用已有每日笔记，不再调用 agent。
    单个来源为空或失败不会中断其他来源；汇总或编译失败则以非零退出码结束。
    每次非 dry-run 结束（含未预期异常）都会尽力写一份最近执行摘要。
    """
    out = emit or print
    effective_trigger = trigger or TRIGGER_NOW
    started_at = _shanghai(now)
    reuse_set = set(reuse_sources or ())
    result = RunResult(
        day=day if day is not None else started_at.date(),
        target=schedule.target,
        dry_run=dry_run,
        trigger=effective_trigger,
    )
    try:
        target = day if day is not None else resolve_target(schedule.target, started_at)
        result.day = target
        result.planned = plan_commands(schedule, target, skip_sources=reuse_set)
        if dry_run:
            result.reused_sources = [s for s in schedule.sources if s in reuse_set]
        return _run_scheduled_impl(
            schedule,
            result=result,
            now=now,
            dry_run=dry_run,
            emit=out,
            trigger=effective_trigger,
            slot_at=slot_at,
            reuse_sources=reuse_set,
        )
    except Exception as exc:  # noqa: BLE001 - 失败也要留摘要后原样抛出
        detail = f"{type(exc).__name__}: {_error_text(exc)}"
        result.exit_code = 1
        result.errors.append(detail)
        raise
    finally:
        if not dry_run:
            _record_last_run(
                result,
                started_at=started_at,
                finished_at=_shanghai(),
                emit=out,
            )


def build_manual_record(
    result: RunResult,
    *,
    started_at: datetime,
    finished_at: datetime,
    record_id: str,
) -> dict:
    """把一次立即运行结果组装成独立的 manual_records 记录。"""
    return {
        "id": record_id,
        "target": result.day.isoformat(),
        "started_at": _iso(started_at),
        "finished_at": _iso(finished_at),
        "trigger": result.trigger or TRIGGER_NOW,
        "exit_code": int(result.exit_code),
        "sources": {str(key): str(value) for key, value in result.sources.items()},
        "digest_status": str(result.digest_status),
        "compile_status": str(result.compile_status),
        "errors": _limit_last_run_errors(result.errors),
        "conflicts": _limit_last_run_conflicts(result.conflicts),
        "dry_run": False,
    }


def _state_file_recordable(path: Path) -> tuple[bool, str]:
    """写立即运行记录前确认已有状态文件可读且是对象，避免覆盖损坏文件里的 targets。"""
    if not path.exists():
        return True, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return False, f"执行记录文件损坏或不可读，已跳过写入立即运行记录：{path}（{exc}）"
    if not isinstance(data, dict):
        return False, f"执行记录文件格式异常，已跳过写入立即运行记录：{path}"
    return True, ""


def _record_manual_run(
    result: RunResult,
    *,
    started_at: datetime,
    finished_at: datetime,
    state_path: Path | None = None,
    emit: Callable[[str], None],
) -> None:
    """追加一条立即运行记录；失败只提示，不改变本次执行结果或异常传播。"""
    try:
        path = _state_path(state_path)
        ok, reason = _state_file_recordable(path)
        if not ok:
            emit(reason)
            return
        state = load_state(state_path)
        existing = list(state.get("manual_records") or [])
        used_ids = {
            str(item.get("id"))
            for item in existing
            if isinstance(item, dict) and item.get("id")
        }
        base_id = f"now-{started_at:%Y%m%d-%H%M%S}"
        record_id = base_id
        sequence = 2
        while record_id in used_ids:
            record_id = f"{base_id}-{sequence}"
            sequence += 1
        existing.append(
            build_manual_record(
                result,
                started_at=started_at,
                finished_at=finished_at,
                record_id=record_id,
            )
        )
        state["manual_records"] = _prune_manual_records(existing, now=finished_at)
        save_state(state, state_path, now=finished_at)
    except Exception as exc:  # noqa: BLE001 - 记录失败不影响本次立即运行结果
        try:
            emit(f"立即运行记录写入失败：{exc}")
        except Exception:  # noqa: BLE001
            pass


def run_now(
    schedule: Schedule,
    *,
    now: datetime | None = None,
    dry_run: bool = False,
    emit: Callable[[str], None] | None = None,
    state_path: Path | None = None,
) -> RunResult:
    """立即执行一次：与自动调度共用非阻塞执行锁，并写入独立的立即运行记录。

    dry-run 不取锁、不写状态；锁被占用时抛出 ``ScheduleError``；执行失败或抛异常
    仍尽力写入一条 exit_code=1 的记录后再按原样返回 / 抛出。
    """
    out = emit or print
    fixed = _shanghai(now) if now is not None else None
    if dry_run:
        return run_scheduled(
            schedule,
            now=fixed,
            dry_run=True,
            emit=out,
            trigger=TRIGGER_NOW,
        )
    try:
        lock_ctx = schedule_lock(state_path=state_path, blocking=False)
        acquired = lock_ctx.__enter__()
    except (OperationLockError, OSError) as exc:
        raise ScheduleError(f"无法获取执行锁：{exc}") from exc
    if not acquired:
        lock_ctx.__exit__(None, None, None)
        raise ScheduleBusyError(BUSY_MESSAGE)
    try:
        started_at = fixed if fixed is not None else _shanghai()
        result: RunResult | None = None
        try:
            result = run_scheduled(
                schedule,
                now=started_at,
                dry_run=False,
                emit=out,
                trigger=TRIGGER_NOW,
            )
            return result
        except BaseException as exc:
            detail = f"{type(exc).__name__}: {_error_text(exc)}"
            try:
                day = resolve_target(schedule.target, started_at)
            except Exception:  # noqa: BLE001 - 仅用于记录，无法解析时退回开始日期
                day = started_at.date()
            result = RunResult(
                day=day,
                target=schedule.target,
                errors=[detail],
                exit_code=1,
                dry_run=False,
                trigger=TRIGGER_NOW,
            )
            raise
        finally:
            finished_at = fixed if fixed is not None else _shanghai()
            if result is not None:
                _record_manual_run(
                    result,
                    started_at=started_at,
                    finished_at=finished_at,
                    state_path=state_path,
                    emit=out,
                )
    finally:
        lock_ctx.__exit__(None, None, None)


def _run_scheduled_impl(
    schedule: Schedule,
    *,
    result: RunResult,
    now: datetime | None = None,
    dry_run: bool = False,
    emit: Callable[[str], None] | None = None,
    trigger: str = "",
    slot_at: datetime | None = None,
    reuse_sources: Iterable[str] | None = None,
) -> RunResult:
    """执行主体：日志与各分支返回；异常交给 ``run_scheduled`` 记录摘要后重抛。"""
    out = emit or print
    target = result.day
    moment = _shanghai(now)
    reuse_set = set(reuse_sources or ())
    if trigger in (TRIGGER_CATCHUP, TRIGGER_RETRY, TRIGGER_MANUAL):
        label = {TRIGGER_CATCHUP: "补跑", TRIGGER_RETRY: "自动重试", TRIGGER_MANUAL: "手动重跑"}[trigger]
        if slot_at is not None:
            original = _shanghai(slot_at)
            delay = _format_delay(moment - original)
            out(
                f"[{moment:%Y-%m-%d %H:%M:%S}] {label}：原定 {original:%Y-%m-%d %H:%M}"
                f" → 定时总结 {target.isoformat()}（{TARGET_LABELS[schedule.target]}，延迟 {delay}）"
            )
        else:
            out(
                f"[{moment:%Y-%m-%d %H:%M:%S}] {label}：立即定时总结 {target.isoformat()}"
                f"（{TARGET_LABELS[schedule.target]}）"
            )
    else:
        out(
            f"[{moment:%Y-%m-%d %H:%M:%S}] 定时总结 {target.isoformat()}"
            f"（{TARGET_LABELS[schedule.target]}）"
        )
    if dry_run:
        for source in schedule.sources:
            if source in reuse_set:
                out(f"  复用已有总结 {source} · {target.isoformat()}")
        for command in result.planned:
            out("  " + shlex.join(command))
        return result

    for source in schedule.sources:
        if source in reuse_set:
            result.sources[source] = "reused"
            result.reused_sources.append(source)
            fingerprint = _source_fingerprint(source, target)
            if fingerprint is not None:
                result.source_fingerprints[source] = fingerprint
            out(f"→ 复用已有总结 {source} · {target.isoformat()}")
            continue
        out(f"→ 总结 {source} · {target.isoformat()}")
        try:
            summary = summarize.summarize(
                source,
                target,
                model=schedule.model or None,
                on_stage=lambda message: out(f"  {message}"),
            )
            materials = getattr(summary, "materials", None)
            material_text = getattr(materials, "text", None)
            if isinstance(material_text, str):
                fingerprint = hashlib.sha256(
                    material_text.encode("utf-8")
                ).hexdigest()
            else:
                fingerprint = _source_fingerprint(source, target)
            if fingerprint is not None:
                result.source_fingerprints[source] = fingerprint
        except summarize.EmptySourceError as exc:
            result.sources[source] = "empty"
            out(f"  跳过：{exc}")
        except (summarize.SummarizeError, SystemExit) as exc:
            result.sources[source] = "failed"
            detail = _error_text(exc)
            result.errors.append(f"{source}: {detail}")
            out(f"  失败：{detail}")
        except Exception as exc:  # noqa: BLE001 - 单个来源异常不拖垮整次定时任务
            result.sources[source] = "failed"
            detail = f"{type(exc).__name__}: {exc}"
            result.errors.append(f"{source}: {detail}")
            out(f"  失败：{detail}")
        else:
            result.sources[source] = "ok"
            out(f"  已写入：{summary.path}")

    if not schedule.pipeline:
        result.exit_code = 1 if any(v == "failed" for v in result.sources.values()) else 0
        out("完成（仅总结）" if result.exit_code == 0 else "结束：有来源失败")
        return result

    usable = any(v in ("ok", "reused") for v in result.sources.values()) or _has_notes(target)
    if not usable:
        out("跳过汇总与编译：没有可用的来源总结。")
        result.exit_code = (
            1
            if result.sources and all(v == "failed" for v in result.sources.values())
            else 0
        )
        out("完成" if result.exit_code == 0 else "结束：所有来源都失败")
        return result

    out("→ 汇总当日总结")
    try:
        digest_result = digest.digest(target, on_stage=lambda message: out(f"  {message}"))
    except (digest.DigestError, SystemExit) as exc:
        result.digest_status = "failed"
        if isinstance(exc, digest.DigestConflictError):
            result.conflicts.extend(f"digest: {item}" for item in exc.conflicts)
        detail = _error_text(exc)
        result.errors.append(f"digest: {detail}")
        out(f"  失败：{detail}")
    except Exception as exc:  # noqa: BLE001
        result.digest_status = "failed"
        detail = f"{type(exc).__name__}: {exc}"
        result.errors.append(f"digest: {detail}")
        out(f"  失败：{detail}")
    else:
        if digest_result.skipped:
            result.digest_status = "skipped"
            out("  没有变化，跳过（沿用已有汇总）")
        else:
            result.digest_status = "ok"
            out(f"  汇总：{digest_result.wiki_path}")

    if result.digest_status == "failed":
        result.exit_code = 1
        out("结束：汇总失败，编译未执行")
        return result

    out("→ 编译 Wiki")
    try:
        compiled = wiki_compile.compile_wiki(
            target, on_stage=lambda message: out(f"  {message}")
        )
    except (wiki_compile.CompileError, SystemExit) as exc:
        result.compile_status = "failed"
        if isinstance(exc, wiki_compile.CompileConflictError):
            result.conflicts.extend(f"compile: {item}" for item in exc.conflicts)
        detail = _error_text(exc)
        result.errors.append(f"compile: {detail}")
        out(f"  失败：{detail}")
    except Exception as exc:  # noqa: BLE001
        result.compile_status = "failed"
        detail = f"{type(exc).__name__}: {exc}"
        result.errors.append(f"compile: {detail}")
        out(f"  失败：{detail}")
    else:
        if compiled.skipped:
            result.compile_status = "skipped"
            out("  没有变化，跳过")
        elif not compiled.pages:
            result.compile_status = "empty"
            out("  没有需要沉淀的页面")
        else:
            result.compile_status = "ok"
            out(f"  页面：{len(compiled.pages)}")

    _maybe_reconcile_todos(target, out)

    if any(v == "failed" for v in result.sources.values()) or result.compile_status == "failed":
        result.exit_code = 1
    out("完成" if result.exit_code == 0 else "结束：有失败项")
    return result


def _maybe_reconcile_todos(target: date, out: Callable[[str], None]) -> None:
    """定时流水线汇总 / 编译后顺带跑一次待办对账；失败不拖垮主流程。"""
    try:
        todo_dir = todo_summary_path(target).parent
        has_files = todo_dir.is_dir() and (
            todo_ledger.has_ledger(todo_dir)
            or any(todo_dir.glob("*.md"))
        )
        if not has_files:
            return
        wanted = todo_reconcile.reconcile(
            todo_dir, today=target, wiki_dir=compiled_dir()
        )
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - 对账是附加能力，不阻断定时任务
        message = str(exc) or type(exc).__name__
        out(f"  待办对账失败：{message}")
        return
    if wanted.skipped and wanted.reason in ("no_active", "disabled", "unchanged"):
        return
    if wanted.skipped:
        out(f"  待办对账跳过：{wanted.reason}")
        return
    out(
        "  待办对账："
        f"自动完成 {len(wanted.auto_done)} · 待确认 {len(wanted.needs_confirm)} · "
        f"合并 {len(wanted.merged)} · 精炼 {len(wanted.refined)}"
    )


def trim_log(path: Path | None = None, max_bytes: int = 512 * 1024) -> None:
    """日志太大时只留后一半，避免 launchd 重定向的日志无限增长。"""
    target = Path(path) if path is not None else schedule_log_path()
    try:
        if target.stat().st_size <= max_bytes:
            return
        kept = target.read_bytes()[-(max_bytes // 2) :]
        newline = kept.find(b"\n")
        if 0 <= newline < len(kept) - 1:
            kept = kept[newline + 1 :]
        target.write_bytes(kept)
    except OSError:
        pass


def enable(schedule: Schedule, *, dry_run: bool = False, runner=None) -> InstallResult:
    """启用并安装调度；配置里的 enabled 由调用方保存。"""
    return install(replace(schedule, enabled=True), dry_run=dry_run, runner=runner)
