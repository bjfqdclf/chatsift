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
    assert text.count("chatsift-wiki") >= 4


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
    (home / ".gemini" / "settings.json").write_text('{"mcpServers": {}}', encoding="utf-8")

    mcp_install.install(("opencode", "gemini"))

    opencode = json.loads((home / ".config" / "opencode" / "opencode.json").read_text())
    assert set(opencode["mcp"]) == {"x", "chatsift-wiki"}
    assert opencode["mcp"]["chatsift-wiki"]["type"] == "local"

    gemini = json.loads((home / ".gemini" / "settings.json").read_text())
    assert gemini["mcpServers"]["chatsift-wiki"]["command"] == "/x/sift"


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
    for agent, key in (("claude", "mcpServers"), ("opencode", "mcp"), ("gemini", "mcpServers")):
        body = mcp_install.render(agent)
        payload = json.loads(body.split("\n", 1)[1])
        assert "chatsift-wiki" in payload[key]


def test_sift_argv_prefers_running_console_script(monkeypatch, tmp_path):
    import sys

    fake = tmp_path / "sift"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [str(fake)])

    assert mcp_install.sift_argv() == [str(fake.resolve())]

