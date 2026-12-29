"""立即总结的测试：命令拼装、输出清洗、子进程驱动、失败处理。

子进程部分用一个假的可执行脚本，不真的调 claude / codex。
"""

import json
import sys
from datetime import date
from pathlib import Path

import pytest

from chatsift import collect, summarize

DAY = date(2026, 11, 30)


@pytest.fixture
def fake_agent(tmp_path, monkeypatch):
    """把 claude 换成一个可指定行为的假命令。"""
    def make(script_body: str) -> Path:
        script = tmp_path / "fake-claude"
        script.write_text(f"#!{sys.executable}\n{script_body}\n", encoding="utf-8")
        script.chmod(0o755)
        monkeypatch.setitem(
            summarize.AGENTS,
            "claude",
            summarize.Agent(key="claude", label="Claude Code", executable=str(script), default_model="sonnet"),
        )
        monkeypatch.setattr(summarize.shutil, "which", lambda name: str(script) if "fake" in str(name) else None)
        return script

    return make


def test_build_command_claude_uses_stdin_and_model():
    cmd = summarize.build_command("claude", model="haiku")
    assert cmd[1] == "-p"
    assert cmd[-2:] == ["--model", "haiku"]  # 提示词不进参数，走 stdin
    assert "exec" not in cmd


def test_build_command_codex_writes_last_message():
    out = Path("/tmp/last.md")
    cmd = summarize.build_command("codex", model="gpt-5.6-sol", last_message_file=out)
    assert cmd[1] == "exec"
    assert "-o" in cmd and str(out) in cmd
    assert cmd[-1] == "-"
    assert "--ephemeral" in cmd
    assert "-m" in cmd and "gpt-5.6-sol" in cmd


def test_build_command_codex_without_model_uses_config():
    cmd = summarize.build_command("codex")
    assert "-m" not in cmd


def test_build_command_rejects_unknown_source():
    with pytest.raises(summarize.SummarizeError):
        summarize.build_command("cursor")


def test_agent_model_env_override(monkeypatch):
    monkeypatch.setenv("SIFT_CODEX_MODEL", "gpt-x")
    assert summarize.AGENTS["codex"].model() == "gpt-x"
    monkeypatch.setenv("SIFT_CLAUDE_MODEL", "haiku")
    assert summarize.AGENTS["claude"].model() == "haiku"
    assert summarize.AGENTS["claude"].model("opus") == "opus"


def test_clean_output_unwraps_code_fence():
    text = "```markdown\n---\ndate: 2020-01-01\nsource: x\n---\n\n## 今日完成\n- a\n```"
    out = summarize.clean_output(text, DAY, "claude")
    assert out.startswith("---")
    assert "```" not in out


def test_clean_output_fixes_date_and_source():
    text = "---\ndate: 2020-01-01\nsource: codex\n---\n\n## 今日完成\n- a"
    out = summarize.clean_output(text, DAY, "claude")
    assert "date: 2026-11-30" in out
    assert "source: claude" in out


def test_clean_output_repairs_missing_frontmatter_end():
    text = "---\ndate: 2026-11-30\nsource: claude\n\n## 今日完成\n- a"
    out = summarize.clean_output(text, DAY, "claude")
    assert out.splitlines()[3] == "---"


def test_run_streams_stdout(fake_agent):
    fake_agent("import sys\ndata = sys.stdin.read()\nsys.stdout.write('收到 ' + str(len(data)))")

    result = summarize.run("claude", "提示词内容", timeout=30)

    assert result.returncode == 0
    assert result.text.startswith("收到 5")


def test_run_reports_progress(fake_agent):
    fake_agent("import sys, time\nsys.stdin.read()\nprint('输出')\ntime.sleep(0.4)")
    seen = []

    summarize.run("claude", "x", timeout=30, on_progress=lambda e, c: seen.append(c), poll=0.05)

    assert seen  # 至少回调一次


def test_run_times_out(fake_agent):
    fake_agent("import sys, time\nsys.stdin.read()\ntime.sleep(5)")
    with pytest.raises(summarize.SummarizeError) as excinfo:
        summarize.run("claude", "x", timeout=0.3, poll=0.05)
    assert "没跑完" in str(excinfo.value)


def test_run_fails_when_agent_missing(monkeypatch):
    monkeypatch.setattr(summarize, "resolve_executable", lambda _name: None)
    with pytest.raises(summarize.SummarizeError) as excinfo:
        summarize.run("claude", "x")
    assert "没有找到 claude" in str(excinfo.value)


def test_run_child_env_contains_resolved_script_dir(fake_agent, tmp_path, monkeypatch):
    monkeypatch.setattr(summarize, "_extra_bin_dirs", lambda: [])
    script = fake_agent("import os, sys\nsys.stdin.read()\nprint(os.environ.get('PATH', ''))")

    result = summarize.run("claude", "x", timeout=30)

    assert str(script.parent) in result.text.split(":")


def test_run_marks_child_process_as_internal(fake_agent):
    from chatsift.hook import INTERNAL_RUN_ENV

    fake_agent("import os, sys\nsys.stdin.read()\nprint(os.environ.get('CHATSIFT_SUMMARIZE_CHILD', ''))")

    result = summarize.run("claude", "x", timeout=30)

    assert result.text.strip() == "1"
    assert INTERNAL_RUN_ENV == "CHATSIFT_SUMMARIZE_CHILD"


def test_run_raises_on_nonzero_without_output(fake_agent):
    fake_agent("import sys\nsys.stdin.read()\nsys.stderr.write('boom')\nsys.exit(3)")
    with pytest.raises(summarize.SummarizeError) as excinfo:
        summarize.run("claude", "x", timeout=30)
    assert "boom" in str(excinfo.value)


def test_summarize_writes_note(monkeypatch, tmp_path):
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    materials = collect.Materials(source="claude", day=DAY, text="[10:00] 用户：\n你好", files=1, user_messages=1)
    monkeypatch.setattr(summarize.collect, "extract", lambda *a, **k: materials)
    note = "---\ndate: 2026-11-30\nsource: claude\nschema: 2\n---\n\n## 今日完成\n- 做完了｜验证：测试\n\n## 待办\n- [ ] 明天继续\n"
    monkeypatch.setattr(
        summarize,
        "run",
        lambda *a, **k: summarize.RunResult(text=note, returncode=0, stderr="", elapsed=1.5),
    )

    stages = []
    result = summarize.summarize("claude", DAY, on_stage=stages.append)

    assert result.path == tmp_path / "Daily" / "2026-11-30" / "claude.md"
    assert result.path.read_text(encoding="utf-8").strip().endswith("- [ ] 明天继续")
    assert result.counts["done"] == 1
    assert result.backup is None
    assert not (tmp_path / ".backups").exists()
    assert any("已写入" in line for line in stages)
    assert not any("已备份旧笔记" in line for line in stages)


def test_summarize_no_write_keeps_vault_untouched(monkeypatch, tmp_path):
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    materials = collect.Materials(source="claude", day=DAY, text="素材", files=1)
    monkeypatch.setattr(summarize.collect, "extract", lambda *a, **k: materials)
    note = "---\ndate: 2026-11-30\nsource: claude\n---\n\n## 今日完成\n- a\n"
    monkeypatch.setattr(
        summarize, "run", lambda *a, **k: summarize.RunResult(note, 0, "", 1.0)
    )

    result = summarize.summarize("claude", DAY, write=False)

    assert result.path == Path("")
    assert result.backup is None
    assert not (tmp_path / "Daily").exists()
    assert not (tmp_path / ".backups").exists()


def test_summarize_errors_when_no_materials(monkeypatch):
    monkeypatch.setattr(
        summarize.collect, "extract", lambda *a, **k: collect.Materials(source="claude", day=DAY, text="  ")
    )
    with pytest.raises(summarize.SummarizeError) as excinfo:
        summarize.summarize("claude", DAY)
    assert "没有找到" in str(excinfo.value)


def test_summarize_errors_when_output_is_not_summary(monkeypatch, tmp_path):
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    monkeypatch.setattr(
        summarize.collect, "extract", lambda *a, **k: collect.Materials(source="claude", day=DAY, text="素材")
    )
    monkeypatch.setattr(summarize, "run", lambda *a, **k: summarize.RunResult("我拒绝总结", 0, "", 1.0))

    with pytest.raises(summarize.SummarizeError) as excinfo:
        summarize.summarize("claude", DAY)
    assert "不像总结" in str(excinfo.value)
    assert not (tmp_path / "Daily").exists()


def test_summarize_rejects_unsupported_source():
    with pytest.raises(summarize.SummarizeError):
        summarize.summarize("cursor", DAY)


def test_available_agents_reflects_path(monkeypatch):
    monkeypatch.setattr(summarize, "_extra_bin_dirs", lambda: [])
    monkeypatch.setattr(summarize.shutil, "which", lambda name: "/usr/bin/" + name if name == "claude" else None)
    assert summarize.available_agents() == ["claude"]
    assert summarize.agent_available("codex") is False


def test_resolve_executable_falls_back_to_common_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(summarize.shutil, "which", lambda _name: None)
    monkeypatch.setattr(summarize, "_extra_bin_dirs", lambda: [tmp_path])
    codex = tmp_path / "codex"
    codex.write_text("#!/bin/sh\n", encoding="utf-8")
    codex.chmod(0o755)

    assert summarize.resolve_executable("codex") == str(codex)
    assert summarize.agent_available("codex") is True


def test_resolve_executable_ignores_non_executable(tmp_path, monkeypatch):
    monkeypatch.setattr(summarize.shutil, "which", lambda _name: None)
    monkeypatch.setattr(summarize, "_extra_bin_dirs", lambda: [tmp_path])
    (tmp_path / "opencode").write_text("not executable", encoding="utf-8")

    assert summarize.resolve_executable("opencode") is None
    assert summarize.agent_available("opencode") is False


def test_child_env_adds_executable_dir_and_extra_dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(summarize, "_extra_bin_dirs", lambda: [tmp_path / "lib" / "bin"])
    exe = tmp_path / "npm-global" / "bin" / "codex"

    path = summarize._child_env(str(exe))["PATH"].split(":")

    assert path[:2] == ["/usr/bin", "/bin"]
    assert str(exe.parent) in path
    assert str(tmp_path / "lib" / "bin") in path


def test_prompt_contains_materials(monkeypatch):
    materials = collect.Materials(source="claude", day=DAY, text="[10:00] 用户：\n素材正文")
    prompt = summarize.build_prompt("claude", DAY, materials)
    assert "<materials>" in prompt
    assert "素材正文" in prompt
    assert "2026-11-30" in prompt
    assert "不要编造" in prompt


def test_run_cleans_temp_workdir(fake_agent, tmp_path, monkeypatch):
    work = tmp_path / "scratch"
    monkeypatch.setattr(summarize.tempfile, "mkdtemp", lambda prefix="": str(work))
    fake_agent("import sys\nsys.stdin.read()\nprint('ok')")

    summarize.run("claude", "x", timeout=30)

    assert not work.exists()


def test_run_keeps_explicit_workdir(fake_agent, tmp_path):
    work = tmp_path / "keep"
    fake_agent("import sys\nsys.stdin.read()\nprint('ok')")

    summarize.run("claude", "x", timeout=30, cwd=work)

    assert work.is_dir()


def test_build_command_opencode_uses_positional_prompt_and_json():
    cmd = summarize.build_command(
        "opencode", model="p/m", prompt="提示词", workdir=Path("/tmp/work")
    )
    assert cmd[1] == "run"
    assert "--format" in cmd and "json" in cmd
    assert "--agent" in cmd and "plan" in cmd
    assert "--title" in cmd and collect.OPENCODE_INTERNAL_TITLE in cmd
    assert "--dir" in cmd and "/tmp/work" in cmd
    assert "-m" in cmd and "p/m" in cmd
    assert cmd[-1] == "提示词"


def test_build_command_gemini_uses_prompt_flag_and_json():
    cmd = summarize.build_command("gemini", prompt="提示词", model="gemini-3")
    assert cmd[1] == "-p"
    assert cmd[2].startswith("提示词")
    assert collect.GEMINI_INTERNAL_MARKER in cmd[2]
    assert "--output-format" in cmd and "json" in cmd
    assert "--approval-mode" in cmd and "plan" in cmd
    assert "--skip-trust" in cmd
    assert "-m" in cmd and "gemini-3" in cmd


def test_final_text_parses_opencode_json_events():
    raw = (
        '{"type":"step_start","part":{"type":"step-start"}}\n'
        '{"type":"text","part":{"type":"text","text":"前半"}}\n'
        '{"type":"text","part":{"type":"text","text":"后半"}}\n'
    )
    assert summarize.final_text("opencode", raw) == "前半后半"


def test_final_text_parses_gemini_json():
    assert summarize.final_text("gemini", '{"response":"收到","stats":{}}') == "收到"


def test_final_text_raises_on_gemini_error():
    with pytest.raises(summarize.SummarizeError, match="额度不足"):
        summarize.final_text("gemini", '{"error":{"message":"额度不足"}}')


def test_build_command_antigravity_uses_print_json_plan(monkeypatch):
    monkeypatch.setattr(summarize, "resolve_executable", lambda _name: None)
    cmd = summarize.build_command("antigravity", prompt="提示词", model="gemini-3-pro")
    assert cmd[0] == "agy"
    assert cmd[1] == "-p"
    assert cmd[2].startswith("提示词")
    assert collect.ANTIGRAVITY_INTERNAL_MARKER in cmd[2]
    assert cmd[3:] == ["--output-format", "json", "--mode", "plan", "--model", "gemini-3-pro"]


def test_build_command_antigravity_without_model(monkeypatch):
    monkeypatch.setattr(summarize, "resolve_executable", lambda _name: None)
    cmd = summarize.build_command("antigravity", prompt="提示词")
    assert "--model" not in cmd
    assert cmd[3:] == ["--output-format", "json", "--mode", "plan"]


def test_final_text_parses_antigravity_json():
    raw = json.dumps({"conversation_id": "c1", "status": "SUCCESS", "response": "收到"})
    assert summarize.final_text("antigravity", raw) == "收到"


def test_final_text_raises_on_antigravity_error():
    with pytest.raises(summarize.SummarizeError, match="额度不足"):
        summarize.final_text("antigravity", '{"status":"ERROR","error":"额度不足"}')
    with pytest.raises(summarize.SummarizeError, match="Antigravity 返回状态"):
        summarize.final_text("antigravity", '{"status":"FAILED","response":""}')


def test_final_text_antigravity_non_json_falls_back_to_raw():
    assert summarize.final_text("antigravity", "纯文本回复") == "纯文本回复"


# ---------------------------------------------------------------- 覆盖保护、冲突与备份


def _valid_summary_text() -> str:
    return (
        "---\ndate: 2026-11-30\nsource: claude\nschema: 2\n---\n\n"
        "## 今日完成\n"
        "- 完成：做完了｜产出：测试\n\n"
        "## 待办\n"
        "- [ ] 继续\n"
    )


def _stub_summarize(monkeypatch, tmp_path, *, during_run=None):
    """固定素材与 agent 返回，返回目标每日笔记路径；``during_run`` 在返回前执行。"""
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    materials = collect.Materials(source="claude", day=DAY, text="素材", files=1)
    monkeypatch.setattr(summarize.collect, "extract", lambda *a, **k: materials)

    def fake_run(*args, **kwargs):
        if during_run is not None:
            during_run()
        return summarize.RunResult(_valid_summary_text(), 0, "", 1.0)

    monkeypatch.setattr(summarize, "run", fake_run)
    return tmp_path / "Daily" / "2026-11-30" / "claude.md"


def _tmp_files(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file() and path.name.endswith(".tmp")]


def test_summarize_successful_overwrite_backs_up_old_note(monkeypatch, tmp_path):
    note = _stub_summarize(monkeypatch, tmp_path)
    note.parent.mkdir(parents=True)
    note.write_text("# 旧笔记\n", encoding="utf-8")
    stages: list[str] = []

    result = summarize.summarize("claude", DAY, on_stage=stages.append)

    assert result.path == note
    assert result.path.read_text(encoding="utf-8") == _valid_summary_text()
    assert result.backup is not None
    assert result.backup.read_text(encoding="utf-8") == "# 旧笔记\n"
    assert tmp_path / ".backups" / "daily" in result.backup.parents
    assert any(f"已备份旧笔记：{result.backup}" in line for line in stages)
    assert any("已写入" in line for line in stages)
    assert _tmp_files(tmp_path) == []


def test_summarize_conflict_when_note_modified_during_run(monkeypatch, tmp_path):
    note = tmp_path / "Daily" / "2026-11-30" / "claude.md"

    def tamper():
        note.write_text("生成期间手改\n", encoding="utf-8")

    _stub_summarize(monkeypatch, tmp_path, during_run=tamper)
    note.parent.mkdir(parents=True)
    note.write_text("生成前内容\n", encoding="utf-8")

    with pytest.raises(summarize.SummarizeConflictError) as excinfo:
        summarize.summarize("claude", DAY)

    assert excinfo.value.conflicts == ["Daily/2026-11-30/claude.md（已修改）"]
    message = str(excinfo.value)
    assert "Daily/2026-11-30/claude.md（已修改）" in message
    assert "--force" in message
    assert isinstance(excinfo.value, summarize.SummarizeError)
    assert note.read_text(encoding="utf-8") == "生成期间手改\n"
    assert not (tmp_path / ".backups").exists()
    assert _tmp_files(tmp_path) == []


def test_summarize_conflict_when_same_name_note_created_during_run(monkeypatch, tmp_path):
    note = tmp_path / "Daily" / "2026-11-30" / "claude.md"

    def create_note():
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("用户新建\n", encoding="utf-8")

    _stub_summarize(monkeypatch, tmp_path, during_run=create_note)

    with pytest.raises(summarize.SummarizeConflictError) as excinfo:
        summarize.summarize("claude", DAY)

    assert excinfo.value.conflicts == ["Daily/2026-11-30/claude.md（同名新建）"]
    assert "--force" in str(excinfo.value)
    assert note.read_text(encoding="utf-8") == "用户新建\n"
    assert not (tmp_path / ".backups").exists()
    assert _tmp_files(tmp_path) == []


def test_summarize_conflict_when_note_deleted_during_run(monkeypatch, tmp_path):
    note = tmp_path / "Daily" / "2026-11-30" / "claude.md"
    note.parent.mkdir(parents=True)
    note.write_text("旧内容\n", encoding="utf-8")

    _stub_summarize(monkeypatch, tmp_path, during_run=note.unlink)

    with pytest.raises(summarize.SummarizeConflictError) as excinfo:
        summarize.summarize("claude", DAY)

    assert excinfo.value.conflicts == ["Daily/2026-11-30/claude.md（已删除）"]
    assert not note.exists()
    assert not (tmp_path / ".backups").exists()
    assert _tmp_files(tmp_path) == []


def test_summarize_conflict_when_note_becomes_unreadable(monkeypatch, tmp_path):
    note = tmp_path / "Daily" / "2026-11-30" / "claude.md"
    note.parent.mkdir(parents=True)
    note.write_text("旧内容\n", encoding="utf-8")

    def turn_into_directory():
        note.unlink()
        note.mkdir()

    _stub_summarize(monkeypatch, tmp_path, during_run=turn_into_directory)

    with pytest.raises(summarize.SummarizeConflictError) as excinfo:
        summarize.summarize("claude", DAY)

    assert excinfo.value.conflicts == ["Daily/2026-11-30/claude.md（读取失败）"]
    assert note.is_dir()
    assert not (tmp_path / ".backups").exists()
    assert _tmp_files(tmp_path) == []


def test_summarize_force_skips_conflict_and_backs_up_modified_note(monkeypatch, tmp_path):
    note = tmp_path / "Daily" / "2026-11-30" / "claude.md"

    def modify():
        note.write_text("用户最新修改\n", encoding="utf-8")

    _stub_summarize(monkeypatch, tmp_path, during_run=modify)
    note.parent.mkdir(parents=True)
    note.write_text("旧内容\n", encoding="utf-8")
    stages: list[str] = []

    result = summarize.summarize("claude", DAY, force=True, on_stage=stages.append)

    assert result.path == note
    assert result.path.read_text(encoding="utf-8") == _valid_summary_text()
    assert result.backup is not None
    assert result.backup.read_text(encoding="utf-8") == "用户最新修改\n"
    assert any(f"已备份旧笔记：{result.backup}" in line for line in stages)
    assert _tmp_files(tmp_path) == []


def test_summarize_no_write_skips_snapshot_and_conflict(monkeypatch, tmp_path):
    note = tmp_path / "Daily" / "2026-11-30" / "claude.md"
    note.parent.mkdir(parents=True)
    note.write_text("旧内容\n", encoding="utf-8")
    snapshot_calls: list[Path] = []
    original_snapshot = summarize._read_note_snapshot

    def spy(path):
        snapshot_calls.append(path)
        return original_snapshot(path)

    monkeypatch.setattr(summarize, "_read_note_snapshot", spy)

    def modify():
        note.write_text("生成期间手改\n", encoding="utf-8")

    _stub_summarize(monkeypatch, tmp_path, during_run=modify)

    result = summarize.summarize("claude", DAY, write=False)

    assert result.path == Path("")
    assert result.backup is None
    assert snapshot_calls == []
    assert note.read_text(encoding="utf-8") == "生成期间手改\n"
    assert not (tmp_path / ".backups").exists()
    assert _tmp_files(tmp_path) == []


def test_summarize_wraps_backup_failure_and_keeps_original(monkeypatch, tmp_path):
    import chatsift.vault as vault

    note = _stub_summarize(monkeypatch, tmp_path)
    note.parent.mkdir(parents=True)
    note.write_text("原笔记\n", encoding="utf-8")

    def fail_copy(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(vault.shutil, "copy2", fail_copy)

    with pytest.raises(summarize.SummarizeError) as excinfo:
        summarize.summarize("claude", DAY)

    message = str(excinfo.value)
    assert message.startswith("备份旧每日笔记失败")
    assert "磁盘满" in message
    assert note.read_text(encoding="utf-8") == "原笔记\n"
    assert not (tmp_path / ".backups").exists()
    assert _tmp_files(tmp_path) == []


def test_summarize_wraps_write_failure_and_keeps_original(monkeypatch, tmp_path):
    import chatsift.vault as vault

    note = _stub_summarize(monkeypatch, tmp_path)
    note.parent.mkdir(parents=True)
    note.write_text("原笔记\n", encoding="utf-8")
    note.chmod(0o640)

    def fail_replace(src, dst):
        raise OSError("模拟替换失败")

    monkeypatch.setattr(vault.os, "replace", fail_replace)

    with pytest.raises(summarize.SummarizeError) as excinfo:
        summarize.summarize("claude", DAY)

    message = str(excinfo.value)
    assert message.startswith("写入每日笔记失败")
    assert "模拟替换失败" in message
    assert note.read_text(encoding="utf-8") == "原笔记\n"
    assert note.stat().st_mode & 0o777 == 0o640
    assert _tmp_files(tmp_path) == []


# ---------------------------------------------------------------- 排除规则


def _write_claude_session(root, name, *, cwd, text, day=DAY):
    import os
    from datetime import datetime

    from chatsift.collect import TZ

    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    line = json.dumps(
        {
            "type": "user",
            "timestamp": f"{day.isoformat()}T02:00:00Z",
            "cwd": str(cwd),
            "message": {"id": f"msg-{name}", "content": [{"type": "text", "text": text}]},
        },
        ensure_ascii=False,
    )
    path.write_text(line + "\n", encoding="utf-8")
    stamp = datetime(day.year, day.month, day.day, 12, tzinfo=TZ).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def _note(day=DAY, source="claude"):
    return (
        f"---\ndate: {day.isoformat()}\nsource: {source}\n---\n\n"
        "## 今日完成\n- 做完了\n"
    )


def _setup_exclusion_env(tmp_path, monkeypatch, rules=None):
    config_home = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path / "vault"))
    cfg = config_home / "chatsift" / "exclusions.json"
    if rules is not None:
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    return config_home, cfg


def test_summarize_invalid_rules_fail_closed_without_model_or_write(tmp_path, monkeypatch):
    config_home, cfg = _setup_exclusion_env(tmp_path, monkeypatch)
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text("{ bad json", encoding="utf-8")
    calls = []
    monkeypatch.setattr(summarize, "run", lambda *a, **k: calls.append("run"))
    monkeypatch.setattr(
        summarize.collect,
        "extract",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应读取会话")),
    )

    with pytest.raises(summarize.SummarizeError) as excinfo:
        summarize.summarize("claude", DAY)

    message = str(excinfo.value)
    assert str(cfg) in message
    assert "JSON" in message or "无效" in message
    assert "修复或删除" in message
    assert calls == []
    vault = tmp_path / "vault"
    assert not (vault / "Daily").exists()
    assert not (vault / ".backups").exists()
    assert not (config_home / "chatsift" / "exclusions-state.json").exists()


def test_summarize_excludes_sensitive_and_records_state(tmp_path, monkeypatch):
    config_home, cfg = _setup_exclusion_env(tmp_path, monkeypatch)
    sessions = tmp_path / "sessions"
    secret = tmp_path / "secret-project"
    normal = tmp_path / "normal-project"
    _write_claude_session(sessions, "secret.jsonl", cwd=secret, text="SECRET_SENTINEL_PROMPT")
    _write_claude_session(sessions, "normal.jsonl", cwd=normal, text="普通项目素材")
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(
        json.dumps(
            {"version": 1, "rules": [{"source": "claude", "kind": "project", "value": str(secret)}]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(summarize.collect, "source_root", lambda source: sessions)
    captured = {}

    def fake_run(source, prompt, **kwargs):
        captured["prompt"] = prompt
        return summarize.RunResult(_note(), 0, "", 1.0)

    monkeypatch.setattr(summarize, "run", fake_run)

    result = summarize.summarize("claude", DAY)

    assert "SECRET_SENTINEL_PROMPT" not in captured["prompt"]
    assert "普通项目素材" in captured["prompt"]
    assert result.materials.excluded_sessions == 1
    assert result.path.is_file()
    state = json.loads((config_home / "chatsift" / "exclusions-state.json").read_text(encoding="utf-8"))
    assert state["last_summarize"]["day"] == DAY.isoformat()
    assert state["last_summarize"]["source"] == "claude"
    assert state["last_summarize"]["excluded"] == 1
    raw = (config_home / "chatsift" / "exclusions-state.json").read_text(encoding="utf-8")
    assert "SECRET_SENTINEL_PROMPT" not in raw
    assert str(secret) not in raw


def test_summarize_all_excluded_raises_empty_without_model(tmp_path, monkeypatch):
    config_home, cfg = _setup_exclusion_env(tmp_path, monkeypatch)
    sessions = tmp_path / "sessions"
    secret = tmp_path / "secret-project"
    _write_claude_session(sessions, "secret.jsonl", cwd=secret, text="SECRET_SENTINEL_ALL")
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(
        json.dumps(
            {"version": 1, "rules": [{"kind": "project", "value": str(secret)}]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(summarize.collect, "source_root", lambda source: sessions)
    calls = []
    monkeypatch.setattr(summarize, "run", lambda *a, **k: calls.append("run"))

    with pytest.raises(summarize.EmptySourceError) as excinfo:
        summarize.summarize("claude", DAY)

    message = str(excinfo.value)
    assert "全部命中本地排除规则" in message
    assert "1 个" in message
    assert "未调用模型" in message
    assert calls == []
    vault = tmp_path / "vault"
    assert not (vault / "Daily").exists()
    assert not (vault / ".backups").exists()
    state = json.loads((config_home / "chatsift" / "exclusions-state.json").read_text(encoding="utf-8"))
    assert state["last_summarize"]["excluded"] == 1


def test_summarize_empty_source_keeps_legacy_message(tmp_path, monkeypatch):
    config_home, _cfg = _setup_exclusion_env(tmp_path, monkeypatch)
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    monkeypatch.setattr(summarize.collect, "source_root", lambda source: sessions)
    with pytest.raises(summarize.EmptySourceError) as excinfo:
        summarize.summarize("claude", DAY)
    assert "没有找到" in str(excinfo.value)
    assert "排除规则" not in str(excinfo.value)
    assert not (config_home / "chatsift" / "exclusions-state.json").exists()


def test_summarize_state_write_failure_does_not_block(tmp_path, monkeypatch):
    config_home, cfg = _setup_exclusion_env(tmp_path, monkeypatch)
    sessions = tmp_path / "sessions"
    secret = tmp_path / "secret-project"
    normal = tmp_path / "normal-project"
    _write_claude_session(sessions, "secret.jsonl", cwd=secret, text="SECRET")
    _write_claude_session(sessions, "normal.jsonl", cwd=normal, text="普通内容")
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(
        json.dumps({"version": 1, "rules": [{"kind": "project", "value": str(secret)}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(summarize.collect, "source_root", lambda source: sessions)
    monkeypatch.setattr(
        summarize,
        "run",
        lambda *a, **k: summarize.RunResult(_note(), 0, "", 1.0),
    )

    result = summarize.summarize("claude", DAY)
    assert result.materials.excluded_sessions == 1


def test_summarize_disabled_rules_restore_sensitive_content(tmp_path, monkeypatch):
    config_home, cfg = _setup_exclusion_env(tmp_path, monkeypatch)
    sessions = tmp_path / "sessions"
    secret = tmp_path / "secret-project"
    normal = tmp_path / "normal-project"
    _write_claude_session(sessions, "secret.jsonl", cwd=secret, text="SECRET_SENTINEL_RESTORE")
    _write_claude_session(sessions, "normal.jsonl", cwd=normal, text="普通项目素材")
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(
        json.dumps({"version": 1, "rules": [{"kind": "project", "value": str(secret)}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(summarize.collect, "source_root", lambda source: sessions)
    prompts = []

    def fake_run(source, prompt, **kwargs):
        prompts.append(prompt)
        return summarize.RunResult(_note(), 0, "", 1.0)

    monkeypatch.setattr(summarize, "run", fake_run)
    summarize.summarize("claude", DAY, write=False)
    assert prompts and "SECRET_SENTINEL_RESTORE" not in prompts[-1]
    assert "普通项目素材" in prompts[-1]

    cfg.unlink()
    summarize.summarize("claude", DAY, write=False)
    assert len(prompts) == 2
    assert "SECRET_SENTINEL_RESTORE" in prompts[-1]


# ---------------------------------------------------------------- 凭据扫描与打码

SECRET_SENTINEL = "sk-proj-SentinelValue1234567890"


def _secret_summary() -> str:
    return _valid_summary_text().replace(
        "- 完成：做完了｜产出：测试",
        f"- 完成：做完了｜产出：{SECRET_SENTINEL}｜验证：测试",
    )


def _stub_secret_summarize(monkeypatch, tmp_path):
    note = _stub_summarize(monkeypatch, tmp_path)
    text = _secret_summary()

    def fake_run(*args, **kwargs):
        return summarize.RunResult(text, 0, "", 1.0)

    monkeypatch.setattr(summarize, "run", fake_run)
    return note


def test_summary_result_secret_report_defaults_empty_and_legacy_constructor():
    from chatsift import secrets_guard

    result = summarize.SummaryResult(
        source="claude",
        day=DAY,
        path=Path("/tmp/x.md"),
        materials=collect.Materials(source="claude", day=DAY, text="素材"),
        prompt_chars=0,
        output_chars=0,
        elapsed=0.0,
        counts={},
        backup=None,
    )
    assert result.secret_report.findings == ()
    assert result.secret_report == secrets_guard.EMPTY_REPORT


def test_summarize_warn_keeps_written_bytes_and_reports_without_value(monkeypatch, tmp_path):
    note = _stub_secret_summarize(monkeypatch, tmp_path)

    result = summarize.summarize("claude", DAY, secret_mode="warn")

    assert SECRET_SENTINEL in note.read_text(encoding="utf-8")
    assert len(result.secret_report.findings) == 1
    finding = result.secret_report.findings[0]
    assert finding.line == 8
    assert finding.kind == "openai_key"
    assert finding.target == str(note)
    assert SECRET_SENTINEL not in repr(result.secret_report)
    assert result.secret_report.to_dict() == [{"line": 8, "kind": "openai_key"}]


def test_summarize_redact_masks_written_text_keeps_frontmatter_and_backup(
    monkeypatch, tmp_path
):
    from chatsift import secrets_guard

    note = _stub_secret_summarize(monkeypatch, tmp_path)
    note.parent.mkdir(parents=True)
    note.write_text("旧笔记原字节\n", encoding="utf-8")

    result = summarize.summarize("claude", DAY, secret_mode="redact")

    written = note.read_text(encoding="utf-8")
    assert SECRET_SENTINEL not in written
    assert "[REDACTED:openai_key]" in written
    assert "date: 2026-11-30" in written
    assert "source: claude" in written
    assert result.secret_report.redacted == 1
    assert result.secret_report.findings[0].kind == "openai_key"
    assert result.secret_report.findings[0].target == str(note)
    assert result.backup is not None
    assert result.backup.read_text(encoding="utf-8") == "旧笔记原字节\n"
    assert secrets_guard.scan(written).findings == ()
    assert summarize.is_summary(written)


def test_summarize_allow_skips_scan(monkeypatch, tmp_path):
    note = _stub_secret_summarize(monkeypatch, tmp_path)

    result = summarize.summarize("claude", DAY, secret_mode="allow")

    assert SECRET_SENTINEL in note.read_text(encoding="utf-8")
    assert result.secret_report.findings == ()


def test_summarize_no_write_does_not_scan(monkeypatch, tmp_path):
    _stub_secret_summarize(monkeypatch, tmp_path)

    def boom(*args, **kwargs):
        raise AssertionError("write=False 不应扫描")

    monkeypatch.setattr(summarize.secrets_guard, "apply_secret_mode", boom)
    result = summarize.summarize("claude", DAY, write=False, secret_mode="redact")

    assert result.path == Path("")
    assert result.secret_report.findings == ()


def test_summarize_scan_error_does_not_block_write(monkeypatch, tmp_path):
    note = _stub_secret_summarize(monkeypatch, tmp_path)

    def boom(*args, **kwargs):
        raise RuntimeError("regex boom")

    monkeypatch.setattr(summarize.secrets_guard, "scan", boom)
    result = summarize.summarize("claude", DAY, secret_mode="warn")

    assert SECRET_SENTINEL in note.read_text(encoding="utf-8")
    assert result.secret_report.findings == ()


def test_summarize_redact_error_does_not_write_half_masked(monkeypatch, tmp_path):
    note = _stub_secret_summarize(monkeypatch, tmp_path)

    def boom(*args, **kwargs):
        raise RuntimeError("redact boom")

    monkeypatch.setattr(summarize.secrets_guard, "redact", boom)
    result = summarize.summarize("claude", DAY, secret_mode="redact")

    text = note.read_text(encoding="utf-8")
    assert SECRET_SENTINEL in text
    assert "[REDACTED:" not in text
    assert result.secret_report.findings == ()


def test_summarize_rejects_unknown_secret_mode(monkeypatch, tmp_path):
    _stub_secret_summarize(monkeypatch, tmp_path)
    with pytest.raises(ValueError):
        summarize.summarize("claude", DAY, secret_mode="strict")
