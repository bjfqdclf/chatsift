"""跨天待办账本（`.chatsift-todo-ledger.json`）：CLI 与 macOS App 的单一事实源。

账本与 `.chatsift-todo.json` 同级放在数据根，保存规范化待办、版本、TTL / 截止日、
来源合并、自动完成证据、防误判锁与每日 LLM 预算计数。所有写盘都先备份到
``.backups/todo-ledger/<时间戳>/`` 再原子替换。

本模块只做本地、零模型成本的操作（入账、L1 去重、TTL 过期、完成 / 重开 / 延期 /
历史 / 迁移）；LLM 自动对账在 :mod:`chatsift.todo_reconcile`。
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from chatsift import kb
from chatsift.vault import write_text_atomic

SCHEMA_VERSION = 1
LEDGER_FILE = ".chatsift-todo-ledger.json"
BACKUP_DIRNAME = "todo-ledger"
BACKUP_KEEP = 20

TZ = ZoneInfo("Asia/Shanghai")

STATUS_OPEN = "open"
STATUS_NEEDS_CONFIRM = "needs_confirm"
STATUS_AUTO_DONE = "auto_done"
STATUS_SUPERSEDED = "superseded"
STATUS_DONE = "done"
STATUS_EXPIRED = "expired"
STATUSES = (
    STATUS_OPEN,
    STATUS_NEEDS_CONFIRM,
    STATUS_AUTO_DONE,
    STATUS_SUPERSEDED,
    STATUS_DONE,
    STATUS_EXPIRED,
)
ACTIVE_STATUSES = (STATUS_OPEN, STATUS_NEEDS_CONFIRM)
TERMINAL_STATUSES = (STATUS_DONE, STATUS_AUTO_DONE, STATUS_SUPERSEDED, STATUS_EXPIRED)
LLM_RESOLVED_STATUSES = (STATUS_AUTO_DONE, STATUS_SUPERSEDED, STATUS_NEEDS_CONFIRM)
PRIORITIES = ("高", "中", "低", "")
PRIORITY_RANK = {"高": 3, "中": 2, "低": 1, "": 0}

TITLE_SOFT_LIMIT = 20
TITLE_HARD_LIMIT = 28

_ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_WS_AND_PUNCT = re.compile(r"[\s\[\]（）()【】「」『』<>《》，,。.;；:：!！?？、\-—_/\\|]+")
_BRACKETED = re.compile(r"[（(【\[][^）)】\]]*[）)】\]]")


class LedgerError(ValueError):
    """待办账本操作失败：找不到条目、参数非法等。"""


# ---------------------------------------------------------------------------
# 时间与小工具
# ---------------------------------------------------------------------------


def _now(now: datetime | str | None = None) -> datetime:
    if isinstance(now, datetime):
        return now if now.tzinfo is None else now.astimezone(TZ).replace(tzinfo=None)
    if isinstance(now, str) and now.strip():
        try:
            value = datetime.fromisoformat(now.strip())
        except ValueError:
            return datetime.now(TZ).replace(tzinfo=None)
        return value if value.tzinfo is None else value.astimezone(TZ).replace(tzinfo=None)
    return datetime.now(TZ).replace(tzinfo=None)


def _iso(now: datetime | str | None = None) -> str:
    return _now(now).isoformat(timespec="seconds")


def _today(today: date | str | None = None, now: datetime | str | None = None) -> date:
    if isinstance(today, date) and not isinstance(today, datetime):
        return today
    if isinstance(today, str) and today.strip():
        try:
            return date.fromisoformat(today.strip()[:10])
        except ValueError:
            pass
    return _now(now).date()


def _parse_day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _parse_moment(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is None else value.astimezone(TZ).replace(tzinfo=None)
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        parsed_day = _parse_day(raw)
        return datetime.combine(parsed_day, datetime.min.time()) if parsed_day else None
    return parsed if parsed.tzinfo is None else parsed.astimezone(TZ).replace(tzinfo=None)


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    return default


def _as_float(value: Any, default: float) -> float:
    if isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int | None = None) -> int | None:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _valid_priority(value: Any) -> str:
    text = str(value).strip() if isinstance(value, str) else ""
    return text if text in ("高", "中", "低") else ""


def _valid_status(value: Any) -> str:
    text = str(value).strip() if isinstance(value, str) else ""
    return text if text in STATUSES else STATUS_OPEN


def new_id(prefix: str = "td_", *, now: datetime | str | None = None) -> str:
    """生成稳定前缀的 ULID 风格 ID（时间戳 + 80 位随机）。"""
    moment = _now(now)
    millis = int(moment.replace(tzinfo=TZ).timestamp() * 1000)
    chars = ["0"] * 10
    for index in range(9, -1, -1):
        chars[index] = _ULID_ALPHABET[millis % 32]
        millis //= 32
    chars.extend(_ULID_ALPHABET[secrets.randbelow(32)] for _ in range(16))
    return prefix + "".join(chars)


# ---------------------------------------------------------------------------
# 数据模型
# ---------------------------------------------------------------------------


@dataclass
class TodoSource:
    day: str = ""
    file: str = ""
    raw_text: str = ""
    agent: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "day": self.day,
            "file": self.file,
            "raw_text": self.raw_text,
            "agent": self.agent,
        }

    @classmethod
    def from_dict(cls, data: Any) -> TodoSource:
        if not isinstance(data, dict):
            return cls()
        return cls(
            day=str(data.get("day") or ""),
            file=str(data.get("file") or ""),
            raw_text=str(data.get("raw_text") or ""),
            agent=str(data.get("agent") or ""),
        )


@dataclass
class TodoTTL:
    ttl_days: int | None = None
    due_at: str | None = None
    expires_at: str | None = None
    auto_extend_on_mention: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "ttl_days": self.ttl_days,
            "due_at": self.due_at,
            "expires_at": self.expires_at,
            "auto_extend_on_mention": self.auto_extend_on_mention,
        }

    @classmethod
    def from_dict(cls, data: Any) -> TodoTTL:
        if not isinstance(data, dict):
            return cls()
        raw_ttl = data.get("ttl_days")
        ttl_days = None if raw_ttl is None else _as_int(raw_ttl, None)
        if ttl_days is not None and ttl_days < 0:
            ttl_days = None
        return cls(
            ttl_days=ttl_days,
            due_at=_clean_optional_str(data.get("due_at")),
            expires_at=_clean_optional_str(data.get("expires_at")),
            auto_extend_on_mention=_as_bool(data.get("auto_extend_on_mention"), True),
        )


@dataclass
class TodoResolution:
    by: str = ""
    confidence: float | None = None
    evidence: str = ""
    evidence_ref: str = ""
    resolved_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "by": self.by,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "evidence_ref": self.evidence_ref,
            "resolved_at": self.resolved_at,
        }

    @classmethod
    def from_dict(cls, data: Any) -> TodoResolution:
        if not isinstance(data, dict):
            return cls()
        raw_conf = data.get("confidence")
        confidence = None if raw_conf is None else _as_float(raw_conf, 0.0)
        return cls(
            by=str(data.get("by") or ""),
            confidence=confidence,
            evidence=str(data.get("evidence") or ""),
            evidence_ref=str(data.get("evidence_ref") or ""),
            resolved_at=_clean_optional_str(data.get("resolved_at")),
        )


@dataclass
class TodoGuard:
    user_locked_open: bool = False
    rejected_evidence_hashes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_locked_open": self.user_locked_open,
            "rejected_evidence_hashes": list(dict.fromkeys(self.rejected_evidence_hashes)),
        }

    @classmethod
    def from_dict(cls, data: Any) -> TodoGuard:
        if not isinstance(data, dict):
            return cls()
        raw_hashes = data.get("rejected_evidence_hashes")
        hashes: list[str] = []
        if isinstance(raw_hashes, (list, tuple)):
            for item in raw_hashes:
                text = str(item).strip()
                if text and text not in hashes:
                    hashes.append(text)
        return cls(
            user_locked_open=_as_bool(data.get("user_locked_open"), False),
            rejected_evidence_hashes=hashes,
        )


@dataclass
class TodoHistoryEntry:
    v: int = 1
    at: str = ""
    event: str = ""
    by: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "v": self.v,
            "at": self.at,
            "event": self.event,
            "by": self.by,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: Any) -> TodoHistoryEntry:
        if not isinstance(data, dict):
            return cls()
        return cls(
            v=_as_int(data.get("v"), 1) or 1,
            at=str(data.get("at") or ""),
            event=str(data.get("event") or ""),
            by=str(data.get("by") or ""),
            note=str(data.get("note") or ""),
        )


def _clean_optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


@dataclass
class LedgerItem:
    id: str = ""
    version: int = 1
    title: str = ""
    detail: str = ""
    status: str = STATUS_OPEN
    priority: str = ""
    project: str = ""
    pinned: bool = False
    created_at: str = ""
    updated_at: str = ""
    last_seen_day: str = ""
    seen_days: list[str] = field(default_factory=list)
    sources: list[TodoSource] = field(default_factory=list)
    ttl: TodoTTL = field(default_factory=TodoTTL)
    resolution: TodoResolution = field(default_factory=TodoResolution)
    guard: TodoGuard = field(default_factory=TodoGuard)
    history: list[TodoHistoryEntry] = field(default_factory=list)

    @property
    def key(self) -> str:
        return merge_key(self.title, self.project)

    @property
    def evidence_hashes(self) -> list[str]:
        values = []
        if self.resolution.evidence_ref:
            values.append(self.resolution.evidence_ref)
        if self.resolution.evidence:
            values.append(
                "sha256:" + hashlib.sha256(self.resolution.evidence.encode("utf-8")).hexdigest()
            )
        return values

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "title": self.title,
            "detail": self.detail,
            "status": self.status,
            "priority": self.priority,
            "project": self.project,
            "pinned": self.pinned,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_seen_day": self.last_seen_day,
            "seen_days": list(dict.fromkeys(self.seen_days)),
            "sources": [source.to_dict() for source in self.sources],
            "ttl": self.ttl.to_dict(),
            "resolution": self.resolution.to_dict(),
            "guard": self.guard.to_dict(),
            "history": [entry.to_dict() for entry in self.history],
        }

    @classmethod
    def from_dict(cls, data: Any) -> LedgerItem:
        if not isinstance(data, dict):
            return cls()
        raw_sources = data.get("sources")
        sources = [
            TodoSource.from_dict(source)
            for source in raw_sources
            if isinstance(source, dict)
        ] if isinstance(raw_sources, list) else []
        raw_days = data.get("seen_days")
        seen_days = [
            str(day) for day in raw_days if isinstance(day, str) and day.strip()
        ] if isinstance(raw_days, list) else []
        raw_history = data.get("history")
        history = [
            TodoHistoryEntry.from_dict(entry)
            for entry in raw_history
            if isinstance(entry, dict)
        ] if isinstance(raw_history, list) else []
        title = str(data.get("title") or data.get("text") or "").strip()
        last_seen = str(data.get("last_seen_day") or "").strip()
        if not last_seen and seen_days:
            last_seen = seen_days[-1]
        priority = _valid_priority(data.get("priority"))
        return cls(
            id=str(data.get("id") or ""),
            version=max(1, _as_int(data.get("version"), 1) or 1),
            title=title,
            detail=str(data.get("detail") or ""),
            status=_valid_status(data.get("status")),
            priority=priority,
            project=str(data.get("project") or "").strip(),
            pinned=_as_bool(data.get("pinned"), False),
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
            last_seen_day=last_seen,
            seen_days=seen_days,
            sources=sources,
            ttl=TodoTTL.from_dict(data.get("ttl")),
            resolution=TodoResolution.from_dict(data.get("resolution")),
            guard=TodoGuard.from_dict(data.get("guard")),
            history=history,
        )


@dataclass
class LedgerBudget:
    date: str = ""
    llm_calls_used: int = 0
    last_reconcile_at: str | None = None
    last_evidence_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "llm_calls_used": self.llm_calls_used,
            "last_reconcile_at": self.last_reconcile_at,
            "last_evidence_hash": self.last_evidence_hash,
        }

    @classmethod
    def from_dict(cls, data: Any) -> LedgerBudget:
        if not isinstance(data, dict):
            return cls()
        used = _as_int(data.get("llm_calls_used"), 0) or 0
        return cls(
            date=str(data.get("date") or ""),
            llm_calls_used=max(0, used),
            last_reconcile_at=_clean_optional_str(data.get("last_reconcile_at")),
            last_evidence_hash=str(data.get("last_evidence_hash") or ""),
        )


@dataclass
class TodoLedger:
    schema_version: int = SCHEMA_VERSION
    updated_at: str = ""
    budget: LedgerBudget = field(default_factory=LedgerBudget)
    items: list[LedgerItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "updated_at": self.updated_at,
            "budget": self.budget.to_dict(),
            "items": [item.to_dict() for item in self.items],
        }

    @classmethod
    def from_dict(cls, data: Any) -> TodoLedger:
        if not isinstance(data, dict):
            return cls()
        raw_items = data.get("items")
        items = [
            LedgerItem.from_dict(item)
            for item in raw_items
            if isinstance(item, dict)
        ] if isinstance(raw_items, list) else []
        return cls(
            schema_version=max(1, _as_int(data.get("schema_version"), SCHEMA_VERSION) or 1),
            updated_at=str(data.get("updated_at") or ""),
            budget=LedgerBudget.from_dict(data.get("budget")),
            items=items,
        )

    def find(self, item_id: str) -> LedgerItem | None:
        for item in self.items:
            if item.id == item_id:
                return item
        return None


# ---------------------------------------------------------------------------
# 路径、读写与备份
# ---------------------------------------------------------------------------


def ledger_root(path: Path | str) -> Path:
    """把数据根 / 待办目录 / 账本文件路径统一成数据根。"""
    target = Path(path).expanduser()
    if target.name == LEDGER_FILE:
        return target.parent
    if target.name == "todo" and target.parent.name == "raw":
        return target.parent.parent
    if target.name == "DailySiftTODO":
        return target.parent
    if (
        (target / "raw").is_dir()
        or (target / "Daily").is_dir()
        or (target / "DailySiftTODO").is_dir()
    ):
        return target
    if (target / LEDGER_FILE).is_file():
        return target
    if target.parent.name == "raw" and target.name == "todo":
        return target.parent.parent
    return target


def _resolve_todo_dir(path: Path | str) -> Path:
    target = Path(path).expanduser()
    if target.name == LEDGER_FILE:
        target = target.parent
    if target.name == "todo" and target.parent.name == "raw":
        return target
    if target.name == "DailySiftTODO":
        return target
    if (target / "raw" / "todo").is_dir():
        return target / "raw" / "todo"
    if (target / "DailySiftTODO").is_dir():
        return target / "DailySiftTODO"
    return target


def ledger_path(path: Path | str) -> Path:
    """由数据根或待办目录得到 `.chatsift-todo-ledger.json` 的完整路径。"""
    target = Path(path).expanduser()
    if target.name == LEDGER_FILE:
        return target
    return ledger_root(target) / LEDGER_FILE


def has_ledger(path: Path | str) -> bool:
    return ledger_path(path).is_file()


def _backup_ledger(root: Path, *, now: datetime | str | None = None) -> Path | None:
    target = root / LEDGER_FILE
    if not target.is_file():
        return None
    folder_root = root / ".backups" / BACKUP_DIRNAME
    stamp = _now(now).strftime("%Y%m%d-%H%M%S")
    folder = folder_root / stamp
    suffix = 2
    while folder.exists():
        folder = folder_root / f"{stamp}-{suffix}"
        suffix += 1
    backup = folder / LEDGER_FILE
    try:
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, backup)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    _prune_backups(folder_root, BACKUP_KEEP)
    return backup


def _prune_backups(folder_root: Path, keep: int) -> None:
    if not folder_root.is_dir():
        return
    entries = sorted(
        (path for path in folder_root.iterdir() if path.is_dir()),
        key=lambda path: path.name,
    )
    if keep > 0:
        old = entries[:-keep]
    else:
        old = entries
    for path in old:
        shutil.rmtree(path, ignore_errors=True)


def load_ledger(path: Path | str) -> TodoLedger | None:
    """读取账本；文件不存在 / 损坏 / 非法 JSON 时返回 None。"""
    target = ledger_path(path)
    try:
        raw = target.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    return TodoLedger.from_dict(data)


def save_ledger(
    path: Path | str,
    ledger: TodoLedger | dict[str, Any],
    *,
    now: datetime | str | None = None,
    backup: bool = True,
) -> Path:
    """写前备份并原子写入账本（JSON 顶层字段排序稳定）。"""
    payload = ledger.to_dict() if isinstance(ledger, TodoLedger) else TodoLedger.from_dict(ledger).to_dict()
    root = ledger_root(path)
    target = root / LEDGER_FILE
    payload["schema_version"] = SCHEMA_VERSION
    if now is not None or not payload.get("updated_at"):
        payload["updated_at"] = _iso(now)
    try:
        if backup:
            _backup_ledger(root, now=now)
        text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        return write_text_atomic(target, text)
    except OSError as exc:
        raise LedgerError(f"写入待办账本失败：{target}：{exc}") from exc


def load_or_create_ledger(path: Path | str) -> TodoLedger:
    loaded = load_ledger(path)
    if loaded is not None:
        return loaded
    ledger = TodoLedger(schema_version=SCHEMA_VERSION, updated_at=_iso())
    ledger.budget.date = _today().isoformat()
    return ledger


# ---------------------------------------------------------------------------
# 标题、归一化与 TTL
# ---------------------------------------------------------------------------


def normalize_text(text: str) -> str:
    """归一化文本：大小写、空白与常见中英文标点折叠。"""
    return _WS_AND_PUNCT.sub("", (text or "").casefold())


def merge_key(title: str, project: str = "") -> str:
    return f"{normalize_text(title)}||{normalize_text(project)}"


def refine_title_local(title: str, *, hard_limit: int = TITLE_HARD_LIMIT) -> str:
    """无模型时的标题兜底：去括号细节并压到硬上限内；原文由 detail 保留。"""
    text = " ".join((title or "").split()).strip()
    if len(text) <= hard_limit:
        return text
    stripped = _BRACKETED.sub("", text).strip()
    if len(stripped) >= 4:
        text = stripped
    if len(text) <= hard_limit:
        return text
    return text[: max(1, hard_limit - 1)].rstrip() + "…"


def ttl_days_for(settings: kb.TodoSettings, priority: str) -> int | None:
    """按优先级取默认 TTL 天数；配置为 0 表示永不过期（返回 None）。"""
    raw = settings.ttl_by_priority.get(priority) if priority else None
    if raw is None:
        raw = settings.ttl_by_priority.get("", 7)
    if raw is None:
        return None
    value = _as_int(raw, 7)
    if value is None or value <= 0:
        return None
    return value


def _revive_ttl(item: "LedgerItem", settings: kb.TodoSettings, anchor: date) -> None:
    """复活过期条目时刷新截止日 / 有效期，避免下一次 TTL 扫描立即再次过期。"""
    ttl_days = item.ttl.ttl_days
    extend = max(1, ttl_days) if ttl_days is not None else 7
    if item.ttl.due_at:
        due = _parse_day(item.ttl.due_at)
        grace = max(0, settings.due_grace_days)
        if due is not None and anchor > due + timedelta(days=grace):
            item.ttl.due_at = (anchor + timedelta(days=extend)).isoformat()
    if ttl_days is not None:
        item.ttl.expires_at = (anchor + timedelta(days=ttl_days)).isoformat()


def priority_higher(left: str, right: str) -> str:
    return left if PRIORITY_RANK.get(left, 0) >= PRIORITY_RANK.get(right, 0) else right


def _add_days(base: date, days: int | None) -> str | None:
    if days is None:
        return None
    return (base + timedelta(days=days)).isoformat()


def apply_ttl(
    ledger: TodoLedger,
    settings: kb.TodoSettings | None = None,
    *,
    today: date | str | None = None,
    now: datetime | str | None = None,
) -> list[str]:
    """本地零成本 TTL 扫描：活跃条目过期则转 ``expired``，返回本次过期的 ID。"""
    cfg = settings or kb.TodoSettings()
    anchor = _today(today, now)
    moment = _now(now)
    stamp = moment.isoformat(timespec="seconds")
    expired: list[str] = []
    for item in ledger.items:
        if item.status not in ACTIVE_STATUSES:
            continue
        if item.pinned:
            continue
        reason = ""
        due_day = _parse_day(item.ttl.due_at)
        if due_day is not None:
            cutoff = due_day + timedelta(days=max(0, cfg.due_grace_days))
            if anchor > cutoff:
                reason = f"超过截止日 {due_day.isoformat()}（宽限 {cfg.due_grace_days} 天）"
        elif item.ttl.ttl_days is None:
            continue
        else:
            expires = _parse_moment(item.ttl.expires_at)
            if expires is None:
                base = _parse_day(item.last_seen_day) or _parse_day(item.created_at)
                if base is None:
                    continue
                expires = datetime.combine(base + timedelta(days=item.ttl.ttl_days), datetime.min.time())
            if moment > expires:
                reason = f"超过有效期 {expires.date().isoformat()}"
        if not reason:
            continue
        item.status = STATUS_EXPIRED
        item.version += 1
        item.updated_at = stamp
        item.resolution = TodoResolution(
            by="system",
            confidence=None,
            evidence=reason,
            evidence_ref="",
            resolved_at=stamp,
        )
        item.history.append(
            TodoHistoryEntry(
                v=item.version,
                at=stamp,
                event="expired",
                by="system",
                note=reason,
            )
        )
        expired.append(item.id)
    if expired:
        ledger.updated_at = stamp
    return expired


def prune_archived(
    ledger: TodoLedger,
    settings: kb.TodoSettings | None = None,
    *,
    today: date | str | None = None,
    now: datetime | str | None = None,
) -> list[str]:
    """清理超过 ``archive_retention_days`` 的终态条目，返回被移除的 ID。"""
    cfg = settings or kb.TodoSettings()
    anchor = _today(today, now)
    retention = max(0, cfg.archive_retention_days)
    kept: list[LedgerItem] = []
    removed: list[str] = []
    for item in ledger.items:
        if item.status not in TERMINAL_STATUSES:
            kept.append(item)
            continue
        moment = (
            _parse_moment(item.resolution.resolved_at)
            or _parse_moment(item.updated_at)
            or _parse_moment(item.created_at)
        )
        if moment is not None and (anchor - moment.date()).days > retention:
            removed.append(item.id)
            continue
        kept.append(item)
    if removed:
        ledger.items = kept
    return removed


# ---------------------------------------------------------------------------
# 入账与 L1 本地合并
# ---------------------------------------------------------------------------


@dataclass
class TodoCandidate:
    day: str
    text: str
    priority: str = ""
    project: str = ""
    agent: str = ""
    detail: str = ""
    due_at: str | None = None
    file: str = ""

    @classmethod
    def from_open_todo(cls, item: Any) -> TodoCandidate:
        return cls(
            day=getattr(item, "day", ""),
            text=getattr(item, "text", ""),
            priority=_valid_priority(getattr(item, "priority", "")),
            project=str(getattr(item, "project", "") or "").strip(),
            agent=str(getattr(item, "source", "") or "").strip(),
            detail=str(getattr(item, "detail", "") or "").strip(),
            due_at=_clean_optional_str(getattr(item, "due_at", "")),
            file=str(getattr(item, "file", "") or ""),
        )


def _source_key(source: TodoSource) -> tuple[str, str, str]:
    return (source.day, source.file, source.raw_text)


def _append_detail(existing: str, addition: str) -> str:
    addition = (addition or "").strip()
    if not addition:
        return existing
    if not existing:
        return addition
    if addition in existing:
        return existing
    return f"{existing}\n{addition}"


def _candidate_detail(candidate: TodoCandidate, title: str) -> str:
    parts: list[str] = []
    if candidate.detail.strip():
        parts.append(candidate.detail.strip())
    if candidate.text.strip() and candidate.text.strip() != title:
        original = candidate.text.strip()
        if original not in parts:
            parts.append(original)
    return "\n".join(parts)


def _new_item_from_candidate(
    candidate: TodoCandidate,
    settings: kb.TodoSettings,
    *,
    stamp: str,
    today: date,
    prefix: str = "td_",
) -> LedgerItem:
    title = refine_title_local(candidate.text) or candidate.text.strip()
    detail = _candidate_detail(candidate, title)
    priority = _valid_priority(candidate.priority)
    seen_day = candidate.day or today.isoformat()
    base_day = _parse_day(seen_day) or today
    ttl_days = ttl_days_for(settings, priority)
    due_at = _clean_optional_str(candidate.due_at)
    expires_at = _add_days(base_day, ttl_days)
    source = TodoSource(
        day=seen_day,
        file=candidate.file,
        raw_text=candidate.text.strip(),
        agent=candidate.agent,
    )
    return LedgerItem(
        id=new_id(prefix),
        version=1,
        title=title,
        detail=detail,
        status=STATUS_OPEN,
        priority=priority,
        project=candidate.project.strip(),
        pinned=candidate.text.strip() in settings.pinned,
        created_at=stamp,
        updated_at=stamp,
        last_seen_day=seen_day,
        seen_days=[seen_day],
        sources=[source],
        ttl=TodoTTL(
            ttl_days=ttl_days,
            due_at=due_at,
            expires_at=expires_at,
            auto_extend_on_mention=settings.auto_extend_on_mention,
        ),
        resolution=TodoResolution(),
        guard=TodoGuard(),
        history=[
            TodoHistoryEntry(
                v=1,
                at=stamp,
                event="created",
                by="system",
                note="",
            )
        ],
    )


def _merge_candidate(
    item: LedgerItem,
    candidate: TodoCandidate,
    settings: kb.TodoSettings,
    *,
    stamp: str,
    today: date,
) -> bool:
    source = TodoSource(
        day=candidate.day,
        file=candidate.file,
        raw_text=candidate.text.strip(),
        agent=candidate.agent,
    )
    if any(_source_key(existing) == _source_key(source) for existing in item.sources):
        return False
    seen_day = candidate.day or today.isoformat()
    previous_last_day = item.last_seen_day
    new_day = seen_day not in item.seen_days or seen_day > previous_last_day
    item.sources.append(source)
    if seen_day not in item.seen_days:
        item.seen_days.append(seen_day)
    if not item.last_seen_day or seen_day > item.last_seen_day:
        item.last_seen_day = seen_day
    if not item.created_at:
        item.created_at = stamp
    item.version += 1
    item.updated_at = stamp
    old_priority = item.priority
    item.priority = priority_higher(item.priority, _valid_priority(candidate.priority))
    priority_upgraded = item.priority != old_priority
    if priority_upgraded:
        # 优先级升级后按新优先级刷新默认 TTL（0 / 缺省仍按设置映射）
        item.ttl.ttl_days = ttl_days_for(settings, item.priority)
    if not item.project and candidate.project.strip():
        item.project = candidate.project.strip()
    title = refine_title_local(item.title or candidate.text)
    if title:
        item.title = title
    addition_parts: list[str] = []
    if candidate.detail.strip():
        addition_parts.append(candidate.detail.strip())
    if candidate.text.strip() and candidate.text.strip() != item.title:
        original = candidate.text.strip()
        if original not in addition_parts:
            addition_parts.append(original)
    for part in addition_parts:
        item.detail = _append_detail(item.detail, part)
    if candidate.due_at:
        due = _clean_optional_str(candidate.due_at)
        if due and (not item.ttl.due_at or due < item.ttl.due_at):
            item.ttl.due_at = due
    if priority_upgraded and item.ttl.ttl_days is not None:
        base = _parse_day(item.last_seen_day) or today
        item.ttl.expires_at = _add_days(base, item.ttl.ttl_days)
    elif settings.auto_extend_on_mention and new_day:
        if item.ttl.ttl_days is not None:
            base = _parse_day(item.last_seen_day) or today
            item.ttl.expires_at = _add_days(base, item.ttl.ttl_days)
        item.ttl.auto_extend_on_mention = True
    if item.status == STATUS_EXPIRED:
        item.status = STATUS_OPEN
        item.resolution = TodoResolution()
        _revive_ttl(item, settings, today)
        event = "reopened"
        note = "再次提及，自动恢复并续期"
    else:
        event = "merged"
        note = f"合并来源 {seen_day}"
    item.history.append(
        TodoHistoryEntry(
            v=item.version,
            at=stamp,
            event=event,
            by="system",
            note=note,
        )
    )
    return True


def ingest_candidates(
    ledger: TodoLedger,
    candidates: list[TodoCandidate],
    settings: kb.TodoSettings | None = None,
    *,
    today: date | str | None = None,
    now: datetime | str | None = None,
) -> dict[str, list[str]]:
    """L1 本地规则入账 / 合并：归一化标题 + 项目匹配，0 模型成本。"""
    cfg = settings or kb.TodoSettings()
    anchor = _today(today, now)
    stamp = _iso(now)
    created: list[str] = []
    merged: list[str] = []
    skipped: list[str] = []
    # 同一批里的重复候选也要合并
    for candidate in candidates:
        candidate = TodoCandidate(
            day=candidate.day or anchor.isoformat(),
            text=(candidate.text or "").strip(),
            priority=_valid_priority(candidate.priority),
            project=(candidate.project or "").strip(),
            agent=(candidate.agent or "").strip(),
            detail=(candidate.detail or "").strip(),
            due_at=_clean_optional_str(candidate.due_at),
            file=str(candidate.file or ""),
        )
        if not candidate.text:
            continue
        incoming_source = TodoSource(
            day=candidate.day,
            file=candidate.file,
            raw_text=candidate.text,
            agent=candidate.agent,
        )
        known_source = None
        for item in ledger.items:
            if any(_source_key(existing) == _source_key(incoming_source) for existing in item.sources):
                known_source = item
                break
        if known_source is not None:
            skipped.append(known_source.id)
            continue
        key = merge_key(refine_title_local(candidate.text), candidate.project) if len(candidate.text) <= TITLE_HARD_LIMIT else merge_key(candidate.text, candidate.project)
        match = None
        # 优先匹配规范化 key；同时兼容超长原文与精简后标题之间的匹配
        normalized_full = merge_key(candidate.text, candidate.project)
        for item in ledger.items:
            if item.status not in (*ACTIVE_STATUSES, STATUS_EXPIRED):
                continue
            if item.key in (key, normalized_full):
                match = item
                break
        if match is None:
            item = _new_item_from_candidate(
                candidate, cfg, stamp=stamp, today=anchor
            )
            ledger.items.append(item)
            created.append(item.id)
            continue
        before_version = match.version
        changed = _merge_candidate(
            match, candidate, cfg, stamp=stamp, today=anchor
        )
        if changed:
            merged.append(match.id)
        else:
            skipped.append(match.id)
            _ = before_version
    if created or merged:
        ledger.updated_at = stamp
    return {"created": created, "merged": merged, "skipped": skipped}


# ---------------------------------------------------------------------------
# 查找与用户兜底操作
# ---------------------------------------------------------------------------


def find_item(ledger: TodoLedger, query: str) -> LedgerItem:
    """按 ID 或文本查找唯一待办条目；找不到 / 有歧义时抛 LedgerError。"""
    raw = (query or "").strip()
    if not raw:
        raise LedgerError("待办条目不能为空")
    found = ledger.find(raw)
    if found is not None:
        return found
    normalized = normalize_text(raw)
    exact = [
        item
        for item in ledger.items
        if normalize_text(item.title) == normalized
        or any(normalize_text(source.raw_text) == normalized for source in item.sources)
    ]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        active = [item for item in exact if item.status in ACTIVE_STATUSES]
        if len(active) == 1:
            return active[0]
        raise LedgerError(f"匹配到多条待办，请改用 ID 精确指定：{raw}")
    partial = [
        item
        for item in ledger.items
        if normalized in normalize_text(item.title)
        or any(normalized in normalize_text(source.raw_text) for source in item.sources)
    ]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        raise LedgerError(f"匹配到多条待办，请改用 ID 精确指定：{raw}")
    raise LedgerError(f"未找到待办：{raw}")


def _record_history(
    item: LedgerItem,
    *,
    event: str,
    by: str,
    stamp: str,
    note: str = "",
) -> None:
    item.version += 1
    item.updated_at = stamp
    item.history.append(
        TodoHistoryEntry(
            v=item.version, at=stamp, event=event, by=by, note=note
        )
    )


def _sync_markdown_complete(
    todo: Path,
    item: LedgerItem,
    settings: kb.TodoSettings,
    *,
    now: datetime | None = None,
) -> list[Path]:
    if not settings.sync_markdown_checkbox:
        return []
    changed: list[Path] = []
    seen: set[tuple[str, str]] = set()
    for source in item.sources:
        key = (source.day, source.raw_text)
        if not source.day or not source.raw_text or key in seen:
            continue
        seen.add(key)
        try:
            changed.append(
                kb.complete_open_todo(todo, source.day, source.raw_text, now=now)
            )
        except (OSError, ValueError):
            # 原 Markdown 已勾选 / 已删除时不影响账本完成
            continue
    return changed


def _sync_markdown_reopen(
    todo: Path,
    item: LedgerItem,
    settings: kb.TodoSettings,
    *,
    now: datetime | None = None,
) -> list[Path]:
    if not settings.sync_markdown_checkbox:
        return []
    changed: list[Path] = []
    seen: set[tuple[str, str]] = set()
    for source in item.sources:
        key = (source.day, source.raw_text)
        if not source.day or not source.raw_text or key in seen:
            continue
        seen.add(key)
        try:
            changed.append(
                kb.reopen_todo_line(todo, source.day, source.raw_text, now=now)
            )
        except (OSError, ValueError):
            # 原 Markdown 未勾选 / 已删除时不影响账本重开
            continue
    return changed


def complete_item(
    todo: Path | str,
    query: str,
    *,
    settings: kb.TodoSettings | None = None,
    now: datetime | str | None = None,
    today: date | str | None = None,
    sync_markdown: bool | None = None,
) -> LedgerItem:
    """用户手动兜底完成：账本置 ``done``，按配置回写 Markdown 勾选（写前备份）。"""
    ledger = load_ledger(todo)
    if ledger is None:
        raise LedgerError("还没有待办账本，先运行 sift todo migrate")
    item = find_item(ledger, query)
    stamp = _iso(now)
    item.status = STATUS_DONE
    item.resolution = TodoResolution(
        by="user",
        confidence=1.0,
        evidence="用户手动完成",
        evidence_ref="",
        resolved_at=stamp,
    )
    _record_history(item, event="completed", by="user", stamp=stamp)
    ledger.updated_at = stamp
    todo_dir = _resolve_todo_dir(todo)
    cfg = settings or kb.load_todo_settings(todo_dir)
    if sync_markdown is False:
        cfg = kb.TodoSettings(**{**cfg.as_dict(), "sync_markdown_checkbox": False})
    save_ledger(todo, ledger, now=now)
    _sync_markdown_complete(
        todo_dir, item, cfg, now=_now(now) if now is not None else None
    )
    return item


def _reject_lock(item: LedgerItem, feedback: str) -> None:
    hashes = list(item.guard.rejected_evidence_hashes)
    candidates = [*item.evidence_hashes]
    if feedback:
        candidates.append(
            "sha256:" + hashlib.sha256(feedback.encode("utf-8")).hexdigest()
        )
    for value in candidates:
        if value and value not in hashes:
            hashes.append(value)
    item.guard.rejected_evidence_hashes = hashes
    item.guard.user_locked_open = True


def reopen_item(
    todo: Path | str,
    query: str,
    *,
    settings: kb.TodoSettings | None = None,
    today: date | str | None = None,
    now: datetime | str | None = None,
    note: str = "",
    sync_markdown: bool | None = None,
) -> LedgerItem:
    """用户撤回 / 驳回：回到 ``open``，LLM 判定过的条目写入防误判锁。"""
    ledger = load_ledger(todo)
    if ledger is None:
        raise LedgerError("还没有待办账本，先运行 sift todo migrate")
    item = find_item(ledger, query)
    previous = item.status
    stamp = _iso(now)
    anchor = _today(today, now)
    todo_dir = _resolve_todo_dir(todo)
    cfg = settings or kb.load_todo_settings(todo_dir)
    if previous in LLM_RESOLVED_STATUSES:
        _reject_lock(item, item.resolution.evidence)
    expired_or_overdue = previous == STATUS_EXPIRED or (
        item.ttl.due_at is not None
        and (_parse_day(item.ttl.due_at) or anchor)
        + timedelta(days=max(0, cfg.due_grace_days))
        < anchor
    )
    if expired_or_overdue:
        _revive_ttl(item, cfg, anchor)
    elif item.ttl.expires_at and (_parse_day(item.ttl.expires_at) or anchor) < anchor:
        if item.ttl.ttl_days is not None:
            item.ttl.expires_at = _add_days(anchor, item.ttl.ttl_days)
    item.status = STATUS_OPEN
    item.resolution = TodoResolution()
    event = "reopened" if previous != STATUS_NEEDS_CONFIRM else "rejected"
    _record_history(
        item,
        event=event,
        by="user",
        stamp=stamp,
        note=note or ("用户驳回疑似完成" if previous == STATUS_NEEDS_CONFIRM else "用户撤回"),
    )
    ledger.updated_at = stamp
    save_ledger(todo, ledger, now=now)
    if sync_markdown is not False:
        _sync_markdown_reopen(
            todo_dir, item, cfg, now=_now(now) if now is not None else None
        )
    return item


def snooze_item(
    todo: Path | str,
    query: str,
    *,
    days: int = 7,
    settings: kb.TodoSettings | None = None,
    today: date | str | None = None,
    now: datetime | str | None = None,
) -> LedgerItem:
    """延期 N 天并恢复 ``open``；有截止日则从较晚者顺延。"""
    if days <= 0:
        raise LedgerError("延期天数必须大于 0")
    ledger = load_ledger(todo)
    if ledger is None:
        raise LedgerError("还没有待办账本，先运行 sift todo migrate")
    item = find_item(ledger, query)
    stamp = _iso(now)
    anchor = _today(today, now)
    if item.ttl.due_at:
        due = _parse_day(item.ttl.due_at) or anchor
        base_due = max(anchor, due)
        item.ttl.due_at = (base_due + timedelta(days=days)).isoformat()
    if item.ttl.ttl_days is not None:
        expires = _parse_day(item.ttl.expires_at) or anchor
        base_exp = max(anchor, expires)
        item.ttl.expires_at = (base_exp + timedelta(days=days)).isoformat()
    else:
        # 即使默认永不过期，显式延期后也写入新的复核日期
        item.ttl.expires_at = (anchor + timedelta(days=days)).isoformat()
    previous = item.status
    item.status = STATUS_OPEN
    item.resolution = TodoResolution()
    _record_history(
        item,
        event="snoozed",
        by="user",
        stamp=stamp,
        note=f"延期 {days} 天（原状态：{previous}）",
    )
    ledger.updated_at = stamp
    save_ledger(todo, ledger, now=now)
    return item


def pin_item(
    todo: Path | str,
    query: str,
    *,
    pinned: bool = True,
    now: datetime | str | None = None,
) -> LedgerItem:
    """置顶 / 取消置顶账本条目。"""
    ledger = load_ledger(todo)
    if ledger is None:
        raise LedgerError("还没有待办账本，先运行 sift todo migrate")
    item = find_item(ledger, query)
    if item.pinned == pinned:
        return item
    item.pinned = pinned
    stamp = _iso(now)
    _record_history(
        item,
        event="pinned" if pinned else "unpinned",
        by="user",
        stamp=stamp,
    )
    ledger.updated_at = stamp
    save_ledger(todo, ledger, now=now)
    return item


def refresh_ledger(
    todo: Path | str,
    settings: kb.TodoSettings | None = None,
    *,
    today: date | str | None = None,
    now: datetime | str | None = None,
    save: bool = True,
) -> tuple[TodoLedger | None, dict[str, list[str]]]:
    """加载账本并执行本地 TTL 扫描与归档清理；有变化时落盘（写前备份）。"""
    ledger = load_ledger(todo)
    if ledger is None:
        return None, {"expired": [], "pruned": []}
    todo_dir = _resolve_todo_dir(todo)
    cfg = settings or kb.load_todo_settings(todo_dir)
    expired = apply_ttl(ledger, cfg, today=today, now=now)
    pruned = prune_archived(ledger, cfg, today=today, now=now)
    if save and (expired or pruned):
        save_ledger(todo, ledger, now=now, backup=True)
    return ledger, {"expired": expired, "pruned": pruned}


# ---------------------------------------------------------------------------
# 旧库迁移
# ---------------------------------------------------------------------------


def _scan_all_open(todo: Path, *, today: date) -> list[TodoCandidate]:
    """扫描待办目录内所有日期文件（不限窗口）的未勾选条目。"""
    candidates: list[TodoCandidate] = []
    if not todo.is_dir():
        return candidates
    files: list[tuple[date, Path]] = []
    for path in todo.iterdir():
        name = path.name
        if not kb.TODO_DAY_FILE.match(name):
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            day_value = date.fromisoformat(name[:-3])
        except (OSError, ValueError):
            continue
        files.append((day_value, path))
    files.sort(key=lambda entry: entry[0])
    for day_value, path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for item in kb._parse_open_todos(text, day_value.isoformat(), path):
            candidates.append(TodoCandidate.from_open_todo(item))
    _ = today
    return candidates


def migrate_legacy(
    todo: Path | str,
    *,
    settings: kb.TodoSettings | None = None,
    today: date | str | None = None,
    now: datetime | str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """幂等迁移：把 `raw/todo/*.md` 的未完成待办入账并做 TTL 扫描。"""
    root = ledger_root(todo)
    todo_dir = _resolve_todo_dir(todo)
    cfg = settings or kb.load_todo_settings(todo_dir)
    anchor = _today(today, now)
    ledger = load_ledger(root)
    existed = ledger is not None
    if ledger is None:
        ledger = TodoLedger(schema_version=SCHEMA_VERSION, updated_at=_iso(now))
        ledger.budget.date = anchor.isoformat()
    candidates = _scan_all_open(todo_dir, today=anchor)
    result = ingest_candidates(ledger, candidates, cfg, today=anchor, now=now)
    expired = apply_ttl(ledger, cfg, today=anchor, now=now)
    pruned = prune_archived(ledger, cfg, today=anchor, now=now)
    changed = (
        not existed
        or bool(result["created"])
        or bool(result["merged"])
        or bool(expired)
        or bool(pruned)
    )
    if not dry_run and changed:
        save_ledger(root, ledger, now=now, backup=True)
    return {
        "ledger": str(root / LEDGER_FILE),
        "existed": existed,
        "created": result["created"],
        "merged": result["merged"],
        "skipped": result["skipped"],
        "expired": expired,
        "pruned": pruned,
        "item_count": len(ledger.items),
        "dry_run": bool(dry_run),
    }


# 兼容短名
migrate = migrate_legacy
complete = complete_item
reopen = reopen_item
snooze = snooze_item


# ---------------------------------------------------------------------------
# 展示辅助
# ---------------------------------------------------------------------------


def public_item(item: LedgerItem, *, todo_dir: Path | None = None) -> dict[str, Any]:
    """给 CLI / App 用的条目字典：完整契约字段 + 旧字段别名。"""
    data = item.to_dict()
    source = item.sources[-1] if item.sources else TodoSource()
    file_path = source.file
    if not file_path and todo_dir is not None and source.day:
        file_path = str(todo_dir / f"{source.day}.md")
    data.update(
        {
            "text": item.title,
            "day": item.last_seen_day or source.day,
            "source": source.agent,
            "file": file_path,
            "duplicate_days": [
                day for day in item.seen_days if day != (item.last_seen_day or source.day)
            ],
            "mentions": count_mentions(item),
        }
    )
    return data


def count_mentions(item: LedgerItem) -> int:
    return max(len(item.seen_days), len(item.sources))


def days_until_expiry(item: LedgerItem, today: date | str | None = None) -> int | None:
    """临期倒计时（天）；无截止日 / 永不过期 / 已过期返回 None。"""
    anchor = _today(today)
    target = _parse_day(item.ttl.due_at) or _parse_day(item.ttl.expires_at)
    if target is None:
        return None
    return (target - anchor).days


def evidence_hash(payload: Any) -> str:
    if isinstance(payload, str):
        text = payload
    else:
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


# 导出常用工具，便于测试与调用方使用
__all__ = [
    "ACTIVE_STATUSES",
    "BACKUP_DIRNAME",
    "LEDGER_FILE",
    "LedgerBudget",
    "LedgerError",
    "LedgerItem",
    "SCHEMA_VERSION",
    "STATUSES",
    "TITLE_HARD_LIMIT",
    "TITLE_SOFT_LIMIT",
    "TodoCandidate",
    "TodoGuard",
    "TodoHistoryEntry",
    "TodoLedger",
    "TodoResolution",
    "TodoSource",
    "TodoTTL",
    "apply_ttl",
    "complete_item",
    "count_mentions",
    "days_until_expiry",
    "evidence_hash",
    "find_item",
    "has_ledger",
    "ingest_candidates",
    "ledger_path",
    "ledger_root",
    "load_ledger",
    "load_or_create_ledger",
    "migrate_legacy",
    "new_id",
    "pin_item",
    "prune_archived",
    "public_item",
    "refresh_ledger",
    "reopen_item",
    "save_ledger",
    "snooze_item",
]
