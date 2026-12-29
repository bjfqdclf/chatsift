"""IDEA-0045 轻量关联：hook 记录 ↔ 有会话但无笔记（只读、不输出正文）。"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from chatsift import collect, session_audit

SENTINEL = "SECRET_SESSION_BODY_0045"


def test_sessions_without_notes_reports_recent_pairs_only(monkeypatch):
    now = datetime(2026, 12, 29, 18, 0, 0).astimezone()
    entries = [
        {
            "at": (now - timedelta(hours=1)).isoformat(timespec="seconds"),
            "source": "claude",
            "result": "written",
            "day": "2026-12-29",
        },
        {
            "at": (now - timedelta(days=1)).isoformat(timespec="seconds"),
            "source": "codex",
            "result": "skipped_not_summary",
        },
        {
            "at": (now - timedelta(days=20)).isoformat(timespec="seconds"),
            "source": "claude",
            "result": "written",
            "day": (now - timedelta(days=20)).date().isoformat(),
        },
        {
            "at": now.isoformat(timespec="seconds"),
            "source": "unknown",
            "result": "error",
        },
    ]
    calls: list[tuple[str, date]] = []
    notes = {(date(2026, 12, 29), "claude")}

    def extractor(source, day, **kwargs):
        calls.append((source, day))
        return collect.Materials(
            source=source,
            day=day,
            text=SENTINEL if source == "codex" else "",
            files=1,
            user_messages=1,
        )

    monkeypatch.setattr(
        session_audit, "_has_note", lambda day, source: (day, source) in notes
    )
    monkeypatch.setattr(session_audit.exclusions, "load_rules", lambda: None)
    result = session_audit.sessions_without_notes(
        entries, now=now, extractor=extractor, rules=None
    )
    assert calls == [("codex", (now - timedelta(days=1)).date())]
    assert result == [
        {
            "day": (now - timedelta(days=1)).date().isoformat(),
            "source": "codex",
            "materials_chars": len(SENTINEL),
        }
    ]
    assert SENTINEL not in json.dumps(result, ensure_ascii=False)


def test_sessions_without_notes_skips_empty_errors_and_blank(monkeypatch):
    now = datetime(2026, 12, 29, 18, 0, 0).astimezone()
    entries = [
        {
            "at": now.isoformat(timespec="seconds"),
            "source": "claude",
            "result": "written",
            "day": "2026-12-29",
        },
        {
            "at": now.isoformat(timespec="seconds"),
            "source": "codex",
            "result": "written",
            "day": "2026-12-29",
        },
    ]
    monkeypatch.setattr(session_audit, "_has_note", lambda day, source: False)
    monkeypatch.setattr(session_audit.exclusions, "load_rules", lambda: None)

    def extractor(source, day, **kwargs):
        if source == "claude":
            raise OSError("boom")
        return collect.Materials(source=source, day=day, text="   ", files=1)

    assert session_audit.sessions_without_notes(entries, now=now, extractor=extractor) == []
    assert session_audit.sessions_without_notes([], now=now, extractor=extractor) == []
