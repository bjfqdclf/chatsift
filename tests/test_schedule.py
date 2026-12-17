"""定时任务模块测试：日期解析、配置读写、系统调度命令生成、流水线执行与 CLI。"""

import json
import plistlib
import subprocess
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from chatsift import schedule

TZ = ZoneInfo("Asia/Shanghai")


@pytest.fixture
def sched_env(tmp_path, monkeypatch):
    """把用户配置与 HOME 指到临时目录，避免碰到真实定时任务。"""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("SIFT_HOME", raising=False)
    monkeypatch.setattr(schedule, "default_sources", lambda: ("codex",))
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
    assert data["RunAtLoad"] is False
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
    args = _parse(["schedule", "run", "--dry-run"])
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
    args = _parse(["schedule", "run"])
    with pytest.raises(SystemExit) as excinfo:
        args.func(args)
    assert excinfo.value.code == 1


def test_cli_schedule_run_converts_date_override(sched_env, monkeypatch):
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    seen = {}

    def fake_run(cfg, *, day=None, dry_run=False, emit=None):
        seen["day"] = day
        seen["dry_run"] = dry_run
        return schedule.RunResult(day=day, target=cfg.target)

    monkeypatch.setattr(schedule, "run_scheduled", fake_run)
    args = _parse(["schedule", "run", "--date", "2026-12-01", "--dry-run"])
    args.func(args)
    assert seen == {"day": date(2026, 12, 1), "dry_run": True}
