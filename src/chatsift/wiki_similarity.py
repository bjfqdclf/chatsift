"""找出标题不同、内容相近的 Wiki 页候选（实验性，纯本地只读）。

输入是 ``WikiIndex.pages()`` 已经加载好的页面列表，输出最多 5 对候选及
可解释的相似依据；不调用模型、不联网、不写文件，也不修改任何页面。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations

from chatsift.wiki_index import Page

MAX_CANDIDATES = 5
GENERIC_TAG_RATIO = 0.2
GENERIC_TAG_LIMIT = 50
BODY_OVERLAP_THRESHOLD = 0.3
BODY_SIGNAL_MIN = 0.05
MIN_BODY_TOKENS = 3
SMALL_LIBRARY = 300

_TERM_RE = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")


def _terms(text: str) -> set[str]:
    """英文 / 数字按词切，中文按二元组切；全部转小写。"""
    terms: set[str] = set()
    for chunk in _TERM_RE.findall((text or "").lower()):
        if chunk[0].isascii():
            if len(chunk) > 1:
                terms.add(chunk)
        elif len(chunk) == 1:
            terms.add(chunk)
        else:
            terms.update(chunk[i : i + 2] for i in range(len(chunk) - 1))
    return terms


def _norm_title(title: str) -> str:
    return re.sub(r"\s+", " ", (title or "").strip().lower())


def _norm_tag(tag: str) -> str:
    return (tag or "").strip().lower().lstrip("#")


def _norm_source(source: str) -> str:
    return (source or "").strip().replace("\\", "/")


def _norm_link(link: str) -> str:
    value = (link or "").strip().lower()
    if value.startswith("siftwiki/"):
        value = value[len("siftwiki/") :]
    return value


def _jaccard(left: set[str], right: set[str]) -> float:
    if len(left) < MIN_BODY_TOKENS or len(right) < MIN_BODY_TOKENS:
        return 0.0
    union = left | right
    if not union:
        return 0.0
    return len(left & right) / len(union)


def _is_generic(count: int, total: int, ratio: float, limit: int) -> bool:
    return count > total * ratio or count > limit


@dataclass(frozen=True)
class Signals:
    """一对候选页的逐项相似依据。"""

    shared_tags: tuple[str, ...] = ()
    shared_sources: tuple[str, ...] = ()
    title_overlap: tuple[str, ...] = ()
    body_overlap: float = 0.0
    shared_links: tuple[str, ...] = ()

    @property
    def active(self) -> tuple[str, ...]:
        """命中的独立相似信号类别。"""
        names: list[str] = []
        if self.shared_tags:
            names.append("共享标签")
        if self.shared_sources:
            names.append("共同来源")
        if self.title_overlap:
            names.append("标题词重合")
        if self.body_overlap >= BODY_SIGNAL_MIN:
            names.append("正文重合度")
        if self.shared_links:
            names.append("共同双链")
        return tuple(names)

    def describe(self) -> str:
        """报告 / 终端展示用的一句话依据。"""
        parts: list[str] = []
        if self.shared_tags:
            parts.append("共享标签 " + "、".join(self.shared_tags))
        if self.shared_sources:
            parts.append("共同来源 " + "、".join(self.shared_sources))
        if self.title_overlap:
            parts.append("标题词重合 " + "、".join(self.title_overlap))
        if self.body_overlap > 0:
            parts.append(f"正文重合度 {self.body_overlap:.2f}")
        if self.shared_links:
            parts.append("共同双链 " + "、".join(self.shared_links))
        return "；".join(parts) if parts else "无明显依据"

    def as_dict(self) -> dict:
        return {
            "shared_tags": list(self.shared_tags),
            "shared_sources": list(self.shared_sources),
            "title_overlap": list(self.title_overlap),
            "body_overlap": round(self.body_overlap, 4),
            "shared_links": list(self.shared_links),
        }


@dataclass(frozen=True)
class NearDuplicate:
    """一对异名近义候选页。"""

    left: str
    right: str
    left_title: str
    right_title: str
    score: float
    signals: Signals

    def to_dict(self) -> dict:
        return {
            "left": self.left,
            "right": self.right,
            "left_title": self.left_title,
            "right_title": self.right_title,
            "score": round(self.score, 4),
            "signals": self.signals.as_dict(),
        }


@dataclass(frozen=True)
class _Features:
    page: Page
    norm_title: str
    tags: frozenset[str]
    sources: frozenset[str]
    title_terms: frozenset[str]
    body_terms: frozenset[str]
    links: frozenset[str]


def _generic_tags(pages: list[Page], ratio: float, limit: int) -> set[str]:
    counts: dict[str, int] = {}
    for page in pages:
        for tag in {_norm_tag(item) for item in page.tags if _norm_tag(item)}:
            counts[tag] = counts.get(tag, 0) + 1
    return {
        tag
        for tag, count in counts.items()
        if _is_generic(count, len(pages), ratio, limit)
    }


def _features(page: Page, generic_tags: set[str]) -> _Features:
    return _Features(
        page=page,
        norm_title=_norm_title(page.title),
        tags=frozenset(
            tag
            for tag in (_norm_tag(item) for item in page.tags)
            if tag and tag not in generic_tags
        ),
        sources=frozenset(
            source for source in (_norm_source(item) for item in page.sources) if source
        ),
        title_terms=frozenset(_terms(page.title)),
        body_terms=frozenset(_terms(page.body)),
        links=frozenset(link for link in (_norm_link(item) for item in page.links) if link),
    )


def _candidate_pairs(features: list[_Features], total: int) -> list[tuple[int, int]]:
    if total <= SMALL_LIBRARY:
        return list(combinations(range(total), 2))

    # 大库用倒排索引生成候选对；出现过于频繁的词不拿来配对，控制复杂度
    inverted: dict[tuple[str, str], list[int]] = {}
    limit = max(1, int(total * GENERIC_TAG_RATIO))
    for position, item in enumerate(features):
        buckets: dict[str, set[str]] = {
            "tag": set(item.tags),
            "source": set(item.sources),
            "title": set(item.title_terms),
            "link": set(item.links),
            "body": set(item.body_terms),
        }
        for kind, values in buckets.items():
            for value in values:
                inverted.setdefault((kind, value), []).append(position)

    pairs: set[tuple[int, int]] = set()
    for (kind, _value), positions in inverted.items():
        if kind == "body" and len(positions) > limit:
            continue
        if len(positions) < 2:
            continue
        for left, right in combinations(sorted(set(positions)), 2):
            pairs.add((left, right))
    return sorted(pairs)


def _score(signals: Signals) -> float:
    return round(
        2.0 * len(signals.shared_tags)
        + 2.0 * len(signals.shared_sources)
        + 1.5 * len(signals.title_overlap)
        + 4.0 * signals.body_overlap
        + 1.0 * len(signals.shared_links),
        6,
    )


def find_near_duplicates(
    pages: list[Page],
    *,
    max_candidates: int | None = None,
    generic_tag_ratio: float | None = None,
    generic_tag_limit: int | None = None,
    body_overlap_threshold: float | None = None,
) -> list[NearDuplicate]:
    """返回按综合相似度降序排列的异名近义页候选（最多 ``max_candidates`` 对）。"""
    max_candidates = MAX_CANDIDATES if max_candidates is None else max_candidates
    generic_tag_ratio = GENERIC_TAG_RATIO if generic_tag_ratio is None else generic_tag_ratio
    generic_tag_limit = GENERIC_TAG_LIMIT if generic_tag_limit is None else generic_tag_limit
    body_overlap_threshold = (
        BODY_OVERLAP_THRESHOLD
        if body_overlap_threshold is None
        else body_overlap_threshold
    )
    if max_candidates <= 0 or len(pages) < 2:
        return []

    ordered = sorted(pages, key=lambda page: page.relative)
    total = len(ordered)
    generic = _generic_tags(ordered, generic_tag_ratio, generic_tag_limit)
    features = [_features(page, generic) for page in ordered]

    ranked: list[NearDuplicate] = []
    for left_index, right_index in _candidate_pairs(features, total):
        left = features[left_index]
        right = features[right_index]
        if left.page.relative == right.page.relative:
            continue
        if left.norm_title == right.norm_title:
            continue
        signals = Signals(
            shared_tags=tuple(sorted(left.tags & right.tags)),
            shared_sources=tuple(sorted(left.sources & right.sources)),
            title_overlap=tuple(sorted(left.title_terms & right.title_terms)),
            body_overlap=_jaccard(set(left.body_terms), set(right.body_terms)),
            shared_links=tuple(sorted(left.links & right.links)),
        )
        if len(signals.active) < 2 and signals.body_overlap <= body_overlap_threshold:
            continue
        ranked.append(
            NearDuplicate(
                left=left.page.relative,
                right=right.page.relative,
                left_title=left.page.title,
                right_title=right.page.title,
                score=_score(signals),
                signals=signals,
            )
        )

    ranked.sort(key=lambda item: (-item.score, item.left, item.right))
    return ranked[:max_candidates]
