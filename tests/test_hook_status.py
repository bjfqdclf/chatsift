"""hook 运行记录核心测试：schema、权限、容错、裁剪、开关与统计。"""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timedelta

import pytest

from chatsift import config, hook_status

SENTINEL = "SECRET_BODY_SENTINEL_0052"
RAW_PROJECT = "/Users/tester/private/SecretProjectName_0052"


def _target(tmp_path):
    path = tmp_path / "config" / "chatsift" / "hook-status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _iso(delta_days: int = 0) -> str:
    return (datetime.now().astimezone() + timedelta(days=delta_days)).isoformat(
        timespec="seconds"
    )


def test_hook_status_path_follows_xdg_and_default(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert config.hook_status_path() == tmp_path / "xdg" / "chatsift" / "hook-status.json"

    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert (
        config.hook_status_path()
        == tmp_path / "home" / ".config" / "chatsift" / "hook-status.json"
    )


def test_record_writes_valid_json_0600_and_hides_raw_path(tmp_path, monkeypatch):
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _target(tmp_path)

    hook_status.record(
        "written",
        source="claude",
        day="2026-11-30",
        project_path=RAW_PROJECT,
        path=path,
    )

    assert path.is_file()
    mode = stat.S_IMODE(path.stat().st_mode)
    assert mode == 0o600
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert len(data["entries"]) == 1
    entry = data["entries"][0]
    assert set(entry) <= {"at", "source", "result", "day", "project"}
    assert entry["source"] == "claude"
    assert entry["result"] == "written"
    assert entry["day"] == "2026-11-30"
    assert len(entry["project"]) == 8
    int(entry["project"], 16)
    assert entry["project"] == hook_status.project_hash(RAW_PROJECT)

    text = path.read_text(encoding="utf-8")
    assert RAW_PROJECT not in text
    assert "SecretProjectName" not in text
    assert SENTINEL not in text
    assert "。" not in text

    read = hook_status.read(path)
    assert read == {"version": 1, "entries": data["entries"], "corrupt": False}


def test_record_missing_dir_and_readonly_dir_never_raise(tmp_path, monkeypatch):
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    missing = tmp_path / "no-such-dir" / "hook-status.json"
    hook_status.record("written", source="claude", path=missing)
    assert not missing.exists()
    assert not missing.parent.exists()

    path = _target(tmp_path)
    path.parent.chmod(0o500)
    try:
        hook_status.record("written", source="claude", path=path)
        assert not path.exists()
    finally:
        path.parent.chmod(0o700)


def test_record_swallows_write_failure(tmp_path, monkeypatch):
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _target(tmp_path)
    monkeypatch.setattr(
        hook_status.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("disk"))
    )
    hook_status.record("written", source="claude", path=path)
    assert not path.exists()
    assert not [p for p in path.parent.iterdir() if p.name.startswith(".hook-status.")]


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        json.dumps({"version": 2, "entries": []}),
        json.dumps({"version": "1", "entries": []}),
        json.dumps([]),
        json.dumps({"version": 1, "entries": "nope"}),
        json.dumps({"version": 1, "entries": [{"source": "claude", "result": "written"}]}),
        json.dumps(
            {
                "version": 1,
                "entries": [
                    {"at": _iso(), "source": "claude", "result": "not_a_result"}
                ],
            }
        ),
    ],
)
def test_read_corrupt_cases_return_empty_entries(tmp_path, content):
    path = tmp_path / "hook-status.json"
    path.write_text(content, encoding="utf-8")
    data = hook_status.read(path)
    assert data == {"version": 1, "entries": [], "corrupt": True}


def test_read_missing_file_is_not_corrupt(tmp_path):
    assert hook_status.read(tmp_path / "missing.json") == {
        "version": 1,
        "entries": [],
        "corrupt": False,
    }


def test_read_ignores_unknown_fields_and_keeps_optional_fields(tmp_path):
    path = tmp_path / "hook-status.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "entries": [
                    {
                        "at": "2026-12-29T16:40:12+08:00",
                        "source": "claude",
                        "result": "written",
                        "day": "2026-12-29",
                        "project": "3f9a1c2e",
                        "extra": "SHOULD_NOT_LEAK",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    data = hook_status.read(path)
    assert data["corrupt"] is False
    assert data["entries"] == [
        {
            "at": "2026-12-29T16:40:12+08:00",
            "source": "claude",
            "result": "written",
            "day": "2026-12-29",
            "project": "3f9a1c2e",
        }
    ]
    summary = hook_status.summarize(data["entries"])
    assert "extra" not in json.dumps(summary, ensure_ascii=False)
    assert "SHOULD_NOT_LEAK" not in json.dumps(summary, ensure_ascii=False)


def test_record_rebuilds_corrupt_file_and_ignores_bad_entries(tmp_path, monkeypatch):
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _target(tmp_path)
    path.write_text("{broken", encoding="utf-8")
    hook_status.record("written", source="claude", day="2026-12-29", path=path)
    data = hook_status.read(path)
    assert data["corrupt"] is False
    assert len(data["entries"]) == 1
    assert data["entries"][0]["result"] == "written"

    mixed = {
        "version": 1,
        "entries": [
            {"at": _iso(), "source": "claude", "result": "written"},
            {"source": "claude", "result": "written"},
        ],
    }
    path.write_text(json.dumps(mixed), encoding="utf-8")
    hook_status.record("skipped_no_text", source="codex", path=path)
    entries = hook_status.read(path)["entries"]
    assert [e["result"] for e in entries] == ["written", "skipped_no_text"]


def test_invalid_result_becomes_error_and_source_normalizes(tmp_path, monkeypatch):
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _target(tmp_path)
    hook_status.record("weird", source="  Claude ", path=path)
    hook_status.record("written", source="unknown-agent", path=path)
    entries = hook_status.read(path)["entries"]
    assert entries[0]["result"] == "error"
    assert entries[0]["source"] == "claude"
    assert entries[1]["source"] == "unknown"


def test_global_cap_60_to_50_preserves_order(tmp_path, monkeypatch):
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _target(tmp_path)
    sources = ["claude", "codex", "opencode", "gemini", "antigravity", "unknown"]
    for index in range(60):
        hook_status.record(
            "skipped_not_summary",
            source=sources[index % len(sources)],
            project_path=f"/tmp/proj-{index}",
            path=path,
        )
    entries = hook_status.read(path)["entries"]
    assert len(entries) == hook_status.MAX_ENTRIES == 50
    expected = [hook_status.project_hash(f"/tmp/proj-{i}") for i in range(10, 60)]
    assert [entry["project"] for entry in entries] == expected


def test_per_source_cap_30_to_20(tmp_path, monkeypatch):
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _target(tmp_path)
    for index in range(30):
        hook_status.record(
            "written",
            source="claude",
            project_path=f"/tmp/same-{index}",
            path=path,
        )
    entries = hook_status.read(path)["entries"]
    assert len(entries) == hook_status.MAX_PER_SOURCE == 20
    expected = [hook_status.project_hash(f"/tmp/same-{i}") for i in range(10, 30)]
    assert [entry["project"] for entry in entries] == expected


def test_entries_older_than_30_days_pruned_on_next_record(tmp_path, monkeypatch):
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _target(tmp_path)
    old_at = _iso(-31)
    fresh_at = _iso(-1)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "entries": [
                    {"at": old_at, "source": "claude", "result": "written"},
                    {"at": fresh_at, "source": "codex", "result": "written"},
                ],
            }
        ),
        encoding="utf-8",
    )
    hook_status.record("skipped_no_text", source="claude", path=path)
    entries = hook_status.read(path)["entries"]
    assert all(entry["at"] != old_at for entry in entries)
    assert entries[0]["at"] == fresh_at
    assert entries[-1]["result"] == "skipped_no_text"


@pytest.mark.parametrize("value", ["0", "false", "FALSE", " off ", "No"])
def test_is_enabled_disabled_values(monkeypatch, value):
    monkeypatch.setenv("SIFT_HOOK_STATUS", value)
    assert not hook_status.is_enabled()
    assert not hook_status.is_enabled({"SIFT_HOOK_STATUS": value})


@pytest.mark.parametrize("value", [None, "1", "true", "ON", "yes", "maybe", ""])
def test_is_enabled_enabled_values(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    else:
        monkeypatch.setenv("SIFT_HOOK_STATUS", value)
    assert hook_status.is_enabled()
    env = {} if value is None else {"SIFT_HOOK_STATUS": value}
    assert hook_status.is_enabled(env)


def test_disabled_record_does_not_create_file(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_HOOK_STATUS", "0")
    path = _target(tmp_path)
    hook_status.record("written", source="claude", path=path)
    assert not path.exists()


def test_clear_existing_missing_and_error(tmp_path):
    path = tmp_path / "hook-status.json"
    assert hook_status.clear(path) is False
    path.write_text("{}", encoding="utf-8")
    assert hook_status.clear(path) is True
    assert not path.exists()
    path.mkdir()
    assert hook_status.clear(path) is False


def test_summarize_last_counts_and_sources():
    entries = [
        {"at": "2026-12-29T10:00:00+08:00", "source": "claude", "result": "written", "day": "2026-12-29"},
        {"at": "2026-12-29T11:00:00+08:00", "source": "codex", "result": "skipped_not_summary"},
        {"at": "2026-12-29T12:00:00+08:00", "source": "claude", "result": "failed_write", "day": "2026-12-28"},
        {"at": "2026-12-29T13:00:00+08:00", "source": "claude", "result": "skipped_no_text", "extra": SENTINEL},
    ]
    summary = hook_status.summarize(entries)
    assert summary["total"] == 4
    assert list(summary["counts"]) == list(hook_status.RESULTS)
    assert summary["counts"]["written"] == 1
    assert summary["counts"]["skipped_not_summary"] == 1
    assert summary["counts"]["failed_write"] == 1
    assert summary["counts"]["skipped_no_text"] == 1
    assert summary["counts"]["skipped_internal"] == 0
    assert summary["counts"]["skipped_excluded"] == 0
    assert summary["counts"]["skipped_invalid_config"] == 0
    assert summary["counts"]["error"] == 0
    assert summary["last"] == {
        "at": "2026-12-29T13:00:00+08:00",
        "source": "claude",
        "result": "skipped_no_text",
    }
    assert summary["sources"]["claude"]["result"] == "skipped_no_text"
    assert summary["sources"]["claude"]["at"] == "2026-12-29T13:00:00+08:00"
    assert summary["sources"]["codex"]["result"] == "skipped_not_summary"
    assert SENTINEL not in json.dumps(summary, ensure_ascii=False)

    empty = hook_status.summarize([])
    assert empty["total"] == 0
    assert empty["last"] is None
    assert empty["sources"] == {}
    assert all(value == 0 for value in empty["counts"].values())


def test_record_file_stays_bounded_and_utf8(tmp_path, monkeypatch):
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _target(tmp_path)
    for index in range(120):
        hook_status.record(
            "skipped_not_summary",
            source=("claude", "codex", "opencode", "gemini", "antigravity")[index % 5],
            project_path=f"/tmp/p-{index}",
            path=path,
        )
    raw = path.read_bytes()
    raw.decode("utf-8")
    assert path.stat().st_size <= 16 * 1024
    assert len(hook_status.read(path)["entries"]) <= hook_status.MAX_ENTRIES
    assert os.stat(path).st_mode & 0o777 == 0o600


def test_parse_since_accepts_relative_and_iso(monkeypatch):
    from datetime import datetime

    base = datetime(2026, 12, 29, 12, 0, 0).astimezone()
    assert hook_status.parse_since("30m", now=base) == base - timedelta(minutes=30)
    assert hook_status.parse_since("2h", now=base) == base - timedelta(hours=2)
    assert hook_status.parse_since("7d", now=base) == base - timedelta(days=7)
    assert hook_status.parse_since("1w", now=base) == base - timedelta(weeks=1)
    explicit = hook_status.parse_since("2026-12-29T08:30:00+08:00")
    assert explicit.isoformat() == "2026-12-29T08:30:00+08:00"
    day = hook_status.parse_since("2026-12-29")
    assert day.date().isoformat() == "2026-12-29"
    for bad in ("", "nope", "2026-13-40", "5x"):
        try:
            hook_status.parse_since(bad)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {bad!r}")


def test_filter_entries_by_since_source_and_result():
    entries = [
        {
            "at": "2026-12-29T10:00:00+08:00",
            "source": "claude",
            "result": "written",
            "day": "2026-12-29",
            "project": "3f9a1c2e",
            "extra": "drop-me",
        },
        {
            "at": "2026-12-29T11:00:00+08:00",
            "source": "codex",
            "result": "skipped_not_summary",
        },
        {
            "at": "2026-12-28T10:00:00+08:00",
            "source": "claude",
            "result": "failed_write",
        },
        {"source": "claude", "result": "written"},
    ]
    since = hook_status.parse_since("2026-12-29T00:00:00+08:00")
    assert [
        entry["result"]
        for entry in hook_status.filter_entries(
            entries, since=since, sources=["claude"], results=["written"]
        )
    ] == ["written"]
    filtered = hook_status.filter_entries(entries, sources=["claude"])
    assert [entry["result"] for entry in filtered] == ["written", "failed_write"]
    assert "extra" not in filtered[0]
    assert filtered[0]["project"] == "3f9a1c2e"
    assert hook_status.filter_entries(entries, results=["failed_write"]) == [
        {"at": "2026-12-28T10:00:00+08:00", "source": "claude", "result": "failed_write"}
    ]
    assert hook_status.filter_entries(entries, since=since, results=["error"]) == []
