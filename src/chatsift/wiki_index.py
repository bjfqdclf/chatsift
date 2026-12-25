"""SiftWiki 本地索引：把编译层页面读进内存，提供词法检索与双链查询。

只读：不写文件、不调模型、不依赖 MCP，供 ``sift mcp`` 以及其他前端复用。

页面布局由 ``compile.py`` 保证：

```text
wiki/
├── concepts/*.md    # 概念
├── entities/*.md    # 实体（人 / 工具 / 机构 / 论文）
├── skills/*.md      # 可复用流程
├── synthesis/*.md   # 跨来源结论
├── index.md         # 跳过
└── log.md           # 跳过
```

frontmatter 至少含 ``title`` / ``type`` / ``updated``，正文用 ``## 一句话`` /
``## 要点`` / ``## 常见问题`` 组织，页间以 ``[[页面名]]`` 互链。

检索是纯词法的：标签精确匹配、标题 / 路径 / 正文子串、中文二元组兜底。
不引入向量库，也不额外调用任何模型。
"""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from chatsift.parse import parse_frontmatter
from chatsift.projects import canonicalize_projects, project_filter_keys
from chatsift.vault import compiled_dir

ALLOWED_PREFIXES = ("concepts/", "entities/", "skills/", "synthesis/")
SKIP_FILES = {"index.md", "log.md"}
BACKUP_DIR = ".backups"

_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
_SPLIT_RE = re.compile(r"[\s,，、;；]+")
_CJK_RE = re.compile(r"[\u3400-\u9fff]")

KIND_ALIASES = {
    "concept": "concept",
    "concepts": "concept",
    "概念": "concept",
    "entity": "entity",
    "entities": "entity",
    "实体": "entity",
    "skill": "skill",
    "skills": "skill",
    "技能": "skill",
    "synthesis": "synthesis",
    "syntheses": "synthesis",
    "合成": "synthesis",
    "综合": "synthesis",
    "other": "other",
    "其他": "other",
}

# 类型的展示顺序与中文名；只给非空类型出统计
KIND_ORDER = ("concept", "entity", "skill", "synthesis", "other")
KIND_LABELS = {
    "concept": "概念",
    "entity": "实体",
    "skill": "技能",
    "synthesis": "合成",
    "other": "其他",
}

MAX_SNIPPET_WIDTH = 60


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------


def wiki_root() -> Path:
    """编译层根目录：``SIFT_WIKI_DIR`` 优先，否则 ``$SIFT_VAULT/SiftWiki``。"""
    raw = os.getenv("SIFT_WIKI_DIR")
    if raw:
        return Path(raw).expanduser()
    return compiled_dir()


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Page:
    """一页编译结果。"""

    relative: str
    title: str
    kind: str
    tags: tuple[str, ...]
    updated: str
    sources: tuple[str, ...]
    text: str
    body: str
    links: tuple[str, ...]
    projects: tuple[str, ...] = ()

    @property
    def stem(self) -> str:
        return Path(self.relative).stem

    @property
    def folder(self) -> str:
        return str(Path(self.relative).parent).replace("\\", "/")


@dataclass(frozen=True)
class SearchHit:
    """一条检索结果。"""

    relative: str
    title: str
    kind: str
    tags: tuple[str, ...]
    updated: str
    score: int
    snippet: str
    projects: tuple[str, ...] = ()


@dataclass(frozen=True)
class Links:
    """一页的关系网：出链 / 反链 / 来源日页。"""

    page: Page
    out: tuple[Page, ...] = ()
    back: tuple[Page, ...] = ()
    sources: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()


@dataclass(frozen=True)
class Stats:
    """索引概览。"""

    total: int
    concepts: int
    skills: int
    entities: int = 0
    syntheses: int = 0
    tags: tuple[tuple[str, int], ...] = ()
    latest: str = ""

    def kind_counts(self) -> dict[str, int]:
        """非零类型 → 页数，按 ``KIND_ORDER`` 排序。"""
        counts = {
            "concept": self.concepts,
            "entity": self.entities,
            "skill": self.skills,
            "synthesis": self.syntheses,
        }
        return {kind: counts[kind] for kind in KIND_ORDER if counts.get(kind)}

    def kind_text(self) -> str:
        """``概念 4 / 技能 5`` 这样的一行摘要。"""
        return " / ".join(
            f"{KIND_LABELS.get(kind, kind)} {count}"
            for kind, count in self.kind_counts().items()
        )


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def _norm(value: str) -> str:
    return value.strip().lower().lstrip("#")


def _norm_kind(value: object) -> str:
    return KIND_ALIASES.get(str(value or "").strip().lower(), "")


_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_filter_date(value: str | date | None, *, label: str = "日期") -> date | None:
    """解析过滤日期：仅接受真实 ``YYYY-MM-DD`` 字符串或 ``date`` 对象。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise ValueError(f"{label}必须是 YYYY-MM-DD：{value}")
    text = value.strip()
    if not _DATE_ONLY_RE.match(text):
        raise ValueError(f"{label}必须是 YYYY-MM-DD：{value}")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{label}无效：{value}") from exc


def resolve_date_range(
    date_from: str | date | None,
    date_to: str | date | None,
) -> tuple[date | None, date | None]:
    """规范化起止日期并校验顺序（闭区间，null 表示开放端）。"""
    start = parse_filter_date(date_from, label="起始日期")
    end = parse_filter_date(date_to, label="结束日期")
    if start is not None and end is not None and start > end:
        raise ValueError(f"起始日期不能晚于结束日期：{start.isoformat()} > {end.isoformat()}")
    return start, end


def _kind_filter_set(value: str | Iterable[str] | None) -> set[str]:
    """把单个或多值 kind 规范化为集合；未知值 / 空值忽略（沿用旧版宽松语义）。"""
    if value is None:
        return set()
    items = [value] if isinstance(value, str) else list(value)
    result: set[str] = set()
    for item in items:
        normalized = _norm_kind(item)
        if normalized:
            result.add(normalized)
    return result


def _as_tuple(value: object) -> tuple[str, ...]:
    """frontmatter 里的 tags / sources 可能是列表，也可能是逗号分隔字符串。"""
    if isinstance(value, list):
        return tuple(str(item).strip() for item in value if str(item).strip())
    if isinstance(value, str) and value.strip():
        return tuple(part.strip() for part in _SPLIT_RE.split(value) if part.strip())
    return ()


def _bigrams(text: str) -> tuple[str, ...]:
    """中文按字符二元组切；英文 / 数字按词切。返回去重后的片段。"""
    text = _norm(text)
    grams: list[str] = []
    for token in _SPLIT_RE.split(text):
        if not token:
            continue
        if _CJK_RE.search(token):
            chars = [c for c in token if not c.isspace()]
            grams.extend(chars[i] + chars[i + 1] for i in range(len(chars) - 1))
        elif len(token) > 1:
            grams.append(token)
    return tuple(dict.fromkeys(grams))


def wikilinks(text: str) -> tuple[str, ...]:
    """提取 ``[[目标]]`` / ``[[目标|别名]]`` / ``[[目标#标题]]`` 里的目标，去重保序。"""
    targets = (match.group(1).strip() for match in _WIKILINK_RE.finditer(text))
    return tuple(dict.fromkeys(target for target in targets if target))


def _snippet(body: str, needles: list[str], width: int = MAX_SNIPPET_WIDTH) -> str:
    """取命中位置前后一段，避免把整页塞给模型。"""
    flat = re.sub(r"\s+", " ", body).strip()
    if not flat:
        return ""
    lower = flat.lower()
    pos = -1
    for needle in needles:
        if not needle:
            continue
        pos = lower.find(needle.lower())
        if pos >= 0:
            break
    if pos < 0:
        return flat[: width * 2] + ("…" if len(flat) > width * 2 else "")
    start = max(0, pos - width)
    end = min(len(flat), pos + width)
    text = flat[start:end].strip()
    return ("…" if start > 0 else "") + text + ("…" if end < len(flat) else "")


# ---------------------------------------------------------------------------
# 索引
# ---------------------------------------------------------------------------


class WikiIndex:
    """编译层页面的内存索引，按 mtime_ns + size + 内容摘要增量刷新。"""

    def __init__(self, root: Path | None = None):
        self._root = Path(root) if root is not None else None
        self._pages: dict[str, Page] = {}
        self._files: dict[str, tuple[int, int]] = {}
        self._digests: dict[str, str] = {}

    @property
    def root(self) -> Path:
        if self._root is None:
            self._root = wiki_root()
        return self._root

    # -- 刷新 ---------------------------------------------------------

    def _scan(self) -> dict[str, tuple[int, int]]:
        """stat 一遍被索引页面，返回 ``relative -> (mtime_ns, size)``。"""
        root = self.root
        if not root.is_dir():
            return {}
        found: dict[str, tuple[int, int]] = {}
        for path in root.rglob("*.md"):
            try:
                relative = path.relative_to(root).as_posix()
            except ValueError:
                continue
            if relative.startswith(f"{BACKUP_DIR}/") or relative in SKIP_FILES:
                continue
            if not relative.startswith(ALLOWED_PREFIXES):
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            found[relative] = (stat.st_mtime_ns, stat.st_size)
        return found

    def _digests_for(
        self, found: dict[str, tuple[int, int]]
    ) -> dict[str, str]:
        """为扫描到的页面读取字节并计算 SHA-256 摘要；读失败的文件从扫描结果剔除。"""
        digests: dict[str, str] = {}
        for relative in list(found):
            try:
                data = (self.root / relative).read_bytes()
            except OSError:
                found.pop(relative, None)
                continue
            digests[relative] = hashlib.sha256(data).hexdigest()
        return digests

    def _signature(
        self, found: dict[str, tuple[int, int]], digests: dict[str, str]
    ) -> tuple[str, tuple[tuple[str, int, int, str], ...]]:
        """把扫描结果折成只读快照签名：根路径 + 按相对路径排序的文件戳与内容摘要。"""
        entries = tuple(
            (relative, stamp[0], stamp[1], digests[relative])
            for relative, stamp in sorted(found.items())
        )
        return (str(self.root), entries)

    def _scan_with_digests(
        self,
    ) -> tuple[dict[str, tuple[int, int]], dict[str, str]]:
        found = self._scan()
        digests = self._digests_for(found)
        return found, digests

    def snapshot(self) -> tuple[str, tuple[tuple[str, int, int, str], ...]]:
        """只读快照签名：扫描文件戳并摘要页面字节，不解析页面、不更新索引、不构建图。

        摘要用于覆盖同 ``mtime_ns`` 且同大小的手工改写。
        """
        found, digests = self._scan_with_digests()
        return self._signature(found, digests)

    def refresh_with_signature(self) -> tuple[str, tuple[tuple[str, int, int, str], ...]]:
        """刷新索引并返回本次扫描的快照签名；刷新与签名共用同一次目录扫描与摘要。"""
        found, digests = self._scan_with_digests()
        for relative in list(self._pages):
            if relative not in found:
                self._pages.pop(relative, None)
        for relative, stamp in found.items():
            if (
                self._files.get(relative) == stamp
                and self._digests.get(relative) == digests[relative]
                and relative in self._pages
            ):
                continue
            page = self._load(relative)
            if page is None:
                self._pages.pop(relative, None)
            else:
                self._pages[relative] = page
        self._files = found
        self._digests = digests
        return self._signature(found, digests)

    def refresh(self) -> None:
        """扫描一遍目录与页面摘要，只重读新增或改动的页面。"""
        self.refresh_with_signature()

    def _load(self, relative: str) -> Page | None:
        path = self.root / relative
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return None
        meta, body = parse_frontmatter(text)
        kind = _norm_kind(meta.get("type")) or "other"
        title = str(meta.get("title") or Path(relative).stem).strip()
        links = wikilinks(text)
        return Page(
            relative=relative,
            title=title,
            kind=kind,
            tags=_as_tuple(meta.get("tags")),
            updated=str(meta.get("updated") or "").strip(),
            sources=_as_tuple(meta.get("sources")),
            text=text,
            body=body,
            links=tuple(link for link in links if link),
            projects=tuple(canonicalize_projects(meta.get("projects"))),
        )

    # -- 查询 ---------------------------------------------------------

    def pages(self, *, refresh: bool = True) -> list[Page]:
        if refresh:
            self.refresh()
        return sorted(self._pages.values(), key=lambda page: page.relative)

    def get(self, ref: str, *, refresh: bool = True) -> Page | None:
        """按 ``concepts/x.md``、``x`` 或 ``[[x]]`` 取页；越界或不存在返回 None。

        ``refresh=False`` 用于批量解析双链：调用方已经 ``pages()`` / ``refresh()`` 过，
        不必为每个链接重扫一遍目录（否则退化成 O(页数 × 链接数) 次 stat）。
        """
        if refresh:
            self.refresh()
        key = _clean_ref(ref)
        if not key:
            return None
        if key in self._pages:
            return self._pages[key]
        # 只给文件名时：先按 stem，再按标题；多条同名时优先 concepts/。
        wanted = Path(key).stem.lower()
        candidates = [
            page
            for page in self._pages.values()
            if page.stem.lower() == wanted or page.title.lower() == wanted
        ]
        if not candidates:
            return None
        order = {kind: position for position, kind in enumerate(KIND_ORDER)}
        candidates.sort(
            key=lambda page: (order.get(page.kind, len(order)), page.relative)
        )
        return candidates[0]

    def listing(self, *, kind: str | None = None, tag: str | None = None) -> list[Page]:
        self.refresh()
        kind_filter = _norm_kind(kind) if kind else ""
        tag_filter = _norm(tag) if tag else ""
        result = []
        for page in self._pages.values():
            if kind_filter and page.kind != kind_filter:
                continue
            if tag_filter and tag_filter not in {_norm(t) for t in page.tags}:
                continue
            result.append(page)
        return sorted(result, key=lambda page: (page.kind, page.relative))

    def search(
        self,
        query: str,
        *,
        tags: list[str] | None = None,
        kind: str | Iterable[str] | None = None,
        exclude_kind: str | Iterable[str] | None = None,
        limit: int = 8,
        project: str | Iterable[str] | None = None,
        exclude_projects: str | Iterable[str] | None = None,
        date_from: str | date | None = None,
        date_to: str | date | None = None,
    ) -> list[SearchHit]:
        """词法检索：标签 > 标题 > 路径 > 正文，中文用二元组兜底。

        ``kind`` / ``exclude_kind`` 支持单个值或可迭代多值（包含 OR、排除任一）；
        ``project`` 支持单个名称或名称列表（OR 匹配）；``exclude_projects`` 命中的
        任何项目会被排除。过滤在打分与 ``limit`` 截断之前执行，按大小写不敏感精确匹配。
        ``date_from`` / ``date_to`` 按 ``updated`` 前 10 位（``YYYY-MM-DD``）闭区间
        过滤；日期缺失或非法的页面在启用日期过滤时被排除，且校验失败抛 ``ValueError``。
        """
        start, end = resolve_date_range(date_from, date_to)
        self.refresh()
        raw = (query or "").strip()
        if not raw:
            return []
        normalized = _norm(raw)
        terms = [term for term in _SPLIT_RE.split(normalized) if term]
        terms = list(dict.fromkeys([normalized, *terms]))
        grams = _bigrams(normalized)
        tag_filter = {_norm(tag) for tag in (tags or []) if tag}
        kind_filter = _kind_filter_set(kind)
        exclude_kind_filter = _kind_filter_set(exclude_kind)
        wanted_projects = project_filter_keys(project)
        excluded_projects = project_filter_keys(exclude_projects)
        date_filter_active = start is not None or end is not None

        hits: list[SearchHit] = []
        for page in self._pages.values():
            if kind_filter and page.kind not in kind_filter:
                continue
            if exclude_kind_filter and page.kind in exclude_kind_filter:
                continue
            if date_filter_active:
                prefix = (page.updated or "")[:10]
                if not _DATE_ONLY_RE.match(prefix):
                    continue
                try:
                    page_date = date.fromisoformat(prefix)
                except ValueError:
                    continue
                if start is not None and page_date < start:
                    continue
                if end is not None and page_date > end:
                    continue
            page_projects = {item.casefold() for item in page.projects}
            if wanted_projects and not (page_projects & wanted_projects):
                continue
            if excluded_projects and (page_projects & excluded_projects):
                continue
            page_tags = {_norm(tag) for tag in page.tags}
            if tag_filter and not (tag_filter & page_tags):
                continue
            title = page.title.lower()
            relative = page.relative.lower()
            body = page.body.lower()
            tag_text = " ".join(page_tags)

            score = 0
            for term in terms:
                if term in page_tags:
                    score += 8
                elif tag_text and (term in tag_text or tag_text in term):
                    score += 3
                if term in title:
                    score += 6
                if term in relative:
                    score += 3
                if term in body:
                    score += 2 + min(body.count(term) - 1, 3)

            if grams:
                gram_score = 0
                for gram in grams:
                    if gram in title:
                        gram_score += 2
                    elif gram in body or gram in tag_text:
                        gram_score += 1
                score += min(gram_score, 8)

            if score <= 0:
                continue
            hits.append(
                SearchHit(
                    relative=page.relative,
                    title=page.title,
                    kind=page.kind,
                    tags=page.tags,
                    updated=page.updated,
                    score=score,
                    snippet=_snippet(page.body, [normalized, *terms, *grams]),
                    projects=page.projects,
                )
            )

        hits.sort(key=lambda hit: (-hit.score, hit.relative))
        return hits[: max(1, min(limit, 50))]

    def links(self, ref: str) -> Links | None:
        """一页的出链、反链与来源日页；页面不存在返回 None。"""
        page = self.get(ref)
        if page is None:
            return None
        out: list[Page] = []
        missing: list[str] = []
        for link in page.links:
            target = self.get(link, refresh=False)
            if target is not None and target.relative != page.relative:
                out.append(target)
            elif target is None:
                missing.append(link)

        wanted = page.stem.lower()
        back = sorted(
            (
                candidate
                for candidate in self._pages.values()
                if candidate.relative != page.relative
                and any(link.split("/")[-1].lower() == wanted for link in candidate.links)
            ),
            key=lambda candidate: candidate.relative,
        )
        return Links(
            page=page,
            out=tuple(dict.fromkeys(out)),
            back=tuple(back),
            sources=page.sources,
            missing=tuple(dict.fromkeys(missing)),
        )

    def recent(
        self,
        *,
        days: int = 7,
        limit: int = 20,
        today: date | None = None,
    ) -> list[Page]:
        """最近 ``days`` 天内更新的页面，新的在前。"""
        self.refresh()
        anchor = today or date.today()
        earliest = anchor - timedelta(days=max(days, 0))
        fresh: list[tuple[date, Page]] = []
        for page in self._pages.values():
            try:
                stamp = date.fromisoformat(page.updated[:10])
            except (ValueError, TypeError):
                continue
            if stamp >= earliest:
                fresh.append((stamp, page))
        fresh.sort(key=lambda item: (item[0], item[1].relative), reverse=True)
        return [page for _, page in fresh[: max(1, limit)]]

    def stats(self) -> Stats:
        """页数、类型分布、标签频次与最新更新日。"""
        self.refresh()
        pages = list(self._pages.values())
        counter: dict[str, int] = {}
        for page in pages:
            for tag in page.tags:
                key = tag.lstrip("#")
                if key:
                    counter[key] = counter.get(key, 0) + 1
        tags = tuple(sorted(counter.items(), key=lambda item: (-item[1], item[0])))
        latest = max((page.updated for page in pages if page.updated), default="")
        def count(kind: str) -> int:
            return sum(1 for page in pages if page.kind == kind)

        return Stats(
            total=len(pages),
            concepts=count("concept"),
            skills=count("skill"),
            entities=count("entity"),
            syntheses=count("synthesis"),
            tags=tags,
            latest=latest,
        )


def _clean_ref(ref: str) -> str:
    """把用户 / 模型给的各种写法收敛成索引里的相对路径。"""
    text = (ref or "").strip()
    if not text:
        return ""
    if text.startswith("[[") and text.endswith("]]"):
        text = text[2:-2]
    text = text.split("|", 1)[0].split("#", 1)[0].strip()
    if text.startswith("SiftWiki/"):
        text = text[len("SiftWiki/") :]
    text = text.lstrip("/")
    if not text:
        return ""
    if ".." in Path(text).parts:
        return ""
    if not text.endswith(".md"):
        text += ".md"
    return text
