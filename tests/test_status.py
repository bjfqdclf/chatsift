"""体检模块测试：只读检查，不修改任何文件。"""

import json
from datetime import date, datetime

import pytest

from chatsift import status


@pytest.fixture
def preflight_ready(monkeypatch):
    """让定时任务预检就绪，避免依赖本机安装的 agent 与模型配置。"""
    from chatsift import schedule

    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    monkeypatch.setattr(
        schedule.api,
        "current",
        lambda: {"base_url": "https://example.test/v1", "api_key": "sk-test", "model": "m"},
    )


def test_check_vault_fails_when_missing(tmp_path):
    check = status.check_vault(tmp_path / "nope")
    assert check.level == status.FAIL
    assert "不存在" in check.title


def test_check_vault_warns_when_no_notes(tmp_path):
    (tmp_path / "Daily").mkdir()
    check = status.check_vault(tmp_path)
    assert check.level == status.WARN
    assert "还没有笔记" in check.detail


def test_check_vault_ok_and_counts_notes(tmp_path):
    daily = tmp_path / "Daily"
    daily.mkdir()
    (daily / "2026-11-30-claude.md").write_text("x", encoding="utf-8")
    (daily / "2026-12-01-codex.md").write_text("x", encoding="utf-8")
    check = status.check_vault(tmp_path)
    assert check.level == status.OK
    assert "2 篇" in check.detail


def test_check_hook_detects_configured(tmp_path):
    path = tmp_path / "hooks.json"
    path.write_text(
        json.dumps(
            {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "/usr/bin/sift hook"}]}]}}
        ),
        encoding="utf-8",
    )
    check = status.check_hook("codex", path)
    assert check.level == status.OK


def test_check_hook_warns_when_file_missing(tmp_path):
    check = status.check_hook("claude", tmp_path / "settings.json")
    assert check.level == status.WARN
    assert "不存在" in check.detail


def test_check_hook_warns_when_other_hooks_only(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"hooks": {"Stop": [{"hooks": [{"command": "other-tool"}]}]}}),
        encoding="utf-8",
    )
    check = status.check_hook("claude", path)
    assert check.level == status.WARN
    assert "setup-hooks" in check.detail


def test_check_hook_tolerates_broken_json(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{ 不是 json", encoding="utf-8")
    assert status.check_hook("claude", path).level == status.WARN


def test_check_antigravity_hook_detects_native_format(tmp_path):
    path = tmp_path / "hooks.json"
    path.write_text(
        json.dumps(
            {
                "sift": {
                    "Stop": [
                        {"type": "command", "command": "/usr/bin/sift hook --source antigravity", "timeout": 60}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    assert status.check_antigravity_hook(path).level == status.OK


def test_check_antigravity_hook_warns_missing_or_other(tmp_path):
    assert status.check_antigravity_hook(tmp_path / "missing.json").level == status.WARN
    path = tmp_path / "hooks.json"
    path.write_text(
        json.dumps({"other": {"Stop": [{"type": "command", "command": "lint"}]}}),
        encoding="utf-8",
    )
    check = status.check_antigravity_hook(path)
    assert check.level == status.WARN
    assert "setup-hooks" in check.detail
    bad = tmp_path / "bad.json"
    bad.write_text("{bad", encoding="utf-8")
    assert status.check_antigravity_hook(bad).level == status.WARN


def _write_codex_hooks(path, commands):
    stop = [
        {"hooks": [{"type": "command", "command": command}]} for command in commands
    ]
    path.write_text(json.dumps({"hooks": {"Stop": stop}}), encoding="utf-8")


def _codex_state_key(hooks_path, event="stop", outer=0, inner=0):
    return f"{hooks_path}:{event}:{outer}:{inner}"


def test_check_codex_trust_without_state(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(hooks, ["/usr/local/bin/sift hook --source codex"])
    config = tmp_path / "config.toml"
    config.write_text('model = "gpt-5.6-sol"\n', encoding="utf-8")
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert "尚未信任" in check.title
    assert "/hooks" in check.detail


def test_check_codex_trust_ok_with_sift_state(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(hooks, ["/usr/local/bin/sift hook --source codex"])
    config = tmp_path / "config.toml"
    key = _codex_state_key(hooks)
    config.write_text(f'[hooks.state."{key}"]\ntrusted = true\n', encoding="utf-8")
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.OK
    assert "已信任" in check.title
    assert key in check.detail


def test_check_codex_trust_accepts_real_trusted_hash(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(
        hooks,
        [
            "/Users/me/.local/share/uv/tools/chatsift/bin/sift hook --source codex",
        ],
    )
    config = tmp_path / "config.toml"
    key = _codex_state_key(hooks)
    config.write_text(
        f"""
[hooks.state."/Users/me/.codex/hooks.json:permission_request:0:0"]
trusted_hash = "sha256:aaa"

[hooks.state."{key}"]
trusted_hash = "sha256:feadd04e557739c1d40e0ce0aac43f97efaa5d65915944110a5d1d7afb47c4a9"
""",
        encoding="utf-8",
    )
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.OK
    assert key in check.detail


def test_check_codex_trust_ignores_other_hook_state(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(hooks, ["/usr/local/bin/sift hook --source codex"])
    config = tmp_path / "config.toml"
    config.write_text(
        '[hooks.state."/other/hooks.json:stop:0:0"]\ntrusted = true\n', encoding="utf-8"
    )
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert "/hooks" in check.detail
    assert check.title != "Codex hook 已信任"


def test_check_codex_trust_other_trusted_but_sift_false(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(hooks, ["/usr/local/bin/sift hook --source codex"])
    config = tmp_path / "config.toml"
    key = _codex_state_key(hooks)
    config.write_text(
        f'[hooks.state."other-tool"]\ntrusted = true\n\n'
        f'[hooks.state."{key}"]\ntrusted = false\n',
        encoding="utf-8",
    )
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert "尚未信任" in check.title
    assert "/hooks" in check.detail


def test_check_codex_trust_other_trusted_but_sift_missing(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(hooks, ["/usr/local/bin/sift hook --source codex"])
    config = tmp_path / "config.toml"
    config.write_text(
        '[hooks.state."/other/hooks.json:stop:1:0"]\ntrusted = true\n',
        encoding="utf-8",
    )
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert "/hooks" in check.detail


def test_check_codex_trust_warns_when_config_missing(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(hooks, ["/usr/local/bin/sift hook --source codex"])
    check = status.check_codex_trust(tmp_path / "config.toml", hooks)
    assert check.level == status.WARN
    assert "/hooks" in check.detail


def test_check_codex_trust_handles_bad_toml(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(hooks, ["/usr/local/bin/sift hook --source codex"])
    config = tmp_path / "config.toml"
    config.write_text("[hooks.state.\nbroken = ", encoding="utf-8")
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert "待确认" in check.title
    assert "/hooks" in check.detail


def test_check_codex_trust_handles_missing_or_bad_hooks_json(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('[hooks.state."abc"]\ntrusted = true\n', encoding="utf-8")
    missing = status.check_codex_trust(config, tmp_path / "hooks.json")
    assert missing.level == status.WARN
    assert "/hooks" in missing.detail

    bad = tmp_path / "bad.json"
    bad.write_text("{bad", encoding="utf-8")
    check = status.check_codex_trust(config, bad)
    assert check.level == status.WARN
    assert "待确认" in check.title

    other = tmp_path / "other.json"
    _write_codex_hooks(other, ["/usr/bin/other-tool"])
    check = status.check_codex_trust(config, other)
    assert check.level == status.WARN
    assert "/hooks" in check.detail


def test_check_codex_trust_non_bool_or_missing_trusted_is_uncertain(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(hooks, ["/usr/local/bin/sift hook --source codex"])
    config = tmp_path / "config.toml"
    key = _codex_state_key(hooks)
    config.write_text(f'[hooks.state."{key}"]\ntrusted = "yes"\n', encoding="utf-8")
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert "待确认" in check.title

    config.write_text(f'[hooks.state."{key}"]\ntrusted_hash = ""\n', encoding="utf-8")
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert "待确认" in check.title

    config.write_text(f'[hooks.state."{key}"]\nfoo = true\n', encoding="utf-8")
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert "待确认" in check.title


def test_check_codex_trust_unknown_legacy_key_is_not_ok(tmp_path):
    hooks = tmp_path / "hooks.json"
    _write_codex_hooks(hooks, ["/usr/local/bin/sift hook --source codex"])
    config = tmp_path / "config.toml"
    config.write_text('[hooks.state."abc"]\ntrusted = true\n', encoding="utf-8")
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert check.title != "Codex hook 已信任"


def test_check_codex_trust_multiple_sift_entries_partial(tmp_path):
    hooks = tmp_path / "hooks.json"
    stop = [
        {"hooks": [{"type": "command", "command": "/usr/bin/sift hook --source codex"}]},
        {"hooks": [{"type": "command", "command": "/usr/bin/other-tool"}]},
        {"hooks": [{"type": "command", "command": "/usr/bin/sift hook --source codex"}]},
    ]
    hooks.write_text(json.dumps({"hooks": {"Stop": stop}}), encoding="utf-8")
    config = tmp_path / "config.toml"
    key0 = _codex_state_key(hooks, outer=0, inner=0)
    key2 = _codex_state_key(hooks, outer=2, inner=0)
    config.write_text(
        f'[hooks.state."{key0}"]\ntrusted = true\n\n'
        f'[hooks.state."{key2}"]\ntrusted = false\n',
        encoding="utf-8",
    )
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.WARN
    assert "尚未信任" in check.title

    config.write_text(
        f'[hooks.state."{key0}"]\ntrusted = true\n\n'
        f'[hooks.state."{key2}"]\ntrusted_hash = "sha256:ok"\n',
        encoding="utf-8",
    )
    check = status.check_codex_trust(config, hooks)
    assert check.level == status.OK
    assert key0 in check.detail and key2 in check.detail


def test_check_skill_warns_when_not_installed(tmp_path):
    check = status.check_skill("claude", tmp_path / "skills")
    assert check.level == status.WARN
    assert "未安装" in check.title


def test_check_skill_ok_when_matches_repo(tmp_path):
    from chatsift.skills import render_skill_document

    base = tmp_path / "skills"
    dest = base / status.DEFAULT_SKILL
    dest.mkdir(parents=True)
    (dest / "SKILL.md").write_text(render_skill_document(status.DEFAULT_SKILL), encoding="utf-8")
    assert status.check_skill("claude", base).level == status.OK


def test_check_skill_warns_when_outdated(tmp_path):
    base = tmp_path / "skills"
    dest = base / status.DEFAULT_SKILL
    dest.mkdir(parents=True)
    (dest / "SKILL.md").write_text("旧版本", encoding="utf-8")
    check = status.check_skill("codex", base)
    assert check.level == status.WARN
    assert "过期" in check.title


def test_check_recent_reports_newest(tmp_path):
    daily = tmp_path / "Daily"
    daily.mkdir()
    (daily / "2026-11-29-claude.md").write_text("x", encoding="utf-8")
    (daily / "2026-11-30-codex.md").write_text("x", encoding="utf-8")
    check = status.check_recent(tmp_path)
    assert check.level == status.OK
    assert "2026-11-30" in check.title and "codex" in check.title


def test_check_recent_warns_when_empty(tmp_path):
    (tmp_path / "Daily").mkdir()
    assert status.check_recent(tmp_path).level == status.WARN


def test_recent_notes_reads_date_folders(tmp_path):
    day = tmp_path / "Daily" / "2026-11-30"
    day.mkdir(parents=True)
    (day / "claude.md").write_text("x", encoding="utf-8")
    (day / "codex.md").write_text("x", encoding="utf-8")

    notes = status.recent_notes(tmp_path)
    assert [p.name for p in notes] == ["codex.md", "claude.md"]


def test_recent_notes_mixes_new_and_legacy_layouts(tmp_path):
    daily = tmp_path / "Daily"
    daily.mkdir()
    (daily / "2026-11-29-claude.md").write_text("x", encoding="utf-8")
    day = daily / "2026-11-30"
    day.mkdir()
    (day / "codex.md").write_text("x", encoding="utf-8")

    notes = status.recent_notes(tmp_path, limit=2)
    assert notes[0].parent.name == "2026-11-30"
    assert notes[1].name == "2026-11-29-claude.md"


def test_check_layout_warns_on_legacy_names(tmp_path):
    daily = tmp_path / "Daily"
    daily.mkdir()
    (daily / "2026-11-30-claude.md").write_text("x", encoding="utf-8")

    check = status.check_layout(tmp_path)
    assert check.level == status.WARN
    assert "1 篇" in check.title
    assert "sift migrate" in check.detail


def test_check_layout_ok_for_date_folders(tmp_path):
    day = tmp_path / "Daily" / "2026-11-30"
    day.mkdir(parents=True)
    (day / "claude.md").write_text("x", encoding="utf-8")

    check = status.check_layout(tmp_path)
    assert check.level == status.OK


def test_recent_notes_orders_newest_first(tmp_path):
    daily = tmp_path / "Daily"
    daily.mkdir()
    for name in ("2026-11-01-a.md", "2026-11-30-b.md", "2026-11-15-c.md"):
        (daily / name).write_text("x", encoding="utf-8")
    names = [p.name for p in status.recent_notes(tmp_path, limit=2)]
    assert names == ["2026-11-30-b.md", "2026-11-15-c.md"]


def test_collect_returns_all_checks():
    checks = status.collect()
    assert len(checks) == 23
    assert all(check.level in (status.OK, status.WARN, status.FAIL) for check in checks)


def test_check_paths_reports_legacy_layout(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_VAULT", str(tmp_path))
    check = status.check_paths()
    assert check.level == status.OK
    assert "旧布局" in check.title
    assert "sift init" in check.detail


def test_check_paths_reports_knowledge_layout(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_HOME", str(tmp_path))
    check = status.check_paths()
    assert check.level == status.OK
    assert "新布局" in check.title
    assert str(tmp_path / "chatsift-knowledge") in check.title


def test_check_vault_counts_raw_sessions(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_HOME", str(tmp_path))
    sessions = tmp_path / "chatsift-knowledge" / "raw" / "sessions" / "2026-12-01"
    sessions.mkdir(parents=True)
    (sessions / "claude.md").write_text("x", encoding="utf-8")

    check = status.check_vault()

    assert check.level == status.OK
    assert "raw/sessions/" in check.detail
    assert "1 篇" in check.detail


def test_check_mcp_paths_warns_when_snapshot_differs(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_HOME", str(tmp_path))
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "chatsift-wiki": {"env": {"SIFT_VAULT": "/old/vault"}}
                }
            }
        ),
        encoding="utf-8",
    )

    check = status.check_mcp_paths({"gemini": path})

    assert check.level == status.WARN
    assert "已过期" in check.title


def test_check_mcp_paths_ok_when_snapshot_matches(tmp_path, monkeypatch):
    monkeypatch.setenv("SIFT_HOME", str(tmp_path))
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "chatsift-wiki": {"env": {"SIFT_HOME": str(tmp_path)}}
                }
            }
        ),
        encoding="utf-8",
    )

    check = status.check_mcp_paths({"gemini": path})

    assert check.level == status.OK


def test_check_api_ok_when_unset(monkeypatch):
    monkeypatch.delenv("SIFT_API_BASE_URL", raising=False)
    monkeypatch.delenv("SIFT_API_KEY", raising=False)
    monkeypatch.delenv("SIFT_API_MODEL", raising=False)

    check = status.check_api()

    assert check.level == status.OK
    assert "未配置" in check.title


def test_check_api_warns_when_incomplete(monkeypatch):
    monkeypatch.setenv("SIFT_API_BASE_URL", "https://x/v1")
    monkeypatch.delenv("SIFT_API_KEY", raising=False)
    monkeypatch.setenv("SIFT_API_MODEL", "m")

    check = status.check_api()

    assert check.level == status.WARN
    assert "API Key" in check.detail


def test_check_api_reports_model_and_masks_key(monkeypatch):
    monkeypatch.setenv("SIFT_API_BASE_URL", "https://x/v1")
    monkeypatch.setenv("SIFT_API_KEY", "sk-1234567890abcd")
    monkeypatch.setenv("SIFT_API_MODEL", "gpt-4o-mini")

    check = status.check_api()

    assert check.level == status.OK
    assert "gpt-4o-mini" in check.title
    assert "sk-1234567890abcd" not in check.detail
    assert "sk-…abcd" in check.detail


def test_check_agents_ok_when_both_installed(monkeypatch):
    from chatsift import summarize

    monkeypatch.setattr(summarize, "agent_available", lambda source: True)
    check = status.check_agents()
    assert check.level == status.OK
    assert "Claude Code" in check.title and "Codex" in check.title


def test_check_agents_warns_when_one_missing(monkeypatch):
    from chatsift import summarize

    monkeypatch.setattr(summarize, "agent_available", lambda source: source == "claude")
    check = status.check_agents()
    assert check.level == status.WARN
    assert "没找到" in check.detail


def test_check_agents_fails_when_none_installed(monkeypatch):
    from chatsift import summarize

    monkeypatch.setattr(summarize, "agent_available", lambda source: False)
    check = status.check_agents()
    assert check.level == status.FAIL


def test_check_line_includes_detail():
    check = status.Check(status.OK, "标题", "细节")
    assert check.line().splitlines() == ["✅ 标题", "   细节"]


def test_has_problem_flags_warn_and_fail():
    assert status.has_problem([status.Check(status.OK, "a")]) is False
    assert status.has_problem([status.Check(status.WARN, "a")]) is True
    assert status.has_problem([status.Check(status.FAIL, "a")]) is True


def test_check_summaries_warns_without_digest(tmp_path):
    (tmp_path / "Daily").mkdir()
    check = status.check_summaries(tmp_path)
    assert check.level == status.WARN
    assert "sift digest" in check.detail


def test_check_summaries_counts_days_and_pages(tmp_path):
    (tmp_path / "DailySiftWiki").mkdir()
    (tmp_path / "DailySiftWiki" / "2026-11-30.md").write_text("x", encoding="utf-8")
    (tmp_path / "DailySiftWiki" / "2026-12-01.md").write_text("x", encoding="utf-8")
    pages = tmp_path / "SiftWiki" / "concepts"
    pages.mkdir(parents=True)
    (pages / "git.md").write_text("x", encoding="utf-8")
    (tmp_path / "SiftWiki" / "index.md").write_text("x", encoding="utf-8")
    backups = tmp_path / "SiftWiki" / ".backups" / "20261204-100000" / "concepts"
    backups.mkdir(parents=True)
    (backups / "git.md").write_text("x", encoding="utf-8")

    check = status.check_summaries(tmp_path)
    assert check.level == status.OK
    assert "已汇总 2 天" in check.detail
    assert "编译 1 页" in check.detail
    assert "最近 2026-12-01" in check.detail


def test_check_opencode_hook_detects_plugin(tmp_path):
    plugin = tmp_path / "chatsift-hook.js"
    plugin.write_text("// sift hook\n", encoding="utf-8")
    assert status.check_opencode_hook(plugin).level == status.OK
    assert status.check_opencode_hook(tmp_path / "missing.js").level == status.WARN


def test_check_mcp_warns_when_nothing_registered():
    check = status.check_mcp(paths={})
    assert check.level == status.WARN
    assert "MCP 未注册" in check.title
    assert "sift mcp install" in check.detail


def test_check_mcp_counts_json_and_toml(tmp_path):
    claude = tmp_path / "claude.json"
    claude.write_text(
        json.dumps({"mcpServers": {"chatsift-wiki": {"command": "sift"}}}),
        encoding="utf-8",
    )
    codex = tmp_path / "config.toml"
    codex.write_text('[mcp_servers.chatsift-wiki]\ncommand = "sift"\n', encoding="utf-8")
    opencode = tmp_path / "opencode.json"
    opencode.write_text(json.dumps({"mcp": {"other": {}}}), encoding="utf-8")

    check = status.check_mcp(
        paths={"claude": claude, "codex": codex, "opencode": opencode, "gemini": None}
    )

    assert check.level == status.OK
    assert "Claude Code" in check.title and "Codex" in check.title
    assert "OpenCode" in check.detail and "Gemini CLI" in check.detail


def test_check_mcp_all_agents(tmp_path):
    claude = tmp_path / "claude.json"
    claude.write_text(json.dumps({"mcpServers": {"chatsift-wiki": {}}}), encoding="utf-8")
    codex = tmp_path / "config.toml"
    codex.write_text('[mcp_servers.chatsift-wiki]\nurl = "http://h/mcp"\n', encoding="utf-8")
    opencode = tmp_path / "opencode.json"
    opencode.write_text(json.dumps({"mcp": {"chatsift-wiki": {}}}), encoding="utf-8")
    gemini = tmp_path / "settings.json"
    gemini.write_text(json.dumps({"mcpServers": {"chatsift-wiki": {}}}), encoding="utf-8")
    antigravity = tmp_path / "mcp_config.json"
    antigravity.write_text(json.dumps({"mcpServers": {"chatsift-wiki": {}}}), encoding="utf-8")

    check = status.check_mcp(
        paths={
            "claude": claude,
            "codex": codex,
            "opencode": opencode,
            "gemini": gemini,
            "antigravity": antigravity,
        }
    )

    assert check.level == status.OK
    assert "全部" in check.title


def test_check_mcp_tolerates_broken_files(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{不是 JSON", encoding="utf-8")
    check = status.check_mcp(paths={"claude": bad})
    assert check.level == status.WARN


def _seed_wiki(tmp_path, *, with_map=True, with_relations=True):
    root = tmp_path / "SiftWiki"
    (root / "concepts").mkdir(parents=True)
    (root / "skills").mkdir(parents=True)
    page = (
        "---\ntitle: {title}\ntype: concept\ntags: [git]\n"
        "sources:\n  - DailySiftWiki/2026-12-01.md\nupdated: 2026-12-05\n---\n\n## 一句话\n\n正文。\n"
    )
    (root / "concepts" / "a.md").write_text(page.format(title="A 页"), encoding="utf-8")
    (root / "concepts" / "b.md").write_text(page.format(title="B 页"), encoding="utf-8")
    if with_relations:
        for name in ("a.md", "b.md"):
            path = root / "concepts" / name
            path.write_text(
                path.read_text(encoding="utf-8")
                + "\n## 相关页面\n\n<!-- sift:related:start -->\n<!-- sift:related:end -->\n",
                encoding="utf-8",
            )
    if with_map:
        from chatsift import wiki_map
        from chatsift.wiki_index import WikiIndex

        (root / "map.md").write_text(
            wiki_map.render_map(WikiIndex(root)), encoding="utf-8"
        )
    return root


def test_check_wiki_map_ok(tmp_path):
    _seed_wiki(tmp_path)
    check = status.check_wiki_map(tmp_path)
    assert check.level == status.OK
    assert "map.md" in check.title


def test_check_wiki_map_warns_when_missing(tmp_path):
    _seed_wiki(tmp_path, with_map=False)
    check = status.check_wiki_map(tmp_path)
    assert check.level == status.WARN
    assert "sift wiki map" in check.detail


def test_check_wiki_map_warns_when_relations_stale(tmp_path):
    _seed_wiki(tmp_path, with_relations=False)
    check = status.check_wiki_map(tmp_path)
    assert check.level == status.WARN
    assert "sift wiki link" in check.detail


def test_check_wiki_map_warns_without_pages(tmp_path):
    (tmp_path / "SiftWiki").mkdir()
    check = status.check_wiki_map(tmp_path)
    assert check.level == status.WARN
    assert "sift compile" in check.detail


def test_check_summaries_ignores_map_page(tmp_path):
    (tmp_path / "DailySiftWiki").mkdir()
    (tmp_path / "DailySiftWiki" / "2026-11-30.md").write_text("x", encoding="utf-8")
    pages = tmp_path / "SiftWiki" / "concepts"
    pages.mkdir(parents=True)
    (pages / "git.md").write_text("x", encoding="utf-8")
    (tmp_path / "SiftWiki" / "map.md").write_text("x", encoding="utf-8")

    check = status.check_summaries(tmp_path)
    assert "编译 1 页" in check.detail


def test_check_schedule_unconfigured(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    check = status.check_schedule()
    assert check.level == status.OK
    assert "未配置" in check.title
    assert "sift schedule set" in check.detail
    assert schedule.schedule_config_path() == tmp_path / "config" / "chatsift" / "schedule.json"


def test_check_schedule_warns_when_config_invalid(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    path = schedule.schedule_config_path()
    path.parent.mkdir(parents=True)
    path.write_text("{bad", encoding="utf-8")
    check = status.check_schedule()
    assert check.level == status.WARN
    assert "无效" in check.title


def test_check_schedule_warns_when_not_installed(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: False)
    schedule.save_schedule(
        schedule.Schedule(time="23:30", target=schedule.TARGET_YESTERDAY, sources=("claude",))
    )
    check = status.check_schedule()
    assert check.level == status.WARN
    assert "未安装" in check.title
    assert "sift schedule enable" in check.detail


def test_check_schedule_ok_when_installed(tmp_path, monkeypatch, preflight_ready):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(
        schedule,
        "next_run",
        lambda cfg, now=None: __import__("datetime").datetime(
            2026, 12, 16, 8, 0, tzinfo=schedule.TZ
        ),
    )
    schedule.save_schedule(
        schedule.Schedule(
            time="08:00", target=schedule.TARGET_YESTERDAY, sources=("claude", "codex")
        )
    )
    check = status.check_schedule()
    assert check.level == status.OK
    assert "08:00" in check.title
    assert "前一天" in check.title
    assert "12-16 08:00" in check.detail
    assert "claude、codex" in check.detail


def test_check_schedule_disabled(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    schedule.save_schedule(
        schedule.Schedule(
            time="23:30", sources=("claude",), enabled=False
        )
    )
    check = status.check_schedule()
    assert check.level == status.OK
    assert "已停用" in check.title
    assert "清理" in check.detail


def test_check_schedule_warns_when_record_needs_retry(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    record = schedule._new_record(
        __import__("datetime").datetime(2026, 12, 19, 23, 30, tzinfo=schedule.TZ),
        __import__("datetime").date(2026, 12, 19),
    )
    record.update({"state": "missed_window", "last_error": "超出补跑窗口"})
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(
        __import__("datetime").datetime(2026, 12, 1, 0, 0, tzinfo=schedule.TZ)
    )
    state["fingerprint"] = schedule.schedule_fingerprint(schedule.load_schedule())
    state["targets"] = {"2026-12-19": record}
    schedule.save_state(state)
    check = status.check_schedule()
    assert check.level == status.WARN
    assert "1 条" in check.title
    assert "sift schedule history" in check.detail


def test_check_schedule_hints_old_scheduler_without_heartbeat(tmp_path, monkeypatch, preflight_ready):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: False)
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    check = status.check_schedule()
    assert check.level == status.OK
    assert "旧系统调度缺少心跳" in check.detail


def test_check_schedule_warns_when_only_last_run_failed(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    schedule.save_last_run(
        {
            "version": 1,
            "started_at": "2026-12-22T10:36:00+08:00",
            "finished_at": "2026-12-22T10:37:00+08:00",
            "date": "2026-12-22",
            "target": "today",
            "trigger": "now",
            "trigger_label": "立即运行",
            "exit_code": 1,
            "sources": {"claude": "failed"},
            "digest_status": "skipped",
            "compile_status": "skipped",
            "errors": ["claude: 模型不可用"],
            "conflicts": ["compile: concepts/a.md（已修改）"],
        }
    )
    check = status.check_schedule()
    assert check.level == status.WARN
    assert check.title == "最近一次定时任务执行失败（2026-12-22）"
    assert "2026-12-22" in check.detail
    assert "claude: 模型不可用" in check.detail
    assert "compile: concepts/a.md（已修改）" in check.detail
    assert "sift schedule show" in check.detail
    assert "sift schedule retry 2026-12-22" in check.detail


def test_check_schedule_ok_when_last_run_success_or_corrupt(tmp_path, monkeypatch, preflight_ready):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    schedule.save_last_run(
        {
            "version": 1,
            "date": "2026-12-22",
            "target": "today",
            "trigger": "scheduled",
            "exit_code": 0,
            "sources": {"claude": "ok"},
            "digest_status": "ok",
            "compile_status": "ok",
            "errors": [],
            "conflicts": [],
        }
    )
    check = status.check_schedule()
    assert check.level == status.OK
    assert "最近一次定时任务" not in check.title

    schedule.schedule_last_run_path().write_text("{bad", encoding="utf-8")
    check = status.check_schedule()
    assert check.level == status.OK


def test_check_schedule_keeps_retryable_warning_over_last_run_failure(
    tmp_path, monkeypatch
):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    record = schedule._new_record(
        __import__("datetime").datetime(2026, 12, 19, 23, 30, tzinfo=schedule.TZ),
        __import__("datetime").date(2026, 12, 19),
    )
    record.update({"state": "missed_window", "last_error": "超出补跑窗口"})
    state = schedule._empty_state()
    state["anchor"] = schedule._iso(
        __import__("datetime").datetime(2026, 12, 1, 0, 0, tzinfo=schedule.TZ)
    )
    state["fingerprint"] = schedule.schedule_fingerprint(schedule.load_schedule())
    state["targets"] = {"2026-12-19": record}
    schedule.save_state(state)
    schedule.save_last_run(
        {
            "version": 1,
            "date": "2026-12-22",
            "exit_code": 1,
            "errors": ["claude: 模型不可用"],
        }
    )
    check = status.check_schedule()
    assert check.level == status.WARN
    assert "1 条失败或错过补跑窗口" in check.title
    assert "最近一次定时任务执行失败" not in check.title


def test_check_schedule_warns_on_preflight_issue(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: False)
    monkeypatch.setattr(
        schedule.api,
        "current",
        lambda: {"base_url": "https://x", "api_key": "k", "model": "m"},
    )
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))

    check = status.check_schedule()
    assert check.level == status.WARN
    assert "启用前检查" in check.title
    assert "Claude Code" in check.title
    assert "Claude Code" in check.detail
    assert "PATH" in check.detail or "安装" in check.detail

    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    fixed = status.check_schedule()
    assert fixed.level == status.OK
    assert "启用前检查" not in fixed.title


def test_check_schedule_only_summary_does_not_warn_missing_api(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    monkeypatch.setattr(
        schedule.api, "current", lambda: {"base_url": "", "api_key": "", "model": ""}
    )
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    )

    check = status.check_schedule()
    assert check.level == status.OK
    assert "汇总模型接口" not in check.title
    assert "Claude Code" not in check.detail


def test_check_schedule_disabled_keeps_ok_and_mentions_preflight(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: False)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: False)
    monkeypatch.setattr(
        schedule.api,
        "current",
        lambda: {"base_url": "", "api_key": "", "model": ""},
    )
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude",), enabled=False)
    )

    check = status.check_schedule()
    assert check.level == status.OK
    assert "已停用" in check.title
    assert "Claude Code" in check.detail
    assert "汇总模型接口" in check.detail


def test_check_schedule_keeps_existing_warnings_and_appends_preflight(
    tmp_path, monkeypatch
):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: False)
    monkeypatch.setattr(
        schedule.api,
        "current",
        lambda: {"base_url": "", "api_key": "", "model": ""},
    )
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    schedule.save_last_run(
        {
            "version": 1,
            "date": "2026-12-22",
            "exit_code": 1,
            "errors": ["claude: 模型不可用"],
        }
    )

    check = status.check_schedule()
    assert check.level == status.WARN
    assert check.title == "最近一次定时任务执行失败（2026-12-22）"
    assert "claude: 模型不可用" in check.detail
    assert "启用前检查：" in check.detail
    assert "Claude Code" in check.detail
    assert "汇总模型接口" in check.detail


def test_check_schedule_preflight_probe_exception_is_warn_not_crash(
    tmp_path, monkeypatch
):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))

    def boom(cfg):
        raise RuntimeError("探测异常")

    monkeypatch.setattr(schedule, "preflight", boom)
    check = status.check_schedule()
    assert check.level == status.WARN
    assert "启用前检查" in check.title
    assert "探测异常" in check.detail


def _manual_record(schedule, *, day, started_at, exit_code=1, errors=None):
    return schedule.build_manual_record(
        schedule.RunResult(
            day=day,
            target=schedule.TARGET_TODAY,
            sources={"claude": "failed" if exit_code else "ok"},
            digest_status="failed" if exit_code else "ok",
            compile_status="skipped",
            errors=errors or [],
            exit_code=exit_code,
            trigger=schedule.TRIGGER_NOW,
        ),
        started_at=started_at,
        finished_at=started_at.replace(minute=started_at.minute + 1),
        record_id=f"now-{started_at:%Y%m%d-%H%M%S}",
    )


def _save_manual_records(schedule, records, *, targets=None):
    state = schedule._empty_state()
    state["manual_records"] = records
    if targets:
        state["targets"] = targets
    schedule.save_state(
        state,
        now=datetime(2026, 12, 23, 12, 0, tzinfo=schedule.TZ),
    )


def test_check_schedule_warns_when_latest_manual_failure_not_in_last_run(
    tmp_path, monkeypatch
):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    )
    _save_manual_records(
        schedule,
        [
            _manual_record(
                schedule,
                day=date(2026, 12, 20),
                started_at=datetime(2026, 12, 20, 8, 0, tzinfo=schedule.TZ),
                errors=["claude: 模型不可用"],
            )
        ],
    )
    schedule.save_last_run(
        {
            "version": 1,
            "started_at": "2026-12-18T23:30:00+08:00",
            "date": "2026-12-18",
            "trigger": "scheduled",
            "exit_code": 0,
        }
    )
    check = status.check_schedule()
    assert check.level == status.WARN
    assert check.title == "最近一次立即运行失败（2026-12-20）"
    assert "claude: 模型不可用" in check.detail
    assert "sift schedule history" in check.detail
    assert "启用前检查" in check.detail


def test_check_schedule_does_not_repeat_warning_for_same_manual_failure(
    tmp_path, monkeypatch
):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    )
    started = datetime(2026, 12, 20, 8, 0, tzinfo=schedule.TZ)
    _save_manual_records(
        schedule,
        [
            _manual_record(
                schedule,
                day=date(2026, 12, 20),
                started_at=started,
                errors=["claude: 模型不可用"],
            )
        ],
    )
    schedule.save_last_run(
        {
            "version": 1,
            "started_at": schedule._iso(started),
            "finished_at": schedule._iso(started),
            "date": "2026-12-20",
            "trigger": "now",
            "trigger_label": "立即运行",
            "exit_code": 1,
            "errors": ["claude: 模型不可用"],
        }
    )
    check = status.check_schedule()
    assert check.level == status.WARN
    assert check.title == "最近一次定时任务执行失败（2026-12-20）"
    assert "最近一次立即运行失败" not in check.detail


def test_check_schedule_ok_when_latest_manual_run_succeeded(
    tmp_path, monkeypatch
):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    )
    _save_manual_records(
        schedule,
        [
            _manual_record(
                schedule,
                day=date(2026, 12, 20),
                started_at=datetime(2026, 12, 20, 8, 0, tzinfo=schedule.TZ),
                errors=["claude: 旧失败"],
            ),
            _manual_record(
                schedule,
                day=date(2026, 12, 21),
                started_at=datetime(2026, 12, 21, 8, 0, tzinfo=schedule.TZ),
                exit_code=0,
            ),
        ],
    )
    check = status.check_schedule()
    assert check.level == status.OK
    assert "立即运行失败" not in check.title
    assert "立即运行失败" not in check.detail


def test_check_schedule_tolerates_corrupt_manual_records_and_keeps_other_warnings(
    tmp_path, monkeypatch
):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    )
    record = schedule._new_record(
        datetime(2026, 12, 19, 23, 30, tzinfo=schedule.TZ),
        date(2026, 12, 19),
    )
    record.update({"state": "missed_window", "last_error": "超出补跑窗口"})
    state = schedule._empty_state()
    state["targets"] = {"2026-12-19": record}
    state["manual_records"] = [
        "bad",
        None,
        {"unknown": 1},
    ]
    path = schedule.schedule_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    check = status.check_schedule()
    assert check.level == status.WARN
    assert "1 条失败或错过补跑窗口" in check.title
    assert "立即运行失败" not in check.detail
    assert "sift schedule history" in check.detail


def test_check_schedule_keeps_retryable_title_and_appends_manual_failure(
    tmp_path, monkeypatch
):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(schedule.summarize, "agent_available", lambda key: True)
    schedule.save_schedule(
        schedule.Schedule(time="23:30", sources=("claude",), pipeline=False)
    )
    record = schedule._new_record(
        datetime(2026, 12, 19, 23, 30, tzinfo=schedule.TZ),
        date(2026, 12, 19),
    )
    record.update({"state": "missed_window", "last_error": "超出补跑窗口"})
    _save_manual_records(
        schedule,
        [
            _manual_record(
                schedule,
                day=date(2026, 12, 20),
                started_at=datetime(2026, 12, 20, 8, 0, tzinfo=schedule.TZ),
                errors=["claude: 模型不可用"],
            )
        ],
        targets={"2026-12-19": record},
    )
    check = status.check_schedule()
    assert check.level == status.WARN
    assert "1 条失败或错过补跑窗口" in check.title
    assert "最近一次立即运行失败（2026-12-20）" in check.detail
    assert "claude: 模型不可用" in check.detail


def test_check_schedule_ignores_archived_records(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(schedule, "is_installed", lambda: True)
    monkeypatch.setattr(schedule, "heartbeat_installed", lambda: True)
    monkeypatch.setattr(schedule, "preflight", lambda cfg: [])
    monkeypatch.setattr(
        schedule,
        "next_run",
        lambda cfg, now=None: datetime(2026, 12, 23, 23, 30, tzinfo=schedule.TZ),
    )
    schedule.save_schedule(schedule.Schedule(time="23:30", sources=("claude",)))
    missed = schedule._new_record(
        datetime(2026, 12, 1, 23, 30, tzinfo=schedule.TZ), date(2026, 12, 1)
    )
    missed.update(
        {
            "target": "2026-12-01",
            "state": "missed_window",
            "last_error": "超出补跑窗口",
            "archived_at": "2026-12-22T10:00:00+08:00",
            "archive_reason": "schedule_remove",
        }
    )
    failed = schedule._new_record(
        datetime(2026, 12, 19, 23, 30, tzinfo=schedule.TZ), date(2026, 12, 19)
    )
    failed.update(
        {
            "target": "2026-12-19",
            "state": "failed",
            "auto_attempts": 2,
            "last_error": "claude: 超时",
            "archived_at": "2026-12-22T10:00:00+08:00",
            "archive_reason": "schedule_remove",
        }
    )
    state = schedule._empty_state()
    state["archived_targets"] = [missed, failed]
    schedule.save_state(state, now=datetime(2026, 12, 23, 10, 0, tzinfo=schedule.TZ))

    check = status.check_schedule()

    assert check.level == status.OK
    assert "23:30" in check.title


def test_check_mcp_paths_matches_path_status_helper(tmp_path, monkeypatch):
    from chatsift import mcp_install

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for key in ("SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SIFT_HOME", "/new/home")

    claude = home / ".claude.json"
    claude.write_text(
        json.dumps({"mcpServers": {"chatsift-wiki": {"env": {"SIFT_HOME": "/new/home"}}}}),
        encoding="utf-8",
    )
    codex = home / ".codex" / "config.toml"
    codex.parent.mkdir()
    codex.write_text(
        '[mcp_servers.chatsift-wiki.env]\nSIFT_HOME = "/old/home"\n',
        encoding="utf-8",
    )
    opencode = home / ".config" / "opencode" / "opencode.json"
    opencode.parent.mkdir(parents=True)
    opencode.write_text(
        json.dumps({"mcp": {"chatsift-wiki": {"type": "remote", "url": "http://h/mcp"}}}),
        encoding="utf-8",
    )
    gemini = home / ".gemini" / "settings.json"
    gemini.parent.mkdir()
    gemini.write_text("{bad", encoding="utf-8")

    paths = {
        "claude": claude,
        "codex": codex,
        "opencode": opencode,
        "gemini": gemini,
    }
    result = mcp_install.path_status(expected={"SIFT_HOME": "/new/home"}, paths=paths)
    states = {item["agent"]: item["state"] for item in result["agents"]}
    assert states == {
        "claude": "ok",
        "codex": "stale",
        "opencode": "missing_env",
        "gemini": "unreadable",
    }

    check = status.check_mcp_paths(paths)
    assert check.level == status.WARN
    assert check.title == "MCP 库路径已过期：Codex、OpenCode"
    assert "sift mcp install" in check.detail


def test_check_mcp_paths_warns_when_expected_empty(tmp_path, monkeypatch):
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_WIKI_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)

    check = status.check_mcp_paths({})

    assert check.level == status.WARN
    assert check.title == "MCP 库路径无法比对"


def test_check_exclusions_unconfigured(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    check = status.check_exclusions()
    assert check.level == status.OK
    assert check.title == "会话排除规则：未配置（默认不生效）"
    assert str(tmp_path / "chatsift" / "exclusions.json") in check.detail


def test_check_exclusions_valid_with_state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    cfg = tmp_path / "chatsift" / "exclusions.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        json.dumps(
            {
                "version": 1,
                "rules": [
                    {"source": "claude", "kind": "project", "value": "/tmp/client-a"},
                    {"source": "gemini"},
                ],
            }
        ),
        encoding="utf-8",
    )
    state = tmp_path / "chatsift" / "exclusions-state.json"
    state.write_text(
        json.dumps(
            {
                "version": 1,
                "last_summarize": {
                    "at": "2026-12-29T10:00:00+08:00",
                    "day": "2026-12-29",
                    "source": "claude",
                    "excluded": 2,
                },
                "last_hook": {"at": "2026-12-29T10:05:00+08:00", "source": "codex"},
            }
        ),
        encoding="utf-8",
    )
    check = status.check_exclusions()
    assert check.level == status.OK
    assert check.title == "会话排除规则：2 条生效"
    assert "配置：" in check.detail
    assert "claude project /tmp/client-a" in check.detail
    assert "gemini 来源级" in check.detail
    assert "2026-12-29 claude 总结 2 个会话" in check.detail
    assert "hook 1 次" in check.detail


def test_check_exclusions_empty_rules_ok(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    cfg = tmp_path / "chatsift" / "exclusions.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"version": 1, "rules": []}), encoding="utf-8")
    check = status.check_exclusions()
    assert check.level == status.OK
    assert check.title == "会话排除规则：0 条生效"
    assert "规则：无" in check.detail
    assert "暂无跳过记录" in check.detail


def test_check_exclusions_invalid_warns(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    cfg = tmp_path / "chatsift" / "exclusions.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text("{bad", encoding="utf-8")
    check = status.check_exclusions()
    assert check.level == status.WARN
    assert check.title == "会话排除配置无效（已阻止总结与 hook 写盘）"
    assert str(cfg) in check.detail
    assert "修复或删除" in check.detail


def test_check_exclusions_corrupt_state_still_ok(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    cfg = tmp_path / "chatsift" / "exclusions.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(
        json.dumps({"version": 1, "rules": [{"source": "claude"}]}), encoding="utf-8"
    )
    (tmp_path / "chatsift" / "exclusions-state.json").write_text("broken", encoding="utf-8")
    check = status.check_exclusions()
    assert check.level == status.OK
    assert "暂无跳过记录" in check.detail


def test_collect_includes_exclusions_check():
    checks = status.collect()
    assert any(c.title.startswith("会话排除") for c in checks)


def _write_hook_entries(xdg, entries):
    path = xdg / "chatsift" / "hook-status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"version": 1, "entries": entries}, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


HOOK_ENTRIES = [
    {
        "at": "2026-12-29T10:00:00+08:00",
        "source": "claude",
        "result": "written",
        "day": "2026-12-29",
        "project": "3f9a1c2e",
    },
    {
        "at": "2026-12-29T11:00:00+08:00",
        "source": "codex",
        "result": "skipped_not_summary",
    },
]


def test_check_hook_activity_missing_is_ok_and_readonly(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = tmp_path / "chatsift" / "hook-status.json"
    check = status.check_hook_activity()
    assert check.level == status.OK
    assert check.title == "hook 运行记录：暂无触发记录"
    assert "sift hook-status" in check.detail
    assert not path.exists()


def test_check_hook_activity_disabled_is_ok(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("SIFT_HOOK_STATUS", "0")
    check = status.check_hook_activity()
    assert check.level == status.OK
    assert check.title == "hook 运行记录：已关闭（SIFT_HOOK_STATUS=0）"
    assert str(tmp_path / "chatsift" / "hook-status.json") in check.detail
    assert "重新开启" in check.detail


def test_check_hook_activity_corrupt_warns_without_modifying(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _write_hook_entries(tmp_path, [])
    path.write_text("{bad", encoding="utf-8")
    check = status.check_hook_activity()
    assert check.level == status.WARN
    assert check.title == "hook 运行记录文件损坏（不影响 hook 运行）"
    assert "sift hook-status --clear" in check.detail
    assert path.read_text(encoding="utf-8") == "{bad"


@pytest.mark.parametrize("result", ["failed_write", "error"])
def test_check_hook_activity_recent_failure_warns(tmp_path, monkeypatch, result):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    _write_hook_entries(
        tmp_path,
        [
            *HOOK_ENTRIES,
            {
                "at": "2026-12-29T12:00:00+08:00",
                "source": "claude",
                "result": result,
                "day": "2026-12-29",
            },
        ],
    )
    check = status.check_hook_activity()
    assert check.level == status.WARN
    assert check.title.startswith("最近一次 hook 触发失败（claude ")
    assert "2026-12-29 12:00:00" in check.detail
    assert "共 3 条" in check.detail
    assert "sift doctor" in check.detail
    assert str(tmp_path / "chatsift" / "hook-status.json") not in check.detail


def test_check_hook_activity_skipped_ok(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _write_hook_entries(tmp_path, HOOK_ENTRIES)
    check = status.check_hook_activity()
    assert check.level == status.OK
    assert check.title == "hook 运行记录：最近 2026-12-29 11:00:00 · codex · 非总结"
    assert "共 2 条" in check.detail
    assert "写入 1" in check.detail
    assert "非总结 1" in check.detail
    assert "异常 0" not in check.detail
    assert str(path) in check.detail


def test_check_hook_activity_written_ok(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    _write_hook_entries(tmp_path, HOOK_ENTRIES[:1])
    check = status.check_hook_activity()
    assert check.level == status.OK
    assert check.title == "hook 运行记录：最近写入 2026-12-29 10:00:00（claude）"
    assert "共 1 条" in check.detail
    assert "写入 1" in check.detail


def test_collect_includes_hook_activity_and_tolerates_corrupt(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("SIFT_HOOK_STATUS", raising=False)
    path = _write_hook_entries(tmp_path, [])
    path.write_text("{broken", encoding="utf-8")
    checks = status.collect()
    assert len(checks) == 23
    matching = [c for c in checks if "hook 运行记录" in c.title]
    assert len(matching) == 1
    assert matching[0].level == status.WARN
