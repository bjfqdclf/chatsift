"""本地模型用量账本测试：按日 / 操作 / 模型聚合、脱敏、损坏容错与 CLI。"""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from chatsift import api, usage_log

TZ = ZoneInfo("Asia/Shanghai")


def _setup_vault(monkeypatch, tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    monkeypatch.setenv("SIFT_VAULT", str(vault))
    return vault


def test_record_writes_month_file_and_only_metadata(monkeypatch, tmp_path):
    vault = _setup_vault(monkeypatch, tmp_path)
    moment = datetime(2026, 12, 29, 10, 30, tzinfo=TZ)

    path = usage_log.record(
        "digest",
        "gpt-4o-mini",
        usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        duration_ms=1234,
        now=moment,
    )

    assert path == vault / "outputs" / "usage" / "2026-12.jsonl"
    data = json.loads(path.read_text(encoding="utf-8").strip())
    assert data["date"] == "2026-12-29"
    assert data["operation"] == "digest"
    assert data["model"] == "gpt-4o-mini"
    assert data["status"] == "ok"
    assert data["prompt_tokens"] == 100
    assert data["completion_tokens"] == 20
    assert data["total_tokens"] == 120
    assert data["duration_ms"] == 1234
    # 不记录正文 / Key / 提示词
    assert set(data) == {
        "timestamp", "date", "operation", "model", "status",
        "prompt_tokens", "completion_tokens", "total_tokens", "duration_ms",
    }


def test_record_without_usage_marks_unavailable(monkeypatch, tmp_path):
    _setup_vault(monkeypatch, tmp_path)

    path = usage_log.record("summarize", "claude", status="ok")

    entry = json.loads(path.read_text(encoding="utf-8"))
    assert entry["status"] == "unavailable"
    assert entry["prompt_tokens"] is None
    assert entry["total_tokens"] is None


def test_record_falls_back_to_user_config_without_vault(monkeypatch, tmp_path):
    monkeypatch.delenv("SIFT_VAULT", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))

    path = usage_log.record("compile", "m", usage={"total_tokens": 5})

    assert path == tmp_path / "cfg" / "chatsift" / "usage" / "2026-12.jsonl" or path.parent == tmp_path / "cfg" / "chatsift" / "usage"


def test_record_never_raises_on_bad_location(monkeypatch, tmp_path):
    # 路径被文件占用，写入失败也要静默吞掉
    blocker = tmp_path / "vault"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("SIFT_VAULT", str(blocker))

    assert usage_log.record("digest", "m", usage={"total_tokens": 1}) is None


def test_records_filters_and_skips_corrupt_lines(monkeypatch, tmp_path):
    vault = _setup_vault(monkeypatch, tmp_path)
    now = datetime(2026, 12, 29, 12, 0, tzinfo=TZ)
    usage_log.record("digest", "a", usage={"prompt_tokens": 10, "completion_tokens": 5}, now=now)
    usage_log.record("compile", "b", usage={"total_tokens": 7}, now=now)
    usage_log.record("digest", "a", status="error", now=now)
    folder = vault / "outputs" / "usage"
    with (folder / "2026-12.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("not json\n")

    assert len(usage_log.records(now=now)) == 3
    assert len(usage_log.records(now=now, operation="digest")) == 2
    assert len(usage_log.records(now=now, model="b")) == 1
    assert len(usage_log.records(days=1, now=now)) == 3

    old = datetime(2026, 11, 1, 9, 0, tzinfo=TZ)
    usage_log.record("ingest", "a", usage={"total_tokens": 3}, now=old)
    assert len(usage_log.records(days=30, now=now)) == 3
    assert len(usage_log.records(days=90, now=now)) == 4


def test_summarize_and_render_aggregate(monkeypatch, tmp_path):
    vault = _setup_vault(monkeypatch, tmp_path)
    now = datetime(2026, 12, 29, 12, 0, tzinfo=TZ)
    usage_log.record("digest", "m1", usage={"prompt_tokens": 10, "completion_tokens": 5}, now=now)
    usage_log.record("digest", "m1", status="error", now=now)
    usage_log.record("compile", "m2", usage={"total_tokens": 7}, now=now)

    entries = usage_log.records(now=now)
    summary = usage_log.summarize(entries)
    totals = summary["totals"]
    assert totals["calls"] == 3
    assert totals["ok"] == 2
    assert totals["error"] == 1
    assert totals["unavailable"] == 0
    assert totals["total_tokens"] == 22
    assert summary["by_operation"]["digest"]["calls"] == 2
    assert summary["by_model"]["m1"]["total_tokens"] == 15
    assert "digest" in usage_log.render(entries, days=30)


class _StreamResponse:
    def __init__(self, lines):
        self._lines = lines

    def __iter__(self):
        return iter(self._lines)

    def read(self):
        return b"".join(self._lines)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _sse(items):
    lines = []
    for item in items:
        data = item if isinstance(item, str) else json.dumps(item)
        lines.append(f"data: {data}\n".encode())
        lines.append(b"\n")
    return _StreamResponse(lines)


def test_chat_stream_sends_stream_options_and_records_usage(monkeypatch, tmp_path):
    vault = _setup_vault(monkeypatch, tmp_path)
    seen = {}

    def opener(request, timeout=None):
        seen["body"] = json.loads(request.data)
        return _sse(
            [
                {"choices": [{"delta": {"content": "你"}}]},
                {"choices": [{"delta": {"content": "好"}}]},
                {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2, "total_tokens": 11}},
                "[DONE]",
            ]
        )

    monkeypatch.setattr(api.urllib.request, "urlopen", opener)

    text = api.chat(
        [{"role": "user", "content": "hi"}],
        base_url="https://x/v1",
        api_key="sk-secret-key",
        model="m",
        operation="digest",
    )

    assert text == "你好"
    assert seen["body"]["stream_options"] == {"include_usage": True}
    entries = usage_log.records()
    assert len(entries) == 1
    assert entries[0]["operation"] == "digest"
    assert entries[0]["model"] == "m"
    assert entries[0]["prompt_tokens"] == 9
    assert entries[0]["completion_tokens"] == 2
    assert entries[0]["total_tokens"] == 11
    raw = next((vault / "outputs" / "usage").glob("*.jsonl")).read_text(encoding="utf-8")
    assert "sk-secret-key" not in raw
    assert "hi" not in raw


def test_chat_stream_options_rejected_retries_without_recording_error(monkeypatch, tmp_path):
    _setup_vault(monkeypatch, tmp_path)
    bodies = []

    def opener(request, timeout=None):
        body = json.loads(request.data)
        bodies.append(body)
        if "stream_options" in body:
            import io
            import urllib.error

            raise urllib.error.HTTPError(
                request.full_url,
                400,
                "Bad Request",
                {},
                io.BytesIO(b'{"error":"Unsupported parameter: stream_options"}'),
            )
        return _sse([{"choices": [{"delta": {"content": "ok"}}]}, "[DONE]"])

    monkeypatch.setattr(api.urllib.request, "urlopen", opener)

    text = api.chat(
        [{"role": "user", "content": "hi"}],
        base_url="https://x/v1",
        api_key="k",
        model="m",
        operation="compile",
    )

    assert text == "ok"
    assert len(bodies) == 2
    assert "stream_options" in bodies[0]
    assert "stream_options" not in bodies[1]
    assert bodies[1]["stream"] is True
    entries = usage_log.records()
    assert len(entries) == 1
    assert entries[0]["status"] == "unavailable"


def test_chat_error_records_failed_call(monkeypatch, tmp_path):
    _setup_vault(monkeypatch, tmp_path)

    def boom(request, timeout=None):
        raise api.urllib.error.URLError("dns fail")

    monkeypatch.setattr(api.urllib.request, "urlopen", boom)

    with pytest.raises(api.ApiError):
        api.chat(
            [{"role": "user", "content": "hi"}],
            base_url="https://x/v1",
            api_key="k",
            model="m",
            operation="ingest",
        )

    entries = usage_log.records()
    assert len(entries) == 1
    assert entries[0]["operation"] == "ingest"
    assert entries[0]["status"] == "error"


def test_test_connection_records_usage(monkeypatch, tmp_path):
    _setup_vault(monkeypatch, tmp_path)

    def opener(request, timeout=None):
        payload = {
            "choices": [{"message": {"content": "pong"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
        }
        return _StreamResponse([json.dumps(payload).encode()])

    monkeypatch.setattr(api.urllib.request, "urlopen", opener)

    api.test_connection("https://x/v1", "sk-test", "m")

    entries = usage_log.records()
    assert len(entries) == 1
    assert entries[0]["operation"] == "test-connection"
    assert entries[0]["total_tokens"] == 4


def test_cli_usage_json_and_text(monkeypatch, tmp_path, capsys):
    from chatsift import cli

    _setup_vault(monkeypatch, tmp_path)
    usage_log.record("digest", "m", usage={"prompt_tokens": 4, "completion_tokens": 2})

    args = cli.build_parser().parse_args(["usage", "--json"])
    args.func(args)
    payload = json.loads(capsys.readouterr().out)
    assert payload["totals"]["calls"] == 1
    assert payload["totals"]["total_tokens"] == 6
    assert payload["records"][0]["operation"] == "digest"

    args = cli.build_parser().parse_args(["usage", "--operation", "digest"])
    args.func(args)
    out = capsys.readouterr().out
    assert "模型用量" in out
    assert "digest" in out
