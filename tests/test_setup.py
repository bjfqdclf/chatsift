"""一键配置：建库 + 装 hook + 装 skill 的编排逻辑。"""

from pathlib import Path

import pytest

from chatsift import setup


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    """干净环境：没有 SIFT_* 环境变量，用户配置落在临时目录。"""
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return tmp_path


def test_parse_agents_orders_and_dedupes():
    assert setup.parse_agents("codex,claude,codex") == ["claude", "codex"]
    assert setup.parse_agents(["gemini", "opencode"]) == ["opencode", "gemini"]
    assert setup.parse_agents(["antigravity", "claude"]) == ["claude", "antigravity"]
    assert setup.parse_agents(None) == []
    assert setup.parse_agents("") == []


def test_parse_agents_rejects_unknown():
    with pytest.raises(ValueError, match="不认识的 agent"):
        setup.parse_agents("claude,cursor")


def test_detect_agents_keeps_fixed_order(monkeypatch):
    monkeypatch.setattr(
        setup, "agent_available", lambda key: key in {"codex", "claude"}
    )
    assert setup.detect_agents() == ["claude", "codex"]


def test_default_home_is_under_user_home():
    assert setup.default_home() == Path.home() / "chatsift"


def test_dry_run_creates_nothing(isolated):
    home = isolated / "项目"

    report = setup.run(home, dry_run=True, agents="claude")

    assert report.kb_root == home / "chatsift-knowledge"
    assert not report.kb_root.exists()
    assert report.init is not None
    assert report.init.created_dirs  # 计划里有目录，但一个都没落盘
    assert not (isolated / "config").exists()


def test_run_builds_kb_and_calls_hook_and_skill(isolated, monkeypatch):
    calls = {}

    def fake_configure(agents, command, remove, dry_run):
        calls["hooks"] = (agents, remove, dry_run)
        return ["Claude Code hook 已配置"]

    def fake_install(agents, remove=False, dry_run=False):
        calls["skills"] = (agents, remove, dry_run)
        return ["Claude Code skill 已安装"]

    monkeypatch.setattr(setup.hook_setup, "configure", fake_configure)
    monkeypatch.setattr(setup.skills, "install", fake_install)


    report = setup.run(isolated / "项目", agents="claude")

    root = isolated / "项目" / "chatsift-knowledge"
    assert report.kb_root == root
    assert (root / "raw" / "sessions").is_dir()
    assert (root / "wiki" / "concepts").is_dir()
    assert report.init.config_file is not None
    assert calls["hooks"] == ({"claude"}, False, False)
    assert calls["skills"] == ({"claude"}, False, False)
    assert report.hooks and report.skills


def test_run_marks_missing_agents(isolated, monkeypatch):
    monkeypatch.setattr(setup, "agent_available", lambda key: key == "claude")
    monkeypatch.setattr(setup.hook_setup, "configure", lambda *a: [])
    monkeypatch.setattr(setup.skills, "install", lambda *a, **k: [])

    report = setup.run(isolated / "项目", agents="claude,codex", dry_run=True)

    assert "codex" in report.agents  # 点名要的就照写配置
    assert report.missing == ("codex",)
    assert any("命令行没装" in text for _, text in setup.summary(report))


def test_run_without_home_uses_existing_config(isolated, monkeypatch):
    home = isolated / "已有"
    (home / "chatsift-knowledge").mkdir(parents=True)
    monkeypatch.setenv("SIFT_HOME", str(home))
    monkeypatch.setattr(setup.hook_setup, "configure", lambda *a: [])
    monkeypatch.setattr(setup.skills, "install", lambda *a, **k: [])

    report = setup.run(dry_run=True)

    assert report.init is None
    assert report.kb_root == isolated / "已有" / "chatsift-knowledge"
    assert report.home == isolated / "已有"


def test_run_no_agents_reports_skip(isolated, monkeypatch):
    monkeypatch.setattr(setup, "detect_agents", lambda: [])

    report = setup.run(isolated / "项目", dry_run=True)

    assert report.agents == ()
    assert any("agent" in line for line in report.skipped)


def test_migrate_without_home_is_rejected(isolated, monkeypatch):
    monkeypatch.setenv("SIFT_HOME", str(isolated / "已有"))

    with pytest.raises(ValueError, match="--migrate"):
        setup.run(migrate=True, dry_run=True)


def test_summary_compresses_unchanged(isolated, monkeypatch):
    monkeypatch.setattr(setup.hook_setup, "configure", lambda *a: ["A：无变更", "B：无变更"])
    monkeypatch.setattr(setup.skills, "install", lambda *a, **k: ["C：已安装"])

    report = setup.run(isolated / "项目", agents="claude", dry_run=True)
    rows = setup.summary(report)
    text = "\n".join(value for _, value in rows)

    assert "hook：2 项已是最新，无变更" in text
    assert "C：已安装" in text


def test_next_steps_mentions_obsidian_and_doctor(isolated, monkeypatch):
    monkeypatch.setattr(setup.hook_setup, "configure", lambda *a: [])
    monkeypatch.setattr(setup.skills, "install", lambda *a, **k: [])

    report = setup.run(isolated / "项目", agents="claude", dry_run=True)
    steps = "\n".join(setup.next_steps(report))

    assert "Obsidian" in steps
    assert "sift doctor" in steps
    assert "sift setup --with-mcp" in steps


def test_run_rebuilds_missing_kb_at_configured_path(isolated, monkeypatch):
    """配置还在、知识库目录被删了：按原路径重建，不换地方。"""
    home = isolated / "已有"
    monkeypatch.setenv("SIFT_HOME", str(home))
    monkeypatch.setattr(setup.hook_setup, "configure", lambda *a: [])
    monkeypatch.setattr(setup.skills, "install", lambda *a, **k: [])

    report = setup.run(dry_run=True)

    assert report.init is not None
    assert report.kb_root == home / "chatsift-knowledge"
    assert not report.kb_root.exists()


def test_run_rebuilds_custom_kb_dir_in_place(isolated, monkeypatch):
    """SIFT_KB_DIR 自定义路径被删了：重建到同一路径，不改成默认路径。"""
    custom = isolated / "自定义" / "kb"
    monkeypatch.setenv("SIFT_HOME", str(isolated / "已有"))
    monkeypatch.setenv("SIFT_KB_DIR", str(custom))
    monkeypatch.setattr(setup.hook_setup, "configure", lambda *a: [])
    monkeypatch.setattr(setup.skills, "install", lambda *a, **k: [])

    report = setup.run(dry_run=True)

    assert report.kb_root == custom


def _fake_plans(changed: bool):
    from chatsift.mcp_install import Plan

    return [
        Plan(
            agent="claude",
            path=Path("/tmp/claude.json"),
            before="a",
            after="b" if changed else "a",
        )
    ]


def test_run_registers_mcp_when_asked(isolated, monkeypatch):
    monkeypatch.setattr(setup.hook_setup, "configure", lambda *a: [])
    monkeypatch.setattr(setup.skills, "install", lambda *a, **k: [])
    monkeypatch.setattr(
        setup.mcp_install, "install", lambda agents, remove=False, dry_run=False: _fake_plans(True)
    )

    report = setup.run(isolated / "项目", agents="claude", mcp=True)

    assert report.mcp_enabled is True
    assert any("已写入 MCP" in line for line in report.mcp)
    steps = "\n".join(setup.next_steps(report))
    assert "sift setup --with-mcp" not in steps


def test_run_without_mcp_suggests_it(isolated, monkeypatch):
    monkeypatch.setattr(setup.hook_setup, "configure", lambda *a: [])
    monkeypatch.setattr(setup.skills, "install", lambda *a, **k: [])
    monkeypatch.setattr(setup.mcp_install, "install", lambda *a, **k: [])

    report = setup.run(isolated / "项目", agents="claude", dry_run=True)
    steps = "\n".join(setup.next_steps(report))

    assert report.mcp_enabled is False
    assert "sift setup --with-mcp" in steps


def test_mcp_without_agents_is_skipped(isolated, monkeypatch):
    monkeypatch.setattr(setup, "detect_agents", lambda: [])

    report = setup.run(isolated / "项目", mcp=True, dry_run=True)

    assert report.mcp_enabled is False
    assert any("MCP" in line for line in report.skipped)
