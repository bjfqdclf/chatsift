"""失败留档：把报错原文写进知识库 ``outputs/logs/<日期>.log``。"""

import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from chatsift import runlog

TZ = ZoneInfo("Asia/Shanghai")
MOMENT = datetime(2026, 12, 13, 0, 21, 7, tzinfo=TZ)


@pytest.fixture
def kb(tmp_path, monkeypatch):
    """知识库目录（新布局），返回它的路径。"""
    monkeypatch.setenv("SIFT_KB_DIR", str(tmp_path))
    return tmp_path


def test_record_writes_entry_under_outputs_logs(kb):
    path = runlog.record(
        "digest",
        ["--date", "2026-12-12"],
        "调用大模型失败：连不上 https://example.com",
        code=1,
        now=MOMENT,
    )

    assert path == kb / "outputs" / "logs" / "2026-12-13.log"
    text = path.read_text(encoding="utf-8")
    assert "2026-12-13 00:21:07 +0800" in text
    assert "sift digest --date 2026-12-12" in text
    assert "exit 1" in text
    assert "  调用大模型失败：连不上 https://example.com" in text


def test_record_keeps_multiple_entries_and_traceback(kb):
    runlog.record("digest", [], "第一次失败", code=1, now=MOMENT)
    runlog.record(
        "compile",
        ["--date", "2026-12-12"],
        "KeyError: 'wiki'",
        code=1,
        traceback_text="Traceback (most recent call last):\n  File \"x.py\", line 1",
        now=MOMENT,
    )

    text = (kb / "outputs" / "logs" / "2026-12-13.log").read_text(encoding="utf-8")
    assert text.count("## 2026-12-13 00:21:07 +0800") == 2
    assert "第一次失败" in text
    assert "  | Traceback (most recent call last):" in text
    assert "  |   File \"x.py\", line 1" in text


def test_record_masks_api_key(kb):
    path = runlog.record(
        "model",
        ["set", "--api-key", "sk-1234567890abcdef", "--base-url", "https://x/v1"],
        "401 Unauthorized",
        now=MOMENT,
    )

    text = path.read_text(encoding="utf-8")
    assert "sk-1234567890abcdef" not in text
    assert "sk-…cdef" in text
    assert "https://x/v1" in text


def test_record_trims_when_too_large(kb, monkeypatch):
    monkeypatch.setattr(runlog, "MAX_BYTES", 200)
    path = runlog.log_path(MOMENT.date(), now=MOMENT)
    path.parent.mkdir(parents=True)
    path.write_text("\n".join(f"旧记录 {index}" for index in range(200)), encoding="utf-8")
    assert path.stat().st_size > 200

    runlog.record("digest", [], "新失败", now=MOMENT)

    text = path.read_text(encoding="utf-8")
    assert "新失败" in text
    assert path.stat().st_size < 200 + 300


def test_record_returns_none_when_unwritable(kb):
    blocker = kb / "outputs" / "logs"
    blocker.parent.mkdir(parents=True)
    blocker.write_text("不是目录", encoding="utf-8")

    assert runlog.record("digest", [], "失败", now=MOMENT) is None


def test_logs_fall_back_to_user_config_when_no_kb(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

    path = runlog.log_path(MOMENT.date(), now=MOMENT)

    assert path == tmp_path / "chatsift" / "logs" / "2026-12-13.log"


def test_cli_failure_is_logged(kb, monkeypatch, capsys):
    from chatsift.cli import main

    monkeypatch.setattr(sys, "argv", ["sift", "digest", "--date", "2026-01-01"])

    with pytest.raises(SystemExit) as excinfo:
        main()

    assert str(excinfo.value) == "2026-01-01 没有可汇总的笔记：先让 agent 总结当天内容"
    log = runlog.log_path()
    assert log.is_file()
    text = log.read_text(encoding="utf-8")
    assert "sift digest --date 2026-01-01" in text
    assert "sift digest digest" not in text
    assert "2026-01-01 没有可汇总的笔记" in text
    assert "报错原文已写入" in capsys.readouterr().err


def test_cli_empty_source_is_not_a_failure(kb, monkeypatch):
    from chatsift import summarize
    from chatsift.cli import main

    def boom(*args, **kwargs):
        raise summarize.EmptySourceError("当天没有对话记录")

    monkeypatch.setattr(summarize, "summarize", boom)
    monkeypatch.setattr(
        sys, "argv", ["sift", "summarize", "--source", "codex", "--date", "2026-01-01"]
    )

    with pytest.raises(SystemExit) as excinfo:
        main()

    assert excinfo.value.code == 3
    assert not runlog.log_path().exists()


def test_cli_unexpected_exception_logs_traceback(kb, monkeypatch):
    from chatsift import digest
    from chatsift.cli import main

    def boom(*args, **kwargs):
        raise KeyError("wiki")

    monkeypatch.setattr(digest, "digest", boom)
    monkeypatch.setattr(sys, "argv", ["sift", "digest", "--date", "2026-01-01"])

    with pytest.raises(KeyError):
        main()

    text = runlog.log_path().read_text(encoding="utf-8")
    assert "KeyError: 'wiki'" in text
    assert "Traceback (most recent call last):" in text
