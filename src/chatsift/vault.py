"""写 Obsidian 笔记：把 agent 生成的当日总结写入 Daily/。唯一写笔记的地方。

布局按日期分文件夹：``Daily/2026-12-01/claude.md``、``Daily/2026-12-01/codex.md``。
更早的版本用扁平命名 ``Daily/2026-12-01-claude.md``，读取时两种都认，
``migrate_flat_notes()`` 可以把旧的搬进新布局。
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from chatsift.config import knowledge_mode, vault_path

DAILY_DIR = "Daily"
WIKI_DIR = "DailySiftWiki"
TODO_DIR = "DailySiftTODO"
COMPILED_DIR = "SiftWiki"

_DATE_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LEGACY_NAME = re.compile(r"^(?P<day>\d{4}-\d{2}-\d{2})-(?P<source>.+)\.md$")


@dataclass(frozen=True)
class Layout:
    """一套目录约定：逻辑名 → 数据根下的相对路径。"""

    name: str
    sessions: str  # 每日原始笔记
    sources: str  # 每日汇总（来源页）
    todo: str  # 每日待办
    wiki: str  # 编译层

    @property
    def is_knowledge(self) -> bool:
        return self.name == "knowledge"


# 旧布局：整库就是数据根，目录都摊在库根下
LEGACY = Layout("legacy", DAILY_DIR, WIKI_DIR, TODO_DIR, COMPILED_DIR)
# 新布局：数据根 = $SIFT_HOME/chatsift-knowledge，raw/ 人类所有、wiki/ 编译层
KNOWLEDGE = Layout("knowledge", "raw/sessions", "wiki/sources", "raw/todo", "wiki")


def layout() -> Layout:
    """当前使用的目录约定；有 ``SIFT_HOME`` / ``SIFT_KB_DIR`` 就走新布局。"""
    return KNOWLEDGE if knowledge_mode() else LEGACY


def data_root(root: Path | None = None) -> Path:
    """数据根：新布局是知识库目录，旧布局是 Obsidian 库根。"""
    return root if root is not None else vault_path()


def daily_dir() -> Path:
    """每日笔记目录：``Daily/``（旧）或 ``raw/sessions/``（新）。"""
    return vault_path() / layout().sessions


def day_dir(target: date, *, root: Path | None = None) -> Path:
    """某一天的文件夹：``<每日笔记目录>/YYYY-MM-DD/``。"""
    return data_root(root) / layout().sessions / target.isoformat()


def note_path(target: date, source: str, *, root: Path | None = None) -> Path:
    """某来源某天的笔记路径：``<每日笔记目录>/YYYY-MM-DD/<source>.md``。"""
    return day_dir(target, root=root) / f"{source}.md"


DAILY_BACKUP_KEEP = 20


@dataclass(frozen=True)
class DailyWriteResult:
    """一次每日笔记写入的结果：落盘路径与旧笔记备份文件（首次新建为空）。"""

    path: Path
    backup: Path | None = None


def _prune_backup_dirs(folder_root: Path, keep: int) -> list[Path]:
    """按目录名保留最近 ``keep`` 份备份，返回被删除的目录列表（兼容时间戳重名后缀）。"""
    if not folder_root.is_dir():
        return []

    def sort_key(path: Path) -> tuple[str, int]:
        matched = re.match(r"^(\d{8}-\d{6})(?:-(\d+))?$", path.name)
        if matched:
            return matched.group(1), int(matched.group(2) or 1)
        return path.name, 0

    stamps = sorted((path for path in folder_root.iterdir() if path.is_dir()), key=sort_key)
    if keep > 0:
        old = stamps[:-keep]
    else:
        old = stamps
    for path in old:
        shutil.rmtree(path, ignore_errors=True)
    return old


def backup_daily_note(
    path: Path,
    *,
    root: Path | None = None,
    stamp: str | None = None,
    keep: int = DAILY_BACKUP_KEEP,
) -> Path | None:
    """覆盖旧每日笔记前备份到 ``数据根/.backups/daily/<时间戳>/<相对路径>``。

    只备份已存在的文件；返回备份文件的路径，没有旧文件时不创建目录并返回 ``None``。
    备份失败时清理未完成的备份目录并抛出 ``OSError``。
    """
    source = Path(path)
    if not source.is_file():
        return None
    base = data_root(root)
    folder_root = base / ".backups" / "daily"
    name = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    if (folder_root / name).exists():
        index = 2
        while (folder_root / f"{name}-{index}").exists():
            index += 1
        name = f"{name}-{index}"
    folder = folder_root / name
    try:
        relative = source.relative_to(base)
    except ValueError:
        relative = Path(source.name)
    target = folder / relative
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        for parent in (folder.parent, folder.parent.parent):
            try:
                parent.rmdir()
            except OSError:
                break
        raise
    _prune_backup_dirs(folder_root, keep)
    return target


def save_daily_summary(
    target: date,
    source: str,
    markdown: str,
    *,
    root: Path | None = None,
    stamp: str | None = None,
    keep: int = DAILY_BACKUP_KEEP,
) -> DailyWriteResult:
    """备份已有每日笔记后原子写入新内容，返回路径与备份文件路径。

    新文件直接原子写入且不创建备份目录；已有文件先备份，再用同目录临时文件 +
    ``os.replace`` 替换，替换失败不会截断原笔记。备份/写入失败分别抛出带前缀的
    ``OSError``，原文件保持不变。
    """
    path = note_path(target, source, root=root)
    try:
        backup = backup_daily_note(path, root=root, stamp=stamp, keep=keep)
    except OSError as exc:
        raise OSError(f"备份旧每日笔记失败：{path}：{exc}") from exc
    try:
        write_text_atomic(path, markdown.rstrip() + "\n")
    except OSError as exc:
        raise OSError(f"写入每日笔记失败：{path}：{exc}") from exc
    return DailyWriteResult(path=path, backup=backup)


def write_daily_summary(
    target: date,
    source: str,
    markdown: str,
    *,
    root: Path | None = None,
    stamp: str | None = None,
    keep: int = DAILY_BACKUP_KEEP,
) -> Path:
    """把某来源某天的总结写入每日笔记目录，返回写入路径。

    保持旧签名兼容：内部委托 ``save_daily_summary``，覆盖已有笔记时先备份并原子替换。
    """
    return save_daily_summary(
        target, source, markdown, root=root, stamp=stamp, keep=keep
    ).path


def wiki_summary_path(target: date, *, root: Path | None = None) -> Path:
    """某天的整体知识汇总：``DailySiftWiki/`` 或 ``wiki/sources/`` 下的日期页。"""
    return data_root(root) / layout().sources / f"{target.isoformat()}.md"


def todo_summary_path(target: date, *, root: Path | None = None) -> Path:
    """某天的待办汇总：``DailySiftTODO/`` 或 ``raw/todo/`` 下的日期页。"""
    return data_root(root) / layout().todo / f"{target.isoformat()}.md"


DIGEST_BACKUP_KEEP = 20


def _write_staging(path: Path, text: str) -> Path:
    """把文本写进同目录临时文件，返回临时路径，由调用方原子替换目标。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, staging = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
    except BaseException:
        Path(staging).unlink(missing_ok=True)
        raise
    return Path(staging)


def _rollback_replaced(replaced: list[tuple[Path, bytes | None]]) -> list[str]:
    """回滚已替换的页面：写回原始字节，原本不存在则删除；返回无法恢复的路径。"""
    unrecovered: list[str] = []
    for path, original in reversed(replaced):
        try:
            if original is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(original)
        except OSError:
            unrecovered.append(str(path))
    return unrecovered


def write_texts_atomic(items: Mapping[Path, str]) -> list[Path]:
    """批量原子写入：先备齐全部同目录临时文件，再逐页 ``os.replace``。

    已有目标保留原权限位，新文件用 ``0o644``。任一页替换失败时，把已替换
    页面恢复到写前字节（原本不存在则删除）、清理全部临时文件，并抛出包含
    失败页路径与原始原因的 ``OSError``；回滚失败的路径附在异常消息里。
    """
    entries = [(Path(path), text) for path, text in items.items()]
    paths = [path for path, _ in entries]
    if not entries:
        return []

    staged: list[Path] = []
    originals: list[bytes | None] = []
    modes: list[int] = []
    replaced: list[tuple[Path, bytes | None]] = []
    try:
        for path, text in entries:
            try:
                staged.append(_write_staging(path, text))
            except OSError as exc:
                raise OSError(f"写入临时文件失败：{path}：{exc}") from exc

        for path in paths:
            try:
                if path.exists():
                    original = path.read_bytes()
                    mode = stat.S_IMODE(path.stat().st_mode)
                else:
                    original = None
                    mode = 0o644
            except OSError as exc:
                raise OSError(f"读取目标失败：{path}：{exc}") from exc
            originals.append(original)
            modes.append(mode)

        for index, (path, staging) in enumerate(zip(paths, staged, strict=True)):
            try:
                os.chmod(staging, modes[index])
                os.replace(staging, path)
            except BaseException as exc:
                unrecovered = _rollback_replaced(replaced)
                if isinstance(exc, OSError):
                    detail = f"替换页面失败：{path}：{exc}"
                    if unrecovered:
                        detail += f"；回滚失败：{'、'.join(unrecovered)}"
                    raise OSError(detail) from exc
                if unrecovered:
                    exc.add_note(f"回滚失败：{'、'.join(unrecovered)}")
                raise
            replaced.append((path, originals[index]))
    finally:
        for staging in staged:
            staging.unlink(missing_ok=True)
    return paths


def write_text_atomic(path: Path, text: str) -> Path:
    """原子写入单个文件：同目录临时文件 + ``os.replace``，失败清理。"""
    target = Path(path)
    write_texts_atomic({target: text})
    return target


def backup_digest(
    paths: list[Path] | tuple[Path, ...],
    *,
    root: Path | None = None,
    stamp: str | None = None,
    keep: int = DIGEST_BACKUP_KEEP,
) -> Path | None:
    """覆盖旧汇总前备份到 ``数据根/.backups/digest/<时间戳>/``。

    只备份已存在的目标，按相对数据根的路径存放，保留最近 ``keep`` 份。
    没有旧文件时不创建目录并返回 ``None``。
    """
    base = data_root(root)
    existing = [Path(path) for path in paths if Path(path).is_file()]
    if not existing:
        return None
    folder_root = base / ".backups" / "digest"
    name = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    if (folder_root / name).exists():
        index = 2
        while (folder_root / f"{name}-{index}").exists():
            index += 1
        name = f"{name}-{index}"
    folder = folder_root / name
    for source in existing:
        try:
            relative = source.relative_to(base)
        except ValueError:
            relative = Path(source.name)
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    if folder_root.is_dir():
        stamps = sorted(path for path in folder_root.iterdir() if path.is_dir())
        for old in stamps[: -keep if keep > 0 else None]:
            shutil.rmtree(old, ignore_errors=True)
    return folder


def write_digest(
    target: date,
    wiki_markdown: str,
    todo_markdown: str,
    *,
    root: Path | None = None,
) -> tuple[Path, Path]:
    """把当天整体总结写成两份：知识进 DailySiftWiki，待办进 DailySiftTODO。

    同一天重复跑时覆盖，返回两个文件路径。先在同目录写好两个临时文件再原子替换；
    第二个替换失败时把已替换的文件恢复为原内容，不留半写的新旧混合状态。
    """
    paths = (
        wiki_summary_path(target, root=root),
        todo_summary_path(target, root=root),
    )
    texts = (wiki_markdown.rstrip() + "\n", todo_markdown.rstrip() + "\n")
    write_texts_atomic(dict(zip(paths, texts, strict=True)))
    return paths


def compiled_dir(*, root: Path | None = None) -> Path:
    """编译层根目录：``SiftWiki/``（旧）或 ``wiki/``（新）。

    ``SIFT_WIKI_DIR`` 可以把编译层单独放到别处（例如知识库之外的另一块盘）。
    显式传 ``root`` 时以 ``root`` 为准，方便测试与批处理。
    """
    if root is not None:
        return Path(root) / layout().wiki
    raw = os.getenv("SIFT_WIKI_DIR")
    if raw and raw.strip():
        return Path(raw).expanduser()
    return vault_path() / layout().wiki


def wiki_root() -> Path:
    """编译层根目录的别名（``SIFT_WIKI_DIR`` 优先）。"""
    return compiled_dir()


def raw_dir(*, root: Path | None = None) -> Path:
    """人类所有、sift 只读的目录：新布局 ``raw/``；旧布局暂无，返回数据根。"""
    base = data_root(root)
    return base / "raw" if layout().is_knowledge else base


def outputs_dir(*, root: Path | None = None) -> Path:
    """lint / query 等产出目录：``outputs/``（两种布局同名）。"""
    return data_root(root) / "outputs"


def compiled_page_path(relative: str, *, root: Path | None = None) -> Path:
    """编译页的绝对路径；``relative`` 形如 ``concepts/git-worktree.md``。"""
    return compiled_dir(root=root) / relative


def write_compiled_pages(
    pages: dict[str, str],
    *,
    root: Path | None = None,
    wiki_root: Path | None = None,
) -> list[Path]:
    """写入若干编译页，返回实际写入的路径列表。

    ``wiki_root`` 直接指定编译层根目录（编译流程已经解析过一次，避免再猜一次）。
    """
    base = Path(wiki_root) if wiki_root is not None else compiled_dir(root=root)
    return write_texts_atomic(
        {
            base / relative: text.rstrip() + "\n"
            for relative, text in pages.items()
        }
    )


def append_compiled_log(
    line: str, *, root: Path | None = None, wiki_root: Path | None = None
) -> Path:
    """往编译层的 ``log.md`` 追加一行变更记录。

    存在旧日志时原样读取全部内容后追加一行，再整文件原子替换；首次创建使用
    ``# 编译日志\n\n`` 表头。读取或替换失败保留旧日志（原本不存在则不创建），
    异常包含日志路径与原始原因。
    """
    base = Path(wiki_root) if wiki_root is not None else compiled_dir(root=root)
    path = base / "log.md"
    if path.is_file():
        try:
            with path.open("r", encoding="utf-8", newline="") as handle:
                existing = handle.read()
        except (OSError, UnicodeDecodeError) as exc:
            raise OSError(f"读取编译日志失败：{path}：{exc}") from exc
    else:
        existing = "# 编译日志\n\n"
    text = existing + line.rstrip() + "\n"
    try:
        return write_text_atomic(path, text)
    except OSError as exc:
        raise OSError(f"写入编译日志失败：{path}：{exc}") from exc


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
    """每日笔记目录下所有笔记，新的在前；旧版扁平布局也算进去。"""
    if root is None:
        try:
            root = vault_path()
        except SystemExit:
            return []
    daily = root / layout().sessions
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
    """把旧版 ``<每日笔记目录>/YYYY-MM-DD-<source>.md`` 搬进日期文件夹。

    目标已存在时不动旧文件（宁可留着让人自己判断），并标出原因。
    已经有日期文件夹的笔记天然不在扫描范围内。
    """
    if root is None:
        try:
            root = vault_path()
        except SystemExit:
            return []
    daily = root / layout().sessions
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
