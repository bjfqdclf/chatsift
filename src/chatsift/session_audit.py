"""hook 诊断与「有会话但无笔记」的轻量只读关联。

IDEA-0045 的完整审计仍由后续独立功能提供；这里只做 hook-status 需要的
最近几天关联：对 hook 记录涉及的日期 / 已知来源，复用 ``collect.extract``
判断当天是否存在非空会话素材，再对照知识库里是否已有非空每日笔记。
只读、不调模型、不写盘，只返回日期 / 来源 / 字符数，不返回任何会话正文。
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from chatsift import collect, config, exclusions, hook_status, vault

# 关联检查只看最近多少天，避免 hook-status 打开时扫描过多历史会话
ASSOCIATION_DAYS = 7


def _known_source(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    source = value.strip().lower()
    return source if source in collect.SUPPORTED_SOURCES else None


def _entry_day(entry: dict, current: datetime) -> date | None:
    raw_day = entry.get("day")
    if isinstance(raw_day, str):
        try:
            return date.fromisoformat(raw_day.strip())
        except ValueError:
            pass
    parsed = hook_status.parse_at(entry.get("at"))
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=current.tzinfo)
    return parsed.date()


def _has_note(day: date, source: str) -> bool:
    """日期 + 来源是否已有非空每日笔记（新布局优先，旧扁平布局兜底）。"""
    candidates = []
    try:
        candidates.append(vault.note_path(day, source))
    except SystemExit:
        pass
    try:
        root = config.vault_path()
    except SystemExit:
        root = None
    if root is not None:
        # 旧版本扁平命名：Daily/YYYY-MM-DD-<source>.md
        candidates.append(root / vault.DAILY_DIR / f"{day.isoformat()}-{source}.md")
    for path in candidates:
        try:
            if path.is_file() and path.stat().st_size > 0:
                return True
        except OSError:
            # 读不到笔记属性时保守按已有笔记处理，避免误报
            return True
    return False


def sessions_without_notes(
    entries: list,
    *,
    now: datetime | None = None,
    days: int = ASSOCIATION_DAYS,
    extractor=None,
    rules=None,
) -> list[dict]:
    """列出与 hook 记录关联的「有会话但无笔记」日期 / 来源。

    返回按日期、来源排序的 ``[{"day", "source", "materials_chars"}]``；
    不含正文、路径或会话 ID。任何读取/提取异常都按无关联跳过。
    """
    try:
        current = now or datetime.now().astimezone()
        if current.tzinfo is None:
            current = current.astimezone()
        window = max(int(days), 1)
        today = current.date()
        earliest = today - timedelta(days=window - 1)

        pairs: set[tuple[date, str]] = set()
        for raw in entries or []:
            entry = hook_status._valid_entry(raw)
            if entry is None:
                continue
            source = _known_source(entry.get("source"))
            if source is None:
                continue
            day = _entry_day(entry, current)
            if day is None or day < earliest or day > today:
                continue
            pairs.add((day, source))
        if not pairs:
            return []

        if rules is None:
            try:
                loaded_rules = exclusions.load_rules()
                rules = None if getattr(loaded_rules, "invalid", False) else loaded_rules
            except Exception:  # noqa: BLE001 - 关联检查失败不影响主输出
                rules = None

        extract = extractor or collect.extract
        items: list[dict] = []
        for day, source in sorted(
            pairs, key=lambda item: (item[0], collect.SUPPORTED_SOURCES.index(item[1]))
        ):
            if _has_note(day, source):
                continue
            try:
                materials = extract(source, day, rules=rules)
            except (OSError, ValueError):
                continue
            except Exception:  # noqa: BLE001 - 单个来源异常不影响其他关联项
                continue
            if materials is None or materials.empty:
                continue
            items.append(
                {
                    "day": day.isoformat(),
                    "source": source,
                    "materials_chars": int(materials.chars),
                }
            )
        return items
    except Exception:  # noqa: BLE001 - 关联展示属于附加信息，失败时静默降级
        return []
