"""知识库脚手架：建标准结构、补齐说明文件、迁移旧数据。

对应 ``sift init``：

1. 在项目地址下建 ``chatsift-knowledge/``（独立 Obsidian 库）；
2. 按 LLM Wiki 的标准布局建 ``raw/``、``wiki/``、``outputs/``、``scripts/``；
3. 生成 README / AGENTS.md / CLAUDE.md / 模板 / 薄封装脚本（只补缺，不覆盖）；
4. ``--migrate`` 把旧布局的数据搬进来，搬之前留一份回滚备份。

写入的知识库只由这里和 ``compile`` 负责；``raw/`` 永远只读。
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field, replace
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
TODO_SETTINGS_FILE = ".chatsift-todo.json"
TODO_TITLE = "跨天未完成待办"
TODO_GROUPINGS = ("day", "week", "month", "source", "project")
REVIEW_TITLE = "待办与问题总览"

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
    "todo-dataview.md": r"""---
title: "跨天未完成待办（Dataview 模板）"
type: note
tags: [todo]
created: {{date}}
updated: {{date}}
---

# 跨天未完成待办（Dataview）

> 需要在 Obsidian 安装 Dataview 插件并开启 DataviewJS。下面只读扫描 `raw/todo/`（旧布局 `DailySiftTODO/`）
> 最近 14 天 `## 待办` 小节里未勾选的 `- [ ]` 条目，不写回原文件；原文件勾选 `- [x]` 后自动消失。

```dataviewjs
const days = 14;
const today = dv.date("today");
const start = today.minus({ days: days - 1 });
const root = app.vault.getAbstractFileByPath("raw/todo") ?? app.vault.getAbstractFileByPath("DailySiftTODO");
if (!root) {
  dv.paragraph(`没有找到待办目录（raw/todo/ 或 DailySiftTODO/）。`);
} else {
  const rows = [];
  for (const file of app.vault.getFolderByPath(root.path)?.children ?? []) {
    if (!(file instanceof TFile) || file.extension !== "md") continue;
    const day = file.basename;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) continue;
    const date = dv.date(day);
    if (!date || date < start || date > today) continue;
    const text = await app.vault.read(file);
    let inside = false;
    for (const line of text.split(/\r?\n/)) {
      if (line.startsWith("## ")) { inside = line.trim() === "## 待办"; continue; }
      const match = inside ? line.match(/^- \[ \]\s+(.*)$/) : null;
      if (!match) continue;
      const parts = match[1].split("｜");
      const title = parts[0].trim();
      if (!title || title === "无" || title === "（暂无）") continue;
      const fields = parts.slice(1).map((p) => p.trim());
      const priority = fields.find((p) => /^优先级[:：]/.test(p))?.replace(/^优先级[:：]\s*/, "") ?? "";
      const source = fields.find((p) => /^来源[:：]/.test(p))?.replace(/^来源[:：]\s*/, "") ?? "";
      const project = fields.find((p) => /^项目[:：]/.test(p))?.replace(/^项目[:：]\s*/, "") ?? "";
      rows.push([day, title, priority, source, project]);
    }
  }
  rows.sort((a, b) => b[0].localeCompare(a[0]));
  dv.table(["日期", "待办", "优先级", "来源", "项目"], rows);
}
```
""",
}


@dataclass(frozen=True)
class AutoReconcileSettings:
    """LLM 自动对账的预算与置信度阈值（`.chatsift-todo.json` 的 `auto_reconcile`）。"""

    enabled: bool = True
    max_llm_calls_per_day: int = 3
    min_interval_minutes: int = 180
    auto_complete_threshold: float = 0.85
    confirm_threshold: float = 0.55

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "max_llm_calls_per_day": self.max_llm_calls_per_day,
            "min_interval_minutes": self.min_interval_minutes,
            "auto_complete_threshold": self.auto_complete_threshold,
            "confirm_threshold": self.confirm_threshold,
        }

    @classmethod
    def from_dict(cls, data: Any) -> AutoReconcileSettings:
        if not isinstance(data, dict):
            return cls()
        default = cls()
        enabled = (
            _valid_optional_bool(data.get("enabled"), default.enabled)
            if "enabled" in data
            else default.enabled
        )
        calls = _valid_non_negative_int(
            data.get("max_llm_calls_per_day"), default.max_llm_calls_per_day, maximum=100
        )
        interval = _valid_non_negative_int(
            data.get("min_interval_minutes"), default.min_interval_minutes, maximum=7 * 24 * 60
        )
        auto_threshold = _valid_threshold(
            data.get("auto_complete_threshold"), default.auto_complete_threshold
        )
        confirm_threshold = _valid_threshold(
            data.get("confirm_threshold"), default.confirm_threshold
        )
        if confirm_threshold > auto_threshold:
            confirm_threshold = default.confirm_threshold
            auto_threshold = default.auto_complete_threshold
        return cls(
            enabled=enabled,
            max_llm_calls_per_day=calls,
            min_interval_minutes=interval,
            auto_complete_threshold=auto_threshold,
            confirm_threshold=confirm_threshold,
        )


DEFAULT_TTL_BY_PRIORITY = {"高": 14, "中": 7, "低": 3, "": 7}


def _valid_non_negative_int(value: Any, default: int, *, maximum: int = 3650) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if number < 0 or number > maximum:
        return default
    return number


def _valid_optional_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    return default


def _valid_threshold(value: Any, default: float) -> float:
    if isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number < 0 or number > 1:
        return default
    return number


def _valid_ttl_by_priority(value: Any) -> dict[str, int]:
    result = dict(DEFAULT_TTL_BY_PRIORITY)
    if not isinstance(value, dict):
        return result
    for key in DEFAULT_TTL_BY_PRIORITY:
        if key not in value:
            continue
        raw = value.get(key)
        if isinstance(raw, bool):
            continue
        if raw is None:
            result[key] = 0
            continue
        try:
            number = int(raw)
        except (TypeError, ValueError):
            continue
        if 0 <= number <= 3650:
            result[key] = number
    return result


@dataclass(frozen=True)
class TodoSettings:
    """`wiki/TODO.md` 与客户端共用的可配置项（P1 + v2.1.2 账本）。"""

    window_days: int = TODO_WINDOW_DAYS
    windows: tuple[int, ...] = ()
    priority: str = ""
    high_only: bool = False
    group_by: str = "day"
    dedupe: bool = False
    title: str = TODO_TITLE
    pinned: tuple[str, ...] = ()
    review: bool = False
    remind: bool = False
    ttl_by_priority: dict[str, int] = field(
        default_factory=lambda: dict(DEFAULT_TTL_BY_PRIORITY)
    )
    due_grace_days: int = 1
    auto_extend_on_mention: bool = True
    archive_retention_days: int = 30
    auto_reconcile: AutoReconcileSettings = field(
        default_factory=AutoReconcileSettings
    )
    sync_markdown_checkbox: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.auto_reconcile, dict):
            object.__setattr__(
                self, "auto_reconcile", AutoReconcileSettings.from_dict(self.auto_reconcile)
            )
        if not isinstance(self.ttl_by_priority, dict):
            object.__setattr__(
                self, "ttl_by_priority", dict(DEFAULT_TTL_BY_PRIORITY)
            )
        else:
            object.__setattr__(
                self, "ttl_by_priority", _valid_ttl_by_priority(self.ttl_by_priority)
            )

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["windows"] = list(self.windows)
        payload["pinned"] = list(self.pinned)
        payload["ttl_by_priority"] = dict(self.ttl_by_priority)
        payload["auto_reconcile"] = self.auto_reconcile.as_dict()
        return payload


@dataclass(frozen=True)
class OpenTodo:
    """一条跨天未完成的待办：原日期、事项文本、优先级、来源与原文件。"""

    day: str
    text: str
    priority: str
    source: str
    file: Path
    project: str = ""
    pinned: bool = False
    duplicate_days: tuple[str, ...] = ()
    detail: str = ""
    due_at: str = ""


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


def todo_config_root(todo: Path) -> Path:
    """由待办目录推断数据根（新布局 `<kb>/raw/todo`，旧布局 `<vault>/DailySiftTODO`）。"""
    path = Path(todo)
    if path.parent.name == "raw":
        return path.parent.parent
    return path.parent


def _valid_window(value: Any, *, default: int = TODO_WINDOW_DAYS) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    if number < 1 or number > 366:
        return default
    return number


def _valid_windows(value: Any) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    result: list[int] = []
    for item in value:
        number = _valid_window(item, default=0)
        if number and number not in result:
            result.append(number)
    return tuple(result)


def _valid_pinned(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    result: list[str] = []
    for item in value:
        text = str(item).strip()
        if text and text not in result:
            result.append(text)
    return tuple(result)


def _valid_bool(value: Any) -> bool:
    """只接受真正的布尔值（或 0/1），避免 `"false"` 这类字符串被当成真。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    return False


def todo_settings_from_dict(data: dict[str, Any] | None) -> TodoSettings:
    """把 JSON 字典规范化为 `TodoSettings`；非法值按默认回退，不抛异常。"""
    if not isinstance(data, dict):
        return TodoSettings()
    raw_group = data.get("group_by")
    group_by = raw_group.strip().lower() if isinstance(raw_group, str) else "day"
    if group_by not in TODO_GROUPINGS:
        group_by = "day"
    raw_title = data.get("title")
    title = raw_title.strip() if isinstance(raw_title, str) else ""
    if not title:
        title = TODO_TITLE
    raw_priority = data.get("priority")
    priority = raw_priority.strip() if isinstance(raw_priority, str) else ""
    default = TodoSettings()
    return TodoSettings(
        window_days=_valid_window(data.get("window_days")),
        windows=_valid_windows(data.get("windows")),
        priority=priority,
        high_only=_valid_bool(data.get("high_only")),
        group_by=group_by,
        dedupe=_valid_bool(data.get("dedupe")),
        title=title,
        pinned=_valid_pinned(data.get("pinned")),
        review=_valid_bool(data.get("review")),
        remind=_valid_bool(data.get("remind")),
        ttl_by_priority=_valid_ttl_by_priority(data.get("ttl_by_priority")),
        due_grace_days=_valid_non_negative_int(
            data.get("due_grace_days"), default.due_grace_days, maximum=365
        ),
        auto_extend_on_mention=(
            _valid_optional_bool(
                data.get("auto_extend_on_mention"), default.auto_extend_on_mention
            )
            if "auto_extend_on_mention" in data
            else default.auto_extend_on_mention
        ),
        archive_retention_days=_valid_non_negative_int(
            data.get("archive_retention_days"), default.archive_retention_days, maximum=3650
        ),
        auto_reconcile=AutoReconcileSettings.from_dict(data.get("auto_reconcile")),
        sync_markdown_checkbox=(
            _valid_optional_bool(
                data.get("sync_markdown_checkbox"), default.sync_markdown_checkbox
            )
            if "sync_markdown_checkbox" in data
            else default.sync_markdown_checkbox
        ),
    )


def load_todo_settings(todo: Path) -> TodoSettings:
    """只读加载待办配置；文件缺失 / 损坏时回退默认值。"""
    path = todo_config_root(todo) / TODO_SETTINGS_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return TodoSettings()
    return todo_settings_from_dict(data)


def save_todo_settings(root: Path, settings: TodoSettings) -> Path:
    """把待办配置原子写入数据根 `.chatsift-todo.json`。"""
    target = Path(root) / TODO_SETTINGS_FILE
    text = json.dumps(settings.as_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    return write_text_atomic(target, text)


def filter_open_todos(
    items: list[OpenTodo],
    *,
    priority: str = "",
    high_only: bool = False,
    dedupe: bool = False,
    pinned: tuple[str, ...] | list[str] = (),
) -> list[OpenTodo]:
    """按优先级过滤、跨天去重并标记 / 置顶固定待办（保持输入顺序）。"""
    pinned_list = [str(item).strip() for item in pinned if str(item).strip()]
    filtered = list(items)
    if priority:
        wanted = priority.strip()
        filtered = [item for item in filtered if item.priority == wanted]
    if high_only:
        filtered = [item for item in filtered if item.priority == "高"]
    if dedupe:
        positions: dict[str, int] = {}
        unique: list[OpenTodo] = []
        for item in filtered:
            key = item.text.strip()
            if key in positions:
                index = positions[key]
                existing = unique[index]
                merged = replace(
                    existing,
                    priority=existing.priority or item.priority,
                    source=existing.source or item.source,
                    project=existing.project or item.project,
                    duplicate_days=tuple(
                        dict.fromkeys((*existing.duplicate_days, item.day))
                    ),
                )
                unique[index] = merged
                continue
            positions[key] = len(unique)
            unique.append(item)
        filtered = unique
    if pinned_list:
        order = {text: index for index, text in enumerate(pinned_list)}
        marked = [
            replace(item, pinned=True) if item.text in order else item
            for item in filtered
        ]
        marked.sort(
            key=lambda item: (
                0 if item.pinned else 1,
                order.get(item.text, 0) if item.pinned else 0,
            )
        )
        filtered = marked
    return filtered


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


def _todo_fields_full(rest: list[str]) -> tuple[str, str, str, str, str]:
    """从 `｜` 切出的后续段里取首个 优先级 / 来源 / 项目 / 说明 / 截止 字段。"""
    priority: str | None = None
    source: str | None = None
    project: str | None = None
    detail: str | None = None
    due_at: str | None = None
    for part in rest:
        segment = part.strip()
        if priority is None and segment.startswith(("优先级：", "优先级:")):
            priority = segment[len("优先级：") :].strip()
        if source is None and segment.startswith(("来源：", "来源:")):
            source = segment[len("来源：") :].strip()
        if project is None and segment.startswith(("项目：", "项目:")):
            project = segment[len("项目：") :].strip()
        if detail is None and segment.startswith(("说明：", "说明:")):
            detail = segment[len("说明：") :].strip()
        if due_at is None and segment.startswith(("截止：", "截止:")):
            due_at = segment[len("截止：") :].strip()
    return priority or "", source or "", project or "", detail or "", due_at or ""


def _todo_fields(rest: list[str]) -> tuple[str, str, str]:
    """从 `｜` 切出的后续段里取首个 优先级 / 来源 / 项目 字段。"""
    priority, source, project, _, _ = _todo_fields_full(rest)
    return priority, source, project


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
        priority, source, project, detail, due_at = _todo_fields_full(parts[1:])
        items.append(
            OpenTodo(
                day=day,
                text=item_text,
                priority=priority,
                source=source,
                file=path,
                project=project,
                detail=detail,
                due_at=due_at,
            )
        )
    return items


def scan_open_todos(
    todo: Path,
    *,
    today: date | None = None,
    days: int = TODO_WINDOW_DAYS,
    priority: str = "",
    high_only: bool = False,
    dedupe: bool = False,
    pinned: tuple[str, ...] | list[str] = (),
) -> list[OpenTodo]:
    """只读扫描待办目录直接子文件，收集窗口内 ``## 待办`` 的未勾选条目。

    窗口为闭区间 ``[today - (days - 1) 天, today]``；按日期倒序、同日保持原行序；
    跳过坏文件 / 坏编码 / 符号链接 / 非法日期文件名，不改原文件。
    可选的优先级过滤、跨天去重与置顶（P1）不改变默认结果。
    """
    anchor = today or date.today()
    window = _valid_window(days)
    start = anchor - timedelta(days=window - 1)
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
    return filter_open_todos(
        found,
        priority=priority,
        high_only=high_only,
        dedupe=dedupe,
        pinned=pinned,
    )


def _relative_link(target: Path, base: Path) -> str:
    """从生成页所在目录到待办文件的相对 POSIX 路径。"""
    return Path(os.path.relpath(Path(target), Path(base))).as_posix()


def _todo_entry(item: OpenTodo, wiki_dir: Path, *, include_day: bool = False) -> str:
    entry = f"- [ ] {item.text}"
    if item.priority:
        entry += f"｜优先级：{item.priority}"
    if item.source:
        entry += f"｜来源：{item.source}"
    if item.project:
        entry += f"｜项目：{item.project}"
    if include_day:
        entry += f"｜日期：{item.day}"
    if item.duplicate_days:
        entry += f"｜另见：{'、'.join(item.duplicate_days)}"
    entry += f"｜[原待办]({_relative_link(item.file, wiki_dir)})"
    return entry


def _todo_period_label(day: str, group_by: str) -> str:
    """把日期归入 ISO 周（``YYYY-Www``）或月份（``YYYY-MM``）。"""
    try:
        value = date.fromisoformat(day)
    except ValueError:
        return day
    if group_by == "month":
        return value.strftime("%Y-%m")
    year, week, _ = value.isocalendar()
    return f"{year}-W{week:02d}"


def _render_todo_groups(
    items: list[OpenTodo], wiki_dir: Path, *, group_by: str
) -> list[str]:
    """按置顶 / 日期 / 来源 / 项目分组渲染条目。"""
    lines: list[str] = []
    pinned_items = [item for item in items if item.pinned]
    rest = [item for item in items if not item.pinned]
    if pinned_items:
        lines.extend(["", "## 置顶", ""])
        lines.extend(_todo_entry(item, wiki_dir, include_day=True) for item in pinned_items)
    if group_by == "source":
        groups: dict[str, list[OpenTodo]] = {}
        for item in rest:
            groups.setdefault(item.source or "未标注来源", []).append(item)
        for label, members in groups.items():
            lines.extend(["", f"## 来源：{label}", ""])
            lines.extend(_todo_entry(item, wiki_dir, include_day=True) for item in members)
        return lines
    if group_by == "project":
        groups = {}
        for item in rest:
            groups.setdefault(item.project or "未标注项目", []).append(item)
        for label, members in groups.items():
            lines.extend(["", f"## 项目：{label}", ""])
            lines.extend(_todo_entry(item, wiki_dir, include_day=True) for item in members)
        return lines
    if group_by in ("week", "month"):
        groups = {}
        for item in rest:
            groups.setdefault(_todo_period_label(item.day, group_by), []).append(item)
        for label, members in groups.items():
            lines.extend(["", f"## {label}", ""])
            lines.extend(_todo_entry(item, wiki_dir, include_day=True) for item in members)
        return lines
    current_day: str | None = None
    for item in rest:
        if item.day != current_day:
            current_day = item.day
            lines.extend(["", f"## {item.day}", ""])
        lines.append(_todo_entry(item, wiki_dir))
    return lines


def _ledger_open_todos(
    todo: Path,
    anchor: date,
    cfg: TodoSettings,
    *,
    window: int | None = None,
) -> list[OpenTodo] | None:
    """账本存在时从 SSOT 派生公开待办；不存在返回 None（回退旧扫描）。"""
    from chatsift import todo_ledger

    ledger = todo_ledger.load_ledger(todo)
    if ledger is None:
        return None
    todo_ledger.apply_ttl(ledger, cfg, today=anchor)
    mapped: list[OpenTodo] = []
    for entry in ledger.items:
        if entry.status not in todo_ledger.ACTIVE_STATUSES:
            continue
        day = entry.last_seen_day or (entry.sources[-1].day if entry.sources else "")
        if window is not None and day:
            try:
                day_value = date.fromisoformat(day[:10])
            except ValueError:
                day_value = anchor
            start = anchor - timedelta(days=window - 1)
            if day_value < start or day_value > anchor:
                continue
        source = entry.sources[-1] if entry.sources else None
        file_path = todo / f"{day}.md" if day else todo
        if source is not None and source.file:
            candidate = Path(source.file)
            file_path = candidate if candidate.is_absolute() else (todo / candidate)
        duplicate_days = tuple(
            day_item for day_item in entry.seen_days if day_item != day
        )
        mapped.append(
            OpenTodo(
                day=day,
                text=entry.title,
                priority=entry.priority,
                source=source.agent if source is not None else "",
                file=file_path,
                project=entry.project,
                pinned=entry.pinned,
                duplicate_days=duplicate_days,
                detail=entry.detail,
                due_at=entry.ttl.due_at or "",
            )
        )
    mapped.sort(
        key=lambda item: (
            0 if item.pinned else 1,
            item.day,
        )
    )
    mapped.sort(key=lambda item: item.day, reverse=True)
    mapped.sort(key=lambda item: 0 if item.pinned else 1)
    return filter_open_todos(
        mapped,
        priority=cfg.priority,
        high_only=cfg.high_only,
        dedupe=False,
        pinned=cfg.pinned,
    )


def render_todo_overview(
    todo: Path,
    wiki: Path,
    *,
    today: date | None = None,
    settings: TodoSettings | None = None,
    days: int | None = None,
    title: str | None = None,
    group_by: str | None = None,
) -> str:
    """生成 ``wiki/TODO.md``：优先从账本派生，没有账本时回退旧扫描。"""
    anchor = today or date.today()
    cfg = settings or load_todo_settings(todo)
    window = _valid_window(days if days is not None else cfg.window_days)
    heading = (title or cfg.title or TODO_TITLE).strip() or TODO_TITLE
    grouping = group_by if group_by in TODO_GROUPINGS else cfg.group_by
    start = anchor - timedelta(days=window - 1)
    ledger_items = _ledger_open_todos(todo, anchor, cfg, window=window)
    if ledger_items is not None:
        items = ledger_items
    else:
        items = scan_open_todos(
            todo,
            today=anchor,
            days=window,
            priority=cfg.priority,
            high_only=cfg.high_only,
            dedupe=cfg.dedupe,
            pinned=cfg.pinned,
        )
    wiki_dir = Path(wiki)
    lines = [
        "---",
        f"title: {heading}",
        "type: wiki-todo",
        f"updated: {anchor.isoformat()}",
        f"window_days: {window}",
        f"open_count: {len(items)}",
        "---",
        "",
        f"# {heading}",
        "",
    ]
    if not items:
        lines.extend(
            [
                f"最近 {window} 天（{start.isoformat()} ~ {anchor.isoformat()}）"
                "没有未完成的待办。",
                "",
                "只读汇总：回原待办页勾选 `- [x]` 后下次刷新移除。",
            ]
        )
        return "\n".join(lines) + "\n"

    lines.append(
        f"最近 {window} 天（{start.isoformat()} ~ {anchor.isoformat()}）"
        f"未勾选待办共 {len(items)} 条（只读汇总，回原待办页勾选 `- [x]` 后下次刷新移除）。"
    )
    lines.extend(_render_todo_groups(items, wiki_dir, group_by=grouping))
    return "\n".join(lines) + "\n"


def render_review_overview(
    todo: Path,
    wiki: Path,
    *,
    today: date | None = None,
    settings: TodoSettings | None = None,
) -> str:
    """生成 ``wiki/REVIEW.md``：`QUESTIONS.md` 与 `TODO.md` 的联合只读总览。"""
    anchor = today or date.today()
    cfg = settings or load_todo_settings(todo)
    window = _valid_window(cfg.window_days)
    wiki_dir = Path(wiki)
    ledger_items = _ledger_open_todos(todo, anchor, cfg, window=window)
    if ledger_items is not None:
        items = ledger_items
    else:
        items = scan_open_todos(
            todo,
            today=anchor,
            days=window,
            priority=cfg.priority,
            high_only=cfg.high_only,
            dedupe=cfg.dedupe,
            pinned=cfg.pinned,
        )
    pending = _scan_pending(todo)
    lines = [
        "---",
        f"title: {REVIEW_TITLE}",
        "type: wiki-review",
        f"updated: {anchor.isoformat()}",
        f"todo_open_count: {len(items)}",
        f"pending_count: {len(pending)}",
        "---",
        "",
        f"# {REVIEW_TITLE}",
        "",
        f"- [跨天未完成待办](TODO.md)（{len(items)} 条，最近 {window} 天）",
        f"- [开放问题](QUESTIONS.md)（{len(pending)} 条）",
    ]
    if items:
        lines.extend(["", "## 未完成待办", ""])
        for item in items:
            detail = ""
            if item.priority:
                detail += f"｜优先级：{item.priority}"
            if item.project:
                detail += f"｜项目：{item.project}"
            if item.duplicate_days:
                detail += f"｜另见：{'、'.join(item.duplicate_days)}"
            lines.append(
                f"- [ ] {item.day} · {item.text}"
                + detail
                + f"｜[原待办]({_relative_link(item.file, wiki_dir)})"
            )
    else:
        lines.extend(["", f"最近 {window} 天没有未完成的待办。"])
    if pending:
        lines.extend(["", "## 待解决", ""])
        lines.extend(f"- {text}（来源：`{stem}`）" for stem, text in pending)
    else:
        lines.extend(["", "当前没有未解决条目。"])
    return "\n".join(lines) + "\n"


def render_todo_pages(
    todo: Path,
    wiki: Path,
    *,
    today: date | None = None,
    settings: TodoSettings | None = None,
) -> dict[Path, str]:
    """渲染主 ``TODO.md``、额外窗口页 ``TODO-<N>.md`` 与联合总览 ``REVIEW.md``。"""
    anchor = today or date.today()
    cfg = settings or load_todo_settings(todo)
    wiki_dir = Path(wiki)
    kwargs: dict[str, Any] = {}
    if settings is not None:
        kwargs["settings"] = cfg
    pages: dict[Path, str] = {
        wiki_dir / "TODO.md": render_todo_overview(
            todo, wiki_dir, today=anchor, **kwargs
        )
    }
    for window in cfg.windows:
        pages[wiki_dir / f"TODO-{window}.md"] = render_todo_overview(
            todo, wiki_dir, today=anchor, days=window, **kwargs
        )
    if cfg.review:
        pages[wiki_dir / "REVIEW.md"] = render_review_overview(
            todo, wiki_dir, today=anchor, **kwargs
        )
    return pages


def write_todo_overview(
    wiki: Path,
    todo: Path,
    *,
    today: date | None = None,
    settings: TodoSettings | None = None,
) -> Path:
    """渲染并批量原子替换 ``TODO.md`` / 多窗口页 / ``REVIEW.md``，返回主页面路径。"""
    wiki_dir = Path(wiki)
    pages = render_todo_pages(todo, wiki_dir, today=today, settings=settings)
    write_texts_atomic(pages)
    return wiki_dir / "TODO.md"


def _set_todo_checkbox(
    todo: Path,
    day: str,
    text: str,
    *,
    checked: bool,
    now: datetime | None = None,
) -> Path:
    """把指定日期待办里的第一条匹配行改成 ``- [x]`` / ``- [ ]``（写前备份）。

    只在 ``## 待办`` 小节内匹配 ``- [ ]``（勾选）或 ``- [x]``（取消勾选）且首段
    文本完全相同的行；备份写到数据根 ``.backups/todo/<时间戳>/<相对路径>``。
    """
    todo_root = Path(todo)
    if not TODO_DAY_FILE.match(f"{day}.md"):
        raise ValueError(f"日期格式应为 YYYY-MM-DD，收到：{day}")
    try:
        date.fromisoformat(day)
    except ValueError as exc:
        raise ValueError(f"非法日期：{day}") from exc
    path = todo_root / f"{day}.md"
    try:
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError(f"待办文件不存在：{path}")
        original = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"待办文件不是合法 UTF-8：{path}") from exc
    lines = original.splitlines(keepends=True)
    inside = False
    fence: str | None = None
    changed = False
    source_marker = "- [ ]" if checked else "- [x]"
    target_marker = "- [x]" if checked else "- [ ]"
    for index, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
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
        if not inside or not line.startswith(source_marker):
            continue
        after = line[len(source_marker) :]
        if not after[:1].isspace():
            continue
        body = after.lstrip()
        if body.split("｜")[0].strip() != text.strip():
            continue
        ending = raw[len(line) :]
        lines[index] = target_marker + line[len(source_marker) :] + ending
        changed = True
        break
    if not changed:
        label = "未完成待办" if checked else "已完成待办"
        raise ValueError(f"未找到{label}：{day}｜{text}")
    root = todo_config_root(todo_root)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    backup_root = root / ".backups" / "todo"
    folder = backup_root / stamp
    suffix = 2
    while folder.exists():
        folder = backup_root / f"{stamp}-{suffix}"
        suffix += 1
    backup = (
        folder / "raw" / "todo" / path.name
        if todo_root.parent.name == "raw"
        else folder / path.parent.name / path.name
    )
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup)
    write_text_atomic(path, "".join(lines))
    return path


def complete_open_todo(
    todo: Path,
    day: str,
    text: str,
    *,
    now: datetime | None = None,
) -> Path:
    """把指定日期待办里的第一条匹配未完成行改为 ``- [x]``（写前备份，原子替换）。

    只在 ``## 待办`` 小节内匹配行首 ``- [ ]`` 且首段文本完全相同的行；
    备份写到数据根 ``.backups/todo/<时间戳>/<相对路径>``。返回被修改的原文件路径。
    """
    return _set_todo_checkbox(todo, day, text, checked=True, now=now)


def reopen_todo_line(
    todo: Path,
    day: str,
    text: str,
    *,
    now: datetime | None = None,
) -> Path:
    """把指定日期待办里第一条匹配的 ``- [x]`` 改回 ``- [ ]``（写前备份）。"""
    return _set_todo_checkbox(todo, day, text, checked=False, now=now)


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
    """重写 ``overview.md`` / ``QUESTIONS.md`` / ``TODO.md`` / ``REVIEW.md``（只读统计，不碰页面）。

    先渲染全部文本（含配置的多窗口 ``TODO-<N>.md``），再批量原子替换；任一项失败
    整批回滚（恢复旧字节或删除新建文件），渲染失败不触碰磁盘。
    """
    wiki_dir = Path(wiki)
    overview = wiki_dir / "overview.md"
    questions = wiki_dir / "QUESTIONS.md"
    overview_text = render_overview(wiki_dir)
    questions_text = render_questions(todo)
    texts: dict[Path, str] = {overview: overview_text, questions: questions_text}
    texts.update(render_todo_pages(todo, wiki_dir, today=today))
    return write_texts_atomic(texts)


def write_generated(root: Path) -> list[Path]:
    """重写 index / overview / QUESTIONS / TODO / REVIEW 等，并刷新关系块与结构图（``root`` = 知识库根）。"""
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
