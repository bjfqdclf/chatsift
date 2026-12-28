"""MCP 服务：把 SiftWiki 只读地暴露给 Claude Code / Codex / OpenCode / Gemini CLI / Antigravity。

设计原则：

- 只读。工具不写文件，「沉淀」仍走 ``sift digest`` → ``sift compile`` 的策展流程。
- 先检索再读页。工具描述里明确告诉模型检索顺序，避免它臆造页面路径。
- 只依赖 ``wiki_index``，协议层不碰文件系统细节，方便单测与将来换前端。

入口：

```bash
sift mcp serve                     # stdio（agent 自己拉起进程）
sift mcp serve --transport http    # Streamable HTTP，默认 127.0.0.1:8765/mcp
```
"""

from __future__ import annotations

import hmac
import json
import os
import re
from pathlib import Path

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from chatsift import config, ingest as wiki_ingest, kb, package_version, search as search_mod
from chatsift.vault import data_root, wiki_root
from chatsift.wiki_index import Page, SearchHit, WikiIndex

SERVER_NAME = "chatsift-wiki"
SERVER_VERSION = package_version()

DEFAULT_HTTP_HOST = "127.0.0.1"
DEFAULT_HTTP_PORT = 8765
DEFAULT_HTTP_PATH = "/mcp"

READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

INSTRUCTIONS = """\
SiftWiki 是用户从日常 AI 对话里沉淀下来的知识页（Obsidian）：
概念（concept）、实体（entity）、技能（skill）、跨来源合成（synthesis）。

使用方式：
1. 先用 wiki_search 按关键词 / 标签检索，不要凭空猜页面路径；
2. 命中后用 wiki_read 读整页；需要顺着关系走时用 wiki_links；
3. 回答时保留页面里的可执行细节（命令、参数、版本），并用 `[[相对路径]]` 标注出处；
4. 检索不到就直说没有沉淀，不要编造；
5. 回溯每日会话 / 日汇总 / 待办，或按日期 / 来源 / 类型 / 项目搜索时用 sift_search；
   命中 Wiki 页的相对路径可直接交给 wiki_read；查询不写入日志或遥测；
6. sift_search 可传 format="json" 获取结构化结果、include_facets=true 查看分面计数与
   可过滤选项、offset 翻页；资源 siftsearch://filters 列出可选过滤值。

所有工具都是只读的，不会修改用户的笔记。
"""


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------


def _tags_text(tags: tuple[str, ...]) -> str:
    return "、".join(tags) if tags else "无标签"


def _format_hit(rank: int, hit: SearchHit) -> str:
    meta = (
        f"   {hit.kind} · {_tags_text(hit.tags)} · 更新 {hit.updated or '未知'}"
        f" · 匹配度 {hit.score}"
    )
    if hit.projects:
        meta += " · 项目：" + "、".join(hit.projects)
    lines = [
        f"{rank}. `{hit.relative}` — {hit.title}",
        meta,
    ]
    if hit.snippet:
        lines.append(f"   {hit.snippet}")
    return "\n".join(lines)


def _format_page_line(page: Page) -> str:
    return (
        f"- `{page.relative}` — {page.title}"
        f"（{page.kind} · {_tags_text(page.tags)} · 更新 {page.updated or '未知'}）"
    )


_SIFT_SEARCH_EMPTY_QUERY = "查询不能为空，请提供搜索关键词。"
_SIFT_SEARCH_NO_CONFIG = (
    "当前未配置知识库，无法搜索。请先设置 SIFT_HOME（或 SIFT_VAULT）后重试。"
)
_SIFT_SEARCH_READ_FAILED = "搜索失败：读取知识库时出错，请检查访问权限后重试。"
_NEWLINES_RE = re.compile(r"[\r\n]+")


def _merge_search_filter(single: str | None, many: list[str] | None) -> list[str] | None:
    """把单值与多值过滤合并为包含列表，保持传入顺序；空则返回 None。"""
    merged: list[str] = []
    if single is not None:
        merged.append(single)
    if many:
        merged.extend(many)
    return merged or None


def _normalize_date_arg(value: str | None) -> str | None:
    """空白日期参数视为未提供，不启用日期过滤。"""
    if value is None:
        return None
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _single_line(value: object) -> str:
    """把标题 / 来源中的换行折叠为单个空格。"""
    return _NEWLINES_RE.sub(" ", str(value or ""))


def _display_search_path(
    hit: dict[str, object],
    data_root: Path,
    wiki_root: Path,
) -> str:
    """命中路径转相对路径（Wiki 相对 wiki 根、每日相对数据根），失败回退文件名。"""
    raw_path = str(hit.get("path") or "").strip()
    if not raw_path:
        return ""
    root = wiki_root if str(hit.get("scope") or "") == "wiki" else data_root
    relative: Path | None = None
    try:
        relative = Path(os.path.abspath(raw_path)).relative_to(
            Path(os.path.abspath(str(root)))
        )
    except (OSError, ValueError, RuntimeError):
        relative = None
    if relative is not None:
        relative_text = relative.as_posix()
        if (
            relative_text
            and relative_text != "."
            and not relative.is_absolute()
            and ".." not in relative.parts
        ):
            return relative_text
    return Path(raw_path).name


def _format_sift_search_hit(
    rank: int,
    hit: dict[str, object],
    *,
    data_root: Path,
    wiki_root: Path,
) -> str:
    """格式化单条 sift_search 命中（固定格式、逐字节确定）。"""
    scope = str(hit.get("scope") or "")
    kind = str(hit.get("kind") or "")
    label = search_mod.TYPE_LABELS.get(kind, kind)
    title = _single_line(hit.get("title"))
    if scope == "wiki":
        updated = str(hit.get("updated") or "").strip()
        date_part = f"更新 {updated or '未知'}"
    else:
        day = str(hit.get("day") or "").strip() or str(hit.get("updated") or "").strip()
        date_part = day or "未知日期"
    path_text = _display_search_path(hit, data_root, wiki_root)
    lines = [f"{rank}. [{label}] {title} · {date_part} · {path_text}"]

    meta_parts: list[str] = []
    source = _single_line(hit.get("source")).strip()
    if source:
        meta_parts.append(f"来源：{source}")
    projects = hit.get("projects") or []
    if isinstance(projects, (list, tuple)) and projects:
        meta_parts.append("项目：" + "、".join(str(project) for project in projects))
    meta_parts.append(f"匹配度 {int(hit.get('score') or 0)}")
    lines.append("   " + " · ".join(meta_parts))
    snippet = str(hit.get("snippet") or "")
    if snippet:
        lines.append(f"   {snippet}")
    return "\n".join(lines)


def _format_sift_search_result(
    payload: dict[str, object],
    *,
    data_root: Path,
    wiki_root: Path,
    filter_summary: str,
    limit: int,
    offset: int = 0,
    facets: dict[str, object] | None = None,
    filter_options: dict[str, object] | None = None,
) -> str:
    """格式化 sift_search 的完整返回文本。

    ``offset=0`` 且不带分面时与 P0 文本逐字节一致；后续页与分面只追加提示。
    """
    query = str(payload.get("query") or "")
    scope = str(payload.get("scope") or "all")
    hits = payload.get("hits") or []
    if not isinstance(hits, list):
        hits = []
    if not hits:
        suffix = (
            "可以换更短的关键词，或放宽日期 / 来源 / 类型 / 项目筛选再试。"
            if filter_summary
            else "可以换更短的关键词再试。"
        )
        return f"没有找到与「{query}」相关的内容。" + suffix
    scope_label = search_mod.SCOPE_LABELS.get(scope, scope)
    if offset > 0:
        lines = [
            f"找到 {len(hits)} 条（范围：{scope_label}，从第 {offset + 1} 条开始）："
        ]
    else:
        lines = [f"找到 {len(hits)} 条（范围：{scope_label}）："]
    if filter_summary:
        lines.append(f"筛选：{filter_summary}")
    if facets:
        kind_counts = facets.get("kind")
        source_counts = facets.get("source")
        if isinstance(kind_counts, dict):
            if kind_counts:
                parts = [
                    f"{search_mod.TYPE_LABELS.get(str(kind), str(kind))} {count}"
                    for kind, count in kind_counts.items()
                ]
            else:
                parts = []
            lines.append("分面·类型：" + ("、".join(parts) if parts else "无"))
        if isinstance(source_counts, dict):
            if source_counts:
                parts = [f"{name} {count}" for name, count in source_counts.items()]
            else:
                parts = []
            lines.append("分面·来源：" + ("、".join(parts) if parts else "无"))
    if filter_options:
        projects = filter_options.get("projects") or []
        if isinstance(projects, list) and projects:
            project_parts = [
                f"{item.get('value')} {item.get('count')}"
                for item in projects
                if isinstance(item, dict)
            ]
        else:
            project_parts = []
        lines.append(
            "过滤选项·项目：" + ("、".join(project_parts) if project_parts else "无")
        )
    if payload.get("truncated"):
        if offset > 0:
            lines.append(
                f"结果已截断：当前从第 {offset + 1} 条起显示 {len(hits)} 条"
                f"（limit={limit}，最多 50），下一页可传 offset={offset + len(hits)}。"
            )
        else:
            lines.append(
                f"结果已截断：仅显示前 {limit} 条，可提高 limit（最多 50）或收窄筛选范围。"
            )
    lines.append("")
    for index, hit in enumerate(hits, start=1):
        if isinstance(hit, dict):
            lines.append(
                _format_sift_search_hit(
                    offset + index,
                    hit,
                    data_root=data_root,
                    wiki_root=wiki_root,
                )
            )
    return "\n".join(lines)


def _sift_search_hit_dict(
    rank: int,
    hit: dict[str, object],
    *,
    data_root: Path,
    wiki_root: Path,
) -> dict[str, object]:
    """把搜索层命中转成脱敏的结构化 JSON 命中。"""
    kind = str(hit.get("kind") or "")
    day = str(hit.get("day") or "").strip()
    updated = str(hit.get("updated") or "").strip()
    projects = hit.get("projects") or []
    if not isinstance(projects, (list, tuple)):
        projects = []
    return {
        "rank": rank,
        "scope": str(hit.get("scope") or ""),
        "kind": kind,
        "label": search_mod.TYPE_LABELS.get(kind, kind),
        "title": _single_line(hit.get("title")).strip(),
        "path": _display_search_path(hit, data_root, wiki_root),
        "date": day or updated or "",
        "day": day,
        "updated": updated,
        "source": _single_line(hit.get("source")).strip(),
        "projects": [str(project) for project in projects],
        "score": int(hit.get("score") or 0),
        "snippet": str(hit.get("snippet") or ""),
    }


def _build_sift_search_json(
    payload: dict[str, object],
    *,
    data_root: Path,
    wiki_root: Path,
    filter_summary: str,
    limit: int,
    offset: int,
    facets: dict[str, object] | None = None,
    filter_options: dict[str, object] | None = None,
) -> dict[str, object]:
    """构造 sift_search 的结构化 JSON 返回，保证无绝对路径。"""
    raw_hits = payload.get("hits") or []
    if not isinstance(raw_hits, list):
        raw_hits = []
    hits = [
        _sift_search_hit_dict(
            offset + index,
            hit,
            data_root=data_root,
            wiki_root=wiki_root,
        )
        for index, hit in enumerate(raw_hits, start=1)
        if isinstance(hit, dict)
    ]
    truncated = bool(payload.get("truncated"))
    result: dict[str, object] = {
        "query": str(payload.get("query") or ""),
        "scope": str(payload.get("scope") or "all"),
        "limit": limit,
        "offset": offset,
        "returned": len(hits),
        "truncated": truncated,
        "next_offset": offset + len(hits) if truncated and hits else None,
        "filter_summary": filter_summary,
        "hits": hits,
    }
    if facets is not None:
        result["facets"] = facets
    if filter_options is not None:
        result["filter_options"] = filter_options
    return result


def _not_found(ref: str) -> str:
    return (
        f"未找到页面 `{ref}`。先用 wiki_search 检索关键词，"
        "再用返回的相对路径调用 wiki_read。"
    )


# ---------------------------------------------------------------------------
# 服务器
# ---------------------------------------------------------------------------


def _todo_mcp_line(item, *, with_day: bool = False) -> str:
    parts = [f"- [ ] {item.text}"]
    if item.priority:
        parts.append(f"优先级：{item.priority}")
    if item.source:
        parts.append(f"来源：{item.source}")
    if item.project:
        parts.append(f"项目：{item.project}")
    if with_day:
        parts.append(f"日期：{item.day}")
    if item.duplicate_days:
        parts.append(f"另见：{'、'.join(item.duplicate_days)}")
    parts.append(f"[原待办]({item.file.as_posix()})")
    return "｜".join(parts)


def create_server(index: WikiIndex | None = None) -> MCPServer:
    """构造带工具 / 资源 / 提示的 MCP 服务器。

    ``index`` 为空时按 ``SIFT_WIKI_DIR`` 或 ``$SIFT_VAULT/SiftWiki`` 取根目录，
    根目录在第一次调用工具时才解析，构造阶段不会读盘。
    """
    idx = index if index is not None else WikiIndex()
    default_scope = config.mcp_search_default_scope()
    default_limit = config.mcp_search_default_limit()
    server = MCPServer(
        SERVER_NAME,
        title="ChatSift Wiki",
        version=SERVER_VERSION,
        instructions=INSTRUCTIONS,
        log_level="WARNING",
    )

    # -- 工具 ---------------------------------------------------------

    @server.tool(
        name="wiki_search",
        title="检索 SiftWiki",
        description=(
            "按关键词、标签、页面类型、项目名或更新日期检索用户的 SiftWiki（概念 / 实体 / 技能 / 合成页）。"
            "返回相对路径、标题、类型、标签、项目、更新日期与命中片段。"
            "不知道有什么页面时先调用它；可用 kind 限定 concept / entity / skill / synthesis，"
            "可用 project 按项目名精确过滤；projects 可传多个项目（任一命中），"
            "exclude_projects 可排除指定项目；date_from / date_to 按 updated 更新日期"
            "闭区间过滤（YYYY-MM-DD，可只传一端）。"
        ),
        annotations=READ_ONLY,
    )
    def wiki_search(
        query: str,
        tags: list[str] | None = None,
        kind: str | None = None,
        limit: int = 8,
        project: str | None = None,
        projects: list[str] | None = None,
        exclude_projects: list[str] | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> str:
        wanted: list[str] = []
        if project:
            wanted.append(project)
        if projects:
            wanted.extend(projects)
        try:
            hits = idx.search(
                query,
                tags=tags,
                kind=kind,
                limit=limit,
                project=wanted or None,
                exclude_projects=exclude_projects,
                date_from=date_from,
                date_to=date_to,
            )
        except ValueError as exc:
            return f"日期过滤参数无效：{exc}"
        if not hits:
            filtered = any(
                (tags, kind, wanted, exclude_projects, date_from, date_to)
            )
            suffix = "可以换更短的关键词，或去掉标签 / 类型 / 项目 / 日期过滤再试。" if filtered else (
                "可以换更短的关键词，或去掉标签 / 类型过滤再试。"
            )
            return f"没有找到与「{query}」相关的页面。" + suffix
        header = f"找到 {len(hits)} 页（相关度从高到低）："
        return "\n".join([header, *(_format_hit(i, hit) for i, hit in enumerate(hits, 1))])

    @server.tool(
        name="sift_search",
        title="只读搜索 Wiki 与每日笔记",
        description=(
            "只读搜索用户的 SiftWiki 编译页与每日笔记：检索范围为 SiftWiki 编译页"
            "（概念 / 实体 / 技能 / 合成）与每日 / 会话 / 日汇总 / 待办，等价于 sift search 的只读 MCP 入口。"
            f"scope 默认 {default_scope}（wiki 仅 Wiki 编译页 / daily 仅每日笔记 / all 合并去重）；"
            f"limit 默认 {default_limit}、上限 50；offset 为分页偏移（默认 0，用 next_offset 翻页）；"
            "format 为 text（默认文本）或 json（结构化：含 updated / day / source / projects / score / snippet / next_offset）；"
            "include_facets=true 追加分面计数（kind / source）与当前可过滤选项 filter_options；"
            "date_from / date_to 为 YYYY-MM-DD 闭区间（可只传一端，"
            "每日按 day、Wiki 按 updated）；source / sources 按来源过滤每日会话（单值 + 多值 OR），"
            "exclude_sources 排除；kind / kinds 按类型过滤（concept / entity / skill / synthesis / "
            "session / todo / daily-source，单值 + 多值 OR），exclude_kinds 排除；"
            "project / projects 按项目过滤（单值 + 多值 OR），exclude_projects 排除。"
            "不同类别之间为 AND，包含多值内部为 OR，排除命中任一即排除；"
            "所有过滤都在打分与 limit 截断之前生效。"
            "返回相对路径（Wiki 相对 wiki 根，如 concepts/x.md，可直接交给 wiki_read；"
            "每日相对数据根，如 raw/sessions/... / raw/todo/... / wiki/sources/...）、"
            "中文类型、日期、来源、项目、匹配度与片段。"
            "只读、本地、不调模型、不联网、不写盘、不写日志 / 遥测 / gap_pilot；"
            "raw/sessions 等会话与待办原文可能包含敏感信息，仅在用户已授权的本地 agent 会话中使用，"
            "回复引用时保留出处。只要整理后的 Wiki 结论时可继续用 wiki_search。"
        ),
        annotations=READ_ONLY,
    )
    def sift_search(
        query: str,
        scope: str = default_scope,
        limit: int = default_limit,
        offset: int = 0,
        format: str = "text",
        include_facets: bool = False,
        date_from: str | None = None,
        date_to: str | None = None,
        source: str | None = None,
        sources: list[str] | None = None,
        exclude_sources: list[str] | None = None,
        kind: str | None = None,
        kinds: list[str] | None = None,
        exclude_kinds: list[str] | None = None,
        project: str | None = None,
        projects: list[str] | None = None,
        exclude_projects: list[str] | None = None,
    ) -> str:
        cleaned = str(query or "").strip()
        if not cleaned:
            return _SIFT_SEARCH_EMPTY_QUERY
        if scope not in ("wiki", "daily", "all"):
            return f"搜索范围无效：{scope}（可选 wiki / daily / all）。"
        if (
            not isinstance(limit, int)
            or isinstance(limit, bool)
            or limit < 1
            or limit > 50
        ):
            return "limit 需在 1–50 之间。"
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return "offset 需为 ≥0 的整数。"
        if format not in ("text", "json"):
            return "format 只能为 text 或 json。"
        wanted_sources = _merge_search_filter(source, sources)
        wanted_kinds = _merge_search_filter(kind, kinds)
        wanted_projects = _merge_search_filter(project, projects)
        start_date = _normalize_date_arg(date_from)
        end_date = _normalize_date_arg(date_to)
        try:
            search_kwargs = dict(
                scope=scope,
                limit=limit,
                project=wanted_projects,
                exclude_projects=exclude_projects,
                date_from=start_date,
                date_to=end_date,
                source=wanted_sources,
                exclude_source=exclude_sources,
                kind=wanted_kinds,
                exclude_kind=exclude_kinds,
            )
            meta: dict[str, object] = {}
            if offset == 0 and not include_facets:
                payload = search_mod.search(cleaned, **search_kwargs)
            else:
                payload, meta = search_mod.search_detailed(
                    cleaned,
                    offset=offset,
                    include_facets=include_facets,
                    include_filter_options=include_facets,
                    **search_kwargs,
                )
            filter_summary = search_mod.describe_search_filters(
                project=wanted_projects,
                exclude_project=exclude_projects,
                date_from=start_date,
                date_to=end_date,
                source=wanted_sources,
                exclude_source=exclude_sources,
                kind=wanted_kinds,
                exclude_kind=exclude_kinds,
            )
            base = data_root()
            wiki = wiki_root()
        except ValueError as exc:
            return f"搜索参数无效：{exc}"
        except SystemExit:
            return _SIFT_SEARCH_NO_CONFIG
        except OSError:
            return _SIFT_SEARCH_READ_FAILED
        facets = meta.get("facets") if include_facets else None
        filter_options = meta.get("filter_options") if include_facets else None
        if not isinstance(facets, dict):
            facets = None
        if not isinstance(filter_options, dict):
            filter_options = None
        if format == "json":
            structured = _build_sift_search_json(
                payload,
                data_root=base,
                wiki_root=wiki,
                filter_summary=filter_summary,
                limit=limit,
                offset=offset,
                facets=facets,
                filter_options=filter_options,
            )
            return json.dumps(structured, ensure_ascii=False, indent=2)
        return _format_sift_search_result(
            payload,
            data_root=base,
            wiki_root=wiki,
            filter_summary=filter_summary,
            limit=limit,
            offset=offset,
            facets=facets,
            filter_options=filter_options,
        )

    @server.tool(
        name="wiki_read",
        title="读取 SiftWiki 页面",
        description=(
            "读取 SiftWiki 某一页的完整 Markdown（含 frontmatter）。"
            "path 可写 `concepts/x.md`、`x` 或 `[[x]]`；只接受 wiki_search / wiki_list 返回的路径。"
        ),
        annotations=READ_ONLY,
    )
    def wiki_read(path: str) -> str:
        page = idx.get(path)
        if page is None:
            return _not_found(path)
        return page.text.rstrip()

    @server.tool(
        name="wiki_list",
        title="列出 SiftWiki 页面",
        description=(
            "列出 SiftWiki 的全部页面，可按类型（concept / entity / skill / synthesis）或标签过滤。"
            "适合先了解知识库覆盖范围，再决定搜什么。"
        ),
        annotations=READ_ONLY,
    )
    def wiki_list(kind: str | None = None, tag: str | None = None) -> str:
        pages = idx.listing(kind=kind, tag=tag)
        if not pages:
            filters = []
            if kind:
                filters.append(f"类型 {kind}")
            if tag:
                filters.append(f"标签 {tag}")
            suffix = f"（过滤：{' / '.join(filters)}）" if filters else ""
            return f"没有匹配的页面{suffix}。"
        stats = idx.stats()
        header = (
            f"SiftWiki 共 {stats.total} 页"
            f"（{stats.kind_text() or '空'}），当前列出 {len(pages)} 页："
        )
        return "\n".join([header, *(_format_page_line(page) for page in pages)])

    @server.tool(
        name="wiki_links",
        title="查看页面关系",
        description=(
            "查看某页的双链关系：它引用了哪些页面（出链）、哪些页面引用了它（反链），"
            "以及它来自哪几天的 DailySiftWiki。需要顺着知识脉络扩展阅读时使用。"
        ),
        annotations=READ_ONLY,
    )
    def wiki_links(path: str) -> str:
        links = idx.links(path)
        if links is None:
            return _not_found(path)

        def block(title: str, items: list[str]) -> list[str]:
            return [f"## {title}", *(items or ["（无）"]), ""]

        lines = [f"页面：`{links.page.relative}` — {links.page.title}", ""]
        lines += block("出链（本页引用）", [f"- `{p.relative}` — {p.title}" for p in links.out])
        lines += block("反链（引用本页）", [f"- `{p.relative}` — {p.title}" for p in links.back])
        lines += block("来源", [f"- {source}" for source in links.sources])
        if links.missing:
            lines += block("悬空链接", [f"- {link}" for link in links.missing])
        return "\n".join(lines).rstrip()

    @server.tool(
        name="wiki_recent",
        title="最近更新的页面",
        description="列出最近 N 天内更新的 SiftWiki 页面，新的在前。适合了解近期沉淀了什么。",
        annotations=READ_ONLY,
    )
    def wiki_recent(days: int = 7, limit: int = 20) -> str:
        pages = idx.recent(days=days, limit=limit)
        if not pages:
            return f"最近 {days} 天内没有更新过页面。"
        header = f"最近 {days} 天更新了 {len(pages)} 页（新的在前）："
        return "\n".join(
            [
                header,
                *(
                    f"- `{page.relative}` — {page.title}（更新 {page.updated or '未知'}）"
                    for page in pages
                ),
            ]
        )

    @server.tool(
        name="wiki_ingest_preview",
        title="只读预览 raw/ 原文摄入",
        description=(
            "只读预览 raw/ 下待摄入原文（等价于 sift ingest --dry-run --json），不调模型、不写盘。"
            "逐篇读取隔离：非 UTF-8、不可读、已删除或过大的原文只作为该篇失败展示，其余照常列出；"
            "不会修改 raw/、wiki/ 或生成失败报告。"
        ),
        annotations=READ_ONLY,
    )
    def wiki_ingest_preview(detect_encoding: bool = False) -> str:
        try:
            result = wiki_ingest.ingest(
                dry_run=True,
                detect_encoding=detect_encoding,
            )
        except wiki_ingest.IngestError as exc:
            return f"无法预览原文摄入：{exc}"
        if not result.items:
            return "raw/ 下没有可预览的原文。"
        labels = {"new": "新增", "changed": "有更新", "unchanged": "未变化"}
        lines = [
            f"原文摄入预览：共 {len(result.items)} 篇，"
            f"失败 {len(result.errors)} 篇（dry-run，不调模型）"
        ]
        for item in result.items:
            if item.error:
                lines.append(f"- [失败] `{item.relative}` — {item.error}")
            else:
                label = labels.get(item.status, item.status)
                lines.append(
                    f"- [{label}] `{item.relative}` → 提示词 {item.prompt_chars:,} 字符"
                )
        return "\n".join(lines)

    @server.tool(
        name="sift_todo_list",
        title="列出跨天未完成待办",
        description=(
            "只读列出最近窗口内（默认 14 天，可配置）未勾选的跨天待办（等价于 sift todo list）。"
            "可传 days 覆盖窗口、priority 过滤优先级、high_only 只看高优、group_by 按 day / week / month / source / project 分组、"
            "dedupe 跨天去重；不修改 raw/ 待办文件，不调模型。"
        ),
        annotations=READ_ONLY,
    )
    def sift_todo_list(
        days: int | None = None,
        priority: str | None = None,
        high_only: bool | None = None,
        group_by: str | None = None,
        dedupe: bool | None = None,
    ) -> str:
        root = idx.root
        base = root.parent if root.name in ("wiki", "SiftWiki") else root
        todo = base / "raw" / "todo"
        if not todo.is_dir():
            legacy = base / "DailySiftTODO"
            if legacy.is_dir():
                todo = legacy
        settings = kb.load_todo_settings(todo)
        window = days if days is not None else settings.window_days
        if window < 1 or window > 366:
            return "窗口天数需在 1–366 之间。"
        effective_priority = priority.strip() if priority is not None else settings.priority
        effective_high = settings.high_only if high_only is None else high_only
        effective_group = group_by or settings.group_by
        if effective_group not in kb.TODO_GROUPINGS:
            return "group_by 只能是 day / week / month / source / project。"
        effective_dedupe = settings.dedupe if dedupe is None else dedupe
        items = kb.scan_open_todos(
            todo,
            days=window,
            priority=effective_priority,
            high_only=effective_high,
            dedupe=effective_dedupe,
            pinned=settings.pinned,
        )
        if not items:
            return f"最近 {window} 天没有未完成的待办。"
        lines = [f"最近 {window} 天未完成待办共 {len(items)} 条（按 {effective_group} 分组）："]
        if effective_group != "day":
            groups: dict[str, list] = {}
            for item in items:
                if effective_group == "source":
                    label = item.source or "未标注来源"
                elif effective_group == "project":
                    label = item.project or "未标注项目"
                else:
                    label = kb._todo_period_label(item.day, effective_group)
                groups.setdefault(label, []).append(item)
            pinned = [item for item in items if item.pinned]
            if pinned:
                lines.append("## 置顶")
                lines.extend(_todo_mcp_line(item, with_day=True) for item in pinned)
            for label, members in groups.items():
                rest = [item for item in members if not item.pinned]
                if not rest:
                    continue
                lines.append(f"## {label}")
                for item in rest:
                    lines.append(_todo_mcp_line(item, with_day=True))
        else:
            pinned = [item for item in items if item.pinned]
            rest = [item for item in items if not item.pinned]
            if pinned:
                lines.append("## 置顶")
                lines.extend(_todo_mcp_line(item, with_day=True) for item in pinned)
            current = None
            for item in rest:
                if item.day != current:
                    current = item.day
                    lines.append(f"## {item.day}")
                lines.append(_todo_mcp_line(item))
        return "\n".join(lines)

    # -- 资源 ---------------------------------------------------------

    @server.resource(
        "siftwiki://index",
        name="SiftWiki 索引",
        description="按类型分组的全部页面清单，等价于 SiftWiki/index.md 的实时版本。",
        mime_type="text/markdown",
    )
    def wiki_index_resource() -> str:
        stats = idx.stats()
        lines = [
            "# SiftWiki 索引",
            "",
            f"共 {stats.total} 页（{stats.kind_text() or '空'}）"
            + (f"，最近更新 {stats.latest}。" if stats.latest else "。"),
        ]
        groups = (
            ("concept", "概念"),
            ("entity", "实体"),
            ("skill", "技能"),
            ("synthesis", "合成"),
            ("other", "其他"),
        )
        for kind, label in groups:
            pages = idx.listing(kind=kind)
            if not pages:
                continue
            lines.extend(["", f"## {label}", ""])
            lines.extend(_format_page_line(page) for page in pages)
        return "\n".join(lines).rstrip()

    @server.resource(
        "sifttodo://list",
        name="跨天未完成待办",
        description="最近窗口内未勾选待办列表，等价于 sift todo list 的只读版本。",
        mime_type="text/markdown",
    )
    def todo_list_resource() -> str:
        return sift_todo_list()

    @server.resource(
        "siftsearch://filters",
        name="sift_search 过滤选项与模板",
        description=(
            "sift_search 可用的范围 / 类型 / 过滤参数、分面与分页用法、返回字段说明；"
            "实际计数请调用 sift_search(format=\"json\", include_facets=true)。"
        ),
        mime_type="text/markdown",
    )
    def sift_search_filters_resource() -> str:
        current_scope = config.mcp_search_default_scope()
        current_limit = config.mcp_search_default_limit()
        scope_lines = [
            f"- `{scope}`：{search_mod.SCOPE_LABELS.get(scope, scope)}"
            for scope in search_mod.SCOPES
        ]
        kind_lines = [
            f"- `{kind}`：{search_mod.TYPE_LABELS.get(kind, kind)}"
            for kind in search_mod.SEARCH_KINDS
        ]
        lines = [
            "# sift_search 过滤选项与搜索模板",
            "",
            f"默认值：`scope={current_scope}`、`limit={current_limit}`（可用 `sift mcp defaults` 查看或修改）。",
            "",
            "## scope",
            "",
            *scope_lines,
            "",
            "## kind / kinds",
            "",
            *kind_lines,
            "",
            "## 过滤参数",
            "",
            "- 日期：`date_from` / `date_to`（YYYY-MM-DD 闭区间，每日按 `day`、Wiki 按 `updated`）",
            "- 来源：`source` / `sources`（匹配每日会话来源，多值 OR）、`exclude_sources`",
            "- 类型：`kind` / `kinds`（多值 OR）、`exclude_kinds`",
            "- 项目：`project` / `projects`（多值 OR）、`exclude_projects`",
            "- 分页：`offset`（默认 0）+ `limit`（1–50）；JSON 返回 `next_offset`，非空即还有下一页",
            "- 结构化输出：`format=\"json\"`；`include_facets=true` 追加 `facets` 与 `filter_options`",
            "",
            "## 模板",
            "",
            "```json",
            '{',
            '  "query": "关键词",',
            '  "scope": "all",',
            '  "limit": 8,',
            '  "offset": 0,',
            '  "format": "json",',
            '  "include_facets": true',
            '}',
            "```",
            "",
            "结果只包含相对路径（Wiki 相对 wiki 根、每日相对数据根），不写盘、不调模型、不写日志或遥测。",
        ]
        return "\n".join(lines)

    # -- 提示 ---------------------------------------------------------

    @server.prompt(
        name="sift_wiki_lookup",
        title="在 SiftWiki 中查资料",
        description="生成一段提示词：让 agent 先检索 SiftWiki，再按页面内容作答并标注出处。",
    )
    def sift_wiki_lookup(topic: str) -> str:
        return (
            f"请先调用 wiki_search 检索「{topic}」，必要时用 wiki_read 读取相关页面，"
            "然后基于 SiftWiki 的内容回答。\n\n"
            "要求：\n"
            "- 保留命令、参数、版本号等可执行细节，不要概括掉；\n"
            "- 用 `[[相对路径]]` 标注每条结论的出处；\n"
            "- 如果 SiftWiki 里没有相关内容，直说没有沉淀，不要编造；\n"
            "- 可以顺带用 wiki_links 找相关页面补充上下文。"
        )

    @server.prompt(
        name="sift_search_template",
        title="用 sift_search 回溯 Wiki 与每日会话",
        description=(
            "生成一段提示词：按范围 / 日期 / 来源 / 类型 / 项目调用 sift_search，"
            "需要结构化结果时分页并读取分面，最后按返回的相对路径标注出处。"
        ),
    )
    def sift_search_template(topic: str, scope: str = "all") -> str:
        return (
            f"请先用 sift_search 检索「{topic}」（建议 scope={scope}），"
            "需要按日期、来源、类型或项目收窄时传入对应过滤参数；"
            "结果较多时用 format=\"json\"、include_facets=true 与 offset 分页，"
            "根据 next_offset 继续翻页，不要遗漏后续页。\n\n"
            "要求：\n"
            "- Wiki 命中返回的相对路径可直接交给 wiki_read 读全文；\n"
            "- 每日会话 / 日汇总 / 待办命中保留其相对路径与日期作为出处；\n"
            "- 保留命令、参数、版本号等可执行细节，不要概括掉；\n"
            "- 引用时保留出处，不要编造未检索到的内容；\n"
            "- 每日原文可能包含敏感信息，仅在本地响应中使用；查询本身只读且不写入日志或遥测。"
        )

    return server


class BearerTokenMiddleware:
    """HTTP 模式的只读 Bearer Token 鉴权（ASGI 中间件，无外部依赖）。"""

    def __init__(self, app, token: str):
        self.app = app
        self.token = token.strip()

    async def _reject(self, send) -> None:
        body = json.dumps(
            {"error": "invalid_token", "error_description": "需要有效的 Bearer Token"},
            ensure_ascii=False,
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(body)).encode("ascii")),
                    (b"www-authenticate", b"Bearer"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") == "http":
            header = ""
            for key, value in scope.get("headers") or []:
                if key.lower() == b"authorization":
                    header = value.decode("latin-1")
                    break
            scheme, _, provided = header.partition(" ")
            provided = provided.strip()
            valid = (
                scheme.lower() == "bearer"
                and bool(provided)
                and hmac.compare_digest(
                    provided.encode("utf-8"), self.token.encode("utf-8")
                )
            )
            if not valid:
                await self._reject(send)
                return
        await self.app(scope, receive, send)


def _build_http_app(
    server: MCPServer,
    *,
    host: str = DEFAULT_HTTP_HOST,
    path: str = DEFAULT_HTTP_PATH,
    token: str | None = None,
):
    """构造 Streamable HTTP ASGI 应用；有 token 时外包 Bearer 鉴权。"""
    app = server.streamable_http_app(streamable_http_path=path, host=host)
    cleaned = (token or "").strip()
    if cleaned:
        return BearerTokenMiddleware(app, cleaned)
    return app


def serve(
    *,
    transport: str = "stdio",
    host: str = DEFAULT_HTTP_HOST,
    port: int = DEFAULT_HTTP_PORT,
    path: str = DEFAULT_HTTP_PATH,
    token: str | None = None,
) -> None:
    """按传输方式启动服务器，阻塞到进程退出。

    HTTP 模式可选 ``token``：设置后每个请求都需带 ``Authorization: Bearer <token>``，
    未带或错误返回 401；stdio 模式忽略该参数。
    """
    server = create_server()
    if transport == "stdio":
        server.run("stdio")
        return
    if transport not in ("http", "streamable-http"):
        raise SystemExit(f"不支持的传输方式：{transport}（可选 stdio / http）")
    app = _build_http_app(server, host=host, path=path, token=token)
    import uvicorn

    uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, log_level="warning")
    ).run()


def vault_location() -> Path:
    """当前索引根目录，供 ``sift mcp status`` 显示。"""
    return wiki_root()
