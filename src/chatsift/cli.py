"""sift 命令行入口：解析参数并分发到对应子命令。"""

import argparse
import functools
import json
import os
import re
import sys
import time
import traceback
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from chatsift import (
    api,
    compile as wiki_compile,
    config,
    digest,
    exclusions,
    gap_pilot,
    hook_status,
    ingest as wiki_ingest,
    kb,
    lint as wiki_lint,
    package_version,
    projects as projects_mod,
    runlog,
    schedule as schedule_mod,
    search as search_mod,
    secrets_guard,
    session_audit,
    setup as quickstart,
    status,
    style,
    summarize,
    todo_ledger,
    todo_reconcile,
    usage_log,
    wiki_dedupe,
    wiki_fix,
    wiki_link,
    wiki_map,
    wiki_view,
)
from chatsift.config import (
    clear_api_config,
    home_path,
    set_api_config,
    user_config_path,
    vault_path,
    web_port,
)
from chatsift.hook import (
    extract_summary,
    hook_excluded,
    is_internal_process,
    is_internal_run,
    is_summary,
    normalize_summary,
    parse_frontmatter,
    payload_project_paths,
    payload_source,
    reconcile_after_summary,
    today,
)
from chatsift.hook_setup import configure
from chatsift.locking import (
    BUSY_MESSAGE,
    OperationLockError,
    operation_lock,
)
from chatsift.parse import normalize_projects, parse_summary
from chatsift.progress import Spinner, spin
from chatsift.skills import install, list_skills, render_body, render_skill_document
from chatsift.vault import daily_dir, layout, migrate_flat_notes, note_path, write_daily_summary

TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_SKILL = "sift-daily-summary"

# summarize 当天该来源没有对话记录时的专用退出码：
# 属于「空」而不是失败，流水线（桌面端队列 / 脚本）据此跳过、继续后面的步骤。
EMPTY_SOURCE_EXIT_CODE = 3
# summarize 检测到等待期目标笔记被修改 / 新建 / 删除 / 不可读，暂停写入。
# 与普通失败区分，桌面端据此不自动重试，避免覆盖用户修改。
SUMMARY_CONFLICT_EXIT_CODE = 4
# 公共操作锁被占用（已有任务在运行）：预期互斥，不记入知识库失败日志。
OPERATION_BUSY_EXIT_CODE = 5


def _secret_mode_from_args(args: argparse.Namespace) -> str:
    if getattr(args, "redact_secrets", False):
        return "redact"
    if getattr(args, "allow_secrets", False):
        return "allow"
    return "warn"


def _emit_secret_notices(report: secrets_guard.SecretReport, mode: str) -> None:
    """把凭据警告与汇总打到 stderr；零命中或 allow 不输出任何内容。"""
    if mode == "allow" or not report.findings:
        return
    for finding in report.findings:
        line = f"⚠️ 凭据提示：{finding.target}:{finding.line} · {finding.kind}"
        print(style.warn(line, stream=sys.stderr), file=sys.stderr)
    summary = secrets_guard.format_summary(report, mode=mode)
    if summary:
        print(style.warn(summary, stream=sys.stderr), file=sys.stderr)


def _result_secret_report(result) -> secrets_guard.SecretReport:
    report = getattr(result, "secret_report", None)
    return report if report is not None else secrets_guard.EMPTY_REPORT


def _secret_json_fields(report: secrets_guard.SecretReport) -> dict[str, object]:
    if not report.findings:
        return {}
    return {
        "secret_warnings": report.warnings(),
        "secret_warnings_truncated": report.truncated,
    }


def _add_secret_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--redact-secrets",
        action="store_true",
        help="写入前把疑似凭据替换为 [REDACTED:<类型>]",
    )
    group.add_argument(
        "--allow-secrets",
        action="store_true",
        help="跳过写入前的凭据扫描与提示",
    )


def _exit_operation_busy() -> None:
    print(style.warn(BUSY_MESSAGE, stream=sys.stderr), file=sys.stderr)
    raise SystemExit(OPERATION_BUSY_EXIT_CODE)


@contextmanager
def _operation_lock_guard():
    """非 dry-run 模型 / 写入命令：整次调用持有公共操作锁。"""
    try:
        ctx = operation_lock()
        acquired = ctx.__enter__()
    except OperationLockError as exc:
        print(style.error(f"无法获取操作锁：{exc}", stream=sys.stderr), file=sys.stderr)
        raise SystemExit(1) from exc
    if not acquired:
        ctx.__exit__(None, None, None)
        _exit_operation_busy()
    try:
        yield
    except BaseException:
        ctx.__exit__(*sys.exc_info())
        raise
    else:
        ctx.__exit__(None, None, None)


def _locked_model_command(func):
    """给会调模型 / 写盘的命令套公共锁；``--dry-run`` 直接绕过不取锁。"""

    @functools.wraps(func)
    def wrapper(args: argparse.Namespace):
        if getattr(args, "dry_run", False):
            return func(args)
        with _operation_lock_guard():
            return func(args)

    return wrapper


def today_shanghai() -> str:
    return datetime.now(TZ).date().isoformat()


def valid_date(value: str) -> str:
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"日期格式应为 YYYY-MM-DD，收到：{value}"
        ) from exc
    return value


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"需要非负整数：{value}") from exc
    if number < 0:
        raise argparse.ArgumentTypeError(f"需要非负整数：{value}")
    return number


def _threshold(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"需要 0–1 之间的小数：{value}") from exc
    if number < 0 or number > 1:
        raise argparse.ArgumentTypeError(f"需要 0–1 之间的小数：{value}")
    return number


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"必须是整数，收到：{value}") from exc
    if number < 1:
        raise argparse.ArgumentTypeError(f"必须是 ≥1 的整数，收到：{value}")
    return number


def _project_value(value: str) -> str:
    normalized = normalize_projects([value])
    if not normalized:
        raise argparse.ArgumentTypeError("项目名无效：不能为空、纯空白或占位词")
    return normalized[0]


def _search_date_value(value: str) -> str:
    from chatsift.wiki_index import parse_filter_date

    try:
        parsed = parse_filter_date(value, label="日期")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    assert parsed is not None
    return parsed.isoformat()


def _search_source_value(value: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        raise argparse.ArgumentTypeError("来源名不能为空或纯空白")
    return trimmed


def cmd_search(args: argparse.Namespace) -> None:
    """只读搜索 Wiki 与每日笔记；不取公共操作锁、不写知识库。

    本地检索缺口试点默认关闭：只有显式 ``sift gaps enable`` 后才在配置目录
    记录零命中主题与匿名计数，且任何记录异常都被吞掉，搜索结果 / 输出 / 退出码不变。
    """
    project = getattr(args, "project", None)
    exclude_projects = getattr(args, "exclude_project", None)
    date_from = getattr(args, "date_from", None)
    date_to = getattr(args, "date_to", None)
    sources = getattr(args, "source", None)
    exclude_sources = getattr(args, "exclude_source", None)
    kinds = getattr(args, "kind", None)
    exclude_kinds = getattr(args, "exclude_kind", None)
    if date_from and date_to and date_from > date_to:
        print(
            f"sift search: error: 起始日期不能晚于结束日期：{date_from} > {date_to}",
            file=sys.stderr,
        )
        raise SystemExit(2)
    facets_enabled = bool(getattr(args, "facets", False))
    meta: dict[str, object] = {}
    if gap_pilot.is_enabled() or facets_enabled:
        payload, meta = search_mod.search_detailed(
            args.query,
            scope=args.scope,
            limit=args.limit,
            project=project,
            exclude_projects=exclude_projects,
            date_from=date_from,
            date_to=date_to,
            source=sources,
            exclude_source=exclude_sources,
            kind=kinds,
            exclude_kind=exclude_kinds,
            include_facets=facets_enabled,
        )
        if gap_pilot.is_enabled():
            try:
                gap_pilot.record_search(
                    args.query,
                    scope=args.scope,
                    wiki_hits=int(meta.get("wiki_hits", 0)),
                    daily_hits=int(meta.get("daily_hits", 0)),
                )
            except Exception:  # noqa: BLE001 - 记录失败绝不能影响搜索
                pass
    else:
        payload = search_mod.search(
            args.query,
            scope=args.scope,
            limit=args.limit,
            project=project,
            exclude_projects=exclude_projects,
            date_from=date_from,
            date_to=date_to,
            source=sources,
            exclude_source=exclude_sources,
            kind=kinds,
            exclude_kind=exclude_kinds,
        )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
        return
    summary = search_mod.describe_search_filters(
        project=project,
        exclude_project=exclude_projects,
        date_from=date_from,
        date_to=date_to,
        source=sources,
        exclude_source=exclude_sources,
        kind=kinds,
        exclude_kind=exclude_kinds,
    )
    facets = meta.get("facets") if isinstance(meta.get("facets"), dict) else None
    print(search_mod.render_text(payload, filter_summary=summary or None, facets=facets))


# ---------------------------------------------------------------- 项目治理


def _todo_settings(args: argparse.Namespace):
    root = vault_path()
    todo = root / layout().todo
    loaded = kb.load_todo_settings(todo)
    anchor = date.fromisoformat(args.today) if getattr(args, "today", None) else date.today()
    days = getattr(args, "days", None)
    priority = getattr(args, "priority", None)
    high_only = getattr(args, "high_only", None)
    group_by = getattr(args, "group_by", None)
    dedupe = getattr(args, "dedupe", None)
    settings = kb.TodoSettings(
        **{
            **loaded.as_dict(),
            "window_days": days if days is not None else loaded.window_days,
            "priority": priority.strip() if priority is not None else loaded.priority,
            "high_only": loaded.high_only if high_only is None else bool(high_only),
            "group_by": group_by or loaded.group_by,
            "dedupe": loaded.dedupe if dedupe is None else bool(dedupe),
        }
    )
    return root, todo, settings, anchor


def _todo_context(args: argparse.Namespace):
    root, todo, settings, anchor = _todo_settings(args)
    items = kb.scan_open_todos(
        todo,
        today=anchor,
        days=settings.window_days,
        priority=settings.priority,
        high_only=settings.high_only,
        dedupe=settings.dedupe,
        pinned=settings.pinned,
    )
    return root, todo, settings, anchor, items


def _todo_grouped(items, group_by):
    """按置顶 / 日期 / 周 / 月 / 来源 / 项目聚合待办，供 CLI 与文本输出共用。"""
    groups = {}
    pinned_items = [item for item in items if item.pinned]
    rest = [item for item in items if not item.pinned]
    if pinned_items:
        groups["置顶"] = pinned_items
    for item in rest:
        if group_by == "source":
            label = item.source or "未标注来源"
        elif group_by == "project":
            label = item.project or "未标注项目"
        elif group_by in ("week", "month"):
            label = kb._todo_period_label(item.day, group_by)
        else:
            label = item.day
        groups.setdefault(label, []).append(item)
    return groups


def _ledger_status_filter(args: argparse.Namespace) -> tuple[str, set[str] | None]:
    if getattr(args, "show_all", False):
        return "all", None
    if getattr(args, "auto_done", False):
        return "auto_done", {todo_ledger.STATUS_AUTO_DONE}
    if getattr(args, "expired", False):
        return "expired", {todo_ledger.STATUS_EXPIRED}
    if getattr(args, "needs_confirm", False):
        return "needs_confirm", {todo_ledger.STATUS_NEEDS_CONFIRM}
    return "active", None


def _ledger_day(item: todo_ledger.LedgerItem) -> str:
    if item.last_seen_day:
        return item.last_seen_day
    return item.sources[-1].day if item.sources else ""


def _ledger_grouped(items: list[todo_ledger.LedgerItem], group_by: str):
    groups: dict[str, list[todo_ledger.LedgerItem]] = {}
    pinned_items = [item for item in items if item.pinned]
    rest = [item for item in items if not item.pinned]
    if pinned_items:
        groups["置顶"] = pinned_items
    for item in rest:
        if group_by == "source":
            label = (item.sources[-1].agent if item.sources else "") or "未标注来源"
        elif group_by == "project":
            label = item.project or "未标注项目"
        elif group_by in ("week", "month"):
            label = kb._todo_period_label(_ledger_day(item), group_by)
        else:
            label = _ledger_day(item) or "未知日期"
        groups.setdefault(label, []).append(item)
    return groups


def _ledger_list_payload(
    args: argparse.Namespace,
    todo: Path,
    settings: kb.TodoSettings,
    anchor: date,
) -> dict | None:
    ledger, _changes = todo_ledger.refresh_ledger(todo, settings, today=anchor)
    if ledger is None:
        return None
    filter_name, statuses = _ledger_status_filter(args)
    if statuses is None and filter_name == "active":
        statuses = set(todo_ledger.ACTIVE_STATUSES)
    items = [
        item
        for item in ledger.items
        if statuses is None or item.status in statuses
    ]
    if settings.priority:
        items = [item for item in items if item.priority == settings.priority]
    if settings.high_only:
        items = [item for item in items if item.priority == "高"]
    if args.days is not None:
        start_day = anchor - timedelta(days=settings.window_days - 1)
        filtered = []
        for item in items:
            day_text = _ledger_day(item)
            try:
                item_day = date.fromisoformat(day_text[:10]) if day_text else anchor
            except ValueError:
                item_day = anchor
            if start_day <= item_day <= anchor:
                filtered.append(item)
        items = filtered
    # 最近提及日倒序，同时置顶永远在最前（稳定排序保留同日内次序）
    items.sort(key=lambda item: item.last_seen_day or _ledger_day(item), reverse=True)
    items.sort(key=lambda item: 0 if item.pinned else 1)
    groups = _ledger_grouped(items, settings.group_by)
    counts = {status: 0 for status in todo_ledger.STATUSES}
    for entry in ledger.items:
        counts[entry.status] = counts.get(entry.status, 0) + 1
    public_items = []
    for entry in items:
        data = todo_ledger.public_item(entry, todo_dir=todo)
        data["expires_in"] = todo_ledger.days_until_expiry(entry, anchor)
        public_items.append(data)
    return {
        "schema_version": ledger.schema_version,
        "ledger": str(todo_ledger.ledger_path(todo)),
        "date": anchor.isoformat(),
        "todo_root": str(todo),
        "window_days": settings.window_days,
        "priority": settings.priority,
        "high_only": settings.high_only,
        "group_by": settings.group_by,
        "dedupe": settings.dedupe,
        "pinned": list(settings.pinned),
        "review": settings.review,
        "remind": settings.remind,
        "filter": filter_name,
        "open_count": len(public_items),
        "counts": counts,
        "items": public_items,
        "groups": {
            label: [entry.title for entry in members] for label, members in groups.items()
        },
    }


def cmd_todo_list(args: argparse.Namespace) -> None:
    """只读列出待办：有账本时优先读账本，无账本回退旧 Markdown 扫描。"""
    root, todo, settings, anchor = _todo_settings(args)
    ledger_payload = _ledger_list_payload(args, todo, settings, anchor)
    if ledger_payload is not None:
        items = ledger_payload["items"]
        if args.json:
            print(json.dumps(ledger_payload, ensure_ascii=False))
            return
        print(
            f"待办 {len(items)} 条（账本，筛选：{ledger_payload['filter']}，"
            f"{anchor.isoformat()}）"
        )
        groups: dict[str, list[dict]] = {}
        pinned_entries = [entry for entry in items if entry["pinned"]]
        if pinned_entries:
            groups["置顶"] = pinned_entries
        for entry in items:
            if entry["pinned"]:
                continue
            if settings.group_by == "source":
                label = entry.get("source") or "未标注来源"
            elif settings.group_by == "project":
                label = entry.get("project") or "未标注项目"
            elif settings.group_by in ("week", "month"):
                label = kb._todo_period_label(entry.get("day") or "", settings.group_by)
            else:
                label = entry.get("day") or "未知日期"
            groups.setdefault(label, []).append(entry)
        for label, members in groups.items():
            print(f"\n[{label}]")
            for entry in members:
                meta = [f"ID：{entry['id']}"]
                if entry.get("priority"):
                    meta.append(f"优先级：{entry['priority']}")
                if entry.get("source"):
                    meta.append(f"来源：{entry['source']}")
                if entry.get("project"):
                    meta.append(f"项目：{entry['project']}")
                if entry["status"] != todo_ledger.STATUS_OPEN:
                    meta.append(f"状态：{entry['status']}")
                if entry.get("ttl", {}).get("due_at"):
                    meta.append(f"截止：{entry['ttl']['due_at']}")
                if entry.get("pinned"):
                    meta.append("置顶")
                duplicate = entry.get("duplicate_days") or []
                seen = f"，另见：{'、'.join(duplicate)}" if duplicate else ""
                mark = "x" if entry["status"] in ("done", "auto_done") else " "
                print(
                    f"- [{mark}] {entry['title']}｜{'｜'.join(meta)}"
                    f"（{entry.get('day') or anchor.isoformat()}{seen}）"
                )
        return

    root, todo, settings, anchor, items = _todo_context(args)
    groups = _todo_grouped(items, settings.group_by)
    if args.json:
        payload = {
            "date": anchor.isoformat(),
            "todo_root": str(todo),
            "window_days": settings.window_days,
            "priority": settings.priority,
            "high_only": settings.high_only,
            "group_by": settings.group_by,
            "dedupe": settings.dedupe,
            "pinned": list(settings.pinned),
            "review": settings.review,
            "remind": settings.remind,
            "open_count": len(items),
            "items": [
                {
                    "day": item.day,
                    "text": item.text,
                    "priority": item.priority,
                    "source": item.source,
                    "project": item.project,
                    "pinned": item.pinned,
                    "duplicate_days": list(item.duplicate_days),
                    "file": str(item.file),
                }
                for item in items
            ],
            "groups": {
                label: [item.text for item in members] for label, members in groups.items()
            },
        }
        print(json.dumps(payload, ensure_ascii=False))
        return
    print(f"未完成待办 {len(items)} 条（最近 {settings.window_days} 天，{anchor.isoformat()}）")
    for label, members in groups.items():
        print(f"\n[{label}]")
        for item in members:
            meta = []
            if item.priority:
                meta.append(f"优先级：{item.priority}")
            if item.source:
                meta.append(f"来源：{item.source}")
            if item.project:
                meta.append(f"项目：{item.project}")
            suffix = ("｜" + "｜".join(meta)) if meta else ""
            seen = f"，另见：{'、'.join(item.duplicate_days)}" if item.duplicate_days else ""
            print(f"- [ ] {item.text}{suffix}（{item.day}{seen}）")


def cmd_todo_config(args: argparse.Namespace) -> None:
    """读取或更新待办配置（`.chatsift-todo.json`，P1）。"""
    root = vault_path()
    todo = root / layout().todo
    settings = kb.load_todo_settings(todo)
    changed = False
    if args.days is not None:
        settings = kb.TodoSettings(**{**settings.as_dict(), "window_days": args.days})
        changed = True
    if args.windows is not None:
        parts = [part.strip() for part in args.windows.split(",") if part.strip()]
        if not parts:
            raise SystemExit("sift todo config: --windows 需要逗号分隔的天数，如 7,14,30")
        windows = []
        for part in parts:
            try:
                number = int(part)
            except ValueError as exc:
                raise SystemExit(f"sift todo config: 窗口天数必须是整数：{part}") from exc
            if number < 1 or number > 366:
                raise SystemExit(f"sift todo config: 窗口天数需在 1–366：{part}")
            if number not in windows:
                windows.append(number)
        settings = kb.TodoSettings(**{**settings.as_dict(), "windows": tuple(windows)})
        changed = True
    if args.priority is not None:
        priority = "" if args.priority.strip().lower() in ("", "clear", "none", "all") else args.priority.strip()
        settings = kb.TodoSettings(**{**settings.as_dict(), "priority": priority})
        changed = True
    if args.high_only is not None:
        settings = kb.TodoSettings(**{**settings.as_dict(), "high_only": args.high_only})
        changed = True
    if args.group_by is not None:
        if args.group_by not in kb.TODO_GROUPINGS:
            raise SystemExit("sift todo config: --group-by 只能是 day / week / month / source / project")
        settings = kb.TodoSettings(**{**settings.as_dict(), "group_by": args.group_by})
        changed = True
    if args.dedupe is not None:
        settings = kb.TodoSettings(**{**settings.as_dict(), "dedupe": args.dedupe})
        changed = True
    if getattr(args, "review", None) is not None:
        settings = kb.TodoSettings(**{**settings.as_dict(), "review": args.review})
        changed = True
    if getattr(args, "remind", None) is not None:
        settings = kb.TodoSettings(**{**settings.as_dict(), "remind": args.remind})
        changed = True
    if args.title is not None:
        title = args.title.strip() or kb.TODO_TITLE
        settings = kb.TodoSettings(**{**settings.as_dict(), "title": title})
        changed = True
    if args.pin is not None:
        text = args.pin.strip()
        if text and text not in settings.pinned:
            settings = kb.TodoSettings(**{**settings.as_dict(), "pinned": (*settings.pinned, text)})
            changed = True
    if args.unpin is not None:
        text = args.unpin.strip()
        pinned = tuple(item for item in settings.pinned if item != text)
        if pinned != settings.pinned:
            settings = kb.TodoSettings(**{**settings.as_dict(), "pinned": pinned})
            changed = True
    if getattr(args, "due_grace_days", None) is not None:
        settings = kb.TodoSettings(
            **{**settings.as_dict(), "due_grace_days": args.due_grace_days}
        )
        changed = True
    if getattr(args, "archive_retention_days", None) is not None:
        settings = kb.TodoSettings(
            **{**settings.as_dict(), "archive_retention_days": args.archive_retention_days}
        )
        changed = True
    if getattr(args, "auto_extend_on_mention", None) is not None:
        settings = kb.TodoSettings(
            **{**settings.as_dict(), "auto_extend_on_mention": args.auto_extend_on_mention}
        )
        changed = True
    if getattr(args, "sync_markdown_checkbox", None) is not None:
        settings = kb.TodoSettings(
            **{**settings.as_dict(), "sync_markdown_checkbox": args.sync_markdown_checkbox}
        )
        changed = True
    reconcile_changed = False
    reconcile_data = settings.auto_reconcile.as_dict()
    if getattr(args, "auto_reconcile", None) is not None:
        reconcile_data["enabled"] = bool(args.auto_reconcile)
        reconcile_changed = True
    if getattr(args, "max_llm_calls_per_day", None) is not None:
        reconcile_data["max_llm_calls_per_day"] = args.max_llm_calls_per_day
        reconcile_changed = True
    if getattr(args, "min_interval_minutes", None) is not None:
        reconcile_data["min_interval_minutes"] = args.min_interval_minutes
        reconcile_changed = True
    if getattr(args, "auto_complete_threshold", None) is not None:
        reconcile_data["auto_complete_threshold"] = args.auto_complete_threshold
        reconcile_changed = True
    if getattr(args, "confirm_threshold", None) is not None:
        reconcile_data["confirm_threshold"] = args.confirm_threshold
        reconcile_changed = True
    if reconcile_changed:
        updated_reconcile = kb.AutoReconcileSettings.from_dict(reconcile_data)
        if updated_reconcile.as_dict() != reconcile_data:
            raise SystemExit(
                "sift todo config: 阈值需在 0–1 且 confirm_threshold <= auto_complete_threshold；"
                "调用次数 / 间隔需在合法范围内"
            )
        settings = kb.TodoSettings(
            **{**settings.as_dict(), "auto_reconcile": updated_reconcile}
        )
        changed = True
    if changed:
        kb.save_todo_settings(root, settings)
    payload = settings.as_dict()
    payload["config_file"] = str(root / kb.TODO_SETTINGS_FILE)
    payload["changed"] = changed
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
        return
    print(f"配置文件：{payload['config_file']}" + ("（已更新）" if changed else ""))
    print(f"窗口天数：{settings.window_days}；多窗口：{','.join(str(x) for x in settings.windows) or '无'}")
    print(f"优先级过滤：{settings.priority or '全部'}{'（仅高优）' if settings.high_only else ''}")
    print(f"分组：{settings.group_by}；跨天去重：{'开' if settings.dedupe else '关'}；标题：{settings.title}")
    print(f"联合总览 REVIEW.md：{'开' if settings.review else '关'}")
    print(f"客户端每日提醒：{'开' if settings.remind else '关'}")
    print(f"置顶：{len(settings.pinned)} 条" + (f"（{'；'.join(settings.pinned)}）" if settings.pinned else ""))
    ttl_text = "，".join(f"{key or '默认'}:{value}" for key, value in settings.ttl_by_priority.items())
    print(
        f"TTL：{ttl_text}；截止宽限：{settings.due_grace_days} 天；"
        f"滑动续期：{'开' if settings.auto_extend_on_mention else '关'}；"
        f"归档保留：{settings.archive_retention_days} 天"
    )
    print(
        f"自动对账：{'开' if settings.auto_reconcile.enabled else '关'}；"
        f"调用上限：{settings.auto_reconcile.max_llm_calls_per_day} 次/天；"
        f"间隔：{settings.auto_reconcile.min_interval_minutes} 分钟；"
        f"阈值：{settings.auto_reconcile.confirm_threshold} / {settings.auto_reconcile.auto_complete_threshold}"
    )
    print(f"回写 Markdown 勾选：{'开' if settings.sync_markdown_checkbox else '关'}")


def cmd_todo_pin(args: argparse.Namespace) -> None:
    root = vault_path()
    settings = kb.load_todo_settings(root / layout().todo)
    text = args.text.strip()
    if not text:
        raise SystemExit("sift todo pin: 待办文本不能为空")
    pinned = list(settings.pinned)
    if args.action == "pin":
        if text not in pinned:
            pinned.append(text)
    else:
        pinned = [item for item in pinned if item != text]
    updated = kb.TodoSettings(**{**settings.as_dict(), "pinned": tuple(pinned)})
    kb.save_todo_settings(root, updated)
    ledger_updated = None
    if todo_ledger.has_ledger(root / layout().todo):
        try:
            item = todo_ledger.pin_item(
                root / layout().todo,
                text,
                pinned=args.action == "pin",
            )
            ledger_updated = item.id
        except todo_ledger.LedgerError:
            ledger_updated = None
    if args.json:
        payload = updated.as_dict()
        if ledger_updated:
            payload["ledger_item_id"] = ledger_updated
        print(json.dumps(payload, ensure_ascii=False))
        return
    print(f"已{'置顶' if args.action == 'pin' else '取消置顶'}：{text}")
    if ledger_updated:
        print(f"账本条目：{ledger_updated}")


def cmd_todo_build(args: argparse.Namespace) -> None:
    """立即重建 wiki/TODO.md（及多窗口页 / REVIEW.md），不调模型。"""
    root = vault_path()
    todo = root / layout().todo
    wiki = root / layout().wiki
    anchor = date.fromisoformat(args.today) if args.today else date.today()
    settings = kb.load_todo_settings(todo)
    if getattr(args, "review", False):
        settings = kb.TodoSettings(**{**settings.as_dict(), "review": True})
    todo_ledger.refresh_ledger(todo, settings, today=anchor)
    written = kb.write_todo_overview(wiki, todo, today=anchor, settings=settings)
    payload = {
        "path": str(written),
        "pages": sorted(path.name for path in wiki.glob("TODO*.md")),
        "review": str(wiki / "REVIEW.md"),
        "review_generated": (wiki / "REVIEW.md").is_file(),
        "date": anchor.isoformat(),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False))
        return
    print(f"已重建待办总览：{written}")
    extra = [name for name in payload["pages"] if name != "TODO.md"]
    if extra:
        print(f"多窗口页：{'、'.join(extra)}")
    if payload["review_generated"]:
        print(f"联合总览：{wiki / 'REVIEW.md'}")


def _is_day_token(token: str) -> bool:
    if len(token) != 10:
        return False
    try:
        date.fromisoformat(token)
    except ValueError:
        return False
    return True


def _find_ledger_item_by_source(
    ledger: todo_ledger.TodoLedger,
    day: str,
    text: str,
) -> todo_ledger.LedgerItem | None:
    wanted = text.strip()
    for item in ledger.items:
        for source in item.sources:
            if source.day != day:
                continue
            raw = source.raw_text.strip()
            if raw == wanted or raw.split("｜")[0].strip() == wanted:
                return item
    return None


def cmd_todo_complete(args: argparse.Namespace) -> None:
    """勾选一条待办为完成：有账本走账本并回写 Markdown；兼容旧 `<day> <text>`。"""
    root = vault_path()
    todo = root / layout().todo
    targets = list(getattr(args, "targets", []) or [])
    if not targets:
        raise SystemExit("sift todo complete: 需要 <id|text>（或旧格式 <YYYY-MM-DD> <文本>）")
    legacy_shape = len(targets) >= 2 and _is_day_token(targets[0])
    has_ledger = todo_ledger.has_ledger(todo)

    if legacy_shape:
        day = targets[0]
        text = " ".join(targets[1:])
        if has_ledger:
            ledger = todo_ledger.load_ledger(todo)
            match = (
                _find_ledger_item_by_source(ledger, day, text)
                if ledger is not None
                else None
            )
            if match is not None:
                if args.dry_run:
                    if args.json:
                        print(json.dumps({
                            "dry_run": True,
                            "id": match.id,
                            "title": match.title,
                            "status": match.status,
                            "day": day,
                            "text": text,
                            "ledger": str(todo_ledger.ledger_path(todo)),
                        }, ensure_ascii=False))
                    else:
                        print(f"将把账本待办标记为完成：{match.title}（{match.id}）")
                    return
                try:
                    item = todo_ledger.complete_item(todo, match.id)
                except todo_ledger.LedgerError as exc:
                    raise SystemExit(f"sift todo complete: {exc}") from exc
                markdown_path = todo / f"{day}.md"
                if args.json:
                    payload = {
                        "path": str(markdown_path if markdown_path.exists() else todo_ledger.ledger_path(todo)),
                        "day": day,
                        "text": item.title,
                        "id": item.id,
                        "status": item.status,
                        "ledger": str(todo_ledger.ledger_path(todo)),
                        "item": todo_ledger.public_item(item, todo_dir=todo),
                    }
                    print(json.dumps(payload, ensure_ascii=False))
                    return
                print(f"已勾选完成：{item.title}（{item.id}）｜账本：{todo_ledger.ledger_path(todo)}")
                return
        if args.dry_run:
            print(f"将把 {day} 的待办标记为完成：{text}")
            return
        try:
            path = kb.complete_open_todo(todo, day, text)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"sift todo complete: {exc}") from exc
        if args.json:
            print(json.dumps({"path": str(path), "day": day, "text": text}, ensure_ascii=False))
            return
        print(f"已勾选完成（已备份原文件）：{path}")
        return

    query = " ".join(targets).strip()
    if not has_ledger:
        raise SystemExit(
            "sift todo complete: 还没有待办账本，先运行 sift todo migrate；"
            "或使用旧格式：sift todo complete <YYYY-MM-DD> <文本>"
        )
    ledger = todo_ledger.load_ledger(todo)
    if ledger is None:
        raise SystemExit("sift todo complete: 待办账本无法读取，请检查 .chatsift-todo-ledger.json")
    try:
        item = todo_ledger.find_item(ledger, query)
    except todo_ledger.LedgerError as exc:
        raise SystemExit(f"sift todo complete: {exc}") from exc
    if args.dry_run:
        if args.json:
            print(json.dumps({
                "dry_run": True,
                "id": item.id,
                "title": item.title,
                "status": item.status,
                "ledger": str(todo_ledger.ledger_path(todo)),
            }, ensure_ascii=False))
        else:
            print(f"将把账本待办标记为完成：{item.title}（{item.id}）")
        return
    try:
        completed = todo_ledger.complete_item(todo, item.id)
    except todo_ledger.LedgerError as exc:
        raise SystemExit(f"sift todo complete: {exc}") from exc
    ledger_file = todo_ledger.ledger_path(todo)
    if args.json:
        payload = {
            "path": str(ledger_file),
            "id": completed.id,
            "text": completed.title,
            "status": completed.status,
            "ledger": str(ledger_file),
            "item": todo_ledger.public_item(completed, todo_dir=todo),
        }
        print(json.dumps(payload, ensure_ascii=False))
        return
    print(f"已勾选完成：{completed.title}（{completed.id}）｜账本：{ledger_file}")


def _require_ledger(todo: Path) -> todo_ledger.TodoLedger:
    ledger = todo_ledger.load_ledger(todo)
    if ledger is None:
        raise SystemExit("sift todo: 还没有待办账本，先运行 sift todo migrate")
    return ledger


def cmd_todo_reopen(args: argparse.Namespace) -> None:
    """撤回 / 驳回到 open；LLM 判定过的条目会写入防误判锁。"""
    root = vault_path()
    todo = root / layout().todo
    query = " ".join(getattr(args, "targets", []) or []).strip()
    if not query:
        raise SystemExit("sift todo reopen: 需要待办 ID 或文本")
    ledger = _require_ledger(todo)
    try:
        current = todo_ledger.find_item(ledger, query)
    except todo_ledger.LedgerError as exc:
        raise SystemExit(f"sift todo reopen: {exc}") from exc
    anchor = date.fromisoformat(args.today) if getattr(args, "today", None) else date.today()
    if args.dry_run:
        if args.json:
            print(json.dumps({
                "dry_run": True,
                "id": current.id,
                "title": current.title,
                "status": current.status,
            }, ensure_ascii=False))
        else:
            print(f"将重开待办：{current.title}（{current.id}，当前状态：{current.status}）")
        return
    try:
        item = todo_ledger.reopen_item(
            todo,
            current.id,
            today=anchor,
            note=getattr(args, "note", "") or "",
        )
    except todo_ledger.LedgerError as exc:
        raise SystemExit(f"sift todo reopen: {exc}") from exc
    if args.json:
        payload = {
            "id": item.id,
            "status": item.status,
            "ledger": str(todo_ledger.ledger_path(todo)),
            "item": todo_ledger.public_item(item, todo_dir=todo),
        }
        print(json.dumps(payload, ensure_ascii=False))
        return
    locked = "（已写入防误判锁）" if item.guard.user_locked_open else ""
    print(f"已重开：{item.title}（{item.id}）{locked}")


def cmd_todo_snooze(args: argparse.Namespace) -> None:
    """延期 N 天并恢复 open（默认 7 天）。"""
    root = vault_path()
    todo = root / layout().todo
    query = " ".join(getattr(args, "targets", []) or []).strip()
    if not query:
        raise SystemExit("sift todo snooze: 需要待办 ID 或文本")
    days = args.days
    if days <= 0:
        raise SystemExit("sift todo snooze: --days 必须大于 0")
    _require_ledger(todo)
    anchor = date.fromisoformat(args.today) if getattr(args, "today", None) else date.today()
    try:
        item = todo_ledger.snooze_item(todo, query, days=days, today=anchor)
    except todo_ledger.LedgerError as exc:
        raise SystemExit(f"sift todo snooze: {exc}") from exc
    if args.json:
        payload = {
            "id": item.id,
            "status": item.status,
            "ttl": item.ttl.to_dict(),
            "ledger": str(todo_ledger.ledger_path(todo)),
            "item": todo_ledger.public_item(item, todo_dir=todo),
        }
        print(json.dumps(payload, ensure_ascii=False))
        return
    print(
        f"已延期 {days} 天：{item.title}（{item.id}）｜"
        f"到期：{item.ttl.due_at or item.ttl.expires_at or '无'}"
    )


def cmd_todo_history(args: argparse.Namespace) -> None:
    """查看一条待办的版本历史。"""
    root = vault_path()
    todo = root / layout().todo
    query = " ".join(getattr(args, "targets", []) or []).strip()
    if not query:
        raise SystemExit("sift todo history: 需要待办 ID 或文本")
    ledger = _require_ledger(todo)
    try:
        item = todo_ledger.find_item(ledger, query)
    except todo_ledger.LedgerError as exc:
        raise SystemExit(f"sift todo history: {exc}") from exc
    if args.json:
        payload = {
            "id": item.id,
            "title": item.title,
            "status": item.status,
            "version": item.version,
            "history": [entry.to_dict() for entry in item.history],
            "item": todo_ledger.public_item(item, todo_dir=todo),
        }
        print(json.dumps(payload, ensure_ascii=False))
        return
    print(f"待办历史：{item.title}（{item.id}，当前 v{item.version}，状态：{item.status}）")
    for entry in item.history:
        note = f"｜{entry.note}" if entry.note else ""
        print(f"- v{entry.v} {entry.at} {entry.event}（{entry.by}）{note}")


def cmd_todo_migrate(args: argparse.Namespace) -> None:
    """把旧 Markdown 未完成待办幂等迁移到待办账本。"""
    root = vault_path()
    todo = root / layout().todo
    anchor = date.fromisoformat(args.today) if getattr(args, "today", None) else date.today()
    try:
        result = todo_ledger.migrate_legacy(
            todo, today=anchor, dry_run=bool(args.dry_run)
        )
    except todo_ledger.LedgerError as exc:
        raise SystemExit(f"sift todo migrate: {exc}") from exc
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return
    prefix = "预览迁移" if result["dry_run"] else "已迁移待办账本"
    print(
        f"{prefix}：{result['ledger']}（新增 {len(result['created'])}，"
        f"合并 {len(result['merged'])}，跳过 {len(result['skipped'])}，"
        f"过期 {len(result['expired'])}，清理 {len(result['pruned'])}，"
        f"共 {result['item_count']} 条）"
    )


@_locked_model_command
def cmd_todo_reconcile(args: argparse.Namespace) -> None:
    """执行一次待办自动对账：本地 L1 合并 + TTL，再按闸门/预算调一次模型。"""
    root = vault_path()
    todo = root / layout().todo
    wiki = root / layout().wiki
    anchor = date.fromisoformat(args.today) if getattr(args, "today", None) else None
    try:
        result = todo_reconcile.reconcile(
            todo,
            today=anchor,
            force=bool(args.force),
            dry_run=bool(args.dry_run),
            wiki_dir=wiki,
        )
    except (todo_reconcile.ReconcileError, todo_ledger.LedgerError) as exc:
        raise SystemExit(f"sift todo reconcile: {exc}") from exc
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False))
        return
    prefix = "预览对账" if result.dry_run else "待办对账"
    if result.skipped:
        print(f"{prefix}：跳过（{result.reason}），LLM 调用 {result.calls_used}/{result.max_calls}")
        return
    print(
        f"{prefix}：自动完成 {len(result.auto_done)}，待确认 {len(result.needs_confirm)}，"
        f"覆盖 {len(result.superseded)}，合并 {len(result.merged)}，精炼 {len(result.refined)}，"
        f"拦截 {len(result.blocked)}；LLM 调用 {result.calls_used}/{result.max_calls}"
    )
    print(f"账本：{result.ledger_path}")


def cmd_projects_list(args: argparse.Namespace) -> None:
    """列出全部项目词典（按出现次数降序、名称升序）。"""
    usage = projects_mod.project_usage()
    if args.json:
        print(json.dumps({"projects": usage}, ensure_ascii=False, indent=2))
        return
    if not usage:
        print(style.dim("还没有项目记录。"))
        return
    print(style.title(f"项目词典：共 {len(usage)} 个"))
    for item in usage:
        print(
            f"- {item['name']}（{item['count']} 次：Wiki {item['wiki']} · 每日笔记 {item['daily']}）"
        )


def cmd_projects_alias(args: argparse.Namespace) -> None:
    """维护项目别名表（add / remove / list）。"""
    action = args.action
    if action == "list":
        rows = [
            {"alias": alias, "canonical": canonical}
            for alias, canonical in projects_mod.aliases_display()
        ]
        if args.json:
            print(json.dumps({"aliases": rows}, ensure_ascii=False, indent=2))
            return
        if not rows:
            print(style.dim("还没有项目别名。"))
            return
        print(style.title(f"项目别名：共 {len(rows)} 条"))
        for row in rows:
            print(f"- {row['alias']} → {row['canonical']}")
        return
    if action == "add":
        try:
            changed = projects_mod.add_alias(args.alias, args.canonical)
        except (projects_mod.ProjectError, OSError) as exc:
            raise SystemExit(f"更新项目别名失败：{exc}") from exc
        if args.json:
            print(
                json.dumps(
                    {
                        "action": "alias-add",
                        "alias": args.alias,
                        "canonical": args.canonical,
                        "changed": changed,
                    },
                    ensure_ascii=False,
                )
            )
            return
        print(
            style.ok(f"已记录别名：{args.alias} → {args.canonical}")
            if changed
            else style.dim(f"别名未变化：{args.alias} → {args.canonical}")
        )
        return
    if action == "remove":
        try:
            changed = projects_mod.remove_alias(args.alias)
        except (projects_mod.ProjectError, OSError) as exc:
            raise SystemExit(f"移除项目别名失败：{exc}") from exc
        if args.json:
            print(
                json.dumps(
                    {"action": "alias-remove", "alias": args.alias, "changed": changed},
                    ensure_ascii=False,
                )
            )
            return
        print(
            style.ok(f"已移除别名：{args.alias}")
            if changed
            else style.dim(f"别名不存在：{args.alias}")
        )
        return
    raise SystemExit(f"未知别名动作：{action}")


def _print_maintenance_result(result: projects_mod.ProjectMaintenanceResult, args: argparse.Namespace) -> None:
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return
    verb = {
        "rename": "重命名",
        "backfill": "回填",
        "normalize": "规范化",
    }.get(result.action, result.action)
    prefix = "[dry-run] 将" if result.dry_run else "已"
    if result.changed:
        print(style.ok(f"{prefix}{verb} {len(result.changed)} 份文件"))
    else:
        print(style.dim(f"没有需要{verb}的文件"))
    for detail in result.details:
        before = "、".join(detail.get("before") or []) or "（空）"
        after = "、".join(detail.get("after") or []) or "（空）"
        print(style.info(f"  {detail.get('path')}：{before} → {after}"))
    if result.backup:
        print(style.dim(f"备份：{result.backup}"))


def cmd_projects_rename(args: argparse.Namespace) -> None:
    """把现有文件里的旧项目名重命名为新名，并记录别名。"""
    try:
        result = projects_mod.rename_project(
            args.old, args.new, dry_run=args.dry_run
        )
    except (projects_mod.ProjectError, OSError) as exc:
        raise SystemExit(f"项目重命名失败：{exc}") from exc
    _print_maintenance_result(result, args)


def cmd_projects_backfill(args: argparse.Namespace) -> None:
    """按来源汇总 / 来源笔记批量回填旧页面与每日汇总的项目。"""
    try:
        result = projects_mod.backfill_projects(
            dry_run=args.dry_run, scope=args.scope
        )
    except (projects_mod.ProjectError, OSError) as exc:
        raise SystemExit(f"项目回填失败：{exc}") from exc
    _print_maintenance_result(result, args)


def cmd_projects_normalize(args: argparse.Namespace) -> None:
    """把来源笔记 frontmatter 的 projects 规范化为块列表（仅内容变化才写）。"""
    try:
        result = projects_mod.normalize_source_notes(dry_run=args.dry_run)
    except (projects_mod.ProjectError, OSError) as exc:
        raise SystemExit(f"来源笔记规范化失败：{exc}") from exc
    _print_maintenance_result(result, args)


def cmd_projects_timeline(args: argparse.Namespace) -> None:
    """查看某个项目跨 Wiki 与每日笔记的时间线。"""
    try:
        payload = projects_mod.project_timeline(args.project, limit=args.limit)
    except (projects_mod.ProjectError, OSError) as exc:
        raise SystemExit(f"读取项目时间线失败：{exc}") from exc
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(projects_mod.render_timeline(payload))


def _gap_error(message: str) -> None:
    print(style.error(message, stream=sys.stderr), file=sys.stderr)
    raise SystemExit(1)


def cmd_gaps_enable(args: argparse.Namespace) -> None:
    """显式开启本地检索缺口试点（仅写开关配置）。"""
    try:
        cfg = gap_pilot.enable()
    except (OSError, gap_pilot.GapPilotError, ValueError) as exc:
        _gap_error(f"无法开启检索缺口试点：{exc}")
    path = gap_pilot.gap_pilot_dir()
    print(style.ok("已开启检索缺口试点记录（本地、默认关闭，仅本次显式授权生效）。"))
    print("将记录：仅 `sift search` 在 Wiki 范围零命中时的规范化主题、上海日期与匿名计数（当日搜索 / 零命中次数）。")
    print("不记录：原始查询、有命中的查询、结果标题 / 片段、路径、用户 / 会话标识与精确时间。")
    print(f"本地存储：{path}（位于用户配置目录，不写入知识库、不上传、不联网）")
    print(f"保留期限：最近 {gap_pilot.RETENTION_DAYS} 天（事件上限 {gap_pilot.MAX_EVENTS} 条 / {gap_pilot.MAX_BYTES // 1024} KiB）。")
    print("管理方式：`sift gaps status` 查看、`sift gaps disable` 关闭（保留数据）、`sift gaps clear` 清除数据。")
    print("覆盖范围：只采集 `sift search`（CLI / macOS 客户端）；MCP `wiki_search` 等只读工具不采集。")
    print(f"启用日期：{cfg.get('enabled_on')}")


def cmd_gaps_disable(args: argparse.Namespace) -> None:
    """关闭本地记录并保留已有数据。"""
    try:
        gap_pilot.disable()
    except (OSError, gap_pilot.GapPilotError, ValueError) as exc:
        _gap_error(f"无法关闭检索缺口试点：{exc}")
    print(style.ok("已关闭检索缺口试点记录；已有本地数据保留。"))
    print("可运行 `sift gaps clear` 删除本地数据，或 `sift gaps enable` 重新开启。")


def cmd_gaps_status(args: argparse.Namespace) -> None:
    """只读显示试点开关与匿名计数（不输出主题文本）。"""
    data = gap_pilot.status()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    state = "已开启" if data["enabled"] else "未开启"
    print(style.title(f"检索缺口试点：{state}"))
    if data.get("enabled_on"):
        print(f"启用日期：{data['enabled_on']}")
    print(f"本地路径：{data['path']}")
    if not data["events"] and not data["wiki_searches"]:
        print("本地数据：暂无记录")
        print("提示：运行 `sift gaps enable` 显式开启；`sift gaps report` 查看候选。")
        return
    first = data["first_day"] or "—"
    last = data["last_day"] or "—"
    print(f"零命中事件：{data['events']} 条（日期范围 {first} ~ {last}）")
    print(
        f"Wiki 搜索：{data['wiki_searches']} 次 · 零命中：{data['wiki_misses']} 次"
    )


def cmd_gaps_report(args: argparse.Namespace) -> None:
    """离线聚合本地事件并输出缺口候选（只读）。"""
    try:
        report = gap_pilot.build_report(
            min_count=args.min_count, limit=args.limit
        )
    except (gap_pilot.GapPilotError, ValueError) as exc:
        _gap_error(f"生成检索缺口报告失败：{exc}")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    print(style.title(f"检索缺口试点报告（最近 {report['window_days']} 天）"))
    rate = float(report["miss_rate"]) * 100
    print(
        f"Wiki 搜索 {report['searches']} 次 · 零命中 {report['misses']} 次 · "
        f"零命中率 {rate:.1f}% · 事件 {report['events']} 条"
    )
    topics = report["topics"]
    if not report["events"]:
        print(style.dim("最近 14 天没有检索缺口记录（先运行 `sift gaps enable` 并在 `sift search` 中产生零命中）。"))
        return
    if not topics:
        print(
            style.dim(
                f"没有出现次数 ≥ {args.min_count} 的候选主题；"
                "可加 `--min-count 1` 查看全部重复 / 单次主题。"
            )
        )
        return
    print(f"候选主题（出现次数 ≥ {args.min_count}，最多显示 {len(topics)} 条；按次数 / 最近日期排序）：")
    for index, entry in enumerate(topics, start=1):
        scopes = ", ".join(
            f"{scope}={count}" for scope, count in entry["scopes"].items()
        )
        print(
            f"{index}. {entry['topic']} · {entry['count']} 次 · "
            f"{entry['first_day']} ~ {entry['last_day']} · "
            f"仅每日命中 {entry['daily_hit_count']} 次 · scope {scopes}"
        )
    print("提示：主题按规范化精确字符串分组（不做同义 / 拼写合并）；确认补页请运行 `sift gaps confirm <主题>`。")


def cmd_gaps_clear(args: argparse.Namespace) -> None:
    """删除本地全部试点数据，保留开关配置与已确认线索。"""
    try:
        result = gap_pilot.clear()
    except (OSError, gap_pilot.GapPilotError) as exc:
        _gap_error(f"清除试点数据失败：{exc}")
    if result["deleted_files"] == 0:
        print(style.dim("已清除试点数据：没有本地数据（删除 0 条）。"))
        return
    print(
        style.ok(
            f"已清除试点数据：删除 {result['deleted']} 条记录"
            f"（事件 {result['deleted_events']} 条、计数 {result['deleted_days']} 天、"
            f"文件 {result['deleted_files']} 个）；开关配置与 raw/notes 线索保留。"
        )
    )


def cmd_gaps_confirm(args: argparse.Namespace) -> None:
    """显式确认候选主题，向标准知识库 raw/notes 追加线索文件。"""
    try:
        result = gap_pilot.confirm(args.topic)
    except (OSError, gap_pilot.GapPilotError, ValueError) as exc:
        _gap_error(f"确认检索缺口线索失败：{exc}")
    if result["appended"]:
        print(style.ok(f"已写入检索缺口线索：{result['path']}"))
    else:
        print(style.dim(f"线索已存在（未重复追加）：{result['path']}"))
    print(f"下一步：sift ingest {result['relative']}")


def cmd_prompt(args: argparse.Namespace) -> None:
    """渲染指定 skill 的提示词，供粘贴给 agent 使用。"""
    source = args.source.strip().lower()
    try:
        rendered = render_body(args.skill, args.date, source)
    except KeyError as e:
        raise SystemExit(str(e.args[0])) from e
    print(rendered, end="")


def _hook_reconcile_todos(anchor: date | None = None) -> None:
    """hook 写完当日总结后顺带做一次待办对账（失败只告警，不影响总结落盘）。"""
    try:
        root = vault_path()
        todo = root / layout().todo
        if not todo.is_dir():
            return
    except (SystemExit, OSError):
        return
    result, error = reconcile_after_summary(
        anchor or today(), todo=todo, wiki=root / layout().wiki
    )
    if error is not None:
        print(style.dim(f"待办对账跳过：{error}", stream=sys.stderr), file=sys.stderr)
        return
    if result is not None and not result.skipped:
        print(
            style.info(
                f"待办对账：自动完成 {len(result.auto_done)} · 待确认 {len(result.needs_confirm)}"
            ),
            stream=sys.stderr,
        )


def _hook_project_path(payload: object) -> str | None:
    """取载荷里首个绝对项目路径候选用作短哈希；没有或不合法返回 None。"""
    try:
        paths = payload_project_paths(payload)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001 - 记录辅助不得影响 hook
        return None
    for candidate in paths:
        try:
            if os.path.isabs(os.path.expanduser(candidate)):
                return candidate
        except (OSError, ValueError):
            continue
    return None


def cmd_hook(args: argparse.Namespace) -> None:
    """作为 agent 的 Stop hook 被调用：从 stdin 的 JSON 里提取当日总结并写入 Obsidian。

    stdout 保持空（Claude Code 会把 stdout 当 JSON 解析），日志走 stderr。
    每次 Stop 都会触发本命令，但绝大多数回复不是总结，此时静默跳过。
    每次调用都会在 finally 里记录一条本地诊断（关闭或失败时静默忽略）。
    """
    raw = sys.stdin.read()

    payload: dict = {}
    if raw.strip():
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            # stdin 不是 JSON（直接管道传了总结文本），当作总结处理
            payload = {"last_assistant_message": raw}

    source = (args.source or "").strip().lower()
    cli_source = source
    # Antigravity 的 Stop hook 要求 stdout 是 JSON 对象（空输出会被当作执行失败记日志）
    antigravity = source == "antigravity" or (
        payload.get("hookEventName") == "Stop" and bool(payload.get("conversationId"))
    )
    outcome = "error"
    log_day: object = None
    payload_src: str | None = None
    frontmatter_source: str | None = None
    project_path = _hook_project_path(payload)
    try:
        payload_src = payload_source(payload) if isinstance(payload, dict) else None
        if is_internal_process() or is_internal_run(payload):
            # sift 自己跑的 summarize（Claude Code Stop hook / Gemini AfterAgent / Antigravity 等），跳过不写盘
            outcome = "skipped_internal"
            return

        rules = exclusions.load_rules()
        if rules.invalid:
            print(
                style.warn(
                    f"会话排除配置无效，已跳过写盘：{rules.config_path}", stream=sys.stderr
                ),
                file=sys.stderr,
            )
            outcome = "skipped_invalid_config"
            return

        effective_source = (
            source if source in exclusions.SOURCES else payload_src
        )
        if hook_excluded(rules, effective_source, payload):
            exclusions.record_hook(effective_source)
            print(
                style.info("会话排除规则命中，已跳过写盘", stream=sys.stderr),
                file=sys.stderr,
            )
            outcome = "skipped_excluded"
            return

        text = extract_summary(payload)
        if not text:
            outcome = "skipped_no_text"
            return

        if not is_summary(text):
            # 普通回复，不是总结，跳过
            outcome = "skipped_not_summary"
            return

        meta_date, meta_source = parse_frontmatter(text)
        frontmatter_source = meta_source
        target = meta_date or today()
        if not source and payload_src is None and meta_source:
            normalized_meta = meta_source.strip().lower()
            if normalized_meta in exclusions.SOURCES and hook_excluded(
                rules, normalized_meta, payload
            ):
                exclusions.record_hook(normalized_meta)
                print(
                    style.info("会话排除规则命中，已跳过写盘", stream=sys.stderr),
                    file=sys.stderr,
                )
                outcome = "skipped_excluded"
                return
        source = (source or meta_source or "unknown").strip().lower()
        secret_mode = _secret_mode_from_args(args)
        final_text = normalize_summary(text)
        final_text, secret_report = secrets_guard.apply_secret_mode(
            final_text, note_path(target, source), secret_mode
        )
        _emit_secret_notices(secret_report, secret_mode)

        path = ""
        try:
            path = write_daily_summary(target, source, final_text)
        except OSError as exc:
            outcome = "failed_write"
            log_day = target
            print(style.error(str(exc), stream=sys.stderr), file=sys.stderr)
            raise SystemExit(1) from exc
        outcome = "written"
        log_day = target
        print(style.ok(f"已写入 {path}", stream=sys.stderr), file=sys.stderr)
        _hook_reconcile_todos(target)
    except Exception:
        outcome = "error"
        raise
    finally:
        log_source = (
            cli_source
            or payload_src
            or (
                frontmatter_source.strip().lower()
                if isinstance(frontmatter_source, str)
                else ""
            )
            or "unknown"
        )
        try:
            hook_status.record(
                outcome,
                source=log_source,
                day=log_day,
                project_path=project_path,
            )
        except Exception:  # noqa: BLE001 - 诊断记录不得改变 hook 协议
            pass
        if antigravity:
            print("{}")


def _hook_status_time(value: object) -> str:
    """把 ISO 时间格式化为可读时间；无法解析时原样返回。"""
    text = str(value or "").replace("T", " ")
    return text[:19] if len(text) >= 19 else text


HOOK_FOLLOW_INTERVAL = 1.0


def _hook_entry_signature(entry: dict) -> tuple:
    return (
        entry.get("at"),
        entry.get("source"),
        entry.get("result"),
        entry.get("day"),
        entry.get("project"),
    )


def _hook_entry_line(entry: dict, *, prefix: str = "  ") -> str:
    day = f"（{entry['day']}）" if entry.get("day") else ""
    return (
        f"{prefix}{_hook_status_time(entry['at'])} · {entry['source']} · "
        f"{hook_status.result_label(entry['result'])}{day}"
    )


def _hook_filters(
    args: argparse.Namespace,
) -> tuple[object, list[str] | None, list[str] | None]:
    """解析 hook-status 的过滤参数；无法解析的 --since 转成退出码 2。"""
    raw_since = getattr(args, "since", None)
    since = None
    if raw_since:
        try:
            since = hook_status.parse_since(raw_since)
        except ValueError as exc:
            print(style.error(str(exc)), file=sys.stderr)
            raise SystemExit(2) from exc
    sources = [str(item) for item in (getattr(args, "source", None) or [])]
    results = [str(item) for item in (getattr(args, "result", None) or [])]
    return since, (sources or None), (results or None)


def _hook_filters_payload(
    raw_since: object,
    sources: list[str] | None,
    results: list[str] | None,
) -> dict | None:
    if not raw_since and not sources and not results:
        return None
    return {
        "since": raw_since or None,
        "sources": sources or [],
        "results": results or [],
    }


def _follow_hook_status(
    path: Path,
    *,
    since=None,
    sources: list[str] | None = None,
    results: list[str] | None = None,
) -> None:
    """持续跟踪新追加的记录，直到 Ctrl-C；只打印匹配过滤条件的新记录。"""
    print("正在跟踪 hook 运行记录（Ctrl-C 退出）")
    seen: set[tuple] = set()
    warned_corrupt = False
    try:
        initial = hook_status.read(path)
        if initial["corrupt"] and not warned_corrupt:
            print("hook 运行记录文件无法解析，可用 sift hook-status --clear 重建")
            warned_corrupt = True
        for entry in initial["entries"]:
            seen.add(_hook_entry_signature(entry))
        while True:
            time.sleep(HOOK_FOLLOW_INTERVAL)
            data = hook_status.read(path)
            if data["corrupt"] and not warned_corrupt:
                print("hook 运行记录文件无法解析，可用 sift hook-status --clear 重建")
                warned_corrupt = True
            for entry in data["entries"]:
                signature = _hook_entry_signature(entry)
                if signature in seen:
                    continue
                seen.add(signature)
                matched = hook_status.filter_entries(
                    [entry], since=since, sources=sources, results=results
                )
                if not matched:
                    continue
                print(_hook_entry_line(matched[0], prefix=""))
    except KeyboardInterrupt:
        return


def _doctor_summary(checks: list) -> dict:
    summary = {"ok": 0, "warn": 0, "fail": 0}
    for check in checks:
        if check.level in summary:
            summary[check.level] += 1
    return summary


def _doctor_status(checks: list) -> str:
    summary = _doctor_summary(checks)
    if summary["fail"]:
        return "fail"
    if summary["warn"]:
        return "warn"
    return "ok"


def _redact_bundle_text(text: str) -> str:
    """诊断包脱敏：去掉本机目录前缀与用户路径，只保留可读诊断标题。"""
    if not text:
        return text
    replacements: list[tuple[str, str]] = []
    try:
        replacements.append((str(Path.home()), "~"))
    except Exception:  # noqa: BLE001
        pass
    try:
        replacements.append((str(user_config_path().parent), "<config>"))
    except Exception:  # noqa: BLE001
        pass
    try:
        replacements.append((str(vault_path()), "<vault>"))
    except SystemExit:
        pass
    except Exception:  # noqa: BLE001
        pass
    result = text
    for raw, placeholder in sorted(replacements, key=lambda item: len(item[0]), reverse=True):
        if raw:
            result = result.replace(raw, placeholder)
    result = re.sub(r"/(?:Users|home)/[^\s，；:：]+", "<path>", result)
    result = re.sub(r"~/[^\s，；:：()（）<>\"']+", "<path>", result)
    result = re.sub(
        r"(?<![\w:/])/(?:[^\s/，；:：()（）<>\"']+/)*[^\s/，；:：()（）<>\"']*",
        "<path>",
        result,
    )
    return result


def _hook_diagnostic_bundle(
    *,
    data: dict,
    entries: list[dict],
    summary: dict,
    enabled: bool,
    filters: dict | None,
    associations: list[dict] | None,
    checks: list,
) -> dict:
    """构造脱敏诊断包：不含本机路径、project 短哈希、正文或玩家配置。"""
    payload: dict = {
        "schema": "chatsift-hook-diagnostics",
        "version": 1,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "filters": filters,
        "hook_status": {
            "enabled": enabled,
            "corrupt": bool(data.get("corrupt")),
            "total": summary["total"],
            "counts": summary["counts"],
            "sources": summary["sources"],
            "last": summary["last"],
            "entries": [hook_status.entry_view(entry) for entry in entries],
        },
        "doctor": {
            "status": _doctor_status(checks),
            "summary": _doctor_summary(checks),
            "checks": [
                {
                    "level": check.level,
                    "title": _redact_bundle_text(check.title),
                    "detail": _redact_bundle_text(check.detail),
                }
                for check in checks
            ],
        },
    }
    if associations is not None:
        payload["hook_status"]["sessions_without_notes"] = associations
    return payload


def cmd_hook_status(args: argparse.Namespace) -> None:
    """查看 / 筛选 / 跟踪 / 导出 / 清空 hook 最近触发与跳过原因记录。"""
    path = config.hook_status_path()
    if args.clear:
        if not path.exists():
            print("暂无记录可清空")
            return
        if hook_status.clear(path):
            print("已清空 hook 运行记录")
            return
        print(style.error(f"清空 hook 运行记录失败：{path}"), file=sys.stderr)
        raise SystemExit(1)

    since, sources, results = _hook_filters(args)
    if getattr(args, "follow", False):
        _follow_hook_status(path, since=since, sources=sources, results=results)
        return

    data = hook_status.read(path)
    entries = hook_status.filter_entries(
        data["entries"], since=since, sources=sources, results=results
    )
    summary = hook_status.summarize(entries)
    enabled = hook_status.is_enabled()
    filters = _hook_filters_payload(getattr(args, "since", None), sources, results)
    associations = (
        session_audit.sessions_without_notes(entries)
        if getattr(args, "audit", False)
        else None
    )

    export_target = getattr(args, "export", None)
    if export_target:
        checks = status.collect()
        payload = _hook_diagnostic_bundle(
            data=data,
            entries=entries,
            summary=summary,
            enabled=enabled,
            filters=filters,
            associations=associations,
            checks=checks,
        )
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        if export_target == "-":
            print(text, end="")
            return
        target = Path(export_target).expanduser()
        try:
            target.write_text(text, encoding="utf-8")
        except OSError as exc:
            print(style.error(f"导出诊断包失败：{exc}"), file=sys.stderr)
            raise SystemExit(1) from exc
        print(f"已导出脱敏诊断包：{target}")
        return

    if args.json:
        payload = {
            "enabled": enabled,
            "path": str(path),
            "version": data["version"],
            "corrupt": data["corrupt"],
            "counts": summary["counts"],
            "sources": summary["sources"],
            "last": summary["last"],
            "entries": entries[-20:],
        }
        if filters is not None:
            payload["filters"] = filters
        if associations is not None:
            payload["sessions_without_notes"] = associations
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    state = "开启" if enabled else "已关闭（SIFT_HOOK_STATUS=0）"
    print(f"hook 运行记录：{state} · {path}")
    if filters is not None:
        parts = []
        if filters["since"]:
            parts.append(f"since={filters['since']}")
        if filters["sources"]:
            parts.append("source=" + ",".join(filters["sources"]))
        if filters["results"]:
            parts.append("result=" + ",".join(filters["results"]))
        print("筛选：" + " · ".join(parts))
    if data["corrupt"]:
        print("hook 运行记录文件无法解析，可用 sift hook-status --clear 重建")
        if not data["entries"]:
            return
    if not entries:
        if data["entries"] and filters is not None:
            print("暂无符合筛选条件的 hook 触发记录")
        else:
            print("暂无 hook 触发记录（下次 agent 触发 hook 后会出现）")
        if associations is not None:
            print("有会话但无笔记：最近 7 天未发现")
        return

    last = summary["last"]
    day_text = f"（日期：{last['day']}）" if last.get("day") else ""
    print(
        f"最近触发：{_hook_status_time(last['at'])} · {last['source']} · "
        f"{hook_status.result_label(last['result'])}{day_text}"
    )
    counts = summary["counts"]
    print(
        f"最近 {summary['total']} 条："
        f"写入 {counts['written']} · 非总结 {counts['skipped_not_summary']} · "
        f"无文本 {counts['skipped_no_text']} · 内部跳过 {counts['skipped_internal']} · "
        f"排除跳过 {counts['skipped_excluded']} · 配置无效 {counts['skipped_invalid_config']} · "
        f"写入失败 {counts['failed_write']} · 异常 {counts['error']}"
    )
    source_parts = []
    for name, entry in summary["sources"].items():
        source_parts.append(
            f"{name} {_hook_status_time(entry['at'])[:16]} "
            f"{hook_status.result_label(entry['result'])}"
        )
    if source_parts:
        print("按来源最近：" + " · ".join(source_parts))
    print("最近记录：")
    for entry in reversed(entries[-10:]):
        print(_hook_entry_line(entry))
    if associations is not None:
        if associations:
            parts = [
                f"{item['day']} {item['source']}（{item['materials_chars']} 字符）"
                for item in associations
            ]
            print("有会话但无笔记：" + " · ".join(parts))
        else:
            print("有会话但无笔记：最近 7 天未发现")


def _selected_agents(args: argparse.Namespace) -> set[str]:
    """--claude/--codex/--opencode/--gemini/--antigravity 都没给时，默认全做。"""
    keys = ("claude", "codex", "opencode", "gemini", "antigravity")
    picked = {key for key in keys if getattr(args, key, False)}
    return picked or set(keys)


def cmd_setup_hooks(args: argparse.Namespace) -> None:
    """把 sift hook 一键配置到 Claude Code / Codex / OpenCode / Gemini CLI / Antigravity。"""
    agents = _selected_agents(args)

    for line in configure(agents, args.hook_command, args.remove, args.dry_run):
        print(style.info(line))

    if not args.dry_run and not args.remove and "codex" in agents:
        print(style.dim("提示：Codex 需在下次启动 `codex` 时于 /hooks 界面信任 sift hook，否则不会执行。"))


def cmd_wiki_link(args: argparse.Namespace) -> None:
    """刷新 SiftWiki 页面的「相关页面」块。"""
    result = wiki_link.refresh(dry_run=args.dry_run, remove=args.remove)

    if args.json:
        print(
            json.dumps(
                {
                    "changed": result.changed,
                    "unchanged": result.unchanged,
                    "skipped": result.skipped,
                    "dry_run": result.dry_run,
                    "remove": result.remove,
                    "conflicts": result.conflicts,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    verb = "将移除" if result.remove else "将更新"
    if args.dry_run:
        print(style.info(f"[dry-run] {verb} {len(result.changed)} 页的相关页面"))
    elif result.changed:
        print(style.ok(f"{'移除' if result.remove else '更新'} {len(result.changed)} 页的相关页面"))
    else:
        print(style.dim("相关页面没有变化"))

    for relative in result.changed:
        print(style.info(f"  {relative}"))
    if result.unchanged:
        print(style.dim(f"未变：{result.unchanged} 页"))
    if result.skipped:
        print(style.warn(f"跳过：{len(result.skipped)} 页有手工「相关页面」小节"))
        for relative in result.skipped:
            print(style.dim(f"  {relative}"))
    if result.conflicts:
        print(style.warn(f"冲突：{len(result.conflicts)} 页在写入前已删除或无法读取，未写盘"))
        for conflict in result.conflicts:
            print(style.dim(f"  {conflict}"))


def cmd_wiki_map(args: argparse.Namespace) -> None:
    """生成 SiftWiki/map.md（Mermaid 结构图 + 标签 + 孤岛）。"""
    output = Path(args.output).expanduser() if args.output else None
    try:
        path, text = wiki_map.write_map(output=output, dry_run=args.dry_run)
    except OSError as exc:
        raise SystemExit(f"写入图谱失败：{exc}") from exc

    if args.dry_run:
        print(text, end="")
        return
    print(style.ok(f"图谱：{path}"))
    print(style.dim("Mermaid 结构图 / 按标签 / 孤岛页面；编译时自动重写"))


def cmd_wiki_lint(args: argparse.Namespace) -> None:
    """静态检查知识库，报告写到 outputs/lint.md。"""
    output = Path(args.output).expanduser() if args.output else None
    try:
        result = wiki_lint.lint(
            output=output,
            dry_run=args.dry_run,
            near_duplicates=getattr(args, "near_duplicates", False),
        )
    except OSError as exc:
        raise SystemExit(f"检查失败：{exc}") from exc

    if args.json:
        print(wiki_lint.as_json(result))
    elif args.dry_run:
        print(result.report, end="")
    else:
        counts = result.counts()
        print(
            style.info(
                f"检查 {result.pages} 页："
                f"{counts[wiki_lint.ERROR]} 错误 · "
                f"{counts[wiki_lint.WARN]} 警告 · "
                f"{counts[wiki_lint.INFO]} 提示"
            )
        )
        if result.path is not None:
            print(style.dim(f"报告：{result.path}"))
        for issue in result.issues[:20]:
            head = f"  {issue.page} — {issue.message}"
            if issue.level == wiki_lint.ERROR:
                print(style.error(head))
            elif issue.level == wiki_lint.WARN:
                print(style.warn(head))
            else:
                print(style.dim(head))
        if len(result.issues) > 20:
            print(style.dim(f"  …其余 {len(result.issues) - 20} 条见报告"))
        if result.near_duplicates is not None:
            if result.near_duplicates:
                print(style.info(f"近义重复候选：{len(result.near_duplicates)} 对"))
                for item in result.near_duplicates:
                    print(
                        style.dim(
                            f"  {item.left}（{item.left_title}） ↔ "
                            f"{item.right}（{item.right_title}） — "
                            f"相似度 {item.score:.2f}"
                        )
                    )
                    print(style.dim(f"    依据：{item.signals.describe()}"))
            elif result.pages == 0:
                print(style.dim("近义重复候选：知识库不存在或无页面，未发现候选"))
            else:
                print(style.dim("近义重复候选：未发现候选"))

    if result.errors or (args.strict and result.warnings):
        raise SystemExit(1)


def _print_plan_result(payload: dict, *, json_mode: bool, text: str) -> None:
    if json_mode:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(style.info(text))


def _wiki_plan_failure(exc: Exception, *, json_mode: bool, conflicts: bool = False) -> None:
    if json_mode:
        payload: dict[str, object] = {"error": str(exc)}
        if isinstance(exc, wiki_fix.WikiFixConflictError):
            payload["conflicts"] = exc.conflicts
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(style.error(str(exc)), file=sys.stderr)
    if conflicts:
        raise SystemExit(SUMMARY_CONFLICT_EXIT_CODE)
    raise SystemExit(1)


def _run_wiki_apply(plan: dict, plan_path: Path, *, json_mode: bool) -> None:
    try:
        ctx = operation_lock()
        acquired = ctx.__enter__()
    except OperationLockError as exc:
        print(style.error(f"无法获取操作锁：{exc}", stream=sys.stderr), file=sys.stderr)
        raise SystemExit(1) from exc
    if not acquired:
        ctx.__exit__(None, None, None)
        _exit_operation_busy()
    try:
        result = wiki_fix.apply_plan(plan, plan_path=plan_path)
    except wiki_fix.WikiFixConflictError as exc:
        ctx.__exit__(type(exc), exc, exc.__traceback__)
        _wiki_plan_failure(exc, json_mode=json_mode, conflicts=True)
    except BaseException:
        ctx.__exit__(*sys.exc_info())
        raise
    else:
        ctx.__exit__(None, None, None)
    _print_plan_result(
        result,
        json_mode=json_mode,
        text=(
            f"已应用计划 {result.get('plan_id')}：更新 {len(result.get('updated', []))} 页"
            + (f"，删除 {len(result.get('deleted', []))} 页" if result.get("deleted") else "")
            + f"；备份在 {result.get('backups')}"
        ),
    )


def _wiki_plan_progress_enabled(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "progress", False)) or os.environ.get(
        "SIFT_WIKI_PROGRESS"
    ) == "1"


def _wiki_plan_progress_printer():
    """把 Wiki 两阶段计划的逐页 / 模型流式进度打到 stderr，避免污染 --json 的 stdout。"""

    def report(event: dict[str, object]) -> None:
        kind = event.get("event")
        label = "合并" if event.get("operation") == "dedupe" else "修复"
        index = event.get("index")
        total = event.get("total")
        page = event.get("page") or ""
        if kind == "page_start":
            print(f"[{label} {index}/{total}] {page}", file=sys.stderr, flush=True)
        elif kind == "stream":
            content = event.get("content_chars") or 0
            thinking = event.get("thinking_chars") or 0
            extra = f"已收 {content} 字"
            if thinking:
                extra += f"（思考 {thinking} 字）"
            print(
                f"[模型输出 {index}/{total}] {page} · {extra}",
                file=sys.stderr,
                flush=True,
            )
        elif kind == "page_done":
            if event.get("ok"):
                print(
                    f"[{label}完成 {index}/{total}] {page}",
                    file=sys.stderr,
                    flush=True,
                )
            else:
                print(
                    f"[{label}失败 {index}/{total}] {page} — {event.get('error')}",
                    file=sys.stderr,
                    flush=True,
                )

    return report


def cmd_wiki_fix(args: argparse.Namespace) -> None:
    """两阶段 AI 修复：--plan 生成计划，--apply 校验后写盘。"""
    if args.plan and args.apply is not None:
        raise SystemExit("--plan 与 --apply 不能同时使用")
    if not args.plan and args.apply is None:
        raise SystemExit("请指定 --plan 生成修复计划，或 --apply [计划ID] 应用计划")
    if args.apply is not None:
        try:
            plan, plan_path = wiki_fix.load_plan(args.apply, operation="fix")
        except wiki_fix.WikiFixError as exc:
            _wiki_plan_failure(exc, json_mode=args.json)
        _run_wiki_apply(plan, plan_path, json_mode=args.json)
        return
    try:
        plan = wiki_fix.plan_fix(
            pages=args.page,
            model=args.model,
            timeout=args.timeout,
            progress=(
                _wiki_plan_progress_printer()
                if _wiki_plan_progress_enabled(args)
                else None
            ),
        )
    except wiki_fix.WikiFixError as exc:
        _wiki_plan_failure(exc, json_mode=args.json)
    except api.ApiError as exc:
        _wiki_plan_failure(wiki_fix.WikiFixError(f"调用模型失败：{exc}"), json_mode=args.json)
    payload = wiki_fix.plan_as_dict(plan)
    payload["plan_path"] = str(wiki_fix.plans_dir() / f"{plan['id']}.json")
    _print_plan_result(
        payload,
        json_mode=args.json,
        text=(
            f"已生成修复计划 {plan['id']}：{len(plan.get('updates') or [])} 页待修复；"
            f"确认后运行 sift wiki fix --apply {plan['id']}"
        ),
    )


def cmd_wiki_dedupe(args: argparse.Namespace) -> None:
    """两阶段 AI 合并近义重复页：--plan 生成计划，--apply 校验后写盘。"""
    if args.plan and args.apply is not None:
        raise SystemExit("--plan 与 --apply 不能同时使用")
    if not args.plan and args.apply is None:
        raise SystemExit("请指定 --plan 生成合并计划，或 --apply [计划ID] 应用计划")
    if args.apply is not None:
        try:
            plan, plan_path = wiki_fix.load_plan(args.apply, operation="dedupe")
        except wiki_fix.WikiFixError as exc:
            _wiki_plan_failure(exc, json_mode=args.json)
        _run_wiki_apply(plan, plan_path, json_mode=args.json)
        return
    try:
        plan = wiki_dedupe.plan_dedupe(
            left=args.left,
            right=args.right,
            model=args.model,
            timeout=args.timeout,
            progress=(
                _wiki_plan_progress_printer()
                if _wiki_plan_progress_enabled(args)
                else None
            ),
        )
    except wiki_fix.WikiFixError as exc:
        _wiki_plan_failure(exc, json_mode=args.json)
    except api.ApiError as exc:
        _wiki_plan_failure(wiki_fix.WikiFixError(f"调用模型失败：{exc}"), json_mode=args.json)
    payload = wiki_fix.plan_as_dict(plan)
    payload["plan_path"] = str(wiki_fix.plans_dir() / f"{plan['id']}.json")
    _print_plan_result(
        payload,
        json_mode=args.json,
        text=(
            f"已生成合并计划 {plan['id']}：合并 {len(plan.get('deletes') or [])} 对、"
            f"更新 {len(plan.get('updates') or [])} 页；确认后运行 sift wiki dedupe --apply {plan['id']}"
        ),
    )


def cmd_wiki_serve(args: argparse.Namespace) -> None:
    """启动本地交互式图谱。"""
    port = args.port if args.port is not None else web_port()
    try:
        wiki_view.serve(host=args.host, port=port, open_browser=not args.no_open)
    except OSError as exc:
        raise SystemExit(f"无法启动图谱服务：{exc}") from exc


def cmd_skills_list(args: argparse.Namespace) -> None:
    """列出内置 skill。"""
    skills = list_skills()
    if not skills:
        print("没有内置 skill")
        return
    for skill in skills:
        version = f"v{skill.version}" if skill.version else "无版本"
        print(f"{skill.name}\t{version}\t{skill.description}")


def cmd_skills_show(args: argparse.Namespace) -> None:
    """打印某个 skill 渲染后的内容（安装到 agent 后看到的样子）。"""
    try:
        print(render_skill_document(args.name), end="")
    except KeyError as e:
        raise SystemExit(str(e.args[0])) from e


def cmd_setup_skills(args: argparse.Namespace) -> None:
    """把内置 skill 安装到 Claude Code / Codex / OpenCode / Gemini CLI / Antigravity。"""
    agents = _selected_agents(args)

    for line in install(agents, remove=args.remove, dry_run=args.dry_run):
        print(style.info(line))

    if not args.dry_run and not args.remove:
        print(style.dim("提示：安装后可在 agent 里用 `/sift-daily-summary` 触发当天总结。"))


def cmd_parse(args: argparse.Namespace) -> None:
    """把 Daily 笔记解析成结构化数据，供建索引、检索与二次处理。"""
    if args.path:
        path = Path(args.path).expanduser()
    else:
        if not (args.date and args.source):
            raise SystemExit("给 --path，或用 --date 与 --source 定位笔记")
        target = datetime.strptime(args.date, "%Y-%m-%d").date()
        path = note_path(target, args.source)
        if not path.is_file():  # 旧版扁平布局
            legacy = daily_dir() / f"{args.date}-{args.source}.md"
            if legacy.is_file():
                path = legacy

    if not path.is_file():
        raise SystemExit(f"找不到笔记：{path}")

    summary = parse_summary(path.read_text(encoding="utf-8"), raw_path=str(path))

    if args.json:
        print(json.dumps(summary.model_dump(mode="json"), ensure_ascii=False, indent=2))
        return

    counts = summary.counts()
    print(f"{summary.date} · {summary.source} · schema {summary.schema_version} · {path.name}")
    print("  条目：" + "  ".join(f"{k}={v}" for k, v in counts.items()))
    if summary.tags:
        print("  标签：" + " ".join(summary.tags))
    if summary.projects:
        print("  项目：" + "、".join(summary.projects))
    if summary.todos:
        print("  待办：")
        for todo in summary.todos:
            mark = "x" if todo.done else " "
            print(f"    [{mark}] {todo.text}")


@_locked_model_command
def cmd_summarize(args: argparse.Namespace) -> None:
    """立即总结：读当天会话 → 调 agent → 写笔记，全程打进度。"""
    spinner = Spinner()
    secret_mode = _secret_mode_from_args(args)
    try:
        result = summarize.summarize(
            args.source,
            date.fromisoformat(args.date),
            model=args.model,
            on_stage=spinner.stage,
            on_progress=lambda elapsed, chars: spinner.tick(elapsed, chars),
            timeout=args.timeout,
            write=not args.no_write,
            force=args.force,
            secret_mode=secret_mode,
        )
    except summarize.EmptySourceError as exc:
        spinner.done()
        print(style.dim(f"跳过：{exc}"), file=sys.stderr)
        raise SystemExit(EMPTY_SOURCE_EXIT_CODE) from exc
    except summarize.SummarizeConflictError as exc:
        spinner.done()
        print(style.error(str(exc), stream=sys.stderr), file=sys.stderr)
        exit_exc = SystemExit(SUMMARY_CONFLICT_EXIT_CODE)
        exit_exc.log_message = str(exc)  # 供 main._log_failure 留档冲突原因
        raise exit_exc from exc
    except summarize.SummarizeError as exc:
        spinner.done()
        raise SystemExit(str(exc)) from exc
    finally:
        spinner.done()

    _emit_secret_notices(_result_secret_report(result), secret_mode)
    print()
    print(style.ok(f"笔记：{result.path or '（未写盘）'}"))
    if result.backup is not None:
        print(style.info(f"备份：{result.backup}"))
    print(style.info(f"耗时：{result.elapsed:.1f} 秒 · 输出 {result.output_chars:,} 字符"))
    if result.counts:
        print(style.info("条目：" + "  ".join(f"{key}={value}" for key, value in result.counts.items())))
    excluded_sessions = getattr(getattr(result, "materials", None), "excluded_sessions", 0)
    if excluded_sessions > 0:
        print(style.info(f"排除：{excluded_sessions} 个会话（命中本地排除规则）"))


def _run_staged(run, *, label: str, quiet: bool):
    """在转圈里跑 ``run(on_stage, on_progress)``；``quiet`` 时直接跑，不产生任何额外输出。

    ``on_progress`` 喂的是流式已收字数，非终端（桌面端日志面板）也会按秒打进度行。
    """
    if quiet:
        return run(None, None)
    spinner = Spinner()
    try:
        return spin(lambda: run(spinner.stage, spinner.update), label=label, spinner=spinner)
    finally:
        spinner.done()


@_locked_model_command
def cmd_digest(args: argparse.Namespace) -> None:
    """把某天各来源的总结合并成 DailySiftWiki / DailySiftTODO 两份。"""
    target = date.fromisoformat(args.date)
    secret_mode = _secret_mode_from_args(args)
    try:
        result = _run_staged(
            lambda stage, progress: digest.digest(
                target,
                force=args.force,
                dry_run=args.dry_run,
                model=args.model,
                timeout=args.timeout,
                on_stage=stage,
                on_progress=progress,
                secret_mode=secret_mode,
            ),
            label="合并中",
            quiet=args.json or args.dry_run,
        )
    except digest.DigestError as exc:
        raise SystemExit(str(exc)) from exc

    digest_secret_report = _result_secret_report(result)
    _emit_secret_notices(digest_secret_report, secret_mode)
    if args.json:
        payload = {
            "date": target.isoformat(),
            "sources": result.sources,
            "wiki": str(result.wiki_path) if result.wiki_path else None,
            "todo": str(result.todo_path) if result.todo_path else None,
            "skipped": result.skipped,
            "input_chars": result.input_chars,
            "output_chars": result.output_chars,
        }
        payload.update(_secret_json_fields(digest_secret_report))
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if args.dry_run:
        print(result.prompt or "", end="")
        return

    if result.skipped:
        print(style.warn(f"{target.isoformat()} 没有变化，跳过（--force 可强制重跑）"))
        return

    print(style.ok(f"Wiki：{result.wiki_path}"))
    print(style.ok(f"TODO：{result.todo_path}"))
    print(style.info(f"来源：{'、'.join(result.sources)}"))
    print(style.info(f"素材：{result.input_chars:,} 字符 · 输出 {result.output_chars:,} 字符"))
    _cli_auto_reconcile(target)


def _cli_auto_reconcile(anchor: date | None = None) -> None:
    """digest / pipeline 成功后的自动待办对账；只在对账成功或已调用模型时打印。"""
    root = vault_path()
    todo = root / layout().todo
    if not todo.is_dir():
        return
    try:
        result = todo_reconcile.reconcile(
            todo, today=anchor, wiki_dir=root / layout().wiki
        )
    except Exception as exc:  # noqa: BLE001 - 对账失败不影响汇总结果
        print(style.warn(f"待办对账失败：{exc}"), file=sys.stderr)
        return
    if result.skipped and result.reason in ("no_active", "disabled", "unchanged"):
        return
    if result.skipped:
        print(style.info(f"待办对账：跳过（{result.reason}）"))
        return
    print(
        style.info(
            f"待办对账：自动完成 {len(result.auto_done)} · 待确认 {len(result.needs_confirm)} · "
            f"合并 {len(result.merged)} · 精炼 {len(result.refined)}"
        )
    )


@_locked_model_command
def cmd_compile(args: argparse.Namespace) -> None:
    """把某天的 DailySiftWiki 编译成 SiftWiki 概念页。"""
    target = date.fromisoformat(args.date)
    secret_mode = _secret_mode_from_args(args)
    try:
        result = _run_staged(
            lambda stage, progress: wiki_compile.compile_wiki(
                target,
                force=args.force,
                dry_run=args.dry_run,
                model=args.model,
                timeout=args.timeout,
                on_stage=stage,
                on_progress=progress,
                secret_mode=secret_mode,
            ),
            label="编译中",
            quiet=args.json or args.dry_run,
        )
    except wiki_compile.CompileError as exc:
        raise SystemExit(str(exc)) from exc

    compile_secret_report = _result_secret_report(result)
    _emit_secret_notices(compile_secret_report, secret_mode)
    if args.json:
        payload = {
            "date": target.isoformat(),
            "pages": [str(path) for path in result.pages],
            "skipped": result.skipped,
            "log": result.log,
            "linked": result.linked,
            "input_chars": result.input_chars,
            "output_chars": result.output_chars,
        }
        payload.update(_secret_json_fields(compile_secret_report))
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if args.dry_run:
        print(result.prompt or "", end="")
        return

    if result.skipped:
        print(style.warn(f"{target.isoformat()} 没有变化，跳过（--force 可强制重跑）"))
        return

    if not result.pages:
        print(style.dim(f"{target.isoformat()} 没有需要沉淀的页面"))
        if result.log:
            print(style.dim(f"说明：{result.log}"))
        return

    print(style.ok(f"页面：{len(result.pages)}"))
    for path in result.pages:
        print(style.info(f"  {path}"))
    if result.linked:
        print(style.dim(f"相关页面：{len(result.linked)} 页已刷新"))
    if result.log:
        print(style.dim(f"日志：{result.log}"))


def _ingest_progress_printer():
    """把读取进度事件打到 stderr，避免污染 --json 的 stdout。"""

    def report(event: dict[str, object]) -> None:
        kind = event.get("event")
        if kind == "read_start":
            print(
                f"[读取 {event.get('index')}/{event.get('total')}] {event.get('relative')}",
                file=sys.stderr,
                flush=True,
            )
        elif kind == "read_done":
            if event.get("ok"):
                print(
                    f"[读取完成 {event.get('index')}/{event.get('total')}] "
                    f"{event.get('relative')}",
                    file=sys.stderr,
                    flush=True,
                )
            else:
                print(
                    f"[读取失败 {event.get('index')}/{event.get('total')}] "
                    f"{event.get('relative')} — {event.get('error')}",
                    file=sys.stderr,
                    flush=True,
                )
        elif kind == "read_complete":
            print(
                f"[读取结束] 共 {event.get('total')} 篇，失败 {event.get('failed')} 篇",
                file=sys.stderr,
                flush=True,
            )

    return report


@_locked_model_command
def cmd_ingest(args: argparse.Namespace) -> None:
    """把 raw/ 里的 Markdown 摄入成 wiki 页面。"""
    paths = [Path(item).expanduser() for item in args.paths] or None
    secret_mode = _secret_mode_from_args(args)
    try:
        result = wiki_ingest.ingest(
            paths,
            force=args.force,
            dry_run=args.dry_run,
            model=args.model,
            timeout=args.timeout,
            detect_encoding=getattr(args, "detect_encoding", False),
            read_workers=max(1, getattr(args, "read_workers", wiki_ingest.MAX_READ_WORKERS)),
            progress=_ingest_progress_printer() if getattr(args, "progress", False) else None,
            secret_mode=secret_mode,
        )
    except wiki_ingest.IngestError as exc:
        raise SystemExit(str(exc)) from exc

    report_error = getattr(result, "report_error", "")
    if report_error:
        print(style.warn(report_error), file=sys.stderr)

    _emit_secret_notices(_result_secret_report(result), secret_mode)
    if args.json:
        print(wiki_ingest.as_json(result))
        if result.errors:
            raise SystemExit(1)
        return

    if result.dry_run:
        ok_count = len(result.items) - len(result.errors)
        print(style.info(f"将摄入 {ok_count} 篇原文（dry-run，不调模型）"))
        for item in result.items:
            if item.error:
                print(style.error(f"  [失败] {item.relative} — {item.error}"))
                continue
            if item.status == "unchanged":
                tag = "未变化"
            elif item.status == "changed":
                tag = "有更新"
            else:
                tag = "新增"
            print(style.dim(f"  [{tag}] {item.relative} → 提示词 {item.prompt_chars:,} 字符"))
        if result.items and not ok_count:
            print(style.warn(f"没有可摄入内容：{len(result.items)} 篇原文读取或处理失败"))
        print(style.warn("预览：去掉 --dry-run 才会真的调模型、写页面。"))
        if result.errors:
            raise SystemExit(1)
        return

    for item in result.items:
        if item.error:
            print(style.error(f"失败：{item.relative} — {item.error}"))
        elif item.status == "unchanged":
            print(style.dim(f"跳过（未变化）：{item.relative}"))
        elif item.pages:
            print(style.ok(f"摄入 {item.relative}：写入 {len(item.pages)} 页"))
        else:
            print(style.info(f"{item.relative}：{item.log or '没有需要沉淀的页面'}"))

    if result.items and len(result.errors) == len(result.items):
        print(style.warn(f"没有可摄入内容：{len(result.items)} 篇原文读取或处理失败"))
    if result.pages:
        print(style.dim("索引 / 关系 / 图谱已刷新"))
    if result.report_path is not None:
        print(style.dim(f"失败报告：{result.report_path}"))
    if result.errors:
        raise SystemExit(1)


def _last_run_time(raw) -> str:
    if not isinstance(raw, str) or not raw:
        return "—"
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return raw
    return f"{moment:%Y-%m-%d %H:%M}"


def _print_last_run(last_run) -> None:
    if not isinstance(last_run, dict):
        print(style.dim("最近一次执行：暂无最近执行摘要"))
        return
    exit_code = last_run.get("exit_code")
    code = exit_code if isinstance(exit_code, int) and not isinstance(exit_code, bool) else None
    failed = code is not None and code != 0
    when = _last_run_time(last_run.get("started_at") or last_run.get("finished_at"))
    trigger = last_run.get("trigger_label") or schedule_mod.TRIGGER_LABELS.get(
        last_run.get("trigger") or "", last_run.get("trigger") or ""
    )
    date_text = last_run.get("date") or ""
    parts: list[str] = []
    if when != "—":
        parts.append(when)
    if code is not None:
        parts.append(f"失败（退出码 {code}）" if code else "成功")
    if trigger:
        parts.append(str(trigger))
    if date_text:
        parts.append(f"目标 {date_text}")
    line = "最近一次执行：" + (" · ".join(parts) if parts else "暂无详情")
    if failed:
        print(style.warn(line))
        errors = last_run.get("errors") or []
        conflicts = last_run.get("conflicts") or []
        if errors:
            print(style.dim(f"    错误：{errors[0]}"))
        if conflicts:
            print(style.dim(f"    冲突：{'；'.join(conflicts[:3])}"))
        reused = [
            item.strip()
            for item in last_run.get("reused_sources") or []
            if isinstance(item, str) and item.strip()
        ]
        if reused:
            print(style.dim(f"    上次复用：{'、'.join(reused)}"))
        if date_text:
            print(style.dim(f"    重跑：sift schedule retry {date_text}"))
    elif code == 0:
        print(style.ok(line))
        reused = [
            item.strip()
            for item in last_run.get("reused_sources") or []
            if isinstance(item, str) and item.strip()
        ]
        if reused:
            print(style.dim(f"    上次复用：{'、'.join(reused)}"))
    else:
        print(style.info(line))


def _print_schedule_status(info: dict) -> None:
    """把 schedule.status_payload() 打印成中文说明（show / set 共用）。"""
    if info.get("error"):
        print(style.warn(info["error"]))
        return
    if not info.get("configured"):
        print(style.warn("还没有配置定时任务。"))
        print(style.dim("当天执行：sift schedule set --time 23:30 --target today"))
        print(style.dim("总结昨天：sift schedule set --time 00:30 --target yesterday"))
        if info.get("installed"):
            print(style.warn("系统调度里还残留着定时任务条目，运行 sift schedule remove 清理。"))
        _print_last_run(info.get("last_run"))
        archived_records = info.get("archived_records") or []
        if archived_records:
            print(
                style.dim(
                    f"已归档（移除前）执行记录 {len(archived_records)} 条，"
                    "运行 sift schedule history 查看（只读，不参与补跑）"
                )
            )
        return

    enabled = bool(info.get("enabled"))
    installed = bool(info.get("installed"))
    if enabled and installed:
        print(style.ok("定时任务：已启用"))
    elif enabled:
        print(style.warn("定时任务：已启用，但系统调度还没安装（运行 sift schedule enable）"))
    elif installed:
        print(style.warn("定时任务：已停用，但系统调度里还留着条目（运行 sift schedule disable）"))
    else:
        print(style.info("定时任务：已停用"))

    print(style.info(f"执行时间：每天 {info['time']}（{info['timezone']}）"))
    print(style.info(f"总结日期：{info['target_label']}"))
    print(style.info(f"总结来源：{'、'.join(info['sources'])}"))
    steps = "总结 → 汇总 → 编译 Wiki" if info.get("pipeline") else "仅总结，不汇总 / 编译"
    print(style.info(f"运行步骤：{steps}"))
    if info.get("model"):
        print(style.info(f"总结模型：{info['model']}"))
    preflight_issues = info.get("preflight") or []
    if preflight_issues:
        suffix = "（重新启用前请先处理）" if not enabled else ""
        print(style.warn(f"启用前检查：发现 {len(preflight_issues)} 个问题{suffix}"))
        for item in preflight_issues:
            print(style.warn(f"  - {item.get('message', '')}"))
            if item.get("hint"):
                print(style.dim(f"    建议：{item['hint']}"))
    else:
        print(style.ok("启用前检查：通过"))
    if info.get("next_run"):
        next_at = datetime.fromisoformat(info["next_run"])
        line = f"下次执行：{next_at:%Y-%m-%d %H:%M} → 总结 {info['next_target']}"
        if enabled and installed:
            print(style.info(line))
        else:
            print(style.dim(line + "（启用后生效）"))
    _print_last_run(info.get("last_run"))
    backend = info.get("platform", "")
    where = info.get("scheduler_path") or ""
    print(style.dim(f"调度方式：{backend} · {where}" if where else f"调度方式：{backend}"))
    if info.get("log_path"):
        print(style.dim(f"日志：{info['log_path']}"))
    if info.get("config_path"):
        print(style.dim(f"配置：{info['config_path']}"))
    if enabled and installed and info.get("catch_up_installed") is False:
        print(style.warn("系统调度还是旧格式（缺少心跳与登录补跑），运行 sift schedule enable 重新注册"))
    retryable = [rec for rec in info.get("records") or [] if rec.get("retryable")]
    if retryable:
        print(
            style.warn(
                f"有 {len(retryable)} 条失败或错过补跑窗口的记录，运行 sift schedule history 查看"
            )
        )
    failed_manual = [
        rec
        for rec in info.get("manual_records") or []
        if isinstance(rec.get("exit_code"), int) and rec.get("exit_code") != 0
    ]
    if failed_manual:
        latest = failed_manual[0]
        reason_text = ""
        errors = [str(item) for item in latest.get("errors") or [] if item]
        conflicts = [str(item) for item in latest.get("conflicts") or [] if item]
        if errors:
            reason_text = f"：{errors[0]}"
        elif conflicts:
            reason_text = f"：{conflicts[0]}"
        print(
            style.warn(
                f"有 {len(failed_manual)} 条失败的立即运行记录（最近 {latest.get('target') or '未知日期'}）"
                f"{reason_text}，运行 sift schedule history 查看"
            )
        )
    archived_records = info.get("archived_records") or []
    if archived_records:
        print(
            style.dim(
                f"已归档（移除前）执行记录 {len(archived_records)} 条，"
                "运行 sift schedule history 查看（只读，不参与补跑）"
            )
        )


def _fmt_record_time(raw, *, seconds: bool = False) -> str:
    if not isinstance(raw, str) or not raw:
        return "—"
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return raw
    if seconds:
        return f"{moment:%Y-%m-%d %H:%M:%S}"
    return f"{moment:%Y-%m-%d %H:%M}"


def _print_schedule_history(payload: dict) -> None:
    records = payload.get("records") or []
    manual_records = payload.get("manual_records") or []
    archived_records = [
        rec for rec in payload.get("archived_records") or [] if isinstance(rec, dict)
    ]
    print(
        style.info(
            f"执行记录：{payload.get('total', len(records))} 条"
            f"（自动补跑窗口 {payload.get('window_days', '')} 天，"
            f"每个日期最多自动尝试 {payload.get('auto_attempts_max', '')} 次）"
        )
    )
    if not records and not manual_records and not archived_records:
        print(
            style.dim(
                "还没有执行记录；到点触发、漏跑补跑、失败重试或立即运行后这里会出现记录。"
            )
        )
        return
    if not records and not archived_records:
        print(style.dim("还没有自动执行记录。"))
    elif not records and archived_records:
        print(style.dim("当前没有活跃的自动执行记录。"))
    for rec in records:
        status = rec.get("status")
        label = rec.get("status_label") or status or ""
        target = rec.get("target") or "—"
        slot = _fmt_record_time(rec.get("slot_at"))
        started = _fmt_record_time(rec.get("started_at"), seconds=True)
        actual = started if started != "—" else "尚未补跑"
        line = (
            f"{target}  {label}  原定 {slot}  实际 {actual}  "
            f"尝试 {rec.get('attempts', 0)} 次"
        )
        if status == "ok" or status == "preexisting":
            print(style.ok(line))
        elif status == "running":
            print(style.info(line))
        else:
            print(style.warn(line))
        if rec.get("last_error"):
            print(style.dim(f"    原因：{rec['last_error']}"))
        failed = status not in ("ok", "preexisting", "running", "missed_window")
        history = [attempt for attempt in rec.get("history") or [] if isinstance(attempt, dict)]
        has_reuse = any(attempt.get("reused_sources") for attempt in history)
        if failed or has_reuse:
            for index, attempt in enumerate(history, 1):
                when = _fmt_record_time(attempt.get("started_at"), seconds=True)
                finish = _fmt_record_time(attempt.get("finished_at"), seconds=True)
                trigger = schedule_mod.TRIGGER_LABELS.get(
                    attempt.get("trigger") or "", attempt.get("trigger") or ""
                )
                reused = [
                    str(item)
                    for item in (attempt.get("reused_sources") or [])
                    if isinstance(item, str) and item
                ]
                reuse_note = f"；复用 {'、'.join(reused)}" if reused else ""
                errors = "；".join(attempt.get("errors") or [])
                if not errors:
                    errors = "成功" if attempt.get("exit_code") == 0 else "执行失败"
                print(
                    style.dim(
                        f"    第 {index} 次 {when} ～ {finish}"
                        f"（{trigger}{reuse_note}）：{errors}"
                    )
                )
        if rec.get("retryable"):
            print(style.dim(f"    重跑：sift schedule retry {target}"))
    if manual_records:
        print()
        print(
            style.info(
                f"立即运行：{payload.get('manual_total', len(manual_records))} 条"
                "（独立记录，不影响自动补跑 / 重试计划）"
            )
        )
        for rec in manual_records:
            code = rec.get("exit_code")
            failed = not isinstance(code, int) or isinstance(code, bool) or code != 0
            label = f"失败（退出码 {code if isinstance(code, int) else 1}）" if failed else "成功"
            target = rec.get("target") or "—"
            started_at = _fmt_record_time(rec.get("started_at"), seconds=True)
            finished_at = _fmt_record_time(rec.get("finished_at"), seconds=True)
            line = f"立即运行  {target}  {label}  开始 {started_at}  结束 {finished_at}"
            if failed:
                print(style.warn(line))
                errors = rec.get("errors") or []
                conflicts = rec.get("conflicts") or []
                if errors:
                    print(style.dim(f"    原因：{'；'.join(str(item) for item in errors)}"))
                if conflicts:
                    print(style.dim(f"    冲突：{'；'.join(str(item) for item in conflicts[:3])}"))
            else:
                print(style.ok(line))
    if archived_records:
        print()
        archived_total = payload.get("archived_total", len(archived_records))
        print(
            style.info(
                f"已归档（移除前）：{archived_total} 条"
                "（只读，不参与自动补跑 / 重试与告警）"
            )
        )
        state_labels = {
            "ok": "成功",
            "failed": "失败",
            "running": "执行中断",
            "missed_window": "错过补跑窗口",
            "preexisting": "已有记录",
        }
        for rec in archived_records:
            target = rec.get("target") or "—"
            state = rec.get("state") or ""
            label = state_labels.get(state, state or "未知状态")
            archived_at = _fmt_record_time(rec.get("archived_at"), seconds=True)
            attempts = rec.get("attempts_total")
            if not isinstance(attempts, int) or isinstance(attempts, bool):
                attempts = len(rec.get("history") or [])
            print(style.dim(f"    {target}  {label}  归档 {archived_at}  尝试 {attempts} 次"))
            if rec.get("last_error"):
                print(style.dim(f"    原因：{rec['last_error']}"))
            print(style.dim("    只读：已归档记录不参与重试，也不会生成重跑建议"))


def cmd_schedule_history(args: argparse.Namespace) -> None:
    """查看定时任务执行记录（失败原因、补偿时间、可重跑项）。"""
    payload = schedule_mod.history_payload(limit=getattr(args, "limit", None))
    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    _print_schedule_history(payload)


def cmd_schedule_retry(args: argparse.Namespace) -> None:
    """手动重跑指定目标日期：绕过补跑窗口与自动重试上限。"""
    try:
        config = schedule_mod.load_schedule()
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    if config is None:
        raise SystemExit("还没有配置定时任务，先运行 sift schedule set --time HH:MM")
    schedule_mod.trim_log()
    day = date.fromisoformat(args.date)
    try:
        result = schedule_mod.retry_target(
            config,
            day,
            trigger=schedule_mod.TRIGGER_MANUAL,
            dry_run=args.dry_run,
            fresh=getattr(args, "fresh", False),
        )
    except schedule_mod.ScheduleBusyError:
        _exit_operation_busy()
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    if result.exit_code:
        raise SystemExit(result.exit_code)


def _print_schedule_preflight(issues: list) -> None:
    if not issues:
        print(style.ok("启用前检查：通过"))
        return
    print(style.warn(f"启用前检查发现 {len(issues)} 个问题："))
    for issue in issues:
        print(style.warn(f"  - {issue.message}"))
        if issue.hint:
            print(style.dim(f"    建议：{issue.hint}"))


def _schedule_preflight_gate(
    config: schedule_mod.Schedule,
    *,
    yes: bool,
    dry_run: bool,
    command: str,
) -> bool:
    """在写入配置 / 注册系统调度前做只读预检并处理确认。"""
    issues = schedule_mod.preflight(config)
    if not issues:
        return True
    _print_schedule_preflight(issues)
    if dry_run:
        return True
    if yes:
        print(style.warn("已确认：带上述缺失项继续。"))
        return True
    if not sys.stdin.isatty():
        raise SystemExit(
            "启用前检查未通过；补齐配置，或在非交互环境加 --yes 确认后重试"
            f"（sift schedule {command} --yes …）。已取消，未修改配置或系统调度"
        )
    try:
        raw = input("仍要启用 / 保存吗？[y/N] ")
    except EOFError:
        raw = ""
    answer = raw.strip().lower()
    if answer not in ("y", "yes"):
        print(style.info("已取消，未修改配置或系统调度"))
        return False
    print(style.warn("已确认：带上述缺失项继续。"))
    return True


def cmd_schedule_preflight(args: argparse.Namespace) -> None:
    """只读检查候选定时任务配置的来源 agent 与汇总模型接口。"""
    try:
        if args.sources is not None:
            sources = schedule_mod.normalize_sources(args.sources)
        else:
            sources = schedule_mod.default_sources()
        config = schedule_mod.Schedule(
            time=schedule_mod.DEFAULT_TIME,
            sources=sources,
            pipeline=not getattr(args, "only_summary", False),
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    issues = schedule_mod.preflight(config)
    if getattr(args, "json", False):
        payload = {
            "ok": not issues,
            "sources": list(config.sources),
            "pipeline": config.pipeline,
            "issues": [issue.to_dict() for issue in issues],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    if issues:
        print(style.warn(f"启用前检查发现 {len(issues)} 个问题："))
        for issue in issues:
            print(style.warn(f"  - {issue.message}"))
            if issue.hint:
                print(style.dim(f"    建议：{issue.hint}"))
        return
    print(style.ok("启用前检查：通过"))


def cmd_schedule_show(args: argparse.Namespace) -> None:
    """查看定时任务状态。"""
    info = schedule_mod.status_payload()
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return
    _print_schedule_status(info)


def cmd_schedule_set(args: argparse.Namespace) -> None:
    """保存定时任务配置并安装到系统调度器。"""
    try:
        existing = schedule_mod.load_schedule()
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc

    try:
        time_value = schedule_mod.normalize_time(args.time)
        if args.sources is not None:
            sources = schedule_mod.normalize_sources(args.sources)
        elif existing is not None:
            sources = existing.sources
        else:
            sources = schedule_mod.default_sources()
        target = args.target if args.target is not None else (
            existing.target if existing is not None else schedule_mod.TARGET_TODAY
        )
        model = args.model.strip() if args.model is not None else (
            existing.model if existing is not None else ""
        )
        config = schedule_mod.Schedule(
            time=time_value,
            target=target,
            sources=sources,
            model=model,
            pipeline=not args.only_summary,
            enabled=True,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    if not _schedule_preflight_gate(
        config,
        yes=getattr(args, "yes", False),
        dry_run=args.dry_run,
        command="set",
    ):
        return
    reset_summary = None
    if not args.dry_run and existing is None:
        try:
            reset_summary = schedule_mod.archive_and_reset_planning_state(
                reason="config_recreated"
            )
        except schedule_mod.ScheduleError as exc:
            raise SystemExit(str(exc)) from exc
    try:
        result = schedule_mod.install(config, dry_run=args.dry_run)
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    if not args.dry_run:
        config_file = schedule_mod.save_schedule(config)
    else:
        config_file = schedule_mod.schedule_config_path()

    if args.dry_run:
        print(style.info(f"[dry-run] 将写入 {config_file} 并安装到 {result.backend}"))
        for line in schedule_mod.format_schedule(config):
            print(style.info(line))
        if result.backend == "launchd":
            print(style.dim(f"将写入 {result.path}："))
            print(result.content, end="")
        else:
            print(style.dim("将写入 crontab："))
            print(result.content)
        return

    print(style.ok(f"已保存：{config_file}"))
    if reset_summary and reset_summary.get("changed"):
        archived_count = reset_summary.get("archived_count", 0)
        if archived_count:
            print(
                style.info(
                    f"旧执行记录已归档 {archived_count} 条，规划起点已重置"
                    "（立即运行记录保留）"
                )
            )
        else:
            print(style.info("旧规划状态已重置，规划起点从本次重建开始"))
    for line in schedule_mod.format_schedule(config):
        print(style.info(line))
    if result.backend == "launchd":
        state = "已更新" if result.changed else "无需改动"
        print(style.ok(f"launchd {state}：{result.path}"))
    else:
        state = "已写入" if result.changed else "无需改动"
        print(style.ok(f"crontab {state}"))
    next_at = schedule_mod.next_run(config)
    target_day = schedule_mod.resolve_target(config.target, next_at)
    print(style.info(f"下次执行：{next_at:%Y-%m-%d %H:%M} → 总结 {target_day.isoformat()}"))
    print(style.dim(f"日志：{schedule_mod.schedule_log_path()}"))


def cmd_schedule_enable(args: argparse.Namespace) -> None:
    """启用已保存的定时任务（并确保系统调度已安装）。"""
    try:
        existing = schedule_mod.load_schedule()
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    if existing is None:
        raise SystemExit("还没有配置定时任务，先运行 sift schedule set --time HH:MM")
    config = schedule_mod.Schedule.from_dict({**existing.to_dict(), "enabled": True})
    if not _schedule_preflight_gate(
        config,
        yes=getattr(args, "yes", False),
        dry_run=False,
        command="enable",
    ):
        return
    try:
        result = schedule_mod.install(config)
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    schedule_mod.save_schedule(config)
    print(style.ok("已启用定时任务"))
    for line in schedule_mod.format_schedule(config):
        print(style.info(line))
    where = result.path if result.backend == "launchd" else "crontab"
    print(style.dim(f"调度：{result.backend} · {where}"))
    next_at = schedule_mod.next_run(config)
    target_day = schedule_mod.resolve_target(config.target, next_at)
    print(style.info(f"下次执行：{next_at:%Y-%m-%d %H:%M} → 总结 {target_day.isoformat()}"))


def cmd_schedule_disable(args: argparse.Namespace) -> None:
    """停用定时任务：移除系统调度，保留已保存的配置。"""
    try:
        existing = schedule_mod.load_schedule()
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    if existing is None:
        raise SystemExit("还没有配置定时任务")
    config = schedule_mod.Schedule.from_dict({**existing.to_dict(), "enabled": False})
    try:
        changed = schedule_mod.uninstall()
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    schedule_mod.save_schedule(config)
    print(style.ok("已停用定时任务"))
    if changed:
        print(style.dim("系统调度条目已移除，配置保留；重新启用用 sift schedule enable"))
    else:
        print(style.dim("系统里本来就没有已安装的调度条目，配置保留"))


def cmd_schedule_remove(args: argparse.Namespace) -> None:
    """移除定时任务：删系统调度条目和 schedule.json，并归档旧执行记录、重置规划起点。"""
    try:
        changed = schedule_mod.uninstall()
        removed_config = schedule_mod.delete_schedule_config()
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    try:
        reset_summary = schedule_mod.archive_and_reset_planning_state(
            reason="schedule_remove"
        )
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    if changed or removed_config:
        print(style.ok("已移除定时任务"))
    if reset_summary.get("changed"):
        archived_count = reset_summary.get("archived_count", 0)
        if archived_count:
            print(
                style.info(
                    f"旧执行记录已归档 {archived_count} 条，规划起点已重置"
                    "（立即运行记录保留）"
                )
            )
        else:
            print(style.info("规划起点已重置（立即运行记录保留）"))
    elif not changed and not removed_config:
        print(style.dim("没有可移除的定时任务"))


def cmd_schedule_run(args: argparse.Namespace) -> None:
    """调度入口：到点执行、漏跑补跑与有限重试；``--now`` / ``--date`` 手动执行。"""
    try:
        config = schedule_mod.load_schedule()
    except schedule_mod.ScheduleError as exc:
        raise SystemExit(str(exc)) from exc
    if config is None:
        raise SystemExit("还没有配置定时任务，先运行 sift schedule set --time HH:MM")
    schedule_mod.trim_log()
    day = date.fromisoformat(args.date) if getattr(args, "date", None) else None
    if day is not None:
        # --date：显式指定目标日期，强制补跑并记为手动记录（方便之后自动补跑去重）
        try:
            if args.dry_run:
                result = schedule_mod.retry_target(
                    config,
                    day,
                    trigger=schedule_mod.TRIGGER_MANUAL,
                    dry_run=True,
                    fresh=getattr(args, "fresh", False),
                )
            else:
                result = schedule_mod.retry_target(
                    config,
                    day,
                    trigger=schedule_mod.TRIGGER_MANUAL,
                    fresh=getattr(args, "fresh", False),
                )
        except schedule_mod.ScheduleBusyError:
            _exit_operation_busy()
        except schedule_mod.ScheduleError as exc:
            raise SystemExit(str(exc)) from exc
    elif getattr(args, "now", False):
        # --now：共用执行锁并写入独立 manual_records，不影响自动补跑 / 重试计划
        try:
            result = schedule_mod.run_now(config, dry_run=args.dry_run)
        except schedule_mod.ScheduleBusyError:
            _exit_operation_busy()
        except schedule_mod.ScheduleError as exc:
            raise SystemExit(str(exc)) from exc
    else:
        try:
            tick = schedule_mod.run_tick(config, dry_run=args.dry_run)
        except schedule_mod.ScheduleError as exc:
            raise SystemExit(str(exc)) from exc
        if tick.busy:
            return
        if not tick.due:
            if args.dry_run or sys.stdout.isatty():
                print(
                    style.dim(
                        "没有到点或漏跑的定时任务；立即执行用 sift schedule run --now，"
                        "指定日期补跑用 sift schedule run --date YYYY-MM-DD"
                    )
                )
            return
        if tick.exit_code:
            raise SystemExit(tick.exit_code)
        return
    if result.exit_code:
        raise SystemExit(result.exit_code)


@_locked_model_command
def cmd_pipeline(args: argparse.Namespace) -> None:
    """一条龙：先汇总多来源，再把汇总编译成概念页。"""
    target = date.fromisoformat(args.date)
    secret_mode = _secret_mode_from_args(args)
    secret_reports: list[secrets_guard.SecretReport] = []
    payload: dict[str, object] = {"date": target.isoformat()}

    if not args.skip_digest:
        try:
            summary = _run_staged(
                lambda stage, progress: digest.digest(
                    target,
                    force=args.force,
                    model=args.model,
                    timeout=args.timeout,
                    on_stage=stage,
                    on_progress=progress,
                    secret_mode=secret_mode,
                ),
                label="合并中",
                quiet=args.json,
            )
        except digest.DigestError as exc:
            raise SystemExit(str(exc)) from exc
        digest_report = _result_secret_report(summary)
        secret_reports.append(digest_report)
        _emit_secret_notices(digest_report, secret_mode)
        payload["digest"] = {
            "wiki": str(summary.wiki_path) if summary.wiki_path else None,
            "todo": str(summary.todo_path) if summary.todo_path else None,
            "sources": summary.sources,
            "skipped": summary.skipped,
        }
        if not args.json:
            if summary.skipped:
                print(style.warn(f"汇总：{target.isoformat()} 没有变化，跳过"))
            else:
                print(style.ok(f"汇总：{summary.wiki_path}"))
                print(style.info(f"      {summary.todo_path}"))

    if not args.skip_compile:
        try:
            compiled = _run_staged(
                lambda stage, progress: wiki_compile.compile_wiki(
                    target,
                    force=args.force,
                    model=args.model,
                    timeout=args.timeout,
                    on_stage=stage,
                    on_progress=progress,
                    secret_mode=secret_mode,
                ),
                label="编译中",
                quiet=args.json,
            )
        except wiki_compile.CompileError as exc:
            raise SystemExit(str(exc)) from exc
        compile_report = _result_secret_report(compiled)
        secret_reports.append(compile_report)
        _emit_secret_notices(compile_report, secret_mode)
        payload["compile"] = {
            "pages": [str(path) for path in compiled.pages],
            "skipped": compiled.skipped,
            "log": compiled.log,
            "linked": compiled.linked,
        }
        if not args.json:
            if compiled.skipped:
                print(style.warn(f"编译：{target.isoformat()} 没有变化，跳过"))
            elif not compiled.pages:
                print(style.dim(f"编译：没有需要沉淀的页面（{compiled.log or '空'}）"))
            else:
                print(style.ok(f"编译：{len(compiled.pages)} 页"))
                for path in compiled.pages:
                    print(style.info(f"      {path}"))
                if compiled.linked:
                    print(style.dim(f"      相关页面：{len(compiled.linked)} 页已刷新"))

    _cli_auto_reconcile(target)
    if args.json:
        merged_secret_report = secrets_guard.merge_reports(*secret_reports)
        payload.update(_secret_json_fields(merged_secret_report))
        print(json.dumps(payload, ensure_ascii=False, indent=2))


def cmd_migrate(args: argparse.Namespace) -> None:
    """把旧版扁平笔记搬进日期文件夹。"""
    moves = migrate_flat_notes(dry_run=args.dry_run)
    if not moves:
        print(style.dim("没有需要迁移的笔记：Daily/ 已经是按日期分文件夹的布局。"))
        return

    for move in moves:
        if move.done:
            prefix = "会移动" if args.dry_run else "已移动"
            print(style.info(f"{prefix}：{move.src.name} → {move.dst.parent.name}/{move.dst.name}"))
        else:
            print(style.warn(f"跳过：{move.src.name}（{move.reason}）"))

    moved = sum(1 for move in moves if move.done)
    skipped = len(moves) - moved
    if args.dry_run:
        print(style.warn(f"\n预览：{moved} 篇会移动，{skipped} 篇跳过。去掉 --dry-run 才真的动。"))
    else:
        tail = f"，{skipped} 篇跳过" if skipped else ""
        print(style.ok(f"\n完成：{moved} 篇已移动{tail}。"))


def cmd_init(args: argparse.Namespace) -> None:
    """建标准知识库（可选把旧布局搬进来）。"""
    from chatsift import kb

    home = Path(args.home).expanduser() if args.home else None
    kb_dir = Path(args.kb).expanduser() if args.kb else None
    try:
        result = kb.init(
            home=home,
            kb=kb_dir,
            migrate_old=args.migrate,
            dry_run=args.dry_run,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    plan = result.plan
    prefix = "将创建" if args.dry_run else "已创建"
    where = f"（项目地址：{plan.home}）" if plan.home else ""
    print(style.info(f"知识库：{plan.root}{where}"))

    folders = len(result.created_dirs)
    files = len(result.created_files)
    if folders:
        print(style.dim(f"{prefix} {folders} 个目录：raw/ wiki/ outputs/ scripts/"))
    if files:
        print(style.dim(f"{prefix} {files} 个文件：README / AGENTS.md / CLAUDE.md / 模板 / 脚本"))
    kept = len(result.kept_files)
    if kept:
        print(style.dim(f"保留已有文件 {kept} 个（不覆盖）"))

    for move in result.moves:
        if move.done:
            verb = "将移动" if args.dry_run else "已移动"
            print(style.info(f"{verb}：{move.src} → {move.dst}"))
        else:
            print(style.warn(f"跳过：{move.src}（{move.reason}）"))
    if result.backup is not None:
        print(style.dim(f"回滚备份：{result.backup}"))
    if result.config_file is not None:
        print(style.ok(f"已写入配置：{result.config_file}"))
    if result.generated:
        print(style.ok(f"已生成：{'、'.join(path.name for path in result.generated)}"))

    if args.dry_run:
        print(style.warn("\n预览：去掉 --dry-run 才会真的建目录、写配置、搬文件。"))
        return

    print(style.dim("\n下一步："))
    print(style.dim(f"  open \"{plan.root}\"        # 用 Obsidian 打开这个库"))
    print(style.dim("  sift doctor              # 体检，确认路径与 MCP"))
    print(style.dim("  sift mcp install         # 让 agent 读到新知识库（路径是快照，必须重跑）"))


def _setup_target_home(args: argparse.Namespace) -> Path | None:
    """一键配置要建库用哪个目录；已有配置返回 None（沿用，不重建）。"""
    if args.home:
        return Path(args.home).expanduser()

    if home_path() is not None:
        return None
    try:
        vault_path()  # 兼容模式：旧库已配置，只补 hook / skill
        return None
    except SystemExit:
        pass

    default = quickstart.default_home()
    if args.yes or not sys.stdin.isatty():
        if args.yes:
            return default
        raise SystemExit(
            f"还没配置知识库：给 --home <目录>，或加 --yes 用默认 {default}"
        )

    print(style.info("还没有知识库，先建一个。"))
    raw = input(f"项目地址（知识库建在 <项目地址>/chatsift-knowledge）[{default}]：")
    raw = raw.strip()
    return Path(raw).expanduser() if raw else default


def _setup_agents(args: argparse.Namespace) -> str | None:
    """命令行里点名的 agent；一个都没点名时返回 None（交给自动检测）。"""
    flagged = {key for key in quickstart.AGENT_KEYS if getattr(args, key, False)}
    picked = set(quickstart.parse_agents(args.agents)) | flagged
    return ",".join(key for key in quickstart.AGENT_KEYS if key in picked) or None


def cmd_setup(args: argparse.Namespace) -> None:
    """一键配置：建库 + 装 hook + 装 skill + 体检。"""
    home = _setup_target_home(args)
    try:
        report = quickstart.run(
            home,
            migrate=args.migrate,
            agents=_setup_agents(args),
            hooks=not args.no_hooks,
            skills_enabled=not args.no_skills,
            mcp=args.with_mcp,
            dry_run=args.dry_run,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    print(style.title("ChatSift 一键配置"))
    if report.home is not None:
        print(style.dim(f"项目地址：{report.home}"))
    if report.kb_root is not None:
        print(style.dim(f"知识库：{report.kb_root}"))
    print()

    for tone, text in quickstart.summary(report):
        print(getattr(style, tone)(text))

    if args.dry_run:
        print(style.warn("\n预览：去掉 --dry-run 才会真的写配置、装 hook / skill。"))
        return

    checks = status.collect()
    bad = [check for check in checks if check.level != status.OK]
    print()
    print(style.info(f"体检：{len(checks) - len(bad)}/{len(checks)} 项通过"))
    for check in bad:
        detail = f"：{check.detail}" if check.detail else ""
        print(style.warn(f"  {check.icon} {check.title}{detail}"))

    print(style.dim("\n下一步："))
    for line in quickstart.next_steps(report):
        print(style.dim(f"  {line}"))


def cmd_model_show(args: argparse.Namespace) -> None:
    """显示当前 OpenAI 兼容接口配置。"""
    info = api.current()
    if not any(info.values()):
        print(style.warn("还没配置大模型接口。"))
        print(style.dim(f"配置文件：{user_config_path()}"))
        print(style.dim("配置：sift model set --base-url https://api.openai.com/v1 --api-key sk-..."))
        print(style.dim("或运行 sift → 设置 → 大模型接口（会拉取模型列表供选择）。"))
        return

    print(style.info(f"接口地址：{info['base_url'] or '（未设置）'}"))
    print(style.info(f"API Key：{api.mask_key(info['api_key']) or '（未设置）'}"))
    print(style.info(f"模型：{info['model'] or '（未设置）'}"))
    print(style.dim(f"配置文件：{user_config_path()}"))


def _model_credentials(args: argparse.Namespace) -> tuple[str, str]:
    """取命令行或已保存的地址与 Key；缺了直接报错。"""
    info = api.current()
    base_url = (args.base_url or info["base_url"]).strip()
    api_key = (args.api_key or info["api_key"]).strip()
    if not base_url or not api_key:
        raise SystemExit("先给 --base-url 与 --api-key，或先用 sift model set 保存一份配置")
    return base_url, api_key


def cmd_model_list(args: argparse.Namespace) -> None:
    """拉取并打印接口支持的模型。"""
    base_url, api_key = _model_credentials(args)
    try:
        models = api.list_models(base_url, api_key)
    except api.ApiError as exc:
        raise SystemExit(f"拉取模型列表失败：{exc}") from exc
    for name in models:
        print(name)


def cmd_model_set(args: argparse.Namespace) -> None:
    """保存接口配置；没给 --model 时拉列表让用户选一个。"""
    info = api.current()
    base_url = (args.base_url or info["base_url"]).strip()
    api_key = (args.api_key or info["api_key"]).strip()
    model = (args.model or "").strip()
    if not base_url or not api_key:
        raise SystemExit("地址与 Key 不能为空：给 --base-url 与 --api-key")

    if not model:
        try:
            models = api.list_models(base_url, api_key)
        except api.ApiError as exc:
            raise SystemExit(f"拉取模型列表失败：{exc}\n可直接加 --model <模型名> 保存") from exc
        if not models:
            raise SystemExit("接口没返回模型列表，请用 --model <模型名> 直接指定")
        if not sys.stdin.isatty():
            print("接口返回的模型：")
            for index, name in enumerate(models, start=1):
                print(f"{index}. {name}")
            raise SystemExit("非交互模式不会替你选，请加 --model <模型名> 再保存")

        print("接口返回的模型：")
        for index, name in enumerate(models, start=1):
            print(f"  {index}. {name}")
        raw = input("选择编号，或直接输入模型名（回车取消）：").strip()
        if not raw:
            raise SystemExit("已取消，没有保存")
        if raw.isdigit() and 1 <= int(raw) <= len(models):
            model = models[int(raw) - 1]
        else:
            model = raw

    skip_test = bool(getattr(args, "skip_test", False))
    elapsed: float | None = None
    if not skip_test:
        try:
            elapsed = api.test_connection(base_url, api_key, model)
        except api.ApiError as exc:
            print(style.error(f"连接失败：{exc}"))
            print(
                style.dim(
                    "未保存：原配置保持不变，可检查地址 / Key / 模型名后重试，"
                    "或加 --skip-test 离线保存"
                )
            )
            raise SystemExit(1) from exc

    try:
        config_file = set_api_config(base_url, api_key, model)
    except OSError as exc:
        print(style.error(f"写入配置失败：{exc}"))
        print(style.dim("原配置保持不变，请检查磁盘权限或路径后重试"))
        raise SystemExit(1) from exc
    print(style.ok(f"已写入 {config_file}"))
    print(style.info(f"地址：{api.normalize_base(base_url)}"))
    print(style.info(f"模型：{model}"))
    if skip_test:
        print(style.dim("已跳过连接测试（可稍后运行 sift model test）"))
    else:
        print(style.ok(f"连接成功：{model} 可用（{elapsed or 0.0:.1f} 秒）"))


def cmd_model_test(args: argparse.Namespace) -> None:
    """用已保存（或指定）的配置真调一次对话接口。"""
    base_url, api_key = _model_credentials(args)
    model = (args.model or api.current()["model"]).strip()
    if not model:
        raise SystemExit("还没选模型：先运行 sift model set 保存一个")
    try:
        elapsed = api.test_connection(base_url, api_key, model)
    except api.ApiError as exc:
        raise SystemExit(f"连接失败：{exc}") from exc
    print(style.ok(f"连接成功：{model} 可用（{elapsed:.1f} 秒）"))


def cmd_model_clear(args: argparse.Namespace) -> None:
    """删掉三项接口配置（其他配置保留）。"""
    config_file = clear_api_config()
    print(style.ok(f"已清除大模型接口配置：{config_file}"))


def cmd_usage(args: argparse.Namespace) -> None:
    """查看本地模型用量账本（只读，不调模型、不写盘）。"""
    days = getattr(args, "days", 30)
    operation = getattr(args, "operation", None) or None
    model = getattr(args, "model", None) or None
    limit = getattr(args, "limit", 20)
    entries = usage_log.records(days=days, operation=operation, model=model)
    if args.json:
        summary = usage_log.summarize(entries)
        recent = list(reversed(entries))[: max(int(limit), 0)]
        payload = {
            "days": days,
            "operation": operation,
            "model": model,
            "totals": summary["totals"],
            "by_operation": summary["by_operation"],
            "by_model": summary["by_model"],
            "by_date": summary["by_date"],
            "records": recent,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    print(usage_log.render(entries, days=days))
    if limit and entries:
        print("\n最近调用：")
        for entry in list(reversed(entries))[: int(limit)]:
            total = entry.get("total_tokens")
            token_text = f"{total:,} tokens" if isinstance(total, int) else "用量未知"
            status = entry.get("status") or usage_log.STATUS_OK
            stamp = str(entry.get("timestamp") or "").replace("T", " ")[:19]
            print(
                f"  {stamp} · {entry.get('operation') or 'unknown'} · "
                f"{entry.get('model') or '（未记录）'} · {status} · {token_text}"
            )


def cmd_doctor(args: argparse.Namespace) -> None:
    """打印体检结果；有 fail 时以非零退出码结束，便于脚本判断。"""
    checks = status.collect()
    if getattr(args, "json", False):
        print(
            json.dumps(
                {
                    "status": _doctor_status(checks),
                    "summary": _doctor_summary(checks),
                    "checks": [
                        {
                            "level": check.level,
                            "title": check.title,
                            "detail": check.detail,
                        }
                        for check in checks
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        if any(check.level == status.FAIL for check in checks):
            raise SystemExit(1)
        return
    for check in checks:
        if check.level == status.OK:
            head = style.ok(f"{check.icon} {check.title}")
        elif check.level == status.FAIL:
            head = style.error(f"{check.icon} {check.title}")
        else:
            head = style.warn(f"{check.icon} {check.title}")
        print(head)
        if check.detail:
            print(style.dim(f"   {check.detail}"))
    if any(check.level != status.OK for check in checks):
        print(style.dim("\n一次修完（建库 / hook / skill / MCP）：sift setup"))
        print(
            style.dim(
                "只修某类：sift setup-hooks / sift setup-skills / sift mcp install"
            )
        )
    if any(check.level == status.FAIL for check in checks):
        raise SystemExit(1)


def cmd_ui(args: argparse.Namespace) -> None:
    """进入交互式界面。"""
    from chatsift.tui import run

    raise SystemExit(run())


def cmd_mcp_serve(args: argparse.Namespace) -> None:
    """启动 MCP 服务。

    stdio 模式下 stdout 就是协议流，任何提示都不能打印；HTTP 模式才显示监听地址。
    HTTP 可选 Bearer Token 鉴权：``--token`` 优先，其次环境变量 ``SIFT_MCP_TOKEN``。
    """
    from chatsift import mcp_server

    transport = "http" if args.transport in ("http", "streamable-http") else "stdio"
    token = (getattr(args, "token", None) or os.getenv("SIFT_MCP_TOKEN", "")).strip()
    if transport == "http":
        host = args.host
        if host not in ("127.0.0.1", "localhost", "::1"):
            if token:
                print(
                    style.warn(
                        f"⚠️ MCP 服务将监听 {host}：只读，已启用 Bearer Token 鉴权"
                    ),
                    file=sys.stderr,
                )
            else:
                print(
                    style.warn(
                        f"⚠️ MCP 服务将监听 {host}：只读但无鉴权，请只在可信网络使用"
                    ),
                    file=sys.stderr,
                )
        if token:
            print(
                style.dim("HTTP 鉴权：Bearer Token 已启用（请求需带 Authorization 头）"),
                file=sys.stderr,
            )
        print(
            style.dim(f"Streamable HTTP → http://{host}:{args.port}{args.path}"),
            file=sys.stderr,
        )
    try:
        mcp_server.serve(
            transport=transport,
            host=args.host,
            port=args.port,
            path=args.path,
            token=(token or None) if transport == "http" else None,
        )
    except KeyboardInterrupt:
        pass


def cmd_mcp_defaults(args: argparse.Namespace) -> None:
    """查看或保存 MCP sift_search 的默认 scope / limit（写前备份）。"""
    from chatsift import config

    if args.clear and (args.scope is not None or args.limit is not None):
        print(
            style.error("--clear 不能与 --scope / --limit 同时使用"),
            file=sys.stderr,
        )
        raise SystemExit(2)
    try:
        if args.clear:
            path = config.set_mcp_search_defaults(clear=True)
            print(
                style.ok(
                    "已清除 MCP 搜索默认值（回退 scope=all、limit=8）："
                    f"{path}"
                )
            )
            return
        if args.scope is None and args.limit is None:
            scope = config.mcp_search_default_scope()
            limit = config.mcp_search_default_limit()
            origins = config.mcp_search_defaults_origin()
            print(
                f"MCP 搜索默认：scope={scope}（来源：{origins[config.MCP_SEARCH_SCOPE_ENV]}）"
                f"、limit={limit}（来源：{origins[config.MCP_SEARCH_LIMIT_ENV]}）"
            )
            print(style.dim(f"配置文件：{config.user_config_path()}"))
            return
        path = config.set_mcp_search_defaults(scope=args.scope, limit=args.limit)
    except (ValueError, OSError) as exc:
        print(style.error(f"保存 MCP 搜索默认值失败：{exc}"), file=sys.stderr)
        raise SystemExit(2) from exc
    print(
        style.ok(
            f"已保存 MCP 搜索默认值：scope={config.mcp_search_default_scope()}、"
            f"limit={config.mcp_search_default_limit()}（{path}）"
        )
    )


def cmd_mcp_print(args: argparse.Namespace) -> None:
    """打印各 agent 的 MCP 配置片段，不写盘。"""
    from chatsift import mcp_install

    agents = tuple(args.agents) if args.agents else mcp_install.AGENTS
    print(mcp_install.render_all(transport=args.transport, url=args.url, agents=agents))


def cmd_mcp_install(args: argparse.Namespace) -> None:
    """把 chatsift-wiki 合并进各 agent 的 MCP 配置，写前备份。"""
    from chatsift import mcp_install

    agents = tuple(args.agents) if args.agents else mcp_install.AGENTS
    plans = mcp_install.install(
        agents,
        transport=args.transport,
        url=args.url,
        remove=args.remove,
        dry_run=args.dry_run,
    )
    for plan in plans:
        label = mcp_install.AGENT_LABELS[plan.agent]
        if not plan.changed:
            print(style.dim(f"· {label} 无需改动：{plan.path}"))
        elif args.dry_run:
            verb = "移除" if args.remove else "写入"
            print(style.warn(f"~ {label} 将{verb}：{plan.path}"))
        else:
            verb = "已移除" if args.remove else "已写入"
            print(style.ok(f"✓ {label} {verb}：{plan.path}"))
    if args.dry_run:
        print(style.dim("dry-run：未写盘"))
    elif args.transport == "http" and not args.remove:
        print(
            style.dim(
                "HTTP 模式不会自动拉起服务，请另起：sift mcp serve --transport http"
            )
        )


def cmd_mcp_status(args: argparse.Namespace) -> None:
    """只读查看各 agent 的 chatsift-wiki MCP 路径快照是否与当前库一致。"""
    import json

    from chatsift import mcp_install

    agents = tuple(args.agents) if args.agents else mcp_install.AGENTS
    result = mcp_install.path_status(agents=agents)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(mcp_install.render_status(result))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sift",
        description="ChatSift · 筛知：把每天和 AI 的对话沉淀成 Obsidian 笔记",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {package_version()}",
        help="打印版本号并退出",
    )
    subparsers = parser.add_subparsers(dest="command", required=False)

    p_prompt = subparsers.add_parser("prompt", help="渲染某一天的总结提示词（供粘贴给 agent）")
    p_prompt.add_argument("--source", required=True, help="来源名，如 codex / claude / opencode / gemini / antigravity")
    p_prompt.add_argument(
        "--date",
        type=valid_date,
        default=today_shanghai(),
        help="日期 YYYY-MM-DD，默认今天（Asia/Shanghai）",
    )
    p_prompt.add_argument(
        "--skill",
        default=DEFAULT_SKILL,
        help=f"使用哪个 skill 渲染，默认 {DEFAULT_SKILL}",
    )
    p_prompt.set_defaults(func=cmd_prompt)

    p_search = subparsers.add_parser(
        "search", help="只读搜索 Wiki 与每日笔记（概念页 / 来源页 / 会话 / 待办）"
    )
    p_search.add_argument("query", help="搜索关键词")
    p_search.add_argument(
        "--scope",
        choices=list(search_mod.SCOPES),
        default="all",
        help="搜索范围：wiki / daily / all，默认 all",
    )
    p_search.add_argument(
        "--limit",
        type=int,
        default=search_mod.DEFAULT_LIMIT,
        help=f"返回条数上限，夹到 1–{search_mod.MAX_LIMIT}，默认 {search_mod.DEFAULT_LIMIT}",
    )
    p_search.add_argument(
        "--project",
        action="append",
        type=_project_value,
        default=None,
        metavar="NAME",
        help="只返回包含该项目名的命中（大小写不敏感精确匹配）；可重复指定多个项目（OR）",
    )
    p_search.add_argument(
        "--exclude-project",
        dest="exclude_project",
        action="append",
        type=_project_value,
        default=None,
        metavar="NAME",
        help="排除包含该项目名的命中；可重复指定多个项目",
    )
    p_search.add_argument(
        "--from",
        dest="date_from",
        type=_search_date_value,
        default=None,
        metavar="YYYY-MM-DD",
        help="起始日期（含），YYYY-MM-DD；每日笔记取 day，Wiki 取 updated",
    )
    p_search.add_argument(
        "--to",
        dest="date_to",
        type=_search_date_value,
        default=None,
        metavar="YYYY-MM-DD",
        help="结束日期（含），YYYY-MM-DD；起始不能晚于结束",
    )
    p_search.add_argument(
        "--source",
        action="append",
        type=_search_source_value,
        default=None,
        metavar="NAME",
        help=(
            "只返回该来源的每日会话（大小写不敏感精确匹配；可重复指定多个来源 OR；"
            "Wiki / 日汇总 / 待办无来源信息不命中）"
        ),
    )
    p_search.add_argument(
        "--exclude-source",
        dest="exclude_source",
        action="append",
        type=_search_source_value,
        default=None,
        metavar="NAME",
        help="排除该来源的每日会话（大小写不敏感；可重复指定多个；不影响无来源文档）",
    )
    p_search.add_argument(
        "--kind",
        action="append",
        choices=list(search_mod.SEARCH_KINDS),
        default=None,
        metavar="KIND",
        help=(
            "只返回该类型的命中（可重复指定多个类型 OR）："
            + " / ".join(search_mod.SEARCH_KINDS)
        ),
    )
    p_search.add_argument(
        "--exclude-kind",
        dest="exclude_kind",
        action="append",
        choices=list(search_mod.SEARCH_KINDS),
        default=None,
        metavar="KIND",
        help="排除该类型的命中（可重复指定多个）",
    )
    p_search.add_argument(
        "--facets",
        action="store_true",
        help="文本输出附加筛选后候选的分面计数（类型 / 来源）；JSON 契约保持不变",
    )
    p_search.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_search.set_defaults(func=cmd_search)

    p_todo = subparsers.add_parser(
        "todo", help="跨天未完成待办：列表 / 配置 / 置顶 / 重建（只读或本地，不调模型）"
    )
    p_todo.set_defaults(
        func=cmd_todo_list,
        json=False,
        days=None,
        priority=None,
        high_only=None,
        group_by=None,
        dedupe=None,
        today=None,
        show_all=False,
        auto_done=False,
        expired=False,
        needs_confirm=False,
    )
    todo_sub = p_todo.add_subparsers(dest="todo_command")

    p_todo_list = todo_sub.add_parser("list", help="列出窗口内未完成待办（默认）")
    p_todo_list.add_argument("--days", type=_positive_int, default=None, help="窗口天数，默认读配置（14）")
    p_todo_list.add_argument("--priority", default=None, help="只看指定优先级，如 高 / 中 / 低")
    p_todo_list.add_argument(
        "--high-only",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="只显示高优先级",
    )
    p_todo_list.add_argument("--group-by", choices=list(kb.TODO_GROUPINGS), default=None, help="分组：day / week / month / source / project")
    p_todo_list.add_argument(
        "--dedupe",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="跨天去重（保留最新一天）",
    )
    p_todo_list.add_argument("--today", type=valid_date, default=None, help="基准日期 YYYY-MM-DD，默认今天")
    status_group = p_todo_list.add_mutually_exclusive_group()
    status_group.add_argument("--all", dest="show_all", action="store_true", help="显示全部状态的账本条目（仅账本模式）")
    status_group.add_argument("--auto-done", action="store_true", help="只看 LLM 自动完成的条目（仅账本模式）")
    status_group.add_argument("--expired", action="store_true", help="只看已过期归档的条目（仅账本模式）")
    status_group.add_argument("--needs-confirm", action="store_true", help="只看待确认的条目（仅账本模式）")
    p_todo_list.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_list.set_defaults(func=cmd_todo_list)

    p_todo_config = todo_sub.add_parser("config", help="查看或更新待办配置（不传修改项即只读显示）")
    p_todo_config.add_argument("--days", type=_positive_int, default=None, help="主窗口天数（写入 frontmatter 的 window_days）")
    p_todo_config.add_argument("--windows", default=None, help="多窗口天数，逗号分隔，如 7,14,30；生成 TODO-<N>.md")
    p_todo_config.add_argument("--priority", default=None, help="优先级过滤；clear 清空")
    p_todo_config.add_argument(
        "--high-only",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="只显示高优先级",
    )
    p_todo_config.add_argument("--group-by", choices=list(kb.TODO_GROUPINGS), default=None, help="分组方式")
    p_todo_config.add_argument(
        "--dedupe",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="跨天去重",
    )
    p_todo_config.add_argument("--title", default=None, help="生成页自定义标题")
    p_todo_config.add_argument(
        "--review",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="同时生成 wiki/REVIEW.md（待办与问题联合总览）",
    )
    p_todo_config.add_argument(
        "--remind",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="客户端每日弹一次未完成待办桌面提醒（只报数量）",
    )
    p_todo_config.add_argument("--pin", default=None, help="置顶一条待办（按文本匹配）")
    p_todo_config.add_argument("--unpin", default=None, help="取消置顶一条待办")
    p_todo_config.add_argument("--due-grace-days", type=_non_negative_int, default=None, help="截止日后的过期宽限天数（默认 1）")
    p_todo_config.add_argument("--archive-retention-days", type=_non_negative_int, default=None, help="终态条目归档保留天数（默认 30）")
    p_todo_config.add_argument(
        "--auto-extend-on-mention",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="后续日期再次提及时自动滑动续期",
    )
    p_todo_config.add_argument(
        "--sync-markdown-checkbox",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="账本完成时回写原 Markdown 的 - [x]（写前备份）",
    )
    p_todo_config.add_argument(
        "--auto-reconcile",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="是否允许每日 LLM 自动对账",
    )
    p_todo_config.add_argument("--max-llm-calls-per-day", type=_non_negative_int, default=None, help="每日自动对账 LLM 调用硬上限（默认 3）")
    p_todo_config.add_argument("--min-interval-minutes", type=_non_negative_int, default=None, help="两次自动对账最小间隔分钟（默认 180）")
    p_todo_config.add_argument("--auto-complete-threshold", type=_threshold, default=None, help="高置信度自动完成阈值（默认 0.85）")
    p_todo_config.add_argument("--confirm-threshold", type=_threshold, default=None, help="进入待确认的置信度下限（默认 0.55）")
    p_todo_config.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_config.set_defaults(func=cmd_todo_config)

    p_todo_pin = todo_sub.add_parser("pin", help="置顶一条待办（按文本匹配）")
    p_todo_pin.add_argument("text", help="待办事项文本")
    p_todo_pin.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_pin.set_defaults(func=cmd_todo_pin, action="pin")

    p_todo_unpin = todo_sub.add_parser("unpin", help="取消置顶一条待办")
    p_todo_unpin.add_argument("text", help="待办事项文本")
    p_todo_unpin.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_unpin.set_defaults(func=cmd_todo_pin, action="unpin")

    p_todo_build = todo_sub.add_parser("build", help="立即重建 wiki/TODO.md（及多窗口页 / REVIEW.md）")
    p_todo_build.add_argument("--today", type=valid_date, default=None, help="基准日期 YYYY-MM-DD，默认今天")
    p_todo_build.add_argument("--review", action="store_true", help="本次一并生成 REVIEW.md（不写入配置）")
    p_todo_build.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_build.set_defaults(func=cmd_todo_build)

    p_todo_complete = todo_sub.add_parser(
        "complete",
        help="勾选一条待办为完成：sift todo complete <id|text>（兼容旧 <YYYY-MM-DD> <文本>）",
    )
    p_todo_complete.add_argument(
        "targets",
        nargs="+",
        metavar="ID_OR_TEXT",
        help="账本待办 ID 或文本；兼容旧格式：先传日期 YYYY-MM-DD 再传待办文本",
    )
    p_todo_complete.add_argument("--dry-run", action="store_true", help="只预览，不写盘")
    p_todo_complete.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_complete.set_defaults(func=cmd_todo_complete)

    p_todo_reopen = todo_sub.add_parser("reopen", help="撤回 / 驳回一条待办并回到 open（防误判加锁）")
    p_todo_reopen.add_argument("targets", nargs="+", metavar="ID_OR_TEXT", help="待办 ID 或文本")
    p_todo_reopen.add_argument("--note", default="", help="写入历史的备注")
    p_todo_reopen.add_argument("--today", type=valid_date, default=None, help="基准日期 YYYY-MM-DD，默认今天")
    p_todo_reopen.add_argument("--dry-run", action="store_true", help="只预览，不写盘")
    p_todo_reopen.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_reopen.set_defaults(func=cmd_todo_reopen)

    p_todo_snooze = todo_sub.add_parser("snooze", help="延期一条待办 N 天并回到 open（默认 +7 天）")
    p_todo_snooze.add_argument("targets", nargs="+", metavar="ID_OR_TEXT", help="待办 ID 或文本")
    p_todo_snooze.add_argument("--days", type=_positive_int, default=7, help="延期天数，默认 7")
    p_todo_snooze.add_argument("--today", type=valid_date, default=None, help="基准日期 YYYY-MM-DD，默认今天")
    p_todo_snooze.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_snooze.set_defaults(func=cmd_todo_snooze)

    p_todo_history = todo_sub.add_parser("history", help="查看一条待办的版本历史")
    p_todo_history.add_argument("targets", nargs="+", metavar="ID_OR_TEXT", help="待办 ID 或文本")
    p_todo_history.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_history.set_defaults(func=cmd_todo_history)

    p_todo_migrate = todo_sub.add_parser("migrate", help="把旧 raw/todo Markdown 未完成待办幂等迁移到账本")
    p_todo_migrate.add_argument("--dry-run", action="store_true", help="只预览，不写盘")
    p_todo_migrate.add_argument("--today", type=valid_date, default=None, help="基准日期 YYYY-MM-DD，默认今天")
    p_todo_migrate.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_migrate.set_defaults(func=cmd_todo_migrate)

    p_todo_reconcile = todo_sub.add_parser(
        "reconcile",
        help="自动对账：本地 L1 合并 + TTL，再按变更闸门 / 日内预算调一次模型",
    )
    p_todo_reconcile.add_argument("--force", action="store_true", help="突破变更闸门、间隔与日内预算限制")
    p_todo_reconcile.add_argument("--dry-run", action="store_true", help="只预览，不写盘")
    p_todo_reconcile.add_argument("--today", type=valid_date, default=None, help="基准日期 YYYY-MM-DD，默认今天")
    p_todo_reconcile.add_argument("--json", action="store_true", help="输出单个 JSON 对象")
    p_todo_reconcile.set_defaults(func=cmd_todo_reconcile)

    p_gaps = subparsers.add_parser(
        "gaps", help="检索缺口试点记录（实验性；本地、默认关闭，仅 sift search 采集）"
    )
    gaps_sub = p_gaps.add_subparsers(dest="gaps_command", required=True)
    p_gaps_enable = gaps_sub.add_parser(
        "enable", help="显式开启本地检索缺口记录（仅写开关配置）"
    )
    p_gaps_enable.set_defaults(func=cmd_gaps_enable)
    p_gaps_disable = gaps_sub.add_parser(
        "disable", help="关闭记录（保留本地数据）"
    )
    p_gaps_disable.set_defaults(func=cmd_gaps_disable)
    p_gaps_status = gaps_sub.add_parser(
        "status", help="只读查看开关状态与匿名计数（不输出主题）"
    )
    p_gaps_status.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_gaps_status.set_defaults(func=cmd_gaps_status)
    p_gaps_report = gaps_sub.add_parser(
        "report", help="离线聚合本地事件，列出重复缺口候选（只读）"
    )
    p_gaps_report.add_argument(
        "--min-count",
        type=_positive_int,
        default=gap_pilot.DEFAULT_REPORT_MIN_COUNT,
        help="候选最少出现次数（≥1），默认 2",
    )
    p_gaps_report.add_argument(
        "--limit",
        type=int,
        default=gap_pilot.DEFAULT_REPORT_LIMIT,
        help=f"最多列出条数，夹到 1–{gap_pilot.MAX_REPORT_LIMIT}，默认 {gap_pilot.DEFAULT_REPORT_LIMIT}",
    )
    p_gaps_report.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_gaps_report.set_defaults(func=cmd_gaps_report)
    p_gaps_clear = gaps_sub.add_parser(
        "clear", help="删除本地全部试点数据（保留开关配置与 raw/notes 线索）"
    )
    p_gaps_clear.set_defaults(func=cmd_gaps_clear)
    p_gaps_confirm = gaps_sub.add_parser(
        "confirm", help="确认本地候选主题，追加线索到标准知识库 raw/notes/"
    )
    p_gaps_confirm.add_argument("topic", help="已记录的候选主题（规范化后精确匹配）")
    p_gaps_confirm.set_defaults(func=cmd_gaps_confirm)

    p_projects = subparsers.add_parser(
        "projects", help="查看 / 治理项目元数据：词典、别名、时间线、回填与规范化"
    )
    p_projects.set_defaults(func=cmd_projects_list, json=False)
    projects_sub = p_projects.add_subparsers(dest="projects_command", required=False)

    p_projects_list = projects_sub.add_parser("list", help="列出全部项目词典（按出现次数）")
    p_projects_list.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_projects_list.set_defaults(func=cmd_projects_list)

    p_projects_timeline = projects_sub.add_parser(
        "timeline", help="查看某项目跨日期的 Wiki / 每日笔记时间线"
    )
    p_projects_timeline.add_argument("project", type=_project_value, help="项目名")
    p_projects_timeline.add_argument(
        "--limit", type=int, default=None, help="最多显示条数，默认全部"
    )
    p_projects_timeline.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_projects_timeline.set_defaults(func=cmd_projects_timeline)

    p_projects_rename = projects_sub.add_parser(
        "rename", help="把现有文件里的旧项目名重命名为新名并记录别名"
    )
    p_projects_rename.add_argument("old", type=_project_value, help="旧项目名")
    p_projects_rename.add_argument("new", type=_project_value, help="新项目名")
    p_projects_rename.add_argument("--dry-run", action="store_true", help="只预览，不写盘")
    p_projects_rename.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_projects_rename.set_defaults(func=cmd_projects_rename)

    p_projects_backfill = projects_sub.add_parser(
        "backfill", help="按来源汇总 / 来源笔记批量回填旧页面项目"
    )
    p_projects_backfill.add_argument(
        "--scope",
        choices=["wiki", "daily", "all"],
        default="all",
        help="回填范围：wiki / daily / all，默认 all",
    )
    p_projects_backfill.add_argument("--dry-run", action="store_true", help="只预览，不写盘")
    p_projects_backfill.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_projects_backfill.set_defaults(func=cmd_projects_backfill)

    p_projects_normalize = projects_sub.add_parser(
        "normalize", help="把来源笔记的项目名规范化重写为块列表"
    )
    p_projects_normalize.add_argument("--dry-run", action="store_true", help="只预览，不写盘")
    p_projects_normalize.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_projects_normalize.set_defaults(func=cmd_projects_normalize)

    p_projects_alias = projects_sub.add_parser("alias", help="维护项目别名（add / remove / list）")
    alias_sub = p_projects_alias.add_subparsers(dest="action", required=True)
    p_alias_add = alias_sub.add_parser("add", help="记录别名 → 正式项目名")
    p_alias_add.add_argument("alias", type=_project_value)
    p_alias_add.add_argument("canonical", type=_project_value)
    p_alias_add.add_argument("--json", action="store_true")
    p_alias_add.set_defaults(func=cmd_projects_alias)
    p_alias_remove = alias_sub.add_parser("remove", help="移除项目别名")
    p_alias_remove.add_argument("alias", type=_project_value)
    p_alias_remove.add_argument("--json", action="store_true")
    p_alias_remove.set_defaults(func=cmd_projects_alias)
    p_alias_list = alias_sub.add_parser("list", help="列出项目别名")
    p_alias_list.add_argument("--json", action="store_true")
    p_alias_list.set_defaults(func=cmd_projects_alias)

    p_sum = subparsers.add_parser("summarize", help="立即总结：调 agent 跑完当天对话并写入笔记")
    p_sum.add_argument(
        "--source",
        default="claude",
        help="用哪个 agent 总结（claude / codex / opencode / gemini / antigravity），默认 claude",
    )
    p_sum.add_argument(
        "--date",
        type=valid_date,
        default=today_shanghai(),
        help="日期 YYYY-MM-DD，默认今天（Asia/Shanghai）",
    )
    p_sum.add_argument("--model", help="覆盖模型，如 sonnet / gpt-5.6-sol；缺省用 agent 默认")
    p_sum.add_argument("--timeout", type=float, default=summarize.DEFAULT_TIMEOUT, help="超时秒数，默认 900")
    p_sum.add_argument("--no-write", action="store_true", help="只跑一遍，不写笔记（调试用）")
    p_sum.add_argument(
        "--force",
        action="store_true",
        help="跳过生成期间的笔记冲突检查，强制覆盖（覆盖前仍会备份旧笔记）",
    )
    _add_secret_arguments(p_sum)
    p_sum.set_defaults(func=cmd_summarize)

    p_digest = subparsers.add_parser(
        "digest", help="把当天多个 agent 的总结合并成 DailySiftWiki / DailySiftTODO"
    )
    p_digest.add_argument(
        "--date",
        type=valid_date,
        default=today_shanghai(),
        help="日期 YYYY-MM-DD，默认今天（Asia/Shanghai）",
    )
    p_digest.add_argument("--force", action="store_true", help="输入没变也强制重跑")
    p_digest.add_argument("--dry-run", action="store_true", help="只打印提示词，不调模型、不写盘")
    p_digest.add_argument("--model", help="覆盖模型；缺省用 sift model 保存的模型")
    p_digest.add_argument(
        "--timeout", type=float, default=api.DEFAULT_CHAT_TIMEOUT, help="超时秒数（流式请求下指多久没收到新数据），默认 300"
    )
    p_digest.add_argument("--json", action="store_true", help="输出 JSON 结果")
    _add_secret_arguments(p_digest)
    p_digest.set_defaults(func=cmd_digest)

    p_compile = subparsers.add_parser(
        "compile", help="把 DailySiftWiki 编译成按概念组织的 SiftWiki 页面"
    )
    p_compile.add_argument(
        "--date",
        type=valid_date,
        default=today_shanghai(),
        help="日期 YYYY-MM-DD，默认今天（Asia/Shanghai）",
    )
    p_compile.add_argument("--force", action="store_true", help="输入没变也强制重跑")
    p_compile.add_argument("--dry-run", action="store_true", help="只打印提示词，不调模型、不写盘")
    p_compile.add_argument("--model", help="覆盖模型；缺省用 sift model 保存的模型")
    p_compile.add_argument(
        "--timeout", type=float, default=api.DEFAULT_CHAT_TIMEOUT, help="超时秒数（流式请求下指多久没收到新数据），默认 300"
    )
    p_compile.add_argument("--json", action="store_true", help="输出 JSON 结果")
    _add_secret_arguments(p_compile)
    p_compile.set_defaults(func=cmd_compile)

    p_ingest = subparsers.add_parser(
        "ingest", help="把 raw/ 里的 Markdown 原文摄入成 wiki 页面"
    )
    p_ingest.add_argument(
        "paths", nargs="*", help="只摄入指定文件 / 目录（必须在 raw/ 下）"
    )
    p_ingest.add_argument("--force", action="store_true", help="内容没变也强制重跑")
    p_ingest.add_argument("--dry-run", action="store_true", help="只列计划，不调模型、不写盘")
    p_ingest.add_argument("--model", help="覆盖模型；缺省用 sift model 保存的模型")
    p_ingest.add_argument(
        "--timeout", type=float, default=api.DEFAULT_CHAT_TIMEOUT, help="超时秒数（流式请求下指多久没收到新数据），默认 300"
    )
    p_ingest.add_argument(
        "--detect-encoding",
        action="store_true",
        help="非 UTF-8 原文尝试按 BOM / UTF-8 / GB18030 / Latin-1 解码（会改变原文语义，默认严格 UTF-8）",
    )
    p_ingest.add_argument(
        "--read-workers",
        type=int,
        default=wiki_ingest.MAX_READ_WORKERS,
        help=f"并行读取原文的线程数，默认 {wiki_ingest.MAX_READ_WORKERS}",
    )
    p_ingest.add_argument(
        "--progress",
        action="store_true",
        help="把读取阶段逐篇进度事件输出到 stderr",
    )
    p_ingest.add_argument("--json", action="store_true", help="输出 JSON 结果")
    _add_secret_arguments(p_ingest)
    p_ingest.set_defaults(func=cmd_ingest)

    p_pipeline = subparsers.add_parser("pipeline", help="一条龙：先汇总多来源，再编译成概念页")
    p_pipeline.add_argument(
        "--date",
        type=valid_date,
        default=today_shanghai(),
        help="日期 YYYY-MM-DD，默认今天（Asia/Shanghai）",
    )
    p_pipeline.add_argument("--force", action="store_true", help="输入没变也强制重跑")
    p_pipeline.add_argument("--skip-digest", action="store_true", help="只编译，不重新汇总")
    p_pipeline.add_argument("--skip-compile", action="store_true", help="只汇总，不编译")
    p_pipeline.add_argument("--model", help="覆盖模型；缺省用 sift model 保存的模型")
    p_pipeline.add_argument(
        "--timeout", type=float, default=api.DEFAULT_CHAT_TIMEOUT, help="超时秒数（流式请求下指多久没收到新数据），默认 300"
    )
    p_pipeline.add_argument("--json", action="store_true", help="输出 JSON 结果")
    _add_secret_arguments(p_pipeline)
    p_pipeline.set_defaults(func=cmd_pipeline)

    p_wiki = subparsers.add_parser("wiki", help="维护 / 可视化 SiftWiki")
    p_wiki.set_defaults(func=cmd_wiki_link, dry_run=False, remove=False, json=False)
    wiki_sub = p_wiki.add_subparsers(dest="action")
    p_wiki_link = wiki_sub.add_parser(
        "link", help="按共享标签 / 双链 / 同来源自动补「相关页面」（写前备份）"
    )
    p_wiki_link.add_argument("--dry-run", action="store_true", help="只报告将改哪些页，不写盘")
    p_wiki_link.add_argument("--remove", action="store_true", help="移除自动写入的关系块")
    p_wiki_link.add_argument("--json", action="store_true", help="输出 JSON 结果")
    p_wiki_link.set_defaults(func=cmd_wiki_link)

    p_wiki_serve = wiki_sub.add_parser("serve", help="启动交互式图谱（本地网页，只读）")
    p_wiki_serve.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1")
    p_wiki_serve.add_argument(
        "--port",
        type=int,
        default=None,
        help="监听端口，默认读 SIFT_WEB_PORT（8766），被占用自动后移",
    )
    p_wiki_serve.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    p_wiki_serve.set_defaults(func=cmd_wiki_serve)

    p_wiki_map = wiki_sub.add_parser("map", help="生成 map.md：Mermaid 结构图 + 按标签 + 孤岛")
    p_wiki_map.add_argument("--output", help="写到指定路径，默认 SiftWiki/map.md")
    p_wiki_map.add_argument("--dry-run", action="store_true", help="只打印内容，不写盘")
    p_wiki_map.set_defaults(func=cmd_wiki_map)

    p_wiki_fix = wiki_sub.add_parser(
        "fix", help="两阶段 AI 修复页面检查问题（--plan 生成计划，--apply 应用）"
    )
    p_wiki_fix.add_argument("--plan", action="store_true", help="只读生成修复计划")
    p_wiki_fix.add_argument(
        "--apply", nargs="?", const="latest", default=None, metavar="PLAN_ID",
        help="应用已生成的计划（缺省最新一份）",
    )
    p_wiki_fix.add_argument(
        "--page", action="append", help="只修复指定页面（相对 wiki 的路径，可重复）"
    )
    p_wiki_fix.add_argument("--model", help="临时覆盖模型名")
    p_wiki_fix.add_argument(
        "--timeout", type=float, default=api.DEFAULT_CHAT_TIMEOUT,
        help="模型空闲超时秒数（流式请求下指多久没收到新数据）",
    )
    p_wiki_fix.add_argument(
        "--progress",
        action="store_true",
        help="把逐页进度与模型流式已收字数输出到 stderr",
    )
    p_wiki_fix.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_wiki_fix.set_defaults(func=cmd_wiki_fix)

    p_wiki_dedupe = wiki_sub.add_parser(
        "dedupe", help="两阶段 AI 合并近义重复页（--plan 生成计划，--apply 应用）"
    )
    p_wiki_dedupe.add_argument("--plan", action="store_true", help="只读生成合并计划")
    p_wiki_dedupe.add_argument(
        "--apply", nargs="?", const="latest", default=None, metavar="PLAN_ID",
        help="应用已生成的计划（缺省最新一份）",
    )
    p_wiki_dedupe.add_argument("--left", help="指定左页（相对 wiki 的路径）")
    p_wiki_dedupe.add_argument("--right", help="指定右页（相对 wiki 的路径）")
    p_wiki_dedupe.add_argument("--model", help="临时覆盖模型名")
    p_wiki_dedupe.add_argument(
        "--timeout", type=float, default=api.DEFAULT_CHAT_TIMEOUT,
        help="模型空闲超时秒数（流式请求下指多久没收到新数据）",
    )
    p_wiki_dedupe.add_argument(
        "--progress",
        action="store_true",
        help="把逐页进度与模型流式已收字数输出到 stderr",
    )
    p_wiki_dedupe.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_wiki_dedupe.set_defaults(func=cmd_wiki_dedupe)

    p_wiki_lint = wiki_sub.add_parser(
        "lint", help="静态检查知识库，报告写到 outputs/lint.md"
    )
    p_wiki_lint.add_argument("--output", help="写到指定路径，默认 outputs/lint.md")
    p_wiki_lint.add_argument("--dry-run", action="store_true", help="只打印报告，不写盘")
    p_wiki_lint.add_argument("--json", action="store_true", help="输出 JSON 结果")
    p_wiki_lint.add_argument(
        "--strict", action="store_true", help="有警告也返回非零退出码"
    )
    p_wiki_lint.add_argument(
        "--near-duplicates",
        action="store_true",
        help="实验性：追加标题不同、内容相近的页面候选（最多 5 对）",
    )
    p_wiki_lint.set_defaults(func=cmd_wiki_lint)

    p_skills = subparsers.add_parser("skills", help="查看内置 skill")
    skills_sub = p_skills.add_subparsers(dest="action", required=True)
    p_skills_list = skills_sub.add_parser("list", help="列出内置 skill")
    p_skills_list.set_defaults(func=cmd_skills_list)
    p_skills_show = skills_sub.add_parser("show", help="打印某个 skill 渲染后的完整内容")
    p_skills_show.add_argument("name", help="skill 名称")
    p_skills_show.set_defaults(func=cmd_skills_show)

    p_hook = subparsers.add_parser("hook", help="作为 agent 的 Stop hook：捕获总结并写入 Obsidian")
    p_hook.add_argument(
        "--source",
        help="来源名覆盖；缺省时从总结 frontmatter 的 source 取",
    )
    _add_secret_arguments(p_hook)
    p_hook.set_defaults(func=cmd_hook)

    p_hook_status = subparsers.add_parser(
        "hook-status", help="查看 / 筛选 / 跟踪 / 导出 / 清空 hook 最近触发与跳过原因记录"
    )
    hook_status_group = p_hook_status.add_mutually_exclusive_group()
    hook_status_group.add_argument(
        "--json", action="store_true", help="输出结构化 JSON"
    )
    hook_status_group.add_argument(
        "--clear", action="store_true", help="删除 hook 运行记录文件"
    )
    hook_status_group.add_argument(
        "--follow", action="store_true", help="持续跟踪新追加的记录（Ctrl-C 退出）"
    )
    hook_status_group.add_argument(
        "--export",
        metavar="PATH",
        help="导出脱敏诊断包到文件（- 输出到 stdout）",
    )
    p_hook_status.add_argument(
        "--since",
        metavar="WHEN",
        help="只看该时间之后的记录：30m / 2h / 7d 或 2026-12-29 / ISO 时间",
    )
    p_hook_status.add_argument(
        "--source",
        action="append",
        choices=list(hook_status.SOURCES),
        help="按来源筛选，可重复指定",
    )
    p_hook_status.add_argument(
        "--result",
        action="append",
        choices=list(hook_status.RESULTS),
        help="按结果筛选，可重复指定",
    )
    p_hook_status.add_argument(
        "--audit",
        action="store_true",
        help="关联展示最近有会话但无笔记的日期 / 来源（只读）",
    )
    p_hook_status.set_defaults(func=cmd_hook_status)

    p_setup = subparsers.add_parser(
        "setup-hooks", help="把 sift hook 一键配置到 Claude Code / Codex / OpenCode / Gemini CLI / Antigravity"
    )
    p_setup.add_argument("--claude", action="store_true", help="只配置 Claude Code")
    p_setup.add_argument("--codex", action="store_true", help="只配置 Codex")
    p_setup.add_argument("--opencode", action="store_true", help="只配置 OpenCode")
    p_setup.add_argument("--gemini", action="store_true", help="只配置 Gemini CLI")
    p_setup.add_argument("--antigravity", action="store_true", help="只配置 Antigravity")
    # dest 必须不同于 "command"：那是子命令名，会被这里的默认值 None 覆盖
    p_setup.add_argument(
        "--command",
        dest="hook_command",
        help="自定义 hook 命令；缺省自动解析 sift 路径",
    )
    p_setup.add_argument("--dry-run", action="store_true", help="只打印将做的事，不写盘")
    p_setup.add_argument("--remove", action="store_true", help="移除已配置的 sift hook（反向操作）")
    p_setup.set_defaults(func=cmd_setup_hooks)

    p_setup_skills = subparsers.add_parser(
        "setup-skills",
        help="把 sift-daily-summary 等 skill 安装到 Claude Code / Codex / OpenCode / Gemini CLI / Antigravity",
    )
    p_setup_skills.add_argument("--claude", action="store_true", help="只安装到 Claude Code")
    p_setup_skills.add_argument("--codex", action="store_true", help="只安装到 Codex")
    p_setup_skills.add_argument("--opencode", action="store_true", help="只安装到 OpenCode")
    p_setup_skills.add_argument("--gemini", action="store_true", help="只安装到 Gemini CLI")
    p_setup_skills.add_argument("--antigravity", action="store_true", help="只安装到 Antigravity")
    p_setup_skills.add_argument("--dry-run", action="store_true", help="只打印将做的事，不写盘")
    p_setup_skills.add_argument("--remove", action="store_true", help="卸载已安装的 skill")
    p_setup_skills.set_defaults(func=cmd_setup_skills)

    p_parse = subparsers.add_parser("parse", help="解析 Daily 笔记为结构化数据（JSON）")
    p_parse.add_argument("path", nargs="?", help="笔记路径；省略时按 --date/--source 定位")
    p_parse.add_argument("--date", type=valid_date, help="日期 YYYY-MM-DD")
    p_parse.add_argument("--source", help="来源名，如 claude / codex")
    p_parse.add_argument("--json", action="store_true", help="输出完整 JSON")
    p_parse.set_defaults(func=cmd_parse)

    p_migrate = subparsers.add_parser(
        "migrate", help="把旧版 Daily/日期-来源.md 搬进 Daily/日期/来源.md"
    )
    p_migrate.add_argument("--dry-run", action="store_true", help="只预览，不移动文件")
    p_migrate.set_defaults(func=cmd_migrate)

    p_init = subparsers.add_parser(
        "init", help="建标准知识库（chatsift-knowledge），可选迁移旧数据"
    )
    p_init.add_argument("--home", help="项目地址；知识库固定建在其下 chatsift-knowledge/")
    p_init.add_argument("--kb", help="直接指定知识库目录（高级用法，等同 SIFT_KB_DIR）")
    p_init.add_argument(
        "--migrate",
        action="store_true",
        help="把旧布局的 Daily / DailySiftWiki / DailySiftTODO / SiftWiki 搬进知识库",
    )
    p_init.add_argument(
        "--dry-run", action="store_true", help="只打印计划，不建目录、不写配置、不搬文件"
    )
    p_init.set_defaults(func=cmd_init)

    p_quick = subparsers.add_parser(
        "setup", help="一键配置：建库 + 装 hook + 装 skill（刚装好 sift 直接用这个）"
    )
    p_quick.add_argument(
        "--home", help="项目地址；知识库固定建在其下 chatsift-knowledge/（已有配置时省略）"
    )
    p_quick.add_argument(
        "--migrate",
        action="store_true",
        help="建库时顺手把旧布局的 Daily / SiftWiki 搬进来",
    )
    p_quick.add_argument(
        "--agents", help="只配置这些 agent，逗号分隔：claude,codex,opencode,gemini,antigravity"
    )
    p_quick.add_argument("--claude", action="store_true", help="只配置 Claude Code")
    p_quick.add_argument("--codex", action="store_true", help="只配置 Codex")
    p_quick.add_argument("--opencode", action="store_true", help="只配置 OpenCode")
    p_quick.add_argument("--gemini", action="store_true", help="只配置 Gemini CLI")
    p_quick.add_argument("--antigravity", action="store_true", help="只配置 Antigravity")
    p_quick.add_argument("--no-hooks", action="store_true", help="只装 skill，不写 hook")
    p_quick.add_argument("--no-skills", action="store_true", help="只写 hook，不装 skill")
    p_quick.add_argument(
        "--with-mcp", action="store_true", help="顺手注册 chatsift-wiki MCP，让 agent 只读检索 wiki/"
    )
    p_quick.add_argument("--yes", action="store_true", help="不问问题，新库默认建在 ~/chatsift")
    p_quick.add_argument("--dry-run", action="store_true", help="只打印将做的事，不写盘")
    p_quick.set_defaults(func=cmd_setup)

    p_sched = subparsers.add_parser(
        "schedule", help="定时任务：按设定时间自动跑总结（当天 / 前一天的总结）"
    )
    p_sched.add_argument("--json", action="store_true", help="输出 JSON 状态")
    p_sched.set_defaults(
        func=cmd_schedule_show, action="show", json=False
    )
    sched_sub = p_sched.add_subparsers(dest="action")

    p_sched_show = sched_sub.add_parser("show", help="查看定时任务（默认）")
    p_sched_show.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="输出 JSON 状态",
    )
    p_sched_show.set_defaults(func=cmd_schedule_show)

    p_sched_set = sched_sub.add_parser("set", help="设置并启用定时任务")
    p_sched_set.add_argument(
        "--time", required=True, help="每天执行时间 HH:MM（24 小时制，Asia/Shanghai）"
    )
    p_sched_set.add_argument(
        "--target",
        choices=list(schedule_mod.TARGETS),
        default=None,
        help="today=当天时间总结今天；yesterday=当天时间总结前一天（默认 today）",
    )
    p_sched_set.add_argument(
        "--sources",
        help="总结来源，逗号分隔：claude,codex,opencode,gemini,antigravity；缺省用本机检测到的 agent",
    )
    p_sched_set.add_argument("--model", help="覆盖总结模型；缺省用 agent 默认")
    p_sched_set.add_argument(
        "--only-summary", action="store_true", help="只跑各来源总结，不做汇总和编译"
    )
    p_sched_set.add_argument("--dry-run", action="store_true", help="只预览，不写配置、不改系统调度")
    p_sched_set.add_argument(
        "--yes", action="store_true", help="启用前检查有缺失项时不再询问，直接确认继续"
    )
    p_sched_set.set_defaults(func=cmd_schedule_set)

    p_sched_enable = sched_sub.add_parser("enable", help="启用已保存的定时任务")
    p_sched_enable.add_argument(
        "--yes", action="store_true", help="启用前检查有缺失项时不再询问，直接确认继续"
    )
    p_sched_enable.set_defaults(func=cmd_schedule_enable)

    p_sched_preflight = sched_sub.add_parser(
        "preflight", help="只读检查来源 agent 与汇总模型接口是否就绪"
    )
    p_sched_preflight.add_argument(
        "--sources", help="候选来源，逗号分隔；缺省用本机检测到的 agent"
    )
    p_sched_preflight.add_argument(
        "--only-summary", action="store_true", help="只检查来源 agent，不检查汇总模型接口"
    )
    p_sched_preflight.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="输出 JSON 检查结果",
    )
    p_sched_preflight.set_defaults(func=cmd_schedule_preflight)

    p_sched_disable = sched_sub.add_parser("disable", help="停用定时任务（保留配置）")
    p_sched_disable.set_defaults(func=cmd_schedule_disable)

    p_sched_remove = sched_sub.add_parser("remove", help="移除定时任务（删配置和系统调度）")
    p_sched_remove.set_defaults(func=cmd_schedule_remove)

    p_sched_history = sched_sub.add_parser(
        "history", help="查看执行记录（失败原因、补偿时间、可重跑项）"
    )
    p_sched_history.add_argument("--limit", type=int, default=None, help="只显示最近 N 条记录")
    p_sched_history.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="输出 JSON 执行记录",
    )
    p_sched_history.set_defaults(func=cmd_schedule_history)

    p_sched_retry = sched_sub.add_parser(
        "retry", help="手动重跑指定目标日期（绕过补跑窗口与重试上限）"
    )
    p_sched_retry.add_argument("date", type=valid_date, help="目标日期 YYYY-MM-DD")
    p_sched_retry.add_argument("--dry-run", action="store_true", help="只打印将执行的步骤")
    p_sched_retry.add_argument(
        "--fresh",
        action="store_true",
        help="强制重新生成所有来源总结，不复用上次结果",
    )
    p_sched_retry.set_defaults(func=cmd_schedule_retry)

    p_sched_run = sched_sub.add_parser(
        "run", help="执行定时任务（调度器到点调用；也可手动立即执行或补跑）"
    )
    run_mode = p_sched_run.add_mutually_exclusive_group()
    run_mode.add_argument(
        "--date", type=valid_date, help="覆盖目标日期 YYYY-MM-DD（手动补跑，会记入手动记录）"
    )
    run_mode.add_argument(
        "--now",
        action="store_true",
        help="立即执行一次（按当前时刻算目标日期，不写执行记录）",
    )
    p_sched_run.add_argument("--dry-run", action="store_true", help="只打印将执行的步骤")
    p_sched_run.add_argument(
        "--fresh",
        action="store_true",
        help="与 --date 配合：强制重新生成所有来源总结，不复用上次结果",
    )
    p_sched_run.set_defaults(func=cmd_schedule_run)

    p_model = subparsers.add_parser(
        "model", help="配置并测试 OpenAI 兼容模型接口（地址 / Key / 模型）"
    )
    p_model.set_defaults(func=cmd_model_show)
    model_sub = p_model.add_subparsers(dest="action")
    p_model_show = model_sub.add_parser("show", help="显示当前配置（默认）")
    p_model_show.set_defaults(func=cmd_model_show)

    p_model_list = model_sub.add_parser("list", help="拉取接口支持的模型列表")
    p_model_list.add_argument("--base-url", help="接口地址，缺省用已保存的")
    p_model_list.add_argument("--api-key", help="API Key，缺省用已保存的")
    p_model_list.set_defaults(func=cmd_model_list)

    p_model_set = model_sub.add_parser("set", help="先测试连接，通过后保存地址 / Key / 模型")
    p_model_set.add_argument("--base-url", help="接口地址，如 https://api.openai.com/v1")
    p_model_set.add_argument("--api-key", help="API Key")
    p_model_set.add_argument("--model", help="模型名；省略则拉列表交互选择")
    p_model_set.add_argument(
        "--skip-test",
        action="store_true",
        help="跳过连接测试直接保存（离线或脚本用）",
    )
    p_model_set.set_defaults(func=cmd_model_set)

    p_model_test = model_sub.add_parser("test", help="用已保存的配置测试连接")
    p_model_test.add_argument("--base-url", help="临时覆盖接口地址")
    p_model_test.add_argument("--api-key", help="临时覆盖 API Key")
    p_model_test.add_argument("--model", help="临时覆盖模型名")
    p_model_test.set_defaults(func=cmd_model_test)

    p_model_clear = model_sub.add_parser("clear", help="删除已保存的接口配置")
    p_model_clear.set_defaults(func=cmd_model_clear)

    p_mcp = subparsers.add_parser("mcp", help="把 SiftWiki 以 MCP 服务暴露给 agent（只读）")
    p_mcp.set_defaults(
        func=cmd_mcp_serve,
        transport="stdio",
        host="127.0.0.1",
        port=8765,
        path="/mcp",
    )
    mcp_sub = p_mcp.add_subparsers(dest="action")

    p_mcp_serve = mcp_sub.add_parser("serve", help="启动 MCP 服务（默认 stdio）")
    p_mcp_serve.add_argument(
        "--transport",
        choices=["stdio", "http", "streamable-http"],
        default="stdio",
        help="stdio 由 agent 拉起进程；http 监听端口供远程接入，默认 stdio",
    )
    p_mcp_serve.add_argument("--host", default="127.0.0.1", help="HTTP 监听地址，默认 127.0.0.1")
    p_mcp_serve.add_argument("--port", type=int, default=8765, help="HTTP 监听端口，默认 8765")
    p_mcp_serve.add_argument("--path", default="/mcp", help="HTTP 端点路径，默认 /mcp")
    p_mcp_serve.add_argument(
        "--token",
        default=None,
        help="HTTP 模式 Bearer Token 鉴权；缺省读环境变量 SIFT_MCP_TOKEN（未设置则不启用）",
    )
    p_mcp_serve.set_defaults(func=cmd_mcp_serve)

    p_mcp_defaults = mcp_sub.add_parser(
        "defaults", help="查看或设置 sift_search 默认 scope / limit（写前备份）"
    )
    p_mcp_defaults.add_argument(
        "--scope",
        choices=["wiki", "daily", "all"],
        default=None,
        help="sift_search 默认范围",
    )
    p_mcp_defaults.add_argument(
        "--limit",
        type=int,
        default=None,
        help="sift_search 默认条数 1–50",
    )
    p_mcp_defaults.add_argument(
        "--clear", action="store_true", help="清除已保存的默认值（回退 scope=all、limit=8）"
    )
    p_mcp_defaults.set_defaults(func=cmd_mcp_defaults)

    p_mcp_print = mcp_sub.add_parser("print", help="打印各 agent 的 MCP 配置片段（不写盘）")
    p_mcp_print.add_argument(
        "--transport",
        choices=["stdio", "http", "streamable-http"],
        default="stdio",
        help="生成 stdio 启动项还是 HTTP 远端项，默认 stdio",
    )
    p_mcp_print.add_argument("--url", help="HTTP 模式的 MCP 地址，缺省 http://127.0.0.1:8765/mcp")
    p_mcp_print.add_argument(
        "--agent",
        dest="agents",
        action="append",
        choices=["claude", "codex", "opencode", "gemini", "antigravity"],
        help="只打印某个 agent 的片段，可重复；缺省全部",
    )
    p_mcp_print.set_defaults(func=cmd_mcp_print)

    p_mcp_install = mcp_sub.add_parser(
        "install", help="把 chatsift-wiki 注册进各 agent 的 MCP 配置（写前备份）"
    )
    p_mcp_install.add_argument(
        "--agent",
        dest="agents",
        action="append",
        choices=["claude", "codex", "opencode", "gemini", "antigravity"],
        help="只配置某个 agent，可重复；缺省全部",
    )
    p_mcp_install.add_argument(
        "--transport",
        choices=["stdio", "http", "streamable-http"],
        default="stdio",
        help="注册 stdio 启动项还是 HTTP 远端项，默认 stdio",
    )
    p_mcp_install.add_argument(
        "--url", help="HTTP 模式的 MCP 地址，缺省 http://127.0.0.1:8765/mcp"
    )
    p_mcp_install.add_argument("--dry-run", action="store_true", help="只打印将做的事，不写盘")
    p_mcp_install.add_argument("--remove", action="store_true", help="移除已注册的 chatsift-wiki")
    p_mcp_install.set_defaults(func=cmd_mcp_install)

    p_mcp_status = mcp_sub.add_parser(
        "status", help="只读查看各 agent 的 MCP 路径快照是否与当前库一致"
    )
    p_mcp_status.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_mcp_status.add_argument(
        "--agent",
        dest="agents",
        action="append",
        choices=["claude", "codex", "opencode", "gemini", "antigravity"],
        help="只检查某个 agent，可重复；缺省全部",
    )
    p_mcp_status.set_defaults(func=cmd_mcp_status)

    p_usage = subparsers.add_parser(
        "usage", help="查看本地模型调用与 token 用量（只读）"
    )
    p_usage.add_argument(
        "--days", type=int, default=30, help="查看最近多少天（默认 30，0 表示全部）"
    )
    p_usage.add_argument("--operation", help="只看某个操作，如 digest / compile / ingest")
    p_usage.add_argument("--model", help="只看某个模型")
    p_usage.add_argument("--limit", type=int, default=20, help="文本模式列出的最近调用条数（默认 20，0 不列出）")
    p_usage.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_usage.set_defaults(func=cmd_usage)

    p_doctor = subparsers.add_parser("doctor", help="体检：检查库路径、hook 与 skill 的配置状态")
    p_doctor.add_argument("--json", action="store_true", help="输出结构化 JSON")
    p_doctor.set_defaults(func=cmd_doctor)

    p_ui = subparsers.add_parser("ui", help="交互式界面（等价于不带子命令运行 sift）")
    p_ui.set_defaults(func=cmd_ui)

    return parser


def configure_stdio() -> None:
    """管道 / launchd 下也按行刷新，让桌面端实时看到过程日志。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(line_buffering=True)
        except (ValueError, OSError):
            pass


def main() -> None:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()

    if args.command is None:
        # 不带子命令：TTY 进交互界面，非 TTY 打帮助（避免 hook 之类的调用卡住）
        if not sys.stdin.isatty():
            parser.print_help()
            raise SystemExit(2)
        from chatsift.tui import run

        raise SystemExit(run())

    try:
        args.func(args)
    except SystemExit as exc:
        _log_failure(args, exc)
        raise
    except Exception as exc:  # 未预期异常也留一份栈，再照原样抛出
        _log_failure(args, exc, traceback_text=traceback.format_exc())
        raise


def _log_failure(
    args: argparse.Namespace,
    exc: BaseException,
    *,
    traceback_text: str | None = None,
) -> None:
    """命令失败时把报错原文落到知识库日志，并在 stderr 点一句路径。

    留档本身不能改变退出码，所以这里只做「写文件 + 打一行」，任何异常都吞掉。
    """
    # 搜索是只读隐私入口：失败也不把查询词 / 片段写进 runlog。
    # gaps 是实验性本地试点命令：失败时也不得写知识库（未配置 / 旧布局 / 非候选）。
    # wiki lint --dry-run 承诺不写盘（客户端结构化检查也依赖它），失败摘要只走 stderr，
    # 否则存在 error 时退出码 1 会顺带落一份 outputs/logs 日志，破坏只读语义。
    if args.command in ("search", "gaps", "usage"):
        return
    if (
        args.command == "wiki"
        and getattr(args, "action", None) == "lint"
        and getattr(args, "dry_run", False)
    ):
        return
    code: int | None = 1
    message = ""
    if isinstance(exc, SystemExit):
        exit_code = exc.code
        if exit_code in (None, 0):
            return
        if exit_code == EMPTY_SOURCE_EXIT_CODE:
            return  # 「空来源」是约定，不是失败
        if exit_code == OPERATION_BUSY_EXIT_CODE:
            return  # 「已有任务在运行」是预期互斥，不记失败日志
        if isinstance(exit_code, str):
            message = exit_code
        else:
            code = int(exit_code)
            message = getattr(exc, "log_message", "")
    else:
        message = f"{type(exc).__name__}: {exc}"

    try:
        path = runlog.record(
            args.command or "",
            _command_arguments(args),
            message,
            code=code,
            traceback_text=traceback_text,
        )
        if path is not None:
            print(style.dim(f"报错原文已写入 {path}"), file=sys.stderr)
    except Exception:  # noqa: BLE001 - 留档失败绝不能盖住真正的报错
        pass


def _command_arguments(args: argparse.Namespace) -> list[str]:
    """命令行里子命令之后的参数，用来在日志里复现这条命令。"""
    tail = list(sys.argv[1:])
    if tail and tail[0] == args.command:
        tail = tail[1:]
    return tail


if __name__ == "__main__":
    main()
