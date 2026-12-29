"""sift setup-hooks 核心逻辑测试：合并、幂等、移除、备份、dry-run。"""

import json

import pytest

from chatsift.hook_setup import (
    BACKUP_DIR_NAME,
    _claude_entry,
    _codex_entry,
    _configure_file,
    _entry_has_sift,
    _merge_stop,
    _prune_backups,
    resolve_sift_command,
)

CMD = "/path/to/sift hook"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_resolve_sift_command_returns_nonempty():
    cmd = resolve_sift_command()
    assert "sift" in cmd
    assert "hook" in cmd


def test_entry_has_sift_detects():
    assert _entry_has_sift(_claude_entry(CMD))
    assert _entry_has_sift(_codex_entry(CMD))
    assert not _entry_has_sift({"hooks": [{"command": "node /other/hook.js"}]})
    assert not _entry_has_sift("not-a-dict")


def test_merge_stop_append_and_dedupe():
    existing = [{"hooks": [{"command": "node /other.js"}]}]
    new_stop, changed = _merge_stop(existing, _claude_entry(CMD), remove=False)
    assert changed
    assert len(new_stop) == 2

    # 再合并一次：已存在，不重复
    new_stop2, changed2 = _merge_stop(new_stop, _claude_entry(CMD), remove=False)
    assert not changed2
    assert new_stop2 == new_stop


def test_merge_stop_remove():
    existing = [{"hooks": [{"command": "node /other.js"}]}, _claude_entry(CMD)]
    new_stop, changed = _merge_stop(existing, _claude_entry(CMD), remove=True)
    assert changed
    assert len(new_stop) == 1
    assert not any(_entry_has_sift(e) for e in new_stop)


def test_configure_file_appends_claude(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"hooks": {"Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "node /x.js"}]}]}}),
        encoding="utf-8",
    )

    changed, _ = _configure_file(settings, _claude_entry(CMD), remove=False, dry_run=False)
    assert changed

    data = _read(settings)
    stop = data["hooks"]["Stop"]
    assert len(stop) == 2
    assert any(_entry_has_sift(e) for e in stop)


def test_configure_file_is_idempotent(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text("{}", encoding="utf-8")

    changed1, _ = _configure_file(settings, _claude_entry(CMD), remove=False, dry_run=False)
    changed2, _ = _configure_file(settings, _claude_entry(CMD), remove=False, dry_run=False)
    assert changed1
    assert not changed2

    data = _read(settings)
    assert len(data["hooks"]["Stop"]) == 1


def test_configure_file_remove(tmp_path):
    hooks_file = tmp_path / "hooks.json"
    hooks_file.write_text("{}", encoding="utf-8")

    _configure_file(hooks_file, _codex_entry(CMD), remove=False, dry_run=False)
    changed, _ = _configure_file(hooks_file, _codex_entry(CMD), remove=True, dry_run=False)
    assert changed

    data = _read(hooks_file)
    assert len(data["hooks"]["Stop"]) == 0


def test_configure_file_dry_run_does_not_write(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text("{}", encoding="utf-8")

    changed, _ = _configure_file(settings, _claude_entry(CMD), remove=False, dry_run=True)
    assert changed
    # dry-run 未写盘，文件仍是原文
    assert settings.read_text(encoding="utf-8") == "{}"


def test_configure_file_creates_backup(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text("{}", encoding="utf-8")

    _configure_file(settings, _claude_entry(CMD), remove=False, dry_run=False)

    backups = list((tmp_path / BACKUP_DIR_NAME).glob("settings.json.*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{}"


def test_configure_file_invalid_json(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text("{ not valid json", encoding="utf-8")

    with pytest.raises(SystemExit):
        _configure_file(settings, _claude_entry(CMD), remove=False, dry_run=False)


def test_backup_keeps_recent_20(tmp_path):
    backup_dir = tmp_path / BACKUP_DIR_NAME
    backup_dir.mkdir()
    for i in range(25):
        (backup_dir / f"settings.json.20261130-{i:02d}0000").write_text("x", encoding="utf-8")

    _prune_backups(backup_dir, "settings.json")

    backups = list(backup_dir.glob("settings.json.*"))
    assert len(backups) == 20
    # 保留的是最新的（时间戳最大的）20 份
    assert "settings.json.20261130-040000" not in [b.name for b in backups]
    assert "settings.json.20261130-240000" in [b.name for b in backups]


OLD_CMD = "/old/path/.venv/bin/sift hook"


def test_merge_stop_updates_command_in_place():
    """命令变了要原地更新，不能因为「已有 sift」就跳过，也不能改变数组位置。"""
    existing = [{"hooks": [{"type": "command", "command": "other"}]}, _claude_entry(OLD_CMD)]
    new_stop, changed = _merge_stop(existing, _claude_entry(CMD), remove=False)

    assert changed is True
    assert len(new_stop) == 2
    assert new_stop[0]["hooks"][0]["command"] == "other"
    assert new_stop[1]["hooks"][0]["command"] == CMD


def test_merge_stop_keeps_other_hooks_in_same_entry():
    entry = {
        "matcher": "",
        "hooks": [
            {"type": "command", "command": "clawd-hook"},
            {"type": "command", "command": OLD_CMD},
        ],
    }
    new_stop, changed = _merge_stop([entry], _claude_entry(CMD), remove=False)

    assert changed is True
    hooks = new_stop[0]["hooks"]
    assert hooks[0]["command"] == "clawd-hook"
    assert hooks[1]["command"] == CMD
    assert new_stop[0]["matcher"] == ""


def test_configure_file_reports_command_update(tmp_path):
    settings = tmp_path / "settings.json"
    _configure_file(settings, _claude_entry(OLD_CMD), remove=False, dry_run=False)

    changed, msg = _configure_file(settings, _claude_entry(CMD), remove=False, dry_run=False)

    assert changed is True
    assert "已更新" in msg
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert data["hooks"]["Stop"][0]["hooks"][0]["command"] == CMD


def test_configure_file_update_is_idempotent(tmp_path):
    settings = tmp_path / "settings.json"
    _configure_file(settings, _claude_entry(OLD_CMD), remove=False, dry_run=False)
    _configure_file(settings, _claude_entry(CMD), remove=False, dry_run=False)

    changed, msg = _configure_file(settings, _claude_entry(CMD), remove=False, dry_run=False)
    assert changed is False
    assert "无变更" in msg


def test_gemini_entry_uses_after_agent_shape():
    from chatsift.hook_setup import _gemini_entry

    entry = _gemini_entry(CMD)
    assert entry["matcher"] == "*"
    assert entry["hooks"][0]["command"] == CMD
    assert entry["hooks"][0]["type"] == "command"


def test_configure_file_merges_gemini_after_agent(tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps({"hooks": {"AfterAgent": [{"matcher": "*", "hooks": [{"type": "command", "command": "other"}]}]}}),
        encoding="utf-8",
    )

    from chatsift.hook_setup import _gemini_entry

    changed, _ = _configure_file(
        settings, _gemini_entry(CMD), remove=False, dry_run=False, event="AfterAgent"
    )
    assert changed

    data = _read(settings)
    assert len(data["hooks"]["AfterAgent"]) == 2
    assert "Stop" not in data["hooks"]


def test_configure_opencode_writes_plugin_and_is_idempotent(tmp_path, monkeypatch):
    from chatsift import hook_setup

    plugin = tmp_path / "plugins" / "chatsift-hook.js"
    monkeypatch.setattr(hook_setup, "OPENCODE_PLUGIN", plugin)

    changed1, msg1 = hook_setup._configure_opencode(CMD, remove=False, dry_run=False)
    changed2, msg2 = hook_setup._configure_opencode(CMD, remove=False, dry_run=False)

    assert changed1 and "已写入" in msg1
    assert not changed2 and "无变更" in msg2
    text = plugin.read_text(encoding="utf-8")
    assert "session.idle" in text
    assert CMD.split()[-2] in text  # sift 命令被写进 COMMAND


def test_configure_opencode_remove(tmp_path, monkeypatch):
    from chatsift import hook_setup

    plugin = tmp_path / "plugins" / "chatsift-hook.js"
    monkeypatch.setattr(hook_setup, "OPENCODE_PLUGIN", plugin)
    hook_setup._configure_opencode(CMD, remove=False, dry_run=False)

    changed, _ = hook_setup._configure_opencode(CMD, remove=True, dry_run=False)
    assert changed
    assert not plugin.exists()

    changed_again, msg = hook_setup._configure_opencode(CMD, remove=True, dry_run=False)
    assert not changed_again
    assert "未安装" in msg


def test_with_source_appends_once():
    from chatsift.hook_setup import _with_source

    assert _with_source("/x/sift hook", "gemini") == "/x/sift hook --source gemini"
    assert _with_source("/x/sift hook", "antigravity") == "/x/sift hook --source antigravity"
    assert _with_source("/x/sift hook --source claude", "gemini") == "/x/sift hook --source claude"


def test_configure_file_remove_keeps_third_party_gemini_hooks(tmp_path):
    from chatsift.hook_setup import _gemini_entry

    settings = tmp_path / "settings.json"
    settings.write_text(
        json.dumps(
            {
                "hooks": {
                    "AfterAgent": [
                        {"matcher": "*", "hooks": [{"type": "command", "command": "clawd"}]},
                        _gemini_entry(CMD),
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    changed, _ = _configure_file(
        settings, _gemini_entry(CMD), remove=True, dry_run=False, event="AfterAgent"
    )
    assert changed

    data = _read(settings)
    entries = data["hooks"]["AfterAgent"]
    assert len(entries) == 1
    assert entries[0]["hooks"][0]["command"] == "clawd"


def test_configure_file_creates_missing_parent_dir(tmp_path):
    target = tmp_path / "fresh" / "settings.json"

    changed, _ = _configure_file(
        target, _claude_entry(CMD), remove=False, dry_run=False
    )

    assert changed
    assert target.is_file()
    assert _read(target)["hooks"]["Stop"]


# ---------------------------------------------------------------- Antigravity


def test_antigravity_entry_is_native_stop_handler():
    from chatsift.hook_setup import _antigravity_entry

    entry = _antigravity_entry(CMD)
    assert entry == {"type": "command", "command": CMD, "timeout": 60}


def test_configure_antigravity_merges_and_is_idempotent(tmp_path, monkeypatch):
    from chatsift import hook_setup

    hooks = tmp_path / "hooks.json"
    hooks.write_text(
        json.dumps(
            {
                "my-linter": {
                    "PostToolUse": [
                        {"matcher": "run_command", "hooks": [{"command": "node lint.js"}]}
                    ]
                },
                "safety-gate": {
                    "Stop": [{"type": "command", "command": "other-tool"}]
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(hook_setup, "ANTIGRAVITY_HOOKS", hooks)

    changed, msg = hook_setup._configure_antigravity(
        f"{CMD} --source antigravity", remove=False, dry_run=False
    )
    assert changed and "已追加" in msg

    data = _read(hooks)
    assert data["my-linter"]["PostToolUse"][0]["matcher"] == "run_command"
    assert data["safety-gate"]["Stop"][0]["command"] == "other-tool"
    assert data["sift"]["Stop"] == [
        {"type": "command", "command": f"{CMD} --source antigravity", "timeout": 60}
    ]
    assert hook_setup.antigravity_hook_configured(data)

    changed, msg = hook_setup._configure_antigravity(
        f"{CMD} --source antigravity", remove=False, dry_run=False
    )
    assert not changed and "无变更" in msg

    changed, msg = hook_setup._configure_antigravity(
        f"{OLD_CMD} --source antigravity", remove=False, dry_run=False
    )
    assert changed and "已更新" in msg
    data = _read(hooks)
    assert data["sift"]["Stop"][0]["command"] == f"{OLD_CMD} --source antigravity"

    changed, msg = hook_setup._configure_antigravity(
        f"{CMD} --source antigravity", remove=True, dry_run=False
    )
    assert changed and "已移除" in msg
    data = _read(hooks)
    assert "sift" not in data
    assert data["safety-gate"]["Stop"][0]["command"] == "other-tool"
    assert data["my-linter"]["PostToolUse"]

    changed, msg = hook_setup._configure_antigravity(
        f"{CMD} --source antigravity", remove=True, dry_run=False
    )
    assert not changed and "无需移除" in msg


def test_configure_antigravity_dry_run_and_backup(tmp_path, monkeypatch):
    from chatsift import hook_setup

    hooks = tmp_path / "hooks.json"
    hooks.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(hook_setup, "ANTIGRAVITY_HOOKS", hooks)

    changed, msg = hook_setup._configure_antigravity(CMD, remove=False, dry_run=True)
    assert changed and "dry-run" in msg
    assert hooks.read_text(encoding="utf-8") == "{}"

    changed, msg = hook_setup._configure_antigravity(CMD, remove=False, dry_run=False)
    assert changed and "已追加" in msg
    backups = list((tmp_path / BACKUP_DIR_NAME).glob("hooks.json.*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{}"


def test_configure_routes_antigravity_with_source_flag(tmp_path, monkeypatch):
    from chatsift import hook_setup

    target = tmp_path / "hooks.json"
    monkeypatch.setattr(hook_setup, "ANTIGRAVITY_HOOKS", target)
    for name in ("CLAUDE_SETTINGS", "CODEX_HOOKS", "GEMINI_SETTINGS", "OPENCODE_PLUGIN"):
        monkeypatch.setattr(hook_setup, name, tmp_path / name.lower())

    lines = hook_setup.configure({"antigravity"}, CMD, remove=False, dry_run=False)

    data = _read(target)
    command = data["sift"]["Stop"][0]["command"]
    assert command == f"{CMD} --source antigravity"
    assert any("已追加" in line for line in lines)
    assert not (tmp_path / "claude_settings").exists()


# ---------------------------------------------------------------- OpenCode cwd


def test_opencode_template_passes_cwd_and_updates_with_backup(tmp_path, monkeypatch):
    from chatsift import hook_setup

    plugin = tmp_path / "plugins" / "chatsift-hook.js"
    monkeypatch.setattr(hook_setup, "OPENCODE_PLUGIN", plugin)
    plugin.parent.mkdir(parents=True)
    plugin.write_text("// old plugin without cwd\n", encoding="utf-8")

    changed, msg = hook_setup._configure_opencode(CMD, remove=False, dry_run=False)

    assert changed
    assert "已写入" in msg
    text = plugin.read_text(encoding="utf-8")
    assert "session?.data?.directory" in text
    assert "cwd" in text
    assert "runHook(text" in text
    backups = list(plugin.parent.glob(".codex-backups/*")) + list(
        (tmp_path / hook_setup.BACKUP_DIR_NAME).glob("*")
    )
    assert backups
    assert any(path.read_text(encoding="utf-8") == "// old plugin without cwd\n" for path in backups)

    changed_again, msg_again = hook_setup._configure_opencode(CMD, remove=False, dry_run=False)
    assert not changed_again
    assert "无变更" in msg_again
