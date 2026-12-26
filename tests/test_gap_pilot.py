"""本地检索缺口试点记录器测试（IDEA-0021，FR-01～FR-10）。"""

from __future__ import annotations

import hashlib
import json
import stat
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from chatsift import gap_pilot, locking, search as search_mod

TZ = ZoneInfo("Asia/Shanghai")


@pytest.fixture(autouse=True)
def _clear_cache():
    search_mod.clear_cache()
    yield
    search_mod.clear_cache()


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _snapshot(root: Path) -> dict[str, tuple[int, int, str]]:
    """记录目录树下全部普通文件的相对路径、大小、mtime 与内容摘要。"""
    if not root.exists():
        return {}
    snap: dict[str, tuple[int, int, str]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        info = path.stat()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        snap[path.relative_to(root).as_posix()] = (
            info.st_size,
            info.st_mtime_ns,
            digest,
        )
    return snap


def _tree_hashes(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _setup(tmp_path: Path, monkeypatch, *, knowledge: bool = True) -> Path:
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("NO_COLOR", "1")
    home = tmp_path / "home"
    base = home / "chatsift-knowledge"
    if knowledge:
        monkeypatch.setenv("SIFT_HOME", str(home))
        _write(
            base / "wiki" / "concepts" / "git-worktree.md",
            "---\ntitle: Git Worktree\ntype: concept\nupdated: 2026-12-05\n---\n\n"
            "用 git worktree 管理多分支，涉及 sharedword 和中文检索词。\n",
        )
        _write(
            base / "wiki" / "sources" / "2026-12-01.md",
            "---\ntitle: 来源页\nupdated: 2026-12-01\n---\n\ndailyonlyword 日汇总。\n",
        )
        _write(
            base / "raw" / "sessions" / "2026-12-01" / "claude.md",
            "---\ntitle: 会话\nupdated: 2026-12-01\n---\n\ndailyonlyword 会话内容。\n",
        )
        _write(
            base / "raw" / "todo" / "2026-12-02.md",
            "---\nupdated: 2026-12-02\n---\n\n- [ ] dailyonlyword 待办 搜索 git 配置\n",
        )
        (base / "raw" / "notes").mkdir(parents=True, exist_ok=True)
        _write(base / "raw" / "articles" / "keep.md", "manual article\n")
        _write(base / "wiki" / "index.md", "# index\n")
    return base


def _inject_events(rows: list[dict], *, raw_lines: list[str] | None = None) -> Path:
    folder = gap_pilot.gap_pilot_dir()
    folder.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    if raw_lines:
        lines.extend(raw_lines)
    path = gap_pilot.events_path()
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path


def _event(day: str, topic: str, scope: str = "wiki", daily_hit=None) -> dict:
    return {
        "schema_version": 1,
        "day": day,
        "topic": topic,
        "scope": scope,
        "daily_hit": daily_hit,
    }


def _inject_daily(data: dict[str, dict[str, int]]) -> Path:
    folder = gap_pilot.gap_pilot_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = gap_pilot.daily_path()
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _enable() -> None:
    gap_pilot.enable()


# ---------------------------------------------------------------------------
# FR-05 规范化与去标识化
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Git 推送", "git 推送"),
        ("  Git   推送  ", "git 推送"),
        ("中文 English 混合", "中文 english 混合"),
        ('  "git push"  ', "git push"),
        ("git\n\tpush\x00 推送", "git push 推送"),
        ("git推送", "git推送"),
        ("https://example.com/a?b=1 部署失败", "部署失败"),
        ("www.example.com 登录失败", "登录失败"),
        ("/Users/alice/project/secret.md 部署报错", "部署报错"),
        ("C:\\Users\\alice\\secret.txt 报错", "报错"),
        ("~/notes/private.md 部署", "部署"),
        ("../secret/config 配置", "配置"),
        ("foo/bar.py 启动失败", "启动失败"),
        ("config.yaml 读取失败", "读取失败"),
        ("联系 alice@example.com 登录失败", "联系 登录失败"),
        ("10.0.0.1 连接超时", "连接超时"),
        ("192.168.1.10:8080 超时", "超时"),
        ("2001:db8::1 超时", "超时"),
        ("uuid 550e8400-e29b-41d4-a716-446655440000 报错", "uuid 报错"),
        ("部署, 报错；排查", "部署 报错 排查"),
        ("长" * 100, "长" * 64),
        ("sk-abc123def456 报错", None),
        ("帮我查 ghp_abcdefghijklmnopqrstuvwxyz", None),
        ("AKIAIOSFODNN7EXAMPLE", None),
        ("Bearer abcdef123456", None),
        ("0123456789abcdef0123456789abcdef", None),
        ("Q2hhbmdlVGhpc0xvbmdCYXNlNjRTdHJpbmc=", None),
        ("password=abcdef 登录", None),
        ("api_key:xyz 报错", None),
        ("!!! --- 。。。", None),
        ("。。。", None),
        ("a", None),
        ("12345", None),
        ("42 42", None),
        ("", None),
        ("   ", None),
        ("/Users/alice/only-path.md", None),
        ("alice@example.com 10.0.0.1", None),
        (None, None),
    ],
)
def test_normalize_topic_parameterized(raw, expected):
    assert gap_pilot.normalize_topic(raw) == expected


def test_normalize_topic_keeps_readable_and_bounded():
    raw = "  Git   推送 /Users/alice/secret.md https://example.com/x "
    topic = gap_pilot.normalize_topic(raw)
    assert topic == "git 推送"
    assert len(topic) <= gap_pilot.MAX_TOPIC_CHARS
    assert "\n" not in topic
    assert "secret" not in topic and "http" not in topic
    long_topic = gap_pilot.normalize_topic("abc " + "长" * 100)
    assert long_topic is not None
    assert len(long_topic) <= gap_pilot.MAX_TOPIC_CHARS


# ---------------------------------------------------------------------------
# FR-01 enable 只写开关配置
# ---------------------------------------------------------------------------


def test_enable_writes_only_switch_config_with_permissions(tmp_path, monkeypatch):
    base = _setup(tmp_path, monkeypatch)
    before = _tree_hashes(base)
    xdg = tmp_path / "xdg"

    cfg = gap_pilot.enable(now=datetime(2026, 12, 24, 9, 0, tzinfo=TZ))

    assert cfg == {"schema_version": 1, "enabled": True, "enabled_on": "2026-12-24"}
    folder = gap_pilot.gap_pilot_dir()
    assert folder == xdg / "chatsift" / "gap-pilot"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    cfg_path = gap_pilot.config_path()
    assert stat.S_IMODE(cfg_path.stat().st_mode) == 0o600
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert data == {"schema_version": 1, "enabled": True, "enabled_on": "2026-12-24"}
    assert sorted(path.name for path in folder.iterdir()) == ["config.json"]
    assert not gap_pilot.events_path().exists()
    assert not gap_pilot.daily_path().exists()
    assert not (xdg / "chatsift" / ".env").exists()
    assert _tree_hashes(base) == before

    # 再次 enable 按 PRD 写入当天启用日期
    cfg2 = gap_pilot.enable(now=datetime(2026, 12, 25, 9, 0, tzinfo=TZ))
    assert cfg2["enabled_on"] == "2026-12-25"
    # 已存在且可写但权限过宽的目录会被收紧到 0700
    folder.chmod(0o755)
    gap_pilot.enable(now=datetime(2026, 12, 26, 9, 0, tzinfo=TZ))
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_enable_failure_reports_error_and_stays_disabled(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    folder = gap_pilot.gap_pilot_dir()
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o500)
    try:
        with pytest.raises(OSError):
            gap_pilot.enable()
        assert not gap_pilot.config_path().exists()
        assert gap_pilot.is_enabled() is False
    finally:
        folder.chmod(0o700)


def test_cli_enable_prints_authorization_and_writes_only_config(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    base = _setup(tmp_path, monkeypatch)
    before = _tree_hashes(base)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "enable"])
    cli.main()
    out = capsys.readouterr().out
    assert "sift search" in out
    assert "14" in out
    assert "disable" in out and "clear" in out
    assert "MCP" in out
    assert "原始查询" in out
    assert str(gap_pilot.gap_pilot_dir()) in out
    assert stat.S_IMODE(gap_pilot.config_path().stat().st_mode) == 0o600
    assert sorted(p.name for p in gap_pilot.gap_pilot_dir().iterdir()) == ["config.json"]
    assert _tree_hashes(base) == before

    # 写配置失败：报错非零且保持未开启
    monkeypatch.setattr(gap_pilot, "_atomic_write", lambda *a, **k: (_ for _ in ()).throw(OSError("denied")))
    gap_pilot.config_path().unlink()
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "enable"])
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code != 0
    assert "无法开启" in capsys.readouterr().err
    assert gap_pilot.is_enabled() is False


# ---------------------------------------------------------------------------
# FR-02 默认关闭：零写入、输出不变
# ---------------------------------------------------------------------------


def test_disabled_search_writes_nothing_and_output_unchanged(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    base = _setup(tmp_path, monkeypatch)
    kb_before = _snapshot(base)
    xdg = tmp_path / "xdg"
    outputs: list[str] = []
    for idx, (query, scope) in enumerate(
        [
            ("git worktree", "wiki"),
            ("git", "all"),
            ("dailyonlyword", "daily"),
            ("", "wiki"),
            ("   ", "all"),
            ("zzz-not-found", "wiki"),
            ("git", "all"),
        ]
    ):
        argv = ["sift", "search", query, "--scope", scope, "--json"]
        if idx == 6:
            argv.append("--limit=1")
        monkeypatch.setattr(cli.sys, "argv", argv)
        cli.main()
        captured = capsys.readouterr()
        outputs.append(captured.out)
        assert captured.err == ""
        assert not (xdg / "chatsift" / "gap-pilot").exists()
        assert _snapshot(base) == kb_before
    # 与公开 search() 契约逐字节一致（单对象 JSON，无新字段）
    payload = json.loads(outputs[0])
    assert payload == search_mod.search("git worktree", scope="wiki")

    # 人类可读输出同样不变
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz-not-found"])
    cli.main()
    assert "没有找到与「zzz-not-found」相关的内容。" in capsys.readouterr().out
    assert not (xdg / "chatsift" / "gap-pilot").exists()


def test_disabled_search_ignores_corrupt_pilot_files(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    base = _setup(tmp_path, monkeypatch)
    _enable()
    gap_pilot.disable()
    gap_pilot.config_path().write_text("{bad json", encoding="utf-8")
    gap_pilot.events_path().write_text("not-json\n", encoding="utf-8")
    kb_before = _tree_hashes(base)
    pilot_before = _snapshot(gap_pilot.gap_pilot_dir())
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz", "--json"])
    cli.main()
    payload = json.loads(capsys.readouterr().out)
    assert payload["hits"] == []
    assert not gap_pilot.is_enabled()
    assert _tree_hashes(base) == kb_before
    assert _snapshot(gap_pilot.gap_pilot_dir()) == pilot_before


# ---------------------------------------------------------------------------
# FR-03 / FR-04 开启后的触发条件、计数与 meta
# ---------------------------------------------------------------------------


def test_enabled_wiki_miss_records_event_and_counts(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()
    ok = gap_pilot.record_search(
        "zzz-missing-topic", scope="wiki", wiki_hits=0, daily_hits=0
    )
    assert ok is True
    events = [
        json.loads(line)
        for line in gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    ]
    assert len(events) == 1
    event = events[0]
    assert set(event) == {"schema_version", "day", "topic", "scope", "daily_hit"}
    assert event["schema_version"] == 1
    assert event["topic"] == "zzz-missing-topic"
    assert event["scope"] == "wiki"
    assert event["daily_hit"] is None
    assert event["day"] == gap_pilot._today().isoformat()
    daily = json.loads(gap_pilot.daily_path().read_text(encoding="utf-8"))
    assert daily[event["day"]] == {"wiki_searches": 1, "wiki_misses": 1}


def test_enabled_cli_json_output_matches_disabled_bytes(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz-missing", "--scope", "wiki", "--json"])
    cli.main()
    disabled_out = capsys.readouterr().out
    _enable()
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz-missing", "--scope", "wiki", "--json"])
    cli.main()
    enabled_out = capsys.readouterr().out
    assert enabled_out == disabled_out
    payload = json.loads(enabled_out)
    assert set(payload) == {"query", "scope", "hits", "truncated"}
    events = gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    assert len(events) == 1
    assert json.loads(events[0])["topic"] == "zzz-missing"


def test_enabled_counts_and_all_scope_daily_hit_rules(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup(tmp_path, monkeypatch)
    _enable()

    # wiki 有命中：只计数，不写事件
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "git worktree", "--scope", "wiki", "--json"])
    cli.main()
    capsys.readouterr()
    daily = json.loads(gap_pilot.daily_path().read_text(encoding="utf-8"))
    today = gap_pilot._today().isoformat()
    assert daily[today] == {"wiki_searches": 1, "wiki_misses": 0}
    assert not gap_pilot.events_path().exists()

    # all 仅每日命中：事件 daily_hit=true
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "dailyonlyword", "--scope", "all", "--json"])
    cli.main()
    capsys.readouterr()
    events = [
        json.loads(line)
        for line in gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    ]
    assert events[-1]["topic"] == "dailyonlyword"
    assert events[-1]["scope"] == "all"
    assert events[-1]["daily_hit"] is True
    daily = json.loads(gap_pilot.daily_path().read_text(encoding="utf-8"))
    assert daily[today] == {"wiki_searches": 2, "wiki_misses": 1}

    # all 两路皆零：事件 daily_hit=false
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "nothing-anywhere", "--scope", "all", "--json"])
    cli.main()
    capsys.readouterr()
    events = [
        json.loads(line)
        for line in gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    ]
    assert events[-1]["topic"] == "nothing-anywhere"
    assert events[-1]["daily_hit"] is False
    daily = json.loads(gap_pilot.daily_path().read_text(encoding="utf-8"))
    assert daily[today] == {"wiki_searches": 3, "wiki_misses": 2}

    # all Wiki 有命中但 --limit 1 截断：仍视为有命中，不记事件
    count_before = len(events)
    monkeypatch.setattr(
        cli.sys, "argv", ["sift", "search", "git", "--scope", "all", "--limit", "1", "--json"]
    )
    cli.main()
    capsys.readouterr()
    events = [
        json.loads(line)
        for line in gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    ]
    assert len(events) == count_before
    daily = json.loads(gap_pilot.daily_path().read_text(encoding="utf-8"))
    assert daily[today] == {"wiki_searches": 4, "wiki_misses": 2}

    # daily 范围不读写试点数据
    before = _snapshot(gap_pilot.gap_pilot_dir())
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "dailyonlyword", "--scope", "daily", "--json"])
    cli.main()
    capsys.readouterr()
    assert _snapshot(gap_pilot.gap_pilot_dir()) == before


def test_enabled_blank_search_does_not_write(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()
    before = _snapshot(gap_pilot.gap_pilot_dir())
    assert gap_pilot.record_search("", scope="wiki", wiki_hits=0) is False
    assert gap_pilot.record_search("   ", scope="all", wiki_hits=0) is False
    assert _snapshot(gap_pilot.gap_pilot_dir()) == before


def test_record_search_swallows_errors_when_config_dir_readonly(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup(tmp_path, monkeypatch)
    _enable()
    folder = gap_pilot.gap_pilot_dir()
    folder.chmod(0o500)
    try:
        monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "zzz-readonly", "--scope", "wiki", "--json"])
        cli.main()
        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert payload["hits"] == []
        assert captured.err == ""
        assert not gap_pilot.events_path().exists()
    finally:
        folder.chmod(0o700)


def test_all_scope_truncated_wiki_hit_with_higher_daily_does_not_record_event(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    base = _setup(tmp_path, monkeypatch)
    _enable()
    _write(
        base / "wiki" / "concepts" / "other.md",
        "---\ntitle: Other\ntype: concept\nupdated: 2026-12-03\n---\n\n"
        "truncgap truncgap truncgap truncgap truncgap\n",
    )
    _write(
        base / "raw" / "todo" / "2026-12-03.md",
        "---\ntitle: truncgap\nupdated: 2026-12-03\n---\n\n"
        "# truncgap\n\ntruncgap truncgap truncgap truncgap truncgap\n",
    )
    payload, meta = search_mod.search_detailed("truncgap", scope="all", limit=1)
    assert len(payload["hits"]) == 1
    assert payload["hits"][0]["scope"] == "daily"
    assert payload["truncated"] is True
    assert meta["wiki_searched"] is True and meta["wiki_hits"] == 1
    assert meta["daily_hits"] == 1

    monkeypatch.setattr(
        cli.sys, "argv", ["sift", "search", "truncgap", "--scope", "all", "--limit", "1", "--json"]
    )
    cli.main()
    out = json.loads(capsys.readouterr().out)
    assert out["hits"][0]["scope"] == "daily"
    assert not gap_pilot.events_path().exists()
    daily = json.loads(gap_pilot.daily_path().read_text(encoding="utf-8"))
    today = gap_pilot._today().isoformat()
    assert daily[today] == {"wiki_searches": 1, "wiki_misses": 0}


def test_search_detailed_meta_uses_untruncated_counts(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    payload, meta = search_mod.search_detailed("git", scope="all", limit=1)
    assert len(payload["hits"]) == 1
    assert payload["truncated"] is True
    assert meta == {"wiki_searched": True, "wiki_hits": 1, "daily_hits": 1}

    payload, meta = search_mod.search_detailed("dailyonlyword", scope="all", limit=1)
    assert meta["wiki_searched"] is True
    assert meta["wiki_hits"] == 0
    assert meta["daily_hits"] >= 2
    assert payload["hits"]

    payload, meta = search_mod.search_detailed("git", scope="daily", limit=1)
    assert meta == {"wiki_searched": False, "wiki_hits": 0, "daily_hits": 1}

    payload, meta = search_mod.search_detailed("   ", scope="wiki")
    assert meta == {"wiki_searched": False, "wiki_hits": 0, "daily_hits": 0}

    # 公开 search 返回契约不变
    public = search_mod.search("git", scope="all", limit=1)
    assert set(public) == {"query", "scope", "hits", "truncated"}
    assert public["hits"] == search_mod.search_detailed("git", scope="all", limit=1)[0]["hits"]


def test_event_file_permissions_0600(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()
    gap_pilot.record_search("zzz-perm", scope="wiki", wiki_hits=0)
    for path in (
        gap_pilot.config_path(),
        gap_pilot.events_path(),
        gap_pilot.daily_path(),
        gap_pilot.lock_path(),
    ):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(gap_pilot.gap_pilot_dir().stat().st_mode) == 0o700


# ---------------------------------------------------------------------------
# FR-05 事件去标识化
# ---------------------------------------------------------------------------


def test_event_never_contains_raw_query_url_path_secret(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()

    query = "部署 /Users/alice/private/secret.md https://example.com/x?q=1 alice@example.com 10.0.0.1 失败"
    gap_pilot.record_search(query, scope="wiki", wiki_hits=0)
    text = gap_pilot.events_path().read_text(encoding="utf-8")
    event = json.loads(text.splitlines()[0])
    assert event["topic"] == "部署 失败"
    for forbidden in (
        query,
        "/Users/alice",
        "secret.md",
        "https://example.com",
        "alice@example.com",
        "10.0.0.1",
        "?q=1",
    ):
        assert forbidden not in text

    # 凭据类整条丢弃：不写事件，但匿名计数仍然记录这次零命中
    secret_query = "sk-abcdef1234567890 登录失败"
    assert gap_pilot.record_search(secret_query, scope="wiki", wiki_hits=0) is True
    text = gap_pilot.events_path().read_text(encoding="utf-8")
    assert "sk-abcdef" not in text
    assert len(text.splitlines()) == 1
    daily = json.loads(gap_pilot.daily_path().read_text(encoding="utf-8"))
    today = gap_pilot._today().isoformat()
    assert daily[today] == {"wiki_searches": 2, "wiki_misses": 2}


# ---------------------------------------------------------------------------
# FR-06 保留期、上限、坏行、清理失败
# ---------------------------------------------------------------------------


def test_retention_prunes_old_events_and_daily(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today()
    old_day = (today - timedelta(days=20)).isoformat()
    recent_day = (today - timedelta(days=2)).isoformat()
    _inject_events(
        [_event(old_day, "old-topic", "wiki", None), _event(recent_day, "recent-topic", "all", False)]
    )
    _inject_daily(
        {
            old_day: {"wiki_searches": 5, "wiki_misses": 4},
            recent_day: {"wiki_searches": 2, "wiki_misses": 1},
        }
    )
    # 只读报告已过滤过期数据
    report = gap_pilot.build_report(now=datetime.combine(today, datetime.min.time(), tzinfo=TZ), min_count=1)
    assert report["events"] == 1
    assert report["searches"] == 2 and report["misses"] == 1
    assert [item["topic"] for item in report["topics"]] == ["recent-topic"]
    # 原文件未改
    assert old_day in gap_pilot.events_path().read_text(encoding="utf-8")

    # 记录时清理过期事件与计数
    gap_pilot.record_search("fresh-topic", scope="wiki", wiki_hits=0)
    events = [
        json.loads(line)
        for line in gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    ]
    assert [item["topic"] for item in events] == ["recent-topic", "fresh-topic"]
    daily = json.loads(gap_pilot.daily_path().read_text(encoding="utf-8"))
    assert old_day not in daily
    assert recent_day in daily
    assert daily[today.isoformat()] == {"wiki_searches": 1, "wiki_misses": 1}


def test_max_events_trims_oldest(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()
    monkeypatch.setattr(gap_pilot, "MAX_EVENTS", 5)
    for index in range(7):
        assert gap_pilot.record_search(f"topic {index}", scope="wiki", wiki_hits=0)
    events = [
        json.loads(line)
        for line in gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    ]
    assert len(events) == 5
    assert [item["topic"] for item in events] == [f"topic {i}" for i in range(2, 7)]


def test_max_bytes_trims_oldest_and_respects_limit(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()
    monkeypatch.setattr(gap_pilot, "MAX_BYTES", 400)
    for index in range(8):
        assert gap_pilot.record_search(f"longtopic{index} " + "word " * 6, scope="wiki", wiki_hits=0)
        assert gap_pilot.events_path().stat().st_size <= 400
    events = [
        json.loads(line)
        for line in gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    ]
    assert 1 <= len(events) < 8
    assert events[-1]["topic"].startswith("longtopic7")
    assert all(not item["topic"].startswith("longtopic0") for item in events)


def test_second_write_failure_rolls_back_both_files(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today().isoformat()
    _inject_events([_event(today, "keep-topic")])
    _inject_daily({today: {"wiki_searches": 1, "wiki_misses": 1}})
    events_before = gap_pilot.events_path().read_bytes()
    daily_before = gap_pilot.daily_path().read_bytes()
    original = gap_pilot._atomic_write

    def fail_on_daily(path, text, **kwargs):
        if path == gap_pilot.daily_path():
            raise OSError("disk full")
        return original(path, text, **kwargs)

    monkeypatch.setattr(gap_pilot, "_atomic_write", fail_on_daily)
    assert gap_pilot.record_search("new-topic", scope="wiki", wiki_hits=0) is False
    assert gap_pilot.events_path().read_bytes() == events_before
    assert gap_pilot.daily_path().read_bytes() == daily_before


def test_confirm_idempotent_across_count_change_and_day(tmp_path, monkeypatch):
    base = _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today()
    day = today.isoformat()
    _inject_events([_event(day, "幂等 主题", "wiki", None), _event(day, "幂等 主题", "wiki", None)])
    first = gap_pilot.confirm("幂等 主题")
    first_text = Path(first["path"]).read_text(encoding="utf-8")
    assert first_text.count("- 幂等 主题（") == 1

    # 同日该主题又零命中一次：计数变为 3，再次确认不重复写行
    _inject_events(
        [
            _event(day, "幂等 主题", "wiki", None),
            _event(day, "幂等 主题", "wiki", None),
            _event(day, "幂等 主题", "all", False),
        ]
    )
    second = gap_pilot.confirm("幂等 主题")
    assert second["path"] == first["path"]
    assert second["appended"] is False
    assert Path(second["path"]).read_text(encoding="utf-8") == first_text
    assert not (base / "raw" / "notes" / f"search-gaps-{day}-2.md").exists()

    # 次日重复确认仍视为已确认，不产生新文件或重复行
    tomorrow = datetime(today.year, today.month, today.day, 9, tzinfo=TZ) + timedelta(days=1)
    third = gap_pilot.confirm("幂等 主题", now=tomorrow)
    assert third["path"] == first["path"]
    assert third["appended"] is False
    assert not (base / "raw" / "notes" / f"search-gaps-{tomorrow.date().isoformat()}.md").exists()
    assert Path(third["path"]).read_text(encoding="utf-8") == first_text


def test_bad_json_lines_are_skipped(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today().isoformat()
    _inject_events(
        [_event(today, "good-topic")],
        raw_lines=["{not json", json.dumps({"schema_version": 1, "day": today}), "", "[]"],
    )
    _inject_daily({today: {"wiki_searches": 3, "wiki_misses": 2}})
    report = gap_pilot.build_report(min_count=1)
    assert report["events"] == 1
    assert report["topics"][0]["topic"] == "good-topic"

    # 写入时清理坏行并保留有效事件
    gap_pilot.record_search("another-topic", scope="wiki", wiki_hits=0)
    lines = gap_pilot.events_path().read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert [json.loads(line)["topic"] for line in lines] == ["good-topic", "another-topic"]


def test_cleanup_failure_abandons_write_and_preserves_old_files(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today().isoformat()
    _inject_events([_event(today, "keep-topic")])
    _inject_daily({today: {"wiki_searches": 1, "wiki_misses": 1}})
    events_before = gap_pilot.events_path().read_bytes()
    daily_before = gap_pilot.daily_path().read_bytes()

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(gap_pilot, "_atomic_write", fail)
    assert gap_pilot.record_search("new-topic", scope="wiki", wiki_hits=0) is False
    assert gap_pilot.events_path().read_bytes() == events_before
    assert gap_pilot.daily_path().read_bytes() == daily_before


def test_corrupt_daily_and_corrupt_config_do_not_crash(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    folder = gap_pilot.gap_pilot_dir()
    folder.mkdir(parents=True, exist_ok=True)
    gap_pilot.config_path().write_text("{bad", encoding="utf-8")
    gap_pilot.daily_path().write_text("not json", encoding="utf-8")
    assert gap_pilot.is_enabled() is False
    st = gap_pilot.status()
    assert st["enabled"] is False
    assert st["events"] == 0
    assert st["wiki_searches"] == 0


# ---------------------------------------------------------------------------
# FR-07 status
# ---------------------------------------------------------------------------


def test_status_empty_and_no_kb_configured_is_readonly(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup(tmp_path, monkeypatch, knowledge=False)
    xdg = tmp_path / "xdg"
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "status", "--json"])
    cli.main()
    data = json.loads(capsys.readouterr().out)
    assert data["enabled"] is False
    assert data["enabled_on"] is None
    assert data["path"] == str(xdg / "chatsift" / "gap-pilot")
    assert data["events"] == 0
    assert data["first_day"] is None and data["last_day"] is None
    assert data["wiki_searches"] == 0 and data["wiki_misses"] == 0
    assert not (xdg / "chatsift" / "gap-pilot").exists()

    # 损坏配置：友好空态退出 0
    folder = gap_pilot.gap_pilot_dir()
    folder.mkdir(parents=True, exist_ok=True)
    gap_pilot.config_path().write_text("{corrupt", encoding="utf-8")
    before = _snapshot(folder)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "status"])
    cli.main()
    out = capsys.readouterr().out
    assert "未开启" in out
    assert "暂无记录" in out
    assert _snapshot(folder) == before

    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "status", "--json"])
    cli.main()
    data = json.loads(capsys.readouterr().out)
    assert data["enabled"] is False
    assert _snapshot(folder) == before


def test_status_reports_counts_without_topics_and_is_readonly(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today()
    day1 = (today - timedelta(days=2)).isoformat()
    day2 = today.isoformat()
    _inject_events([_event(day1, "秘密主题一"), _event(day2, "秘密主题二", "all", True)])
    _inject_daily(
        {
            day1: {"wiki_searches": 4, "wiki_misses": 3},
            day2: {"wiki_searches": 2, "wiki_misses": 1},
        }
    )
    before_pilot = _snapshot(gap_pilot.gap_pilot_dir())
    before_kb = _snapshot(tmp_path / "home" / "chatsift-knowledge")

    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "status", "--json"])
    cli.main()
    raw_json = capsys.readouterr().out
    data = json.loads(raw_json)
    assert data["enabled"] is True
    assert data["events"] == 2
    assert data["first_day"] == day1
    assert data["last_day"] == day2
    assert data["wiki_searches"] == 6
    assert data["wiki_misses"] == 4
    assert "秘密主题" not in raw_json

    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "status"])
    cli.main()
    human = capsys.readouterr().out
    assert "已开启" in human
    assert "秘密主题" not in human
    assert "6" in human and "4" in human
    assert _snapshot(gap_pilot.gap_pilot_dir()) == before_pilot
    assert _snapshot(tmp_path / "home" / "chatsift-knowledge") == before_kb


# ---------------------------------------------------------------------------
# FR-08 report
# ---------------------------------------------------------------------------


def test_report_threshold_sorting_fields_and_readonly(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today()
    d1 = (today - timedelta(days=4)).isoformat()
    d2 = (today - timedelta(days=2)).isoformat()
    d3 = (today - timedelta(days=1)).isoformat()
    rows = [
        _event(d1, "alpha", "wiki", None),
        _event(d2, "alpha", "all", True),
        _event(d3, "alpha", "all", False),
        _event(d2, "beta", "wiki", None),
        _event(d3, "beta", "all", True),
        _event(d3, "gamma", "wiki", None),
        # 次数相同、最近日期相同：按主题升序
        _event(d3, "same-b", "wiki", None),
        _event(d1, "same-b", "wiki", None),
        _event(d3, "same-a", "wiki", None),
        _event(d1, "same-a", "wiki", None),
    ]
    _inject_events(rows, raw_lines=["{bad json"])
    _inject_daily(
        {
            d1: {"wiki_searches": 2, "wiki_misses": 1},
            d2: {"wiki_searches": 3, "wiki_misses": 2},
            d3: {"wiki_searches": 5, "wiki_misses": 3},
        }
    )
    before_pilot = _snapshot(gap_pilot.gap_pilot_dir())
    before_kb = _snapshot(tmp_path / "home" / "chatsift-knowledge")

    report = gap_pilot.build_report()
    assert set(report) == {"window_days", "events", "searches", "misses", "miss_rate", "topics"}
    assert report["window_days"] == 14
    assert report["events"] == 10
    assert report["searches"] == 10 and report["misses"] == 6
    assert report["miss_rate"] == pytest.approx(0.6)
    topics = report["topics"]
    assert [item["topic"] for item in topics] == ["alpha", "beta", "same-a", "same-b"]
    alpha = topics[0]
    assert set(alpha) == {"topic", "count", "first_day", "last_day", "daily_hit_count", "scopes"}
    assert alpha["count"] == 3
    assert alpha["first_day"] == d1 and alpha["last_day"] == d3
    assert alpha["daily_hit_count"] == 1
    assert alpha["scopes"] == {"all": 2, "wiki": 1}
    assert topics[1]["daily_hit_count"] == 1

    one = gap_pilot.build_report(min_count=1)
    assert "gamma" in [item["topic"] for item in one["topics"]]
    # limit 夹取 1–100
    assert len(gap_pilot.build_report(min_count=1, limit=1)["topics"]) == 1
    assert len(gap_pilot.build_report(min_count=1, limit=0)["topics"]) == 1
    assert len(gap_pilot.build_report(min_count=1, limit=999)["topics"]) == 5
    with pytest.raises(gap_pilot.GapPilotError):
        gap_pilot.build_report(min_count=0)

    # 只读、不调用模型 / 网络，CLI --json 稳定字段
    import socket
    import subprocess
    import urllib.request

    from chatsift import api

    def forbidden(label):
        def _fail(*args, **kwargs):
            raise AssertionError(f"report must not call {label}")

        return _fail

    monkeypatch.setattr(subprocess, "Popen", forbidden("subprocess"))
    monkeypatch.setattr(subprocess, "run", forbidden("subprocess"))
    monkeypatch.setattr(socket.socket, "connect", forbidden("socket"))
    monkeypatch.setattr(urllib.request, "urlopen", forbidden("urlopen"))
    monkeypatch.setattr(api, "chat", forbidden("chat"))
    monkeypatch.setattr(api, "list_models", forbidden("list_models"))

    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "report", "--json", "--min-count", "1", "--limit", "2"])
    cli.main()
    out = capsys.readouterr().out
    data = json.loads(out)
    assert set(data) == {"window_days", "events", "searches", "misses", "miss_rate", "topics"}
    assert len(data["topics"]) == 2
    assert _snapshot(gap_pilot.gap_pilot_dir()) == before_pilot
    assert _snapshot(tmp_path / "home" / "chatsift-knowledge") == before_kb


def test_report_empty_state_and_illegal_args(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "report"])
    cli.main()
    out = capsys.readouterr().out
    assert "没有检索缺口记录" in out
    assert not gap_pilot.gap_pilot_dir().exists()

    _enable()
    gap_pilot.record_search("only-once", scope="wiki", wiki_hits=0)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "report"])
    cli.main()
    assert "没有出现次数 ≥ 2" in capsys.readouterr().out
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "report", "--min-count", "1"])
    cli.main()
    assert "only-once" in capsys.readouterr().out

    for argv in (
        ["sift", "gaps"],
        ["sift", "gaps", "report", "--min-count", "0"],
        ["sift", "gaps", "report", "--min-count", "-1"],
        ["sift", "gaps", "report", "--min-count", "abc"],
        ["sift", "gaps", "report", "--limit", "abc"],
    ):
        monkeypatch.setattr(cli.sys, "argv", argv)
        with pytest.raises(SystemExit) as excinfo:
            cli.main()
        assert excinfo.value.code == 2


# ---------------------------------------------------------------------------
# FR-09 confirm
# ---------------------------------------------------------------------------


def test_confirm_writes_clue_and_is_idempotent(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    base = _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today()
    d1 = (today - timedelta(days=2)).isoformat()
    d2 = (today - timedelta(days=1)).isoformat()
    _inject_events(
        [
            _event(d1, "部署 排查", "wiki", None),
            _event(d2, "部署 排查", "all", True),
            _event(d2, "另一个主题", "wiki", None),
        ]
    )
    before = _tree_hashes(base)

    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "confirm", "  部署   排查  "])
    cli.main()
    out = capsys.readouterr().out
    expected = base / "raw" / "notes" / f"search-gaps-{today.isoformat()}.md"
    assert str(expected) in out
    assert f"sift ingest raw/notes/search-gaps-{today.isoformat()}.md" in out
    assert expected.is_file()
    text = expected.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "tags: [search-gap]" in text
    assert f"updated: {today.isoformat()}" in text
    assert f"title: 检索缺口线索 {today.isoformat()}" in text
    assert "generator" not in text
    assert f"- 部署 排查（近 14 天未命中 2 次，最近 {d2}）" in text
    # 仅 raw/notes 新增这一个线索文件，其余 raw/ 与 wiki/ 哈希不变
    after = _tree_hashes(base)
    rel = expected.relative_to(base).as_posix()
    assert set(after) - set(before) == {rel}
    for key, digest in before.items():
        assert after[key] == digest

    # 重复确认幂等：不重复追加，退出 0
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "confirm", "部署 排查"])
    cli.main()
    assert "已存在" in capsys.readouterr().out
    text_again = expected.read_text(encoding="utf-8")
    assert text_again == text
    assert text_again.count("- 部署 排查（") == 1

    # 同一天另一候选追加到同一文件，不改其他文件
    _inject_events(
        [
            _event(d1, "部署 排查", "wiki", None),
            _event(d2, "部署 排查", "all", True),
            _event(d2, "另一个主题", "wiki", None),
            _event(d1, "另一个主题", "wiki", None),
        ]
    )
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "confirm", "另一个主题"])
    cli.main()
    text2 = expected.read_text(encoding="utf-8")
    assert text2.count("- ") == 2
    assert "- 另一个主题（近 14 天未命中 2 次，最近" in text2
    assert set(_tree_hashes(base)) - set(before) == {rel}


def test_confirm_conflict_uses_suffix_and_never_overwrites_manual_file(tmp_path, monkeypatch):
    base = _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today()
    day = today.isoformat()
    d2 = (today - timedelta(days=1)).isoformat()
    _inject_events(
        [_event(day, "冲突 主题", "wiki", None), _event(d2, "冲突 主题", "wiki", None)]
    )
    manual = base / "raw" / "notes" / f"search-gaps-{day}.md"
    manual.write_text("manual notes\n", encoding="utf-8")
    before = _tree_hashes(base)

    result = gap_pilot.confirm("冲突 主题")
    assert result["path"].endswith(f"search-gaps-{day}-2.md")
    assert result["created"] is True
    assert manual.read_text(encoding="utf-8") == "manual notes\n"
    suffix = Path(result["path"])
    assert suffix.is_file()
    text = suffix.read_text(encoding="utf-8")
    assert "- 冲突 主题（近 14 天未命中 2 次，最近" in text
    # 幂等再次确认仍落到 -2，不产生 -3
    again = gap_pilot.confirm("冲突 主题")
    assert again["path"] == result["path"]
    assert again["appended"] is False
    assert suffix.read_text(encoding="utf-8") == text
    assert not (base / "raw" / "notes" / f"search-gaps-{day}-3.md").exists()
    after = _tree_hashes(base)
    assert manual.relative_to(base).as_posix() in before
    assert after[manual.relative_to(base).as_posix()] == before[manual.relative_to(base).as_posix()]


def test_confirm_rejects_non_candidate_old_layout_and_unconfigured(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    base = _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today()
    day = today.isoformat()
    _inject_events([_event(day, "single-topic", "wiki", None)])
    before = _tree_hashes(base)

    for topic in ("single-topic", "never-seen", "sk-secret 主题", ""):
        monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "confirm", topic])
        with pytest.raises(SystemExit) as excinfo:
            cli.main()
        assert excinfo.value.code != 0
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "失败" in captured.err
    assert _tree_hashes(base) == before
    assert not (base / "outputs" / "logs").exists()

    # 旧布局：即使有候选也拒绝且不写文件
    _inject_events([_event(day, "old-layout", "wiki", None), _event(day, "old-layout", "wiki", None)])
    old_root = tmp_path / "legacy"
    _write(old_root / "keep.md", "legacy\n")
    before_old = _tree_hashes(old_root)
    monkeypatch.delenv("SIFT_HOME", raising=False)
    monkeypatch.setenv("SIFT_VAULT", str(old_root))
    with pytest.raises(gap_pilot.GapPilotError):
        gap_pilot.confirm("old-layout")
    assert _tree_hashes(old_root) == before_old
    assert not (old_root / "raw").exists()

    # 未配置知识库
    monkeypatch.delenv("SIFT_VAULT", raising=False)
    with pytest.raises(gap_pilot.GapPilotError):
        gap_pilot.confirm("old-layout")


def test_confirm_write_failure_does_not_create_file(tmp_path, monkeypatch):
    base = _setup(tmp_path, monkeypatch)
    _enable()
    today = gap_pilot._today()
    day = today.isoformat()
    _inject_events([_event(day, "write-fail", "wiki", None), _event(day, "write-fail", "wiki", None)])
    before = _tree_hashes(base)

    def fail(*args, **kwargs):
        raise OSError("readonly")

    monkeypatch.setattr(gap_pilot, "write_text_atomic", fail)
    with pytest.raises(gap_pilot.GapPilotError):
        gap_pilot.confirm("write-fail")
    assert _tree_hashes(base) == before

    # raw/notes 原本不存在时，写盘失败也不留下新建的空目录
    notes = base / "raw" / "notes"
    notes.rmdir()
    assert not notes.exists()
    with pytest.raises(gap_pilot.GapPilotError):
        gap_pilot.confirm("write-fail")
    assert not notes.exists()
    assert _tree_hashes(base) == before


# ---------------------------------------------------------------------------
# FR-10 disable / clear / 只读与锁 / MCP
# ---------------------------------------------------------------------------


def test_disable_without_config_writes_explicit_false_switch(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "disable"])
    cli.main()
    assert "已关闭" in capsys.readouterr().out
    folder = gap_pilot.gap_pilot_dir()
    assert sorted(path.name for path in folder.iterdir()) == ["config.json"]
    assert json.loads(gap_pilot.config_path().read_text(encoding="utf-8")) == {
        "schema_version": 1,
        "enabled": False,
        "enabled_on": None,
    }
    assert stat.S_IMODE(gap_pilot.config_path().stat().st_mode) == 0o600
    # 再次 disable 幂等不重复报错
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "disable"])
    cli.main()
    capsys.readouterr()


def test_disable_keeps_data_and_clear_preserves_switch_and_clues(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    base = _setup(tmp_path, monkeypatch)
    _enable()
    for _ in range(2):
        assert gap_pilot.record_search("keep-topic", scope="wiki", wiki_hits=0)
    clue = gap_pilot.confirm("keep-topic")
    clue_path = Path(clue["path"])
    assert clue_path.is_file()

    # disable 保留数据，之后搜索不新增
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "disable"])
    cli.main()
    assert "已关闭" in capsys.readouterr().out
    assert json.loads(gap_pilot.config_path().read_text(encoding="utf-8"))["enabled"] is False
    events_before = gap_pilot.events_path().read_bytes()
    daily_before = gap_pilot.daily_path().read_bytes()
    monkeypatch.setattr(cli.sys, "argv", ["sift", "search", "after-disable", "--scope", "wiki", "--json"])
    cli.main()
    capsys.readouterr()
    assert gap_pilot.events_path().read_bytes() == events_before
    assert gap_pilot.daily_path().read_bytes() == daily_before

    # disable 幂等
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "disable"])
    cli.main()
    assert "已关闭" in capsys.readouterr().out

    # 重新 enable 后可继续记录；clear 删除数据但保留开关与线索
    _enable()
    _write(gap_pilot.gap_pilot_dir() / "report-cache.json", "{}")
    before_kb = _tree_hashes(base)
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "clear"])
    cli.main()
    out = capsys.readouterr().out
    assert "已清除" in out
    assert not gap_pilot.events_path().exists()
    assert not gap_pilot.daily_path().exists()
    assert not (gap_pilot.gap_pilot_dir() / "report-cache.json").exists()
    assert gap_pilot.config_path().exists()
    assert gap_pilot.is_enabled() is True
    assert clue_path.is_file()
    assert _tree_hashes(base) == before_kb

    # clear 幂等退出 0
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "clear"])
    cli.main()
    out2 = capsys.readouterr().out
    assert "0 条" in out2 or "没有本地数据" in out2


def test_clear_error_reports_path_and_exit_nonzero(tmp_path, monkeypatch, capsys):
    from chatsift import cli

    _setup(tmp_path, monkeypatch)
    _enable()
    _inject_events([_event(gap_pilot._today().isoformat(), "topic")])
    monkeypatch.setattr(Path, "unlink", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError("denied")))
    monkeypatch.setattr(cli.sys, "argv", ["sift", "gaps", "clear"])
    with pytest.raises(SystemExit) as excinfo:
        cli.main()
    assert excinfo.value.code != 0
    err = capsys.readouterr().err
    assert "失败" in err and "events.jsonl" in err


def test_enabled_search_is_readonly_outside_pilot_and_works_with_operation_lock(
    tmp_path, monkeypatch, capsys
):
    from chatsift import cli

    base = _setup(tmp_path, monkeypatch)
    _enable()
    kb_before = _snapshot(base)  # 只允许 gap-pilot 写入，知识库整体不变
    with locking.operation_lock() as acquired:
        assert acquired is True
        for query in ("zzz-locked", "git worktree", "dailyonlyword"):
            monkeypatch.setattr(cli.sys, "argv", ["sift", "search", query, "--json"])
            cli.main()
            payload = json.loads(capsys.readouterr().out)
            assert set(payload) == {"query", "scope", "hits", "truncated"}
    assert gap_pilot.events_path().is_file()
    assert _snapshot(base) == kb_before
    assert not (base / "outputs" / "logs").exists()


def test_mcp_read_only_contract_unchanged(tmp_path):
    import anyio
    from mcp import Client

    from chatsift.mcp_server import create_server
    from chatsift.wiki_index import WikiIndex

    root = tmp_path / "wiki"
    _write(
        root / "concepts" / "x.md",
        "---\ntitle: X\ntype: concept\nupdated: 2026-12-01\n---\n\n内容\n",
    )

    async def run():
        async with Client(create_server(WikiIndex(root))) as client:
            tools = await client.list_tools()
            missing = await client.call_tool("wiki_search", {"query": "不存在的词"})
            return tools, missing

    tools, missing = anyio.run(run)
    names = {tool.name for tool in tools.tools}
    assert names == {
        "wiki_search",
        "wiki_read",
        "wiki_list",
        "wiki_links",
        "wiki_recent",
        "wiki_ingest_preview",
        "sift_todo_list",
        "sift_search",
    }
    for tool in tools.tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True
    text = "\n".join(item.text for item in missing.content if getattr(item, "type", "") == "text")
    assert "没有找到" in text
    assert not gap_pilot.gap_pilot_dir().exists()
