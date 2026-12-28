"""定时任务模块测试：日期解析、配置读写、系统调度命令生成、流水线执行与 CLI。"""

import json
import os
import plistlib
import subprocess
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from chatsift import schedule

TZ = ZoneInfo("Asia/Shanghai")


@pytest.fixture(autouse=True)
def _isolate_schedule_user_config(tmp_path, monkeypatch):
    """所有用例默认把用户级配置目录隔离到临时路径，避免写真实摘要。"""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("HOME", str(tmp_path / "xdg-home"))


@pytest.fixture
def sched_env(tmp_path, monkeypatch):
    """把用户配置与 HOME 指到临时目录，避免碰到真实定时任务。"""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("SIFT_HOME", raising=False)
    monkeypatch.setattr(schedule, "default_sources", lambda: ("codex",))
    # 预检会探测本机 agent 与模型配置；测试里固定为就绪，避免依赖运行环境。
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    monkeypatch.setattr(
        schedule.api,
        "current",
        lambda: {"base_url": "https://example.test/v1", "api_key": "sk-test", "model": "m"},
    )
    return tmp_path


# ---------------------------------------------------------------- 基础解析


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [("9:05", "09:05"), ("00:00", "00:00"), ("23:59", "23:59"), (" 7:30 ", "07:30")],
)
def test_normalize_time_accepts_valid(raw, normalized):
    assert schedule.normalize_time(raw) == normalized


@pytest.mark.parametrize("raw", ["", "24:00", "12:60", "1230", "1:2:3", "ab:cd", "8:", "-1:00"])
def test_normalize_time_rejects_invalid(raw):
    with pytest.raises(ValueError):
        schedule.normalize_time(raw)


def test_normalize_sources_dedupes_and_fixes_order():
    assert schedule.normalize_sources("gemini, codex,claude,codex") == (
        "claude",
        "codex",
        "gemini",
    )
    assert schedule.normalize_sources("antigravity,gemini") == ("gemini", "antigravity")
    assert schedule.normalize_sources(["claude"]) == ("claude",)


def test_normalize_sources_rejects_empty_and_unknown():
    with pytest.raises(ValueError, match="至少"):
        schedule.normalize_sources(" , ")
    with pytest.raises(ValueError, match="不认识"):
        schedule.normalize_sources("claude,nope")


def test_resolve_target_today_and_yesterday_use_shanghai():
    # UTC 仍是 15 号晚上，上海已经是 16 号；today / yesterday 都按上海算
    moment = datetime(2026, 12, 15, 23, 30, tzinfo=ZoneInfo("UTC"))
    assert schedule.resolve_target(schedule.TARGET_TODAY, moment) == date(2026, 12, 16)
    assert schedule.resolve_target(schedule.TARGET_YESTERDAY, moment) == date(2026, 12, 15)

    # naive 时间按上海时区理解
    naive = datetime(2026, 12, 16, 0, 30)
    assert schedule.resolve_target(schedule.TARGET_YESTERDAY, naive) == date(2026, 12, 15)


def test_resolve_target_rejects_unknown():
    with pytest.raises(ValueError):
        schedule.resolve_target("tomorrow")


def test_next_run_is_strictly_in_the_future_and_wraps():
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    before = datetime(2026, 12, 15, 10, 0, tzinfo=TZ)
    assert schedule.next_run(cfg, before) == datetime(2026, 12, 15, 23, 30, tzinfo=TZ)

    exact = datetime(2026, 12, 15, 23, 30, tzinfo=TZ)
    assert schedule.next_run(cfg, exact) == datetime(2026, 12, 16, 23, 30, tzinfo=TZ)

    after = datetime(2026, 12, 15, 23, 31, tzinfo=TZ)
    assert schedule.next_run(cfg, after) == datetime(2026, 12, 16, 23, 30, tzinfo=TZ)


def test_next_target_follows_window_rule():
    cfg = schedule.Schedule(
        time="08:00", target=schedule.TARGET_YESTERDAY, sources=("claude",)
    )
    moment = datetime(2026, 12, 16, 7, 0, tzinfo=TZ)
    # 下一次在 16 日 08:00 触发，总结的是「昨天」15 日的对话
    assert schedule.next_run(cfg, moment).date() == date(2026, 12, 16)
    assert schedule.next_target(cfg, moment) == date(2026, 12, 15)


# ---------------------------------------------------------------- 配置读写


def test_schedule_roundtrip_and_defaults(tmp_path):
    cfg = schedule.Schedule(
        time="7:05",
        target=schedule.TARGET_YESTERDAY,
        sources=("gemini", "codex"),
        model="m1",
        pipeline=False,
        enabled=False,
    )
    path = schedule.save_schedule(cfg, tmp_path / "schedule.json")

    loaded = schedule.load_schedule(path)
    assert loaded == schedule.Schedule(
        time="07:05",
        target=schedule.TARGET_YESTERDAY,
        sources=("codex", "gemini"),
        model="m1",
        pipeline=False,
        enabled=False,
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["sources"] == ["codex", "gemini"]


def test_schedule_from_dict_fills_missing_sources_from_defaults(sched_env):
    cfg = schedule.Schedule.from_dict({"time": "23:30"})
    assert cfg.target == schedule.TARGET_TODAY
    assert cfg.sources == ("codex",)
    assert cfg.pipeline is True
    assert cfg.enabled is True


def test_schedule_from_dict_from_legacy_string_sources():
    cfg = schedule.Schedule.from_dict({"time": "23:30", "sources": "claude,codex"})
    assert cfg.sources == ("claude", "codex")


@pytest.mark.parametrize(
    "data",
    [
        "not a dict",
        {},
        {"time": ""},
        {"time": "not-a-time"},
        {"time": "23:30", "target": "tomorrow"},
        {"time": "23:30", "sources": ["unknown"]},
    ],
)
def test_schedule_from_dict_rejects_invalid(data):
    with pytest.raises(ValueError):
        schedule.Schedule.from_dict(data)


def test_load_schedule_missing_returns_none(tmp_path):
    assert schedule.load_schedule(tmp_path / "missing.json") is None


def test_load_schedule_corrupted_raises(tmp_path):
    path = tmp_path / "schedule.json"
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(schedule.ScheduleError, match="读取"):
        schedule.load_schedule(path)
    path.write_text('{"time": "99:99"}', encoding="utf-8")
    with pytest.raises(schedule.ScheduleError, match="无效"):
        schedule.load_schedule(path)


def test_save_schedule_backs_up_before_overwrite(tmp_path):
    path = tmp_path / "schedule.json"
    first = schedule.Schedule(time="22:00", sources=("claude",))
    second = schedule.Schedule(time="23:00", sources=("codex",))
    schedule.save_schedule(first, path)
    assert not (tmp_path / ".codex-backups").exists()

    schedule.save_schedule(second, path)
    backups = list((tmp_path / ".codex-backups").glob("schedule.json.*"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8"))["time"] == "22:00"
    assert json.loads(path.read_text(encoding="utf-8"))["time"] == "23:00"


def test_delete_schedule_config_backs_up_and_returns_flag(tmp_path):
    path = tmp_path / "schedule.json"
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    assert schedule.delete_schedule_config(path) is False
    schedule.save_schedule(cfg, path)
    assert schedule.delete_schedule_config(path) is True
    assert not path.exists()
    assert list((tmp_path / ".codex-backups").glob("schedule.json.*"))


def test_schedule_config_paths_follow_xdg(sched_env):
    assert schedule.schedule_config_path() == sched_env / "config" / "chatsift" / "schedule.json"
    assert schedule.schedule_log_path() == sched_env / "config" / "chatsift" / "logs" / "schedule.log"
    assert schedule.schedule_state_path() == sched_env / "config" / "chatsift" / "schedule-state.json"
    assert schedule.schedule_last_run_path() == sched_env / "config" / "chatsift" / "schedule-last-run.json"
    assert schedule.schedule_lock_path() == sched_env / "config" / "chatsift" / "chatsift-operation.lock"


# ---------------------------------------------------------------- 系统调度渲染


def test_launchd_plist_contains_schedule_and_environment(monkeypatch):
    monkeypatch.setenv("SIFT_HOME", "/tmp/sift-home")
    cfg = schedule.Schedule(
        time="7:05",
        target=schedule.TARGET_YESTERDAY,
        sources=("claude", "codex"),
        model="m",
    )
    text = schedule.render_launchd_plist(
        cfg,
        program_arguments=["/opt/bin/sift", "schedule", "run"],
        log_path="/tmp/sift.log",
        env_path="/custom/bin:/usr/bin",
    )
    data = plistlib.loads(text.encode("utf-8"))

    assert data["Label"] == schedule.LABEL
    assert data["ProgramArguments"] == ["/opt/bin/sift", "schedule", "run"]
    assert data["StartCalendarInterval"] == {"Hour": 7, "Minute": 5}
    assert data["StartInterval"] == schedule.HEARTBEAT_SECONDS
    assert data["RunAtLoad"] is True
    assert data["StandardOutPath"] == "/tmp/sift.log"
    assert data["StandardErrorPath"] == "/tmp/sift.log"
    env = data["EnvironmentVariables"]
    assert env["PATH"].startswith("/custom/bin:/usr/bin:")
    assert str(schedule.Path.home() / ".local" / "bin") in env["PATH"]
    assert env["SIFT_HOME"] == "/tmp/sift-home"


def test_cron_line_quotes_paths_and_redirects_log():
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    line = schedule.cron_line(
        cfg,
        program_arguments=["/Users/a b/sift", "schedule", "run"],
        log_path="/tmp/my log/schedule.log",
        env_path="/usr/bin:/bin",
    )
    assert line.startswith("30 23 * * * PATH=/usr/bin:/bin:")
    assert "'/Users/a b/sift' schedule run" in line
    assert ">> '/tmp/my log/schedule.log' 2>&1" in line


def test_merge_crontab_replaces_and_removes_managed_block():
    existing = (
        "MAILTO=me@example.com\n"
        "0 1 * * * /usr/bin/backup\n"
        "\n"
        f"{schedule.CRON_BEGIN}\n"
        "30 23 * * * old\n"
        f"{schedule.CRON_END}\n"
        "15 4 * * * /usr/bin/other\n"
    )
    entry = "45 6 * * * /x/sift schedule run >> /tmp/l 2>&1"
    merged = schedule.merge_crontab(existing, entry)
    assert "MAILTO=me@example.com" in merged
    assert "0 1 * * * /usr/bin/backup" in merged
    assert "15 4 * * * /usr/bin/other" in merged
    assert "old" not in merged
    assert merged.count(schedule.CRON_BEGIN) == 1
    assert entry in merged
    # 幂等
    assert schedule.merge_crontab(merged, entry) == merged

    removed = schedule.merge_crontab(merged, None)
    assert schedule.CRON_BEGIN not in removed
    assert entry not in removed
    assert "MAILTO=me@example.com" in removed
    assert "15 4 * * * /usr/bin/other" in removed


def test_merge_crontab_empty_existing():
    entry = "0 8 * * * /x/sift schedule run"
    merged = schedule.merge_crontab("", entry)
    assert merged == f"{schedule.CRON_BEGIN}\n{entry}\n{schedule.CRON_END}\n"
    assert schedule.merge_crontab("", None) == ""


# ---------------------------------------------------------------- 安装 / 移除


def test_install_launchd_writes_plist_and_calls_launchctl(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(schedule, "launch_agents_dir", lambda: tmp_path / "LaunchAgents")
    monkeypatch.setattr(schedule, "schedule_log_path", lambda: tmp_path / "logs" / "schedule.log")
    monkeypatch.setattr(schedule, "sift_command", lambda: ["/opt/sift"])
    monkeypatch.setattr(schedule.os, "getuid", lambda: 501)
    calls = []

    def runner(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    result = schedule.install(cfg, runner=runner)

    assert result.backend == "launchd"
    assert result.changed is True
    plist = tmp_path / "LaunchAgents" / f"{schedule.LABEL}.plist"
    assert plist.is_file()
    data = plistlib.loads(plist.read_bytes())
    assert data["ProgramArguments"] == ["/opt/sift", "schedule", "run"]
    assert (tmp_path / "logs").is_dir()
    assert calls[0] == ["launchctl", "bootout", f"gui/501/{schedule.LABEL}"]
    assert calls[1] == ["launchctl", "bootstrap", "gui/501", str(plist)]

    # 配置未变时再装：不重写、不备份
    calls.clear()
    same = schedule.install(cfg, runner=runner)
    assert same.changed is False
    assert len(calls) == 2
    assert not (plist.parent / ".codex-backups").exists()

    # 时间变了：覆盖前备份旧 plist
    moved = schedule.Schedule(time="22:00", sources=("claude",))
    changed = schedule.install(moved, runner=runner)
    assert changed.changed is True
    backups = list((plist.parent / ".codex-backups").glob(f"{schedule.LABEL}.plist.*"))
    assert len(backups) == 1

    calls.clear()
    assert schedule.uninstall(runner=runner) is True
    assert not plist.exists()
    assert calls == [["launchctl", "bootout", f"gui/501/{schedule.LABEL}"]]
    assert schedule.uninstall(runner=runner) is False


def test_install_launchd_dry_run_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(schedule, "launch_agents_dir", lambda: tmp_path / "LaunchAgents")
    monkeypatch.setattr(schedule, "schedule_log_path", lambda: tmp_path / "logs" / "schedule.log")
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    calls = []
    result = schedule.install(cfg, dry_run=True, runner=lambda *a, **k: calls.append(a))
    assert result.dry_run is True
    assert "StartCalendarInterval" in result.content
    assert not (tmp_path / "LaunchAgents").exists()
    assert calls == []


def test_install_launchd_falls_back_to_load_on_bootstrap_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(schedule, "launch_agents_dir", lambda: tmp_path / "LaunchAgents")
    monkeypatch.setattr(schedule, "schedule_log_path", lambda: tmp_path / "logs" / "schedule.log")
    monkeypatch.setattr(schedule, "sift_command", lambda: ["/opt/sift"])
    calls = []

    def runner(args, **kwargs):
        calls.append(args)
        if args[:2] == ["launchctl", "bootstrap"]:
            return subprocess.CompletedProcess(args, 1, "", "bootstrap failed")
        return subprocess.CompletedProcess(args, 0, "", "")

    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    schedule.install(cfg, runner=runner)
    assert calls[-1][:2] == ["launchctl", "load"]
    assert calls[-1][-1].endswith(f"{schedule.LABEL}.plist")


def test_install_launchd_reports_both_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(schedule, "launch_agents_dir", lambda: tmp_path / "LaunchAgents")
    monkeypatch.setattr(schedule, "schedule_log_path", lambda: tmp_path / "logs" / "schedule.log")
    monkeypatch.setattr(schedule, "sift_command", lambda: ["/opt/sift"])

    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, "", "nope")

    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    with pytest.raises(schedule.ScheduleError, match="注册 launchd 定时任务失败"):
        schedule.install(cfg, runner=runner)


def test_install_cron_merges_existing_crontab(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(schedule, "schedule_log_path", lambda: tmp_path / "logs" / "schedule.log")
    monkeypatch.setattr(schedule, "sift_command", lambda: ["/opt/sift"])
    state = {"content": "MAILTO=me@example.com\n"}

    def runner(args, **kwargs):
        if args == ["crontab", "-l"]:
            return subprocess.CompletedProcess(args, 0, state["content"], "")
        if args == ["crontab", "-"]:
            state["content"] = kwargs["input"]
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(args)

    cfg = schedule.Schedule(time="7:05", target=schedule.TARGET_YESTERDAY, sources=("codex",))
    result = schedule.install(cfg, runner=runner)

    assert result.backend == "cron"
    assert result.changed is True
    assert "MAILTO=me@example.com" in state["content"]
    assert schedule.CRON_BEGIN in state["content"]
    assert "5 7 * * * PATH=" in state["content"]
    assert "/opt/sift schedule run" in state["content"]
    assert "logs/schedule.log" in state["content"]
    assert (tmp_path / "logs").is_dir()

    unchanged = schedule.install(cfg, runner=runner)
    assert unchanged.changed is False

    moved = schedule.Schedule(time="9:00", sources=("codex",))
    updated = schedule.install(moved, runner=runner)
    assert updated.changed is True
    assert "0 9 * * * PATH=" in state["content"]
    assert state["content"].count(schedule.CRON_BEGIN) == 1

    assert schedule.uninstall(runner=runner) is True
    assert schedule.CRON_BEGIN not in state["content"]
    assert "MAILTO=me@example.com" in state["content"]
    assert schedule.uninstall(runner=runner) is False


def test_read_crontab_treats_no_crontab_as_empty(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")

    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, "", "no crontab for user")

    assert schedule._read_crontab(runner) == ""
    # 写入空内容时不调用 crontab -
    result = schedule._install_cron(
        schedule.Schedule(time="23:30", sources=("claude",)), dry_run=True, runner=runner
    )
    assert result.dry_run is True


def test_read_crontab_raises_on_real_failure():
    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, "", "permission denied")

    with pytest.raises(schedule.ScheduleError, match="读取 crontab 失败"):
        schedule._read_crontab(runner)


def test_install_cron_writes_failure_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(schedule, "schedule_log_path", lambda: tmp_path / "s.log")

    def runner(args, **kwargs):
        if args == ["crontab", "-l"]:
            return subprocess.CompletedProcess(args, 1, "", "no crontab for user")
        return subprocess.CompletedProcess(args, 1, "", "write failed")

    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    with pytest.raises(schedule.ScheduleError, match="写入 crontab 失败"):
        schedule.install(cfg, runner=runner)


def test_install_unsupported_platform(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    with pytest.raises(schedule.ScheduleError, match="暂不支持"):
        schedule.install(cfg)
    with pytest.raises(schedule.ScheduleError, match="暂不支持"):
        schedule.uninstall()


def test_is_installed_checks_plist_on_macos(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(schedule, "plist_path", lambda: tmp_path / "x.plist")
    assert schedule.is_installed() is False
    (tmp_path / "x.plist").write_text("x", encoding="utf-8")
    assert schedule.is_installed() is True


def test_is_installed_checks_crontab_block_on_linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(schedule, "sift_command", lambda: ["/opt/sift"])

    def fake_run(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, f"{schedule.CRON_BEGIN}\nx\n", "")

    monkeypatch.setattr(schedule.subprocess, "run", fake_run)
    assert schedule.is_installed() is True


# ---------------------------------------------------------------- 执行一次


def _patch_vault(tmp_path, monkeypatch):
    day_folder = tmp_path / "Day"
    day_folder.mkdir()
    monkeypatch.setattr(schedule, "day_dir", lambda day: day_folder)


def test_run_scheduled_dry_run_plans_commands():
    cfg = schedule.Schedule(
        time="23:30",
        target=schedule.TARGET_YESTERDAY,
        sources=("claude", "codex"),
        model="m",
    )
    lines = []
    moment = datetime(2026, 12, 16, 8, 0, tzinfo=TZ)
    result = schedule.run_scheduled(cfg, now=moment, dry_run=True, emit=lines.append)

    assert result.day == date(2026, 12, 15)
    assert result.dry_run is True
    assert result.exit_code == 0
    assert result.planned == [
        ["sift", "summarize", "--source", "claude", "--date", "2026-12-15", "--model", "m"],
        ["sift", "summarize", "--source", "codex", "--date", "2026-12-15", "--model", "m"],
        ["sift", "digest", "--date", "2026-12-15"],
        ["sift", "compile", "--date", "2026-12-15"],
    ]
    assert any("定时总结 2026-12-15" in line for line in lines)


def test_run_scheduled_today_runs_sources_digest_compile(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)
    calls = []

    def fake_summarize(source, day, *, model=None, on_stage=None):
        calls.append(("summarize", source, day, model))
        assert on_stage is not None
        on_stage("跑 agent")
        return type("R", (), {"path": tmp_path / f"{source}.md"})()

    def fake_digest(day, *, on_stage=None):
        calls.append(("digest", day))
        return type("R", (), {"skipped": False, "wiki_path": tmp_path / "wiki.md"})()

    def fake_compile(day, *, on_stage=None):
        calls.append(("compile", day))
        return type("R", (), {"skipped": False, "pages": [tmp_path / "p.md"]})()

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(schedule.digest, "digest", fake_digest)
    monkeypatch.setattr(schedule.wiki_compile, "compile_wiki", fake_compile)

    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude", "codex"))
    result = schedule.run_scheduled(cfg, now=datetime(2026, 12, 16, 23, 30, tzinfo=TZ), emit=lambda _: None)

    assert result.day == date(2026, 12, 16)
    assert result.sources == {"claude": "ok", "codex": "ok"}
    assert result.digest_status == "ok"
    assert result.compile_status == "ok"
    assert result.exit_code == 0
    assert calls == [
        ("summarize", "claude", date(2026, 12, 16), None),
        ("summarize", "codex", date(2026, 12, 16), None),
        ("digest", date(2026, 12, 16)),
        ("compile", date(2026, 12, 16)),
    ]


def test_run_scheduled_skips_empty_source_not_failure(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)
    seen = []

    def fake_summarize(source, day, **kwargs):
        seen.append(source)
        if source == "claude":
            raise schedule.summarize.EmptySourceError("当天没有对话")
        return type("R", (), {"path": tmp_path / "codex.md"})()

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(
        schedule.digest,
        "digest",
        lambda day, **kw: type("R", (), {"skipped": False, "wiki_path": tmp_path / "w.md"})(),
    )
    monkeypatch.setattr(
        schedule.wiki_compile,
        "compile_wiki",
        lambda day, **kw: type("R", (), {"skipped": True, "pages": []})(),
    )
    lines = []
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"))
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 16), emit=lines.append)

    assert seen == ["claude", "codex"]
    assert result.sources == {"claude": "empty", "codex": "ok"}
    assert result.digest_status == "ok"
    assert result.compile_status == "skipped"
    assert result.errors == []
    assert result.exit_code == 0
    assert any("跳过" in line for line in lines)


def test_run_scheduled_all_empty_skips_digest(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)
    digest_called = []

    def fake_summarize(source, day, **kwargs):
        raise schedule.summarize.EmptySourceError("空")

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(
        schedule.digest, "digest", lambda *a, **k: digest_called.append(True)
    )
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 16), emit=lambda _: None)

    assert result.sources == {"claude": "empty"}
    assert result.digest_status == "skipped"
    assert result.compile_status == "skipped"
    assert result.exit_code == 0
    assert digest_called == []


def test_run_scheduled_source_failure_continues_and_marks_exit(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)

    def fake_summarize(source, day, **kwargs):
        if source == "claude":
            raise schedule.summarize.SummarizeError("模型挂了")
        return type("R", (), {"path": tmp_path / "codex.md"})()

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(
        schedule.digest,
        "digest",
        lambda day, **kw: type("R", (), {"skipped": False, "wiki_path": tmp_path / "w.md"})(),
    )
    monkeypatch.setattr(
        schedule.wiki_compile,
        "compile_wiki",
        lambda day, **kw: type("R", (), {"skipped": False, "pages": []})(),
    )
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"))
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 16), emit=lambda _: None)

    assert result.sources == {"claude": "failed", "codex": "ok"}
    assert result.errors == ["claude: 模型挂了"]
    assert result.digest_status == "ok"
    assert result.compile_status == "empty"
    assert result.exit_code == 1


def test_run_scheduled_all_failed_exits_without_digest(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)
    calls = []

    def fake_summarize(source, day, **kwargs):
        raise schedule.summarize.SummarizeError("失败")

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(schedule.digest, "digest", lambda *a, **k: calls.append("digest"))
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 16), emit=lambda _: None)

    assert result.sources == {"claude": "failed"}
    assert result.exit_code == 1
    assert result.digest_status == "skipped"
    assert calls == []


def test_run_scheduled_pipeline_disabled_only_summarizes(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)
    monkeypatch.setattr(
        schedule.summarize,
        "summarize",
        lambda source, day, **kw: type("R", (), {"path": tmp_path / "a.md"})(),
    )
    monkeypatch.setattr(
        schedule.digest, "digest", lambda *a, **k: pytest.fail("不该汇总")
    )
    monkeypatch.setattr(
        schedule.wiki_compile, "compile_wiki", lambda *a, **k: pytest.fail("不该编译")
    )
    cfg = schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 16), emit=lambda _: None)
    assert result.sources == {"claude": "ok"}
    assert result.digest_status == "skipped"
    assert result.compile_status == "skipped"
    assert result.exit_code == 0


def test_run_scheduled_digest_failure_skips_compile(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)
    monkeypatch.setattr(
        schedule.summarize,
        "summarize",
        lambda source, day, **kw: type("R", (), {"path": tmp_path / "a.md"})(),
    )

    def boom(day, **kw):
        raise schedule.digest.DigestError("模型不可用")

    monkeypatch.setattr(schedule.digest, "digest", boom)
    monkeypatch.setattr(
        schedule.wiki_compile, "compile_wiki", lambda *a, **k: pytest.fail("不该编译")
    )
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 16), emit=lambda _: None)

    assert result.digest_status == "failed"
    assert result.compile_status == "skipped"
    assert result.errors == ["digest: 模型不可用"]
    assert result.exit_code == 1


def test_run_scheduled_digest_skipped_still_compiles(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)
    monkeypatch.setattr(
        schedule.summarize,
        "summarize",
        lambda source, day, **kw: type("R", (), {"path": tmp_path / "a.md"})(),
    )
    monkeypatch.setattr(
        schedule.digest,
        "digest",
        lambda day, **kw: type("R", (), {"skipped": True, "wiki_path": tmp_path / "w.md"})(),
    )
    monkeypatch.setattr(
        schedule.wiki_compile,
        "compile_wiki",
        lambda day, **kw: type("R", (), {"skipped": False, "pages": [tmp_path / "p"]})(),
    )
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 16), emit=lambda _: None)
    assert result.digest_status == "skipped"
    assert result.compile_status == "ok"
    assert result.exit_code == 0


def test_run_scheduled_compile_failure_sets_exit(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)
    monkeypatch.setattr(
        schedule.summarize,
        "summarize",
        lambda source, day, **kw: type("R", (), {"path": tmp_path / "a.md"})(),
    )
    monkeypatch.setattr(
        schedule.digest,
        "digest",
        lambda day, **kw: type("R", (), {"skipped": False, "wiki_path": tmp_path / "w.md"})(),
    )

    def boom(day, **kw):
        raise schedule.wiki_compile.CompileError("没素材")

    monkeypatch.setattr(schedule.wiki_compile, "compile_wiki", boom)
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 16), emit=lambda _: None)
    assert result.compile_status == "failed"
    assert result.errors == ["compile: 没素材"]
    assert result.exit_code == 1


def test_run_scheduled_existing_notes_when_all_empty(tmp_path, monkeypatch):
    _patch_vault(tmp_path, monkeypatch)
    (tmp_path / "Day" / "claude.md").write_text("已有", encoding="utf-8")
    calls = []

    def fake_summarize(source, day, **kwargs):
        raise schedule.summarize.EmptySourceError("今天没说过话")

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(
        schedule.digest,
        "digest",
        lambda day, **kw: calls.append("digest")
        or type("R", (), {"skipped": False, "wiki_path": tmp_path / "w.md"})(),
    )
    monkeypatch.setattr(
        schedule.wiki_compile,
        "compile_wiki",
        lambda day, **kw: type("R", (), {"skipped": False, "pages": []})(),
    )
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 16), emit=lambda _: None)
    assert calls == ["digest"]
    assert result.compile_status == "empty"
    assert result.exit_code == 0


def test_trim_log_keeps_tail_when_too_large(tmp_path):
    path = tmp_path / "s.log"
    path.write_bytes(b"a" * 1000)
    schedule.trim_log(path, max_bytes=100)
    data = path.read_bytes()
    assert len(data) <= 50
    assert b"a" in data

    small = tmp_path / "small.log"
    small.write_bytes(b"hello\n")
    schedule.trim_log(small, max_bytes=100)
    assert small.read_bytes() == b"hello\n"
    schedule.trim_log(tmp_path / "missing.log", max_bytes=1)


# ---------------------------------------------------------------- 状态汇总


def test_format_schedule_lines():
    cfg = schedule.Schedule(
        time="23:30",
        target=schedule.TARGET_YESTERDAY,
        sources=("claude", "codex"),
        model="m",
    )
    lines = schedule.format_schedule(cfg)
    assert any("23:30" in line for line in lines)
    assert any("前一天" in line for line in lines)
    assert any("claude、codex" in line for line in lines)
    assert any("总结 → 汇总 → 编译" in line for line in lines)

    only = schedule.format_schedule(schedule.Schedule(time="23:30", sources=("claude",), pipeline=False))
    assert any("仅总结" in line for line in only)


def test_status_payload_unconfigured(sched_env, monkeypatch):
    monkeypatch.setattr(schedule, "is_installed", lambda: False)
    payload = schedule.status_payload()
    assert payload["configured"] is False
    assert payload["enabled"] is False
    assert payload["platform"] in ("launchd", "cron")
    assert payload["config_path"].endswith("schedule.json")
    assert payload["timezone"] == "Asia/Shanghai"


def test_status_payload_configured(sched_env, monkeypatch):
    cfg = schedule.Schedule(
        time="08:00",
        target=schedule.TARGET_YESTERDAY,
        sources=("claude", "codex"),
        model="m",
    )
    schedule.save_schedule(cfg)
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    now = datetime(2026, 12, 16, 7, 0, tzinfo=TZ)
    payload = schedule.status_payload(now=now)
    assert payload["configured"] is True
    assert payload["enabled"] is True
    assert payload["installed"] is True
    assert payload["time"] == "08:00"
    assert payload["target"] == "yesterday"
    assert payload["sources"] == ["claude", "codex"]
    assert payload["model"] == "m"
    assert payload["next_run"] == "2026-12-16T08:00+08:00"
    assert payload["next_target"] == "2026-12-15"


def test_status_payload_reports_invalid_config(sched_env):
    path = schedule.schedule_config_path()
    path.parent.mkdir(parents=True)
    path.write_text("{oops", encoding="utf-8")
    payload = schedule.status_payload()
    assert payload["configured"] is False
    assert "error" in payload


# ---------------------------------------------------------------- CLI


def _parse(argv):
    from chatsift.cli import build_parser

    return build_parser().parse_args(argv)


def test_schedule_parser_dispatch_and_json_flag():
    args = _parse(["schedule"])
    assert args.func.__name__ == "cmd_schedule_show"
    assert args.json is False

    assert _parse(["schedule", "--json"]).json is True
    assert _parse(["schedule", "show", "--json"]).json is True
    assert _parse(["schedule", "--json", "show"]).json is True
    assert _parse(["schedule", "show"]).json is False

    assert _parse(["schedule", "set", "--time", "23:30"]).func.__name__ == "cmd_schedule_set"
    assert _parse(["schedule", "enable"]).func.__name__ == "cmd_schedule_enable"
    assert _parse(["schedule", "disable"]).func.__name__ == "cmd_schedule_disable"
    assert _parse(["schedule", "remove"]).func.__name__ == "cmd_schedule_remove"
    run = _parse(["schedule", "run", "--date", "2026-12-15", "--dry-run"])
    assert run.func.__name__ == "cmd_schedule_run"
    assert run.date == "2026-12-15"
    assert run.dry_run is True


def test_cli_schedule_show_unconfigured(sched_env, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "is_installed", lambda: False)
    args = _parse(["schedule", "show"])
    args.func(args)
    out = capsys.readouterr().out
    assert "还没有配置定时任务" in out
    assert "sift schedule set --time" in out
    assert "--target yesterday" in out


def test_cli_schedule_show_json(sched_env, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "is_installed", lambda: False)
    args = _parse(["schedule", "show", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["configured"] is False
    assert payload["platform"] in ("launchd", "cron")


def test_cli_schedule_show_enabled_but_not_installed(sched_env, monkeypatch, capsys):
    schedule.save_schedule(
        schedule.Schedule(time="23:30", target=schedule.TARGET_YESTERDAY, sources=("claude",))
    )
    monkeypatch.setattr(schedule, "is_installed", lambda: False)
    args = _parse(["schedule", "show"])
    args.func(args)
    out = capsys.readouterr().out
    assert "系统调度还没安装" in out
    assert "sift schedule enable" in out
    assert "启用后生效" in out


def test_cli_schedule_set_dry_run(sched_env, capsys):
    args = _parse(
        [
            "schedule",
            "set",
            "--time",
            "8:05",
            "--target",
            "yesterday",
            "--sources",
            "codex,claude",
            "--model",
            "m",
            "--dry-run",
        ]
    )
    args.func(args)
    out = capsys.readouterr().out
    assert "dry-run" in out
    assert "每天 08:05" in out
    assert "前一天" in out
    assert "claude、codex" in out
    assert not schedule.schedule_config_path().exists()


def test_cli_schedule_set_invalid_values(sched_env, capsys):
    for argv in (
        ["schedule", "set", "--time", "25:00"],
        ["schedule", "set", "--time", "23:30", "--sources", "nope"],
    ):
        args = _parse(argv)
        with pytest.raises(SystemExit, match="时间|不认识"):
            args.func(args)


def test_cli_schedule_set_enable_disable_remove(sched_env, monkeypatch, capsys):
    calls = []

    def fake_install(cfg, *, dry_run=False, runner=None):
        calls.append(("install", cfg))
        return schedule.InstallResult("launchd", "/tmp/x.plist", True)

    def fake_uninstall(*, dry_run=False, runner=None):
        calls.append(("uninstall",))
        return True

    monkeypatch.setattr(schedule, "install", fake_install)
    monkeypatch.setattr(schedule, "uninstall", fake_uninstall)
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(
        schedule, "next_run", lambda cfg, now=None: datetime(2026, 12, 16, 8, 5, tzinfo=TZ)
    )

    args = _parse(
        ["schedule", "set", "--time", "8:05", "--target", "yesterday", "--sources", "codex"]
    )
    args.func(args)
    out = capsys.readouterr().out
    assert "已保存" in out
    assert "launchd 已更新" in out
    assert "下次执行：2026-12-16 08:05 → 总结 2026-12-15" in out
    cfg = schedule.load_schedule()
    assert cfg.enabled is True
    assert cfg.target == "yesterday"
    assert calls[-1] == ("install", cfg)

    args = _parse(["schedule", "disable"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已停用定时任务" in out
    assert schedule.load_schedule().enabled is False
    assert calls[-1] == ("uninstall",)

    args = _parse(["schedule", "enable"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已启用定时任务" in out
    assert schedule.load_schedule().enabled is True

    args = _parse(["schedule", "remove"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已移除定时任务" in out
    assert schedule.load_schedule() is None


def test_cli_schedule_enable_without_config_exits(sched_env):
    args = _parse(["schedule", "enable"])
    with pytest.raises(SystemExit, match="还没有配置"):
        args.func(args)


def test_cli_schedule_disable_without_config_exits(sched_env):
    args = _parse(["schedule", "disable"])
    with pytest.raises(SystemExit, match="还没有配置"):
        args.func(args)


def test_cli_schedule_remove_when_nothing(sched_env, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "uninstall", lambda **kw: False)
    args = _parse(["schedule", "remove"])
    args.func(args)
    assert "没有可移除" in capsys.readouterr().out


def test_cli_schedule_set_preserves_existing_fields(sched_env, monkeypatch, capsys):
    schedule.save_schedule(
        schedule.Schedule(
            time="23:30",
            target=schedule.TARGET_YESTERDAY,
            sources=("claude", "codex"),
            model="m",
            pipeline=False,
        )
    )
    monkeypatch.setattr(
        schedule,
        "install",
        lambda cfg, **kw: schedule.InstallResult("launchd", "/tmp/x.plist", True),
    )
    args = _parse(["schedule", "set", "--time", "23:30"])
    args.func(args)
    capsys.readouterr()
    cfg = schedule.load_schedule()
    assert cfg.target == "yesterday"
    assert cfg.sources == ("claude", "codex")
    assert cfg.model == "m"
    # --only-summary 没给时回到完整流水线
    assert cfg.pipeline is True


def test_cli_schedule_run_dry_run(sched_env, monkeypatch, capsys):
    schedule.save_schedule(
        schedule.Schedule(
            time="23:30",
            target=schedule.TARGET_YESTERDAY,
            sources=("claude", "codex"),
        )
    )
    monkeypatch.setattr(
        schedule,
        "resolve_target",
        lambda target, now=None: date(2026, 12, 15),
    )
    args = _parse(["schedule", "run", "--now", "--dry-run"])
    args.func(args)
    out = capsys.readouterr().out
    assert "sift summarize --source claude --date 2026-12-15" in out
    assert "sift digest --date 2026-12-15" in out
    assert "sift compile --date 2026-12-15" in out


def test_cli_schedule_run_missing_config_exits(sched_env):
    args = _parse(["schedule", "run"])
    with pytest.raises(SystemExit, match="还没有配置"):
        args.func(args)


def test_cli_schedule_run_propagates_failure_exit_code(sched_env, monkeypatch):
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    monkeypatch.setattr(
        schedule,
        "run_scheduled",
        lambda cfg, **kw: schedule.RunResult(
            day=date(2026, 12, 16), target="today", exit_code=1
        ),
    )
    args = _parse(["schedule", "run", "--now"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1


def test_cli_schedule_run_converts_date_override(sched_env, monkeypatch):
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    seen = {}

    def fake_run(cfg, *, day=None, dry_run=False, emit=None, **kwargs):
        seen["day"] = day
        seen["dry_run"] = dry_run
        seen["trigger"] = kwargs.get("trigger")
        return schedule.RunResult(day=day, target=cfg.target)

    monkeypatch.setattr(schedule, "run_scheduled", fake_run)
    args = _parse(["schedule", "run", "--date", "2026-12-01", "--dry-run"])
    args.func(args)
    assert seen == {
        "day": date(2026, 12, 1),
        "dry_run": True,
        "trigger": schedule.TRIGGER_MANUAL,
    }


# ---------------------------------------------------------------- 补跑与重试


def _seed_state(cfg, *, anchor, targets=None, fingerprint=None):
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(anchor)
    state["fingerprint"] = fingerprint if fingerprint is not None else schedule.schedule_fingerprint(cfg)
    state["targets"] = targets or {}
    schedule.save_state(state)
    return state


def _fake_ok(calls, *, fail_days=None):
    fail_days = fail_days or set()

    def fake(
        cfg_arg,
        *,
        day=None,
        now=None,
        dry_run=False,
        emit=None,
        trigger="",
        slot_at=None,
        reuse_sources=None,
    ):
        calls.append(
            {
                "day": day,
                "trigger": trigger,
                "slot_at": slot_at,
                "now": now,
                "reuse_sources": set(reuse_sources or ()),
            }
        )
        if day in fail_days:
            return schedule.RunResult(
                day=day, target=cfg_arg.target, errors=["claude: 超时"], exit_code=1
            )
        return schedule.RunResult(day=day, target=cfg_arg.target, exit_code=0)

    return fake


def test_plan_due_cross_midnight_today_target_uses_original_slot(sched_env):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(datetime(2026, 12, 18, 0, 0, tzinfo=TZ))
    state["fingerprint"] = schedule.schedule_fingerprint(cfg)
    now = datetime(2026, 12, 20, 8, 0, tzinfo=TZ)
    due = schedule.plan_due(cfg, state, now)
    assert len(due) == 2
    assert [(item.slot_at, item.day, item.trigger) for item in due] == [
        (datetime(2026, 12, 18, 23, 30, tzinfo=TZ), date(2026, 12, 18), schedule.TRIGGER_CATCHUP),
        (datetime(2026, 12, 19, 23, 30, tzinfo=TZ), date(2026, 12, 19), schedule.TRIGGER_CATCHUP),
    ]


def test_plan_due_yesterday_target_after_midnight(sched_env):
    cfg = schedule.Schedule(time="00:30", target=schedule.TARGET_YESTERDAY, sources=("claude",))
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(datetime(2026, 12, 19, 20, 0, tzinfo=TZ))
    state["fingerprint"] = schedule.schedule_fingerprint(cfg)
    now = datetime(2026, 12, 20, 8, 0, tzinfo=TZ)
    due = schedule.plan_due(cfg, state, now)
    assert len(due) == 1
    assert due[0].slot_at == datetime(2026, 12, 20, 0, 30, tzinfo=TZ)
    assert due[0].day == date(2026, 12, 19)
    assert due[0].trigger == schedule.TRIGGER_CATCHUP


def test_run_tick_catches_up_coalesced_days_once_and_records(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    _seed_state(cfg, anchor=datetime(2026, 12, 17, 12, 0, tzinfo=TZ))
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    now = datetime(2026, 12, 20, 8, 0, tzinfo=TZ)

    tick = schedule.run_tick(cfg, now=now, emit=lambda _: None)
    assert tick.exit_code == 0
    assert [c["day"] for c in calls] == [
        date(2026, 12, 17),
        date(2026, 12, 18),
        date(2026, 12, 19),
    ]
    assert [c["trigger"] for c in calls] == [schedule.TRIGGER_CATCHUP] * 3
    state = schedule.load_state()
    for key in ("2026-12-17", "2026-12-18", "2026-12-19"):
        record = state["targets"][key]
        assert record["state"] == "ok"
        assert record["auto_attempts"] == 1
        assert record["attempts_total"] == 1
        assert record["history"][0]["trigger"] == schedule.TRIGGER_CATCHUP
        assert record["history"][0]["finished_at"] is not None
    assert state["last_success"]["target"] == "2026-12-19"
    assert state["last_catchup"]["target"] == "2026-12-19"

    # 同一时刻再触发：不重复执行
    calls.clear()
    again = schedule.run_tick(cfg, now=now, emit=lambda _: None)
    assert again.due == []
    assert calls == []


def test_plan_due_marks_outside_window_as_missed_window(sched_env):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(datetime(2026, 12, 1, 0, 0, tzinfo=TZ))
    state["fingerprint"] = schedule.schedule_fingerprint(cfg)
    now = datetime(2026, 12, 20, 8, 0, tzinfo=TZ)
    due = schedule.plan_due(cfg, state, now)
    assert [item.day for item in due] == [date(2026, 12, 17), date(2026, 12, 18), date(2026, 12, 19)]
    missed = state["targets"]["2026-12-15"]
    assert missed["state"] == "missed_window"
    assert "补跑窗口" in missed["last_error"]
    assert missed["history"] == []
    schedule.save_state(state)
    views = schedule.history_records(now=now, state_path=schedule.schedule_state_path())
    # 存在窗口外记录，可一键重跑
    view = next(item for item in views if item["target"] == "2026-12-15")
    assert view["retryable"] is True
    assert view["status"] == "missed_window"


def test_config_fingerprint_change_resets_anchor(sched_env, monkeypatch):
    old = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    _seed_state(old, anchor=datetime(2026, 12, 1, 0, 0, tzinfo=TZ))
    new = schedule.Schedule(time="08:00", target=schedule.TARGET_TODAY, sources=("claude",))
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    now = datetime(2026, 12, 20, 10, 0, tzinfo=TZ)
    tick = schedule.run_tick(new, now=now, emit=lambda _: None)
    assert tick.due == []
    assert calls == []
    state = schedule.load_state()
    assert state["anchor"] == schedule._iso(now)
    assert state["fingerprint"] == schedule.schedule_fingerprint(new)
    assert state["targets"] == {}


def test_failed_slot_auto_retries_at_most_twice(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 12, 0, tzinfo=TZ))
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls, fail_days={date(2026, 12, 19)}))

    first = schedule.run_tick(cfg, now=datetime(2026, 12, 19, 23, 40, tzinfo=TZ), emit=lambda _: None)
    assert first.exit_code == 1
    record = schedule.load_state()["targets"]["2026-12-19"]
    assert record["state"] == "failed"
    assert record["auto_attempts"] == 1
    assert record["last_error"] == "claude: 超时"
    assert record["history"][0]["trigger"] == schedule.TRIGGER_SCHEDULED

    view = schedule.history_records(now=datetime(2026, 12, 19, 23, 41, tzinfo=TZ))[0]
    assert view["status"] == "failed_retry_pending"
    assert view["retryable"] is True
    assert view["last_error"] == "claude: 超时"
    assert view["finished_at"] is not None

    second = schedule.run_tick(cfg, now=datetime(2026, 12, 20, 0, 5, tzinfo=TZ), emit=lambda _: None)
    assert second.exit_code == 1
    record = schedule.load_state()["targets"]["2026-12-19"]
    assert record["auto_attempts"] == 2
    assert len(record["history"]) == 2
    assert record["history"][1]["trigger"] == schedule.TRIGGER_RETRY
    view = schedule.history_records(now=datetime(2026, 12, 20, 0, 6, tzinfo=TZ))[0]
    assert view["status"] == "failed_retry_exhausted"
    assert view["retryable"] is True
    assert view["attempts"] == 2

    calls.clear()
    third = schedule.run_tick(cfg, now=datetime(2026, 12, 20, 0, 20, tzinfo=TZ), emit=lambda _: None)
    assert third.due == []
    assert calls == []


def test_window_expired_failed_record_marks_retryable(sched_env):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    record = schedule._new_record(datetime(2026, 12, 10, 23, 30, tzinfo=TZ), date(2026, 12, 10))
    record.update(
        {
            "state": "failed",
            "auto_attempts": 2,
            "attempts_total": 2,
            "last_error": "digest: 模型不可用",
            "updated_at": schedule._iso(datetime(2026, 12, 11, 0, 0, tzinfo=TZ)),
        }
    )
    record["history"] = [
        {
            "started_at": schedule._iso(datetime(2026, 12, 11, 0, 0, tzinfo=TZ)),
            "finished_at": schedule._iso(datetime(2026, 12, 11, 0, 2, tzinfo=TZ)),
            "trigger": schedule.TRIGGER_RETRY,
            "exit_code": 1,
            "errors": ["digest: 模型不可用"],
        }
    ]
    _seed_state(cfg, anchor=datetime(2026, 12, 1, 0, 0, tzinfo=TZ), targets={"2026-12-10": record})
    now = datetime(2026, 12, 20, 8, 0, tzinfo=TZ)
    state = schedule.load_state()
    due = schedule.plan_due(cfg, state, now)
    assert all(item.day != date(2026, 12, 10) for item in due)
    view = next(item for item in schedule.history_records(now=now) if item["target"] == "2026-12-10")
    assert view["status"] == "failed_window_expired"
    assert view["retryable"] is True
    assert view["delay_seconds"] == int((datetime(2026, 12, 11, 0, 0, tzinfo=TZ) - datetime(2026, 12, 10, 23, 30, tzinfo=TZ)).total_seconds())


def test_stale_running_record_is_marked_interrupted_and_retried(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    record = schedule._new_record(datetime(2026, 12, 19, 23, 30, tzinfo=TZ), date(2026, 12, 19))
    record.update(
        {
            "state": "running",
            "auto_attempts": 1,
            "attempts_total": 1,
            "updated_at": schedule._iso(datetime(2026, 12, 19, 23, 30, tzinfo=TZ)),
        }
    )
    record["history"] = [
        {
            "started_at": schedule._iso(datetime(2026, 12, 19, 23, 30, tzinfo=TZ)),
            "finished_at": None,
            "trigger": schedule.TRIGGER_SCHEDULED,
            "exit_code": None,
            "errors": [],
        }
    ]
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 0, 0, tzinfo=TZ), targets={"2026-12-19": record})
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    tick = schedule.run_tick(cfg, now=datetime(2026, 12, 20, 0, 10, tzinfo=TZ), emit=lambda _: None)
    assert tick.exit_code == 0
    assert [c["trigger"] for c in calls] == [schedule.TRIGGER_RETRY]
    saved = schedule.load_state()["targets"]["2026-12-19"]
    assert saved["state"] == "ok"
    assert saved["auto_attempts"] == 2
    assert "中断" in saved["history"][0]["errors"] if saved["history"][0]["errors"] else True


def test_legacy_bootstrap_marks_existing_notes_preexisting(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    old_stamp = datetime(2026, 12, 17, 10, 0, tzinfo=TZ).timestamp()
    import os

    os.utime(schedule.schedule_config_path(), (old_stamp, old_stamp))
    for day in ("2026-12-17", "2026-12-18"):
        folder = sched_env / f"Day-{day}"
        folder.mkdir()
        (folder / "claude.md").write_text("已有总结", encoding="utf-8")
    folder19 = sched_env / "Day-2026-12-19"
    folder19.mkdir()

    def fake_day_dir(day):
        return sched_env / f"Day-{day.isoformat()}"

    monkeypatch.setattr(schedule, "day_dir", fake_day_dir)
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    now = datetime(2026, 12, 20, 8, 0, tzinfo=TZ)
    schedule.run_tick(cfg, now=now, emit=lambda _: None)
    assert [c["day"] for c in calls] == [date(2026, 12, 19)]
    state = schedule.load_state()
    assert state["targets"]["2026-12-17"]["state"] == "preexisting"
    assert state["targets"]["2026-12-18"]["state"] == "preexisting"
    assert state["targets"]["2026-12-19"]["state"] == "ok"


def test_retry_target_bypasses_window_and_records_manual(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    missed = schedule._new_record(datetime(2026, 12, 1, 23, 30, tzinfo=TZ), date(2026, 12, 1))
    missed.update({"state": "missed_window", "last_error": "超出补跑窗口"})
    _seed_state(cfg, anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ), targets={"2026-12-01": missed})
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    lines = []
    now = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)
    result = schedule.retry_target(cfg, date(2026, 12, 1), now=now, emit=lines.append)
    assert result.exit_code == 0
    record = schedule.load_state()["targets"]["2026-12-01"]
    assert record["state"] == "ok"
    assert record["auto_attempts"] == 0
    assert record["attempts_total"] == 1
    assert record["history"][0]["trigger"] == schedule.TRIGGER_MANUAL
    assert record["history"][0]["started_at"] == schedule._iso(now)
    view = next(item for item in schedule.history_records(now=now) if item["target"] == "2026-12-01")
    assert view["status"] == "ok"
    assert view["retryable"] is False


def test_retry_target_after_exhaustion_can_repeat_after_failure(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    record = schedule._new_record(datetime(2026, 12, 1, 23, 30, tzinfo=TZ), date(2026, 12, 1))
    record.update({"state": "failed", "auto_attempts": 2, "last_error": "旧错误"})
    _seed_state(cfg, anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ), targets={"2026-12-01": record})
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls, fail_days={date(2026, 12, 1)}))
    now = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)
    failed = schedule.retry_target(cfg, date(2026, 12, 1), now=now, emit=lambda _: None)
    assert failed.exit_code == 1
    saved = schedule.load_state()["targets"]["2026-12-01"]
    assert saved["state"] == "failed"
    assert saved["last_error"] == "claude: 超时"
    assert saved["auto_attempts"] == 2
    assert saved["attempts_total"] == 1
    view = schedule.history_records(now=now)[0]
    assert view["retryable"] is True
    assert view["status"] == "failed_window_expired"
    # 失败后仍可再次一键重跑，成功后变为 ok
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    ok_result = schedule.retry_target(cfg, date(2026, 12, 1), now=now, emit=lambda _: None)
    assert ok_result.exit_code == 0
    saved = schedule.load_state()["targets"]["2026-12-01"]
    assert saved["state"] == "ok"
    assert saved["attempts_total"] == 2


def test_lock_prevents_concurrent_tick_and_retry(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 0, 0, tzinfo=TZ))
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    now = datetime(2026, 12, 19, 23, 35, tzinfo=TZ)
    with schedule.schedule_lock() as acquired:
        assert acquired is True
        tick = schedule.run_tick(cfg, now=now, emit=lambda _: None)
        assert tick.busy is True
        assert tick.due == []
        with pytest.raises(schedule.ScheduleError, match="正在运行"):
            schedule.retry_target(cfg, date(2026, 12, 19), now=now, emit=lambda _: None)
    assert calls == []
    # 释放锁后可以正常补跑
    tick = schedule.run_tick(cfg, now=now, emit=lambda _: None)
    assert tick.exit_code == 0
    assert [c["day"] for c in calls] == [date(2026, 12, 19)]


def test_retention_prunes_old_records(sched_env):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    old = schedule._new_record(datetime(2026, 10, 1, 23, 30, tzinfo=TZ), date(2026, 10, 1))
    old["state"] = "ok"
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(datetime(2026, 10, 1, 0, 0, tzinfo=TZ))
    state["fingerprint"] = schedule.schedule_fingerprint(cfg)
    state["targets"] = {"2026-10-01": old}
    now = datetime(2026, 12, 20, 8, 0, tzinfo=TZ)
    due = schedule.plan_due(cfg, state, now)
    assert "2026-10-01" not in state["targets"]
    assert due != []


def test_history_view_reports_reason_compensation_times_and_retryable(sched_env):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    record = schedule._new_record(datetime(2026, 12, 19, 23, 30, tzinfo=TZ), date(2026, 12, 19))
    record.update(
        {
            "state": "failed",
            "auto_attempts": 2,
            "attempts_total": 2,
            "last_error": "digest: 模型不可用",
            "updated_at": schedule._iso(datetime(2026, 12, 20, 8, 16, tzinfo=TZ)),
        }
    )
    record["history"] = [
        {
            "started_at": schedule._iso(datetime(2026, 12, 20, 8, 0, tzinfo=TZ)),
            "finished_at": schedule._iso(datetime(2026, 12, 20, 8, 4, tzinfo=TZ)),
            "trigger": schedule.TRIGGER_CATCHUP,
            "exit_code": 1,
            "errors": ["digest: 模型不可用"],
            "sources": {"claude": "ok"},
        },
        {
            "started_at": schedule._iso(datetime(2026, 12, 20, 8, 15, tzinfo=TZ)),
            "finished_at": schedule._iso(datetime(2026, 12, 20, 8, 16, tzinfo=TZ)),
            "trigger": schedule.TRIGGER_RETRY,
            "exit_code": 1,
            "errors": ["digest: 模型不可用"],
            "sources": {"claude": "ok"},
        },
    ]
    ok = schedule._new_record(datetime(2026, 12, 18, 23, 30, tzinfo=TZ), date(2026, 12, 18))
    ok.update({"state": "ok", "attempts_total": 1})
    ok["history"] = [
        {
            "started_at": schedule._iso(datetime(2026, 12, 18, 23, 30, 2, tzinfo=TZ)),
            "finished_at": schedule._iso(datetime(2026, 12, 18, 23, 32, tzinfo=TZ)),
            "trigger": schedule.TRIGGER_SCHEDULED,
            "exit_code": 0,
            "errors": [],
        }
    ]
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 17, 0, 0, tzinfo=TZ),
        targets={"2026-12-19": record, "2026-12-18": ok},
    )
    now = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)
    payload = schedule.history_payload(now=now)
    assert payload["total"] == 2
    assert [item["target"] for item in payload["records"]] == ["2026-12-19", "2026-12-18"]
    failed = payload["records"][0]
    assert failed["status"] == "failed_retry_exhausted"
    assert failed["status_label"] == "失败（自动重试已用尽）"
    assert failed["retryable"] is True
    assert failed["started_at"] == schedule._iso(datetime(2026, 12, 20, 8, 15, tzinfo=TZ))
    assert failed["finished_at"] == schedule._iso(datetime(2026, 12, 20, 8, 16, tzinfo=TZ))
    assert failed["last_error"] == "digest: 模型不可用"
    assert failed["attempts"] == 2
    assert len(failed["history"]) == 2
    assert failed["delay_seconds"] == 8 * 3600 + 45 * 60
    assert failed["history"][0]["started_at"] == schedule._iso(datetime(2026, 12, 20, 8, 0, tzinfo=TZ))
    assert payload["records"][1]["status"] == "ok"
    assert payload["records"][1]["retryable"] is False
    limited = schedule.history_payload(now=now, limit=1)
    assert len(limited["records"]) == 1
    assert limited["total"] == 2


def test_run_scheduled_catch_up_header_shows_original_time():
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_YESTERDAY, sources=("claude",))
    lines = []
    result = schedule.run_scheduled(
        cfg,
        day=date(2026, 12, 19),
        now=datetime(2026, 12, 20, 8, 0, tzinfo=TZ),
        dry_run=True,
        emit=lines.append,
        trigger=schedule.TRIGGER_CATCHUP,
        slot_at=datetime(2026, 12, 20, 0, 30, tzinfo=TZ),
    )
    assert result.day == date(2026, 12, 19)
    assert any("补跑：原定 2026-12-20 00:30" in line for line in lines)
    assert any("延迟 7 小时 30 分钟" in line for line in lines)


def test_cron_entries_include_heartbeat_and_plist_heartbeat_detection(tmp_path, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    lines = schedule.cron_entries(
        cfg,
        program_arguments=["/opt/sift", "schedule", "run"],
        log_path="/tmp/s.log",
        env_path="/usr/bin",
    )
    assert len(lines) == 2
    assert lines[0].startswith("30 23 * * * PATH=")
    assert lines[1].startswith(f"*/{schedule.HEARTBEAT_MINUTES} * * * * PATH=")
    assert all("/opt/sift schedule run" in line for line in lines)

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(schedule, "plist_path", lambda: tmp_path / "x.plist")
    assert schedule.heartbeat_installed() is False
    (tmp_path / "x.plist").write_bytes(
        plistlib.dumps({"StartInterval": schedule.HEARTBEAT_SECONDS})
    )
    assert schedule.heartbeat_installed() is True


def test_cli_schedule_history_human_and_json(sched_env, monkeypatch, capsys):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    record = schedule._new_record(datetime(2026, 12, 19, 23, 30, tzinfo=TZ), date(2026, 12, 19))
    record.update(
        {
            "state": "failed",
            "auto_attempts": 2,
            "attempts_total": 2,
            "last_error": "digest: 模型不可用",
        }
    )
    record["history"] = [
        {
            "started_at": schedule._iso(datetime(2026, 12, 20, 8, 0, tzinfo=TZ)),
            "finished_at": schedule._iso(datetime(2026, 12, 20, 8, 4, tzinfo=TZ)),
            "trigger": schedule.TRIGGER_RETRY,
            "exit_code": 1,
            "errors": ["digest: 模型不可用"],
        }
    ]
    _seed_state(cfg, anchor=datetime(2026, 12, 18, 0, 0, tzinfo=TZ), targets={"2026-12-19": record})

    args = _parse(["schedule", "history"])
    args.func(args)
    out = capsys.readouterr().out
    assert "2026-12-19" in out
    assert "失败" in out
    assert "原定 2026-12-19 23:30" in out
    assert "实际 2026-12-20 08:00:00" in out
    assert "失败（已超出补跑窗口）" in out or "失败（自动重试已用尽）" in out
    assert "digest: 模型不可用" in out
    assert "sift schedule retry 2026-12-19" in out

    args = _parse(["schedule", "history", "--json", "--limit", "5"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["total"] == 1
    assert payload["records"][0]["retryable"] is True
    assert payload["records"][0]["last_error"] == "digest: 模型不可用"
    assert payload["window_days"] == schedule.CATCH_UP_WINDOW_DAYS


def test_cli_schedule_retry_runs_and_records(sched_env, monkeypatch, capsys):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    missed = schedule._new_record(datetime(2026, 12, 1, 23, 30, tzinfo=TZ), date(2026, 12, 1))
    missed.update({"state": "missed_window", "last_error": "超出补跑窗口"})
    _seed_state(cfg, anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ), targets={"2026-12-01": missed})
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    args = _parse(["schedule", "retry", "2026-12-01"])
    args.func(args)
    assert calls and calls[0]["day"] == date(2026, 12, 1)
    assert calls[0]["trigger"] == schedule.TRIGGER_MANUAL
    saved = schedule.load_state()["targets"]["2026-12-01"]
    assert saved["state"] == "ok"
    assert saved["history"][-1]["trigger"] == schedule.TRIGGER_MANUAL


def test_cli_schedule_run_now_records_manual_run_without_touching_plan(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 0, 0, tzinfo=TZ))
    before = schedule.load_state()
    lock_path = schedule.schedule_lock_path()
    lock_path.unlink(missing_ok=True)
    calls = []

    def fake(cfg_arg, *, day=None, now=None, dry_run=False, emit=None, trigger="", slot_at=None):
        calls.append({"day": day, "trigger": trigger, "now": now})
        resolved = day or schedule.resolve_target(cfg_arg.target, now)
        return schedule.RunResult(
            day=resolved,
            target=cfg_arg.target,
            sources={"claude": "ok"},
            digest_status="ok",
            compile_status="ok",
            exit_code=0,
            trigger=trigger,
        )

    monkeypatch.setattr(schedule, "run_scheduled", fake)
    args = _parse(["schedule", "run", "--now"])
    args.func(args)
    assert len(calls) == 1
    assert calls[0]["trigger"] == schedule.TRIGGER_NOW
    after = schedule.load_state()
    assert after["targets"] == {} == before["targets"]
    for field in ("last_success", "last_catchup", "fingerprint", "anchor"):
        assert after[field] == before[field]
    assert len(after["manual_records"]) == 1
    record = after["manual_records"][0]
    assert record["id"].startswith("now-")
    assert record["target"] == schedule.resolve_target(cfg.target).isoformat()
    assert record["trigger"] == schedule.TRIGGER_NOW
    assert record["exit_code"] == 0
    assert record["sources"] == {"claude": "ok"}
    assert record["digest_status"] == "ok"
    assert record["compile_status"] == "ok"
    assert record["errors"] == []
    assert record["conflicts"] == []
    assert record["dry_run"] is False
    assert record["started_at"] and record["finished_at"]
    assert schedule.schedule_state_path().stat().st_mode & 0o777 == 0o600
    assert lock_path.exists()

    # dry-run 不取锁、不改写状态与摘要
    state_before = schedule.schedule_state_path().read_bytes()
    lock_path.unlink()
    summary_before = schedule.load_last_run()
    args = _parse(["schedule", "run", "--now", "--dry-run"])
    args.func(args)
    assert schedule.load_state()["manual_records"] == after["manual_records"]
    assert schedule.schedule_state_path().read_bytes() == state_before
    assert schedule.load_last_run() == summary_before
    assert not lock_path.exists()


def test_run_now_busy_when_lock_held_does_not_execute_or_write(
    sched_env, monkeypatch, capsys
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 0, 0, tzinfo=TZ))
    state_path = schedule.schedule_state_path()
    before_state = state_path.read_bytes()
    before_last_run = schedule.schedule_last_run_path()
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    now = datetime(2026, 12, 23, 12, 0, tzinfo=TZ)
    with schedule.schedule_lock() as acquired:
        assert acquired is True
        with pytest.raises(schedule.ScheduleBusyError, match="已有任务正在运行"):
            schedule.run_now(cfg, now=now, emit=lambda _: None)
        args = _parse(["schedule", "run", "--now"])
        with pytest.raises(SystemExit) as excinfo:
            args.func(args)
        assert excinfo.value.code == 5
        assert "已有任务正在运行，请稍后再试" in capsys.readouterr().err
    assert calls == []
    assert state_path.read_bytes() == before_state
    assert not before_last_run.exists()

    # 释放锁后可以正常执行并留下记录
    def fake(cfg_arg, *, day=None, now=None, dry_run=False, emit=None, trigger="", slot_at=None):
        calls.append({"trigger": trigger})
        return schedule.RunResult(
            day=day or schedule.resolve_target(cfg_arg.target, now),
            target=cfg_arg.target,
            exit_code=0,
            trigger=trigger,
        )

    monkeypatch.setattr(schedule, "run_scheduled", fake)
    args = _parse(["schedule", "run", "--now"])
    args.func(args)
    assert calls == [{"trigger": schedule.TRIGGER_NOW}]
    assert len(schedule.load_state()["manual_records"]) == 1


def test_run_now_converts_lock_error_to_schedule_error(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))

    def broken_lock(**kwargs):
        raise OSError("权限不足")

    monkeypatch.setattr(schedule, "schedule_lock", broken_lock)
    with pytest.raises(schedule.ScheduleError, match="无法获取执行锁"):
        schedule.run_now(cfg, now=datetime(2026, 12, 23, 12, 0, tzinfo=TZ), emit=lambda _: None)


def test_run_now_records_failure_and_exception_without_touching_plan(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 0, 0, tzinfo=TZ))
    before = schedule.load_state()
    now = datetime(2026, 12, 20, 23, 35, tzinfo=TZ)
    calls = []

    def failing(cfg_arg, *, day=None, now=None, dry_run=False, emit=None, trigger="", slot_at=None):
        calls.append(trigger)
        return schedule.RunResult(
            day=day or schedule.resolve_target(cfg_arg.target, now),
            target=cfg_arg.target,
            sources={"claude": "failed"},
            digest_status="failed",
            compile_status="skipped",
            errors=["claude: 模型不可用"],
            conflicts=["compile: concepts/a.md（已修改）"],
            exit_code=1,
            trigger=trigger,
        )

    monkeypatch.setattr(schedule, "run_scheduled", failing)
    result = schedule.run_now(cfg, now=now, emit=lambda _: None)
    assert result.exit_code == 1
    state = schedule.load_state()
    assert len(state["manual_records"]) == 1
    failed = state["manual_records"][0]
    assert failed["target"] == "2026-12-20"
    assert failed["exit_code"] == 1
    assert failed["sources"] == {"claude": "failed"}
    assert failed["digest_status"] == "failed"
    assert failed["compile_status"] == "skipped"
    assert failed["errors"] == ["claude: 模型不可用"]
    assert failed["conflicts"] == ["compile: concepts/a.md（已修改）"]
    for field in ("targets", "last_success", "last_catchup", "fingerprint", "anchor"):
        assert state[field] == before[field]

    def raising(cfg_arg, *, day=None, now=None, dry_run=False, emit=None, trigger="", slot_at=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(schedule, "run_scheduled", raising)
    with pytest.raises(RuntimeError, match="boom"):
        schedule.run_now(cfg, now=now, emit=lambda _: None)
    state = schedule.load_state()
    assert len(state["manual_records"]) == 2
    latest = schedule.manual_records()[0]
    assert latest["exit_code"] == 1
    assert latest["target"] == "2026-12-20"
    assert any("RuntimeError: boom" in item for item in latest["errors"])
    assert state["targets"] == before["targets"]

    # 手动记录不会让 plan_due 把对应日期当作已执行
    _monkey_cfg = schedule.Schedule(
        time="23:30", target=schedule.TARGET_TODAY, sources=("claude",)
    )
    control = schedule._empty_state()
    control["anchor"] = before["anchor"]
    control["fingerprint"] = before["fingerprint"]
    with_records = schedule.load_state()
    due_control = schedule.plan_due(_monkey_cfg, control, datetime(2026, 12, 20, 23, 40, tzinfo=TZ))
    due_manual = schedule.plan_due(
        _monkey_cfg, with_records, datetime(2026, 12, 20, 23, 40, tzinfo=TZ)
    )
    assert [(d.slot_at, d.day, d.trigger) for d in due_manual] == [
        (d.slot_at, d.day, d.trigger) for d in due_control
    ]
    assert any(d.day == date(2026, 12, 20) for d in due_manual)


def test_run_now_generates_unique_ids_for_same_second(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    now = datetime(2026, 12, 20, 8, 0, tzinfo=TZ)

    def fake(cfg_arg, *, day=None, now=None, dry_run=False, emit=None, trigger="", slot_at=None):
        return schedule.RunResult(
            day=day or schedule.resolve_target(cfg_arg.target, now),
            target=cfg_arg.target,
            exit_code=0,
            trigger=trigger,
        )

    monkeypatch.setattr(schedule, "run_scheduled", fake)
    schedule.run_now(cfg, now=now, emit=lambda _: None)
    schedule.run_now(cfg, now=now, emit=lambda _: None)
    records = schedule.manual_records()
    assert len(records) == 2
    assert len({rec["id"] for rec in records}) == 2
    assert records[0]["id"].endswith("-2")


def test_manual_records_retention_dedup_and_compat(sched_env):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    target_record = schedule._new_record(
        datetime(2026, 12, 19, 23, 30, tzinfo=TZ), date(2026, 12, 19)
    )
    target_record["state"] = "ok"
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(datetime(2026, 12, 1, 0, 0, tzinfo=TZ))
    state["fingerprint"] = schedule.schedule_fingerprint(cfg)
    state["targets"] = {"2026-12-19": target_record}
    old = schedule.build_manual_record(
        schedule.RunResult(
            day=date(2026, 11, 1),
            target=schedule.TARGET_TODAY,
            exit_code=0,
            trigger=schedule.TRIGGER_NOW,
        ),
        started_at=datetime(2026, 11, 1, 8, 0, tzinfo=TZ),
        finished_at=datetime(2026, 11, 1, 8, 1, tzinfo=TZ),
        record_id="old",
    )
    recent = schedule.build_manual_record(
        schedule.RunResult(
            day=date(2026, 12, 20),
            target=schedule.TARGET_TODAY,
            exit_code=1,
            trigger=schedule.TRIGGER_NOW,
        ),
        started_at=datetime(2026, 12, 20, 8, 0, tzinfo=TZ),
        finished_at=datetime(2026, 12, 20, 8, 1, tzinfo=TZ),
        record_id="same",
    )
    newer_dup = dict(recent, id="same", exit_code=1, errors=["新错误"])
    records = [old, recent]
    for index in range(60):
        day = 1 + (index % 19)
        moment = datetime(2026, 12, day, 9, index // 60, index % 60, tzinfo=TZ)
        records.append(
            schedule.build_manual_record(
                schedule.RunResult(
                    day=date(2026, 12, day),
                    target=schedule.TARGET_TODAY,
                    exit_code=0,
                    trigger=schedule.TRIGGER_NOW,
                ),
                started_at=moment,
                finished_at=moment,
                record_id=f"rec-{index}",
            )
        )
    records.append(newer_dup)
    state["manual_records"] = records
    schedule.save_state(state, now=datetime(2026, 12, 20, 10, 0, tzinfo=TZ))
    loaded = schedule.load_state()
    assert len(loaded["manual_records"]) == schedule.MANUAL_RECORDS_MAX == 50
    assert all(rec["id"] != "old" for rec in loaded["manual_records"])
    assert [rec["id"] for rec in loaded["manual_records"]].count("same") == 1
    assert next(rec for rec in loaded["manual_records"] if rec["id"] == "same")["errors"] == [
        "新错误"
    ]
    assert loaded["targets"]["2026-12-19"]["state"] == "ok"

    # 旧版 state（无 manual_records）读取为空列表，targets 保留
    legacy_path = schedule.schedule_state_path()
    legacy = {
        "version": 0,
        "fingerprint": state["fingerprint"],
        "anchor": state["anchor"],
        "targets": {"2026-12-19": target_record},
    }
    legacy_path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    old_state = schedule.load_state()
    assert old_state["manual_records"] == []
    assert old_state["targets"]["2026-12-19"]["state"] == "ok"
    assert schedule.history_payload()["manual_records"] == []

    # 坏条目跳过，不丢整批
    legacy["manual_records"] = [
        "bad",
        {"id": "", "target": "2026-12-20", "exit_code": 1, "errors": ["坏了"]},
        {"unknown": 1},
    ]
    legacy_path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    loaded = schedule.load_state()
    assert len(loaded["manual_records"]) == 1
    assert loaded["manual_records"][0]["id"].startswith("legacy-")
    assert loaded["manual_records"][0]["errors"] == ["坏了"]


def test_run_now_skips_record_when_state_file_corrupt(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    path = schedule.schedule_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{bad", encoding="utf-8")
    lines = []

    def fake(cfg_arg, *, day=None, now=None, dry_run=False, emit=None, trigger="", slot_at=None):
        return schedule.RunResult(
            day=day or schedule.resolve_target(cfg_arg.target, now),
            target=cfg_arg.target,
            exit_code=0,
            trigger=trigger,
        )

    monkeypatch.setattr(schedule, "run_scheduled", fake)
    result = schedule.run_now(
        cfg,
        now=datetime(2026, 12, 20, 8, 0, tzinfo=TZ),
        emit=lambda text: lines.append(text),
    )
    assert result.exit_code == 0
    assert any("损坏" in line for line in lines)
    assert path.read_text(encoding="utf-8") == "{bad"


def test_cli_schedule_history_and_show_include_manual_records(sched_env, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    state = schedule._empty_state()
    state["manual_records"] = [
        schedule.build_manual_record(
            schedule.RunResult(
                day=date(2026, 12, 20),
                target=schedule.TARGET_TODAY,
                sources={"claude": "ok"},
                digest_status="ok",
                compile_status="ok",
                exit_code=0,
                trigger=schedule.TRIGGER_NOW,
            ),
            started_at=datetime(2026, 12, 20, 8, 0, tzinfo=TZ),
            finished_at=datetime(2026, 12, 20, 8, 1, tzinfo=TZ),
            record_id="now-20261220-080000",
        ),
        schedule.build_manual_record(
            schedule.RunResult(
                day=date(2026, 12, 21),
                target=schedule.TARGET_TODAY,
                sources={"claude": "failed"},
                digest_status="failed",
                errors=["claude: 模型不可用"],
                conflicts=["compile: concepts/a.md（已修改）"],
                exit_code=1,
                trigger=schedule.TRIGGER_NOW,
            ),
            started_at=datetime(2026, 12, 21, 8, 0, tzinfo=TZ),
            finished_at=datetime(2026, 12, 21, 8, 1, tzinfo=TZ),
            record_id="now-20261221-080000",
        ),
    ]
    schedule.save_state(state)

    args = _parse(["schedule", "history", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["records"] == []
    assert payload["total"] == 0
    assert payload["manual_total"] == 2
    assert [rec["target"] for rec in payload["manual_records"]] == [
        "2026-12-21",
        "2026-12-20",
    ]
    assert payload["manual_records"][0]["exit_code"] == 1

    args = _parse(["schedule", "history", "--limit", "1"])
    args.func(args)
    out = capsys.readouterr().out
    assert "立即运行" in out
    assert "2026-12-21" in out
    assert "失败（退出码 1）" in out
    assert "claude: 模型不可用" in out
    assert "2026-12-20" not in out

    args = _parse(["schedule", "show"])
    args.func(args)
    out = capsys.readouterr().out
    assert "有 1 条失败的立即运行记录" in out
    assert "最近 2026-12-21" in out
    assert "claude: 模型不可用" in out

    args = _parse(["schedule", "show", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["manual_records"]) == 2
    assert payload["manual_records"][0]["id"] == "now-20261221-080000"


def test_cli_schedule_run_default_tick_exits_with_tick_failure(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 0, 0, tzinfo=TZ))
    monkeypatch.setattr(
        schedule,
        "run_tick",
        lambda cfg_arg, **kw: schedule.TickResult(
            due=[schedule.DueSlot(datetime(2026, 12, 19, 23, 30, tzinfo=TZ), date(2026, 12, 19), "scheduled")],
            exit_code=1,
        ),
    )
    args = _parse(["schedule", "run"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1


def test_schedule_parser_new_schedule_commands():
    history = _parse(["schedule", "history", "--json", "--limit", "3"])
    assert history.func.__name__ == "cmd_schedule_history"
    assert history.json is True
    assert history.limit == 3
    retry = _parse(["schedule", "retry", "2026-12-01", "--dry-run"])
    assert retry.func.__name__ == "cmd_schedule_retry"
    assert retry.date == "2026-12-01"
    assert retry.dry_run is True
    now = _parse(["schedule", "run", "--now"])
    assert now.func.__name__ == "cmd_schedule_run"
    assert now.now is True
    assert now.date is None


# ---------------------------------------------------------------- 最近执行摘要


def _install_fake_pipeline(tmp_path, monkeypatch, *, digest=None, compile=None):
    def fake_summarize(source, day, **kwargs):
        return type("R", (), {"path": tmp_path / f"{source}.md"})()

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(
        schedule.digest,
        "digest",
        digest
        or (
            lambda day, **kw: type(
                "R", (), {"skipped": False, "wiki_path": tmp_path / "wiki.md"}
            )()
        ),
    )
    monkeypatch.setattr(
        schedule.wiki_compile,
        "compile_wiki",
        compile
        or (
            lambda day, **kw: type(
                "R", (), {"skipped": False, "pages": [tmp_path / "page.md"]}
            )()
        ),
    )


def test_last_run_summary_on_source_failure_and_permissions(sched_env, monkeypatch):
    path = schedule.schedule_last_run_path()
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"), pipeline=False)

    def fake_summarize(source, day, **kwargs):
        if source == "claude":
            raise schedule.summarize.SummarizeError("模型挂了")
        return type("R", (), {"path": sched_env / "codex.md"})()

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    moment = datetime(2026, 12, 22, 10, 36, tzinfo=TZ)
    result = schedule.run_scheduled(cfg, now=moment, emit=lambda _: None)

    assert result.exit_code == 1
    payload = schedule.load_last_run()
    assert payload["version"] == 1
    assert payload["date"] == "2026-12-22"
    assert payload["target"] == schedule.TARGET_TODAY
    assert payload["trigger"] == schedule.TRIGGER_NOW
    assert payload["trigger_label"] == "立即运行"
    assert payload["started_at"] == "2026-12-22T10:36:00+08:00"
    assert payload["exit_code"] == 1
    assert payload["sources"] == {"claude": "failed", "codex": "ok"}
    assert payload["errors"] == ["claude: 模型挂了"]
    assert payload["conflicts"] == []
    assert payload["digest_status"] == "skipped"
    assert payload["compile_status"] == "skipped"
    assert path.is_file()
    import stat

    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not [
        item for item in path.parent.iterdir() if item.name.endswith(".tmp")
    ]


def test_schedule_conflict_marks_source_failed_and_continues_pipeline(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"))
    _install_fake_pipeline(sched_env, monkeypatch)
    calls: list[tuple[str, dict]] = []
    conflict = schedule.summarize.SummarizeConflictError(
        ["Daily/2026-12-22/claude.md（已修改）"]
    )

    def fake_summarize(source, day, **kwargs):
        calls.append((source, kwargs))
        if source == "claude":
            raise conflict
        return type("R", (), {"path": sched_env / f"{source}.md"})()

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    result = schedule.run_scheduled(cfg, day=date(2026, 12, 22), emit=lambda _: None)

    assert result.exit_code == 1
    assert result.sources == {"claude": "failed", "codex": "ok"}
    assert result.digest_status == "ok"
    assert result.compile_status == "ok"
    assert len(result.errors) == 1
    assert result.errors[0].startswith("claude: ")
    assert "Daily/2026-12-22/claude.md（已修改）" in result.errors[0]
    assert "--force" in result.errors[0]
    assert [source for source, _ in calls] == ["claude", "codex"]
    assert all("force" not in kwargs for _, kwargs in calls)

    payload = schedule.load_last_run()
    assert payload["sources"] == {"claude": "failed", "codex": "ok"}
    assert payload["errors"] == result.errors
    assert payload["digest_status"] == "ok"
    assert payload["compile_status"] == "ok"
    assert payload["exit_code"] == 1


def test_last_run_summary_captures_digest_and_compile_conflicts(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    _install_fake_pipeline(sched_env, monkeypatch)

    def digest_conflict(day, **kwargs):
        raise schedule.digest.DigestConflictError(
            ["DailySiftWiki/2026-12-22.md（已修改）"]
        )

    monkeypatch.setattr(schedule.digest, "digest", digest_conflict)
    failed = schedule.run_scheduled(
        cfg, day=date(2026, 12, 22), emit=lambda _: None
    )
    assert failed.digest_status == "failed"
    assert failed.exit_code == 1
    summary = schedule.load_last_run()
    assert summary["digest_status"] == "failed"
    assert summary["conflicts"] == ["digest: DailySiftWiki/2026-12-22.md（已修改）"]
    assert "汇总期间来源笔记或目标汇总有改动" in summary["errors"][0]

    def compile_conflict(day, **kwargs):
        raise schedule.wiki_compile.CompileConflictError(["concepts/a.md（已修改）"])

    monkeypatch.setattr(schedule.digest, "digest", lambda day, **kw: type("R", (), {"skipped": False, "wiki_path": sched_env / "w.md"})())
    monkeypatch.setattr(schedule.wiki_compile, "compile_wiki", compile_conflict)
    failed = schedule.run_scheduled(
        cfg, day=date(2026, 12, 22), emit=lambda _: None
    )
    assert failed.compile_status == "failed"
    assert failed.exit_code == 1
    summary = schedule.load_last_run()
    assert summary["compile_status"] == "failed"
    assert summary["conflicts"] == ["compile: concepts/a.md（已修改）"]
    assert "编译期间目标页面有手工改动" in summary["errors"][0]


def test_last_run_summary_success_overwrites_old_failure(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    schedule.save_last_run(
        {
            "version": 1,
            "date": "2026-12-21",
            "exit_code": 1,
            "errors": ["旧错误"],
            "conflicts": ["compile: concepts/old.md（已修改）"],
        }
    )
    _install_fake_pipeline(sched_env, monkeypatch)
    result = schedule.run_scheduled(
        cfg,
        day=date(2026, 12, 22),
        emit=lambda _: None,
        trigger=schedule.TRIGGER_CATCHUP,
    )
    assert result.exit_code == 0
    summary = schedule.load_last_run()
    assert summary["exit_code"] == 0
    assert summary["errors"] == []
    assert summary["conflicts"] == []
    assert summary["trigger"] == schedule.TRIGGER_CATCHUP
    assert summary["trigger_label"] == "自动补跑"
    assert summary["digest_status"] == "ok"
    assert summary["compile_status"] == "ok"
    assert summary["sources"] == {"claude": "ok"}


def test_last_run_summary_dry_run_and_no_now_writes_nothing(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    lines: list[str] = []
    result = schedule.run_scheduled(
        cfg, day=date(2026, 12, 22), dry_run=True, emit=lines.append
    )
    assert result.exit_code == 0
    assert not schedule.schedule_last_run_path().exists()


def test_last_run_summary_unexpected_exception_records_and_reraises(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))

    def empty_summary(source, day, **kwargs):
        raise schedule.summarize.EmptySourceError("今天没说话")

    monkeypatch.setattr(schedule.summarize, "summarize", empty_summary)
    monkeypatch.setattr(
        schedule, "_has_notes", lambda day: (_ for _ in ()).throw(RuntimeError("意外"))
    )
    with pytest.raises(RuntimeError, match="意外"):
        schedule.run_scheduled(cfg, day=date(2026, 12, 22), emit=lambda _: None)
    summary = schedule.load_last_run()
    assert summary["exit_code"] == 1
    assert summary["errors"] == ["RuntimeError: 意外"]
    assert summary["sources"] == {"claude": "empty"}


def test_last_run_summary_write_failure_keeps_old_file_and_warns(
    sched_env, monkeypatch
):
    schedule.save_last_run({"version": 1, "date": "2026-12-21", "exit_code": 0})
    old_bytes = schedule.schedule_last_run_path().read_bytes()
    cfg = schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    _install_fake_pipeline(sched_env, monkeypatch)
    original_replace = schedule.os.replace

    def fail_replace(src, dst):
        if str(dst) == str(schedule.schedule_last_run_path()):
            raise OSError("磁盘满")
        return original_replace(src, dst)

    monkeypatch.setattr(schedule.os, "replace", fail_replace)
    lines: list[str] = []
    result = schedule.run_scheduled(
        cfg, day=date(2026, 12, 22), emit=lines.append
    )
    assert result.exit_code == 0
    assert schedule.schedule_last_run_path().read_bytes() == old_bytes
    assert any("最近执行摘要写入失败：磁盘满" in line for line in lines)
    assert not [
        item
        for item in schedule.schedule_last_run_path().parent.iterdir()
        if item.name.endswith(".tmp")
    ]


def test_build_last_run_truncates_errors_and_conflicts():
    result = schedule.RunResult(
        day=date(2026, 12, 22),
        target=schedule.TARGET_TODAY,
        errors=["错" * 2100] * 25,
        conflicts=[f"compile: concepts/{index}.md（已修改）" for index in range(60)],
    )
    moment = datetime(2026, 12, 22, 10, 36, tzinfo=TZ)
    payload = schedule.build_last_run(
        result, started_at=moment, finished_at=moment
    )
    assert len(payload["errors"]) == schedule.LAST_RUN_ERRORS_MAX == 20
    assert all(len(item) == 2000 for item in payload["errors"])
    assert len(payload["conflicts"]) == schedule.LAST_RUN_CONFLICTS_MAX == 50


def test_build_last_run_outputs_reused_sources_and_legacy_fallback(sched_env, capsys):
    day = date(2026, 12, 22)
    moment = datetime(2026, 12, 22, 10, 36, tzinfo=TZ)
    result = schedule.RunResult(
        day=day,
        target=schedule.TARGET_TODAY,
        sources={"claude": "reused", "codex": "failed"},
        reused_sources=["claude"],
        exit_code=1,
    )
    payload = schedule.build_last_run(result, started_at=moment, finished_at=moment)
    assert payload["reused_sources"] == ["claude"]
    schedule.save_last_run(payload)
    summary = schedule.load_last_run()
    assert summary["reused_sources"] == ["claude"]
    assert schedule.status_payload()["last_run"]["reused_sources"] == ["claude"]

    # 人类可读摘要（含成功记录）也展示上次复用来源并 trim 过滤空白。
    from chatsift import cli as cli_mod

    cli_mod._print_last_run(
        {
            "exit_code": 0,
            "date": "2026-12-22",
            "reused_sources": [" claude ", "", "   ", "codex"],
        }
    )
    out = capsys.readouterr().out
    assert "上次复用：claude、codex" in out

    path = schedule.schedule_last_run_path()
    # 旧摘要文件没有 reused_sources 字段：从 sources 的 reused 派生并排序。
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "date": "2026-12-22",
                "exit_code": 1,
                "sources": {"codex": "reused", "claude": "reused", "gemini": "ok"},
            }
        ),
        encoding="utf-8",
    )
    assert schedule.load_last_run()["reused_sources"] == ["claude", "codex"]

    # 显式空数组优先且保留，不被 sources 的 reused 覆盖。
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "date": "2026-12-22",
                "exit_code": 0,
                "sources": {"claude": "reused"},
                "reused_sources": [],
            }
        ),
        encoding="utf-8",
    )
    assert schedule.load_last_run()["reused_sources"] == []

    # 字段类型异常时回退旧派生逻辑，不拖垮摘要读取。
    path.write_text(
        json.dumps(
            {
                "date": "2026-12-22",
                "sources": {"claude": "reused"},
                "reused_sources": "bad",
            }
        ),
        encoding="utf-8",
    )
    summary = schedule.load_last_run()
    assert summary["reused_sources"] == ["claude"]
    assert summary["date"] == "2026-12-22"


def test_load_last_run_tolerates_missing_corrupt_and_partial(sched_env):
    path = schedule.schedule_last_run_path()
    assert schedule.load_last_run() is None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{bad", encoding="utf-8")
    assert schedule.load_last_run() is None
    path.write_text("[]", encoding="utf-8")
    assert schedule.load_last_run() is None
    path.write_text(
        json.dumps({"date": "2026-12-22", "exit_code": 1, "unknown": "ignored"}),
        encoding="utf-8",
    )
    summary = schedule.load_last_run()
    assert summary["date"] == "2026-12-22"
    assert summary["exit_code"] == 1
    assert "unknown" not in summary
    assert summary["errors"] == []


def test_cli_schedule_run_now_writes_summary_and_manual_record(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    schedule.save_schedule(cfg)
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 0, 0, tzinfo=TZ))
    _install_fake_pipeline(sched_env, monkeypatch)
    args = _parse(["schedule", "run", "--now"])
    args.func(args)
    summary = schedule.load_last_run()
    assert summary["trigger"] == schedule.TRIGGER_NOW
    assert summary["trigger_label"] == "立即运行"
    assert summary["exit_code"] == 0
    state = schedule.load_state()
    assert state["targets"] == {}
    assert len(state["manual_records"]) == 1
    manual = state["manual_records"][0]
    assert manual["exit_code"] == 0
    assert manual["sources"] == {"claude": "ok"}
    assert manual["digest_status"] == "ok"
    assert manual["compile_status"] == "ok"
    state_after_run = schedule.schedule_state_path().read_bytes()

    # dry-run 不取锁、不创建 / 改写摘要与执行记录
    path = schedule.schedule_last_run_path()
    before = path.read_bytes()
    lock_path = schedule.schedule_lock_path()
    lock_path.unlink(missing_ok=True)
    args = _parse(["schedule", "run", "--now", "--dry-run"])
    args.func(args)
    assert path.read_bytes() == before
    assert schedule.schedule_state_path().read_bytes() == state_after_run
    assert not lock_path.exists()


def test_cli_schedule_show_prints_last_run_failure_and_json(sched_env, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(
        schedule, "next_run", lambda cfg, now=None: datetime(2026, 12, 22, 23, 30, tzinfo=TZ)
    )
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    schedule.save_last_run(
        {
            "version": 1,
            "started_at": "2026-12-22T10:36:00+08:00",
            "finished_at": "2026-12-22T10:37:00+08:00",
            "date": "2026-12-21",
            "target": "today",
            "trigger": schedule.TRIGGER_NOW,
            "trigger_label": "立即运行",
            "exit_code": 1,
            "sources": {"claude": "failed"},
            "digest_status": "skipped",
            "compile_status": "skipped",
            "errors": ["claude: 模型挂了"],
            "conflicts": ["compile: concepts/a.md（已修改）"],
        }
    )
    args = _parse(["schedule", "show"])
    args.func(args)
    out = capsys.readouterr().out
    assert "最近一次执行" in out
    assert "2026-12-22 10:36" in out
    assert "失败（退出码 1）" in out
    assert "立即运行" in out
    assert "目标 2026-12-21" in out
    assert "claude: 模型挂了" in out
    assert "compile: concepts/a.md（已修改）" in out
    assert "sift schedule retry 2026-12-21" in out

    args = _parse(["schedule", "show", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["last_run"]["exit_code"] == 1
    assert payload["last_run"]["sources"] == {"claude": "failed"}
    assert payload["last_run"]["conflicts"] == ["compile: concepts/a.md（已修改）"]
    assert payload["last_run_path"] == str(schedule.schedule_last_run_path())


def test_cli_schedule_show_success_and_missing_summary(sched_env, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    args = _parse(["schedule", "show"])
    args.func(args)
    assert "暂无最近执行摘要" in capsys.readouterr().out

    schedule.save_last_run({"version": 1, "date": "2026-12-22", "exit_code": 0})
    args = _parse(["schedule", "show"])
    args.func(args)
    out = capsys.readouterr().out
    assert "最近一次执行" in out
    assert "成功" in out
    assert "sift schedule retry" not in out


def test_status_payload_last_run_missing_and_corrupt(sched_env):
    payload = schedule.status_payload()
    assert payload["last_run"] is None
    assert payload["last_run_path"] == str(schedule.schedule_last_run_path())
    path = schedule.schedule_last_run_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[]", encoding="utf-8")
    payload = schedule.status_payload()
    assert payload["last_run"] is None
    assert "configured" in payload


@pytest.mark.parametrize(
    ("trigger", "label"),
    [
        (schedule.TRIGGER_SCHEDULED, "到点执行"),
        (schedule.TRIGGER_CATCHUP, "自动补跑"),
        (schedule.TRIGGER_RETRY, "自动重试"),
        (schedule.TRIGGER_MANUAL, "手动重跑"),
        (schedule.TRIGGER_NOW, "立即运行"),
        ("", "立即运行"),
    ],
)
def test_last_run_summary_records_all_trigger_labels(
    sched_env, monkeypatch, trigger, label
):
    cfg = schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    _install_fake_pipeline(sched_env, monkeypatch)
    result = schedule.run_scheduled(
        cfg,
        day=date(2026, 12, 22),
        trigger=trigger,
        emit=lambda _: None,
    )
    assert result.exit_code == 0
    assert result.trigger == (trigger or schedule.TRIGGER_NOW)
    summary = schedule.load_last_run()
    assert summary["trigger"] == (trigger or schedule.TRIGGER_NOW)
    assert summary["trigger_label"] == label


def test_last_run_summary_covers_only_summary_and_no_usable_sources_branches(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    _install_fake_pipeline(sched_env, monkeypatch)
    result = schedule.run_scheduled(
        cfg, day=date(2026, 12, 22), emit=lambda _: None
    )
    assert result.exit_code == 0
    summary = schedule.load_last_run()
    assert summary["digest_status"] == "skipped"
    assert summary["compile_status"] == "skipped"
    assert summary["sources"] == {"claude": "ok"}
    assert summary["exit_code"] == 0

    def empty_source(source, day, **kwargs):
        raise schedule.summarize.EmptySourceError("今天没说话")

    monkeypatch.setattr(schedule.summarize, "summarize", empty_source)
    monkeypatch.setattr(schedule, "_has_notes", lambda day: False)
    cfg_pipeline = schedule.Schedule(time="23:30", sources=("claude",))
    result = schedule.run_scheduled(
        cfg_pipeline, day=date(2026, 12, 21), emit=lambda _: None
    )
    assert result.exit_code == 0
    summary = schedule.load_last_run()
    assert summary["date"] == "2026-12-21"
    assert summary["sources"] == {"claude": "empty"}
    assert summary["digest_status"] == "skipped"
    assert summary["compile_status"] == "skipped"
    assert summary["errors"] == []

    def failed_source(source, day, **kwargs):
        raise schedule.summarize.SummarizeError("模型挂了")

    monkeypatch.setattr(schedule.summarize, "summarize", failed_source)
    result = schedule.run_scheduled(
        cfg_pipeline, day=date(2026, 12, 20), emit=lambda _: None
    )
    assert result.exit_code == 1
    summary = schedule.load_last_run()
    assert summary["date"] == "2026-12-20"
    assert summary["sources"] == {"claude": "failed"}
    assert summary["errors"] == ["claude: 模型挂了"]
    assert summary["exit_code"] == 1


def test_last_run_summary_covers_digest_failure_branch(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    _install_fake_pipeline(sched_env, monkeypatch)

    def boom(day, **kwargs):
        raise schedule.digest.DigestError("模型不可用")

    monkeypatch.setattr(schedule.digest, "digest", boom)
    result = schedule.run_scheduled(
        cfg, day=date(2026, 12, 22), emit=lambda _: None
    )
    assert result.exit_code == 1
    summary = schedule.load_last_run()
    assert summary["digest_status"] == "failed"
    assert summary["compile_status"] == "skipped"
    assert summary["errors"] == ["digest: 模型不可用"]
    assert summary["conflicts"] == []
    assert summary["exit_code"] == 1


def test_last_run_summary_write_failure_on_exception_preserves_original_error(
    sched_env, monkeypatch
):
    schedule.save_last_run({"version": 1, "date": "2026-12-21", "exit_code": 0})
    old_bytes = schedule.schedule_last_run_path().read_bytes()
    cfg = schedule.Schedule(time="23:30", sources=("claude",))

    def empty_source(source, day, **kwargs):
        raise schedule.summarize.EmptySourceError("今天没说话")

    monkeypatch.setattr(schedule.summarize, "summarize", empty_source)
    monkeypatch.setattr(
        schedule, "_has_notes", lambda day: (_ for _ in ()).throw(RuntimeError("原始失败"))
    )
    original_replace = schedule.os.replace

    def fail_replace(src, dst):
        if str(dst) == str(schedule.schedule_last_run_path()):
            raise OSError("磁盘满")
        return original_replace(src, dst)

    monkeypatch.setattr(schedule.os, "replace", fail_replace)
    lines: list[str] = []
    with pytest.raises(RuntimeError, match="原始失败"):
        schedule.run_scheduled(
            cfg, day=date(2026, 12, 22), emit=lines.append
        )
    assert schedule.schedule_last_run_path().read_bytes() == old_bytes
    assert any("最近执行摘要写入失败：磁盘满" in line for line in lines)
    assert not [
        item
        for item in schedule.schedule_last_run_path().parent.iterdir()
        if item.name.endswith(".tmp")
    ]


def test_run_tick_safe_run_fallback_does_not_overwrite_summary(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 12, 0, tzinfo=TZ))

    def failed_source(source, day, **kwargs):
        raise schedule.summarize.SummarizeError("来源挂了")

    monkeypatch.setattr(schedule.summarize, "summarize", failed_source)
    monkeypatch.setattr(
        schedule, "_has_notes", lambda day: (_ for _ in ()).throw(RuntimeError("意外"))
    )
    tick = schedule.run_tick(
        cfg, now=datetime(2026, 12, 19, 23, 40, tzinfo=TZ), emit=lambda _: None
    )
    assert tick.exit_code == 1
    summary = schedule.load_last_run()
    assert summary["trigger"] == schedule.TRIGGER_SCHEDULED
    assert summary["trigger_label"] == "到点执行"
    assert summary["exit_code"] == 1
    assert summary["sources"] == {"claude": "failed"}
    assert summary["errors"] == ["claude: 来源挂了", "RuntimeError: 意外"]
    record = schedule.load_state()["targets"]["2026-12-19"]
    assert record["history"][0]["trigger"] == schedule.TRIGGER_SCHEDULED
    assert record["last_error"] == "RuntimeError: 意外"


def test_run_tick_catchup_retry_and_retry_target_write_summary(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    _install_fake_pipeline(sched_env, monkeypatch)

    _seed_state(cfg, anchor=datetime(2026, 12, 19, 12, 0, tzinfo=TZ))
    tick = schedule.run_tick(
        cfg, now=datetime(2026, 12, 20, 0, 10, tzinfo=TZ), emit=lambda _: None
    )
    assert tick.exit_code == 0
    summary = schedule.load_last_run()
    assert summary["trigger"] == schedule.TRIGGER_CATCHUP
    assert summary["trigger_label"] == "自动补跑"
    assert summary["date"] == "2026-12-19"
    assert summary["exit_code"] == 0

    record = schedule._new_record(
        datetime(2026, 12, 19, 23, 30, tzinfo=TZ), date(2026, 12, 19)
    )
    record.update(
        {
            "state": "failed",
            "auto_attempts": 1,
            "attempts_total": 1,
            "last_error": "旧错误",
            "updated_at": schedule._iso(datetime(2026, 12, 19, 23, 40, tzinfo=TZ)),
        }
    )
    record["history"] = [
        {
            "started_at": schedule._iso(datetime(2026, 12, 19, 23, 35, tzinfo=TZ)),
            "finished_at": schedule._iso(datetime(2026, 12, 19, 23, 40, tzinfo=TZ)),
            "trigger": schedule.TRIGGER_SCHEDULED,
            "exit_code": 1,
            "errors": ["旧错误"],
        }
    ]
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 19, 12, 0, tzinfo=TZ),
        targets={"2026-12-19": record},
    )
    tick = schedule.run_tick(
        cfg, now=datetime(2026, 12, 20, 0, 10, tzinfo=TZ), emit=lambda _: None
    )
    assert tick.exit_code == 0
    summary = schedule.load_last_run()
    assert summary["trigger"] == schedule.TRIGGER_RETRY
    assert summary["trigger_label"] == "自动重试"
    assert summary["exit_code"] == 0

    result = schedule.retry_target(
        cfg,
        date(2026, 12, 19),
        now=datetime(2026, 12, 20, 1, 0, tzinfo=TZ),
        emit=lambda _: None,
    )
    assert result.exit_code == 0
    summary = schedule.load_last_run()
    assert summary["trigger"] == schedule.TRIGGER_MANUAL
    assert summary["trigger_label"] == "手动重跑"
    assert summary["date"] == "2026-12-19"
    assert summary["exit_code"] == 0


def test_cli_schedule_run_now_failure_writes_summary_and_manual_record(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    schedule.save_schedule(cfg)

    def failed_source(source, day, **kwargs):
        raise schedule.summarize.SummarizeError("模型挂了")

    monkeypatch.setattr(schedule.summarize, "summarize", failed_source)
    args = _parse(["schedule", "run", "--now"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1
    summary = schedule.load_last_run()
    assert summary["trigger"] == schedule.TRIGGER_NOW
    assert summary["trigger_label"] == "立即运行"
    assert summary["exit_code"] == 1
    assert summary["sources"] == {"claude": "failed"}
    assert summary["errors"] == ["claude: 模型挂了"]
    state = schedule.load_state()
    assert state["targets"] == {}
    assert len(state["manual_records"]) == 1
    record = state["manual_records"][0]
    assert record["trigger"] == schedule.TRIGGER_NOW
    assert record["exit_code"] == 1
    assert record["sources"] == {"claude": "failed"}
    assert record["digest_status"] == "skipped"
    assert record["errors"] == ["claude: 模型挂了"]
    assert record["dry_run"] is False
    assert record["target"] == schedule.resolve_target(cfg.target).isoformat()


def test_cli_schedule_show_tolerates_corrupt_last_run(sched_env, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    path = schedule.schedule_last_run_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[]", encoding="utf-8")

    args = _parse(["schedule", "show"])
    args.func(args)
    assert "暂无最近执行摘要" in capsys.readouterr().out

    args = _parse(["schedule", "show", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["last_run"] is None
    assert payload["last_run_path"] == str(path)
    assert payload["configured"] is True


def test_last_run_corrupt_file_overwritten_by_next_run(sched_env, monkeypatch):
    path = schedule.schedule_last_run_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("不是 JSON", encoding="utf-8")
    assert schedule.load_last_run() is None
    cfg = schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    _install_fake_pipeline(sched_env, monkeypatch)
    result = schedule.run_scheduled(
        cfg, day=date(2026, 12, 22), emit=lambda _: None
    )
    assert result.exit_code == 0
    summary = schedule.load_last_run()
    assert summary["date"] == "2026-12-22"
    assert summary["exit_code"] == 0


# ---------------------------------------------------------------- 启用前预检（IDEA-0012）


def _ready_api():
    return {"base_url": "https://example.test/v1", "api_key": "sk-test-key", "model": "m"}


def test_preflight_reports_missing_agents_and_missing_api(monkeypatch):
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: False)
    monkeypatch.setattr(schedule.api, "current", lambda: {"base_url": "", "api_key": "", "model": ""})
    cfg = schedule.Schedule(
        time="23:30", sources=("claude", "codex"), pipeline=True
    )

    issues = schedule.preflight(cfg)

    assert [issue.code for issue in issues] == [
        schedule.PREFLIGHT_MISSING_AGENT,
        schedule.PREFLIGHT_MISSING_AGENT,
        schedule.PREFLIGHT_MISSING_API,
    ]
    assert "Claude Code" in issues[0].message
    assert "claude" in issues[0].message
    assert "Codex" in issues[1].message
    assert "codex" in issues[1].message
    api_issue = issues[2]
    assert "接口地址" in api_issue.message
    assert "API Key" in api_issue.message
    assert "模型" in api_issue.message
    assert "sift model set" in api_issue.hint
    assert "--only-summary" in api_issue.hint
    for issue in issues:
        assert issue.hint
        assert issue.to_dict() == {
            "code": issue.code,
            "message": issue.message,
            "hint": issue.hint,
        }


def test_preflight_partial_config_and_only_summary(monkeypatch):
    monkeypatch.setattr(
        schedule.summarize, "agent_available", lambda key: key == "codex"
    )
    monkeypatch.setattr(
        schedule.api,
        "current",
        lambda: {"base_url": "https://example.test/v1", "api_key": "", "model": "m"},
    )

    only_agents = schedule.preflight(
        schedule.Schedule(
            time="23:30", sources=("claude", "codex"), pipeline=False
        )
    )
    assert [issue.code for issue in only_agents] == [schedule.PREFLIGHT_MISSING_AGENT]
    assert "claude" in only_agents[0].message

    with_pipeline = schedule.preflight(
        schedule.Schedule(
            time="23:30", sources=("claude", "codex"), pipeline=True
        )
    )
    assert [issue.code for issue in with_pipeline] == [
        schedule.PREFLIGHT_MISSING_AGENT,
        schedule.PREFLIGHT_MISSING_API,
    ]
    assert "缺API Key" in with_pipeline[1].message
    assert "缺接口地址" not in with_pipeline[1].message
    assert "缺模型" not in with_pipeline[1].message


def test_preflight_all_ready_returns_empty_without_writing(sched_env, monkeypatch):
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    monkeypatch.setattr(schedule.api, "current", _ready_api)
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"), pipeline=True)

    assert schedule.preflight(cfg) == []
    assert not schedule.schedule_config_path().exists()
    assert not schedule.schedule_state_path().exists()
    assert not schedule.schedule_last_run_path().exists()


def test_preflight_probe_exception_becomes_issue_without_leaking_key(monkeypatch):
    def boom(key):
        raise OSError("目录扫描失败")

    def api_boom():
        raise RuntimeError("sk-super-secret-key 不应出现")

    monkeypatch.setattr(schedule.summarize, "agent_available", boom)
    monkeypatch.setattr(schedule.api, "current", api_boom)
    issues = schedule.preflight(
        schedule.Schedule(time="23:30", sources=("claude",), pipeline=True)
    )

    assert [issue.code for issue in issues] == [
        schedule.PREFLIGHT_PROBE_ERROR,
        schedule.PREFLIGHT_PROBE_ERROR,
    ]
    assert "Claude Code" in issues[0].message
    assert "目录扫描失败" in issues[0].message
    assert "sk-super-secret-key" not in issues[1].message
    assert "sk-super-secret-key" not in str([issue.to_dict() for issue in issues])
    assert issues[1].hint


def test_cli_schedule_preflight_json_and_human(sched_env, monkeypatch, capsys):
    monkeypatch.setattr(
        schedule.summarize, "agent_available", lambda key: key == "codex"
    )
    monkeypatch.setattr(
        schedule.api,
        "current",
        lambda: {"base_url": "https://example.test/v1", "api_key": "", "model": "m"},
    )

    args = _parse(
        ["schedule", "preflight", "--sources", "claude,codex", "--json"]
    )
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["sources"] == ["claude", "codex"]
    assert payload["pipeline"] is True
    assert [item["code"] for item in payload["issues"]] == [
        schedule.PREFLIGHT_MISSING_AGENT,
        schedule.PREFLIGHT_MISSING_API,
    ]
    assert set(payload["issues"][0]) == {"code", "message", "hint"}

    args = _parse(
        [
            "schedule",
            "preflight",
            "--sources",
            "claude,codex",
            "--only-summary",
            "--json",
        ]
    )
    args.func(args)
    only_summary = json.loads(capsys.readouterr().out)
    assert only_summary["pipeline"] is False
    assert [item["code"] for item in only_summary["issues"]] == [
        schedule.PREFLIGHT_MISSING_AGENT
    ]

    args = _parse(["schedule", "preflight", "--sources", "codex", "--only-summary"])
    args.func(args)
    out = capsys.readouterr().out
    assert "启用前检查：通过" in out

    args = _parse(["schedule", "preflight", "--sources", "claude", "--only-summary"])
    args.func(args)
    out = capsys.readouterr().out
    assert "启用前检查发现 1 个问题" in out
    assert "Claude Code" in out
    assert "建议：" in out
    assert not schedule.schedule_config_path().exists()


def test_cli_schedule_preflight_rejects_unknown_sources(sched_env):
    args = _parse(["schedule", "preflight", "--sources", "nope"])
    with pytest.raises(SystemExit, match="不认识"):
        args.func(args)


def test_status_payload_includes_preflight_and_stays_read_only(sched_env, monkeypatch):
    monkeypatch.setattr(schedule, "is_installed", lambda: False)
    unconfigured = schedule.status_payload()
    assert unconfigured["preflight"] == []

    cfg = schedule.Schedule(time="23:30", sources=("claude",), pipeline=True)
    schedule.save_schedule(cfg)
    before = schedule.schedule_config_path().read_bytes()
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: False)
    monkeypatch.setattr(
        schedule.api,
        "current",
        lambda: {"base_url": "", "api_key": "sk-hidden", "model": ""},
    )
    payload = schedule.status_payload()
    assert [item["code"] for item in payload["preflight"]] == [
        schedule.PREFLIGHT_MISSING_AGENT,
        schedule.PREFLIGHT_MISSING_API,
    ]
    assert "sk-hidden" not in json.dumps(payload, ensure_ascii=False)
    assert schedule.schedule_config_path().read_bytes() == before

    schedule.schedule_config_path().write_text("{bad", encoding="utf-8")
    invalid = schedule.status_payload()
    assert invalid["preflight"] == []


def test_cli_schedule_set_preflight_confirm_paths(sched_env, monkeypatch, capsys):
    issue = schedule.PreflightIssue(
        schedule.PREFLIGHT_MISSING_AGENT,
        "来源 Codex（codex）命令不可用",
        "先安装 Codex",
    )
    monkeypatch.setattr(schedule, "preflight", lambda cfg: [issue])
    installed: list[tuple] = []

    def fake_install(cfg, *, dry_run=False, runner=None):
        installed.append((cfg, dry_run))
        return schedule.InstallResult("launchd", "/tmp/x.plist", True)

    monkeypatch.setattr(schedule, "install", fake_install)
    monkeypatch.setattr(schedule, "is_installed", lambda: True)

    # 非交互且未带 --yes：非 0 退出，不写配置、不安装
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    args = _parse(["schedule", "set", "--time", "23:30", "--sources", "codex"])
    with pytest.raises(SystemExit, match="--yes"):
        args.func(args)
    out = capsys.readouterr().out
    assert "启用前检查发现 1 个问题" in out
    assert "先安装 Codex" in out
    assert not schedule.schedule_config_path().exists()
    assert installed == []

    # 交互终端默认拒绝
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    args = _parse(["schedule", "set", "--time", "23:30", "--sources", "codex"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已取消，未修改配置或系统调度" in out
    assert not schedule.schedule_config_path().exists()
    assert installed == []

    # 交互终端明确同意
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    args = _parse(["schedule", "set", "--time", "23:30", "--sources", "codex"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已确认：带上述缺失项继续" in out
    assert schedule.load_schedule() is not None
    assert len(installed) == 1
    assert installed[-1][1] is False

    # --yes 在非交互终端直接继续
    installed.clear()
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    args = _parse(
        ["schedule", "set", "--time", "08:00", "--sources", "codex", "--yes"]
    )
    args.func(args)
    out = capsys.readouterr().out
    assert "已确认：带上述缺失项继续" in out
    assert schedule.load_schedule().time == "08:00"
    assert len(installed) == 1


def test_cli_schedule_set_dry_run_with_issues_does_not_prompt_or_write(
    sched_env, monkeypatch, capsys
):
    issue = schedule.PreflightIssue(
        schedule.PREFLIGHT_MISSING_API,
        "汇总模型接口没配齐：缺模型",
        "运行 sift model set 补齐",
    )
    monkeypatch.setattr(schedule, "preflight", lambda cfg: [issue])
    installed: list[tuple] = []
    monkeypatch.setattr(
        schedule,
        "install",
        lambda cfg, *, dry_run=False, runner=None: (
            installed.append((cfg, dry_run))
            or schedule.InstallResult("launchd", "/tmp/x.plist", True)
        ),
    )
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(
        "builtins.input", lambda prompt="": pytest.fail("dry-run 不该询问")
    )

    args = _parse(["schedule", "set", "--time", "23:30", "--sources", "codex", "--dry-run"])
    args.func(args)

    out = capsys.readouterr().out
    assert "启用前检查发现 1 个问题" in out
    assert "缺模型" in out
    assert "[dry-run]" in out
    assert not schedule.schedule_config_path().exists()
    assert [dry_run for _, dry_run in installed] == [True]


def test_cli_schedule_set_no_issues_keeps_quiet_flow(sched_env, monkeypatch, capsys):
    monkeypatch.setattr(schedule, "preflight", lambda cfg: [])
    monkeypatch.setattr(
        schedule,
        "install",
        lambda cfg, *, dry_run=False, runner=None: schedule.InstallResult(
            "launchd", "/tmp/x.plist", True
        ),
    )
    args = _parse(["schedule", "set", "--time", "23:30", "--sources", "codex"])
    args.func(args)
    out = capsys.readouterr().out
    assert "启用前检查" not in out
    assert "已保存" in out


def test_cli_schedule_enable_preflight_confirm_paths(sched_env, monkeypatch, capsys):
    schedule.save_schedule(
        schedule.Schedule(
            time="23:30",
            sources=("claude", "codex"),
            pipeline=False,
            enabled=False,
        )
    )
    issue = schedule.PreflightIssue(
        schedule.PREFLIGHT_MISSING_AGENT,
        "来源 Codex（codex）命令不可用",
        "先安装 Codex",
    )
    monkeypatch.setattr(schedule, "preflight", lambda cfg: [issue])
    installed: list[tuple] = []

    def fake_install(cfg, *, dry_run=False, runner=None):
        installed.append((cfg, dry_run))
        return schedule.InstallResult("launchd", "/tmp/x.plist", True)

    monkeypatch.setattr(schedule, "install", fake_install)
    monkeypatch.setattr(schedule, "is_installed", lambda: True)

    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    args = _parse(["schedule", "enable"])
    with pytest.raises(SystemExit, match="--yes"):
        args.func(args)
    assert installed == []
    assert schedule.load_schedule().enabled is False

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    args = _parse(["schedule", "enable"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已取消，未修改配置或系统调度" in out
    assert installed == []
    assert schedule.load_schedule().enabled is False

    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    args = _parse(["schedule", "enable", "--yes"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已确认：带上述缺失项继续" in out
    assert len(installed) == 1
    assert schedule.load_schedule().enabled is True


def test_cli_schedule_enable_no_issues_keeps_quiet_flow(sched_env, monkeypatch, capsys):
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude",), enabled=False)
    )
    monkeypatch.setattr(schedule, "preflight", lambda cfg: [])
    monkeypatch.setattr(
        schedule,
        "install",
        lambda cfg, *, dry_run=False, runner=None: schedule.InstallResult(
            "launchd", "/tmp/x.plist", True
        ),
    )
    args = _parse(["schedule", "enable"])
    args.func(args)
    out = capsys.readouterr().out
    assert "启用前检查" not in out
    assert "已启用定时任务" in out


def test_cli_schedule_show_and_json_include_preflight(sched_env, monkeypatch, capsys):
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude",), enabled=False)
    )
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: False)
    monkeypatch.setattr(schedule.api, "current", lambda: _ready_api())

    args = _parse(["schedule", "show", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert [item["code"] for item in payload["preflight"]] == [
        schedule.PREFLIGHT_MISSING_AGENT
    ]

    args = _parse(["schedule", "show"])
    args.func(args)
    out = capsys.readouterr().out
    assert "启用前检查：发现 1 个问题（重新启用前请先处理）" in out
    assert "Claude Code" in out
    assert "建议：" in out


def test_cli_schedule_parser_preflight_and_yes_flags():
    pre = _parse(
        ["schedule", "preflight", "--sources", "claude,codex", "--only-summary", "--json"]
    )
    assert pre.func.__name__ == "cmd_schedule_preflight"
    assert pre.sources == "claude,codex"
    assert pre.only_summary is True
    assert pre.json is True

    assert _parse(["schedule", "set", "--time", "23:30", "--yes"]).yes is True
    assert _parse(["schedule", "enable", "--yes"]).yes is True
    assert _parse(["schedule", "enable"]).yes is False


# ---------------------------------------------------------------- 重试复用来源（IDEA-0015）


def _write_reuse_note(tmp_path, monkeypatch, day, source, content="已有总结"):
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path / "kb"))
    path = schedule.note_path(day, source)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _failed_reuse_record(
    day,
    *,
    sources,
    last_error="compile: 没素材",
    digest_status="ok",
    compile_status="failed",
):
    slot_at = datetime(day.year, day.month, day.day, 23, 30, tzinfo=TZ)
    record = schedule._new_record(slot_at, day)
    ended = datetime(day.year, day.month, day.day, 23, 40, tzinfo=TZ)
    record.update(
        {
            "state": "failed",
            "auto_attempts": 1,
            "attempts_total": 1,
            "last_error": last_error,
            "updated_at": schedule._iso(ended),
        }
    )
    record["history"] = [
        {
            "started_at": schedule._iso(slot_at),
            "finished_at": schedule._iso(ended),
            "trigger": schedule.TRIGGER_SCHEDULED,
            "exit_code": 1,
            "sources": dict(sources),
            "reused_sources": [],
            "digest_status": digest_status,
            "compile_status": compile_status,
            "errors": [last_error],
        }
    ]
    return record


def _install_reuse_fakes(
    tmp_path,
    monkeypatch,
    calls,
    *,
    digest_skip=False,
    compile_fail=False,
    summarize_fail=(),
):
    def fake_summarize(source, day, **kwargs):
        calls.append(("summarize", source))
        if source in summarize_fail:
            raise schedule.summarize.SummarizeError("失败")
        return type("R", (), {"path": tmp_path / f"{source}.md"})()

    def fake_digest(day, **kwargs):
        calls.append(("digest", day))
        return type(
            "R", (), {"skipped": digest_skip, "wiki_path": tmp_path / "wiki.md"}
        )()

    def fake_compile(day, **kwargs):
        calls.append(("compile", day))
        if compile_fail:
            raise schedule.wiki_compile.CompileError("没素材")
        return type("R", (), {"skipped": False, "pages": [tmp_path / "page.md"]})()

    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(schedule.digest, "digest", fake_digest)
    monkeypatch.setattr(schedule.wiki_compile, "compile_wiki", fake_compile)


def test_run_tick_retry_reuses_ok_source_and_reruns_failed(sched_env, monkeypatch):
    cfg = schedule.Schedule(
        time="23:30", target=schedule.TARGET_TODAY, sources=("claude", "codex")
    )
    day = date(2026, 12, 19)
    note = _write_reuse_note(sched_env, monkeypatch, day, "claude", "claude 旧总结")
    before_bytes = note.read_bytes()
    before_mtime = note.stat().st_mtime_ns
    record = _failed_reuse_record(
        day, sources={"claude": "ok", "codex": "failed"}, last_error="codex: 超时"
    )
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 19, 12, 0, tzinfo=TZ),
        targets={"2026-12-19": record},
    )
    calls = []
    lines = []
    _install_reuse_fakes(sched_env, monkeypatch, calls)

    tick = schedule.run_tick(
        cfg, now=datetime(2026, 12, 20, 0, 5, tzinfo=TZ), emit=lines.append
    )

    assert tick.exit_code == 0
    assert calls == [("summarize", "codex"), ("digest", day), ("compile", day)]
    result = tick.results[0]
    assert result.sources == {"claude": "reused", "codex": "ok"}
    assert result.reused_sources == ["claude"]
    assert note.read_bytes() == before_bytes
    assert note.stat().st_mtime_ns == before_mtime
    assert any("复用已有总结 claude" in line for line in lines)

    saved = schedule.load_state()["targets"]["2026-12-19"]
    assert saved["state"] == "ok"
    attempt = saved["history"][-1]
    assert attempt["trigger"] == schedule.TRIGGER_RETRY
    assert attempt["sources"] == {"claude": "reused", "codex": "ok"}
    assert attempt["reused_sources"] == ["claude"]


def test_run_tick_retry_after_compile_failure_skips_summarize(sched_env, monkeypatch):
    cfg = schedule.Schedule(
        time="23:30", target=schedule.TARGET_TODAY, sources=("claude",)
    )
    day = date(2026, 12, 19)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    record = _failed_reuse_record(day, sources={"claude": "ok"})
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 19, 12, 0, tzinfo=TZ),
        targets={"2026-12-19": record},
    )
    calls = []
    _install_reuse_fakes(sched_env, monkeypatch, calls, digest_skip=True)

    tick = schedule.run_tick(
        cfg, now=datetime(2026, 12, 20, 0, 5, tzinfo=TZ), emit=lambda _: None
    )

    assert tick.exit_code == 0
    assert calls == [("digest", day), ("compile", day)]
    result = tick.results[0]
    assert result.sources == {"claude": "reused"}
    assert result.reused_sources == ["claude"]
    assert result.digest_status == "skipped"
    assert result.compile_status == "ok"
    assert schedule.load_state()["targets"]["2026-12-19"]["history"][-1][
        "reused_sources"
    ] == ["claude"]


def test_run_tick_retry_dry_run_shows_reuse_without_writing_state(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(
        time="23:30", target=schedule.TARGET_TODAY, sources=("claude", "codex")
    )
    day = date(2026, 12, 19)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    record = _failed_reuse_record(
        day, sources={"claude": "ok", "codex": "failed"}, last_error="codex: 超时"
    )
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 19, 12, 0, tzinfo=TZ),
        targets={"2026-12-19": record},
    )
    state_path = schedule.schedule_state_path()
    before = state_path.read_bytes()
    lock_path = schedule.schedule_lock_path()
    lines = []

    tick = schedule.run_tick(
        cfg,
        now=datetime(2026, 12, 20, 0, 5, tzinfo=TZ),
        dry_run=True,
        emit=lines.append,
    )

    out = "\n".join(lines)
    assert tick.dry_run is True
    assert any(item.trigger == schedule.TRIGGER_RETRY for item in tick.due)
    assert "复用已有总结 claude" in out
    assert "summarize --source codex --date 2026-12-19" in out
    assert "summarize --source claude" not in out
    assert state_path.read_bytes() == before
    assert not lock_path.exists()


def test_retry_target_reuses_by_default_and_fresh_reruns_all(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"))
    day = date(2026, 12, 1)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    record = _failed_reuse_record(
        day, sources={"claude": "ok", "codex": "failed"}, last_error="codex: 超时"
    )
    _seed_state(
        cfg,
        anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ),
        targets={"2026-12-01": record},
    )
    calls = []
    lines = []
    _install_reuse_fakes(sched_env, monkeypatch, calls)
    now = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)

    result = schedule.retry_target(cfg, day, now=now, emit=lines.append)
    assert result.exit_code == 0
    assert calls == [("summarize", "codex"), ("digest", day), ("compile", day)]
    assert result.sources == {"claude": "reused", "codex": "ok"}
    assert result.reused_sources == ["claude"]
    assert any("复用已有总结 claude" in line for line in lines)
    saved = schedule.load_state()["targets"]["2026-12-01"]
    assert saved["history"][-1]["reused_sources"] == ["claude"]

    calls.clear()
    lines.clear()
    fresh = schedule.retry_target(cfg, day, now=now, fresh=True, emit=lines.append)
    assert fresh.exit_code == 0
    assert calls == [
        ("summarize", "claude"),
        ("summarize", "codex"),
        ("digest", day),
        ("compile", day),
    ]
    assert fresh.sources == {"claude": "ok", "codex": "ok"}
    assert fresh.reused_sources == []
    assert not any("复用已有总结" in line for line in lines)
    saved = schedule.load_state()["targets"]["2026-12-01"]
    assert saved["history"][-1]["reused_sources"] == []


def test_retry_target_dry_run_shows_reuse_and_does_not_write_state(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"))
    day = date(2026, 12, 1)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    record = _failed_reuse_record(
        day, sources={"claude": "ok", "codex": "failed"}, last_error="codex: 超时"
    )
    _seed_state(
        cfg,
        anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ),
        targets={"2026-12-01": record},
    )
    state_path = schedule.schedule_state_path()
    before = state_path.read_bytes()
    lock_path = schedule.schedule_lock_path()
    now = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)

    lines = []
    result = schedule.retry_target(cfg, day, now=now, dry_run=True, emit=lines.append)
    out = "\n".join(lines)
    assert result.dry_run is True
    assert result.reused_sources == ["claude"]
    assert "复用已有总结 claude" in out
    assert "summarize --source codex --date 2026-12-01" in out
    assert "summarize --source claude" not in out
    assert "digest --date 2026-12-01" in out
    assert "compile --date 2026-12-01" in out
    assert state_path.read_bytes() == before
    assert not lock_path.exists()

    lines.clear()
    fresh = schedule.retry_target(
        cfg, day, now=now, dry_run=True, fresh=True, emit=lines.append
    )
    out = "\n".join(lines)
    assert fresh.reused_sources == []
    assert "复用已有总结" not in out
    assert "summarize --source claude --date 2026-12-01" in out
    assert "summarize --source codex --date 2026-12-01" in out
    assert state_path.read_bytes() == before
    assert not lock_path.exists()


def test_retry_target_dry_run_without_state_creates_nothing(sched_env):
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"))
    lines = []
    result = schedule.retry_target(
        cfg, date(2026, 12, 23), dry_run=True, emit=lines.append
    )
    out = "\n".join(lines)
    assert result.exit_code == 0
    assert "复用已有总结" not in out
    assert "summarize --source claude --date 2026-12-23" in out
    assert "summarize --source codex --date 2026-12-23" in out
    assert not schedule.schedule_state_path().exists()
    assert not schedule.schedule_lock_path().exists()


def test_cli_schedule_fresh_flag_parsing_and_passthrough(sched_env, monkeypatch):
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude", "codex"))
    )

    retry_fresh = _parse(["schedule", "retry", "2026-12-23", "--fresh"])
    assert retry_fresh.fresh is True
    assert _parse(["schedule", "retry", "2026-12-23"]).fresh is False
    run_fresh = _parse(["schedule", "run", "--date", "2026-12-23", "--fresh"])
    assert run_fresh.fresh is True
    assert _parse(["schedule", "run", "--date", "2026-12-23"]).fresh is False

    seen = []

    def fake_retry(cfg, day, **kwargs):
        seen.append((day, kwargs))
        return schedule.RunResult(day=day, target=cfg.target)

    monkeypatch.setattr(schedule, "retry_target", fake_retry)

    args = _parse(["schedule", "retry", "2026-12-23", "--fresh", "--dry-run"])
    args.func(args)
    args = _parse(["schedule", "run", "--date", "2026-12-23", "--fresh"])
    args.func(args)
    args = _parse(["schedule", "retry", "2026-12-23"])
    args.func(args)
    args = _parse(["schedule", "run", "--date", "2026-12-23", "--dry-run"])
    args.func(args)

    assert seen[0][0] == date(2026, 12, 23)
    assert seen[0][1]["fresh"] is True
    assert seen[0][1]["dry_run"] is True
    assert seen[1][0] == date(2026, 12, 23)
    assert seen[1][1]["fresh"] is True
    assert seen[2][1]["fresh"] is False
    assert seen[3][1]["fresh"] is False
    assert seen[3][1]["dry_run"] is True


def test_cli_schedule_retry_dry_run_shows_reuse_and_fresh(
    sched_env, monkeypatch, capsys
):
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude", "codex"))
    )
    day = date(2026, 12, 1)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    record = _failed_reuse_record(
        day, sources={"claude": "ok", "codex": "failed"}, last_error="codex: 超时"
    )
    _seed_state(
        schedule.load_schedule(),
        anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ),
        targets={"2026-12-01": record},
    )
    state_path = schedule.schedule_state_path()
    before = state_path.read_bytes()

    args = _parse(["schedule", "retry", "2026-12-01", "--dry-run"])
    args.func(args)
    out = capsys.readouterr().out
    assert "复用已有总结 claude" in out
    assert "summarize --source codex --date 2026-12-01" in out
    assert "summarize --source claude" not in out
    assert state_path.read_bytes() == before

    args = _parse(["schedule", "retry", "2026-12-01", "--dry-run", "--fresh"])
    args.func(args)
    out = capsys.readouterr().out
    assert "复用已有总结" not in out
    assert "summarize --source claude --date 2026-12-01" in out
    assert "summarize --source codex --date 2026-12-01" in out
    assert state_path.read_bytes() == before


@pytest.mark.parametrize("content", [None, ""])
def test_retry_reruns_source_when_note_missing_or_empty(
    sched_env, monkeypatch, content
):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    day = date(2026, 12, 1)
    if content is None:
        monkeypatch.setenv("SIFT_KB_DIR", str(sched_env / "kb"))
    else:
        _write_reuse_note(sched_env, monkeypatch, day, "claude", content)
    record = _failed_reuse_record(day, sources={"claude": "ok"})
    _seed_state(
        cfg,
        anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ),
        targets={"2026-12-01": record},
    )
    calls = []
    _install_reuse_fakes(sched_env, monkeypatch, calls)

    result = schedule.retry_target(
        cfg, day, now=datetime(2026, 12, 20, 9, 0, tzinfo=TZ), emit=lambda _: None
    )

    assert calls == [("summarize", "claude"), ("digest", day), ("compile", day)]
    assert result.sources == {"claude": "ok"}
    assert result.reused_sources == []


def test_retry_does_not_reuse_source_removed_from_config(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("codex",))
    day = date(2026, 12, 1)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    record = _failed_reuse_record(
        day, sources={"claude": "ok", "codex": "failed"}, last_error="codex: 超时"
    )
    _seed_state(
        cfg,
        anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ),
        targets={"2026-12-01": record},
    )
    calls = []
    _install_reuse_fakes(sched_env, monkeypatch, calls)

    result = schedule.retry_target(
        cfg, day, now=datetime(2026, 12, 20, 9, 0, tzinfo=TZ), emit=lambda _: None
    )

    assert calls == [("summarize", "codex"), ("digest", day), ("compile", day)]
    assert result.sources == {"codex": "ok"}
    assert result.reused_sources == []


def test_consecutive_retries_keep_reusing_reused_source(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    day = date(2026, 12, 1)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    record = _failed_reuse_record(day, sources={"claude": "ok"})
    _seed_state(
        cfg,
        anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ),
        targets={"2026-12-01": record},
    )
    calls = []
    _install_reuse_fakes(sched_env, monkeypatch, calls, digest_skip=True, compile_fail=True)
    now = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)

    first = schedule.retry_target(cfg, day, now=now, emit=lambda _: None)
    assert first.exit_code == 1
    assert calls == [("digest", day), ("compile", day)]
    assert first.sources == {"claude": "reused"}
    assert first.reused_sources == ["claude"]
    saved = schedule.load_state()["targets"]["2026-12-01"]
    assert saved["history"][-1]["sources"] == {"claude": "reused"}
    assert saved["history"][-1]["reused_sources"] == ["claude"]

    calls.clear()

    def ok_compile(day_arg, **kwargs):
        calls.append(("compile", day_arg))
        return type("R", (), {"skipped": False, "pages": [sched_env / "page.md"]})()

    monkeypatch.setattr(schedule.wiki_compile, "compile_wiki", ok_compile)
    second = schedule.retry_target(cfg, day, now=now, emit=lambda _: None)
    assert second.exit_code == 0
    assert calls == [("digest", day), ("compile", day)]
    assert second.sources == {"claude": "reused"}
    assert second.reused_sources == ["claude"]
    assert second.digest_status == "skipped"
    saved = schedule.load_state()["targets"]["2026-12-01"]
    assert saved["history"][-1]["reused_sources"] == ["claude"]


def test_retry_reuse_invalidated_when_source_materials_change(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"))
    day = date(2026, 12, 1)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    _write_reuse_note(sched_env, monkeypatch, day, "codex")
    record = _failed_reuse_record(
        day,
        sources={"claude": "failed", "codex": "failed"},
        last_error="都失败",
    )
    _seed_state(
        cfg,
        anchor=datetime(2026, 11, 30, 0, 0, tzinfo=TZ),
        targets={"2026-12-01": record},
    )
    calls: list[tuple[str, str]] = []
    materials: dict[str, str | None] = {"claude": "claude v1", "codex": "codex v1"}

    def fake_extract(source, day_arg, **kwargs):
        text = materials.get(source)
        if not isinstance(text, str):
            raise OSError("会话读取失败")
        return type("M", (), {"text": text})()

    def fake_summarize(source, day_arg, **kwargs):
        calls.append(("summarize", source))
        return type(
            "R",
            (),
            {
                "path": sched_env / f"{source}.md",
                "materials": type("M", (), {"text": materials.get(source)})(),
            },
        )()

    monkeypatch.setattr(schedule.summarize.collect, "extract", fake_extract)
    monkeypatch.setattr(schedule.summarize, "summarize", fake_summarize)
    monkeypatch.setattr(
        schedule.digest,
        "digest",
        lambda d, **kw: type(
            "R", (), {"skipped": False, "wiki_path": sched_env / "wiki.md"}
        )(),
    )
    monkeypatch.setattr(
        schedule.wiki_compile,
        "compile_wiki",
        lambda d, **kw: type(
            "R", (), {"skipped": False, "pages": [sched_env / "page.md"]}
        )(),
    )
    now = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)

    first = schedule.retry_target(cfg, day, now=now, emit=lambda _: None)
    assert [c for c in calls if c[0] == "summarize"] == [
        ("summarize", "claude"),
        ("summarize", "codex"),
    ]
    first_attempt = schedule.load_state()["targets"]["2026-12-01"]["history"][-1]
    fingerprints = first_attempt["source_fingerprints"]
    assert set(fingerprints) == {"claude", "codex"}
    assert fingerprints["claude"] != fingerprints["codex"]
    assert first.reused_sources == []

    # 会话素材未变化：两个来源继续复用，不重新调用 agent。
    calls.clear()
    second = schedule.retry_target(cfg, day, now=now, emit=lambda _: None)
    assert [c for c in calls if c[0] == "summarize"] == []
    assert second.sources == {"claude": "reused", "codex": "reused"}
    assert second.reused_sources == ["claude", "codex"]

    # 只有 claude 的会话素材变化：仅重新生成 claude，codex 继续复用并更新指纹。
    calls.clear()
    materials["claude"] = "claude v2"
    third = schedule.retry_target(cfg, day, now=now, emit=lambda _: None)
    assert [c for c in calls if c[0] == "summarize"] == [("summarize", "claude")]
    assert third.sources == {"claude": "ok", "codex": "reused"}
    assert third.reused_sources == ["codex"]
    third_attempt = schedule.load_state()["targets"]["2026-12-01"]["history"][-1]
    assert third_attempt["source_fingerprints"]["claude"] != fingerprints["claude"]
    assert third_attempt["source_fingerprints"]["codex"] == fingerprints["codex"]

    # 会话读取失败视为无法确认未变化，保守重跑该来源。
    calls.clear()
    materials["codex"] = None
    fourth = schedule.retry_target(cfg, day, now=now, emit=lambda _: None)
    assert [c for c in calls if c[0] == "summarize"] == [("summarize", "codex")]
    assert fourth.sources == {"claude": "reused", "codex": "ok"}
    assert fourth.reused_sources == ["claude"]


def test_run_now_does_not_reuse_previous_source_summary(sched_env, monkeypatch):
    cfg = schedule.Schedule(
        time="23:30", target=schedule.TARGET_TODAY, sources=("claude",)
    )
    day = date(2026, 12, 23)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    record = _failed_reuse_record(day, sources={"claude": "ok"})
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 22, 0, 0, tzinfo=TZ),
        targets={"2026-12-23": record},
    )
    calls = []
    _install_reuse_fakes(sched_env, monkeypatch, calls)

    result = schedule.run_now(
        cfg, now=datetime(2026, 12, 23, 8, 0, tzinfo=TZ), emit=lambda _: None
    )

    assert calls == [("summarize", "claude"), ("digest", day), ("compile", day)]
    assert result.sources == {"claude": "ok"}
    assert result.reused_sources == []
    manual = schedule.load_state()["manual_records"][-1]
    assert "reused_sources" not in manual


def test_history_payload_and_cli_mark_reused_sources(
    sched_env, monkeypatch, capsys
):
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"))
    schedule.save_schedule(cfg)
    failed = _failed_reuse_record(
        date(2026, 12, 19),
        sources={"claude": "reused", "codex": "ok"},
        last_error="compile: 没素材",
    )
    failed["history"][0]["reused_sources"] = ["claude"]
    ok = _failed_reuse_record(
        date(2026, 12, 18),
        sources={"claude": "reused", "codex": "reused"},
        last_error="",
    )
    ok.update({"state": "ok", "last_error": "", "auto_attempts": 2, "attempts_total": 2})
    ok["history"][0].update(
        {
            "trigger": schedule.TRIGGER_RETRY,
            "exit_code": 0,
            "reused_sources": ["claude", "codex"],
            "errors": [],
            "compile_status": "ok",
        }
    )
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 18, 0, 0, tzinfo=TZ),
        targets={"2026-12-18": ok, "2026-12-19": failed},
    )

    payload = schedule.history_payload()
    by_target = {item["target"]: item for item in payload["records"]}
    assert by_target["2026-12-19"]["history"][-1]["reused_sources"] == ["claude"]
    assert by_target["2026-12-18"]["history"][-1]["reused_sources"] == [
        "claude",
        "codex",
    ]
    status = schedule.status_payload()
    status_by_target = {item["target"]: item for item in status["records"]}
    assert status_by_target["2026-12-19"]["history"][-1]["reused_sources"] == [
        "claude"
    ]

    args = _parse(["schedule", "history", "--json"])
    args.func(args)
    data = json.loads(capsys.readouterr().out)
    json_by_target = {item["target"]: item for item in data["records"]}
    assert json_by_target["2026-12-19"]["history"][-1]["reused_sources"] == [
        "claude"
    ]

    args = _parse(["schedule", "history"])
    args.func(args)
    out = capsys.readouterr().out
    assert "复用 claude" in out
    assert "复用 claude、codex" in out
    assert "成功" in out


def test_old_state_without_reused_sources_or_sources_still_runs(
    sched_env, monkeypatch
):
    cfg = schedule.Schedule(time="23:30", sources=("claude", "codex"))
    day = date(2026, 12, 1)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(datetime(2026, 11, 30, 0, 0, tzinfo=TZ))
    state["fingerprint"] = schedule.schedule_fingerprint(cfg)
    slot_at = datetime(2026, 12, 1, 23, 30, tzinfo=TZ)
    state["targets"] = {
        "2026-12-01": {
            "slot_at": schedule._iso(slot_at),
            "target": "2026-12-01",
            "state": "failed",
            "auto_attempts": 2,
            "attempts_total": 1,
            "history": [
                {
                    "started_at": schedule._iso(slot_at),
                    "finished_at": schedule._iso(slot_at),
                    "trigger": schedule.TRIGGER_SCHEDULED,
                    "exit_code": 1,
                    "sources": {"claude": "ok"},
                    "errors": ["旧错误"],
                }
            ],
            "last_error": "旧错误",
            "updated_at": schedule._iso(slot_at),
        },
        "2026-12-02": {
            "slot_at": schedule._iso(datetime(2026, 12, 2, 23, 30, tzinfo=TZ)),
            "target": "2026-12-02",
            "state": "missed_window",
            "auto_attempts": 0,
            "attempts_total": 0,
            "history": [],
            "last_error": "超出窗口",
            "updated_at": schedule._iso(datetime(2026, 12, 3, 0, 0, tzinfo=TZ)),
        },
    }
    state_path = schedule.schedule_state_path()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    payload = schedule.history_payload()
    by_target = {item["target"]: item for item in payload["records"]}
    assert by_target["2026-12-01"]["history"][0]["reused_sources"] == []
    assert by_target["2026-12-02"]["history"] == []

    calls = []
    _install_reuse_fakes(sched_env, monkeypatch, calls)
    now = datetime(2026, 12, 20, 9, 0, tzinfo=TZ)

    first = schedule.retry_target(cfg, day, now=now, emit=lambda _: None)
    assert calls == [("summarize", "codex"), ("digest", day), ("compile", day)]
    assert first.sources == {"claude": "reused", "codex": "ok"}
    assert first.reused_sources == ["claude"]

    calls.clear()
    second = schedule.retry_target(cfg, date(2026, 12, 2), now=now, emit=lambda _: None)
    assert calls == [
        ("summarize", "claude"),
        ("summarize", "codex"),
        ("digest", date(2026, 12, 2)),
        ("compile", date(2026, 12, 2)),
    ]
    assert second.reused_sources == []


def test_reusable_sources_edges(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    day = date(2026, 12, 1)
    _write_reuse_note(sched_env, monkeypatch, day, "claude")

    assert schedule.reusable_sources(cfg, day, None) == set()
    assert schedule.reusable_sources(cfg, day, {}) == set()
    assert schedule.reusable_sources(cfg, day, {"sources": "坏数据"}) == set()
    assert schedule.reusable_sources(cfg, day, {"sources": {"claude": 1}}) == set()
    assert schedule.reusable_sources(cfg, day, {"sources": {"claude": "failed"}}) == set()
    assert schedule.reusable_sources(cfg, day, {"sources": {"claude": "empty"}}) == set()
    assert schedule.reusable_sources(cfg, day, {"sources": {"claude": "ok"}}) == {"claude"}
    assert schedule.reusable_sources(cfg, day, {"sources": {"claude": "reused"}}) == {
        "claude"
    }

    def broken_note_path(*args, **kwargs):
        raise OSError("无权限")

    monkeypatch.setattr(schedule, "note_path", broken_note_path)
    assert schedule.reusable_sources(cfg, day, {"sources": {"claude": "ok"}}) == set()


# ---------------------------------------------------------------- 移除后重建归档（IDEA-0016）


def _patch_schedule_cli(monkeypatch, calls=None):
    calls = calls if calls is not None else []
    monkeypatch.setattr(schedule, "preflight", lambda cfg: [])
    monkeypatch.setattr(
        schedule,
        "install",
        lambda cfg, **kw: (
            calls.append(("install", cfg))
            or schedule.InstallResult("launchd", "/tmp/x.plist", True)
        ),
    )
    monkeypatch.setattr(
        schedule,
        "uninstall",
        lambda **kw: (calls.append(("uninstall",)) or True),
    )
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(
        schedule,
        "next_run",
        lambda cfg, now=None: datetime(2026, 12, 23, 23, 30, tzinfo=TZ),
    )


def _set_config_mtime(moment):
    stamp = moment.timestamp()
    os.utime(schedule.schedule_config_path(), (stamp, stamp))


def _recent_manual_record(day=date(2026, 12, 22)):
    started = datetime(day.year, day.month, day.day, 8, 0, tzinfo=TZ)
    finished = datetime(day.year, day.month, day.day, 8, 1, tzinfo=TZ)
    return schedule.build_manual_record(
        schedule.RunResult(
            day=day,
            target=schedule.TARGET_TODAY,
            sources={"claude": "ok"},
            digest_status="ok",
            compile_status="ok",
            exit_code=0,
            trigger=schedule.TRIGGER_NOW,
        ),
        started_at=started,
        finished_at=finished,
        record_id=f"now-{day:%Y%m%d}-080000",
    )


def test_archive_and_reset_planning_state_moves_targets_and_clears_planning(
    sched_env,
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    day_failed = date(2026, 12, 19)
    day_missed = date(2026, 12, 1)
    failed = _failed_reuse_record(day_failed, sources={"claude": "failed"}, last_error="claude: 超时")
    failed["state"] = "failed"
    failed["history"][0].update(
        {
            "trigger": schedule.TRIGGER_RETRY,
            "sources": {"claude": "reused", "codex": "ok"},
            "reused_sources": ["claude"],
            "errors": ["claude: 超时"],
        }
    )
    missed = schedule._new_record(
        datetime(2026, 12, 1, 23, 30, tzinfo=TZ), day_missed
    )
    missed.update({"state": "missed_window", "last_error": "超出补跑窗口"})
    manual = _recent_manual_record()
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(datetime(2026, 12, 1, 0, 0, tzinfo=TZ))
    state["fingerprint"] = schedule.schedule_fingerprint(cfg)
    state["targets"] = {"2026-12-19": failed, "2026-12-01": missed}
    state["last_success"] = {
        "target": "2026-12-19",
        "slot_at": schedule._iso(datetime(2026, 12, 19, 23, 30, tzinfo=TZ)),
        "at": schedule._iso(datetime(2026, 12, 19, 23, 40, tzinfo=TZ)),
    }
    state["last_catchup"] = {
        "at": schedule._iso(datetime(2026, 12, 19, 23, 40, tzinfo=TZ)),
        "target": "2026-12-19",
        "slot_at": schedule._iso(datetime(2026, 12, 19, 23, 30, tzinfo=TZ)),
        "trigger": schedule.TRIGGER_RETRY,
    }
    state["manual_records"] = [manual]
    schedule.save_state(state, now=datetime(2026, 12, 23, 10, 0, tzinfo=TZ))
    before_manual = schedule.load_state()["manual_records"]
    now = datetime(2026, 12, 23, 11, 0, tzinfo=TZ)

    summary = schedule.archive_and_reset_planning_state(
        now=now, reason="schedule_remove"
    )

    assert summary["changed"] is True
    assert summary["archived_count"] == 2
    assert summary["archived_total"] == 2
    saved = schedule.load_state()
    assert saved["targets"] == {}
    assert saved["anchor"] == ""
    assert saved["fingerprint"] == ""
    assert saved["last_success"] is None
    assert saved["last_catchup"] is None
    assert saved["manual_records"] == before_manual
    archived = saved["archived_targets"]
    assert {item["target"] for item in archived} == {"2026-12-19", "2026-12-01"}
    assert all(item["archived_at"] == schedule._iso(now) for item in archived)
    assert all(item["archive_reason"] == "schedule_remove" for item in archived)
    failed_archived = next(item for item in archived if item["target"] == "2026-12-19")
    assert failed_archived["history"][0]["reused_sources"] == ["claude"]
    assert failed_archived["last_error"] == "claude: 超时"

    payload = schedule.history_payload(now=now)
    assert payload["records"] == []
    assert payload["archived_total"] == 2
    assert [item["target"] for item in payload["archived_records"]] == [
        "2026-12-19",
        "2026-12-01",
    ]
    status_payload = schedule.status_payload(now=now)
    assert [item["target"] for item in status_payload["archived_records"]] == [
        "2026-12-19",
        "2026-12-01",
    ]

    again = schedule.archive_and_reset_planning_state(now=now)
    assert again["changed"] is False
    assert again["archived_count"] == 0
    assert len(schedule.load_state()["archived_targets"]) == 2


def test_archive_and_reset_without_state_does_not_create_file(sched_env):
    summary = schedule.archive_and_reset_planning_state()
    assert summary["changed"] is False
    assert not schedule.schedule_state_path().exists()


def test_archive_and_reset_refuses_corrupt_state(sched_env, monkeypatch):
    path = schedule.schedule_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{bad", encoding="utf-8")

    with pytest.raises(schedule.ScheduleError, match="损坏"):
        schedule.archive_and_reset_planning_state()
    assert path.read_text(encoding="utf-8") == "{bad"

    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    monkeypatch.setattr(schedule, "uninstall", lambda **kw: True)
    args = _parse(["schedule", "remove"])
    with pytest.raises(SystemExit, match="损坏"):
        args.func(args)
    assert path.read_text(encoding="utf-8") == "{bad"


def test_archive_and_reset_write_failure_keeps_state(sched_env, monkeypatch):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    day = date(2026, 12, 19)
    record = _failed_reuse_record(day, sources={"claude": "failed"})
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 1, 0, 0, tzinfo=TZ),
        targets={"2026-12-19": record},
    )
    path = schedule.schedule_state_path()
    before = path.read_bytes()

    def broken_save(*args, **kwargs):
        raise OSError("磁盘满")

    monkeypatch.setattr(schedule, "save_state", broken_save)
    with pytest.raises(schedule.ScheduleError, match="重置规划状态失败"):
        schedule.archive_and_reset_planning_state(
            now=datetime(2026, 12, 23, 11, 0, tzinfo=TZ)
        )
    assert path.read_bytes() == before


def test_cli_schedule_remove_archives_records_and_resets_planning(
    sched_env, monkeypatch, capsys
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    failed = _failed_reuse_record(
        date(2026, 12, 19), sources={"claude": "failed"}, last_error="claude: 超时"
    )
    missed = schedule._new_record(
        datetime(2026, 12, 10, 23, 30, tzinfo=TZ), date(2026, 12, 10)
    )
    missed.update({"state": "missed_window", "last_error": "超出补跑窗口"})
    manual = _recent_manual_record()
    state = _empty_state_for_seed = schedule._empty_state()
    state["anchor"] = schedule._iso(datetime(2026, 12, 1, 0, 0, tzinfo=TZ))
    state["fingerprint"] = schedule.schedule_fingerprint(cfg)
    state["targets"] = {"2026-12-19": failed, "2026-12-10": missed}
    state["manual_records"] = [manual]
    schedule.save_state(state, now=datetime(2026, 12, 23, 10, 0, tzinfo=TZ))
    before_manual = schedule.load_state()["manual_records"]
    monkeypatch.setattr(schedule, "uninstall", lambda **kw: True)

    args = _parse(["schedule", "remove"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已移除定时任务" in out
    assert "旧执行记录已归档 2 条" in out
    assert "规划起点已重置" in out
    assert "立即运行记录保留" in out
    assert schedule.load_schedule() is None
    saved = schedule.load_state()
    assert saved["targets"] == {}
    assert saved["anchor"] == ""
    assert saved["fingerprint"] == ""
    assert len(saved["archived_targets"]) == 2
    assert saved["manual_records"] == before_manual

    args = _parse(["schedule", "history", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["records"] == []
    assert payload["archived_total"] == 2
    assert {item["target"] for item in payload["archived_records"]} == {
        "2026-12-19",
        "2026-12-10",
    }
    assert all(
        item["archive_reason"] == "schedule_remove"
        for item in payload["archived_records"]
    )
    assert payload["manual_total"] == 1

    args = _parse(["schedule", "history"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已归档（移除前）" in out
    assert "2026-12-19" in out
    assert "只读" in out
    assert "sift schedule retry" not in out

    args = _parse(["schedule", "show"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已归档（移除前）执行记录 2 条" in out


def test_cli_schedule_remove_resets_anchor_without_targets(
    sched_env, monkeypatch, capsys
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    _seed_state(cfg, anchor=datetime(2026, 12, 1, 0, 0, tzinfo=TZ))
    monkeypatch.setattr(schedule, "uninstall", lambda **kw: True)

    args = _parse(["schedule", "remove"])
    args.func(args)
    out = capsys.readouterr().out
    assert "已移除定时任务" in out
    assert "规划起点已重置" in out
    assert "没有可移除" not in out
    saved = schedule.load_state()
    assert saved["targets"] == {}
    assert saved["anchor"] == ""
    assert saved["archived_targets"] == []


def test_cli_schedule_remove_resets_state_even_without_config(
    sched_env, monkeypatch, capsys
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    record = _failed_reuse_record(date(2026, 12, 19), sources={"claude": "failed"})
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 1, 0, 0, tzinfo=TZ),
        targets={"2026-12-19": record},
    )
    monkeypatch.setattr(schedule, "uninstall", lambda **kw: False)

    args = _parse(["schedule", "remove"])
    args.func(args)
    out = capsys.readouterr().out
    assert "旧执行记录已归档 1 条" in out
    assert "没有可移除" not in out
    saved = schedule.load_state()
    assert saved["targets"] == {}
    assert len(saved["archived_targets"]) == 1


def test_remove_then_rebuild_same_config_resets_plan_window(
    sched_env, monkeypatch, capsys
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    failed = _failed_reuse_record(
        date(2026, 12, 18), sources={"claude": "failed"}, last_error="claude: 超时"
    )
    failed["auto_attempts"] = 2
    missed = schedule._new_record(
        datetime(2026, 12, 1, 23, 30, tzinfo=TZ), date(2026, 12, 1)
    )
    missed.update({"state": "missed_window", "last_error": "超出补跑窗口"})
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(datetime(2026, 12, 1, 0, 0, tzinfo=TZ))
    state["fingerprint"] = schedule.schedule_fingerprint(cfg)
    state["targets"] = {"2026-12-18": failed, "2026-12-01": missed}
    schedule.save_state(state, now=datetime(2026, 12, 23, 9, 0, tzinfo=TZ))
    _patch_schedule_cli(monkeypatch)

    args = _parse(["schedule", "remove"])
    args.func(args)
    capsys.readouterr()
    args = _parse(["schedule", "set", "--time", "23:30", "--target", "today", "--sources", "claude"])
    args.func(args)
    capsys.readouterr()
    _set_config_mtime(datetime(2026, 12, 23, 9, 0, tzinfo=TZ))
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    rebuilt = schedule.load_schedule()

    early = schedule.run_tick(
        rebuilt, now=datetime(2026, 12, 23, 10, 0, tzinfo=TZ), emit=lambda _: None
    )
    assert early.due == []
    assert calls == []
    saved = schedule.load_state()
    assert saved["targets"] == {}
    assert not any(
        item.get("state") == "missed_window" for item in saved["targets"].values()
    )
    assert {item["target"] for item in saved["archived_targets"]} == {
        "2026-12-18",
        "2026-12-01",
    }

    due = schedule.run_tick(
        rebuilt, now=datetime(2026, 12, 23, 23, 35, tzinfo=TZ), emit=lambda _: None
    )
    assert due.exit_code == 0
    assert [(call["day"], call["trigger"]) for call in calls] == [
        (date(2026, 12, 23), schedule.TRIGGER_SCHEDULED)
    ]
    saved = schedule.load_state()
    assert saved["targets"]["2026-12-23"]["state"] == "ok"
    assert {item["target"] for item in saved["archived_targets"]} == {
        "2026-12-18",
        "2026-12-01",
    }


def test_rebuild_same_day_not_suppressed_by_archived_ok_record(
    sched_env, monkeypatch, capsys
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    today = date(2026, 12, 23)
    ok = schedule._new_record(datetime(2026, 12, 23, 23, 30, tzinfo=TZ), today)
    ok.update(
        {
            "state": "ok",
            "auto_attempts": 1,
            "attempts_total": 1,
            "updated_at": schedule._iso(datetime(2026, 12, 23, 23, 40, tzinfo=TZ)),
        }
    )
    ok["history"] = [
        {
            "started_at": schedule._iso(datetime(2026, 12, 23, 23, 30, tzinfo=TZ)),
            "finished_at": schedule._iso(datetime(2026, 12, 23, 23, 40, tzinfo=TZ)),
            "trigger": schedule.TRIGGER_SCHEDULED,
            "exit_code": 0,
            "sources": {"claude": "ok"},
            "reused_sources": [],
            "digest_status": "ok",
            "compile_status": "ok",
            "errors": [],
        }
    ]
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 1, 0, 0, tzinfo=TZ),
        targets={"2026-12-23": ok},
    )
    _patch_schedule_cli(monkeypatch)

    args = _parse(["schedule", "remove"])
    args.func(args)
    capsys.readouterr()
    args = _parse(["schedule", "set", "--time", "23:30", "--target", "today", "--sources", "claude"])
    args.func(args)
    capsys.readouterr()
    _set_config_mtime(datetime(2026, 12, 23, 9, 0, tzinfo=TZ))
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))

    tick = schedule.run_tick(
        schedule.load_schedule(),
        now=datetime(2026, 12, 23, 23, 35, tzinfo=TZ),
        emit=lambda _: None,
    )

    assert tick.exit_code == 0
    assert [call["day"] for call in calls] == [date(2026, 12, 23)]
    saved = schedule.load_state()
    assert saved["targets"]["2026-12-23"]["state"] == "ok"
    assert saved["archived_targets"][0]["target"] == "2026-12-23"
    assert saved["archived_targets"][0]["state"] == "ok"


def test_cli_schedule_set_fallback_resets_when_config_missing(
    sched_env, monkeypatch, capsys
):
    old = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(old)
    record = _failed_reuse_record(date(2026, 12, 19), sources={"claude": "failed"})
    _seed_state(
        old,
        anchor=datetime(2026, 12, 1, 0, 0, tzinfo=TZ),
        targets={"2026-12-19": record},
    )
    schedule.delete_schedule_config()
    _patch_schedule_cli(monkeypatch)

    args = _parse(["schedule", "set", "--time", "23:30", "--target", "today", "--sources", "claude"])
    args.func(args)
    out = capsys.readouterr().out
    assert "旧执行记录已归档 1 条" in out
    assert "规划起点已重置" in out
    saved = schedule.load_state()
    assert saved["targets"] == {}
    assert saved["anchor"] == ""
    assert len(saved["archived_targets"]) == 1
    assert saved["archived_targets"][0]["archive_reason"] == "config_recreated"
    assert schedule.load_schedule() is not None

    _set_config_mtime(datetime(2026, 12, 23, 9, 0, tzinfo=TZ))
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    tick = schedule.run_tick(
        schedule.load_schedule(),
        now=datetime(2026, 12, 23, 10, 0, tzinfo=TZ),
        emit=lambda _: None,
    )
    assert tick.due == []
    assert calls == []
    saved = schedule.load_state()
    assert saved["targets"] == {}
    assert len(saved["archived_targets"]) == 1


def test_cli_schedule_set_dry_run_does_not_reset_old_state(
    sched_env, monkeypatch, capsys
):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    record = _failed_reuse_record(date(2026, 12, 19), sources={"claude": "failed"})
    _seed_state(
        cfg,
        anchor=datetime(2026, 12, 1, 0, 0, tzinfo=TZ),
        targets={"2026-12-19": record},
    )
    state_path = schedule.schedule_state_path()
    before = state_path.read_bytes()
    _patch_schedule_cli(monkeypatch)

    args = _parse(
        ["schedule", "set", "--time", "23:30", "--sources", "claude", "--dry-run"]
    )
    args.func(args)
    capsys.readouterr()
    assert state_path.read_bytes() == before
    assert schedule.load_schedule() is None


def test_cli_schedule_set_existing_config_does_not_archive(
    sched_env, monkeypatch, capsys
):
    old = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(old)
    record = _failed_reuse_record(date(2026, 12, 19), sources={"claude": "failed"})
    record["auto_attempts"] = 2
    _seed_state(
        old,
        anchor=datetime(2026, 12, 1, 0, 0, tzinfo=TZ),
        targets={"2026-12-19": record},
    )
    before = schedule.load_state()
    _patch_schedule_cli(monkeypatch)

    args = _parse(["schedule", "set", "--time", "08:00"])
    args.func(args)
    capsys.readouterr()
    saved = schedule.load_state()
    assert saved["archived_targets"] == []
    assert saved["targets"].keys() == {"2026-12-19"}
    assert saved["anchor"] == before["anchor"]

    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    now = datetime(2026, 12, 23, 10, 0, tzinfo=TZ)
    tick = schedule.run_tick(schedule.load_schedule(), now=now, emit=lambda _: None)
    assert tick.due == []
    saved = schedule.load_state()
    assert saved["archived_targets"] == []
    assert saved["targets"].keys() == {"2026-12-19"}
    assert saved["anchor"] == schedule._iso(now)


def test_archived_targets_trim_retention_and_limit(sched_env):
    cfg = schedule.Schedule(time="23:30", sources=("claude",))
    now = datetime(2026, 12, 23, 11, 0, tzinfo=TZ)
    archived = []
    for index in range(schedule.ARCHIVED_TARGETS_MAX):
        record = schedule._new_record(
            datetime(2026, 1, 1, 23, 30, tzinfo=TZ), date(2026, 1, 1)
        )
        record["target"] = f"2026-01-{index:04d}"
        record["state"] = "ok"
        record["archived_at"] = "2026-12-22T10:00:00+08:00"
        record["archive_reason"] = "schedule_remove"
        archived.append(record)
    expired = schedule._new_record(
        datetime(2026, 10, 1, 23, 30, tzinfo=TZ), date(2026, 10, 1)
    )
    expired.update(
        {
            "target": "2026-10-01",
            "state": "failed",
            "archived_at": "2026-10-02T10:00:00+08:00",
            "archive_reason": "schedule_remove",
        }
    )
    archived.append(expired)
    active = schedule._new_record(
        datetime(2026, 12, 23, 23, 30, tzinfo=TZ), date(2026, 12, 23)
    )
    raw_state = {
        "version": schedule.STATE_VERSION,
        "fingerprint": schedule.schedule_fingerprint(cfg),
        "anchor": schedule._iso(datetime(2026, 12, 1, 0, 0, tzinfo=TZ)),
        "targets": {"2026-12-23": active},
        "archived_targets": archived,
        "last_success": None,
        "last_catchup": None,
        "manual_records": [],
    }
    path = schedule.schedule_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw_state, ensure_ascii=False), encoding="utf-8")

    summary = schedule.archive_and_reset_planning_state(now=now)

    assert summary["changed"] is True
    assert summary["archived_count"] == 1
    saved = schedule.load_state()
    records = saved["archived_targets"]
    assert len(records) == schedule.ARCHIVED_TARGETS_MAX
    assert summary["archived_total"] == schedule.ARCHIVED_TARGETS_MAX
    targets = {item["target"] for item in records}
    assert "2026-12-23" in targets
    assert "2026-01-0000" not in targets
    assert "2026-01-0001" in targets
    assert "2026-10-01" not in targets


def test_archived_records_skip_corrupt_entries_and_old_state_compat(sched_env):
    valid = schedule._new_record(
        datetime(2026, 12, 1, 23, 30, tzinfo=TZ), date(2026, 12, 1)
    )
    valid.update(
        {
            "target": "2026-12-01",
            "state": "missed_window",
            "last_error": "超出补跑窗口",
            "archived_at": "2026-12-22T10:00:00+08:00",
            "archive_reason": "schedule_remove",
        }
    )
    raw_state = {
        "version": schedule.STATE_VERSION,
        "fingerprint": "",
        "anchor": "",
        "targets": {},
        "archived_targets": [
            "坏条目",
            {"foo": "bar"},
            valid,
            {"target": "2026-12-02", "state": "failed", "archived_at": 123},
        ],
        "manual_records": [],
    }
    path = schedule.schedule_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw_state, ensure_ascii=False), encoding="utf-8")

    state = schedule.load_state()
    assert {item["target"] for item in state["archived_targets"]} == {
        "2026-12-02",
        "2026-12-01",
    }
    records = schedule.history_payload()["archived_records"]
    assert [item["target"] for item in records] == ["2026-12-02", "2026-12-01"]
    assert records[0]["archived_at"] == ""
    assert records[1]["last_error"] == "超出补跑窗口"
    assert schedule.status_payload()["archived_records"] == records

    legacy = {
        "version": schedule.STATE_VERSION,
        "fingerprint": "",
        "anchor": "",
        "targets": {},
        "manual_records": [],
    }
    path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
    loaded = schedule.load_state()
    assert loaded["archived_targets"] == []
    assert schedule.history_payload()["archived_records"] == []


# ---------------------------------------------------------------- IDEA-0024 公共操作锁


def test_run_tick_busy_keeps_state_and_logs_timestamp(sched_env, monkeypatch, capsys):
    import re

    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 0, 0, tzinfo=TZ))
    state_path = schedule.schedule_state_path()
    before_state = state_path.read_bytes()
    last_run_path = schedule.schedule_last_run_path()
    calls = []
    monkeypatch.setattr(schedule, "run_scheduled", _fake_ok(calls))
    args = _parse(["schedule", "run"])

    with schedule.schedule_lock() as acquired:
        assert acquired is True
        # 非 TTY（capsys）也必须把带时间戳的跳过日志打到 stdout，退出码 0
        args.func(args)
        out = capsys.readouterr().out
        assert re.search(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]", out)
        assert "跳过本次触发" in out
    assert state_path.read_bytes() == before_state
    assert not last_run_path.exists()
    assert calls == []

    # 直接调用 run_tick 同样返回 busy=True / due=[]，不读写状态
    with schedule.schedule_lock():
        lines = []
        tick = schedule.run_tick(
            cfg, now=datetime(2026, 12, 19, 23, 35, tzinfo=TZ), emit=lines.append
        )
    assert tick.busy is True
    assert tick.due == []
    assert state_path.read_bytes() == before_state
    assert any("跳过本次触发" in line for line in lines)
    assert calls == []

    # 释放后下一次 tick 正常执行并记录
    tick = schedule.run_tick(cfg, now=datetime(2026, 12, 19, 23, 35, tzinfo=TZ), emit=lambda _: None)
    assert tick.busy is False
    assert tick.exit_code == 0
    assert [item["day"] for item in calls] == [date(2026, 12, 19)]
    assert state_path.read_bytes() != before_state


def test_manual_schedule_entries_busy_exit_5_without_writes(sched_env, monkeypatch, capsys):
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)
    _seed_state(cfg, anchor=datetime(2026, 12, 19, 0, 0, tzinfo=TZ))
    state_path = schedule.schedule_state_path()
    before_state = state_path.read_bytes()
    calls = []
    real_run_scheduled = schedule.run_scheduled
    fake_run = _fake_ok(calls)
    monkeypatch.setattr(schedule, "run_scheduled", fake_run)

    with schedule.schedule_lock() as acquired:
        assert acquired is True
        for argv in [
            ["schedule", "run", "--now"],
            ["schedule", "run", "--date", "2026-12-23"],
            ["schedule", "retry", "2026-12-23"],
        ]:
            args = _parse(argv)
            with pytest.raises(SystemExit) as excinfo:
                args.func(args)
            assert excinfo.value.code == 5
            assert "已有任务正在运行，请稍后再试" in capsys.readouterr().err
            assert state_path.read_bytes() == before_state
        assert calls == []

        # 持锁期间 dry-run 不取锁，仍可正常预览
        monkeypatch.setattr(schedule, "run_scheduled", real_run_scheduled)
        args = _parse(["schedule", "run", "--date", "2026-12-23", "--dry-run"])
        args.func(args)
        preview = capsys.readouterr().out
        assert "summarize --source claude" in preview
        assert state_path.read_bytes() == before_state
        monkeypatch.setattr(schedule, "run_scheduled", fake_run)

    # 释放锁后 --now 成功并留下手动记录
    def final_run(cfg_arg, *, day=None, **kwargs):
        calls.append({"day": day or date(2026, 12, 23), "kwargs": kwargs})
        return schedule.RunResult(
            day=day or date(2026, 12, 23), target=cfg_arg.target, exit_code=0
        )

    monkeypatch.setattr(schedule, "run_scheduled", final_run)
    args = _parse(["schedule", "run", "--now"])
    args.func(args)
    assert len(calls) == 1
    assert len(schedule.load_state()["manual_records"]) == 1


def test_schedule_lock_system_error_raises_schedule_error(sched_env, monkeypatch):
    from chatsift import locking

    cfg = schedule.Schedule(time="23:30", sources=("claude",))

    def broken_lock(**kwargs):
        raise locking.OperationLockError("权限不足")

    monkeypatch.setattr(schedule, "schedule_lock", broken_lock)
    with pytest.raises(schedule.ScheduleError, match="无法获取执行锁"):
        schedule.run_tick(cfg, now=datetime(2026, 12, 23, 12, 0, tzinfo=TZ), emit=lambda _: None)
    with pytest.raises(schedule.ScheduleError, match="无法获取执行锁"):
        schedule.retry_target(
            cfg, date(2026, 12, 23), now=datetime(2026, 12, 23, 12, 0, tzinfo=TZ), emit=lambda _: None
        )
    with pytest.raises(schedule.ScheduleError, match="无法获取执行锁"):
        schedule.run_now(cfg, now=datetime(2026, 12, 23, 12, 0, tzinfo=TZ), emit=lambda _: None)


# ---------------------------------------------------------------- macOS 后台通知唤醒旁路


def _write_notifications_pref(enabled, *, sched_env, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(sched_env / "config"))
    path = schedule.notifications_preference_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if enabled is None:
        path.write_text("{}", encoding="utf-8")
    elif enabled == "corrupt":
        path.write_text("{not-json", encoding="utf-8")
    elif enabled == "string":
        path.write_text('{"version": 1, "enabled": "true"}', encoding="utf-8")
    else:
        path.write_text(json.dumps({"version": 1, "enabled": enabled}), encoding="utf-8")
    return path


def _arm_macos_wake(monkeypatch):
    calls = []

    def runner(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(schedule, "_macos_notify_wake_platform", lambda: "darwin")
    monkeypatch.setattr(schedule, "_macos_notify_wake_stdout_is_tty", lambda: False)
    monkeypatch.delenv("CHATSIFT_NO_MACOS_NOTIFY_WAKE", raising=False)
    monkeypatch.setattr(schedule.subprocess, "run", runner)
    return calls


def test_macos_notify_wake_runs_fixed_open_command_when_enabled(sched_env, monkeypatch):
    _write_notifications_pref(True, sched_env=sched_env, monkeypatch=monkeypatch)
    calls = _arm_macos_wake(monkeypatch)
    assert schedule._maybe_macos_notify_wake() is True
    assert calls == [["/usr/bin/open", "-g", "-j", "chatsift://schedule/result"]]


@pytest.mark.parametrize("pref", [False, None, "corrupt", "string"])
def test_macos_notify_wake_fails_closed_for_missing_or_disabled_preference(
    sched_env, monkeypatch, pref
):
    _write_notifications_pref(pref, sched_env=sched_env, monkeypatch=monkeypatch)
    calls = _arm_macos_wake(monkeypatch)
    assert schedule._maybe_macos_notify_wake() is False
    assert calls == []


def test_macos_notify_wake_preference_missing_file_is_disabled(sched_env, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(sched_env / "config"))
    calls = _arm_macos_wake(monkeypatch)
    assert not schedule.notifications_preference_path().exists()
    assert schedule._maybe_macos_notify_wake() is False
    assert calls == []


def test_macos_notify_wake_skips_app_child_env_tty_and_other_platform(sched_env, monkeypatch):
    _write_notifications_pref(True, sched_env=sched_env, monkeypatch=monkeypatch)
    calls = _arm_macos_wake(monkeypatch)
    monkeypatch.setenv("CHATSIFT_NO_MACOS_NOTIFY_WAKE", "1")
    assert schedule._maybe_macos_notify_wake() is False
    assert calls == []

    monkeypatch.delenv("CHATSIFT_NO_MACOS_NOTIFY_WAKE", raising=False)
    monkeypatch.setattr(schedule, "_macos_notify_wake_platform", lambda: "linux")
    assert schedule._maybe_macos_notify_wake() is False
    assert calls == []

    monkeypatch.setattr(schedule, "_macos_notify_wake_platform", lambda: "darwin")
    monkeypatch.setattr(schedule, "_macos_notify_wake_stdout_is_tty", lambda: True)
    assert schedule._maybe_macos_notify_wake() is False
    assert calls == []


def test_macos_notify_wake_swallows_runner_errors_and_timeouts(sched_env, monkeypatch):
    _write_notifications_pref(True, sched_env=sched_env, monkeypatch=monkeypatch)
    _arm_macos_wake(monkeypatch)

    def timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 1.5)

    monkeypatch.setattr(schedule.subprocess, "run", timeout)
    assert schedule._maybe_macos_notify_wake() is False

    def broken(argv, **kwargs):
        raise OSError("open missing")

    monkeypatch.setattr(schedule.subprocess, "run", broken)
    assert schedule._maybe_macos_notify_wake() is False


def test_record_last_run_wakes_only_after_successful_save(sched_env, monkeypatch):
    _write_notifications_pref(True, sched_env=sched_env, monkeypatch=monkeypatch)
    calls = _arm_macos_wake(monkeypatch)
    result = schedule.RunResult(day=date(2026, 12, 23), target="today", exit_code=0)
    emitted = []
    ok = schedule._record_last_run(
        result,
        started_at=datetime(2026, 12, 23, 23, 30, tzinfo=TZ),
        finished_at=datetime(2026, 12, 23, 23, 31, tzinfo=TZ),
        emit=emitted.append,
    )
    assert ok is True
    assert calls == [["/usr/bin/open", "-g", "-j", "chatsift://schedule/result"]]
    assert emitted == []

    calls.clear()

    def fail_save(payload):
        raise OSError("disk full")

    monkeypatch.setattr(schedule, "save_last_run", fail_save)
    ok = schedule._record_last_run(
        result,
        started_at=datetime(2026, 12, 23, 23, 30, tzinfo=TZ),
        finished_at=datetime(2026, 12, 23, 23, 31, tzinfo=TZ),
        emit=emitted.append,
    )
    assert ok is False
    assert calls == []
    assert any("最近执行摘要写入失败" in line for line in emitted)


def test_run_scheduled_wakes_after_summary_but_not_dry_run(sched_env, monkeypatch):
    _write_notifications_pref(True, sched_env=sched_env, monkeypatch=monkeypatch)
    calls = _arm_macos_wake(monkeypatch)
    monkeypatch.setattr(
        schedule,
        "_run_scheduled_impl",
        lambda cfg, *, result, **kwargs: result,
    )

    cfg = schedule.Schedule(
        time="23:30", target=schedule.TARGET_TODAY, sources=("claude",), pipeline=False
    )
    schedule.run_scheduled(
        cfg,
        day=date(2026, 12, 23),
        now=datetime(2026, 12, 23, 23, 30, tzinfo=TZ),
        dry_run=True,
        emit=lambda _: None,
    )
    assert calls == []
    assert not schedule.schedule_last_run_path().exists()

    schedule.run_scheduled(
        cfg,
        day=date(2026, 12, 23),
        now=datetime(2026, 12, 23, 23, 30, tzinfo=TZ),
        dry_run=False,
        emit=lambda _: None,
    )
    assert calls == [["/usr/bin/open", "-g", "-j", "chatsift://schedule/result"]]
    assert schedule.schedule_last_run_path().exists()


def test_macos_notify_wake_failure_does_not_change_output_or_exit_code(sched_env, monkeypatch, capsys):
    _write_notifications_pref(True, sched_env=sched_env, monkeypatch=monkeypatch)
    _arm_macos_wake(monkeypatch)

    def broken(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 1.5)

    monkeypatch.setattr(schedule.subprocess, "run", broken)
    monkeypatch.setattr(schedule, "plan_commands", lambda cfg, day, skip_sources=None: [])
    monkeypatch.setattr(schedule, "_run_scheduled_impl", lambda *a, **k: schedule.RunResult(
        day=date(2026, 12, 23), target=schedule.TARGET_TODAY, exit_code=0
    ))
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    result = schedule.run_scheduled(
        cfg,
        day=date(2026, 12, 23),
        now=datetime(2026, 12, 23, 23, 30, tzinfo=TZ),
        emit=lambda _: None,
    )
    captured = capsys.readouterr()
    assert result.exit_code == 0
    assert captured.out == ""
    assert captured.err == ""
    assert schedule.schedule_last_run_path().exists()


def test_cli_schedule_run_now_wakes_and_busy_or_no_due_does_not(
    sched_env, monkeypatch, capsys
):
    _write_notifications_pref(True, sched_env=sched_env, monkeypatch=monkeypatch)
    calls = _arm_macos_wake(monkeypatch)
    monkeypatch.setattr(
        schedule,
        "plan_commands",
        lambda cfg, day, skip_sources=None: [],
    )
    monkeypatch.setattr(schedule, "_run_scheduled_impl", lambda *a, **k: schedule.RunResult(
        day=date(2026, 12, 23), target=schedule.TARGET_TODAY, exit_code=0
    ))
    cfg = schedule.Schedule(time="23:30", target=schedule.TARGET_TODAY, sources=("claude",))
    schedule.save_schedule(cfg)

    args = _parse(["schedule", "run", "--now"])
    args.func(args)
    capsys.readouterr()
    assert calls == [["/usr/bin/open", "-g", "-j", "chatsift://schedule/result"]]

    # 无 due 的心跳 tick 不写摘要，因此也不唤醒。
    calls.clear()
    _seed_state(cfg, anchor=datetime(2026, 12, 23, 0, 0, tzinfo=TZ))
    tick = schedule.run_tick(
        cfg,
        now=datetime(2026, 12, 23, 12, 0, tzinfo=TZ),
        emit=lambda _: None,
    )
    assert tick.due == []
    assert calls == []

    # 忙碌同样不执行、不写摘要、不唤醒。
    with schedule.schedule_lock() as acquired:
        assert acquired is True
        args = _parse(["schedule", "run", "--now"])
        with pytest.raises(SystemExit) as excinfo:
            args.func(args)
        assert excinfo.value.code == 5
        capsys.readouterr()
    assert calls == []

    # dry-run 不写摘要、不唤醒。
    before = schedule.schedule_last_run_path().read_bytes()
    args = _parse(["schedule", "run", "--date", "2026-12-23", "--dry-run"])
    args.func(args)
    capsys.readouterr()
    assert calls == []
    assert schedule.schedule_last_run_path().read_bytes() == before
