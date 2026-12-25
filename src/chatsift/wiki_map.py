"""``sift wiki map``：把 SiftWiki 的结构写成 Obsidian / GitHub 可直接渲染的 Markdown。

产物 ``SiftWiki/map.md`` 包含：

- 概览：页数、类型、标签、边数；
- Mermaid ``flowchart``：按概念 / 技能分组，显式双链画线；
- 按标签归档：标签 → 页面；
- 孤岛页面：没有任何关系的页，方便补链接。

只读 + 生成一个文件，不改动概念页；``sift compile`` 收尾会自动重写它。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from chatsift.vault import write_text_atomic
from chatsift.wiki_index import WikiIndex, wiki_root
from chatsift.wiki_view import EDGE_LINK, EDGE_SOURCE, EDGE_TAG, build_graph

MAP_NAME = "map.md"
MAX_TAGS = 40


def _kind_text(stats: dict[str, Any]) -> str:
    """只列非零类型：``概念 4 / 实体 1 / 技能 5``。"""
    pairs = (
        ("concepts", "概念"),
        ("entities", "实体"),
        ("skills", "技能"),
        ("syntheses", "合成"),
    )
    parts = [f"{label} {stats[key]}" for key, label in pairs if stats.get(key)]
    return " / ".join(parts) if parts else "空"


def _mermaid_id(index: int) -> str:
    return f"n{index}"


def _label(text: str) -> str:
    return text.replace('"', "&quot;").replace("\n", " ").strip() or "（无标题）"


def _mermaid_block(graph: dict[str, Any]) -> list[str]:
    """按类型分组画显式双链；标签 / 来源边太密，留给交互图。"""
    nodes = graph["nodes"]
    ids = {node["id"]: _mermaid_id(position) for position, node in enumerate(nodes)}
    groups: dict[str, list[dict[str, Any]]] = {}
    for node in nodes:
        groups.setdefault(node["kind"], []).append(node)

    lines = ["```mermaid", "flowchart LR"]
    titles = {"concept": "概念", "entity": "实体", "skill": "技能", "synthesis": "合成", "other": "其它"}
    for kind, members in sorted(groups.items()):
        lines.append(f'  subgraph {kind}["{titles.get(kind, kind)}"]')
        for node in members:
            lines.append(f'    {ids[node["id"]]}["{_label(node["title"])}"]')
        lines.append("  end")

    drawn = 0
    for edge in graph["edges"]:
        if EDGE_LINK not in edge["kinds"]:
            continue
        left = ids.get(edge["source"])
        right = ids.get(edge["target"])
        if not left or not right:
            continue
        lines.append(f"  {left} --- {right}")
        drawn += 1
    if not drawn:
        lines.append("  %% 还没有显式双链：先跑 sift wiki link 补关系")
    lines.append("```")
    return lines


def render_map(index: WikiIndex | None = None, *, today: date | None = None) -> str:
    """生成 ``map.md`` 的完整文本。"""
    idx = index if index is not None else WikiIndex()
    graph = build_graph(idx)
    stats = graph["stats"]
    stamp = (today or date.today()).isoformat()

    tag_edges = sum(1 for edge in graph["edges"] if EDGE_TAG in edge["kinds"])
    source_edges = sum(1 for edge in graph["edges"] if EDGE_SOURCE in edge["kinds"])

    lines = [
        "---",
        "title: SiftWiki 图谱",
        "type: wiki-map",
        f"updated: {stamp}",
        "tags: [sift, wiki-map]",
        "---",
        "",
        "# SiftWiki 图谱",
        "",
        f"- 页面：{stats['total']}（{_kind_text(stats)}）",
        f"- 标签：{stats['tags']}",
        f"- 关系：{stats['edges']} 条（双链 {stats['links']} · 同标签 {tag_edges} · 同来源 {source_edges}）",
        f"- 孤岛：{stats['orphans']}",
        "",
        "## 结构",
        "",
    ]
    lines.extend(_mermaid_block(graph))

    lines.extend(["", "## 按标签", ""])
    tag_owners: dict[str, list[dict[str, Any]]] = {}
    for node in graph["nodes"]:
        for tag in node["tags"]:
            key = tag.lstrip("#").strip()
            if key:
                tag_owners.setdefault(key, []).append(node)
    if not tag_owners:
        lines.append("还没有标签。")
    else:
        ordered = sorted(tag_owners.items(), key=lambda item: (-len(item[1]), item[0].lower()))
        for tag, members in ordered[:MAX_TAGS]:
            links = "、".join(
                f"[[{node['path'][: -len('.md')]}|{node['title']}]]"
                for node in sorted(members, key=lambda item: item["path"])
            )
            lines.append(f"- **#{tag}**（{len(members)}）：{links}")
        if len(ordered) > MAX_TAGS:
            lines.append(f"- 其余 {len(ordered) - MAX_TAGS} 个标签省略。")

    projects_by_page = {
        page.relative: list(page.projects) for page in idx.pages()
    }
    project_owners: dict[str, list[dict[str, Any]]] = {}
    for node in graph["nodes"]:
        for project in projects_by_page.get(node["id"], []):
            project_owners.setdefault(project, []).append(node)
    lines.extend(["", "## 按项目", ""])
    if not project_owners:
        lines.append("还没有项目标注。")
    else:
        ordered_projects = sorted(
            project_owners.items(), key=lambda item: (-len(item[1]), item[0].casefold())
        )
        for project, members in ordered_projects:
            links = "、".join(
                f"[[{node['path'][: -len('.md')]}|{node['title']}]]"
                for node in sorted(members, key=lambda item: item["path"])
            )
            lines.append(f"- **{project}**（{len(members)}）：{links}")

    lines.extend(["", "## 孤岛页面", ""])
    if graph["orphans"]:
        for relative in graph["orphans"]:
            node = next(item for item in graph["nodes"] if item["id"] == relative)
            lines.append(f"- [[{relative[: -len('.md')]}|{node['title']}]]（没有任何关系）")
        lines.append("")
        lines.append("跑 `sift wiki link` 可以按共享标签 / 同来源自动补「相关页面」。")
    else:
        lines.append("没有孤岛页面 ✅")

    lines.extend(
        [
            "",
            "## 三种边怎么来的",
            "",
            "| 边 | 含义 |",
            "| --- | --- |",
            "| 双链 | 正文里的 `[[页面]]`，来自编译与 `sift wiki link` |",
            "| 同标签 | 两页共享 frontmatter 的 `tags` |",
            "| 同来源 | 两页来自同一篇来源页（`wiki/sources/<日期>.md`） |",
            "",
            "交互版（可搜索、筛选、点开读原文）：`sift wiki serve`。",
            "",
        ]
    )
    return "\n".join(lines)


def map_path(root: Path | None = None) -> Path:
    return (Path(root) if root is not None else wiki_root()) / MAP_NAME


def write_map(
    root: Path | None = None,
    *,
    output: Path | None = None,
    dry_run: bool = False,
) -> tuple[Path, str]:
    """渲染并写入；内容没变就不写盘。返回 ``(路径, 文本)``。"""
    target = Path(output) if output is not None else map_path(root)
    text = render_map(WikiIndex(root))
    if dry_run:
        return target, text
    if target.is_file():
        try:
            existing = target.read_text(encoding="utf-8")
        except OSError as exc:
            raise OSError(f"读取图谱失败：{target}：{exc}") from exc
        if existing == text:
            return target, text
    try:
        write_text_atomic(target, text)
    except OSError as exc:
        raise OSError(f"写入图谱失败：{target}：{exc}") from exc
    return target, text
