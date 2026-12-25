"""解析器测试：把 schema 2 总结还原成结构化对象。"""

from chatsift.parse import (
    parse_frontmatter,
    parse_summary,
    split_fields,
    split_sections,
)

NOTE = """---
date: 2026-12-01
source: claude
schema: 2
kind: daily-summary
tags:
  - daily
  - chatsift
projects:
  - chatsift
  - CollectBox
---

## 今日完成

- 完成：把输出契约升级到 schema 2｜产出：八个板块｜验证：46 个测试通过

## 问题与答案

- 问：这个格式能脚本解析吗？
  答：可以，按标题切段再按竖线切字段。
  依据：对话
  标签：#解析 #格式

## 学到的知识点

- 概念：全角竖线分隔｜解释：避免与代码里的半角竖线冲突｜例：`a｜b`（待核实）

## 技能与套路

- 技能：契约一致性检查｜适用：改提示词后｜步骤：1) 改片段 2) 跑测试 3) 装 skill｜产出：不会漂移

## 代码 / 命令 / 配置

- 用途：跑测试｜位置：终端
```bash
uv run pytest
```

## 结论与决策

- 决策：提示词用 skill 管理｜原因：单文件难改｜影响：新增 skills.py

## 待办

- [ ] 写解析器｜来源：二次处理需要｜优先级：高
- [x] 升级 schema 2｜来源：用户要求｜优先级：中

## 未解决 / 待确认

- 问题：真实链路效果未验证｜卡点：只能在 agent 里跑｜下一步：明天验证
"""


def test_parse_frontmatter_reads_lists_and_scalars():
    meta, body = parse_frontmatter(NOTE)
    assert meta["date"] == "2026-12-01"
    assert meta["source"] == "claude"
    assert meta["schema"] == "2"
    assert meta["tags"] == ["daily", "chatsift"]
    assert meta["projects"] == ["chatsift", "CollectBox"]
    assert body.lstrip().startswith("## 今日完成")


def test_split_sections_returns_all_eight():
    _, body = parse_frontmatter(NOTE)
    sections = split_sections(body)
    assert list(sections) == [
        "今日完成",
        "问题与答案",
        "学到的知识点",
        "技能与套路",
        "代码 / 命令 / 配置",
        "结论与决策",
        "待办",
        "未解决 / 待确认",
    ]


def test_split_fields_tolerant_to_missing_names():
    assert split_fields("用途：跑测试｜位置：终端") == {"用途": "跑测试", "位置": "终端"}
    assert split_fields("没有字段名的事项")[""] == "没有字段名的事项"


def test_parse_summary_full():
    summary = parse_summary(NOTE)

    assert summary.date.isoformat() == "2026-12-01"
    assert summary.source == "claude"
    assert summary.schema_version == 2
    assert summary.tags == ["daily", "chatsift"]
    assert summary.projects == ["chatsift", "CollectBox"]

    assert len(summary.done) == 1
    assert summary.done[0].action.startswith("把输出契约")
    assert "46 个测试" in summary.done[0].verify

    assert len(summary.qa) == 1
    assert summary.qa[0].question == "这个格式能脚本解析吗？"
    assert summary.qa[0].basis == "对话"
    assert summary.qa[0].tags == ["#解析", "#格式"]

    assert len(summary.knowledge) == 1
    assert summary.knowledge[0].concept == "全角竖线分隔"
    assert summary.knowledge[0].example.endswith("（待核实）")
    assert summary.knowledge[0].uncertain is True

    assert len(summary.skills) == 1
    assert summary.skills[0].name == "契约一致性检查"
    assert summary.skills[0].steps == ["改片段", "跑测试", "装 skill"]
    assert summary.skills[0].output == "不会漂移"

    assert len(summary.code_snippets) == 1
    assert summary.code_snippets[0].purpose == "跑测试"
    assert summary.code_snippets[0].location == "终端"
    assert summary.code_snippets[0].language == "bash"
    assert summary.code_snippets[0].code == "uv run pytest"

    assert len(summary.decisions) == 1
    assert summary.decisions[0].decision == "提示词用 skill 管理"
    assert summary.decisions[0].impact == "新增 skills.py"

    assert len(summary.todos) == 2
    assert summary.todos[0].text == "写解析器"
    assert summary.todos[0].priority == "高"
    assert summary.todos[0].done is False
    assert summary.todos[1].done is True

    assert len(summary.pending) == 1
    assert summary.pending[0].question == "真实链路效果未验证"
    assert summary.pending[0].next_step == "明天验证"


def test_parse_summary_handles_empty_sections():
    note = """---
date: 2026-12-01
source: codex
---

## 今日完成
无

## 待办
无
"""
    summary = parse_summary(note)
    assert summary.done == []
    assert summary.todos == []


def test_legacy_note_reports_schema_1():
    """没有 schema 字段的是 v1 旧笔记，不应谎报 schema 2。"""
    note = """---
date: 2026-11-30
source: claude
---

## 学到的知识点
- **概念**：解释
"""
    summary = parse_summary(note)
    assert summary.schema_version == 1


def test_counts():
    assert parse_summary(NOTE).counts() == {
        "done": 1,
        "qa": 1,
        "knowledge": 1,
        "skills": 1,
        "code_snippets": 1,
        "decisions": 1,
        "todos": 2,
        "pending": 1,
    }


def test_parse_unclosed_frontmatter_still_reads_meta():
    """agent 漏写结束符时，仍应读到 date / source。"""
    note = """---
date: 2026-11-30
source: claude
schema: 2

## 今日完成
- 完成：合并分支

## 待办
- [ ] 验证
"""
    summary = parse_summary(note)
    assert summary.date.isoformat() == "2026-11-30"
    assert summary.source == "claude"
    assert summary.schema_version == 2
    assert len(summary.done) == 1
    assert len(summary.todos) == 1


def test_parse_qa_inline_fields_on_answer_line():
    """sift digest 会把 依据 / 标签 追加在「答：」同一行，要能拆出来。"""
    note = """---
date: 2026-11-30
schema: 2
---

## 问题与答案

- 问：worktree 是什么
  答：一个仓库多个工作目录｜依据：对话｜标签：#git #workflow
"""
    qa = parse_summary(note).qa
    assert len(qa) == 1
    assert qa[0].answer == "一个仓库多个工作目录"
    assert qa[0].basis == "对话"
    assert qa[0].tags == ["#git", "#workflow"]


def test_parse_qa_keeps_plain_answer():
    note = """---
date: 2026-11-30
schema: 2
---

## 问题与答案

- 问：为什么
  答：因为编译期常量会内联
"""
    qa = parse_summary(note).qa
    assert qa[0].answer == "因为编译期常量会内联"
    assert qa[0].basis == ""
    assert qa[0].tags == []


def test_normalize_projects_filters_placeholders_dedupes_and_preserves_first_spelling():
    from chatsift.parse import normalize_projects

    assert normalize_projects(["chatsift", "CollectBox"]) == ["chatsift", "CollectBox"]
    assert normalize_projects(["  chatsift ", "ChatSift", "COLLECTBOX", "CollectBox"]) == [
        "chatsift",
        "COLLECTBOX",
    ]
    assert normalize_projects(
        ["无", "  chatsift ", "chatsift", "CollectBox", "collectbox", "", "  ", None, 123]
    ) == ["chatsift", "CollectBox"]
    assert normalize_projects(
        ["无", "空", "略", "未标注", "unknown", "None", "NULL", "N/A", "na", "-", "—"]
    ) == []
    assert normalize_projects('  "quoted  name" , second，  third  ') == [
        "quoted name",
        "second",
        "third",
    ]
    assert normalize_projects("A，B") == ["A", "B"]
    assert normalize_projects("  Single   Name  ") == ["Single Name"]
    assert normalize_projects(("A", "a", "B")) == ["A", "B"]
    assert normalize_projects(None) == []
    assert normalize_projects(123) == []


def test_parse_summary_uses_normalized_projects_and_keeps_old_frontmatter_shape():
    from chatsift.parse import parse_frontmatter

    placeholder = """---
date: 2026-12-01
source: claude
schema: 2
projects: 无
---

## 今日完成
- 完成：做了 A｜产出：无｜验证：测试
"""
    meta, _ = parse_frontmatter(placeholder)
    assert meta["projects"] == "无"
    assert parse_summary(placeholder).projects == []

    inline = """---
date: 2026-12-01
source: codex
schema: 2
projects: [无, "  chatsift ", chatsift, CollectBox, collectbox]
tags: [daily, codex]
---

## 今日完成
- 完成：做了 B｜产出：无｜验证：测试
"""
    meta, _ = parse_frontmatter(inline)
    assert meta["projects"] == ["无", "  chatsift ", "chatsift", "CollectBox", "collectbox"]
    assert meta["tags"] == ["daily", "codex"]
    summary = parse_summary(inline)
    assert summary.projects == ["chatsift", "CollectBox"]
    assert summary.tags == ["daily", "codex"]

    missing = """---
date: 2026-12-01
source: gemini
schema: 2
---
"""
    assert parse_summary(missing).projects == []
