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


def test_assistant_text_antigravity_format():
    item = {"source": "MODEL", "type": "PLANNER_RESPONSE", "content": "回答"}
    assert assistant_text(item) == "回答"
    tool_step = {
        "source": "MODEL",
        "type": "PLANNER_RESPONSE",
        "content": "",
        "tool_calls": [{"name": "run_command"}],
    }
    assert assistant_text(tool_step) is None
    assert assistant_text({"source": "MODEL", "type": "GENERIC", "content": "工具结果"}) is None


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


def test_extract_summary_reads_antigravity_transcript_path(tmp_path):
    lines = [
        json.dumps(
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>\n总结今天\n</USER_REQUEST>",
            }
        ),
        json.dumps(
            {
                "step_index": 1,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "content": "",
                "tool_calls": [{"name": "run_command"}],
            }
        ),
        json.dumps(
            {
                "step_index": 2,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "content": SUMMARY,
            }
        ),
    ]
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join(lines), encoding="utf-8")

    payload = {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "transcriptPath": str(transcript),
        "workspacePaths": [str(tmp_path)],
    }
    assert extract_summary(payload) == SUMMARY.strip()


def test_is_internal_run_detects_gemini_marker():
    from chatsift.collect import GEMINI_INTERNAL_MARKER

    assert is_internal_run({"prompt": f"素材\n\n{GEMINI_INTERNAL_MARKER}"})
    assert not is_internal_run({"prompt": "普通提问"})
    assert not is_internal_run({})


def test_is_internal_run_detects_antigravity_internal_fields():
    from chatsift.collect import ANTIGRAVITY_INTERNAL_MARKER

    assert is_internal_run({"lastUserInput": f"素材\n\n{ANTIGRAVITY_INTERNAL_MARKER}"})
    assert is_internal_run({"workspacePaths": ["/tmp/sift-run-abc123/project"]})
    assert is_internal_run(
        {"transcriptPath": "/tmp/sift-run-abc123/brain/conv/transcript.jsonl"}
    )
    assert not is_internal_run(
        {
            "lastUserInput": "普通提问",
            "workspacePaths": ["/Users/me/proj"],
            "transcriptPath": "/Users/me/.gemini/antigravity/brain/conv/transcript.jsonl",
        }
    )


def test_is_internal_run_detects_sift_run_cwd_and_transcript():
    assert is_internal_run({"cwd": "/private/var/folders/x/T/sift-run-abc123"})
    assert is_internal_run(
        {
            "transcript_path": (
                "/Users/me/.claude/projects/"
                "-private-var-folders-x-T-sift-run-abc123/session.jsonl"
            )
        }
    )
    assert not is_internal_run({"cwd": "/Users/me/Public/dev/chatsift"})
    assert not is_internal_run({"transcript_path": "/tmp/other/session.jsonl"})


def test_is_internal_process_reads_env_marker(monkeypatch):
    from chatsift.hook import INTERNAL_RUN_ENV, is_internal_process

    assert is_internal_process({INTERNAL_RUN_ENV: "1"})
    assert not is_internal_process({INTERNAL_RUN_ENV: "0"})
    assert not is_internal_process({})
    monkeypatch.setenv(INTERNAL_RUN_ENV, "1")
    assert is_internal_process()
    monkeypatch.delenv(INTERNAL_RUN_ENV)
    assert not is_internal_process()


def test_cmd_hook_skips_sift_own_summarize(tmp_path, monkeypatch, capsys):
    import io

    from chatsift import cli
    from chatsift.hook import INTERNAL_RUN_ENV

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    payload = json.dumps({"last_assistant_message": SUMMARY})
    args = cli.build_parser().parse_args(["hook"])
    target = tmp_path / "Daily" / "2026-11-30" / "claude.md"

    # 内部标记环境变量（summarize 子进程继承）
    monkeypatch.setenv(INTERNAL_RUN_ENV, "1")
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(payload))
    args.func(args)
    assert not target.exists()
    monkeypatch.delenv(INTERNAL_RUN_ENV)

    # 兜底：cwd 指向 summarize 临时目录
    monkeypatch.setattr(
        cli.sys,
        "stdin",
        io.StringIO(json.dumps({**json.loads(payload), "cwd": "/tmp/sift-run-xyz"})),
    )
    args.func(args)
    assert not target.exists()
    capsys.readouterr()


def test_cmd_hook_backs_up_existing_note_before_overwrite(tmp_path, monkeypatch, capsys):
    import io

    from chatsift import cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    payload = json.dumps({"last_assistant_message": SUMMARY})
    args = cli.build_parser().parse_args(["hook"])

    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(payload))
    args.func(args)
    capsys.readouterr()

    target = tmp_path / "Daily" / "2026-11-30" / "claude.md"
    assert target.is_file()
    target.write_text("用户手改内容\n", encoding="utf-8")

    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(payload))
    args.func(args)
    captured = capsys.readouterr()

    assert captured.out == ""
    assert "已写入" in captured.err
    backups = list(
        (tmp_path / ".backups" / "daily").glob("*/Daily/2026-11-30/claude.md")
    )
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "用户手改内容\n"
    assert target.read_text(encoding="utf-8") == SUMMARY.rstrip() + "\n"
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_cmd_hook_write_failure_reports_stderr_and_keeps_original(
    tmp_path, monkeypatch, capsys
):
    import io

    import pytest

    from chatsift import cli, vault

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    target = tmp_path / "Daily" / "2026-11-30" / "claude.md"
    target.parent.mkdir(parents=True)
    target.write_text("原笔记\n", encoding="utf-8")

    def fail_copy(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(vault.shutil, "copy2", fail_copy)
    payload = json.dumps({"last_assistant_message": SUMMARY})
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(payload))
    args = cli.build_parser().parse_args(["hook"])

    with pytest.raises(SystemExit) as excinfo:
        args.func(args)

    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "备份旧每日笔记失败" in captured.err
    assert "磁盘满" in captured.err
    assert target.read_text(encoding="utf-8") == "原笔记\n"
    assert not (tmp_path / ".backups").exists()
    assert not [
        path
        for path in tmp_path.rglob("*")
        if path.is_file() and path.name.endswith(".tmp")
    ]


def test_cmd_hook_antigravity_prints_json_object_and_writes_note(
    tmp_path, monkeypatch, capsys
):
    import io

    from chatsift import cli

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    payload = {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "cwd": "/Users/me/project",
        "workspacePaths": ["/Users/me/project"],
        "transcriptPath": "/Users/me/.gemini/antigravity/brain/conv-1/transcript.jsonl",
        "lastUserInput": "总结今天",
        "last_assistant_message": SUMMARY,
    }
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(["hook", "--source", "antigravity"])
    args.func(args)

    captured = capsys.readouterr()
    assert captured.out.strip() == "{}"
    assert "已写入" in captured.err
    target = tmp_path / "Daily" / "2026-11-30" / "antigravity.md"
    assert target.is_file()
    assert "date: 2026-11-30" in target.read_text(encoding="utf-8")


def test_cmd_hook_antigravity_skips_internal_run_but_prints_json(
    tmp_path, monkeypatch, capsys
):
    import io

    from chatsift import cli
    from chatsift.collect import ANTIGRAVITY_INTERNAL_MARKER

    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    payload = {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "cwd": "/Users/me/project",
        "workspacePaths": ["/Users/me/project"],
        "transcriptPath": "/Users/me/.gemini/antigravity/brain/conv-1/transcript.jsonl",
        "lastUserInput": f"素材\n\n{ANTIGRAVITY_INTERNAL_MARKER}",
        "last_assistant_message": SUMMARY,
    }
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(["hook", "--source", "antigravity"])
    args.func(args)

    captured = capsys.readouterr()
    assert captured.out.strip() == "{}"
    assert not (tmp_path / "Daily").exists()
