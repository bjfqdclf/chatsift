"""待办自动对账：证据收集、SHA256 变更闸门、日内预算、严格 JSON 校验与回写。

`reconcile()` 在本地 L1 合并与 TTL 扫描之上，用一次批处理模型调用同时完成：

* 语义归并（新候选与已有活跃事项合并）；
* 超长标题精炼（原文保留进 ``detail``）；
* 完成 / 覆盖判定（按置信度分级为 ``auto_done`` / ``needs_confirm`` / 保持 ``open``）。

`sync_local()` 是零模型成本的本地入账 + TTL 扫描，供 digest 等写盘链路复用。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from chatsift import api, kb, todo_ledger
from chatsift.parse import split_sections

EVIDENCE_DAYS = 7
MAX_COMPLETION_ENTRIES = 200
_FENCE_RE = re.compile(r"^```(?:json)?\s*\n(.*?)\n```\s*$", re.DOTALL)

_ALLOWED_ACTIONS = {
    "keep",
    "open",
    "complete",
    "auto_done",
    "needs_confirm",
    "superseded",
    "rename",
    "merge",
}
_DECISION_KEYS = {
    "id",
    "action",
    "confidence",
    "title",
    "detail",
    "evidence",
    "evidence_ref",
    "merge_into",
}
_COMPLETION_ACTIONS = {"complete", "auto_done", "needs_confirm"}
_RESOLUTION_ACTIONS = _COMPLETION_ACTIONS | {"superseded"}


class ReconcileError(RuntimeError):
    """自动对账失败：模型返回非法 JSON / 字段不合契约 / 调用失败。"""


@dataclass
class ReconcileResult:
    """一次自动对账的结果（CLI JSON 与测试共用）。"""

    date: date
    status: str = "ok"
    skipped: bool = False
    reason: str = ""
    dry_run: bool = False
    ledger_path: str = ""
    evidence_hash: str = ""
    llm_called: bool = False
    calls_used: int = 0
    max_calls: int = 3
    budget_date: str = ""
    last_reconcile_at: str | None = None
    last_evidence_hash: str = ""
    created: list[str] = field(default_factory=list)
    merged_local: list[str] = field(default_factory=list)
    expired: list[str] = field(default_factory=list)
    pruned: list[str] = field(default_factory=list)
    auto_done: list[str] = field(default_factory=list)
    needs_confirm: list[str] = field(default_factory=list)
    superseded: list[str] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)
    refined: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    written: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "status": self.status,
            "skipped": self.skipped,
            "reason": self.reason,
            "dry_run": self.dry_run,
            "ledger": self.ledger_path,
            "evidence_hash": self.evidence_hash,
            "llm_called": self.llm_called,
            "budget": {
                "date": self.budget_date,
                "llm_calls_used": self.calls_used,
                "max_llm_calls_per_day": self.max_calls,
                "last_reconcile_at": self.last_reconcile_at,
                "last_evidence_hash": self.last_evidence_hash,
            },
            "created": list(self.created),
            "merged_local": list(self.merged_local),
            "expired": list(self.expired),
            "pruned": list(self.pruned),
            "auto_done": list(self.auto_done),
            "needs_confirm": list(self.needs_confirm),
            "superseded": list(self.superseded),
            "merged": list(self.merged),
            "refined": list(self.refined),
            "blocked": list(self.blocked),
            "written": list(self.written),
        }


# ---------------------------------------------------------------------------
# 本地入账与路径辅助
# ---------------------------------------------------------------------------


def _resolve_todo(path: Path | str) -> Path:
    return todo_ledger._resolve_todo_dir(path)


def _resolve_wiki(todo_dir: Path, wiki_dir: Path | str | None) -> Path | None:
    if wiki_dir is not None:
        return Path(wiki_dir)
    root = todo_ledger.ledger_root(todo_dir)
    for name in ("wiki", "SiftWiki"):
        candidate = root / name
        if candidate.is_dir():
            return candidate
    return None


def _prepare_ledger(
    todo_dir: Path,
    cfg: kb.TodoSettings,
    anchor: date,
    stamp: str,
    *,
    now: datetime | str | None = None,
) -> tuple[todo_ledger.TodoLedger, bool, dict[str, Any], bool]:
    """加载 / 初始化账本，执行 L1 入账、TTL 过期与归档清理（不落盘）。"""
    root = todo_ledger.ledger_root(todo_dir)
    ledger = todo_ledger.load_ledger(root)
    existed = ledger is not None
    if ledger is None:
        ledger = todo_ledger.TodoLedger(
            schema_version=todo_ledger.SCHEMA_VERSION, updated_at=stamp
        )
        ledger.budget.date = anchor.isoformat()
        budget_reset = False
    else:
        budget_reset = ledger.budget.date != anchor.isoformat()
        if budget_reset:
            ledger.budget.date = anchor.isoformat()
            ledger.budget.llm_calls_used = 0
            ledger.budget.last_reconcile_at = None

    candidates = todo_ledger._scan_all_open(todo_dir, today=anchor)
    collected = todo_ledger.ingest_candidates(
        ledger, candidates, cfg, today=anchor, now=now
    )
    expired = todo_ledger.apply_ttl(ledger, cfg, today=anchor, now=now)
    pruned = todo_ledger.prune_archived(ledger, cfg, today=anchor, now=now)
    local = {
        "created": list(collected["created"]),
        "merged_local": list(collected["merged"]),
        "expired": list(expired),
        "pruned": list(pruned),
        "budget_reset": budget_reset,
        "item_count": len(ledger.items),
        "existed": existed,
    }
    return ledger, existed, local, budget_reset


def sync_local(
    todo: Path | str,
    *,
    settings: kb.TodoSettings | None = None,
    today: date | str | None = None,
    now: datetime | str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """零模型成本本地同步：扫描旧 / 新待办 Markdown 入账 + TTL + 归档清理。"""
    todo_dir = _resolve_todo(todo)
    cfg = settings or kb.load_todo_settings(todo_dir)
    anchor = todo_ledger._today(today, now)
    stamp = todo_ledger._iso(now)
    ledger, existed, local, _ = _prepare_ledger(
        todo_dir, cfg, anchor, stamp, now=now
    )
    changed = (
        not existed
        or bool(local["created"])
        or bool(local["merged_local"])
        or bool(local["expired"])
        or bool(local["pruned"])
        or bool(local["budget_reset"])
    )
    if changed and not dry_run:
        root = todo_ledger.ledger_root(todo_dir)
        todo_ledger.save_ledger(root, ledger, now=now, backup=True)
    return {
        "ledger": str(todo_ledger.ledger_path(todo_dir)),
        "existed": existed,
        "created": local["created"],
        "merged": local["merged_local"],
        "expired": local["expired"],
        "pruned": local["pruned"],
        "item_count": len(ledger.items),
        "changed": bool(changed),
        "saved": bool(changed and not dry_run),
        "dry_run": dry_run,
    }


# ---------------------------------------------------------------------------
# 证据收集与 SHA256
# ---------------------------------------------------------------------------


def _recent_days(anchor: date, days: int = EVIDENCE_DAYS) -> list[date]:
    return [anchor - timedelta(days=offset) for offset in range(days - 1, -1, -1)]


def _collect_todo_completions(todo_dir: Path, anchor: date) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    for day in _recent_days(anchor):
        path = todo_dir / f"{day.isoformat()}.md"
        if not path.is_file():
            continue
        try:
            markdown = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        sections = split_sections(markdown)
        for line in sections.get("今日完成", []):
            text = line.strip()
            if text.startswith(("- ", "* ")):
                entries.append(
                    {"day": day.isoformat(), "source": "todo-done", "text": text[2:].strip()}
                )
        for line in sections.get("待办", []):
            stripped = line.strip()
            if stripped.startswith("- [x]"):
                body = stripped[len("- [x]") :].lstrip()
                head = body.split("｜")[0].strip()
                if head and head not in kb.TODO_PLACEHOLDERS:
                    entries.append(
                        {
                            "day": day.isoformat(),
                            "source": "todo-checked",
                            "text": head,
                        }
                    )
    return entries


def _collect_session_completions(
    todo_dir: Path, anchor: date
) -> list[dict[str, str]]:
    root = todo_ledger.ledger_root(todo_dir)
    # 新布局 raw/sessions/<day>/*.md；旧布局 Daily/<day>/*.md
    roots = [root / "raw" / "sessions", root / "Daily"]
    entries: list[dict[str, str]] = []
    for day in _recent_days(anchor):
        for base in roots:
            folder = base / day.isoformat()
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.md")):
                if path.name.startswith("_") or path.is_symlink() or not path.is_file():
                    continue
                try:
                    markdown = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                lines = split_sections(markdown).get("今日完成", [])
                text = "\n".join(line for line in lines if line.strip()).strip()
                if text:
                    entries.append(
                        {
                            "day": day.isoformat(),
                            "source": path.stem,
                            "text": text,
                        }
                    )
    return entries


def _completion_evidence_id(entry: dict[str, str]) -> str:
    key = json.dumps(
        [entry.get("day", ""), entry.get("source", ""), entry.get("text", "")],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return "ev_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def collect_evidence(
    todo: Path | str,
    ledger: todo_ledger.TodoLedger,
    *,
    today: date | str | None = None,
) -> dict[str, Any]:
    """收集对账证据：活跃待办精简清单 + 近期完成记录。"""
    todo_dir = _resolve_todo(todo)
    anchor = todo_ledger._today(today)
    active = []
    for item in sorted(ledger.items, key=lambda entry: entry.id):
        if item.status not in todo_ledger.ACTIVE_STATUSES:
            continue
        active.append(
            {
                "id": item.id,
                "version": item.version,
                "title": item.title,
                "detail": item.detail,
                "status": item.status,
                "priority": item.priority,
                "project": item.project,
                "pinned": item.pinned,
                "last_seen_day": item.last_seen_day,
                "seen_days": list(item.seen_days),
                "mentions": todo_ledger.count_mentions(item),
                "ttl": item.ttl.to_dict(),
            }
        )
    completions = (
        _collect_session_completions(todo_dir, anchor)
        + _collect_todo_completions(todo_dir, anchor)
    )
    # 去重后稳定排序；限制长度，避免长会话把对账输入撑爆
    unique: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for entry in completions:
        key = (entry["day"], entry["source"], entry["text"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(entry)
    unique.sort(key=lambda entry: (entry["day"], entry["source"], entry["text"]))
    if len(unique) > MAX_COMPLETION_ENTRIES:
        unique = unique[-MAX_COMPLETION_ENTRIES:]
    completions = [
        {**entry, "id": _completion_evidence_id(entry)}
        for entry in unique
    ]
    return {"active": active, "completions": completions}


def evidence_hash(evidence: dict[str, Any]) -> str:
    return todo_ledger.evidence_hash(evidence)


# ---------------------------------------------------------------------------
# 提示词与严格 JSON 校验
# ---------------------------------------------------------------------------


def build_prompt(evidence: dict[str, Any], target: date) -> str:
    """构造单次批处理对账提示词。"""
    payload = json.dumps(evidence, ensure_ascii=False, sort_keys=True)
    return (
        "你是待办账本的自动对账器。今天是 "
        f"{target.isoformat()}。\n"
        "请只输出一个严格 JSON 对象，不要输出 Markdown 或解释文字。\n"
        "JSON 必须形如：\n"
        '{"items":[{"id":"td_...","action":"keep|complete|superseded|rename|merge",'
        '"confidence":0.0,"title":"可选精炼标题","detail":"可补充细节",'
        '"evidence":"一句依据","evidence_ref":"completions 中的证据 id","merge_into":"td_..."}]}\n'
        "规则：\n"
        "1. 只处理 active 中列出的 id，不要编造 id；每个 id 最多一条。\n"
        "2. 若 completions 明确证明某待办已完成，action 用 complete 并给 confidence"
        " 与 evidence；evidence_ref 必须填写 completions 中实际支持该判断的 id，"
        "不得编造。confidence >= 0.85 且引用有效才视为高置信完成，"
        "0.55~0.85 进入待确认；引用缺失或不在输入中时不得自动完成。\n"
        "3. 若新进展覆盖 / 替代了某待办，action 用 superseded 并给 confidence 与 evidence，"
        "evidence_ref 同样必须引用 completions 中的真实 id，否则不会生效。\n"
        "4. 若某条新候选与另一条活跃待办是同一事项，对重复项用 merge 并填 merge_into 目标 id，"
        "不要编造目标。\n"
        "5. 若标题超过 20 字、含括号长细节或表达啰嗦，用 rename 给出不超过 20 字的精炼标题"
        "（动词 + 对象 + 关键限定），并把细节写进 detail；硬上限 28 字。\n"
        "6. 没有把握就 keep 或降低 confidence，不要乱猜。\n"
        "7. detail / title 只做增量补充，不要删除已有信息。\n"
        f"输入证据：\n{payload}"
    )


def parse_response(text: str) -> list[dict[str, Any]]:
    """严格校验模型返回 JSON，返回规范化的 decisions 列表。"""
    raw = (text or "").strip()
    fenced = _FENCE_RE.match(raw)
    if fenced:
        raw = fenced.group(1).strip()
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ReconcileError(f"对账模型返回的不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise ReconcileError("对账模型返回的 JSON 顶层必须是对象")
    extra = set(payload) - {"items"}
    if extra:
        raise ReconcileError(f"对账 JSON 含未知顶层字段：{', '.join(sorted(extra))}")
    if "items" not in payload or not isinstance(payload["items"], list):
        raise ReconcileError("对账 JSON 缺少 items 数组")

    decisions: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, entry in enumerate(payload["items"]):
        if not isinstance(entry, dict):
            raise ReconcileError(f"对账 JSON 第 {index + 1} 项必须是对象")
        extra_keys = set(entry) - _DECISION_KEYS
        if extra_keys:
            raise ReconcileError(
                f"对账 JSON 第 {index + 1} 项含未知字段：{', '.join(sorted(extra_keys))}"
            )
        raw_id = entry.get("id")
        if not isinstance(raw_id, str) or not raw_id.strip():
            raise ReconcileError(f"对账 JSON 第 {index + 1} 项缺少 id")
        item_id = raw_id.strip()
        if item_id in seen_ids:
            raise ReconcileError(f"对账 JSON 重复处理同一条待办：{item_id}")
        seen_ids.add(item_id)

        action = entry.get("action")
        if not isinstance(action, str) or action.strip() not in _ALLOWED_ACTIONS:
            raise ReconcileError(
                f"对账 JSON 第 {index + 1} 项 action 非法：{action!r}"
            )
        action = action.strip()
        decision: dict[str, Any] = {"id": item_id, "action": action}

        if action in _RESOLUTION_ACTIONS:
            raw_conf = entry.get("confidence")
            if isinstance(raw_conf, bool) or not isinstance(raw_conf, (int, float)):
                raise ReconcileError(
                    f"对账 JSON 第 {index + 1} 项 {action} 需要 0~1 的 confidence"
                )
            confidence = float(raw_conf)
            if not 0.0 <= confidence <= 1.0:
                raise ReconcileError(
                    f"对账 JSON 第 {index + 1} 项 confidence 超出 0~1：{confidence}"
                )
            decision["confidence"] = confidence
            evidence_text = entry.get("evidence")
            if not isinstance(evidence_text, str) or not evidence_text.strip():
                raise ReconcileError(
                    f"对账 JSON 第 {index + 1} 项 {action} 缺少 evidence"
                )
            decision["evidence"] = evidence_text.strip()
            ref = entry.get("evidence_ref")
            if ref is not None and not isinstance(ref, str):
                raise ReconcileError(
                    f"对账 JSON 第 {index + 1} 项 evidence_ref 必须是字符串"
                )
            decision["evidence_ref"] = (ref or "").strip()
        else:
            if "confidence" in entry:
                raw_conf = entry["confidence"]
                if (
                    isinstance(raw_conf, bool)
                    or not isinstance(raw_conf, (int, float))
                    or not 0.0 <= float(raw_conf) <= 1.0
                ):
                    raise ReconcileError(
                        f"对账 JSON 第 {index + 1} 项 confidence 非法"
                    )
                decision["confidence"] = float(raw_conf)
            for key in ("evidence", "evidence_ref"):
                if key in entry:
                    value = entry[key]
                    if not isinstance(value, str):
                        raise ReconcileError(
                            f"对账 JSON 第 {index + 1} 项 {key} 必须是字符串"
                        )
                    decision[key] = value.strip()

        if "title" in entry and entry["title"] is not None:
            title = entry["title"]
            if not isinstance(title, str):
                raise ReconcileError(f"对账 JSON 第 {index + 1} 项 title 必须是字符串")
            title = " ".join(title.split())
            if not title:
                raise ReconcileError(f"对账 JSON 第 {index + 1} 项 title 不能为空")
            if len(title) > todo_ledger.TITLE_HARD_LIMIT:
                raise ReconcileError(
                    f"对账 JSON 第 {index + 1} 项 title 超过 "
                    f"{todo_ledger.TITLE_HARD_LIMIT} 字：{title}"
                )
            decision["title"] = title

        if "detail" in entry and entry["detail"] is not None:
            detail = entry["detail"]
            if not isinstance(detail, str):
                raise ReconcileError(f"对账 JSON 第 {index + 1} 项 detail 必须是字符串")
            if detail.strip():
                decision["detail"] = detail.strip()

        if action == "merge":
            merge_into = entry.get("merge_into")
            if not isinstance(merge_into, str) or not merge_into.strip():
                raise ReconcileError(
                    f"对账 JSON 第 {index + 1} 项 merge 缺少 merge_into"
                )
            if merge_into.strip() == item_id:
                raise ReconcileError(
                    f"对账 JSON 第 {index + 1} 项不能合并到自己：{item_id}"
                )
            decision["merge_into"] = merge_into.strip()

        if action == "rename" and not decision.get("title") and not decision.get("detail"):
            raise ReconcileError(
                f"对账 JSON 第 {index + 1} 项 rename 需要 title 或 detail"
            )
        decisions.append(decision)
    return decisions


def _validate_against_ledger(
    decisions: list[dict[str, Any]], ledger: todo_ledger.TodoLedger
) -> None:
    active = {
        item.id
        for item in ledger.items
        if item.status in todo_ledger.ACTIVE_STATUSES
    }
    merge_sources: set[str] = set()
    for decision in decisions:
        if decision["id"] not in active:
            raise ReconcileError(f"对账 JSON 引用了不存在的活跃待办：{decision['id']}")
        if decision["action"] == "merge":
            merge_sources.add(decision["id"])
    for decision in decisions:
        if decision["action"] != "merge":
            continue
        target = decision["merge_into"]
        if target not in active:
            raise ReconcileError(f"对账 JSON 合并目标不存在或已归档：{target}")
        if target in merge_sources:
            raise ReconcileError(f"对账 JSON 合并目标本身也被合并：{target}")


# ---------------------------------------------------------------------------
# 应用决策
# ---------------------------------------------------------------------------


def _guard_blocks(
    item: todo_ledger.LedgerItem, evidence: str, evidence_ref: str
) -> bool:
    if item.guard.user_locked_open:
        return True
    rejected = set(item.guard.rejected_evidence_hashes)
    if not rejected:
        return False
    if evidence and todo_ledger.evidence_hash(evidence) in rejected:
        return True
    if evidence_ref and evidence_ref in rejected:
        return True
    return False


def _record(item: todo_ledger.LedgerItem, *, event: str, note: str, stamp: str, by: str) -> None:
    item.version += 1
    item.updated_at = stamp
    item.history.append(
        todo_ledger.TodoHistoryEntry(
            v=item.version, at=stamp, event=event, by=by, note=note
        )
    )


def _apply_refinement(
    item: todo_ledger.LedgerItem,
    decision: dict[str, Any],
    *,
    stamp: str,
) -> bool:
    title = decision.get("title") or ""
    detail = decision.get("detail") or ""
    old_title = item.title
    changed = False
    if title and title != item.title:
        item.title = title
        if old_title and old_title not in item.detail:
            item.detail = todo_ledger._append_detail(item.detail, old_title)
        changed = True
    if detail:
        appended = todo_ledger._append_detail(item.detail, detail)
        if appended != item.detail:
            item.detail = appended
            changed = True
    if changed:
        note = f"精炼标题：{old_title} → {item.title}" if title and item.title != old_title else "补充细节"
        _record(item, event="refined", note=note, stamp=stamp, by="llm")
    return changed


def _merge_item_into(
    ledger: todo_ledger.TodoLedger,
    source: todo_ledger.LedgerItem,
    target: todo_ledger.LedgerItem,
    cfg: kb.TodoSettings,
    *,
    stamp: str,
    anchor: date,
) -> None:
    known = {todo_ledger._source_key(existing) for existing in target.sources}
    for source_ref in source.sources:
        key = todo_ledger._source_key(source_ref)
        if key not in known:
            target.sources.append(todo_ledger.TodoSource.from_dict(source_ref.to_dict()))
            known.add(key)
    target.seen_days = sorted(set(target.seen_days) | set(source.seen_days))
    if source.last_seen_day and source.last_seen_day > target.last_seen_day:
        target.last_seen_day = source.last_seen_day
    target.priority = todo_ledger.priority_higher(target.priority, source.priority)
    if not target.project and source.project:
        target.project = source.project
    target.pinned = target.pinned or source.pinned
    for text in (source.detail, source.title):
        if text and text != target.title:
            target.detail = todo_ledger._append_detail(target.detail, text)
    if source.ttl.due_at:
        if not target.ttl.due_at or source.ttl.due_at < target.ttl.due_at:
            target.ttl.due_at = source.ttl.due_at
    if source.ttl.ttl_days is not None and target.ttl.ttl_days is None:
        target.ttl.ttl_days = source.ttl.ttl_days
    if cfg.auto_extend_on_mention and target.ttl.ttl_days is not None:
        base = todo_ledger._parse_day(target.last_seen_day) or anchor
        target.ttl.expires_at = todo_ledger._add_days(base, target.ttl.ttl_days)
    _record(
        target,
        event="merged",
        note=f"语义合并 {source.id}（{source.title}）",
        stamp=stamp,
        by="llm",
    )
    ledger.items = [item for item in ledger.items if item.id != source.id]


def _apply_decisions(
    ledger: todo_ledger.TodoLedger,
    decisions: list[dict[str, Any]],
    cfg: kb.TodoSettings,
    todo_dir: Path,
    *,
    anchor: date,
    stamp: str,
    now: datetime | str | None,
    dry_run: bool,
    result: ReconcileResult,
    evidence_ids: set[str] | None = None,
) -> bool:
    changed = False
    valid_evidence_ids = set(evidence_ids or ())
    by_id = {item.id: item for item in ledger.items}
    # 先语义合并，避免后续决策引用已删除的重复项
    for decision in decisions:
        if decision["action"] != "merge":
            continue
        source = by_id.get(decision["id"])
        target = by_id.get(decision["merge_into"])
        if source is None or target is None:
            continue
        _merge_item_into(ledger, source, target, cfg, stamp=stamp, anchor=anchor)
        by_id.pop(source.id, None)
        result.merged.append(target.id)
        changed = True
        if decision.get("title") or decision.get("detail"):
            if _apply_refinement(target, decision, stamp=stamp):
                result.refined.append(target.id)

    auto_threshold = cfg.auto_reconcile.auto_complete_threshold
    confirm_threshold = cfg.auto_reconcile.confirm_threshold
    for decision in decisions:
        action = decision["action"]
        if action == "merge":
            continue
        item = by_id.get(decision["id"])
        if item is None or item.status not in todo_ledger.ACTIVE_STATUSES:
            continue
        if action in {"keep", "open"}:
            if decision.get("title") or decision.get("detail"):
                if _apply_refinement(item, decision, stamp=stamp):
                    result.refined.append(item.id)
                    changed = True
            continue
        if action in {"rename"}:
            if _apply_refinement(item, decision, stamp=stamp):
                result.refined.append(item.id)
                changed = True
            continue
        if action in _COMPLETION_ACTIONS:
            confidence = decision["confidence"]
            evidence = decision["evidence"]
            raw_ref = decision.get("evidence_ref") or ""
            evidence_ref = raw_ref or todo_ledger.evidence_hash(evidence)
            if _guard_blocks(item, evidence, evidence_ref):
                result.blocked.append(item.id)
                continue
            if confidence < confirm_threshold:
                continue
            if decision.get("title") or decision.get("detail"):
                if _apply_refinement(item, decision, stamp=stamp):
                    result.refined.append(item.id)
                    changed = True
            ref_matches_input = bool(raw_ref) and raw_ref in valid_evidence_ids
            if confidence >= auto_threshold and ref_matches_input:
                status, event = todo_ledger.STATUS_AUTO_DONE, "auto_done"
            else:
                status, event = todo_ledger.STATUS_NEEDS_CONFIRM, "needs_confirm"
            item.status = status
            item.resolution = todo_ledger.TodoResolution(
                by="llm",
                confidence=confidence,
                evidence=evidence,
                evidence_ref=evidence_ref,
                resolved_at=stamp,
            )
            _record(
                item,
                event=event,
                note=evidence,
                stamp=stamp,
                by="llm",
            )
            (_auto_result(result, status)).append(item.id)
            changed = True
            if status == todo_ledger.STATUS_AUTO_DONE and cfg.sync_markdown_checkbox and not dry_run:
                _sync_markdown_done(todo_dir, item, now=now, result=result)
            continue
        if action == "superseded":
            confidence = decision["confidence"]
            evidence = decision["evidence"]
            raw_ref = decision.get("evidence_ref") or ""
            evidence_ref = raw_ref or todo_ledger.evidence_hash(evidence)
            if _guard_blocks(item, evidence, evidence_ref):
                result.blocked.append(item.id)
                continue
            if confidence < confirm_threshold:
                continue
            if not raw_ref or raw_ref not in valid_evidence_ids:
                result.blocked.append(item.id)
                continue
            if decision.get("title") or decision.get("detail"):
                if _apply_refinement(item, decision, stamp=stamp):
                    result.refined.append(item.id)
                    changed = True
            item.status = todo_ledger.STATUS_SUPERSEDED
            item.resolution = todo_ledger.TodoResolution(
                by="llm",
                confidence=confidence,
                evidence=evidence,
                evidence_ref=evidence_ref,
                resolved_at=stamp,
            )
            _record(
                item,
                event="superseded",
                note=evidence,
                stamp=stamp,
                by="llm",
            )
            result.superseded.append(item.id)
            changed = True
    return changed


def _auto_result(result: ReconcileResult, status: str) -> list[str]:
    if status == todo_ledger.STATUS_NEEDS_CONFIRM:
        return result.needs_confirm
    return result.auto_done


def _sync_markdown_done(
    todo_dir: Path,
    item: todo_ledger.LedgerItem,
    *,
    now: datetime | str | None,
    result: ReconcileResult,
) -> None:
    seen: set[tuple[str, str]] = set()
    moment = None
    if isinstance(now, datetime):
        moment = todo_ledger._now(now)
    elif isinstance(now, str) and now.strip():
        try:
            moment = todo_ledger._now(now)
        except ValueError:
            moment = None
    for source in item.sources:
        key = (source.day, source.raw_text)
        if not source.day or not source.raw_text or key in seen:
            continue
        seen.add(key)
        try:
            path = kb.complete_open_todo(
                todo_dir, source.day, source.raw_text, now=moment
            )
        except (OSError, ValueError):
            continue
        result.written.append(str(path))


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def _skip(
    result: ReconcileResult,
    reason: str,
    ledger: todo_ledger.TodoLedger,
    *,
    evidence: str = "",
) -> ReconcileResult:
    result.status = "skipped"
    result.skipped = True
    result.reason = reason
    result.evidence_hash = evidence
    result.calls_used = ledger.budget.llm_calls_used
    result.budget_date = ledger.budget.date
    result.last_reconcile_at = ledger.budget.last_reconcile_at
    result.last_evidence_hash = ledger.budget.last_evidence_hash
    return result


def reconcile(
    todo: Path | str,
    *,
    settings: kb.TodoSettings | None = None,
    today: date | str | None = None,
    now: datetime | str | None = None,
    force: bool = False,
    dry_run: bool = False,
    model: str | None = None,
    timeout: float = api.DEFAULT_CHAT_TIMEOUT,
    chat_fn: Callable[..., str] | None = None,
    wiki_dir: Path | str | None = None,
) -> ReconcileResult:
    """执行一次待办对账（本地 L1 / TTL → 证据闸门 → 单次 LLM 批处理）。"""
    todo_dir = _resolve_todo(todo)
    root = todo_ledger.ledger_root(todo_dir)
    cfg = settings or kb.load_todo_settings(todo_dir)
    anchor = todo_ledger._today(today, now)
    stamp = todo_ledger._iso(now)
    ledger, existed, local, budget_reset = _prepare_ledger(
        todo_dir, cfg, anchor, stamp, now=now
    )
    result = ReconcileResult(
        date=anchor,
        dry_run=dry_run,
        ledger_path=str(todo_ledger.ledger_path(root)),
        created=list(local["created"]),
        merged_local=list(local["merged_local"]),
        expired=list(local["expired"]),
        pruned=list(local["pruned"]),
        calls_used=ledger.budget.llm_calls_used,
        max_calls=cfg.auto_reconcile.max_llm_calls_per_day,
        budget_date=ledger.budget.date,
        last_reconcile_at=ledger.budget.last_reconcile_at,
        last_evidence_hash=ledger.budget.last_evidence_hash,
    )
    local_changed = bool(
        local["created"]
        or local["merged_local"]
        or local["expired"]
        or local["pruned"]
        or budget_reset
    )
    active_count = sum(
        1 for item in ledger.items if item.status in todo_ledger.ACTIVE_STATUSES
    )
    evidence = collect_evidence(todo_dir, ledger, today=anchor)
    digest = evidence_hash(evidence)
    result.evidence_hash = digest
    result.budget_date = ledger.budget.date

    # 无活跃待办时无需调用模型；本地变化仍落盘
    if active_count == 0:
        result = _skip(result, "no_active", ledger, evidence=digest)
        if not dry_run and (not existed or local_changed):
            todo_ledger.save_ledger(root, ledger, now=now, backup=True)
            result.written.append(str(todo_ledger.ledger_path(root)))
        return result

    arc = cfg.auto_reconcile
    if not force:
        if not arc.enabled:
            result = _skip(result, "disabled", ledger, evidence=digest)
            if not dry_run and (not existed or local_changed):
                todo_ledger.save_ledger(root, ledger, now=now, backup=True)
                result.written.append(str(todo_ledger.ledger_path(root)))
            return result
        if ledger.budget.last_evidence_hash == digest:
            result = _skip(result, "unchanged", ledger, evidence=digest)
            if not dry_run and (not existed or local_changed):
                todo_ledger.save_ledger(root, ledger, now=now, backup=True)
                result.written.append(str(todo_ledger.ledger_path(root)))
            return result
        if ledger.budget.llm_calls_used >= arc.max_llm_calls_per_day:
            result = _skip(result, "budget_exhausted", ledger, evidence=digest)
            if not dry_run and (not existed or local_changed):
                todo_ledger.save_ledger(root, ledger, now=now, backup=True)
                result.written.append(str(todo_ledger.ledger_path(root)))
            return result
        last_at = todo_ledger._parse_moment(ledger.budget.last_reconcile_at)
        if last_at is not None and arc.min_interval_minutes > 0:
            if last_at.date() == anchor:
                elapsed = todo_ledger._now(now) - last_at
                if timedelta(0) <= elapsed < timedelta(minutes=arc.min_interval_minutes):
                    result = _skip(result, "interval", ledger, evidence=digest)
                    if not dry_run and (not existed or local_changed):
                        todo_ledger.save_ledger(root, ledger, now=now, backup=True)
                        result.written.append(str(todo_ledger.ledger_path(root)))
                    return result

    prompt = build_prompt(evidence, anchor)
    messages = [{"role": "user", "content": prompt}]
    responder = chat_fn or api.chat
    result.llm_called = True
    try:
        extra = {"operation": "todo-reconcile"} if chat_fn is None else {}
        raw_response = responder(
            messages,
            model=model,
            temperature=0.1,
            json_mode=True,
            timeout=timeout,
            **extra,
        )
    except Exception as exc:  # noqa: BLE001 - 统一转成语义错误
        # 失败也计入调用预算，避免自动链路反复烧钱；不更新证据哈希便于重试
        ledger.budget.llm_calls_used += 1
        ledger.budget.last_reconcile_at = stamp
        result.calls_used = ledger.budget.llm_calls_used
        if not dry_run:
            todo_ledger.save_ledger(root, ledger, now=now, backup=True)
        raise ReconcileError(f"调用对账模型失败：{exc}") from exc

    ledger.budget.llm_calls_used += 1
    ledger.budget.last_reconcile_at = stamp
    result.calls_used = ledger.budget.llm_calls_used
    try:
        decisions = parse_response(str(raw_response))
        _validate_against_ledger(decisions, ledger)
    except ReconcileError:
        if not dry_run:
            todo_ledger.save_ledger(root, ledger, now=now, backup=True)
        raise

    evidence_ids = {
        entry["id"]
        for entry in evidence.get("completions", [])
        if isinstance(entry, dict) and entry.get("id")
    }
    changed = _apply_decisions(
        ledger,
        decisions,
        cfg,
        todo_dir,
        anchor=anchor,
        stamp=stamp,
        now=now,
        dry_run=dry_run,
        result=result,
        evidence_ids=evidence_ids,
    )
    ledger.budget.last_evidence_hash = digest
    result.last_evidence_hash = digest
    result.last_reconcile_at = stamp
    result.budget_date = ledger.budget.date
    ledger.updated_at = stamp

    if not dry_run:
        if existed or local_changed or changed or result.llm_called:
            todo_ledger.save_ledger(root, ledger, now=now, backup=True)
            result.written.append(str(todo_ledger.ledger_path(root)))
        wiki = _resolve_wiki(todo_dir, wiki_dir)
        if wiki is not None:
            try:
                page = kb.write_todo_overview(wiki, todo_dir, today=anchor, settings=cfg)
            except OSError as exc:
                raise ReconcileError(f"刷新待办总览失败：{exc}") from exc
            result.written.append(str(page))
    return result


__all__ = [
    "EVIDENCE_DAYS",
    "ReconcileError",
    "ReconcileResult",
    "build_prompt",
    "collect_evidence",
    "evidence_hash",
    "parse_response",
    "reconcile",
    "sync_local",
]
