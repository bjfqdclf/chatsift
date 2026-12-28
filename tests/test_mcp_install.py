"""mcp_install 测试：配置片段生成与各 agent 的字段格式。"""

import json

import pytest

from chatsift import mcp_install


def _isolate(monkeypatch):
    for key in ("SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(mcp_install, "sift_argv", lambda: ["/x/sift"])


def test_claude_stdio_entry(monkeypatch):
    _isolate(monkeypatch)
    entry = mcp_install.json_entry("claude")

    assert entry == {"type": "stdio", "command": "/x/sift", "args": ["mcp", "serve"]}


def test_claude_http_entry(monkeypatch):
    _isolate(monkeypatch)
    entry = mcp_install.json_entry("claude", transport="http", url="http://10.0.0.2:9000/mcp")

    assert entry == {"type": "http", "url": "http://10.0.0.2:9000/mcp"}


def test_stdio_entry_records_vault_path(monkeypatch):
    _isolate(monkeypatch)
    monkeypatch.setenv("SIFT_VAULT", "/Users/me/vault")

    entry = mcp_install.json_entry("claude")
    assert entry["env"] == {"SIFT_VAULT": "/Users/me/vault"}


def test_opencode_uses_local_command_array(monkeypatch):
    _isolate(monkeypatch)
    entry = mcp_install.json_entry("opencode")

    assert entry["type"] == "local"
    assert entry["command"] == ["/x/sift", "mcp", "serve"]
    assert entry["enabled"] is True

    remote = mcp_install.json_entry("opencode", transport="http", url="http://h:1/mcp")
    assert remote == {"type": "remote", "url": "http://h:1/mcp", "enabled": True}


def test_gemini_local_and_remote(monkeypatch):
    _isolate(monkeypatch)
    local = mcp_install.json_entry("gemini")
    assert local["command"] == "/x/sift"
    assert local["args"] == ["mcp", "serve"]
    assert local["timeout"] == 60000

    remote = mcp_install.json_entry("gemini", transport="streamable-http", url="http://h:1/mcp")
    assert remote == {"httpUrl": "http://h:1/mcp", "timeout": 60000}


def test_antigravity_local_and_remote(monkeypatch):
    _isolate(monkeypatch)
    monkeypatch.setenv("SIFT_HOME", "/Users/me/home")
    local = mcp_install.json_entry("antigravity")
    assert local == {
        "command": "/x/sift",
        "args": ["mcp", "serve"],
        "env": {"SIFT_HOME": "/Users/me/home"},
    }

    remote = mcp_install.json_entry("antigravity", transport="http", url="http://h:1/mcp")
    assert remote == {"serverUrl": "http://h:1/mcp"}
    assert mcp_install.config_path("antigravity").parts[-3:] == (
        ".gemini",
        "config",
        "mcp_config.json",
    )


def test_codex_toml_stdio_and_env(monkeypatch):
    _isolate(monkeypatch)
    monkeypatch.setenv("SIFT_WIKI_DIR", "/Users/me/wiki")

    snippet = mcp_install.toml_snippet()
    assert "[mcp_servers.chatsift-wiki]" in snippet
    assert 'command = "/x/sift"' in snippet
    assert 'args = ["mcp", "serve"]' in snippet
    assert "[mcp_servers.chatsift-wiki.env]" in snippet
    assert 'SIFT_WIKI_DIR = "/Users/me/wiki"' in snippet


def test_codex_toml_http(monkeypatch):
    _isolate(monkeypatch)
    snippet = mcp_install.toml_snippet(transport="http", url="http://h:1/mcp")

    assert snippet == '[mcp_servers.chatsift-wiki]\nurl = "http://h:1/mcp"\n'


def test_render_embeds_target_paths(monkeypatch):
    _isolate(monkeypatch)
    text = mcp_install.render_all()

    assert "Claude Code → " in text and ".claude.json" in text
    assert "Codex → " in text and "config.toml" in text
    assert "OpenCode → " in text and "opencode.json" in text
    assert "Gemini CLI → " in text and "settings.json" in text
    assert "Antigravity → " in text and "mcp_config.json" in text
    assert text.count("chatsift-wiki") >= 5


def test_json_entry_rejects_unknown_transport(monkeypatch):
    _isolate(monkeypatch)
    with pytest.raises(ValueError):
        mcp_install.json_entry("claude", transport="websocket")


def _sandbox(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for key in ("SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(mcp_install, "sift_argv", lambda: ["/x/sift"])
    return home


def test_install_merges_claude_and_keeps_other_state(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    path = home / ".claude.json"
    path.write_text(
        json.dumps(
            {"numStartups": 145, "mcpServers": {"other": {"command": "foo"}}},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    plans = mcp_install.install(("claude",))

    assert len(plans) == 1 and plans[0].changed
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["numStartups"] == 145
    assert set(data["mcpServers"]) == {"other", "chatsift-wiki"}
    assert data["mcpServers"]["chatsift-wiki"]["command"] == "/x/sift"
    assert data["mcpServers"]["chatsift-wiki"]["args"] == ["mcp", "serve"]
    backups = list((home / ".codex-backups").glob(".claude.json.*"))
    assert len(backups) == 1


def test_install_is_idempotent_and_skips_backup(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)

    mcp_install.install(("claude",))
    first = (home / ".claude.json").read_text(encoding="utf-8")
    backups = list((home / ".codex-backups").glob(".claude.json.*"))

    plans = mcp_install.install(("claude",))

    assert plans[0].changed is False
    assert (home / ".claude.json").read_text(encoding="utf-8") == first
    assert len(list((home / ".codex-backups").glob(".claude.json.*"))) == len(backups)


def test_install_remove_only_our_entry(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    path = home / ".claude.json"
    path.write_text(
        json.dumps({"mcpServers": {"other": {"command": "foo"}}}, indent=2),
        encoding="utf-8",
    )

    mcp_install.install(("claude",))
    mcp_install.install(("claude",), remove=True)

    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["mcpServers"]) == {"other"}


def test_backups_are_pruned_to_20(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    path = home / ".claude.json"
    path.write_text('{"mcpServers": {}}', encoding="utf-8")
    folder = home / ".codex-backups"
    folder.mkdir()
    for i in range(25):
        (folder / f".claude.json.2020-01-01-{i:06d}").write_text("old", encoding="utf-8")

    mcp_install.install(("claude",))

    assert len(list(folder.glob(".claude.json.*"))) == 20


def test_codex_merge_preserves_comment_and_other_servers(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    path = home / ".codex" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_text(
        '# 我的配置\nmodel = "gpt-5"\n\n[mcp_servers.other]\ncommand = "foo"\n\n'
        '[mcp_servers.chatsift-wiki]\nurl = "http://old/mcp"\n',
        encoding="utf-8",
    )

    mcp_install.install(("codex",))

    text = path.read_text(encoding="utf-8")
    assert "# 我的配置" in text
    assert 'model = "gpt-5"' in text
    assert "[mcp_servers.other]" in text
    assert "http://old/mcp" not in text
    assert 'command = "/x/sift"' in text

    import tomlkit

    data = tomlkit.parse(text)
    assert data["mcp_servers"]["chatsift-wiki"]["args"] == ["mcp", "serve"]


def test_codex_remove_keeps_other_servers(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    path = home / ".codex" / "config.toml"
    path.parent.mkdir(parents=True)
    path.write_text('[mcp_servers.other]\ncommand = "foo"\n', encoding="utf-8")

    mcp_install.install(("codex",))
    mcp_install.install(("codex",), remove=True)

    text = path.read_text(encoding="utf-8")
    assert "chatsift-wiki" not in text
    assert "[mcp_servers.other]" in text


def test_opencode_and_gemini_use_their_containers(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    (home / ".config" / "opencode").mkdir(parents=True)
    (home / ".gemini").mkdir()
    (home / ".config" / "opencode" / "opencode.json").write_text('{"mcp": {"x": {}}}', encoding="utf-8")
    (home / ".gemini" / "config").mkdir(parents=True)
    (home / ".gemini" / "settings.json").write_text('{"mcpServers": {}}', encoding="utf-8")
    (home / ".gemini" / "config" / "mcp_config.json").write_text('{"mcpServers": {}}', encoding="utf-8")

    mcp_install.install(("opencode", "gemini", "antigravity"))

    opencode = json.loads((home / ".config" / "opencode" / "opencode.json").read_text())
    assert set(opencode["mcp"]) == {"x", "chatsift-wiki"}
    assert opencode["mcp"]["chatsift-wiki"]["type"] == "local"

    gemini = json.loads((home / ".gemini" / "settings.json").read_text())
    assert gemini["mcpServers"]["chatsift-wiki"]["command"] == "/x/sift"

    antigravity = json.loads((home / ".gemini" / "config" / "mcp_config.json").read_text())
    assert antigravity["mcpServers"]["chatsift-wiki"]["command"] == "/x/sift"


def test_http_registration(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    (home / ".gemini").mkdir()
    (home / ".gemini" / "settings.json").write_text("{}", encoding="utf-8")

    mcp_install.install(("gemini",), transport="http", url="http://h:1/mcp")

    gemini = json.loads((home / ".gemini" / "settings.json").read_text())
    assert gemini["mcpServers"]["chatsift-wiki"] == {
        "httpUrl": "http://h:1/mcp",
        "timeout": 60000,
    }


def test_dry_run_does_not_write(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)

    plans = mcp_install.install(("claude",), dry_run=True)

    assert plans[0].changed
    assert not (home / ".claude.json").exists()


def test_invalid_json_aborts_before_writing(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    path = home / ".claude.json"
    path.write_text("{不是 JSON", encoding="utf-8")

    with pytest.raises(SystemExit):
        mcp_install.install(("claude",))

    assert path.read_text(encoding="utf-8") == "{不是 JSON"



def test_render_is_valid_json_for_json_agents(monkeypatch):
    _isolate(monkeypatch)
    for agent, key in (
        ("claude", "mcpServers"),
        ("opencode", "mcp"),
        ("gemini", "mcpServers"),
        ("antigravity", "mcpServers"),
    ):
        body = mcp_install.render(agent)
        payload = json.loads(body.split("\n", 1)[1])
        assert "chatsift-wiki" in payload[key]


def test_sift_argv_prefers_running_console_script(monkeypatch, tmp_path):
    import sys

    fake = tmp_path / "sift"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [str(fake)])

    assert mcp_install.sift_argv() == [str(fake.resolve())]



def _clear_sift_env(monkeypatch):
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)


def test_path_status_four_agent_states(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    _clear_sift_env(monkeypatch)
    monkeypatch.setenv("SIFT_HOME", "/new/home")
    monkeypatch.setattr(mcp_install, "sift_argv", lambda: ["/x/sift"])

    (home / ".claude.json").write_text(
        json.dumps(
            {"mcpServers": {"chatsift-wiki": {"command": "/x/sift", "env": {"SIFT_HOME": "/new/home"}}}}
        ),
        encoding="utf-8",
    )
    (home / ".codex").mkdir()
    (home / ".codex" / "config.toml").write_text(
        '[mcp_servers.chatsift-wiki]\ncommand = "/x/sift"\n'
        '[mcp_servers.chatsift-wiki.env]\nSIFT_HOME = "/old/home"\n',
        encoding="utf-8",
    )
    (home / ".config" / "opencode").mkdir(parents=True)
    (home / ".config" / "opencode" / "opencode.json").write_text(
        json.dumps({"mcp": {"chatsift-wiki": {"type": "remote", "url": "http://h/mcp"}}}),
        encoding="utf-8",
    )

    result = mcp_install.path_status()

    by_agent = {item["agent"]: item for item in result["agents"]}
    assert by_agent["claude"]["state"] == "ok"
    assert by_agent["codex"]["state"] == "stale"
    assert by_agent["codex"]["mismatched_keys"] == ["SIFT_HOME"]
    assert by_agent["codex"]["current"] == {"SIFT_HOME": "/old/home"}
    assert by_agent["opencode"]["state"] == "missing_env"
    assert by_agent["opencode"]["configured"] == {}
    assert by_agent["gemini"]["state"] == "not_registered"
    assert by_agent["gemini"]["registered"] is False
    assert by_agent["gemini"]["error"]
    assert result["stale"] == ["codex"]
    assert result["expected"] == {"SIFT_HOME": "/new/home"}
    for item in result["agents"]:
        for key in (
            "agent",
            "label",
            "path",
            "registered",
            "expected",
            "configured",
            "state",
            "error",
            "mismatched_keys",
            "current",
        ):
            assert key in item


def test_path_status_detects_stale_across_all_writing_formats(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    monkeypatch.setenv("SIFT_HOME", "/old/home")
    mcp_install.install()
    # OpenCode 用 environment，其他 JSON 用 env，Codex 用 TOML env 表
    opencode = json.loads((home / ".config/opencode/opencode.json").read_text(encoding="utf-8"))
    assert opencode["mcp"]["chatsift-wiki"]["environment"] == {"SIFT_HOME": "/old/home"}

    monkeypatch.setenv("SIFT_HOME", "/new/home")
    result = mcp_install.path_status()

    assert result["stale"] == ["claude", "codex", "opencode", "gemini", "antigravity"]
    by_agent = {item["agent"]: item for item in result["agents"]}
    for agent in mcp_install.AGENTS:
        assert by_agent[agent]["state"] == "stale"
        assert by_agent[agent]["mismatched_keys"] == ["SIFT_HOME"]
        assert by_agent[agent]["current"] == {"SIFT_HOME": "/old/home"}
        assert by_agent[agent]["configured"] == {"SIFT_HOME": "/old/home"}


def test_path_status_detects_leftover_old_path_key(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    monkeypatch.setenv("SIFT_VAULT", "/new/vault")
    (home / ".gemini").mkdir()
    (home / ".gemini" / "settings.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "chatsift-wiki": {
                        "env": {"SIFT_VAULT": "/new/vault", "SIFT_HOME": "/old/home"}
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    item = mcp_install.path_status(agents=("gemini",))["agents"][0]

    assert item["state"] == "stale"
    assert item["mismatched_keys"] == ["SIFT_HOME"]
    assert item["current"] == {"SIFT_HOME": "/old/home"}


def test_path_status_unreadable_bad_json_and_toml(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    monkeypatch.setenv("SIFT_HOME", "/new/home")
    (home / ".claude.json").write_text("{不是 JSON", encoding="utf-8")
    (home / ".codex").mkdir()
    (home / ".codex" / "config.toml").write_text("[mcp_servers.chatsift-wiki\n", encoding="utf-8")

    result = mcp_install.path_status(agents=("claude", "codex"))
    by_agent = {item["agent"]: item for item in result["agents"]}

    for agent in ("claude", "codex"):
        assert by_agent[agent]["state"] == "unreadable"
        assert by_agent[agent]["registered"] is False
        assert by_agent[agent]["configured"] is None
        assert by_agent[agent]["error"]
    assert result["stale"] == []
    assert (home / ".claude.json").read_text(encoding="utf-8") == "{不是 JSON"
    assert not (home / ".codex-backups").exists()


def test_path_status_cannot_compare_when_expected_empty(monkeypatch, tmp_path):
    _sandbox(monkeypatch, tmp_path)
    _clear_sift_env(monkeypatch)
    mcp_install.install(agents=("claude",), transport="http", url="http://h/mcp")

    result = mcp_install.path_status()

    assert result["expected"] == {}
    assert result["stale"] == []
    for item in result["agents"]:
        assert item["cannot_compare"] is True
        assert item["state"] != "stale"


def test_path_status_is_read_only(monkeypatch, tmp_path):
    home = _sandbox(monkeypatch, tmp_path)
    monkeypatch.setenv("SIFT_HOME", "/new/home")
    paths = [
        home / ".claude.json",
        home / ".codex" / "config.toml",
        home / ".config" / "opencode" / "opencode.json",
        home / ".gemini" / "settings.json",
        home / ".gemini" / "config" / "mcp_config.json",
    ]
    for agent, path in zip(mcp_install.AGENTS, paths, strict=True):
        path.parent.mkdir(parents=True, exist_ok=True)
        if agent == "codex":
            path.write_text(
                '[mcp_servers.chatsift-wiki]\n[mcp_servers.chatsift-wiki.env]\nSIFT_HOME = "/old"\n',
                encoding="utf-8",
            )
        elif agent == "opencode":
            path.write_text(
                json.dumps({"mcp": {"chatsift-wiki": {"environment": {"SIFT_HOME": "/old"}}}}),
                encoding="utf-8",
            )
        else:
            path.write_text(
                json.dumps({"mcpServers": {"chatsift-wiki": {"env": {"SIFT_HOME": "/old"}}}}),
                encoding="utf-8",
            )
    before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths]

    mcp_install.path_status()
    mcp_install.render_status(mcp_install.path_status())

    after = [(p.read_bytes(), p.stat().st_mtime_ns) for p in paths]
    assert before == after
    assert not (home / ".codex-backups").exists()
