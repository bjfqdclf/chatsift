"""MCP 服务：把 SiftWiki 只读地暴露给 Claude Code / Codex / OpenCode / Gemini CLI。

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

from pathlib import Path

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from chatsift import ingest as wiki_ingest, kb, package_version
from chatsift.wiki_index import Page, SearchHit, WikiIndex, wiki_root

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
4. 检索不到就直说没有沉淀，不要编造。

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

    return server


def serve(
    *,
    transport: str = "stdio",
    host: str = DEFAULT_HTTP_HOST,
    port: int = DEFAULT_HTTP_PORT,
    path: str = DEFAULT_HTTP_PATH,
) -> None:
    """按传输方式启动服务器，阻塞到进程退出。"""
    server = create_server()
    if transport == "stdio":
        server.run("stdio")
        return
    if transport not in ("http", "streamable-http"):
        raise SystemExit(f"不支持的传输方式：{transport}（可选 stdio / http）")
    server.run(
        "streamable-http",
        host=host,
        port=port,
        streamable_http_path=path,
    )


def vault_location() -> Path:
    """当前索引根目录，供 ``sift mcp status`` 显示。"""
    return wiki_root()
