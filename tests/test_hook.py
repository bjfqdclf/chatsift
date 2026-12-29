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


# ---------------------------------------------------------------- 排除规则


def _rules_file(tmp_path, monkeypatch, rules):
    import json as _json

    config_home = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    cfg = config_home / "chatsift" / "exclusions.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(_json.dumps({"version": 1, "rules": rules}, ensure_ascii=False), encoding="utf-8")
    from chatsift import exclusions

    return exclusions.load_rules(cfg), cfg


def test_payload_path_extraction():
    from chatsift.hook import payload_project_paths, payload_session_paths, payload_source

    payload = {
        "cwd": "/a",
        "directory": "/b",
        "workspacePaths": ["/c", 1, "/a"],
        "transcript_path": "/t1.jsonl",
        "transcriptPath": "/t2.jsonl",
        "source": "  Claude ",
    }
    assert payload_project_paths(payload) == ["/a", "/b", "/c"]
    assert payload_session_paths(payload) == ["/t1.jsonl", "/t2.jsonl"]
    assert payload_source(payload) == "claude"
    assert payload_source({"source": "unknown-agent"}) is None
    assert payload_source({}) is None


def test_hook_excluded_source_session_project_and_unknown(tmp_path, monkeypatch):
    from chatsift.hook import hook_excluded

    secret = tmp_path / "secret"
    secret.mkdir()
    session_file = tmp_path / "s.jsonl"
    session_file.write_text("{}", encoding="utf-8")

    rules, _ = _rules_file(
        tmp_path,
        monkeypatch,
        [
            {"source": "claude", "kind": "project", "value": str(secret)},
            {"source": "codex", "kind": "session", "value": str(session_file)},
            {"source": "gemini"},
        ],
    )
    assert hook_excluded(rules, "claude", {"cwd": str(secret)})
    assert hook_excluded(rules, "claude", {"workspacePaths": [str(secret / "sub")]})
    assert not hook_excluded(rules, "claude", {"cwd": "/tmp/other"})
    assert hook_excluded(rules, "codex", {"transcript_path": str(session_file)})
    assert hook_excluded(rules, "gemini", {"cwd": "/tmp/other"})
    # 未知来源：忽略 source 限定做保守匹配；来源级规则不判定
    assert hook_excluded(rules, None, {"cwd": str(secret)})
    assert hook_excluded(rules, None, {"transcriptPath": str(session_file)})
    assert not hook_excluded(rules, None, {"cwd": "/tmp/other"})
    assert not hook_excluded(rules, None, {})


def test_hook_excluded_gemini_project_root_without_reading_transcript(tmp_path, monkeypatch):
    from chatsift.hook import hook_excluded

    chats = tmp_path / ".gemini" / "tmp" / "hash1" / "chats"
    chats.mkdir(parents=True)
    transcript = chats / "session-1.json"
    transcript.write_text("SECRET_TRANSCRIPT_BODY", encoding="utf-8")
    (tmp_path / ".gemini" / "tmp" / "hash1" / ".project_root").write_text(
        "/Users/me/gemini-secret\n", encoding="utf-8"
    )
    rules, _ = _rules_file(
        tmp_path,
        monkeypatch,
        [{"kind": "project", "value": "/Users/me/gemini-secret"}],
    )
    assert hook_excluded(rules, "gemini", {"transcript_path": str(transcript)})
    assert not hook_excluded(rules, "gemini", {"cwd": "/tmp/other"})


def test_cmd_hook_invalid_config_fails_closed(tmp_path, monkeypatch, capsys):
    import io

    from chatsift import cli

    config_home = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    cfg = config_home / "chatsift" / "exclusions.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("{broken", encoding="utf-8")
    calls = []
    monkeypatch.setattr(cli, "extract_summary", lambda payload: calls.append("extract"))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: calls.append("reconcile"))
    payload = {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "last_assistant_message": SUMMARY,
    }
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(["hook", "--source", "antigravity"])
    args.func(args)

    captured = capsys.readouterr()
    assert captured.out.strip() == "{}"
    assert "会话排除配置无效" in captured.err
    assert str(cfg) in captured.err
    assert calls == []
    assert not (tmp_path / "vault").exists()
    assert not (config_home / "chatsift" / "exclusions-state.json").exists()


def test_cmd_hook_hit_skips_write_and_records_hook(tmp_path, monkeypatch, capsys):
    import io

    from chatsift import cli

    secret = tmp_path / "secret-project"
    secret.mkdir()
    rules, _cfg = _rules_file(
        tmp_path,
        monkeypatch,
        [{"source": "claude", "kind": "project", "value": str(secret)}],
    )
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    calls = []
    monkeypatch.setattr(cli, "extract_summary", lambda payload: calls.append("extract"))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: calls.append("reconcile"))
    payload = {
        "hook_event_name": "Stop",
        "cwd": str(secret),
        "workspacePaths": [str(secret / "sub")],
        "last_assistant_message": SUMMARY,
    }
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(["hook", "--source", "claude"])
    args.func(args)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "会话排除规则命中" in captured.err
    assert str(secret) not in captured.err
    assert "SECRET" not in captured.err
    assert calls == []
    assert not (tmp_path / "vault").exists()
    state_path = tmp_path / "config" / "chatsift" / "exclusions-state.json"
    state_text = state_path.read_text(encoding="utf-8")
    state = json.loads(state_text)
    assert state["last_hook"]["source"] == "claude"
    assert str(secret) not in state_text
    assert "excluded" not in state["last_hook"]


def test_cmd_hook_hit_antigravity_prints_json_and_session_rule(tmp_path, monkeypatch, capsys):
    import io

    from chatsift import cli

    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("SECRET_BODY_SHOULD_NOT_BE_READ", encoding="utf-8")
    _rules_file(
        tmp_path,
        monkeypatch,
        [{"source": "antigravity", "kind": "session", "value": str(transcript)}],
    )
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    calls = []
    monkeypatch.setattr(cli, "extract_summary", lambda payload: calls.append("extract"))
    payload = {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "transcriptPath": str(transcript),
        "last_assistant_message": SUMMARY,
    }
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(["hook", "--source", "antigravity"])
    args.func(args)

    captured = capsys.readouterr()
    assert captured.out.strip() == "{}"
    assert "会话排除规则命中" in captured.err
    assert str(transcript) not in captured.err
    assert calls == []
    assert not (tmp_path / "vault").exists()


def test_cmd_hook_unknown_source_frontmatter_recheck_skips_source_rule(
    tmp_path, monkeypatch, capsys
):
    import io

    from chatsift import cli

    _rules_file(tmp_path, monkeypatch, [{"source": "claude"}])
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    calls = []
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: calls.append("reconcile"))
    payload = {"last_assistant_message": SUMMARY}
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(["hook"])
    args.func(args)

    captured = capsys.readouterr()
    assert "会话排除规则命中" in captured.err
    assert calls == []
    assert not (tmp_path / "vault").exists()
    state = json.loads(
        (tmp_path / "config" / "chatsift" / "exclusions-state.json").read_text(encoding="utf-8")
    )
    assert state["last_hook"]["source"] == "claude"


def test_cmd_hook_unknown_source_no_path_match_normal_write(tmp_path, monkeypatch, capsys):
    import io

    from chatsift import cli

    secret = tmp_path / "secret"
    secret.mkdir()
    _rules_file(
        tmp_path,
        monkeypatch,
        [{"source": "claude", "kind": "project", "value": str(secret)}],
    )
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    payload = {"last_assistant_message": SUMMARY, "cwd": str(tmp_path / "ordinary")}
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(["hook"])
    args.func(args)

    target = tmp_path / "vault" / "Daily" / "2026-11-30" / "claude.md"
    assert target.is_file()
    assert "已写入" in capsys.readouterr().err


def test_cmd_hook_opencode_new_payload_cwd_matches_project(tmp_path, monkeypatch, capsys):
    import io

    from chatsift import cli

    secret = tmp_path / "oc-secret"
    secret.mkdir()
    _rules_file(
        tmp_path,
        monkeypatch,
        [{"source": "opencode", "kind": "project", "value": str(secret)}],
    )
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    calls = []
    monkeypatch.setattr(cli, "extract_summary", lambda payload: calls.append("extract"))
    summary = SUMMARY.replace("source: claude", "source: opencode")
    payload = {"last_assistant_message": summary, "cwd": str(secret)}
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(["hook", "--source", "opencode"])
    args.func(args)
    assert "会话排除规则命中" in capsys.readouterr().err
    assert calls == []
    assert not (tmp_path / "vault").exists()


def test_cmd_hook_old_opencode_payload_only_source_rule(tmp_path, monkeypatch, capsys):
    import io

    from chatsift import cli

    secret = tmp_path / "oc-secret"
    secret.mkdir()
    _rules_file(
        tmp_path,
        monkeypatch,
        [
            {"source": "opencode", "kind": "project", "value": str(secret)},
            {"source": "opencode"},
        ],
    )
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    calls = []
    monkeypatch.setattr(cli, "extract_summary", lambda payload: calls.append("extract"))
    payload = {"last_assistant_message": SUMMARY.replace("source: claude", "source: opencode")}
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(["hook", "--source", "opencode"])
    args.func(args)
    assert "会话排除规则命中" in capsys.readouterr().err
    assert calls == []
    assert not (tmp_path / "vault").exists()


# ---------------------------------------------------------------- 运行记录


def _hook_status_setup(tmp_path, monkeypatch):
    """把运行记录目录隔离到临时 XDG，返回读取函数。"""
    from chatsift import hook_status

    xdg = tmp_path / "status-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    target = xdg / "chatsift" / "hook-status.json"
    target.parent.mkdir(parents=True, exist_ok=True)

    def entries():
        return hook_status.read(target)["entries"]

    return target, entries


def _run_hook(monkeypatch, payload, argv):
    import io

    from chatsift import cli

    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(payload)))
    args = cli.build_parser().parse_args(argv)
    args.func(args)
    return args


def test_cmd_hook_records_written_without_leaking_body_or_cwd(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    target, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: None)
    cwd = tmp_path / "SecretProject_0052"
    cwd.mkdir()
    summary = SUMMARY.replace("- 问题一", "- 问题一 SECRET_BODY_0052")
    payload = {"cwd": str(cwd), "last_assistant_message": summary}
    _run_hook(monkeypatch, payload, ["hook", "--source", "claude"])

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "已写入" in captured.err
    records = entries()
    assert len(records) == 1
    entry = records[0]
    assert entry["result"] == "written"
    assert entry["source"] == "claude"
    assert entry["day"] == "2026-11-30"
    assert len(entry["project"]) == 8
    int(entry["project"], 16)
    assert entry["project"] != str(cwd)
    text = target.read_text(encoding="utf-8")
    assert "SECRET_BODY_0052" not in text
    assert str(cwd) not in text
    assert "SecretProject_0052" not in text


def test_cmd_hook_records_not_summary_and_no_text(tmp_path, monkeypatch, capsys):

    _target, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    payload = {
        "source": "codex",
        "cwd": str(tmp_path / "proj"),
        "last_assistant_message": "普通回复 SECRET_REPLY_0052",
    }
    _run_hook(monkeypatch, payload, ["hook"])
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""

    _run_hook(monkeypatch, {"source": "codex"}, ["hook"])
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""

    records = entries()
    assert [item["result"] for item in records] == [
        "skipped_not_summary",
        "skipped_no_text",
    ]
    assert records[0]["source"] == "codex"
    assert "day" not in records[0]
    assert records[1]["source"] == "codex"
    assert "day" not in records[1]
    text = _target.read_text(encoding="utf-8")
    assert "SECRET_REPLY_0052" not in text
    assert str(tmp_path / "proj") not in text


def test_cmd_hook_records_internal_and_antigravity_stdout(tmp_path, monkeypatch, capsys):
    from chatsift.collect import ANTIGRAVITY_INTERNAL_MARKER

    _target, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    payload = {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "cwd": "/Users/me/project",
        "workspacePaths": ["/Users/me/project"],
        "lastUserInput": f"素材\n\n{ANTIGRAVITY_INTERNAL_MARKER}",
        "last_assistant_message": SUMMARY,
    }
    _run_hook(monkeypatch, payload, ["hook", "--source", "antigravity"])
    captured = capsys.readouterr()
    assert captured.out.strip() == "{}"
    assert captured.err == ""
    records = entries()
    assert len(records) == 1
    assert records[0]["result"] == "skipped_internal"
    assert records[0]["source"] == "antigravity"
    assert "day" not in records[0]
    assert len(records[0]["project"]) == 8


def test_cmd_hook_records_excluded_and_keeps_exclusions_state(
    tmp_path, monkeypatch, capsys
):

    secret = tmp_path / "secret"
    secret.mkdir()
    _rules_file(
        tmp_path,
        monkeypatch,
        [{"source": "claude", "kind": "project", "value": str(secret)}],
    )
    xdg = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    target = xdg / "chatsift" / "hook-status.json"
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    payload = {"cwd": str(secret), "last_assistant_message": SUMMARY}
    _run_hook(monkeypatch, payload, ["hook", "--source", "claude"])
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "会话排除规则命中" in captured.err

    from chatsift import hook_status

    records = hook_status.read(target)["entries"]
    assert len(records) == 1
    assert records[0]["result"] == "skipped_excluded"
    assert records[0]["source"] == "claude"
    assert records[0]["project"] == hook_status.project_hash(str(secret.resolve()))
    state = json.loads(
        (xdg / "chatsift" / "exclusions-state.json").read_text(encoding="utf-8")
    )
    assert state["last_hook"]["source"] == "claude"


def test_cmd_hook_records_invalid_config(tmp_path, monkeypatch, capsys):
    from chatsift import hook_status

    xdg = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    cfg = xdg / "chatsift" / "exclusions.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("{broken", encoding="utf-8")
    payload = {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "last_assistant_message": SUMMARY,
    }
    _run_hook(monkeypatch, payload, ["hook", "--source", "antigravity"])
    captured = capsys.readouterr()
    assert captured.out.strip() == "{}"
    assert "会话排除配置无效" in captured.err
    records = hook_status.read(xdg / "chatsift" / "hook-status.json")["entries"]
    assert len(records) == 1
    assert records[0]["result"] == "skipped_invalid_config"
    assert records[0]["source"] == "antigravity"


def test_cmd_hook_records_failed_write_and_keeps_exit_code(
    tmp_path, monkeypatch, capsys
):
    import pytest

    from chatsift import hook_status, vault

    _target, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    target = tmp_path / "vault" / "Daily" / "2026-11-30" / "claude.md"
    target.parent.mkdir(parents=True)
    target.write_text("原笔记\n", encoding="utf-8")

    def fail_copy(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(vault.shutil, "copy2", fail_copy)
    payload = {"cwd": str(tmp_path / "p"), "last_assistant_message": SUMMARY}
    with pytest.raises(SystemExit) as excinfo:
        _run_hook(monkeypatch, payload, ["hook", "--source", "claude"])
    assert excinfo.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "备份旧每日笔记失败" in captured.err
    records = entries()
    assert len(records) == 1
    assert records[0]["result"] == "failed_write"
    assert records[0]["source"] == "claude"
    assert records[0]["day"] == "2026-11-30"
    assert hook_status.project_hash(str(tmp_path / "p")) == records[0]["project"]


def test_cmd_hook_records_error_and_reraises(tmp_path, monkeypatch, capsys):
    import pytest

    from chatsift import cli, hook_status

    xdg = tmp_path / "status-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    target = xdg / "chatsift" / "hook-status.json"
    target.parent.mkdir(parents=True)

    def explode(*args, **kwargs):
        raise RuntimeError("意外错误")

    monkeypatch.setattr(cli, "write_daily_summary", explode)
    payload = {"source": "opencode", "last_assistant_message": SUMMARY}
    with pytest.raises(RuntimeError, match="意外错误"):
        _run_hook(monkeypatch, payload, ["hook"])
    records = hook_status.read(target)["entries"]
    assert len(records) == 1
    assert records[0]["result"] == "error"
    assert records[0]["source"] == "opencode"
    assert "day" not in records[0]


def test_cmd_hook_source_priority_args_payload_frontmatter_unknown(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli, hook_status

    xdg = tmp_path / "status-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    target = xdg / "chatsift" / "hook-status.json"
    target.parent.mkdir(parents=True)
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: None)

    # args.source 优先于载荷与 frontmatter
    _run_hook(
        monkeypatch,
        {"source": "codex", "last_assistant_message": SUMMARY},
        ["hook", "--source", "gemini"],
    )
    # 没有 args 时取载荷来源
    _run_hook(
        monkeypatch,
        {"source": "opencode", "last_assistant_message": SUMMARY},
        ["hook"],
    )
    # 没有 args / 载荷来源时取 frontmatter 来源
    _run_hook(
        monkeypatch,
        {"last_assistant_message": SUMMARY},
        ["hook"],
    )
    # 都没有时归为 unknown
    _run_hook(
        monkeypatch,
        {"last_assistant_message": SUMMARY.replace("source: claude", "")},
        ["hook"],
    )
    capsys.readouterr()
    sources = [item["source"] for item in hook_status.read(target)["entries"]]
    assert sources == ["gemini", "opencode", "claude", "unknown"]


def test_cmd_hook_record_exception_never_changes_protocol(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli, hook_status

    _target, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: None)
    monkeypatch.setattr(
        hook_status, "record", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x"))
    )
    payload = {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "last_assistant_message": SUMMARY,
    }
    _run_hook(monkeypatch, payload, ["hook", "--source", "antigravity"])
    captured = capsys.readouterr()
    assert captured.out.strip() == "{}"
    assert "已写入" in captured.err
    assert entries() == []
    target = tmp_path / "vault" / "Daily" / "2026-11-30" / "antigravity.md"
    assert target.is_file()


def test_cmd_hook_disabled_does_not_create_status_file(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    target, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_HOOK_STATUS", "off")
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: None)
    payload = {"last_assistant_message": SUMMARY}
    _run_hook(monkeypatch, payload, ["hook", "--source", "claude"])
    capsys.readouterr()
    assert not target.exists()
    target_note = tmp_path / "vault" / "Daily" / "2026-11-30" / "claude.md"
    assert target_note.is_file()


# ---------------------------------------------------------------- 凭据提示（IDEA-0053）

HOOK_SECRET = "sk-proj-HookSentinelValue1234567890"


def _hook_secret_summary() -> str:
    return SUMMARY.replace("- 问题一", f"- 问题一 {HOOK_SECRET}")


def test_cmd_hook_warn_writes_original_warns_stderr_and_records_status(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    status_path, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: None)
    payload = {"cwd": str(tmp_path / "proj"), "last_assistant_message": _hook_secret_summary()}
    _run_hook(monkeypatch, payload, ["hook", "--source", "claude"])

    captured = capsys.readouterr()
    target = tmp_path / "Daily" / "2026-11-30" / "claude.md"
    assert captured.out == ""
    assert f"⚠️ 凭据提示：{target}:7 · openai_key" in captured.err
    assert "提示：发现 1 处疑似凭据，内容未修改；可用 --redact-secrets 打码后重跑" in captured.err
    assert HOOK_SECRET not in captured.err
    assert HOOK_SECRET in target.read_text(encoding="utf-8")
    assert "已写入" in captured.err
    records = entries()
    assert len(records) == 1
    assert records[0]["result"] == "written"
    assert records[0]["source"] == "claude"
    assert HOOK_SECRET not in status_path.read_text(encoding="utf-8")


def test_cmd_hook_redact_writes_masked_and_backup_keeps_old_bytes(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    _status_path, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: None)
    target = tmp_path / "Daily" / "2026-11-30" / "claude.md"
    target.parent.mkdir(parents=True)
    target.write_text("旧笔记原字节\n", encoding="utf-8")
    payload = {"last_assistant_message": _hook_secret_summary()}
    _run_hook(monkeypatch, payload, ["hook", "--source", "claude", "--redact-secrets"])

    captured = capsys.readouterr()
    written = target.read_text(encoding="utf-8")
    assert captured.out == ""
    assert HOOK_SECRET not in captured.err
    assert "⚠️ 凭据提示：" in captured.err
    assert "已打码 1 处疑似凭据（[REDACTED:openai_key]）" in captured.err
    assert "[REDACTED:openai_key]" in written
    assert HOOK_SECRET not in written
    backups = list(
        (tmp_path / ".backups" / "daily").glob("*/Daily/2026-11-30/claude.md")
    )
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "旧笔记原字节\n"
    assert entries()[0]["result"] == "written"


def test_cmd_hook_allow_skips_scan_no_warning_and_writes_original(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    _status_path, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: None)
    target = tmp_path / "Daily" / "2026-11-30" / "claude.md"
    payload = {"last_assistant_message": _hook_secret_summary()}
    _run_hook(monkeypatch, payload, ["hook", "--source", "claude", "--allow-secrets"])

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "凭据" not in captured.err
    assert HOOK_SECRET in target.read_text(encoding="utf-8")
    assert entries()[0]["result"] == "written"


def test_cmd_hook_antigravity_keeps_json_protocol_with_secret_warning(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    _status_path, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: None)
    payload = {
        "hookEventName": "Stop",
        "conversationId": "conv-1",
        "cwd": str(tmp_path / "proj"),
        "last_assistant_message": _hook_secret_summary(),
    }
    _run_hook(monkeypatch, payload, ["hook", "--source", "antigravity"])

    captured = capsys.readouterr()
    target = tmp_path / "Daily" / "2026-11-30" / "antigravity.md"
    assert captured.out.strip() == "{}"
    assert f"⚠️ 凭据提示：{target}:7 · openai_key" in captured.err
    assert "提示：发现 1 处疑似凭据" in captured.err
    assert HOOK_SECRET not in captured.err
    assert HOOK_SECRET in target.read_text(encoding="utf-8")
    assert entries()[0]["result"] == "written"


def test_cmd_hook_scan_error_does_not_block_write(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _status_path, entries = _hook_status_setup(tmp_path, monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    monkeypatch.setattr(cli, "_hook_reconcile_todos", lambda *a, **k: None)

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(cli.secrets_guard, "scan", boom)
    target = tmp_path / "Daily" / "2026-11-30" / "claude.md"
    payload = {"last_assistant_message": _hook_secret_summary()}
    _run_hook(monkeypatch, payload, ["hook", "--source", "claude"])

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "凭据" not in captured.err
    assert "已写入" in captured.err
    assert HOOK_SECRET in target.read_text(encoding="utf-8")
    assert entries()[0]["result"] == "written"


def test_hook_secret_flags_are_mutually_exclusive():
    import pytest

    from chatsift import cli

    with pytest.raises(SystemExit) as excinfo:
        cli.build_parser().parse_args(
            ["hook", "--redact-secrets", "--allow-secrets"]
        )
    assert excinfo.value.code == 2
