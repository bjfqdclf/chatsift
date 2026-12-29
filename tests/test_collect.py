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


def _epoch_ms(day, hour=10, minute=0):
    from datetime import datetime

    from chatsift.collect import TZ

    return int(datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ).timestamp() * 1000)


def _opencode_db(root, day):
    import json
    import sqlite3

    root.mkdir(parents=True, exist_ok=True)
    db = root / "opencode.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE session_v2 (id TEXT PRIMARY KEY, title TEXT);
        CREATE TABLE session_message (
            id TEXT PRIMARY KEY, session_id TEXT, type TEXT,
            time_created INTEGER, data TEXT
        );
        CREATE TABLE session_part (
            message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT,
            time_created INTEGER, data TEXT, PRIMARY KEY (message_id, ordinal)
        );
        """
    )
    conn.execute("INSERT INTO session_v2 VALUES (?, ?)", ("ses_a", "正常会话"))
    conn.execute("INSERT INTO session_v2 VALUES (?, ?)", ("ses_sift", "sift-summarize"))
    ts = _epoch_ms(day)
    conn.execute(
        "INSERT INTO session_message VALUES (?, ?, ?, ?, ?)",
        ("msg_u1", "ses_a", "user", ts, json.dumps({"text": "今天的提问"}, ensure_ascii=False)),
    )
    conn.execute(
        "INSERT INTO session_message VALUES (?, ?, ?, ?, ?)",
        ("msg_a1", "ses_a", "assistant", ts + 1000, json.dumps({"content": []})),
    )
    conn.execute(
        "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?)",
        ("msg_a1", "ses_a", 0, "text", ts + 1000, json.dumps({"type": "text", "text": "今天的回答"}, ensure_ascii=False)),
    )
    conn.execute(
        "INSERT INTO session_message VALUES (?, ?, ?, ?, ?)",
        ("msg_u2", "ses_sift", "user", ts + 2000, json.dumps({"text": "sift 自己的素材"}, ensure_ascii=False)),
    )
    conn.commit()
    conn.close()


def test_extract_opencode_reads_sqlite_and_skips_internal_session(tmp_path):
    _opencode_db(tmp_path, DAY)

    materials = collect.extract("opencode", DAY, root=tmp_path)

    assert "今天的提问" in materials.text
    assert "今天的回答" in materials.text
    assert "sift 自己的素材" not in materials.text
    assert materials.files == 1
    assert materials.user_messages == 1
    assert materials.assistant_messages == 1


def test_extract_gemini_reads_session_json(tmp_path):
    import json
    import os

    from chatsift.collect import TZ

    chats = tmp_path / "tmp" / "proj" / "chats"
    chats.mkdir(parents=True)
    path = chats / "session-2026-11-30T10-00-abc.json"
    path.write_text(
        json.dumps(
            {
                "sessionId": "s1",
                "messages": [
                    {
                        "id": "m1",
                        "timestamp": "2026-11-30T02:00:00.000Z",
                        "type": "user",
                        "content": [{"text": "Gemini 的问题"}],
                    },
                    {
                        "id": "m2",
                        "timestamp": "2026-11-30T02:00:05.000Z",
                        "type": "gemini",
                        "content": "Gemini 的回答",
                    },
                    {
                        "id": "m3",
                        "timestamp": "2026-11-29T02:00:00.000Z",
                        "type": "user",
                        "content": "昨天的话",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    from datetime import datetime

    stamp = datetime(DAY.year, DAY.month, DAY.day, 12, tzinfo=TZ).timestamp()
    os.utime(path, (stamp, stamp))

    materials = collect.extract("gemini", DAY, root=tmp_path)

    assert "Gemini 的问题" in materials.text
    assert "Gemini 的回答" in materials.text
    assert "昨天的话" not in materials.text
    assert materials.files == 1


def test_source_root_supports_five_agents():
    for source in ("claude", "codex", "opencode", "gemini", "antigravity"):
        assert collect.source_root(source)


def test_extract_gemini_skips_sift_own_summary_session(tmp_path):
    import json
    import os

    from chatsift.collect import TZ

    chats = tmp_path / "tmp" / "proj" / "chats"
    chats.mkdir(parents=True)
    path = chats / "session-2026-11-30T09-00-internal.json"
    path.write_text(
        json.dumps(
            {
                "sessionId": "internal",
                "messages": [
                    {
                        "id": "m1",
                        "timestamp": "2026-11-30T02:00:00.000Z",
                        "type": "user",
                        "content": [
                            {"text": "总结素材\n\n<!-- chatsift-summarize -->"}
                        ],
                    },
                    {
                        "id": "m2",
                        "timestamp": "2026-11-30T02:00:05.000Z",
                        "type": "gemini",
                        "content": "这是 sift 自己生成的总结",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    from datetime import datetime

    stamp = datetime(DAY.year, DAY.month, DAY.day, 12, tzinfo=TZ).timestamp()
    os.utime(path, (stamp, stamp))

    materials = collect.extract("gemini", DAY, root=tmp_path)

    assert materials.text == ""
    assert materials.files == 0


# ---------------------------------------------------------------- Antigravity


def _antigravity_transcript(root, conversation_id, lines, *, mtime_day=DAY):
    import json as _json
    import os
    from datetime import datetime as _datetime

    from chatsift.collect import TZ

    path = (
        root
        / "brain"
        / conversation_id
        / ".system_generated"
        / "logs"
        / "transcript.jsonl"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(_json.dumps(item, ensure_ascii=False) for item in lines) + "\n",
        encoding="utf-8",
    )
    stamp = _datetime(
        mtime_day.year, mtime_day.month, mtime_day.day, 12, tzinfo=TZ
    ).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def _antigravity_day() -> list[dict]:
    return [
        {
            "step_index": 0,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "created_at": "2026-11-30T02:00:00Z",
            "content": (
                "<USER_REQUEST>\nAntigravity 的问题\n</USER_REQUEST>\n"
                "<ADDITIONAL_METADATA>\nThe current local time is: ...\n</ADDITIONAL_METADATA>"
            ),
        },
        {
            "step_index": 1,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-11-30T02:00:01Z",
            "content": "",
            "tool_calls": [{"name": "run_command"}],
        },
        {
            "step_index": 2,
            "source": "MODEL",
            "type": "GENERIC",
            "created_at": "2026-11-30T02:00:02Z",
            "content": "工具结果不要采集",
        },
        {
            "step_index": 3,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "created_at": "2026-11-30T02:00:03Z",
            "content": "Antigravity 的回答",
        },
        {
            "step_index": 4,
            "source": "USER_EXPLICIT",
            "type": "USER_INPUT",
            "created_at": "2026-11-29T02:00:00Z",
            "content": "<USER_REQUEST>\n昨天的话\n</USER_REQUEST>",
        },
    ]


def test_extract_antigravity_reads_transcript(tmp_path):
    _antigravity_transcript(tmp_path, "conv-1", _antigravity_day())

    materials = collect.extract("antigravity", DAY, root=tmp_path)

    assert "Antigravity 的问题" in materials.text
    assert "Antigravity 的回答" in materials.text
    assert "昨天的话" not in materials.text
    assert "ADDITIONAL_METADATA" not in materials.text
    assert "current local time" not in materials.text
    assert "工具结果不要采集" not in materials.text
    assert materials.files == 1
    assert materials.user_messages == 1
    assert materials.assistant_messages == 1


def test_extract_antigravity_skips_sift_own_summary_session(tmp_path):
    from chatsift.collect import ANTIGRAVITY_INTERNAL_MARKER

    _antigravity_transcript(
        tmp_path,
        "conv-internal",
        [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "created_at": "2026-11-30T02:00:00Z",
                "content": f"<USER_REQUEST>\n素材\n\n{ANTIGRAVITY_INTERNAL_MARKER}\n</USER_REQUEST>",
            },
            {
                "step_index": 1,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-11-30T02:00:03Z",
                "content": "这是 sift 自己生成的总结",
            },
        ],
    )

    materials = collect.extract("antigravity", DAY, root=tmp_path)

    assert materials.empty


def test_extract_antigravity_reads_all_surface_roots_and_dedupes(tmp_path, monkeypatch):
    """App / IDE / CLI 三个数据目录都扫；同会话镜像按 (uid, 正文) 去重。"""
    import shutil

    app_root = tmp_path / "antigravity"
    ide_root = tmp_path / "antigravity-ide"
    _antigravity_transcript(app_root, "conv-1", _antigravity_day())
    shutil.copytree(app_root / "brain", ide_root / "brain")
    _antigravity_transcript(
        ide_root,
        "conv-2",
        [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "created_at": "2026-11-30T03:00:00Z",
                "content": "<USER_REQUEST>\nIDE 里的另一次提问\n</USER_REQUEST>",
            }
        ],
    )
    monkeypatch.setattr(collect, "_antigravity_roots", lambda: [app_root, ide_root])

    materials = collect.extract("antigravity", DAY)

    assert materials.text.count("Antigravity 的问题") == 1
    assert "IDE 里的另一次提问" in materials.text
    assert materials.user_messages == 2


def test_antigravity_user_text_accepts_unwrapped_content():
    assert collect._antigravity_user_text("直接提问\n<ADDITIONAL_METADATA>\n时间") == "直接提问\n"


# ---------------------------------------------------------------- 排除规则


def _load_rules(tmp_path, rules):
    import json as _json

    from chatsift import exclusions

    path = tmp_path / "rules" / "exclusions.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json.dumps({"version": 1, "rules": rules}), encoding="utf-8")
    return exclusions.load_rules(path)


def test_session_project_paths_claude_and_codex(tmp_path):
    claude = tmp_path / "c.jsonl"
    claude.write_text(
        "\n".join(
            [
                json.dumps({"type": "summary", "cwd": 123}),
                json.dumps({"type": "user", "cwd": "/Users/me/client-a"}),
            ]
        ),
        encoding="utf-8",
    )
    assert collect.session_project_paths("claude", claude) == ["/Users/me/client-a"]

    codex = tmp_path / "x.jsonl"
    codex.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "session_meta",
                        "payload": {
                            "cwd": "/Users/me/work",
                            "runtime_workspace_roots": ["/Users/me/extra", 1],
                        },
                    }
                )
            ]
        ),
        encoding="utf-8",
    )
    assert collect.session_project_paths("codex", codex) == [
        "/Users/me/work",
        "/Users/me/extra",
    ]

    fallback = tmp_path / "y.jsonl"
    fallback.write_text(
        json.dumps({"type": "other", "payload": {"cwd": "/Users/me/fallback"}}),
        encoding="utf-8",
    )
    assert collect.session_project_paths("codex", fallback) == ["/Users/me/fallback"]


def test_session_project_paths_gemini_and_antigravity(tmp_path):
    root = tmp_path / "gemini"
    chats = root / "tmp" / "hash1" / "chats"
    chats.mkdir(parents=True)
    session = chats / "session-1.json"
    session.write_text("{}", encoding="utf-8")
    assert collect.session_project_paths("gemini", session) == []
    (root / "tmp" / "hash1" / ".project_root").write_text(
        "\n/Users/me/gemini-project\n", encoding="utf-8"
    )
    assert collect.session_project_paths("gemini", session) == ["/Users/me/gemini-project"]
    (root / "tmp" / "hash1" / ".project_root").write_text("relative/path\n", encoding="utf-8")
    assert collect.session_project_paths("gemini", session) == []

    antigravity = tmp_path / "transcript.jsonl"
    antigravity.write_text("{}", encoding="utf-8")
    assert collect.session_project_paths("antigravity", antigravity) == []
    assert collect.session_project_paths("claude", tmp_path / "missing.jsonl") == []


def test_extract_claude_project_exclusion_hides_sentinel(tmp_path):
    project = tmp_path / "client-a"
    project.mkdir()
    normal = tmp_path / "normal"
    normal.mkdir()
    sensitive_line = json.dumps(
        {
            "type": "user",
            "timestamp": "2026-11-30T10:00:00Z",
            "cwd": str(project),
            "message": {"id": "s1", "content": [{"type": "text", "text": "SECRET_SENTINEL_CLAUDE"}]},
        },
        ensure_ascii=False,
    )
    _write(tmp_path, "sensitive.jsonl", [sensitive_line])
    _write(
        tmp_path,
        "normal.jsonl",
        [
            json.dumps(
                {
                    "type": "user",
                    "timestamp": "2026-11-30T11:00:00Z",
                    "cwd": str(normal),
                    "message": {"id": "n1", "content": [{"type": "text", "text": "普通会话内容"}]},
                },
                ensure_ascii=False,
            )
        ],
    )
    rules = _load_rules(tmp_path, [{"source": "claude", "kind": "project", "value": str(project)}])

    materials = collect.extract("claude", DAY, root=tmp_path, rules=rules)

    assert "SECRET_SENTINEL_CLAUDE" not in materials.text
    assert "普通会话内容" in materials.text
    assert materials.files == 1
    assert materials.excluded_sessions == 1
    assert "排除 1 个会话" in materials.describe()


def test_extract_codex_project_exclusion(tmp_path):
    project = tmp_path / "secret-codex"
    project.mkdir()
    meta = json.dumps({"type": "session_meta", "payload": {"cwd": str(project)}})
    line = _codex_line("user", "2026-11-30T10:00:00Z", "SECRET_SENTINEL_CODEX")
    _write(tmp_path, "a.jsonl", [meta, line])
    rules = _load_rules(tmp_path, [{"source": "codex", "kind": "project", "value": str(project)}])
    materials = collect.extract("codex", DAY, root=tmp_path, rules=rules)
    assert materials.text == ""
    assert materials.excluded_sessions == 1
    assert materials.files == 0


def test_extract_gemini_project_exclusion(tmp_path):
    import json
    import os
    from datetime import datetime

    from chatsift.collect import TZ

    chats = tmp_path / "tmp" / "hash" / "chats"
    chats.mkdir(parents=True)
    session = chats / "session-2026-11-30T10-00-a.json"
    session.write_text(
        json.dumps(
            {
                "messages": [
                    {
                        "id": "m1",
                        "timestamp": "2026-11-30T02:00:00.000Z",
                        "type": "user",
                        "content": [{"text": "SECRET_SENTINEL_GEMINI"}],
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    stamp = datetime(DAY.year, DAY.month, DAY.day, 12, tzinfo=TZ).timestamp()
    os.utime(session, (stamp, stamp))
    (tmp_path / "tmp" / "hash" / ".project_root").write_text(
        "/Users/me/gemini-secret\n", encoding="utf-8"
    )
    rules = _load_rules(tmp_path, [{"kind": "project", "value": "/Users/me/gemini-secret"}])
    materials = collect.extract("gemini", DAY, root=tmp_path, rules=rules)
    assert materials.text == ""
    assert materials.excluded_sessions == 1


def test_extract_antigravity_source_and_session_rules(tmp_path):
    root = tmp_path / "antigravity"
    _antigravity_transcript(root, "conv1", _antigravity_day())
    rules = _load_rules(tmp_path, [{"kind": "project", "value": "/Users/me/work"}])
    # Antigravity collect 无项目元数据，项目规则不命中
    assert collect.extract("antigravity", DAY, root=root, rules=rules).excluded_sessions == 0

    source_rules = _load_rules(tmp_path, [{"source": "antigravity"}])
    materials = collect.extract("antigravity", DAY, root=root, rules=source_rules)
    assert materials.empty
    assert materials.excluded_sessions == 1

    session_path = (
        root / "brain" / "conv1" / ".system_generated" / "logs" / "transcript.jsonl"
    )
    session_rules = _load_rules(tmp_path, [{"kind": "session", "value": str(session_path)}])
    assert collect.extract("antigravity", DAY, root=root, rules=session_rules).excluded_sessions == 1


def test_describe_without_exclusions_matches_legacy_format():
    materials = collect.Materials(source="claude", day=DAY, text="x", files=1, user_messages=2, assistant_messages=3)
    assert materials.describe() == "claude · 2026-11-30 · 1 个会话文件 · 用户 2 条 / 助手 3 条 · 1 字符"


def _opencode_new_db(root, day):
    import json
    import sqlite3

    root.mkdir(parents=True, exist_ok=True)
    db = root / "opencode.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE session_v2 (
            id TEXT PRIMARY KEY, title TEXT, directory TEXT, project_id TEXT
        );
        CREATE TABLE project (id TEXT PRIMARY KEY, worktree TEXT, name TEXT);
        CREATE TABLE session_message (
            id TEXT PRIMARY KEY, session_id TEXT, type TEXT,
            time_created INTEGER, data TEXT
        );
        CREATE TABLE session_part (
            message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT,
            time_created INTEGER, data TEXT, PRIMARY KEY (message_id, ordinal)
        );
        """
    )
    conn.execute("INSERT INTO project VALUES (?, ?, ?)", ("proj_s", "/Users/me/secret-oc", "secret"))
    conn.execute("INSERT INTO project VALUES (?, ?, ?)", ("proj_n", "/Users/me/normal-oc", "normal"))
    conn.execute(
        "INSERT INTO session_v2 VALUES (?, ?, ?, ?)",
        ("ses_s", "敏感", "/Users/me/secret-oc", "proj_s"),
    )
    conn.execute(
        "INSERT INTO session_v2 VALUES (?, ?, ?, ?)",
        ("ses_n", "普通", "/Users/me/normal-oc", "proj_n"),
    )
    conn.execute(
        "INSERT INTO session_v2 VALUES (?, ?, ?, ?)",
        ("ses_sift", "sift-summarize", "/Users/me/secret-oc", "proj_s"),
    )
    ts = _epoch_ms(day)
    for mid, sid, text in (
        ("m_s", "ses_s", "SECRET_SENTINEL_OPENCODE"),
        ("m_n", "ses_n", "普通开放代码内容"),
        ("m_i", "ses_sift", "内部总结素材"),
    ):
        conn.execute(
            "INSERT INTO session_message VALUES (?, ?, ?, ?, ?)",
            (mid, sid, "user", ts, json.dumps({"text": text}, ensure_ascii=False)),
        )
    conn.execute(
        "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?)",
        ("m_n_a", "ses_n", 0, "text", ts + 1000, json.dumps({"type": "text", "text": "普通回答"}, ensure_ascii=False)),
    )
    conn.execute(
        "INSERT INTO session_message VALUES (?, ?, ?, ?, ?)",
        ("m_n_a", "ses_n", "assistant", ts + 1000, json.dumps({})),
    )
    conn.commit()
    conn.close()


def test_extract_opencode_project_exclusion(tmp_path):
    _opencode_new_db(tmp_path, DAY)
    rules = _load_rules(tmp_path, [{"source": "opencode", "kind": "project", "value": "/Users/me/secret-oc"}])

    materials = collect.extract("opencode", DAY, root=tmp_path, rules=rules)

    assert "SECRET_SENTINEL_OPENCODE" not in materials.text
    assert "普通开放代码内容" in materials.text
    assert materials.files == 1
    assert materials.excluded_sessions == 1


def test_extract_opencode_worktree_candidate(tmp_path):
    _opencode_new_db(tmp_path, DAY)
    rules = _load_rules(tmp_path, [{"source": "opencode", "kind": "project", "value": "/Users/me/secret-oc"}])
    # directory 命中已覆盖；再验证只有 worktree 命中也可排除
    rules_worktree = _load_rules(tmp_path, [{"source": "opencode", "kind": "project", "value": "/Users/me/normal-oc/sub"}])
    assert collect.extract("opencode", DAY, root=tmp_path, rules=rules_worktree).excluded_sessions == 0
    assert collect.extract("opencode", DAY, root=tmp_path, rules=rules).excluded_sessions == 1


def test_extract_opencode_source_rule_excludes_all_but_not_internal(tmp_path):
    _opencode_new_db(tmp_path, DAY)
    rules = _load_rules(tmp_path, [{"source": "opencode"}])
    materials = collect.extract("opencode", DAY, root=tmp_path, rules=rules)
    assert materials.text == ""
    assert materials.files == 0
    # 两个非内部会话（敏感 + 普通），不含 sift-summarize 内部会话
    assert materials.excluded_sessions == 2


def test_extract_opencode_old_schema_degrades_project_rule_but_source_rule_works(tmp_path):
    _opencode_db(tmp_path, DAY)
    project_rules = _load_rules(tmp_path, [{"source": "opencode", "kind": "project", "value": "/Users/me/any"}])
    materials = collect.extract("opencode", DAY, root=tmp_path, rules=project_rules)
    assert "今天的提问" in materials.text
    assert materials.excluded_sessions == 0

    source_rules = _load_rules(tmp_path, [{"source": "opencode"}])
    materials = collect.extract("opencode", DAY, root=tmp_path, rules=source_rules)
    assert materials.text == ""
    assert materials.excluded_sessions == 1


def test_extract_opencode_many_excluded_sessions_parameterized(tmp_path):
    import json
    import sqlite3

    root = tmp_path / "many"
    root.mkdir()
    conn = sqlite3.connect(root / "opencode.db")
    conn.executescript(
        """
        CREATE TABLE session_v2 (
            id TEXT PRIMARY KEY, title TEXT, directory TEXT, project_id TEXT
        );
        CREATE TABLE project (id TEXT PRIMARY KEY, worktree TEXT, name TEXT);
        CREATE TABLE session_message (
            id TEXT PRIMARY KEY, session_id TEXT, type TEXT,
            time_created INTEGER, data TEXT
        );
        CREATE TABLE session_part (
            message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT,
            time_created INTEGER, data TEXT, PRIMARY KEY (message_id, ordinal)
        );
        """
    )
    conn.execute("INSERT INTO project VALUES (?, ?, ?)", ("p_s", "/secret", "s"))
    conn.execute("INSERT INTO project VALUES (?, ?, ?)", ("p_n", "/normal", "n"))
    ts = _epoch_ms(DAY)
    for index in range(520):
        sid = f"secret-{index}"
        conn.execute("INSERT INTO session_v2 VALUES (?, ?, ?, ?)", (sid, "s", "/secret", "p_s"))
        conn.execute(
            "INSERT INTO session_message VALUES (?, ?, ?, ?, ?)",
            (f"sm{index}", sid, "user", ts, json.dumps({"text": f"secret-body-{index}"})),
        )
    conn.execute("INSERT INTO session_v2 VALUES (?, ?, ?, ?)", ("normal-1", "n", "/normal", "p_n"))
    conn.execute(
        "INSERT INTO session_message VALUES (?, ?, ?, ?, ?)",
        ("nm1", "normal-1", "user", ts, json.dumps({"text": "KNOW_NORMAL_BODY"}, ensure_ascii=False)),
    )
    conn.commit()
    conn.close()

    rules = _load_rules(tmp_path, [{"source": "opencode", "kind": "project", "value": "/secret"}])
    materials = collect.extract("opencode", DAY, root=root, rules=rules)
    assert materials.excluded_sessions == 520
    assert "KNOW_NORMAL_BODY" in materials.text
    assert "secret-body" not in materials.text
