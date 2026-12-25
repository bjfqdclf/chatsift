"""把 schema 2 的每日总结解析回结构化对象，供索引、检索与二次处理。

约定（由 ``skills/sift-daily-summary`` 保证）：

- frontmatter 提供 ``date`` / ``source`` / ``schema`` / ``tags`` / ``projects``；
- 正文按 ``## 标题`` 切段，标题与 ``schemas.SECTION_FIELDS`` 一一对应；
- 条目是「- 」开头的列表项，行内字段用全角竖线 ``｜`` 分隔，写「字段名：值」；
- 问答条目用两空格缩进的子行承载 ``答`` / ``依据`` / ``标签``；
- 代码条目是「用途」行 + 紧跟的围栏代码块。

解析是宽容的：认不出的字段会并入前一个字段的值，不会因为多写一行就整条丢弃。
"""

from __future__ import annotations

import re
from datetime import date

from chatsift.schemas import (
    SECTION_FIELDS,
    CodeSnippet,
    DecisionItem,
    DoneItem,
    KnowledgeItem,
    PendingItem,
    QAPair,
    SessionSummary,
    SkillItem,
    TodoItem,
)

SEP = "｜"

_HEADING_RE = re.compile(r"^##\s+(?P<title>.+?)\s*$")
_BULLET_RE = re.compile(r"^- (?P<body>.*)$")
_FENCE_RE = re.compile(r"^```(?P<lang>[\w+-]*)\s*$")
_SUBFIELD_RE = re.compile(r"^(?P<name>答|依据|标签)：\s*(?P<value>.*)$")
_STEP_RE = re.compile(r"\d\)\s*")

UNKNOWN = ""


def _schema_version(raw: object) -> int:
    """frontmatter 里没有 schema 字段的是 v1 旧笔记，如实返回 1。"""
    try:
        return int(str(raw))
    except (TypeError, ValueError):
        return 1


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


_PLACEHOLDER_PROJECTS = frozenset(
    {"无", "空", "略", "未标注", "unknown", "none", "null", "n/a", "na", "-", "—"}
)
_PROJECT_SPLIT_RE = re.compile(r"[,，]")


def _clean_project_name(value: str) -> str:
    text = value.strip()
    while len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return re.sub(r"\s+", " ", text)


def normalize_projects(value: object) -> list[str]:
    """把 frontmatter / 来源里的 projects 归一化为去重保序的字符串列表。

    接受列表 / 元组 / 字符串（字符串按中英文逗号分隔）；去掉首尾空白、折叠
    内部连续空白、去掉包裹引号，过滤空串与占位词，按 casefold 去重并保留
    首次出现时的原始写法与顺序。非字符串元素与无法识别的输入按空处理。
    """
    if isinstance(value, str):
        raw_items: list[object] = _PROJECT_SPLIT_RE.split(value)
    elif isinstance(value, (list, tuple)):
        raw_items = list(value)
    else:
        return []

    projects: list[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, str):
            continue
        name = _clean_project_name(raw)
        if not name:
            continue
        key = name.casefold()
        if key in _PLACEHOLDER_PROJECTS or key in seen:
            continue
        seen.add(key)
        projects.append(name)
    return projects


def parse_frontmatter(markdown: str) -> tuple[dict[str, object], str]:
    """解析顶层 frontmatter，支持 ``key: value`` 与 ``key:`` 后跟 ``- item`` 的列表。"""
    if not markdown.startswith("---"):
        return {}, markdown

    lines = markdown.splitlines()
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        # agent 漏写结束符时，退化到「正文第一个二级标题之前」这段
        body_start = next(
            (i for i in range(1, len(lines)) if lines[i].startswith("## ")),
            None,
        )
        if body_start is None:
            return {}, markdown
        end = body_start - 1

    meta: dict[str, object] = {}
    current_list: list[str] | None = None
    for raw in lines[1:end]:
        if not raw.strip():
            continue
        stripped = raw.strip()
        if stripped.startswith("- ") and current_list is not None:
            current_list.append(_strip_quotes(stripped[2:]))
            continue
        current_list = None
        key, sep, value = raw.partition(":")
        if not sep:
            continue
        key, value = key.strip(), value.strip()
        if not value:
            current_list = []
            meta[key] = current_list
        elif value.startswith("[") and value.endswith("]"):
            items = [v.strip() for v in value[1:-1].split(",") if v.strip()]
            meta[key] = [_strip_quotes(v) for v in items]
        else:
            meta[key] = _strip_quotes(value)
    return meta, "\n".join(lines[end + 1 :])


def split_sections(markdown: str) -> dict[str, list[str]]:
    """按 ``## 标题`` 切段，返回 标题 -> 行列表（保留原始行）。"""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    in_fence = False
    for line in markdown.splitlines():
        if _FENCE_RE.match(line.strip()):
            in_fence = not in_fence
            if current is not None:
                sections[current].append(line)
            continue
        match = _HEADING_RE.match(line) if not in_fence else None
        if match:
            current = match.group("title")
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    return sections


def split_fields(text: str) -> dict[str, str]:
    """把「名：值｜名：值」拆成字典；没有字段名的片段并入上一个值。"""
    fields: dict[str, str] = {}
    last_key: str | None = None
    for chunk in text.split(SEP):
        chunk = chunk.strip()
        if not chunk:
            continue
        key, sep, value = chunk.partition("：")
        if sep and key and " " not in key and len(key) <= 6:
            fields[key.strip()] = value.strip()
            last_key = key.strip()
        elif last_key:
            fields[last_key] = f"{fields[last_key]}{SEP}{chunk}".strip()
        else:
            fields[UNKNOWN] = f"{fields.get(UNKNOWN, '')}{chunk}".strip()
    return fields


def _sub_value(value: str) -> tuple[str, dict[str, str]]:
    """拆开子行值里追加的字段：``多工作区｜依据：对话｜标签：#git``。

    返回 (主值, 其余字段)。没有追加字段时主值就是原值。
    """
    fields = split_fields(value)
    main = fields.pop(UNKNOWN, "")
    return main, fields


def _is_empty(line: str) -> bool:
    return line.strip() in {"无", ""}


def _parse_done(lines: list[str]) -> list[DoneItem]:
    items: list[DoneItem] = []
    for line in lines:
        match = _BULLET_RE.match(line)
        if not match:
            continue
        fields = split_fields(match.group("body"))
        action = fields.get("完成") or fields.get(UNKNOWN, "")
        if not action:
            continue
        items.append(
            DoneItem(
                action=action,
                output=fields.get("产出", ""),
                verify=fields.get("验证", ""),
            )
        )
    return items


def _parse_qa(lines: list[str]) -> list[QAPair]:
    items: list[QAPair] = []
    current: dict[str, str] | None = None
    tags: list[str] = []

    def flush() -> None:
        nonlocal current, tags
        if current and current.get("question"):
            items.append(
                QAPair(
                    question=current["question"],
                    answer=current.get("answer", ""),
                    basis=current.get("basis", ""),
                    tags=list(tags),
                )
            )
        current, tags = None, []

    for line in lines:
        match = _BULLET_RE.match(line)
        if match:
            flush()
            fields = split_fields(match.group("body"))
            question = fields.get("问") or fields.get(UNKNOWN, "")
            if question:
                current = {"question": question, "answer": fields.get("答", "")}
            continue
        if current is None:
            continue
        sub = _SUBFIELD_RE.match(line.strip())
        if not sub:
            continue
        name, value = sub.group("name"), sub.group("value").strip()
        if name == "答":
            main, extra = _sub_value(value)
            current["answer"] = main
            if extra.get("依据"):
                current["basis"] = extra["依据"]
            if extra.get("标签"):
                tags = [t for t in extra["标签"].split() if t]
        elif name == "依据":
            main, extra = _sub_value(value)
            current["basis"] = main
            if extra.get("标签"):
                tags = [t for t in extra["标签"].split() if t]
        elif name == "标签":
            tags = [t for t in value.split() if t]
    flush()
    return items


def _parse_knowledge(lines: list[str]) -> list[KnowledgeItem]:
    items: list[KnowledgeItem] = []
    for line in lines:
        match = _BULLET_RE.match(line)
        if not match:
            continue
        fields = split_fields(match.group("body"))
        concept = fields.get("概念") or fields.get(UNKNOWN, "")
        if not concept:
            continue
        detail = fields.get("解释", "")
        example = fields.get("例", "")
        items.append(
            KnowledgeItem(
                concept=concept,
                detail=detail,
                example=example,
                uncertain="（待核实）" in f"{detail}{example}",
            )
        )
    return items


def _parse_skills(lines: list[str]) -> list[SkillItem]:
    items: list[SkillItem] = []
    for line in lines:
        match = _BULLET_RE.match(line)
        if not match:
            continue
        fields = split_fields(match.group("body"))
        name = fields.get("技能") or fields.get(UNKNOWN, "")
        if not name:
            continue
        steps_raw = fields.get("步骤", "")
        steps = [s.strip() for s in _STEP_RE.split(steps_raw) if s.strip()]
        items.append(
            SkillItem(
                name=name,
                when=fields.get("适用", ""),
                steps=steps,
                output=fields.get("产出", ""),
            )
        )
    return items


def _parse_code(lines: list[str]) -> list[CodeSnippet]:
    items: list[CodeSnippet] = []
    purpose, location = "", ""
    i = 0
    while i < len(lines):
        line = lines[i]
        match = _BULLET_RE.match(line)
        if match:
            fields = split_fields(match.group("body"))
            purpose = fields.get("用途") or fields.get(UNKNOWN, "")
            location = fields.get("位置", "")
            i += 1
            continue
        fence = _FENCE_RE.match(line.strip())
        if fence:
            language = fence.group("lang")
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not _FENCE_RE.match(lines[i].strip()):
                code_lines.append(lines[i])
                i += 1
            i += 1  # 跳过结束围栏
            if purpose or code_lines:
                items.append(
                    CodeSnippet(
                        purpose=purpose,
                        location=location,
                        language=language,
                        code="\n".join(code_lines),
                    )
                )
            purpose, location = "", ""
            continue
        i += 1
    return items


def _parse_decisions(lines: list[str]) -> list[DecisionItem]:
    items: list[DecisionItem] = []
    for line in lines:
        match = _BULLET_RE.match(line)
        if not match:
            continue
        fields = split_fields(match.group("body"))
        decision = fields.get("决策") or fields.get(UNKNOWN, "")
        if not decision:
            continue
        items.append(
            DecisionItem(
                decision=decision,
                reason=fields.get("原因", ""),
                impact=fields.get("影响", ""),
            )
        )
    return items


def _parse_todos(lines: list[str]) -> list[TodoItem]:
    items: list[TodoItem] = []
    for line in lines:
        match = re.match(r"^- \[(?P<mark>[ xX])\]\s*(?P<body>.+)$", line)
        if not match:
            continue
        fields = split_fields(match.group("body"))
        # 第一个字段是事项本身（没有字段名）
        text = fields.get(UNKNOWN, "").strip()
        if not text:
            first = match.group("body").split(SEP)[0].strip()
            text = first
        items.append(
            TodoItem(
                text=text,
                source=fields.get("来源", ""),
                priority=fields.get("优先级", ""),
                done=match.group("mark").lower() == "x",
            )
        )
    return items


def _parse_pending(lines: list[str]) -> list[PendingItem]:
    items: list[PendingItem] = []
    for line in lines:
        match = _BULLET_RE.match(line)
        if not match:
            continue
        fields = split_fields(match.group("body"))
        question = fields.get("问题") or fields.get(UNKNOWN, "")
        if not question:
            continue
        items.append(
            PendingItem(
                question=question,
                blocker=fields.get("卡点", ""),
                next_step=fields.get("下一步", ""),
            )
        )
    return items


_SECTION_PARSERS = {
    "done": _parse_done,
    "qa": _parse_qa,
    "knowledge": _parse_knowledge,
    "skills": _parse_skills,
    "code_snippets": _parse_code,
    "decisions": _parse_decisions,
    "todos": _parse_todos,
    "pending": _parse_pending,
}


def parse_summary(markdown: str, raw_path: str | None = None) -> SessionSummary:
    """把一份 schema 2 总结解析成 ``SessionSummary``。"""
    meta, body = parse_frontmatter(markdown)

    raw_date = meta.get("date")
    try:
        parsed_date = date.fromisoformat(str(raw_date)) if raw_date else date.today()
    except ValueError:
        parsed_date = date.today()

    sections = split_sections(body)
    data: dict[str, object] = {
        "date": parsed_date,
        "source": str(meta.get("source") or "unknown"),
        "schema_version": _schema_version(meta.get("schema")),
        "tags": list(meta.get("tags") or []),
        "projects": normalize_projects(meta.get("projects")),
        "raw_path": raw_path,
    }

    for title, field in SECTION_FIELDS.items():
        lines = sections.get(title, [])
        if all(_is_empty(line) for line in lines):
            data[field] = []
            continue
        data[field] = _SECTION_PARSERS[field](lines)

    return SessionSummary(**data)
