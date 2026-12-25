"""知识库脚手架：建标准结构、补齐说明文件、迁移旧数据。

对应 ``sift init``：

1. 在项目地址下建 ``chatsift-knowledge/``（独立 Obsidian 库）；
2. 按 LLM Wiki 的标准布局建 ``raw/``、``wiki/``、``outputs/``、``scripts/``；
3. 生成 README / AGENTS.md / CLAUDE.md / 模板 / 薄封装脚本（只补缺，不覆盖）；
4. ``--migrate`` 把旧布局的数据搬进来，搬之前留一份回滚备份。

写入的知识库只由这里和 ``compile`` 负责；``raw/`` 永远只读。
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from chatsift.config import KB_DIRNAME, home_path, set_home_path, update_env
from chatsift.vault import (
    Move,
    compiled_dir,
    layout,
    write_text_atomic,
    write_texts_atomic,
)

RAW_DIRS = ("articles", "clippings", "images", "pdfs", "notes", "personal", "sessions", "todo")
WIKI_DIRS = ("concepts", "entities", "skills", "synthesis", "sources", "templates")

MANAGED_START = "<!-- sift:kb:start -->"
MANAGED_END = "<!-- sift:kb:end -->"

BACKUP_DIRNAME = ".chatsift-migrate-backups"

PENDING_HEADING = re.compile(r"^##\s+.*(未解决|待确认)")
TODO_WINDOW_DAYS = 14
TODO_DAY_FILE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\.md$")
TODO_PLACEHOLDERS = ("（暂无）", "无")

README = """# chatsift-knowledge

ChatSift 的知识库：一个可以直接用 Obsidian 打开的独立库。

## 目录分工

| 目录 | 谁所有 | 说明 |
| --- | --- | --- |
| `raw/` | 人类 | 文章、剪藏、笔记、PDF、会话原文。sift 只读，不改一个字节 |
| `wiki/` | sift / LLM | 编译层：来源页、概念页、实体页、技能页、合成页、图谱 |
| `outputs/` | sift | lint / 查询结果与 `logs/` 失败留档，可随时删掉重生成 |
| `scripts/` | 人类 | 薄封装，逻辑都在 `sift`，升级不用改这里 |

`raw/` 是输入，`wiki/` 是唯一可查询的产物：agent 只读 `wiki/`，
原话留在 `raw/` 里备查。

## 常用命令

```bash
sift compile          # 把某天的来源页编译成概念 / 实体 / 技能 / 合成页
sift ingest           # 把 raw/ 里的 Markdown 摄入成 wiki 页面
sift wiki lint        # 静态检查，报告写到 outputs/lint.md
sift wiki link        # 补「相关页面」块
sift wiki map         # 重写 wiki/map.md（Mermaid 结构图）
sift wiki serve       # 本地交互式图谱
sift doctor           # 体检：路径 / hook / MCP / 图谱页
```

## 在 Obsidian 里看图

图谱搜索框建议固定填 `path:wiki`，`raw/` 里的长文不会把结构图撑乱。
"""

RAW_README = """# raw/：人类所有，sift 只读

| 子目录 | 放什么 |
| --- | --- |
| `articles/` | 手动保存的 Markdown 文章 |
| `clippings/` | Web Clipper 剪藏（Obsidian 插件直接存这里） |
| `notes/` | 随手记录、灵感 |
| `personal/` | 自己写的分析 / 报告 |
| `images/` | 图片附件（二期再做 OCR / 视觉） |
| `pdfs/` | PDF 原文（二期再做提取） |
| `sessions/` | agent 会话原文，`<日期>/<来源>.md` |
| `todo/` | 每日待办汇总，`<日期>.md` |

约定：这里的文件不会被 `sift` 修改，也不要在这里写 `[[双链]]` 以外的结构；
需要沉淀成知识，交给 `sift compile` 写进 `wiki/`。
"""

AGENTS_RULES = f"""{MANAGED_START}
# 知识库行为契约

- `raw/` 是人类所有：只读，不改写、不删除、不重命名。
- `wiki/` 是唯一可查询的产物；回答问题时优先读 `wiki/`，需要原文再去 `raw/` 找。
- 一页只讲一件事；页面之间用 `[[相对路径|标题]]` 互链。
- 新概念 / 实体至少被两个来源提到才单独建页，避免图谱噪音。
- 来源页（`wiki/sources/`）只记录「这篇讲了什么」，不做跨来源结论。
- 跨来源结论写进 `wiki/synthesis/`，并注明用了哪些来源页。
- 页面 frontmatter 至少保留 `title` / `type` / `updated`，`type` 取
  `source | entity | concept | skill | synthesis`。
- 改页面前先读原页；不确定是否该删时，保留并标记 `status: review`。
{MANAGED_END}

## 自定义规则

（在下面追加你自己的规则；上面的托管块会被 `sift init` 更新，下面的不会。）
"""

CLAUDE_MD = f"""# CLAUDE.md

这个库的行为契约在 `AGENTS.md`，两边内容一致。Codex / OpenCode 读 `AGENTS.md`，
Claude Code 读本文件。

## 速览

- `raw/` 只读，`wiki/` 可写；
- 查询只读 `wiki/`，回答要给出页面路径；
- 一页一概念，页面之间用 `[[双链]]`。

{AGENTS_RULES}
"""

GITIGNORE = """# Obsidian 的窗口状态与缓存（每台机器不同）
.obsidian/workspace*.json
.obsidian/cache

# sift 的隐藏产物
wiki/.backups/
wiki/.state.json

.DS_Store
"""

SCRIPTS_README = """# scripts/

逻辑都在 `sift`，这里只是给习惯敲脚本的人一个入口。

| 脚本 | 等价命令 |
| --- | --- |
| `lint.sh` | `sift doctor` |
| `wiki-lint.sh` | `sift wiki lint`（报告写到 `outputs/lint.md`） |
| `reindex.sh` | `sift wiki link && sift wiki map` |
"""

LINT_SH = """#!/bin/sh
# 等价于 sift doctor；有 fail 时退出码非零
exec sift doctor "$@"
"""

WIKI_LINT_SH = """#!/bin/sh
# 静态检查知识库，报告写到 outputs/lint.md；有 error 时退出码非零
exec sift wiki lint "$@"
"""

REINDEX_SH = """#!/bin/sh
# 重刷「相关页面」块与结构图
set -e
sift wiki link "$@"
sift wiki map "$@"
"""

TEMPLATES = {
    "concept.md": """---
title: "{{title}}"
type: concept
tags: []
sources: []
confidence: medium
created: {{date}}
updated: {{date}}
---

# {{title}}

## 一句话

（用一句话说清这个概念是什么。）

## 要点

- 

## 边界

- 适用：
- 不适用：

## 常见问题

- **问：** 
  **答：** 

## 来源

- 

## 相关页面

- 
""",
    "entity.md": """---
title: "{{title}}"
type: entity
tags: []
sources: []
created: {{date}}
updated: {{date}}
---

# {{title}}

## 是什么

（人 / 工具 / 机构 / 论文，一句话定位。）

## 关键事实

- 

## 和我的关系

- 

## 来源

- 

## 相关页面

- 
""",
    "skill.md": """---
title: "{{title}}"
type: skill
tags: []
sources: []
created: {{date}}
updated: {{date}}
---

# {{title}}

## 适用场景

（什么情况下按这套流程做。）

## 步骤

1. 

## 验证

- 

## 坑

- 

## 来源

- 

## 相关页面

- 
""",
    "synthesis.md": """---
title: "{{title}}"
type: synthesis
tags: []
sources: []
created: {{date}}
updated: {{date}}
---

# {{title}}

## 结论

（跨来源得出的判断。）

## 依据

- 

## 反例 / 不确定

- 

## 用到的来源页

- 

## 相关页面

- 
""",
}


@dataclass(frozen=True)
class OpenTodo:
    """一条跨天未完成的待办：原日期、事项文本、优先级、来源与原文件。"""

    day: str
    text: str
    priority: str
    source: str
    file: Path


@dataclass
class InitPlan:
    """一次建库计划：要建的目录与要写的文件。"""

    root: Path
    home: Path | None
    dirs: list[Path] = field(default_factory=list)
    files: dict[Path, str] = field(default_factory=dict)


@dataclass
class InitResult:
    """建库结果。"""

    plan: InitPlan
    created_dirs: list[Path] = field(default_factory=list)
    created_files: list[Path] = field(default_factory=list)
    kept_files: list[Path] = field(default_factory=list)
    moves: list[Move] = field(default_factory=list)
    backup: Path | None = None
    config_file: Path | None = None
    generated: list[Path] = field(default_factory=list)


def knowledge_root(home: Path | None = None, kb: Path | None = None) -> Path:
    """知识库根：``--kb`` 优先，否则 ``<项目地址>/chatsift-knowledge``。"""
    if kb is not None:
        return Path(kb).expanduser().resolve()
    base = home if home is not None else home_path()
    if base is None:
        raise ValueError("还没有项目地址：先给 --home <目录>，或先设置 SIFT_HOME")
    return (Path(base).expanduser().resolve() / KB_DIRNAME)


def plan_init(home: Path | None = None, kb: Path | None = None) -> InitPlan:
    """算出要建哪些目录、写哪些文件（不落盘）。"""
    root = knowledge_root(home, kb)
    plan = InitPlan(root=root, home=Path(home).expanduser().resolve() if home else home_path())

    plan.dirs = [
        root / "raw" / name for name in RAW_DIRS
    ] + [
        root / "wiki" / name for name in WIKI_DIRS
    ] + [root / "outputs", root / "outputs" / "logs", root / "scripts"]

    today = date.today().isoformat()
    plan.files = {
        root / "README.md": README,
        root / "AGENTS.md": AGENTS_RULES,
        root / "CLAUDE.md": CLAUDE_MD,
        root / "raw" / "README.md": RAW_README,
        root / "scripts" / "README.md": SCRIPTS_README,
        root / "scripts" / "lint.sh": LINT_SH,
        root / "scripts" / "wiki-lint.sh": WIKI_LINT_SH,
        root / "scripts" / "reindex.sh": REINDEX_SH,
        root / ".gitignore": GITIGNORE,
    }
    for name, body in TEMPLATES.items():
        plan.files[root / "wiki" / "templates" / name] = body.replace("{{date}}", today)
    return plan


def apply_init(plan: InitPlan, *, dry_run: bool = False) -> InitResult:
    """按计划建目录、写文件；已存在的文件原样保留。"""
    result = InitResult(plan=plan)
    for folder in plan.dirs:
        if folder.is_dir():
            continue
        if not dry_run:
            folder.mkdir(parents=True, exist_ok=True)
        result.created_dirs.append(folder)

    for path, text in plan.files.items():
        if path.is_file():
            result.kept_files.append(path)
            continue
        if not dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text.rstrip() + "\n", encoding="utf-8")
            if path.suffix == ".sh":
                path.chmod(0o755)
        result.created_files.append(path)
    return result


# ---------------------------------------------------------------------------
# 迁移
# ---------------------------------------------------------------------------


def legacy_root(home: Path | None = None) -> Path | None:
    """旧布局的数据根：``SIFT_VAULT``，或项目地址本身（当它是旧库时）。"""
    import os

    raw = os.getenv("SIFT_VAULT")
    if raw and raw.strip():
        return Path(raw).expanduser()
    base = Path(home).expanduser() if home is not None else home_path()
    if base is not None and (base / "Daily").is_dir():
        return base
    return None


def _migration_pairs(old: Path, root: Path) -> list[tuple[Path, Path]]:
    """旧目录 → 新目录的映射（只列真实存在的）。"""
    pairs: list[tuple[Path, Path]] = []
    candidates = (
        (old / "Daily", root / "raw" / "sessions"),
        (old / "DailySiftWiki", root / "wiki" / "sources"),
        (old / "DailySiftTODO", root / "raw" / "todo"),
    )
    for src, dst in candidates:
        if src.is_dir():
            pairs.append((src, dst))

    wiki = old / "SiftWiki"
    if wiki.is_dir():
        for name in ("concepts", "skills", "entities", "synthesis", "sources"):
            if (wiki / name).is_dir():
                pairs.append((wiki / name, root / "wiki" / name))
        for name in ("index.md", "log.md", "map.md", ".state.json", ".backups"):
            if (wiki / name).exists():
                pairs.append((wiki / name, root / "wiki" / name))
    return pairs


def _backup_tree(src: Path, backup_root: Path, stamp: str, old: Path) -> Path:
    """把一项搬前内容复制到备份目录，保留相对位置。"""
    try:
        relative = src.relative_to(old)
    except ValueError:
        relative = Path(src.name)
    target = backup_root / stamp / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, target, dirs_exist_ok=True)
    else:
        shutil.copy2(src, target)
    return target


def _move_item(
    src: Path,
    dst: Path,
    *,
    old: Path,
    backup_root: Path,
    stamp: str,
    dry_run: bool,
    moves: list[Move],
) -> None:
    """移动一项；目标非空时逐个子项合并，冲突项跳过。"""
    if not src.exists():
        return

    if dst.exists() and dst.is_dir() and any(dst.iterdir()):
        for item in sorted(src.iterdir()):
            _move_item(
                item,
                dst / item.name,
                old=old,
                backup_root=backup_root,
                stamp=stamp,
                dry_run=dry_run,
                moves=moves,
            )
        if not dry_run and src.is_dir() and not any(src.iterdir()):
            src.rmdir()
        return

    if not dry_run:
        _backup_tree(src, backup_root, stamp, old)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            if dst.is_dir() and not any(dst.iterdir()):
                dst.rmdir()
            else:
                moves.append(Move(src, dst, False, "目标已存在，保留原文件"))
                return
        shutil.move(str(src), str(dst))
    moves.append(Move(src, dst, True))


def migrate(old: Path, root: Path, *, dry_run: bool = False) -> tuple[list[Move], Path | None]:
    """把旧布局的数据搬进知识库，返回 (移动清单, 备份目录)。

    备份放在旧库根的 ``.chatsift-migrate-backups/<时间戳>/``，可整体回滚。
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_root = old / BACKUP_DIRNAME
    moves: list[Move] = []
    for src, dst in _migration_pairs(old, root):
        _move_item(
            src,
            dst,
            old=old,
            backup_root=backup_root,
            stamp=stamp,
            dry_run=dry_run,
            moves=moves,
        )

    # 旧库的 Obsidian 配置复制一份，新库打开时插件 / 图谱设置不丢
    obsidian = old / ".obsidian"
    if obsidian.is_dir() and not dry_run:
        shutil.copytree(obsidian, root / ".obsidian", dirs_exist_ok=True)

    return moves, (backup_root / stamp if backup_root.exists() else None)


# ---------------------------------------------------------------------------
# 生成文件
# ---------------------------------------------------------------------------


def _scan_pending(todo: Path) -> list[tuple[str, str]]:
    """从待办页的「未解决 / 待确认」小节里收集开放问题。"""
    pending: list[tuple[str, str]] = []
    if not todo.is_dir():
        return pending
    for path in sorted(todo.glob("*.md")):
        inside = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                inside = bool(PENDING_HEADING.match(line))
                continue
            if inside and line.strip().startswith(("-", "*")):
                text = line.strip().lstrip("-* ").strip()
                if text and text not in ("（暂无）", "无"):
                    pending.append((path.stem, text))
    return pending


def render_questions(todo: Path) -> str:
    """生成 ``wiki/QUESTIONS.md``：开放问题队列（``todo`` 是待办目录）。"""
    pending = _scan_pending(todo)
    lines = [
        "---",
        "title: 开放问题",
        "type: wiki-questions",
        f"updated: {date.today().isoformat()}",
        "---",
        "",
        "# 开放问题",
        "",
        f"待解决 {len(pending)} 条（从 `raw/todo/` 的「未解决 / 待确认」聚合）。",
    ]
    if pending:
        lines.extend(["", "## 待解决", ""])
        lines.extend(f"- {text}（来源：`{stem}`）" for stem, text in pending)
    else:
        lines.extend(["", "当前没有未解决条目。"])
    return "\n".join(lines) + "\n"


def _todo_heading(line: str) -> str | None:
    """二级标题文本：`##` 后必须有空白，且不能是三级标题。"""
    stripped = line.strip()
    if not stripped.startswith("##") or stripped.startswith("###"):
        return None
    rest = stripped[2:]
    if not rest or not rest[0].isspace():
        return None
    return rest.strip()


def _todo_fields(rest: str) -> tuple[str, str]:
    """从 `｜` 切出的后续段里取首个 优先级 / 来源 字段。"""
    priority: str | None = None
    source: str | None = None
    for part in rest:
        segment = part.strip()
        if priority is None and segment.startswith(("优先级：", "优先级:")):
            priority = segment[len("优先级：") :].strip()
        if source is None and segment.startswith(("来源：", "来源:")):
            source = segment[len("来源：") :].strip()
    return priority or "", source or ""


def _parse_open_todos(text: str, day: str, path: Path) -> list[OpenTodo]:
    items: list[OpenTodo] = []
    inside = False
    fence: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if fence is not None:
            if stripped.startswith(fence):
                fence = None
            continue
        if stripped.startswith("```"):
            fence = "```"
            continue
        if stripped.startswith("~~~"):
            fence = "~~~"
            continue

        heading = _todo_heading(line)
        if heading is not None:
            inside = heading == "待办"
            continue
        if not inside:
            continue
        if not line.startswith("- [ ]"):
            continue
        after = line[len("- [ ]") :]
        if not after[:1].isspace():
            continue
        body = line[len("- [ ] ") :] if line.startswith("- [ ] ") else after.lstrip()
        parts = body.split("｜")
        item_text = parts[0].strip()
        if not item_text or item_text in TODO_PLACEHOLDERS:
            continue
        priority, source = _todo_fields(parts[1:])
        items.append(OpenTodo(day=day, text=item_text, priority=priority, source=source, file=path))
    return items


def scan_open_todos(todo: Path, *, today: date | None = None) -> list[OpenTodo]:
    """只读扫描待办目录直接子文件，收集窗口内 ``## 待办`` 的未勾选条目。

    窗口为闭区间 ``[today - 13 天, today]``；按日期倒序、同日保持原行序；
    跳过坏文件 / 坏编码 / 符号链接 / 非法日期文件名，不改原文件。
    """
    anchor = today or date.today()
    start = anchor - timedelta(days=TODO_WINDOW_DAYS - 1)
    root = Path(todo)
    try:
        if not root.is_dir():
            return []
        entries = list(root.iterdir())
    except OSError:
        return []

    dated: list[tuple[date, Path]] = []
    for path in entries:
        name = path.name
        if name.startswith(".") or not TODO_DAY_FILE.match(name):
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
        except OSError:
            continue
        try:
            day_value = date.fromisoformat(name[:-3])
        except ValueError:
            continue
        if day_value < start or day_value > anchor:
            continue
        dated.append((day_value, path))

    dated.sort(key=lambda item: item[0], reverse=True)
    found: list[OpenTodo] = []
    for day_value, path in dated:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found.extend(_parse_open_todos(text, day_value.isoformat(), path))
    return found


def _relative_link(target: Path, base: Path) -> str:
    """从生成页所在目录到待办文件的相对 POSIX 路径。"""
    return Path(os.path.relpath(Path(target), Path(base))).as_posix()


def render_todo_overview(todo: Path, wiki: Path, *, today: date | None = None) -> str:
    """生成 ``wiki/TODO.md``：最近 14 天未勾选待办总览（只读派生元数据）。"""
    anchor = today or date.today()
    start = anchor - timedelta(days=TODO_WINDOW_DAYS - 1)
    items = scan_open_todos(todo, today=anchor)
    wiki_dir = Path(wiki)
    lines = [
        "---",
        "title: 跨天未完成待办",
        "type: wiki-todo",
        f"updated: {anchor.isoformat()}",
        f"window_days: {TODO_WINDOW_DAYS}",
        f"open_count: {len(items)}",
        "---",
        "",
        "# 跨天未完成待办",
        "",
    ]
    if not items:
        lines.extend(
            [
                f"最近 {TODO_WINDOW_DAYS} 天（{start.isoformat()} ~ {anchor.isoformat()}）"
                "没有未完成的待办。",
                "",
                "只读汇总：回原待办页勾选 `- [x]` 后下次刷新移除。",
            ]
        )
        return "\n".join(lines) + "\n"

    lines.append(
        f"最近 {TODO_WINDOW_DAYS} 天（{start.isoformat()} ~ {anchor.isoformat()}）"
        f"未勾选待办共 {len(items)} 条（只读汇总，回原待办页勾选 `- [x]` 后下次刷新移除）。"
    )
    current_day: str | None = None
    for item in items:
        if item.day != current_day:
            current_day = item.day
            lines.extend(["", f"## {item.day}", ""])
        entry = f"- [ ] {item.text}"
        if item.priority:
            entry += f"｜优先级：{item.priority}"
        if item.source:
            entry += f"｜来源：{item.source}"
        entry += f"｜[原待办]({_relative_link(item.file, wiki_dir)})"
        lines.append(entry)
    return "\n".join(lines) + "\n"


def write_todo_overview(wiki: Path, todo: Path, *, today: date | None = None) -> Path:
    """渲染并单文件原子替换 ``wiki/TODO.md``，返回写入路径。"""
    wiki_dir = Path(wiki)
    target = wiki_dir / "TODO.md"
    text = render_todo_overview(todo, wiki_dir, today=today)
    return write_text_atomic(target, text)


def render_overview(wiki: Path) -> str:
    """生成 ``wiki/overview.md``：页数 / 标签 / 最近更新（``wiki`` 是编译层目录）。"""
    from chatsift.wiki_index import WikiIndex
    from chatsift.wiki_view import build_graph

    index = WikiIndex(wiki)
    stats = index.stats()
    pages = index.pages()
    graph = build_graph(index)
    isolated = set(graph["orphans"])
    isolates = [page for page in pages if page.relative in isolated]

    kind_text = stats.kind_text()
    page_line = f"- 页面：{stats.total}" + (f"（{kind_text}）" if kind_text else "")

    lines = [
        "---",
        "title: 知识库概览",
        "type: wiki-overview",
        f"updated: {date.today().isoformat()}",
        "---",
        "",
        "# 知识库概览",
        "",
        page_line,
        f"- 标签：{len(stats.tags)}",
        f"- 孤岛：{len(isolates)}",
        f"- 最近更新：{stats.latest or '—'}",
    ]
    if stats.tags:
        lines.extend(["", "## 高频标签", ""])
        lines.extend(f"- `#{tag}`（{count}）" for tag, count in stats.tags[:10])
    project_pages: dict[str, list[Any]] = {}
    for page in pages:
        for project in page.projects:
            project_pages.setdefault(project, []).append(page)
    if project_pages:
        lines.extend(["", "## 按项目", ""])
        for project, members in sorted(
            project_pages.items(), key=lambda item: (-len(item[1]), item[0].casefold())
        ):
            links = "、".join(
                f"[[{page.relative[:-3]}|{page.title}]]"
                for page in sorted(members, key=lambda item: item.relative)
            )
            lines.append(f"- **{project}**（{len(members)}）：{links}")
    if isolates:
        lines.extend(["", "## 孤岛页面", ""])
        lines.extend(f"- [[{page.relative[:-3]}|{page.title}]]" for page in isolates[:20])
    return "\n".join(lines) + "\n"


def write_meta(wiki: Path, todo: Path, *, today: date | None = None) -> list[Path]:
    """重写 ``overview.md`` / ``QUESTIONS.md`` / ``TODO.md``（只读统计，不碰页面）。

    先渲染三份文本，再批量原子替换；任一项失败整批回滚（恢复旧字节或删除新建
    文件），渲染失败不触碰磁盘。
    """
    wiki_dir = Path(wiki)
    overview = wiki_dir / "overview.md"
    questions = wiki_dir / "QUESTIONS.md"
    todo_page = wiki_dir / "TODO.md"
    overview_text = render_overview(wiki_dir)
    questions_text = render_questions(todo)
    todo_text = render_todo_overview(todo, wiki_dir, today=today)
    return write_texts_atomic(
        {
            overview: overview_text,
            questions: questions_text,
            todo_page: todo_text,
        }
    )


def write_generated(root: Path) -> list[Path]:
    """重写 index / overview / QUESTIONS / TODO，并刷新关系块与结构图（``root`` = 知识库根）。"""
    from chatsift import wiki_link, wiki_map
    from chatsift.compile import write_index

    wiki = compiled_dir(root=root)
    todo = root / layout().todo
    # 先补关系块：overview 的「孤岛」判断依赖页面里的双链
    wiki_link.refresh(root=wiki)
    written = [write_index(root=root)]
    written.extend(write_meta(wiki, todo))
    written.append(wiki_map.write_map(root=wiki)[0])
    return written


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def init(
    home: Path | None = None,
    kb: Path | None = None,
    *,
    migrate_old: bool = False,
    dry_run: bool = False,
) -> InitResult:
    """建库（可选迁移）并写入配置。"""
    plan = plan_init(home, kb)
    old = legacy_root(plan.home) if migrate_old else None
    result = apply_init(plan, dry_run=dry_run)
    if dry_run:
        if old is not None:
            result.moves, result.backup = migrate(old, plan.root, dry_run=True)
        return result

    if plan.home is not None:
        result.config_file = set_home_path(plan.home)
    else:
        result.config_file = update_env({"SIFT_KB_DIR": str(plan.root)})

    if old is not None and old.resolve() != plan.root.resolve():
        result.moves, result.backup = migrate(old, plan.root)
        root = plan.root
        from chatsift.vault import migrate_flat_notes

        migrate_flat_notes(root=root)

    result.generated = write_generated(plan.root)
    return result
