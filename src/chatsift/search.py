"""只读本地搜索：Wiki 页面 + 每日笔记（来源页 / 会话 / 待办）。

统一入口 ``search(query, scope=..., limit=...)`` 返回 CLI JSON 契约的
``{"query", "scope", "hits", "truncated"}``；``render_text(payload)`` 给出
人类可读输出。Wiki 范围直接复用 :class:`chatsift.wiki_index.WikiIndex`，
每日范围按当前 ``vault.layout()`` 扫描三个目录（同时兼容旧布局与旧扁平
文件名），打分 / 中文二元组 / 片段规则复用 ``wiki_index`` 的私有工具函数。

只读：不写文件、不取公共操作锁、不联网、不调用模型；解析结果仅保存在
本进程内存中，按 ``(mtime_ns, size)`` 增量复用。
"""

from __future__ import annotations

import os
import re
import stat as stat_mod
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from chatsift.parse import parse_frontmatter
from chatsift.projects import canonicalize_projects, project_filter_keys
from chatsift.style import dim, info, title as style_title
from chatsift.vault import data_root, layout, wiki_root
from chatsift.wiki_index import (
    _SPLIT_RE,
    KIND_LABELS,
    WikiIndex,
    _bigrams,
    _norm,
    _norm_kind,
    _snippet,
    resolve_date_range,
)

# 限额常量集中定义，便于测试 monkeypatch。
MAX_FILE_BYTES = 512 * 1024
MAX_DAILY_FILES = 5000
MAX_LIMIT = 50
DEFAULT_LIMIT = 20
MAX_SNIPPET_CHARS = 160

SCOPES = ("wiki", "daily", "all")
SCOPE_LABELS = {"wiki": "Wiki", "daily": "每日笔记", "all": "全部"}
SEARCH_KINDS = (
    "concept",
    "entity",
    "skill",
    "synthesis",
    "session",
    "todo",
    "daily-source",
)
WIKI_KINDS = ("concept", "entity", "skill", "synthesis")

TYPE_LABELS = {
    **KIND_LABELS,
    "session": "每日笔记",
    "todo": "待办",
    "daily-source": "日汇总",
}

_DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_FILE_RE = re.compile(r"^(?P<day>\d{4}-\d{2}-\d{2})\.md$")
_FLAT_NAME_RE = re.compile(r"^(?P<day>\d{4}-\d{2}-\d{2})-(?P<source>.+)\.md$")


@dataclass(frozen=True)
class _DailyDoc:
    """一份已解析的每日 Markdown 文档（进程内缓存值）。"""

    path: str
    relative: str
    title: str
    heading: str
    kind: str
    source: str
    day: str
    updated: str
    body: str
    title_lower: str
    heading_lower: str
    relative_lower: str
    body_lower: str
    projects: tuple[str, ...] = ()


# path(绝对路径字符串) -> (mtime_ns, size, _DailyDoc)
_CACHE: dict[str, tuple[int, int, _DailyDoc]] = {}
# wiki 根字符串 -> WikiIndex（内部自带 mtime_ns + size 增量刷新）
_WIKI_INDICES: dict[str, WikiIndex] = {}


def clear_cache() -> None:
    """清空进程内解析缓存（测试或长驻调用方需要重新初始化时用）。"""
    _CACHE.clear()
    _WIKI_INDICES.clear()


def _valid_day(value: str) -> str:
    if not _DATE_DIR_RE.match(value):
        return ""
    try:
        date.fromisoformat(value)
    except ValueError:
        return ""
    return value


def _meta_str(meta: dict[str, object], key: str) -> str:
    value = meta.get(key)
    return value.strip() if isinstance(value, str) else ""


def _first_heading(body: str) -> str:
    in_fence = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line.startswith("# "):
            text = line[2:].strip()
            if text:
                return text
    return ""


def _resolve_day_source(
    path: Path, category: str
) -> tuple[str, str]:
    """从路径解析 ``day`` 与 ``source``；解析不到返回空串。"""
    if category == "sessions":
        parent = path.parent.name
        if _DATE_DIR_RE.match(parent):
            return _valid_day(parent), path.stem
        flat = _FLAT_NAME_RE.match(path.name)
        if flat:
            return _valid_day(flat.group("day")), flat.group("source")
        return "", path.stem
    matched = _DATE_FILE_RE.match(path.name)
    if matched:
        return _valid_day(matched.group("day")), ""
    return "", ""


def _read_text_prefix(path: Path, *, truncated: bool) -> str:
    """读取文件前 ``MAX_FILE_BYTES`` 字节并严格按 UTF-8 解码。

    超限时在 UTF-8 边界安全截断（只可能裁掉末尾 1–3 个不完整字节），
    其余非法字节仍抛 ``UnicodeDecodeError``。``OSError`` 原样抛出。
    """
    with open(path, "rb") as handle:
        data = handle.read(MAX_FILE_BYTES)
    if not truncated:
        return data.decode("utf-8")
    last_error: UnicodeDecodeError | None = None
    for trim in range(4):
        chunk = data[: len(data) - trim] if trim else data
        try:
            return chunk.decode("utf-8")
        except UnicodeDecodeError as exc:
            last_error = exc
            if exc.reason == "unexpected end of data" and exc.end >= len(chunk):
                continue
            raise
    assert last_error is not None  # pragma: no cover
    raise last_error


def _load_daily_doc(
    path: Path,
    *,
    absolute: str,
    relative: str,
    category: str,
    mtime_seconds: float,
    truncated: bool,
) -> _DailyDoc | None:
    """读取并解析每日文档；读取 / 解码失败返回 None（调用方不缓存坏结果）。"""
    try:
        text = _read_text_prefix(path, truncated=truncated)
    except (OSError, UnicodeDecodeError):
        return None
    meta, body = parse_frontmatter(text)
    day, source = _resolve_day_source(path, category)
    kind = {"sources": "daily-source", "sessions": "session", "todo": "todo"}[category]
    heading = _first_heading(body)
    title = _meta_str(meta, "title") or heading
    if not title:
        if kind == "session" and day and source:
            title = f"{day} {source}"
        elif kind == "todo" and day:
            title = f"{day} 待办"
        elif kind == "daily-source" and day:
            title = f"{day} 日汇总"
        else:
            title = path.stem
    updated = _meta_str(meta, "updated")
    if not updated:
        updated = datetime.fromtimestamp(mtime_seconds).date().isoformat()
    return _DailyDoc(
        path=absolute,
        relative=relative,
        title=title,
        heading=heading,
        kind=kind,
        source=source,
        day=day,
        updated=updated,
        body=body,
        title_lower=title.lower(),
        heading_lower=heading.lower(),
        relative_lower=relative.lower(),
        body_lower=body.lower(),
        projects=tuple(canonicalize_projects(meta.get("projects"))),
    )


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _iter_markdown(root: Path) -> list[Path]:
    """递归列出 ``root`` 下合规的 ``*.md``，不跟随目录软链、跳过隐藏路径。"""
    root_abs = root.absolute()
    try:
        root_resolved = root_abs.resolve()
    except OSError:
        return []
    if not root_abs.is_dir():
        return []
    found: list[Path] = []
    stack = [root_abs]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        entries.sort(key=lambda entry: entry.name)
        for entry in entries:
            name = entry.name
            if name.startswith(".") or name == ".backups":
                continue
            path = Path(entry.path)
            try:
                if entry.is_symlink():
                    if entry.is_dir(follow_symlinks=False):
                        continue
                    try:
                        target = path.resolve(strict=True)
                    except OSError:
                        continue
                    if not _within(target, root_resolved):
                        continue
                    if not target.is_file():
                        continue
                    if not name.endswith(".md"):
                        continue
                    # 仍然要求软链目标在目标目录内；存储时使用链接路径自身。
                    try:
                        path.stat()
                    except OSError:
                        continue
                    found.append(path)
                elif entry.is_dir(follow_symlinks=False):
                    stack.append(path)
                elif entry.is_file(follow_symlinks=False):
                    if name.endswith(".md"):
                        found.append(path)
            except OSError:
                continue
    return found


def _relative_posix(absolute: str, base: str) -> str:
    """``absolute`` 相对 ``base`` 的 POSIX 路径；不在其下时退回文件名。

    ``pathlib.Path.relative_to`` 在 Python 3.12 每次调用开销较大（冷启动
    2000 个文件可占数百毫秒），这里只在已规范化的绝对路径字符串上切前缀。
    """
    prefix = base if base.endswith(os.sep) else base + os.sep
    if absolute.startswith(prefix):
        return absolute[len(prefix) :].replace(os.sep, "/")
    return Path(absolute).name


def _daily_entries(
    base: Path,
) -> tuple[list[tuple[Path, str, str, int, int, float]], bool]:
    """扫描三个每日目录，返回条目列表与是否因文件数超限被截断。

    条目字段：``(path, category, absolute, mtime_ns, size, mtime_seconds)``。
    """
    current = layout()
    roots = (
        ("sources", base / current.sources),
        ("sessions", base / current.sessions),
        ("todo", base / current.todo),
    )
    entries: list[tuple[Path, str, str, int, int, float]] = []
    seen: set[str] = set()
    for category, root in roots:
        for path in _iter_markdown(root):
            absolute = str(path.absolute())
            if absolute in seen:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            if not stat_mod.S_ISREG(stat.st_mode):
                continue
            seen.add(absolute)
            entries.append(
                (path, category, absolute, stat.st_mtime_ns, stat.st_size, stat.st_mtime)
            )
    # 按 mtime 从新到旧取舍，tie 用绝对路径升序保证确定性。
    entries.sort(key=lambda item: (-item[3], item[2]))
    truncated = len(entries) > MAX_DAILY_FILES
    selected = entries[:MAX_DAILY_FILES]
    # 删除已消失 / 不再合规文件的缓存。
    for cached in list(_CACHE):
        if cached not in seen:
            _CACHE.pop(cached, None)
    return selected, truncated


def _collect_daily_docs(base: Path) -> tuple[list[_DailyDoc], bool]:
    entries, truncated = _daily_entries(base)
    base_str = str(base.absolute())
    docs: list[_DailyDoc] = []
    for path, category, absolute, mtime_ns, size, mtime_seconds in entries:
        if size > MAX_FILE_BYTES:
            truncated = True
        cached = _CACHE.get(absolute)
        if cached is not None and cached[0] == mtime_ns and cached[1] == size:
            docs.append(cached[2])
            continue
        doc = _load_daily_doc(
            path,
            absolute=absolute,
            relative=_relative_posix(absolute, base_str),
            category=category,
            mtime_seconds=mtime_seconds,
            truncated=size > MAX_FILE_BYTES,
        )
        if doc is None:
            _CACHE.pop(absolute, None)
            continue
        _CACHE[absolute] = (mtime_ns, size, doc)
        docs.append(doc)
    return docs, truncated


def _query_parts(raw: str) -> tuple[list[str], tuple[str, ...], list[str]]:
    normalized = _norm(raw)
    terms = [term for term in _SPLIT_RE.split(normalized) if term]
    terms = list(dict.fromkeys([normalized, *terms]))
    grams = _bigrams(normalized)
    needles = [normalized, *terms, *grams]
    return terms, grams, needles


def _clip_snippet(text: str) -> str:
    if len(text) > MAX_SNIPPET_CHARS:
        return text[: MAX_SNIPPET_CHARS - 1] + "…"
    return text


def _score_daily(doc: _DailyDoc, terms: list[str], grams: tuple[str, ...]) -> int:
    headings = [text for text in (doc.title_lower, doc.heading_lower) if text]
    relative = doc.relative_lower
    body = doc.body_lower
    score = 0
    for term in terms:
        if any(term in heading for heading in headings):
            score += 6
        if term in relative:
            score += 3
        if term in body:
            score += 2 + min(body.count(term) - 1, 3)
    if grams:
        gram_score = 0
        for gram in grams:
            if any(gram in heading for heading in headings):
                gram_score += 2
            elif gram in body:
                gram_score += 1
        score += min(gram_score, 8)
    return score


def normalize_search_kind(value: str | None) -> str | None:
    """规范化搜索类型：7 个规范值（大小写不敏感）+ WikiIndex 别名；空为不过滤。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    lowered = text.casefold()
    if lowered in ("session", "todo", "daily-source"):
        return lowered
    normalized = _norm_kind(text)
    if normalized in WIKI_KINDS:
        return normalized
    raise ValueError(f"未知搜索类型：{value}")


def normalize_search_source(value: str | None) -> str | None:
    """规范化单个来源过滤：去首尾空白 + casefold；空 / 纯空白视为未过滤。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text.casefold()


def _iter_filter_values(value: object) -> list[object]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, Iterable):
        return list(value)
    return [value]


def normalize_search_sources(value: str | Iterable[str] | None) -> tuple[str, ...]:
    """规范化多值来源过滤：去首尾空白 + casefold、去重保序；空白项忽略。"""
    result: list[str] = []
    seen: set[str] = set()
    for item in _iter_filter_values(value):
        key = normalize_search_source(str(item) if not isinstance(item, str) else item)
        if key is None or key in seen:
            continue
        seen.add(key)
        result.append(key)
    return tuple(result)


def normalize_search_kinds(value: str | Iterable[str] | None) -> tuple[str, ...]:
    """规范化多值类型过滤：支持 7 个规范值 / WikiIndex 别名、去重保序。"""
    result: list[str] = []
    seen: set[str] = set()
    for item in _iter_filter_values(value):
        key = normalize_search_kind(str(item) if not isinstance(item, str) else item)
        if key is None or key in seen:
            continue
        seen.add(key)
        result.append(key)
    return tuple(result)


def _matches_daily_filters(
    doc: _DailyDoc,
    date_from: date | None,
    date_to: date | None,
    source_keys: frozenset[str],
    exclude_source_keys: frozenset[str],
    kind_keys: frozenset[str],
    exclude_kind_keys: frozenset[str],
) -> bool:
    """每日文档过滤：日期取 ``day``；来源仅匹配 ``kind == "session"``。

    多值包含为 OR（命中任一即可），排除命中任一即排除；非会话文档无来源，
    不受来源包含 / 排除条件影响（来源包含启用时仍只保留会话）。
    """
    if kind_keys and doc.kind not in kind_keys:
        return False
    if exclude_kind_keys and doc.kind in exclude_kind_keys:
        return False
    source_key = doc.source.strip().casefold() if doc.kind == "session" else ""
    if source_keys:
        if doc.kind != "session" or source_key not in source_keys:
            return False
    if exclude_source_keys and doc.kind == "session" and source_key in exclude_source_keys:
        return False
    if date_from is not None or date_to is not None:
        day_text = doc.day.strip()
        if not _DATE_DIR_RE.match(day_text):
            return False
        try:
            day_value = date.fromisoformat(day_text)
        except ValueError:
            return False
        if date_from is not None and day_value < date_from:
            return False
        if date_to is not None and day_value > date_to:
            return False
    return True


def _matches_projects(
    projects: Iterable[str],
    wanted_projects: frozenset[str],
    excluded_projects: frozenset[str] = frozenset(),
) -> bool:
    keys = {item.casefold() for item in projects}
    if wanted_projects and not (keys & wanted_projects):
        return False
    if excluded_projects and (keys & excluded_projects):
        return False
    return True


def _daily_hits(
    docs: list[_DailyDoc],
    terms: list[str],
    grams: tuple[str, ...],
    wanted_projects: frozenset[str] = frozenset(),
    excluded_projects: frozenset[str] = frozenset(),
    date_from: date | None = None,
    date_to: date | None = None,
    source_keys: frozenset[str] = frozenset(),
    exclude_source_keys: frozenset[str] = frozenset(),
    kind_keys: frozenset[str] = frozenset(),
    exclude_kind_keys: frozenset[str] = frozenset(),
) -> list[dict[str, object]]:
    """先过滤再打分生成候选 hit；片段留到截断后只对最终展示条数生成。"""
    hits: list[dict[str, object]] = []
    for doc in docs:
        if not _matches_daily_filters(
            doc,
            date_from,
            date_to,
            source_keys,
            exclude_source_keys,
            kind_keys,
            exclude_kind_keys,
        ):
            continue
        if not _matches_projects(doc.projects, wanted_projects, excluded_projects):
            continue
        score = _score_daily(doc, terms, grams)
        if score <= 0:
            continue
        hits.append(
            {
                "scope": "daily",
                "path": doc.path,
                "title": doc.title,
                "kind": doc.kind,
                "source": doc.source,
                "day": doc.day,
                "updated": doc.updated,
                "score": score,
                "snippet": "",
                "projects": list(doc.projects),
            }
        )
    return hits


def _sort_hits(hits: list[dict[str, object]]) -> list[dict[str, object]]:
    """统一排序：score 降序 → day（缺失用 updated）降序 → path 升序。"""
    ordered = sorted(hits, key=lambda hit: str(hit["path"]))
    ordered.sort(
        key=lambda hit: str(hit["day"] or hit["updated"]),
        reverse=True,
    )
    ordered.sort(key=lambda hit: int(hit["score"]), reverse=True)
    return ordered


def _search_wiki(
    query: str,
    project: str | Iterable[str] | None = None,
    exclude_projects: str | Iterable[str] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    kind_keys: frozenset[str] = frozenset(),
    exclude_kind_keys: frozenset[str] = frozenset(),
) -> list[dict[str, object]]:
    wiki_kinds = tuple(kind for kind in WIKI_KINDS if kind in kind_keys)
    if kind_keys and not wiki_kinds:
        return []
    root = wiki_root()
    key = str(root)
    index = _WIKI_INDICES.get(key)
    if index is None:
        index = WikiIndex(root)
        _WIKI_INDICES[key] = index
    raw = index.search(
        query,
        limit=MAX_LIMIT,
        project=project,
        exclude_projects=exclude_projects,
        date_from=date_from,
        date_to=date_to,
        kind=wiki_kinds or None,
        exclude_kind=exclude_kind_keys or None,
    )
    hits: list[dict[str, object]] = []
    for hit in raw:
        path = (root / hit.relative).absolute()
        hits.append(
            {
                "scope": "wiki",
                "path": str(path),
                "title": hit.title,
                "kind": hit.kind,
                "source": "",
                "day": "",
                "updated": hit.updated,
                "score": int(hit.score),
                "snippet": _clip_snippet(hit.snippet),
                "projects": list(hit.projects),
            }
        )
    return hits


def _dedupe(hits: list[dict[str, object]]) -> list[dict[str, object]]:
    seen: set[str] = set()
    unique: list[dict[str, object]] = []
    for hit in hits:
        path = str(hit["path"])
        if path in seen:
            continue
        seen.add(path)
        unique.append(hit)
    return unique


def compute_filter_options(candidates: Iterable[dict[str, object]]) -> dict[str, object]:
    """发现可用过滤选项：范围 / 类型清单与候选中的类型 / 来源 / 项目计数。

    计数基于过滤后的全部候选（截断前），与 :func:`compute_facets` 一致；
    未出现的类型计数为 0，来源 / 项目按次数降序、名称升序。
    """
    candidates = list(candidates)
    facets = compute_facets(candidates)
    project_counts: dict[str, int] = {}
    for hit in candidates:
        projects = hit.get("projects") or []
        if not isinstance(projects, (list, tuple)):
            continue
        for raw in projects:
            name = str(raw).strip()
            if not name:
                continue
            project_counts[name] = project_counts.get(name, 0) + 1
    return {
        "scopes": [
            {"value": scope, "label": SCOPE_LABELS.get(scope, scope)}
            for scope in SCOPES
        ],
        "kinds": [
            {
                "value": kind,
                "label": TYPE_LABELS.get(kind, kind),
                "count": facets["kind"].get(kind, 0),
            }
            for kind in SEARCH_KINDS
        ],
        "sources": [
            {"value": name, "count": count}
            for name, count in facets["source"].items()
        ],
        "projects": [
            {"value": name, "count": count}
            for name, count in sorted(
                project_counts.items(), key=lambda item: (-item[1], item[0])
            )
        ],
    }


def search_detailed(
    query: str,
    *,
    scope: str = "all",
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    project: str | Iterable[str] | None = None,
    exclude_projects: str | Iterable[str] | None = None,
    date_from: str | date | None = None,
    date_to: str | date | None = None,
    source: str | Iterable[str] | None = None,
    exclude_source: str | Iterable[str] | None = None,
    kind: str | Iterable[str] | None = None,
    exclude_kind: str | Iterable[str] | None = None,
    include_facets: bool = False,
    include_filter_options: bool = False,
) -> tuple[dict[str, object], dict[str, object]]:
    """只读搜索，返回 ``(payload, meta)``。

    ``payload`` 与 :func:`search` 完全相同；``meta`` 是仅供内部记录器使用的
    未截断命中元信息 ``{wiki_searched, wiki_hits, daily_hits}``（``include_facets``
    为真时追加 ``facets``；``include_filter_options`` 为真时追加
    ``filter_options``）。公开 :func:`search` 仍只返回 ``payload``，JSON 契约不变。

    ``offset`` 为可选分页偏移（≥0，默认 0），在过滤、排序、去重后跳过前
    ``offset`` 条再取 ``limit`` 条；``truncated`` 仍表示当前页之后还有未显示
    候选（或触发扫描限额）。``offset=0`` 时输出与旧版逐字节一致。
    ``date_from`` / ``date_to`` 为闭区间（每日取 ``day``，Wiki 取 ``updated``）；
    ``source`` / ``kind`` / ``exclude_source`` / ``exclude_kind`` 均支持单个值或
    可迭代多值：包含条件内部为 OR、排除命中任一即排除；``source`` 仅匹配每日会话，
    ``exclude_source`` 只排除对应会话、不影响无来源的 Wiki / 日汇总 / 待办；
    ``kind`` 支持 7 个规范类型与 WikiIndex 别名；所有条件与项目筛选为 AND，
    且在打分 / 截断前生效。
    """
    base = data_root()
    if scope not in SCOPES:
        raise ValueError(f"未知搜索范围：{scope}")
    start, end = resolve_date_range(date_from, date_to)
    kind_keys = frozenset(normalize_search_kinds(kind))
    exclude_kind_keys = frozenset(normalize_search_kinds(exclude_kind))
    source_keys = frozenset(normalize_search_sources(source))
    exclude_source_keys = frozenset(normalize_search_sources(exclude_source))
    raw_query = (query or "").strip()
    try:
        wanted = int(limit)
    except (TypeError, ValueError):
        wanted = DEFAULT_LIMIT
    wanted = max(1, min(wanted, MAX_LIMIT))
    try:
        start_offset = int(offset)
    except (TypeError, ValueError):
        start_offset = 0
    start_offset = max(0, start_offset)
    page_end = start_offset + wanted
    payload: dict[str, object] = {
        "query": raw_query,
        "scope": scope,
        "hits": [],
        "truncated": False,
    }
    meta: dict[str, object] = {
        "wiki_searched": False,
        "wiki_hits": 0,
        "daily_hits": 0,
    }
    if not raw_query:
        return payload, meta

    terms, grams, needles = _query_parts(raw_query)
    candidates: list[dict[str, object]] = []
    truncated = False
    wanted_projects = project_filter_keys(project)
    excluded_projects = project_filter_keys(exclude_projects)

    if scope in ("wiki", "all"):
        meta["wiki_searched"] = True
        wiki_filter: str | list[str] | None = project if isinstance(project, (str, list, tuple, set)) else None
        wiki_exclude: str | list[str] | None = (
            exclude_projects
            if isinstance(exclude_projects, (str, list, tuple, set))
            else None
        )
        wiki_hits: list[dict[str, object]] = []
        if not source_keys:
            wiki_hits = _search_wiki(
                raw_query,
                wiki_filter,
                wiki_exclude,
                date_from=start,
                date_to=end,
                kind_keys=kind_keys,
                exclude_kind_keys=exclude_kind_keys,
            )
        meta["wiki_hits"] = len(wiki_hits)
        # WikiIndex.search 内部上限为 50（即 MAX_LIMIT）；超过本页末尾即视为截断。
        if len(wiki_hits) > page_end:
            truncated = True
        candidates.extend(wiki_hits)

    daily_docs: dict[str, _DailyDoc] = {}
    if scope in ("daily", "all"):
        docs, daily_truncated = _collect_daily_docs(base)
        if daily_truncated:
            truncated = True
        daily_hits = _daily_hits(
            docs,
            terms,
            grams,
            wanted_projects,
            excluded_projects,
            date_from=start,
            date_to=end,
            source_keys=source_keys,
            exclude_source_keys=exclude_source_keys,
            kind_keys=kind_keys,
            exclude_kind_keys=exclude_kind_keys,
        )
        meta["daily_hits"] = len(daily_hits)
        if len(daily_hits) > page_end:
            truncated = True
        daily_docs = {doc.path: doc for doc in docs}
        candidates.extend(daily_hits)

    if include_facets:
        meta["facets"] = compute_facets(candidates)
    if include_filter_options:
        meta["filter_options"] = compute_filter_options(candidates)
    ordered = _sort_hits(_dedupe(candidates))
    if len(ordered) > page_end:
        truncated = True
    selected = ordered[start_offset:page_end]
    for hit in selected:
        if hit["snippet"]:
            continue
        doc = daily_docs.get(str(hit["path"]))
        if doc is not None:
            hit["snippet"] = _clip_snippet(_snippet(doc.body, needles))
    payload["hits"] = selected
    payload["truncated"] = bool(truncated)
    return payload, meta


def search(
    query: str,
    *,
    scope: str = "all",
    limit: int = DEFAULT_LIMIT,
    project: str | Iterable[str] | None = None,
    exclude_projects: str | Iterable[str] | None = None,
    date_from: str | date | None = None,
    date_to: str | date | None = None,
    source: str | Iterable[str] | None = None,
    exclude_source: str | Iterable[str] | None = None,
    kind: str | Iterable[str] | None = None,
    exclude_kind: str | Iterable[str] | None = None,
) -> dict[str, object]:
    """只读搜索并返回 ``{"query", "scope", "hits", "truncated"}``。"""
    payload, _ = search_detailed(
        query,
        scope=scope,
        limit=limit,
        project=project,
        exclude_projects=exclude_projects,
        date_from=date_from,
        date_to=date_to,
        source=source,
        exclude_source=exclude_source,
        kind=kind,
        exclude_kind=exclude_kind,
    )
    return payload


def compute_facets(candidates: Iterable[dict[str, object]]) -> dict[str, dict[str, int]]:
    """统计过滤后的候选分面（类型 / 来源），按次数降序、名称升序输出。"""
    counts: dict[str, dict[str, int]] = {"kind": {}, "source": {}}
    for hit in candidates:
        kind = str(hit.get("kind") or "")
        if kind:
            counts["kind"][kind] = counts["kind"].get(kind, 0) + 1
        source = str(hit.get("source") or "").strip()
        if source:
            counts["source"][source] = counts["source"].get(source, 0) + 1
    return {
        group: dict(sorted(items.items(), key=lambda item: (-item[1], item[0])))
        for group, items in counts.items()
    }


def _display_filter_values(value: str | Iterable[str] | None) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for item in _iter_filter_values(value):
        text = str(item).strip()
        key = text.casefold()
        if not text or key in seen:
            continue
        seen.add(key)
        result.append(text)
    return result


def describe_search_filters(
    *,
    project: str | Iterable[str] | None = None,
    exclude_project: str | Iterable[str] | None = None,
    date_from: str | date | None = None,
    date_to: str | date | None = None,
    source: str | Iterable[str] | None = None,
    exclude_source: str | Iterable[str] | None = None,
    kind: str | Iterable[str] | None = None,
    exclude_kind: str | Iterable[str] | None = None,
) -> str:
    """生成 CLI 文本输出用的筛选摘要；无任何筛选时返回空串。"""
    start, end = resolve_date_range(date_from, date_to)
    sources = normalize_search_sources(source)
    excluded_sources = normalize_search_sources(exclude_source)
    kinds = normalize_search_kinds(kind)
    excluded_kinds = normalize_search_kinds(exclude_kind)
    parts: list[str] = []
    projects = _display_filter_values(project)
    excluded_projects = _display_filter_values(exclude_project)
    if projects:
        parts.append("项目 " + " / ".join(projects))
    if excluded_projects:
        parts.append("排除项目 " + " / ".join(excluded_projects))
    if start is not None and end is not None:
        parts.append(f"日期 {start.isoformat()} ~ {end.isoformat()}")
    elif start is not None:
        parts.append(f"日期 ≥ {start.isoformat()}")
    elif end is not None:
        parts.append(f"日期 ≤ {end.isoformat()}")
    if sources:
        parts.append("来源 " + " / ".join(sources) + "（仅每日会话）")
    if excluded_sources:
        parts.append("排除来源 " + " / ".join(excluded_sources))
    if kinds:
        parts.append("类型 " + " / ".join(TYPE_LABELS.get(kind, kind) for kind in kinds))
    if excluded_kinds:
        parts.append(
            "排除类型 " + " / ".join(TYPE_LABELS.get(kind, kind) for kind in excluded_kinds)
        )
    return " · ".join(parts)


def format_facets(facets: dict[str, object]) -> str:
    """把 :func:`compute_facets` 的结果格式化为一行可读摘要。"""
    kind_counts = facets.get("kind") if isinstance(facets, dict) else None
    source_counts = facets.get("source") if isinstance(facets, dict) else None
    parts: list[str] = []
    if isinstance(kind_counts, dict) and kind_counts:
        parts.append(
            "类型 "
            + " / ".join(
                f"{TYPE_LABELS.get(str(kind), str(kind))} {count}"
                for kind, count in kind_counts.items()
            )
        )
    if isinstance(source_counts, dict) and source_counts:
        parts.append(
            "来源 " + " / ".join(f"{name} {count}" for name, count in source_counts.items())
        )
    return " · ".join(parts)


def _scope_label(scope: str) -> str:
    return SCOPE_LABELS.get(scope, scope)


def render_text(
    payload: dict[str, object],
    *,
    filter_summary: str | None = None,
    facets: dict[str, object] | None = None,
) -> str:
    """把 :func:`search` 的 payload 渲染成人类可读文本（沿用 style / NO_COLOR）。

    ``filter_summary`` / ``facets`` 仅影响文本回显，不改变 payload 结构；
    两者均未提供时输出与旧版逐字节一致。
    """
    hits = payload.get("hits") or []
    query = str(payload.get("query") or "")
    scope = str(payload.get("scope") or "all")
    extra_lines: list[str] = []
    if filter_summary:
        extra_lines.append(dim(f"筛选：{filter_summary}"))
    if facets:
        facet_text = format_facets(facets)
        if facet_text:
            extra_lines.append(dim(f"分面：{facet_text}"))
    if not hits:
        lines = [dim(f"没有找到与「{query}」相关的内容。")]
        lines.extend(extra_lines)
        return "\n".join(lines)
    lines = [style_title(f"找到 {len(hits)} 条（范围：{_scope_label(scope)}）")]
    lines.extend(extra_lines)
    for index, hit in enumerate(hits, start=1):
        kind = str(hit.get("kind") or "")
        label = TYPE_LABELS.get(kind, kind)
        day = str(hit.get("day") or hit.get("updated") or "")
        line = (
            f"{index}. [{label}] {hit.get('title', '')} · {day} · {hit.get('path', '')}"
        )
        projects = hit.get("projects") or []
        if isinstance(projects, (list, tuple)) and projects:
            line += " · 项目：" + "、".join(str(project) for project in projects)
        lines.append(info(line))
        snippet = str(hit.get("snippet") or "")
        if snippet:
            lines.append("   " + dim(snippet))
    return "\n".join(lines)


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_DAILY_FILES",
    "MAX_FILE_BYTES",
    "MAX_LIMIT",
    "MAX_SNIPPET_CHARS",
    "clear_cache",
    "compute_facets",
    "compute_filter_options",
    "describe_search_filters",
    "format_facets",
    "normalize_search_kind",
    "normalize_search_kinds",
    "normalize_search_source",
    "normalize_search_sources",
    "render_text",
    "search",
    "search_detailed",
]
