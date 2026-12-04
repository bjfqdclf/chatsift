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

