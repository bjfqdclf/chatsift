"""会话素材提取测试：按日期过滤、去重、噪声过滤、截断。

用临时目录伪造 agent 的会话文件，不依赖真实环境。
"""

import json
from datetime import date, datetime

import pytest

from chatsift import collect

DAY = date(2026, 11, 30)


def _claude_line(kind: str, ts: str, text: str, *, mid: str | None = None, meta: bool = False) -> str:
    mid = mid or f"msg_{abs(hash(text))}"
    return json.dumps(
        {
            "type": kind,
            "timestamp": ts,
            "isMeta": meta,
            "isSidechain": False,
            "message": {"id": mid, "content": [{"type": "text", "text": text}]},
        },
        ensure_ascii=False,
    )


def _codex_line(role: str, ts: str, text: str, *, mid: str = "msg_1") -> str:
    return json.dumps(
        {
            "type": "response_item",
            "timestamp": ts,
            "payload": {"type": "message", "role": role, "id": mid, "content": [{"type": "text", "text": text}]},
        },
        ensure_ascii=False,
    )


def _write(tmp_path, name: str, lines: list[str], *, mtime: datetime | None = None):
    """写一个假会话文件。

    mtime 固定落在 DAY 当天：``_session_files`` 按 mtime 粗筛，直接用「现在」
    会让测试随日期漂移（过了 12-01 就跑不过）。需要验证窗口的用例自己传 ``mtime``。
    """
    import os

    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    stamp = (mtime or datetime(DAY.year, DAY.month, DAY.day, 12)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_extract_claude_filters_by_date(tmp_path):
    _write(
        tmp_path,
        "a.jsonl",
        [
            _claude_line("user", "2026-11-30T10:00:00Z", "今天的问题"),
            _claude_line("assistant", "2026-11-29T10:00:00Z", "昨天的话"),
        ],
    )
    materials = collect.extract("claude", DAY, root=tmp_path)

    assert "今天的问题" in materials.text
    assert "昨天的话" not in materials.text
    assert materials.user_messages == 1


def test_extract_dedupes_same_message_across_files(tmp_path):
    # 恢复/分叉的会话会把同一条消息写进多个文件
    _write(tmp_path, "a.jsonl", [_claude_line("user", "2026-11-30T10:00:00Z", "同一句话", mid="msg_dup")])
    _write(tmp_path, "b.jsonl", [_claude_line("user", "2026-11-30T10:00:00Z", "同一句话", mid="msg_dup")])

    materials = collect.extract("claude", DAY, root=tmp_path)
    assert materials.text.count("同一句话") == 1


def test_extract_drops_meta_and_sidechain(tmp_path):
    _write(
        tmp_path,
        "a.jsonl",
        [
            _claude_line("user", "2026-11-30T10:00:00Z", "系统注入", meta=True),
            _claude_line("user", "2026-11-30T10:01:00Z", "真正的问题"),
        ],
    )
    materials = collect.extract("claude", DAY, root=tmp_path)
    assert "系统注入" not in materials.text
    assert "真正的问题" in materials.text


@pytest.mark.parametrize(
    "noise",
    [
        "<environment_context>\n  <cwd>/tmp</cwd>\n</environment_context>",
        "<current_date>2026-11-30</current_date>",
        "## 照片 1.jpg: /tmp/x/1-照片-1.jpg",
        ">>> TRANSCRIPT DELTA START",
        "Image attachment: true",
        "# Files mentioned by the user:",
    ],
)
def test_extract_strips_agent_noise(tmp_path, noise):
    _write(
        tmp_path,
        "a.jsonl",
        [
            _codex_line("user", "2026-11-30T10:00:00Z", noise),
            _codex_line("user", "2026-11-30T10:01:00Z", "有内容的提问"),
        ],
    )
    materials = collect.extract("codex", DAY, root=tmp_path)
    assert "有内容的提问" in materials.text
    assert noise.splitlines()[0] not in materials.text


def test_extract_codex_reads_input_text_blocks(tmp_path):
    line = json.dumps(
        {
            "type": "response_item",
            "timestamp": "2026-11-30T10:00:00Z",
            "payload": {
                "type": "message",
                "role": "user",
                "id": "m1",
                "content": [{"type": "input_text", "text": "接口积压怎么答"}],
            },
        },
        ensure_ascii=False,
    )
    _write(tmp_path, "a.jsonl", [line])
    assert "接口积压怎么答" in collect.extract("codex", DAY, root=tmp_path).text


def test_extract_sorts_by_time(tmp_path):
    _write(
        tmp_path,
        "a.jsonl",
        [
            _claude_line("user", "2026-11-30T15:00:00Z", "晚间的问题", mid="late"),
            _claude_line("user", "2026-11-30T09:00:00Z", "早上的问题", mid="early"),
        ],
    )
    text = collect.extract("claude", DAY, root=tmp_path).text
    assert text.index("早上的问题") < text.index("晚间的问题")


def test_extract_truncates_when_too_long(tmp_path):
    _write(tmp_path, "a.jsonl", [_claude_line("user", "2026-11-30T10:00:00Z", "字" * 500, mid="a1")])
    materials = collect.extract("claude", DAY, max_chars=100, root=tmp_path)
    assert materials.truncated is True
    assert "素材过长" in materials.text


def test_extract_clips_single_message(tmp_path):
    _write(tmp_path, "a.jsonl", [_claude_line("user", "2026-11-30T10:00:00Z", "长" * 3000)])
    materials = collect.extract("claude", DAY, root=tmp_path)
    assert "…（截断）" in materials.text
    assert len(materials.text) < 1400


def test_extract_skips_files_outside_window(tmp_path):
    path = _write(tmp_path, "old.jsonl", [_claude_line("user", "2026-11-28T10:00:00Z", "很旧的内容")])
    import os

    stamp = datetime(2026, 11, 20, 12).timestamp()
    os.utime(path, (stamp, stamp))

    assert collect.extract("claude", DAY, root=tmp_path).empty


def test_extract_includes_next_day_touched_file(tmp_path):
    """跨零点的会话：文件被写到次日，但消息时间仍是当天。"""
    path = _write(tmp_path, "night.jsonl", [_claude_line("user", "2026-11-30T15:50:00Z", "深夜的问题")])
    import os

    stamp = datetime(2026, 12, 1, 0, 10).timestamp()
    os.utime(path, (stamp, stamp))

    assert "深夜的问题" in collect.extract("claude", DAY, root=tmp_path).text


def test_extract_rejects_unknown_source():
    with pytest.raises(ValueError):
        collect.extract("cursor", DAY)


def test_materials_describe_is_one_line(tmp_path):
    _write(tmp_path, "a.jsonl", [_claude_line("user", "2026-11-30T10:00:00Z", "随便一句话")])
    materials = collect.extract("claude", DAY, root=tmp_path)
    line = materials.describe()
    assert "2026-11-30" in line and "字符" in line
    assert "\n" not in line
