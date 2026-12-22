"""自动维护 SiftWiki 页面的「相关页面」块。

关系来源全部可解释，不调模型：

- 显式 ``[[双链]]``（出链或反链）：权重 6；
- 共享标签：每个标签权重 3；
- 同一天沉淀（``sources`` 交集）：权重 2，只作加分，单独不够入选。

写入只动带标记的块，正文与手工写的 ``## 相关页面`` 一律不碰::

    ## 相关页面

    <!-- sift:related:start -->
    - [[concepts/x|标题]] — 共享标签：git
    <!-- sift:related:end -->

幂等：第二次跑没有变化就不写盘。覆盖前把旧文件备份到
``SiftWiki/.backups/<时间戳>/``，只保留最近 20 份（与 ``compile`` 一致）。
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from chatsift.vault import append_compiled_log
from chatsift.wiki_index import Page, WikiIndex, wikilinks

RELATED_HEADING = "## 相关页面"
BLOCK_START = "<!-- sift:related:start -->"
BLOCK_END = "<!-- sift:related:end -->"

MAX_RELATED = 5
MIN_SCORE = 3
SCORE_LINK = 6
SCORE_TAG = 3
SCORE_SOURCE = 2
MAX_BACKUPS = 20

_MANAGED_RE = re.compile(
    r"(?:\n+##[ \t]*相关页面[ \t]*\n+)?"
    r"<!--\s*sift:related:start\s*-->.*?<!--\s*sift:related:end\s*-->\s*",
    re.DOTALL,
)
_HEADING_RE = re.compile(r"^##[ \t]*相关页面[ \t]*$", re.MULTILINE)


# ---------------------------------------------------------------------------
# 关系计算
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Relation:
    """一条相关页面候选。"""

    page: Page
    score: int
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class LinkResult:
    """一次刷新结果。"""

    changed: list[str] = field(default_factory=list)
    unchanged: int = 0
    skipped: list[str] = field(default_factory=list)
    dry_run: bool = False
    remove: bool = False
    conflicts: list[str] = field(default_factory=list)


def _tag_map(tags: tuple[str, ...]) -> dict[str, str]:
    """归一化标签 -> 原样写法。"""
    return {tag.lstrip("#").strip().lower(): tag.lstrip("#").strip() for tag in tags if tag.strip()}


def _explicit_links(pages: list[Page], index: WikiIndex) -> dict[str, set[str]]:
    """解析正文（去掉自动块）里的双链，得到页 -> 目标页集合。"""
    outgoing: dict[str, set[str]] = {}
    for page in pages:
        text = _MANAGED_RE.sub("", page.text)
        targets: set[str] = set()
        for link in wikilinks(text):
            target = index.get(link, refresh=False)
            if target is not None and target.relative != page.relative:
                targets.add(target.relative)
        outgoing[page.relative] = targets
    return outgoing


def build_relations(
    index: WikiIndex | None = None, *, pages: list[Page] | None = None
) -> dict[str, list[Relation]]:
    """算出每页的相关页面，按分数从高到低，最多 ``MAX_RELATED`` 条。

    只比较「可能产生关系」的页面（有双链、共享标签或同来源）：其它页面的分数
    必然低于 ``MIN_SCORE``，跳过之后结果不变，但复杂度从 O(页数²) 降到
    「每页的候选数²」量级。
    """
    idx = index if index is not None else WikiIndex()
    if pages is None:
        pages = idx.pages()
    outgoing = _explicit_links(pages, idx)
    incoming: dict[str, set[str]] = defaultdict(set)
    for source, targets in outgoing.items():
        for target in targets:
            incoming[target].add(source)

    # 倒排索引：标签 / 来源 -> 页面路径
    by_relative = {page.relative: page for page in pages}
    tag_maps = {page.relative: _tag_map(page.tags) for page in pages}
    source_sets = {page.relative: set(page.sources) for page in pages}
    tag_owners: dict[str, set[str]] = defaultdict(set)
    source_owners: dict[str, set[str]] = defaultdict(set)
    for page in pages:
        for key in tag_maps[page.relative]:
            tag_owners[key].add(page.relative)
        for source in dict.fromkeys(page.sources):
            source_owners[source].add(page.relative)

    result: dict[str, list[Relation]] = {}
    for page in pages:
        relative = page.relative
        page_tags = tag_maps[relative]
        page_sources = source_sets[relative]
        linked_ids = outgoing[relative] | incoming.get(relative, set())
        candidate_ids: set[str] = set(linked_ids)
        for key in page_tags:
            candidate_ids |= tag_owners[key]
        for source in page_sources:
            candidate_ids |= source_owners[source]
        candidate_ids.discard(relative)

        # 先只算分数，排序后给前 MAX_RELATED 个补原因，避免给所有候选建对象
        scored: list[tuple[int, str]] = []
        for other_id in candidate_ids:
            score = 0
            if other_id in linked_ids:
                score += SCORE_LINK
            score += SCORE_TAG * len(page_tags.keys() & tag_maps[other_id].keys())
            if page_sources & source_sets[other_id]:
                score += SCORE_SOURCE
            if score >= MIN_SCORE:
                scored.append((score, other_id))
        if not scored:
            continue
        scored.sort(key=lambda item: (-item[0], item[1]))

        relations: list[Relation] = []
        for score, other_id in scored[:MAX_RELATED]:
            other = by_relative[other_id]
            other_tags = tag_maps[other_id]
            shared_keys = sorted(page_tags.keys() & other_tags.keys())
            same_sources = sorted(page_sources & source_sets[other_id])
            reasons: list[str] = []
            if other_id in linked_ids:
                reasons.append("互链")
            if shared_keys:
                reasons.append("共享标签：" + "、".join(other_tags[key] for key in shared_keys))
            if same_sources:
                shown = "、".join(same_sources[:2])
                reasons.append(f"同来自 {shown}" + (" 等" if len(same_sources) > 2 else ""))
            relations.append(Relation(page=other, score=score, reasons=tuple(reasons)))
        result[relative] = relations
    return result


# ---------------------------------------------------------------------------
# 文本改写
# ---------------------------------------------------------------------------


def _link_target(page: Page) -> str:
    return page.relative[: -len(".md")] if page.relative.endswith(".md") else page.relative


def render_block(relations: list[Relation]) -> str:
    """渲染标记块（不含标题）。"""
    lines = [BLOCK_START]
    for relation in relations:
        reason = " · ".join(relation.reasons)
        lines.append(f"- [[{_link_target(relation.page)}|{relation.page.title}]] — {reason}")
    lines.append(BLOCK_END)
    return "\n".join(lines)


def apply_relations(
    text: str,
    relations: list[Relation],
    *,
    remove: bool = False,
) -> tuple[str, str]:
    """把相关页面块写进页面文本。

    返回 ``(新文本, 状态)``，状态是 ``updated`` / ``unchanged`` / ``manual``。
    页面已有手工写的 ``## 相关页面`` 而没有标记块时返回 ``manual``，原样不动。
    """
    stripped, count = _MANAGED_RE.subn("", text)
    if count == 0:
        if _HEADING_RE.search(text) or BLOCK_START in text:
            return text, "manual"
        stripped = text

    base = stripped.rstrip()
    if remove or not relations:
        new_text = base + "\n" if base else ""
    else:
        block = render_block(relations)
        new_text = f"{base}\n\n{RELATED_HEADING}\n\n{block}\n" if base else f"{RELATED_HEADING}\n\n{block}\n"
    return new_text, "updated" if new_text != text else "unchanged"


# ---------------------------------------------------------------------------
# 备份
# ---------------------------------------------------------------------------


def _backup(root: Path, relatives: list[str], stamp: str) -> list[Path]:
    backups: list[Path] = []
    for relative in relatives:
        source = root / relative
        if not source.is_file():
            continue
        target = root / ".backups" / stamp / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        backups.append(target)
    return backups


def _prune_backups(root: Path, keep: int = MAX_BACKUPS) -> None:
    folder = root / ".backups"
    if not folder.is_dir():
        return
    stamps = sorted(path for path in folder.iterdir() if path.is_dir())
    for old in stamps[:-keep]:
        shutil.rmtree(old, ignore_errors=True)


def _atomic_write(path: Path, text: str) -> None:
    """同目录临时文件写完后原子替换，沿用原文件权限位并在失败时清理临时文件。"""
    fd, staging_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    staging = Path(staging_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        try:
            mode = stat.S_IMODE(path.stat().st_mode)
        except FileNotFoundError:
            mask = os.umask(0)
            os.umask(mask)
            mode = 0o666 & ~mask
        os.chmod(staging, mode)
        os.replace(staging, path)
    except BaseException:
        staging.unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def refresh(
    root: Path | None = None,
    *,
    dry_run: bool = False,
    remove: bool = False,
) -> LinkResult:
    """刷新全部页面的相关页面块。"""
    index = WikiIndex(root)
    pages = index.pages()
    base = index.root
    relations = build_relations(index, pages=pages)

    changes: list[tuple[str, str, str]] = []
    unchanged = 0
    skipped: list[str] = []
    for page in pages:
        new_text, status = apply_relations(
            page.text, relations.get(page.relative, []), remove=remove
        )
        if status == "manual":
            skipped.append(page.relative)
            continue
        if status == "unchanged":
            unchanged += 1
            continue
        changes.append((page.relative, page.text, new_text))

    result = LinkResult(
        changed=[relative for relative, _, _ in changes],
        unchanged=unchanged,
        skipped=skipped,
        dry_run=dry_run,
        remove=remove,
    )
    if not changes or dry_run:
        return result

    conflicts: list[str] = []
    final_changes: list[tuple[str, str]] = []
    for relative, baseline, new_text in changes:
        path = base / relative
        try:
            latest = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            conflicts.append(f"{relative}（已删除）")
            continue
        except (OSError, UnicodeDecodeError):
            conflicts.append(f"{relative}（读取失败）")
            continue

        if latest != baseline:
            new_text, status = apply_relations(
                latest, relations.get(relative, []), remove=remove
            )
            if status == "manual":
                skipped.append(relative)
                continue
            if status == "unchanged":
                unchanged += 1
                continue
        final_changes.append((relative, new_text))

    result = LinkResult(
        changed=[relative for relative, _ in final_changes],
        unchanged=unchanged,
        skipped=skipped,
        dry_run=dry_run,
        remove=remove,
        conflicts=conflicts,
    )
    if not final_changes:
        return result

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    _backup(base, [relative for relative, _ in final_changes], stamp)
    for relative, new_text in final_changes:
        _atomic_write(base / relative, new_text)
    _prune_backups(base)

    action = "移除" if remove else "更新"
    append_compiled_log(
        f"- {datetime.now():%Y-%m-%d %H:%M} · link · {action} {len(final_changes)} 页的相关页面",
        root=base.parent,
    )
    return result
