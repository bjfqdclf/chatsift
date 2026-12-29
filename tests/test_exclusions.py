"""会话排除规则核心测试：校验、规范化、匹配、状态文件。"""

import json
import os
import stat
from datetime import date

import pytest

from chatsift import config, exclusions


def _write_rules(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _rules(tmp_path, rules):
    path = _write_rules(tmp_path / "exclusions.json", {"version": 1, "rules": rules})
    return exclusions.load_rules(path)


def test_config_paths_follow_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert config.exclusions_config_path() == tmp_path / "xdg" / "chatsift" / "exclusions.json"
    assert config.exclusions_state_path() == tmp_path / "xdg" / "chatsift" / "exclusions-state.json"


def test_config_paths_default_home(monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert config.exclusions_config_path() == tmp_path / ".config" / "chatsift" / "exclusions.json"
    assert config.exclusions_state_path() == tmp_path / ".config" / "chatsift" / "exclusions-state.json"


def test_missing_file_is_empty_and_valid(tmp_path):
    rules = exclusions.load_rules(tmp_path / "missing.json")
    assert rules.exists is False
    assert rules.invalid is False
    assert rules.errors == []
    assert rules.rules == ()
    assert not rules.matches_source("claude")
    assert not rules.matches_project("claude", "/tmp/a")
    assert not rules.matches_session("claude", "/tmp/a.jsonl")
    assert not rules.matches_any("claude", project_paths=["/tmp/a"])


def test_empty_rules_is_valid(tmp_path):
    rules = _rules(tmp_path, [])
    assert rules.exists is True
    assert rules.invalid is False
    assert rules.rules == ()
    assert not rules.matches_source("claude")


def test_reload_reads_new_content_same_process(tmp_path):
    path = _write_rules(tmp_path / "exclusions.json", {"version": 1, "rules": []})
    assert not exclusions.load_rules(path).matches_source("claude")
    _write_rules(path, {"version": 1, "rules": [{"source": "claude"}]})
    assert exclusions.load_rules(path).matches_source("claude")


def test_load_rules_default_path_uses_config(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    target = tmp_path / "chatsift" / "exclusions.json"
    _write_rules(target, {"version": 1, "rules": [{"source": "codex"}]})
    rules = exclusions.load_rules()
    assert rules.config_path == target
    assert rules.matches_source("codex")


def test_source_normalized(tmp_path):
    rules = _rules(tmp_path, [{"source": "  Claude "}])
    assert rules.invalid is False
    assert rules.matches_source("claude")
    assert rules.matches_source("CLAUDE")
    assert not rules.matches_source("codex")


def test_project_prefix_boundary(tmp_path):
    root = tmp_path / "dev"
    client = root / "client"
    client.mkdir(parents=True)
    (root / "client2").mkdir()
    rules = _rules(tmp_path, [{"source": "claude", "kind": "project", "value": str(client)}])
    assert rules.matches_project("claude", str(client))
    assert rules.matches_project("claude", str(client / "sub" / "dir"))
    assert not rules.matches_project("claude", str(root / "client2"))
    assert not rules.matches_project("codex", str(client))


def test_source_omitted_applies_all(tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    rules = _rules(tmp_path, [{"kind": "project", "value": str(root)}])
    assert rules.invalid is False
    for source in exclusions.SOURCES:
        assert rules.matches_project(source, str(root))
    assert not rules.matches_session("claude", str(root))


def test_session_rule_and_or_logic(tmp_path):
    path = tmp_path / "s.jsonl"
    path.write_text("x", encoding="utf-8")
    rules = _rules(
        tmp_path,
        [
            {"source": "claude", "kind": "session", "value": str(path)},
            {"source": "codex"},
        ],
    )
    assert rules.matches_session("claude", str(path))
    assert not rules.matches_session("gemini", str(path))
    assert rules.matches_source("codex")
    assert rules.matches_any("codex", project_paths=["/nope"])
    assert not rules.matches_any("gemini", project_paths=["/nope"])


def test_tilde_expansion(tmp_path, monkeypatch):
    home = tmp_path / "home"
    project = home / "dev" / "client"
    project.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    rules = _rules(tmp_path, [{"kind": "project", "value": "~/dev/client"}])
    assert rules.invalid is False
    assert rules.matches_project("claude", str(project))
    assert rules.matches_project("claude", "~/dev/client/sub")


def test_relative_and_blank_values_invalid(tmp_path):
    rules = _rules(
        tmp_path,
        [
            {"kind": "project", "value": "relative/path"},
            {"kind": "project", "value": "   "},
            {"kind": "session", "value": 123},
        ],
    )
    assert rules.invalid is True
    assert rules.rules == ()
    assert len(rules.errors) >= 1
    assert rules.errors[0].startswith("rules[0]")
    # 错误不包含规则值
    assert "relative/path" not in " ".join(rules.errors)


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        "[]",
        json.dumps({"version": 2, "rules": []}),
        json.dumps({"version": True, "rules": []}),
        json.dumps({"version": 1, "rules": {}}),
        json.dumps({"version": 1, "rules": [{}]}),
        json.dumps({"version": 1, "rules": ["x"]}),
        json.dumps({"version": 1, "rules": [{"source": "unknown"}]}),
        json.dumps({"version": 1, "rules": [{"source": "claude", "kind": "project"}]}),
        json.dumps({"version": 1, "rules": [{"source": "claude", "value": "/a"}]}),
        json.dumps({"version": 1, "rules": [{"kind": "bad", "value": "/a"}]}),
        json.dumps({"version": 1, "rules": [{"kind": "project", "value": "/a"}, {"bad": 1}]}),
    ],
)
def test_invalid_configs_whole_file(tmp_path, payload):
    path = _write_rules(tmp_path / "exclusions.json", payload)
    rules = exclusions.load_rules(path)
    assert rules.invalid is True
    assert rules.rules == ()
    assert rules.errors


def test_partial_valid_rules_not_applied(tmp_path):
    rules = _rules(
        tmp_path,
        [{"source": "claude"}, {"kind": "project", "value": "relative"}],
    )
    assert rules.invalid is True
    assert not rules.matches_source("claude")


def test_empty_object_source_level_with_kind_invalid(tmp_path):
    rules = _rules(tmp_path, [{"source": "claude", "kind": None}])
    assert rules.invalid is True


def test_unknown_fields_ignored(tmp_path):
    rules = _rules(
        tmp_path,
        [{"source": "claude", "kind": "project", "value": "/tmp/x", "note": "ignored"}],
    )
    assert rules.invalid is False
    assert len(rules.rules) == 1


def test_wildcards_and_casefold(tmp_path):
    project = tmp_path / "work" / "A" / "Sub"
    project.mkdir(parents=True)
    rules = _rules(
        tmp_path,
        [{"kind": "project", "value": f"{tmp_path}/work/*"}],
    )
    assert rules.invalid is False
    # * 可跨 /
    assert rules.matches_project("claude", str(project))
    assert rules.matches_project("claude", str(tmp_path / "work" / "a" / "sub"))
    assert not rules.matches_project("claude", str(tmp_path / "other"))


def test_wildcard_question_and_class(tmp_path):
    rules = _rules(
        tmp_path,
        [
            {"kind": "project", "value": "/opt/app-?"},
            {"kind": "session", "value": "/tmp/sess-[ab].jsonl"},
        ],
    )
    assert rules.matches_project("claude", "/opt/app-1")
    assert not rules.matches_project("claude", "/opt/app-12")
    assert rules.matches_session("claude", "/tmp/sess-a.jsonl")
    assert not rules.matches_session("claude", "/tmp/sess-c.jsonl")


def test_double_star_and_brace_literal(tmp_path):
    rules = _rules(
        tmp_path,
        [
            {"kind": "project", "value": "/Users/me/work/**"},
            {"kind": "session", "value": "/tmp/bracket[1].jsonl"},
        ],
    )
    assert rules.matches_project("claude", "/Users/me/work/a/b/c") is True
    # 模式中的 [1] 按 fnmatch 字符类处理
    assert rules.matches_session("claude", "/tmp/bracket1.jsonl")


def test_symlink_realpath_match(tmp_path):
    real = tmp_path / "real-project"
    real.mkdir()
    link = tmp_path / "link-project"
    link.symlink_to(real, target_is_directory=True)
    rules = _rules(tmp_path, [{"kind": "project", "value": str(link)}])
    assert rules.invalid is False
    assert rules.matches_project("claude", str(real))
    assert rules.matches_project("claude", str(link))
    assert not rules.matches_project("claude", str(real / ".." / "real-project2"))


def test_symlink_wildcard_prefix(tmp_path):
    real = tmp_path / "real-root"
    (real / "sub").mkdir(parents=True)
    link = tmp_path / "link-root"
    link.symlink_to(real, target_is_directory=True)
    rules = _rules(tmp_path, [{"kind": "project", "value": f"{link}/sub/*"}])
    assert rules.invalid is False
    assert rules.matches_project("claude", str(real / "sub" / "x"))


def test_root_rule_matches_any_absolute(tmp_path):
    rules = _rules(tmp_path, [{"kind": "project", "value": "/"}])
    assert rules.invalid is False
    assert rules.matches_project("claude", "/anything/here")
    assert not rules.matches_project("claude", "relative")


def test_rule_summary(tmp_path):
    rules = _rules(
        tmp_path,
        [
            {"source": "claude", "kind": "project", "value": "/tmp/client-a"},
            {"source": "gemini"},
            {"kind": "session", "value": "/tmp/s.jsonl"},
            {"source": "codex"},
        ],
    )
    summary = rules.summary()
    assert "claude project /tmp/client-a" in summary
    assert "gemini 来源级" in summary
    assert "全部来源 session /tmp/s.jsonl" in summary
    assert summary.endswith("…")
    assert "codex" not in summary


def test_state_missing_and_corrupt(tmp_path):
    path = tmp_path / "exclusions-state.json"
    assert exclusions.read_state(path) == {}
    path.write_text("not json", encoding="utf-8")
    assert exclusions.read_state(path) == {}
    path.write_text(json.dumps({"version": 1, "last_hook": {"at": 1, "source": "x"}}), encoding="utf-8")
    assert exclusions.read_state(path) == {}
    path.write_text(json.dumps([1, 2]), encoding="utf-8")
    assert exclusions.read_state(path) == {}


def test_state_write_0600_atomic_and_no_paths(tmp_path):
    path = tmp_path / "exclusions-state.json"
    exclusions.record_summarize(date(2026, 12, 29), "claude", 2, path=path)
    assert path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == {"version", "last_summarize"}
    assert data["last_summarize"]["day"] == "2026-12-29"
    assert data["last_summarize"]["source"] == "claude"
    assert data["last_summarize"]["excluded"] == 2
    assert "at" in data["last_summarize"]

    exclusions.record_hook("codex", path=path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == {"version", "last_summarize", "last_hook"}
    assert data["last_hook"]["source"] == "codex"
    assert "at" in data["last_hook"]

    exclusions.record_summarize("2026-12-30", "gemini", 1, path=path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["last_summarize"]["day"] == "2026-12-30"
    assert data["last_hook"]["source"] == "codex"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    # 没有残留临时文件
    assert [p.name for p in tmp_path.iterdir()] == ["exclusions-state.json"]


def test_state_no_paths_or_content(tmp_path):
    path = tmp_path / "exclusions-state.json"
    sentinel = "SENTINEL-/Users/me/secret-project"
    exclusions.record_summarize("2026-12-29", "claude", 3, path=path)
    exclusions.record_hook("claude", path=path)
    text = path.read_text(encoding="utf-8")
    assert sentinel not in text
    assert "/Users/" not in text
    assert "session" not in text


def test_state_write_failure_silent(tmp_path):
    missing_dir = tmp_path / "nope" / "exclusions-state.json"
    exclusions.record_summarize("2026-12-29", "claude", 1, path=missing_dir)
    exclusions.record_hook("claude", path=missing_dir)
    assert not missing_dir.exists()

    readonly = tmp_path / "ro"
    readonly.mkdir()
    os.chmod(readonly, 0o500)
    try:
        exclusions.record_hook("claude", path=readonly / "state.json")
    finally:
        os.chmod(readonly, 0o700)
    assert not (readonly / "state.json").exists()


def test_record_hook_unknown_source(tmp_path):
    path = tmp_path / "state.json"
    exclusions.record_hook(None, path=path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["last_hook"]["source"] == "unknown"
