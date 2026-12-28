"""Skill 化提示词：用「入口 + 片段」组织提示词，便于升级与拆解。

一个 skill 是 `skills/<name>/` 目录：

```text
skills/sift-daily-summary/
├── SKILL.md              # 入口：frontmatter + 流程，体内用 {{include 相对路径}} 组合片段
└── fragments/
    ├── rules.md
    ├── output.md
    └── sections/01-questions.md ...
```

两种渲染模式：

- **粘贴模式**（`sift prompt`）：展开片段并替换成具体日期/来源，输出可直接粘给 agent 的提示词。
- **安装模式**（`sift setup-skills`）：展开片段但把日期/来源保留为「今天」「本来源名」，
  由 agent 在运行时自行替换；同时保留 frontmatter，让 agent 能识别这个 skill。
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from string import Template

SKILLS_ROOT = Path(__file__).resolve().parent / "skills"

CLAUDE_SKILLS = Path.home() / ".claude" / "skills"
CODEX_SKILLS = Path.home() / ".codex" / "skills"
OPENCODE_SKILLS = Path.home() / ".config" / "opencode" / "skills"
GEMINI_SKILLS = Path.home() / ".gemini" / "skills"
ANTIGRAVITY_SKILLS = Path.home() / ".gemini" / "config" / "skills"

BACKUP_DIR_NAME = ".codex-backups"
MAX_BACKUPS = 20
MAX_INCLUDE_DEPTH = 8

INCLUDE_RE = re.compile(r"\{\{\s*include\s+([^{}\s][^{}]*?)\s*\}\}")

# 安装模式下这两个变量保留为占位语义，由 agent 在输出时替换
SKILL_MODE_VARS = {"date": "今天", "source": "本来源名"}


@dataclass(frozen=True)
class RawBlock:
    """解析器无法结构化的嵌套块：原样保存，渲染时逐行写回，避免丢字段。"""

    lines: tuple[str, ...]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


FrontValue = str | list[str] | RawBlock


@dataclass(frozen=True)
class Skill:
    """一个可渲染、可安装的提示词单元。"""

    name: str
    description: str
    version: str
    path: Path
    frontmatter: dict[str, FrontValue]
    body: str

    @property
    def dir(self) -> Path:
        return self.path.parent


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _front_text(value: FrontValue | None) -> str:
    """把 frontmatter 值压成纯文本，供 name / description / version 使用。"""
    if value is None:
        return ""
    if isinstance(value, list):
        return "；".join(value)
    if isinstance(value, RawBlock):
        return value.text
    return value


def _indented_block(lines: list[str], start: int) -> tuple[list[str], int]:
    """从 start 起收集缩进块（保留内部空行，遇到顶格行停止），返回 (块, 下一行下标)。"""
    block: list[str] = []
    i = start
    while i < len(lines):
        line = lines[i].rstrip("\n")
        if line.strip() and not line.startswith((" ", "\t")):
            break
        block.append(line)
        i += 1
    while block and not block[-1].strip():
        block.pop()
    return block, i


def _fold_block_scalar(block: list[str], *, folded: bool) -> str:
    """把 `|` / `>` 块标量折成字符串：`|` 保留换行，`>` 段内用空格连接。"""
    indents = [len(line) - len(line.lstrip()) for line in block if line.strip()]
    indent = min(indents) if indents else 0
    lines = [line[indent:] if line.strip() else "" for line in block]
    if not folded:
        return "\n".join(lines).strip("\n")

    paragraphs: list[str] = []
    current: list[str] = []
    for line in lines:
        if line.strip():
            current.append(line.strip())
        elif current:
            paragraphs.append(" ".join(current))
            current = []
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


def _parse_frontmatter(text: str) -> tuple[dict[str, FrontValue], str]:
    """拆出 frontmatter，返回 (字段, 正文)。

    支持 agent 的 SKILL.md 里常见的四类写法：

    - 标量：``name: x``、``version: "1.0.0"``
    - 行内列表：``allowed-tools: [Read, Grep]``
    - 块列表：``allowed-tools:`` 后跟 ``  - Read``
    - 块标量：``description: >`` / ``|`` 后跟缩进正文

    读不懂的嵌套映射会用 ``RawBlock`` 原样保留，渲染时逐行写回，不会悄悄丢字段。
    """
    if not text.startswith("---"):
        return {}, text

    lines = text.splitlines(keepends=True)
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text

    meta: dict[str, FrontValue] = {}
    index = 1
    while index < end:
        line = lines[index].rstrip("\n")
        index += 1
        # 顶格行才是新字段；注释与被缩进的行由各自的收尾逻辑消费
        if not line.strip() or line.lstrip().startswith("#") or line.startswith((" ", "\t")):
            continue
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key, value = key.strip(), value.strip()

        if value in ("|", ">", "|-", ">-", "|+", ">+"):
            block, index = _indented_block(lines, index)
            meta[key] = _fold_block_scalar(block, folded=value.startswith(">"))
            continue

        if not value:
            block, index = _indented_block(lines, index)
            items = [
                _strip_quotes(item.strip()[2:]) for item in block if item.strip().startswith("- ")
            ]
            if items and len(items) == len([item for item in block if item.strip()]):
                meta[key] = items
            elif block:
                meta[key] = RawBlock(tuple(block))  # 嵌套映射：原样保留
            else:
                meta[key] = ""
            continue

        if value.startswith("[") and value.endswith("]"):
            meta[key] = [_strip_quotes(item) for item in value[1:-1].split(",") if item.strip()]
            continue

        meta[key] = _strip_quotes(value)

    return meta, "".join(lines[end + 1 :]).lstrip("\n")


def _expand_includes(text: str, base: Path, stack: tuple[Path, ...] = ()) -> str:
    """递归展开 `{{include 路径}}`；限制在 skill 目录内，并检测循环引用。"""
    if len(stack) > MAX_INCLUDE_DEPTH:
        raise ValueError(f"include 嵌套超过 {MAX_INCLUDE_DEPTH} 层：{base}")

    def replace(match: re.Match[str]) -> str:
        target = (base / match.group(1)).resolve()
        if base.resolve() != target and base.resolve() not in target.parents:
            raise ValueError(f"include 路径越界：{match.group(1)}")
        if not target.is_file():
            raise FileNotFoundError(f"include 文件不存在：{target}")
        if target in stack:
            raise ValueError(f"include 循环引用：{target}")
        return _expand_includes(target.read_text(encoding="utf-8"), base, stack + (target,))

    return INCLUDE_RE.sub(replace, text)


def list_skills(root: Path | None = None) -> list[Skill]:
    """列出所有内置 skill（按名称排序）。"""
    base = root or SKILLS_ROOT
    if not base.is_dir():
        return []
    skills: list[Skill] = []
    for entry in sorted(base.iterdir()):
        skill_file = entry / "SKILL.md"
        if not skill_file.is_file():
            continue
        meta, body = _parse_frontmatter(skill_file.read_text(encoding="utf-8"))
        skills.append(
            Skill(
                name=_front_text(meta.get("name")) or entry.name,
                description=_front_text(meta.get("description")),
                version=_front_text(meta.get("version")),
                path=skill_file,
                frontmatter=meta,
                body=body,
            )
        )
    return skills


def get_skill(name: str, root: Path | None = None) -> Skill:
    for skill in list_skills(root):
        if skill.name == name or skill.dir.name == name:
            return skill
    available = ", ".join(s.name for s in list_skills(root)) or "（无）"
    raise KeyError(f"找不到 skill：{name}；可用：{available}")


def render_body(
    name: str,
    date: str | None = None,
    source: str | None = None,
    root: Path | None = None,
) -> str:
    """展开片段并替换占位符，返回可直接使用的提示词正文（不含 SKILL.md 的 frontmatter）。"""
    skill = get_skill(name, root)
    expanded = _expand_includes(skill.body, skill.dir)
    variables = {"date": date or "$date", "source": source or "$source"}
    return Template(expanded).safe_substitute(variables).strip() + "\n"


def _yaml_scalar(value: str) -> str:
    """按需给标量加引号，保证「渲染 → 再解析」后语义不变。"""
    needs_quote = (
        value == ""
        or value[0] in "-?:,[]{}#&*!|>'\"%@` \t"
        or value[-1] in " \t"
        or ": " in value
        or " #" in value
        or value.lower() in {"true", "false", "yes", "no", "null", "~", "on", "off"}
    )
    return json.dumps(value, ensure_ascii=False) if needs_quote else value


def render_skill_document(name: str, root: Path | None = None) -> str:
    """渲染成可直接安装的 SKILL.md：保留 frontmatter，占位符保留为业务语义。"""
    skill = get_skill(name, root)
    expanded = _expand_includes(skill.body, skill.dir)
    body = Template(expanded).safe_substitute(SKILL_MODE_VARS).strip()

    meta = dict(skill.frontmatter)
    meta["name"] = skill.name
    front_lines = ["---"]
    for key, value in meta.items():
        if isinstance(value, list):
            front_lines.append(f"{key}:")
            front_lines.extend(f"  - {_yaml_scalar(item)}" for item in value)
        elif isinstance(value, RawBlock):
            front_lines.append(f"{key}:")
            front_lines.extend(value.lines)
        elif key == "version":
            # 版本号保持带引号，和已有 skill 的写法一致
            front_lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
        else:
            front_lines.append(f"{key}: {_yaml_scalar(value)}")
    front_lines.append("---")
    return "\n".join(front_lines) + "\n\n" + body + "\n"


def _backup_skill(path: Path, backup_root: Path) -> Path:
    """备份将被覆盖的 SKILL.md 到 backup_root，保留最近 MAX_BACKUPS 份。"""
    backup_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = backup_root / f"{path.parent.name}.SKILL.md.{stamp}"
    shutil.copy2(path, target)

    backups = sorted(backup_root.glob(f"{path.parent.name}.SKILL.md.*"))
    for old in backups[:-MAX_BACKUPS]:
        old.unlink()
    return target


def install(
    agents: set[str],
    remove: bool = False,
    dry_run: bool = False,
    roots: dict[str, Path] | None = None,
    source_root: Path | None = None,
    names: list[str] | None = None,
) -> list[str]:
    """把内置 skill 安装到各 agent 的 skills 目录，返回结果描述行。

    ``names`` 省略时安装全部内置 skill；测试与按需安装可只给其中几个。
    """
    targets = roots or {
        "claude": CLAUDE_SKILLS,
        "codex": CODEX_SKILLS,
        "opencode": OPENCODE_SKILLS,
        "gemini": GEMINI_SKILLS,
        "antigravity": ANTIGRAVITY_SKILLS,
    }
    results: list[str] = []
    skills = [get_skill(name, source_root) for name in names] if names else list_skills(source_root)

    for agent in sorted(agents):
        base = targets[agent]
        for skill in skills:
            dest_dir = base / skill.name
            dest_file = dest_dir / "SKILL.md"

            if remove:
                if dest_file.is_file():
                    if not dry_run:
                        shutil.rmtree(dest_dir)
                    verb = "将移除" if dry_run else "已移除"
                    results.append(f"{dest_dir}：{verb}")
                else:
                    results.append(f"{dest_dir}：未安装，无需移除")
                continue

            content = render_skill_document(skill.name, source_root)
            existed = dest_file.is_file()
            if existed and dest_file.read_text(encoding="utf-8") == content:
                results.append(f"{dest_file}：已是最新，无变更")
                continue

            if not dry_run:
                if existed:
                    _backup_skill(dest_file, base / BACKUP_DIR_NAME)
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest_file.write_text(content, encoding="utf-8")

            verb = "将安装" if dry_run else "已安装"
            note = "（覆盖旧版，已备份）" if existed and not dry_run else ""
            note = "（dry-run，未写盘）" if dry_run else note
            results.append(f"{dest_file}：{verb}{note}")

    return results
