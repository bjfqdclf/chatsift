"""写 Obsidian 笔记：把 agent 生成的当日总结写入 Daily/。唯一写笔记的地方。

布局按日期分文件夹：``Daily/2026-12-01/claude.md``、``Daily/2026-12-01/codex.md``。
更早的版本用扁平命名 ``Daily/2026-12-01-claude.md``，读取时两种都认，
``migrate_flat_notes()`` 可以把旧的搬进新布局。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from chatsift.config import vault_path

DAILY_DIR = "Daily"

_DATE_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LEGACY_NAME = re.compile(r"^(?P<day>\d{4}-\d{2}-\d{2})-(?P<source>.+)\.md$")


def daily_dir() -> Path:
    """Obsidian 库里的 Daily/ 目录。"""
    return vault_path() / DAILY_DIR


def day_dir(target: date, *, root: Path | None = None) -> Path:
    """某一天的文件夹：``Daily/YYYY-MM-DD/``。"""
    base = (root / DAILY_DIR) if root else daily_dir()
    return base / target.isoformat()


def note_path(target: date, source: str, *, root: Path | None = None) -> Path:
    """某来源某天的笔记路径：``Daily/YYYY-MM-DD/<source>.md``。"""
    return day_dir(target, root=root) / f"{source}.md"


def write_daily_summary(target: date, source: str, markdown: str) -> Path:
    """把某来源某天的总结写入 ``Daily/YYYY-MM-DD/<source>.md``。

    同一来源同一天重复总结时覆盖写入（后写的生效）。
    返回写入的文件路径。
    """
    path = note_path(target, source)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(markdown.rstrip() + "\n", encoding="utf-8")
    return path


WIKI_DIR = "DailySiftWiki"
TODO_DIR = "DailySiftTODO"


def wiki_summary_path(target: date, *, root: Path | None = None) -> Path:
    """某天的整体知识汇总：``DailySiftWiki/YYYY-MM-DD.md``。"""
    base = root if root else vault_path()
    return base / WIKI_DIR / f"{target.isoformat()}.md"


def todo_summary_path(target: date, *, root: Path | None = None) -> Path:
    """某天的待办汇总：``DailySiftTODO/YYYY-MM-DD.md``。"""
    base = root if root else vault_path()
    return base / TODO_DIR / f"{target.isoformat()}.md"


def write_digest(
    target: date,
    wiki_markdown: str,
    todo_markdown: str,
    *,
    root: Path | None = None,
) -> tuple[Path, Path]:
    """把当天整体总结写成两份：知识进 DailySiftWiki，待办进 DailySiftTODO。

    同一天重复跑时覆盖，返回两个文件路径。
    """
    paths = (
        wiki_summary_path(target, root=root),
        todo_summary_path(target, root=root),
    )
    for path, text in zip(paths, (wiki_markdown, todo_markdown)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.rstrip() + "\n", encoding="utf-8")
    return paths


COMPILED_DIR = "SiftWiki"


def compiled_dir(*, root: Path | None = None) -> Path:
    """编译层根目录：``SiftWiki/``（与每日汇总 ``DailySiftWiki/`` 区分）。"""
    base = root if root else vault_path()
    return base / COMPILED_DIR


def compiled_page_path(relative: str, *, root: Path | None = None) -> Path:
    """编译页的绝对路径；``relative`` 形如 ``concepts/git-worktree.md``。"""
    return compiled_dir(root=root) / relative


def write_compiled_pages(pages: dict[str, str], *, root: Path | None = None) -> list[Path]:
    """写入若干编译页，返回实际写入的路径列表。"""
    written: list[Path] = []
    for relative, text in pages.items():
        path = compiled_page_path(relative, root=root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.rstrip() + "\n", encoding="utf-8")
        written.append(path)
    return written


def append_compiled_log(line: str, *, root: Path | None = None) -> Path:
    """往 ``SiftWiki/log.md`` 追加一行变更记录。"""
    path = compiled_dir(root=root) / "log.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file():
        path.write_text("# 编译日志\n\n", encoding="utf-8")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line.rstrip() + "\n")
    return path


def note_day(path: Path) -> date | None:
    """从路径推断笔记属于哪一天：先看日期文件夹，再看旧版文件名前缀。"""
    if _DATE_DIR.match(path.parent.name):
        try:
            return datetime.strptime(path.parent.name, "%Y-%m-%d").date()
        except ValueError:
            return None
    matched = _LEGACY_NAME.match(path.name)
    if matched:
        try:
            return datetime.strptime(matched.group("day"), "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def note_source(path: Path) -> str:
    """从路径推断来源名：``Daily/<日期>/claude.md`` → ``claude``。"""
    matched = _LEGACY_NAME.match(path.name)
    if matched:
        return matched.group("source")
    return path.stem


def note_label(path: Path) -> str:
    """笔记在界面里的显示名：``2026-12-01 · claude``。"""
    day = note_day(path)
    return f"{day.isoformat()} · {note_source(path)}" if day else path.stem


def iter_notes(root: Path | None = None, limit: int | None = None) -> list[Path]:
    """Daily/ 下所有笔记，新的在前；旧版扁平布局也算进去。"""
    if root is None:
        try:
            root = vault_path()
        except SystemExit:
            return []
    daily = root / DAILY_DIR
    if not daily.is_dir():
        return []

    def sort_key(path: Path) -> tuple[date, str, str]:
        # 没有日期的文件（手写的杂项）排在最后
        return (note_day(path) or date.min, note_source(path), str(path))

    notes = sorted(daily.rglob("*.md"), key=sort_key, reverse=True)
    return notes[:limit] if limit else notes


@dataclass(frozen=True)
class Move:
    """一次布局迁移的结果。"""

    src: Path
    dst: Path
    done: bool
    reason: str = ""


def migrate_flat_notes(root: Path | None = None, *, dry_run: bool = False) -> list[Move]:
    """把旧版 ``Daily/YYYY-MM-DD-<source>.md`` 搬进 ``Daily/YYYY-MM-DD/<source>.md``。

    目标已存在时不动旧文件（宁可留着让人自己判断），并标出原因。
    已经有日期文件夹的笔记天然不在扫描范围内。
    """
    if root is None:
        try:
            root = vault_path()
        except SystemExit:
            return []
    daily = root / DAILY_DIR
    if not daily.is_dir():
        return []

    moves: list[Move] = []
    for path in sorted(daily.glob("*.md")):
        day = note_day(path)
        if day is None or _DATE_DIR.match(path.parent.name):
            continue
        dst = daily / day.isoformat() / f"{note_source(path)}.md"
        if dst.exists():
            moves.append(Move(path, dst, False, "目标已存在，保留旧文件"))
            continue
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if path.resolve() == dst.parent.resolve():
                continue
            path.rename(dst)
        moves.append(Move(path, dst, True))
    return moves
