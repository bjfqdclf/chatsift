"""高置信凭据扫描与打码模块测试（纯内存、无 I/O）。"""

import time
from dataclasses import FrozenInstanceError

import pytest

from chatsift import secrets_guard as guard

OPENAI = "sk-proj-" + "AbCdEfGhIjKlMnOpQrStUvWx"
GITHUB = "ghp_" + "AbCdEfGhIjKlMnOpQrStUvWx"
GITHUB_PAT = "github_pat_" + "AbCdEfGhIjKlMnOpQrStUvWx"
SLACK = "xoxb-1234567890-AbCdEf"
AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
GOOGLE = "AIza" + "AbCdEfGhIjKlMnOpQrStUvWxYz012345"
BEARER = "Bearer " + "AbCdEfGhIjKlMnOpQrStUvWx"
ASSIGN = 'api_key="AbCdEfGhIjKlMnOpQrS1"'
PRIVATE_KEY = "\n".join(
    [
        "before",
        "-----BEGIN RSA PRIVATE KEY-----",
        "MIIEowIBAAKCAQEAsentinel",
        "-----END RSA PRIVATE KEY-----",
        "after",
    ]
)


def test_all_eight_kinds_hit_with_line_and_kind():
    samples = {
        "openai_key": OPENAI,
        "github_token": GITHUB,
        "slack_token": SLACK,
        "aws_access_key": AWS,
        "google_api_key": GOOGLE,
        "bearer_token": BEARER,
        "credential_assignment": ASSIGN,
    }
    for kind, text in samples.items():
        report = guard.scan("first line\n" + text)
        assert [finding.kind for finding in report.findings] == [kind]
        assert report.findings[0].line == 2
        assert report.findings[0].count == 1

    pat = guard.scan(GITHUB_PAT)
    assert [finding.kind for finding in pat.findings] == ["github_token"]

    pem = guard.scan(PRIVATE_KEY)
    assert [(finding.kind, finding.line, finding.count) for finding in pem.findings] == [
        ("private_key", 2, 1)
    ]


def test_false_positives_and_placeholders_are_ignored():
    examples = [
        "max_tokens = 4096",
        "token_count = 123456789012345678901234",
        "sk-test",
        "your_api_key_here = " + "a" * 30,
        "[REDACTED:openai_key]",
        "https://example.com/a/b/c/d/e/f/g/h/i/j",
        "xxxxxxxxxxxxxxxxxxxxxxxxxxxx",
        "api_key=" + "x" * 25,
        "api_key=" + "a" * 25,
        "api_key=" + "1234567890123456789012345",
        "api_key=./a/b/c/d/e/f/g/h/i/j",
        "password: changeme1234567890abcd",
        "api_key=" + "sampleAbCdEfGhIjKlMnOpQrS1",
        "secret = placeholderAbCdEfGhIjKlMnOpQrS1",
        "token: $AbCdEfGhIjKlMnOpQrS123",
        "token: {{AbCdEfGhIjKlMnOpQrS123}}",
        "token: <AbCdEfGhIjKlMnOpQrS123>",
        "token: ***",
        "sk-" + "a" * 19,  # 阈值不足
        "AKIA" + "A" * 15,  # AWS 少于 16 位
        "Bearer short",
    ]
    for text in examples:
        assert guard.scan(text).findings == (), text


def test_assignment_requires_three_classes_or_known_prefix():
    # 两类字符（大小写）不算，长度够也不命中
    assert guard.scan('api_key="AbCdEfGhIjKlMnOpQrSt"').findings == ()
    # 三类字符命中
    report = guard.scan('api_key="AbCdEfGhIjKlMnOpQrS1"')
    assert [finding.kind for finding in report.findings] == ["credential_assignment"]
    # 已知前缀即使字符类别不足也命中
    report = guard.scan("api_key=sk-" + "a" * 25)
    assert [finding.kind for finding in report.findings] == ["openai_key"]


def test_redact_preserves_structure_and_is_idempotent():
    text = (
        "---\n"
        "date: 2026-12-29\n"
        "---\n"
        f"1: {OPENAI}\n"
        f'2: api_key="{OPENAI} 不是这里的" \n'
        f"3: Authorization: {BEARER}\n"
        f"4: {GITHUB}\n"
        f"5: {ASSIGN}\n"
    )
    redacted, report = guard.redact(text)
    assert OPENAI not in redacted
    assert GITHUB not in redacted
    assert "date: 2026-12-29" in redacted
    assert "[REDACTED:openai_key]" in redacted
    assert "[REDACTED:github_token]" in redacted
    assert "[REDACTED:bearer_token]" in redacted
    assert "Bearer [REDACTED:bearer_token]" in redacted
    assert 'api_key="[REDACTED:credential_assignment]"' in redacted
    assert report.redacted >= 4
    assert guard.scan(redacted).findings == ()
    again, _ = guard.redact(redacted)
    assert again == redacted


def test_redact_private_key_block_as_single_line():
    text = PRIVATE_KEY + "\ntail " + OPENAI
    redacted, report = guard.redact(text)
    assert "BEGIN RSA PRIVATE KEY" not in redacted
    assert "MIIEowIBAAKCAQEAsentinel" not in redacted
    assert redacted.splitlines()[1] == "[REDACTED:private_key]"
    assert any(f.kind == "private_key" for f in report.findings)
    assert len([f for f in report.findings if f.kind == "private_key"]) == 1
    assert guard.scan(redacted).findings == ()


def test_private_key_without_end_masks_begin_line():
    text = "-----BEGIN PRIVATE KEY-----\nsecret-body"
    redacted, report = guard.redact(text)
    assert redacted.splitlines()[0] == "[REDACTED:private_key]"
    assert report.redacted == 1


def test_same_line_same_kind_merges_count_and_different_kinds_separate():
    two = "sk-" + "a" * 25 + " and sk-" + "b" * 25
    report = guard.scan(two)
    assert len(report.findings) == 1
    assert report.findings[0].count == 2
    assert report.total == 2

    mixed = guard.scan(OPENAI + " " + GITHUB)
    assert [finding.kind for finding in mixed.findings] == ["openai_key", "github_token"]


def test_overlap_priority_counts_only_highest_once():
    text = "api_key=" + "sk-" + "a" * 25
    report = guard.scan(text)
    assert [finding.kind for finding in report.findings] == ["openai_key"]
    redacted, _ = guard.redact(text)
    assert redacted == "api_key=[REDACTED:openai_key]"


def test_limit_truncation_and_boundary():
    many = "\n".join("sk-" + "a" * 25 for _ in range(51))
    report = guard.scan(many, limit=50)
    assert len(report.findings) == 50
    assert report.truncated is True
    assert report.total == 50

    exact = "\n".join(f"sk-{'a' * 23}{index:02d}" for index in range(50))
    exact_report = guard.scan(exact, limit=50)
    assert len(exact_report.findings) == 50
    assert exact_report.truncated is False

    assert guard.scan("sk-" + "a" * 25, limit=0).findings == ()
    assert guard.scan("sk-" + "a" * 25, limit=0).truncated is True
    assert guard.scan("plain", limit=-1).truncated is False
    assert guard.scan("sk-" + "a" * 25, limit="bad").findings == ()


def test_outputs_never_contain_secret_value():
    secret = "sk-" + "SentinelValue1234567890"
    report = guard.scan(f"line {secret}")
    assert secret not in repr(report)
    assert secret not in str(report.to_dict())
    assert secret not in guard.format_warning("note.md", report)
    assert secret not in "\n".join(guard.format_lines("note.md", report))
    assert secret not in guard.format_summary(report, mode="warn")
    assert secret not in guard.format_summary(report, mode="redact")
    assert report.to_dict() == [{"line": 1, "kind": "openai_key"}]
    with pytest.raises(FrozenInstanceError):
        report.findings[0].line = 2  # type: ignore[misc]


def test_format_warning_truncated_suffix_and_empty():
    report = guard.scan("\n".join("sk-" + "a" * 25 for _ in range(51)))
    warning = guard.format_warning("2026-12-29-claude.md", report)
    assert warning.startswith("⚠️ 凭据提示：2026-12-29-claude.md:1 · openai_key")
    assert "仅显示前 50 处" in warning
    assert guard.format_warning("x", guard.EMPTY_REPORT) == ""


def test_super_long_line_does_not_raise_and_1mb_scan_baseline():
    long_line = "a" * (1024 * 1024 + 16)
    assert guard.scan(long_line).findings == ()

    payload = ("普通日志 line with code = 1\n" * 45000) + OPENAI + "\n"
    assert len(payload) > 1024 * 1024
    started = time.perf_counter()
    report = guard.scan(payload)
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert [finding.kind for finding in report.findings] == ["openai_key"]
    # 人工基线目标 <100ms（本机通常数毫秒）；这里放宽到 500ms 避免 CI 抖动误失败
    assert elapsed_ms < 500, f"1MB scan too slow: {elapsed_ms:.1f}ms"


def test_apply_secret_mode_swallows_scan_errors(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(guard, "scan", boom)
    text, report = guard.apply_secret_mode("sk-" + "a" * 25, "note.md", "warn")
    assert "sk-" in text
    assert report.findings == ()
    assert guard.apply_secret_mode("x", "note.md", "allow") == ("x", guard.EMPTY_REPORT)
    with pytest.raises(ValueError):
        guard.apply_secret_mode("x", "note.md", "bad")
