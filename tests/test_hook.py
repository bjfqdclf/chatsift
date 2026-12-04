"""sift hook 核心逻辑测试：识别总结、提取文本、解析 frontmatter。"""

import json
from datetime import date

from chatsift.hook import (
    assistant_text,
    extract_summary,
    is_internal_run,
    is_summary,
    normalize_summary,
    parse_frontmatter,
)

SUMMARY = """---
date: 2026-11-30
source: claude
---

## 今日问题清单
- 问题一

## 学到的知识点
- **概念**：解释

## 代码 / 命令 / 配置
无

## 结论与决策
- 结论一

## 未解决 / 待跟进
无
"""


def test_is_summary_true_for_valid_summary():
    assert is_summary(SUMMARY)


def test_is_summary_accepts_schema2_headings():
    text = """---
date: 2026-12-01
source: codex
schema: 2
---

## 今日完成
- 完成：装好 skill

## 待办
- [ ] 写解析器
"""
    assert is_summary(text)


def test_is_summary_false_for_plain_reply():
    assert not is_summary("我帮你改好了这个函数。")
    assert not is_summary("## 今日问题清单\n- 没有 date 字段的文本")


def test_extract_summary_from_last_assistant_message():
    payload = {"hook_event_name": "Stop", "last_assistant_message": SUMMARY}
    assert extract_summary(payload) == SUMMARY.strip()


def test_extract_summary_falls_back_to_transcript(tmp_path):
    # Claude Code transcript：最后一条 assistant 消息是总结
    lines = [
        json.dumps(
            {
                "type": "user",
                "message": {"role": "user", "content": "总结今天"},
            }
        ),
        json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": SUMMARY}],
                },
            }
        ),
    ]
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join(lines), encoding="utf-8")

    payload = {"hook_event_name": "Stop", "transcript_path": str(transcript)}
    assert extract_summary(payload) == SUMMARY.strip()


def test_extract_summary_returns_none_without_input():
    assert extract_summary({"hook_event_name": "Stop"}) is None


def test_assistant_text_claude_format():
    item = {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": "回答"}, {"type": "thinking", "thinking": "思考"}],
        },
    }
    assert assistant_text(item) == "回答"


def test_assistant_text_codex_format():
    item = {
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "回答"}],
        },
    }
    assert assistant_text(item) == "回答"


def test_assistant_text_ignores_non_assistant():
    assert assistant_text({"type": "user", "message": {"role": "user", "content": "hi"}}) is None
    assert assistant_text({"type": "session_meta", "payload": {}}) is None


def test_parse_frontmatter():
    d, s = parse_frontmatter(SUMMARY)
    assert d == date(2026, 11, 30)
    assert s == "claude"


def test_parse_frontmatter_invalid_date_returns_none():
    d, s = parse_frontmatter("---\ndate: not-a-date\nsource: claude\n---\n")
    assert d is None
    assert s == "claude"


UNCLOSED = """---
date: 2026-11-30
source: claude
schema: 2
tags:
  - git

## 今日完成
- 完成：合并分支
"""


def test_normalize_summary_adds_missing_closing_delimiter():
    fixed = normalize_summary(UNCLOSED)
    lines = fixed.splitlines()
    assert lines.count("---") == 2
    # 第二个 --- 必须在正文标题之前
    assert lines.index("---", 1) < lines.index("## 今日完成")


def test_normalize_summary_keeps_wellformed_text_untouched():
    assert normalize_summary(SUMMARY) == SUMMARY


def test_normalize_summary_ignores_text_without_frontmatter():
    assert normalize_summary("## 今日完成\n- 完成：某事") == "## 今日完成\n- 完成：某事"


def test_extract_summary_supports_gemini_prompt_response():
    assert extract_summary({"prompt_response": "总结正文"}) == "总结正文"


def test_is_internal_run_detects_gemini_marker():
    from chatsift.collect import GEMINI_INTERNAL_MARKER

    assert is_internal_run({"prompt": f"素材\n\n{GEMINI_INTERNAL_MARKER}"})
    assert not is_internal_run({"prompt": "普通提问"})
    assert not is_internal_run({})
