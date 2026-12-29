"""交互界面的纯逻辑测试：菜单渲染、选择移动、编号降级、日期解析。

真正的 TTY 交互不在这里测（需要终端），这里覆盖的是容易写错的纯函数。
"""

import os

import pytest

from chatsift import tui


def _index(key: str) -> int:
    """菜单项在 MENU 里的下标，避免测试写死顺序。"""
    return next(i for i, item in enumerate(tui.MENU) if item.key == key)


@pytest.fixture
def cfg_env(tmp_path, monkeypatch):
    """把用户级配置指到临时目录，并清掉端口环境变量。"""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("SIFT_WEB_PORT", raising=False)


def test_render_menu_marks_only_selected_item():
    lines = tui.render_menu(_index("parse"))
    marked = [line for line in lines if line.startswith(" ❯")]
    assert len(marked) == 1
    assert "解析笔记" in marked[0]

    # 每一项在菜单区出现且只出现一次（页脚的「退出」不算）
    items = lines[3 : 3 + len(tui.MENU)]
    assert len(items) == len(tui.MENU)
    for item in tui.MENU:
        assert sum(item.label in line for line in items) == 1


def test_render_menu_lists_all_labels():
    text = "\n".join(tui.render_menu(0))
    for item in tui.MENU:
        assert item.label in text


def test_move_selection_wraps_both_ways():
    total = len(tui.MENU)
    assert tui.move_selection(0, -1, total) == total - 1
    assert tui.move_selection(total - 1, 1, total) == 0
    assert tui.move_selection(1, 1, total) == 2


def test_move_selection_handles_empty_menu():
    assert tui.move_selection(3, 1, 0) == 0


def test_choose_numbered_returns_key(monkeypatch, capsys):
    index = _index("browse")
    monkeypatch.setattr("builtins.input", lambda _prompt="": str(index + 1))
    assert tui._choose_numbered(tui.MENU) == "browse"
    assert "查看笔记" in capsys.readouterr().out


def test_choose_numbered_empty_input_quits(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt="": "")
    assert tui._choose_numbered(tui.MENU) is None


def test_choose_numbered_rejects_out_of_range(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda _prompt="": "99")
    assert tui._choose_numbered(tui.MENU) is None
    assert "编号不对" in capsys.readouterr().out


def test_choose_from_maps_index(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt="": "2")
    assert tui.choose_from(["甲", "乙", "丙"], "测试") == 1


def test_choose_from_empty_returns_none():
    assert tui.choose_from([], "测试") is None


def test_render_many_has_checkboxes_and_confirm_row():
    lines = tui.render_many(1, ["Claude Code", "Codex"], {0}, title="目标 agent")
    assert lines[0] == "目标 agent"
    assert "[x] Claude Code" in lines[2]
    assert "[ ] Codex" in lines[3]
    assert "确认开始" in lines[4]


def test_choose_many_numbered_accepts_comma_list(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1，3")
    assert tui._choose_many_numbered(["甲", "乙", "丙"], "选", "确认") == [0, 2]


def test_choose_many_numbered_rejects_junk(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda _prompt="": "9")
    assert tui._choose_many_numbered(["甲"], "选", "确认") is None
    assert "编号不对" in capsys.readouterr().out


def test_read_key_maps_space(monkeypatch):
    class _FakeStdin:
        def isatty(self):
            return True

        def fileno(self):
            return 0

    monkeypatch.setattr(tui.sys, "stdin", _FakeStdin())
    monkeypatch.setattr(tui.os, "read", lambda fd, n: b" ")
    assert tui._read_key_now() == "space"


def test_parse_date_accepts_iso_and_rejects_junk():
    assert tui.parse_date("2026-11-30") == "2026-11-30"
    assert tui.parse_date(" 2026-01-02 ") == "2026-01-02"
    assert tui.parse_date("2026-13-01") is None
    assert tui.parse_date("今天") is None


def test_detect_sources_falls_back_to_common_five(monkeypatch):
    monkeypatch.setattr(tui, "SOURCE_MARKERS", (("claude", tui.Path("/nope")),))
    assert tui.detect_sources() == ["claude", "codex", "opencode", "gemini", "antigravity"]


def test_detect_sources_prefers_existing_markers(monkeypatch, tmp_path):
    marker = tmp_path / "codex"
    marker.mkdir()
    monkeypatch.setattr(tui, "SOURCE_MARKERS", (("codex", marker), ("claude", tmp_path / "missing")))
    assert tui.detect_sources() == ["codex"]


def test_detect_sources_dedupes_multiple_antigravity_markers(monkeypatch, tmp_path):
    app = tmp_path / "app"
    cli = tmp_path / "cli"
    app.mkdir()
    cli.mkdir()
    monkeypatch.setattr(
        tui,
        "SOURCE_MARKERS",
        (("antigravity", app), ("antigravity", cli)),
    )
    assert tui.detect_sources() == ["antigravity"]


def test_clipboard_command_returns_none_when_unavailable(monkeypatch):
    monkeypatch.setattr(tui.shutil, "which", lambda _name: None)
    assert tui.clipboard_command() is None


def test_clipboard_command_picks_first_available(monkeypatch):
    available = {"wl-copy"}
    monkeypatch.setattr(tui.shutil, "which", lambda name: name if name in available else None)
    assert tui.clipboard_command() == ["wl-copy"]


def test_confirm_defaults(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt="": "")
    assert tui.confirm("继续？", default=True) is True
    assert tui.confirm("继续？", default=False) is False


def test_confirm_reads_yes(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt="": "y")
    assert tui.confirm("继续？") is True
    monkeypatch.setattr("builtins.input", lambda _prompt="": "n")
    assert tui.confirm("继续？", default=True) is False


def test_every_menu_item_has_action():
    for item in tui.MENU:
        if item.key == "quit":
            continue
        assert item.key in tui.ACTIONS, f"菜单项 {item.key} 没有对应动作"


def test_actions_do_not_include_quit():
    assert "quit" not in tui.ACTIONS
    assert "back" not in tui.SETTINGS_ACTIONS


def test_every_settings_item_has_action():
    for item in tui.SETTINGS_MENU:
        if item.key == "back":
            continue
        assert item.key in tui.SETTINGS_ACTIONS, f"设置项 {item.key} 没有对应动作"


def test_main_menu_no_longer_holds_setup_or_doctor():
    keys = {item.key for item in tui.MENU}
    assert "settings" in keys
    assert not {"setup", "doctor"} & keys


@pytest.mark.parametrize(
    "key",
    ["summarize", "summarize_date", "prompt", "browse", "web", "parse", "settings"],
)
def test_menu_keys_are_unique_and_known(key):
    assert [item.key for item in tui.MENU].count(key) == 1


class _NotATty:
    def isatty(self) -> bool:
        return False


def test_read_key_falls_back_to_enter_without_tty(monkeypatch):
    monkeypatch.setattr(tui.sys, "stdin", _NotATty())
    assert tui.read_key() == "enter"


# ---------------------------------------------------------------- 立即总结相关


def test_pick_summarize_sources_returns_choices(monkeypatch):
    from chatsift import summarize

    monkeypatch.setattr(summarize, "agent_available", lambda source: True)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "2, 3")
    assert tui.pick_summarize_sources() == ["codex", "opencode"]


def test_pick_summarize_sources_skips_missing(monkeypatch, capsys):
    from chatsift import summarize

    monkeypatch.setattr(
        summarize, "agent_available", lambda source: source != "claude"
    )
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1, 2")
    assert tui.pick_summarize_sources() == ["codex"]
    assert "跳过 Claude Code" in capsys.readouterr().out


def test_pick_summarize_sources_hints_when_none_installed(monkeypatch, capsys):
    from chatsift import summarize

    monkeypatch.setattr(summarize, "agent_available", lambda source: False)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1")
    assert tui.pick_summarize_sources() is None
    out = capsys.readouterr().out
    assert "没找到 claude" in out
    assert "生成提示词" in out


def test_run_summary_prints_path_and_counts(monkeypatch, tmp_path, capsys):
    from datetime import date

    from chatsift import summarize

    note = tmp_path / "2026-12-01-claude.md"
    note.write_text("# 笔记", encoding="utf-8")
    result = summarize.SummaryResult(
        source="claude",
        day=date(2026, 12, 1),
        path=note,
        materials=summarize.collect.Materials(source="claude", day=date(2026, 12, 1), text="素材"),
        prompt_chars=100,
        output_chars=200,
        elapsed=12.5,
        counts={"done": 3, "todos": 1},
    )
    monkeypatch.setattr(summarize, "summarize", lambda *a, **k: result)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "n")

    assert tui.run_summary("claude", "2026-12-01") == "ok"

    out = capsys.readouterr().out
    assert str(note) in out
    assert "done=3" in out
    assert "todos=1" in out


def test_run_summary_handles_failure(monkeypatch, capsys):
    from chatsift import summarize

    def boom(*args, **kwargs):
        raise summarize.SummarizeError("没有找到 claude 的对话记录")

    monkeypatch.setattr(summarize, "summarize", boom)

    assert tui.run_summary("claude", "2026-12-01") == "failed"

    assert "没成功" in capsys.readouterr().out


def test_run_summary_prints_backup_after_note(monkeypatch, tmp_path, capsys):
    from datetime import date

    from chatsift import summarize

    note = tmp_path / "new.md"
    backup = tmp_path / ".backups" / "daily" / "20261222-101500" / "new.md"
    result = summarize.SummaryResult(
        source="claude",
        day=date(2026, 12, 1),
        path=note,
        materials=summarize.collect.Materials(source="claude", day=date(2026, 12, 1), text="素材"),
        prompt_chars=100,
        output_chars=200,
        elapsed=12.5,
        counts={"done": 3},
        backup=backup,
    )
    monkeypatch.setattr(summarize, "summarize", lambda *a, **k: result)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "n")

    assert tui.run_summary("claude", "2026-12-01") == "ok"

    out = capsys.readouterr().out
    assert f"笔记：{note}" in out
    assert f"备份：{backup}" in out
    assert out.index(f"笔记：{note}") < out.index(f"备份：{backup}")


def test_run_summary_conflict_returns_failed_without_opening(monkeypatch, capsys):
    from chatsift import summarize

    def conflict(*args, **kwargs):
        raise summarize.SummarizeConflictError(
            ["Daily/2026-12-01/claude.md（已修改）"]
        )

    confirm_calls = []
    monkeypatch.setattr(summarize, "summarize", conflict)
    monkeypatch.setattr(tui, "confirm", lambda *a, **k: confirm_calls.append(True) or True)

    assert tui.run_summary("claude", "2026-12-01") == "failed"

    out = capsys.readouterr().out
    assert "没成功" in out
    assert "Daily/2026-12-01/claude.md（已修改）" in out
    assert "--force" in out
    assert confirm_calls == []


def test_action_summarize_uses_today(monkeypatch):
    from chatsift.hook import today

    called = {}
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["codex"])
    monkeypatch.setattr(
        tui,
        "run_summary",
        lambda source, day, **_k: called.update(source=source, day=day) or "ok",
    )

    tui.action_summarize()

    assert called == {"source": "codex", "day": today().isoformat()}


def test_action_summarize_runs_each_selected_agent(monkeypatch):
    seen = []
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude", "codex"])
    monkeypatch.setattr(
        tui,
        "run_summary",
        lambda source, day, **_k: seen.append((source, day)) or "ok",
    )

    tui.action_summarize()

    assert [source for source, _ in seen] == ["claude", "codex"]


def test_summarize_many_stops_on_interrupt(monkeypatch):
    calls = []
    statuses = {"claude": "ok", "codex": "interrupted", "gemini": "ok"}
    monkeypatch.setattr(
        tui,
        "run_summary",
        lambda source, day, **_k: calls.append(source) or statuses[source],
    )

    done, failed, interrupted = tui._summarize_many(
        ["claude", "codex", "gemini"], "2026-11-30"
    )

    assert calls == ["claude", "codex"]
    assert done == ["claude"]
    assert failed == ["codex"]
    assert interrupted is True


def test_menu_has_one_click_quickstart():
    assert "quickstart" in [item.key for item in tui.MENU]
    assert "quickstart" in tui.ACTIONS


def test_action_quickstart_previews_then_applies(monkeypatch, tmp_path):
    from chatsift import setup as setup_mod

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for key in ("SIFT_HOME", "SIFT_KB_DIR", "SIFT_VAULT"):
        monkeypatch.delenv(key, raising=False)

    def missing_vault():
        raise SystemExit("未配置")

    monkeypatch.setattr(tui, "vault_path", missing_vault)
    monkeypatch.setattr(tui, "ask", lambda _prompt="", default="": str(tmp_path / "项目"))
    monkeypatch.setattr(tui, "choose_from", lambda options, title: 0)
    monkeypatch.setattr(tui, "confirm", lambda *a, **k: True)
    monkeypatch.setattr(tui, "status", type("S", (), {"collect": staticmethod(lambda: [])}))
    monkeypatch.setattr(setup_mod, "detect_agents", lambda: ["claude"])
    monkeypatch.setattr(setup_mod.hook_setup, "configure", lambda *a: ["hook 装好"])
    monkeypatch.setattr(setup_mod.skills, "install", lambda *a, **k: ["skill 装好"])
    monkeypatch.setattr(setup_mod.mcp_install, "install", lambda *a, **k: [])

    seen = []
    real_run = setup_mod.run

    def spy(home=None, **kwargs):
        seen.append((kwargs.get("dry_run", False), kwargs.get("mcp", False)))
        return real_run(home, **kwargs)

    monkeypatch.setattr(tui.quickstart, "run", spy)

    tui.action_quickstart()

    assert seen == [(True, True), (False, True)]
    assert (tmp_path / "项目" / "chatsift-knowledge" / "wiki" / "index.md").is_file()


def test_menu_has_one_click_summarize():
    assert "summarize_all" in [item.key for item in tui.MENU]
    assert "summarize_all" in tui.ACTIONS


def test_action_summarize_all_runs_digest_then_compile(monkeypatch):
    seen = []
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude", "codex"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(
        tui, "_summarize_many", lambda sources, day: (list(sources), [], False)
    )
    monkeypatch.setattr(
        tui, "run_digest", lambda day: seen.append(("digest", day)) or "ok"
    )
    monkeypatch.setattr(tui, "run_compile", lambda day: seen.append(("compile", day)))

    tui.action_summarize_all()

    assert seen == [("digest", "2026-11-30"), ("compile", "2026-11-30")]


def test_action_summarize_all_cancels_when_all_failed(monkeypatch, capsys):
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(tui, "_summarize_many", lambda sources, day: ([], ["claude"], False))
    called = []
    monkeypatch.setattr(tui, "run_digest", lambda day: called.append("digest") or "ok")
    monkeypatch.setattr(tui, "run_compile", lambda day: called.append("compile"))

    tui.action_summarize_all()

    assert called == []
    assert "汇总与编译已取消" in capsys.readouterr().out


def test_action_summarize_all_stops_after_interrupt(monkeypatch, capsys):
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(
        tui, "_summarize_many", lambda sources, day: (["claude"], [], True)
    )
    called = []
    monkeypatch.setattr(tui, "run_digest", lambda day: called.append("digest") or "ok")

    tui.action_summarize_all()

    assert called == []
    assert "已中断" in capsys.readouterr().out


def test_action_summarize_all_continues_when_some_failed(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude", "codex"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(
        tui, "_summarize_many", lambda sources, day: (["claude"], ["codex"], False)
    )
    monkeypatch.setattr(tui, "run_digest", lambda day: seen.append("digest") or "ok")
    monkeypatch.setattr(tui, "run_compile", lambda day: seen.append("compile"))

    tui.action_summarize_all()

    assert seen == ["digest", "compile"]
    assert "没成功：codex" in capsys.readouterr().out


def test_action_summarize_all_skips_compile_when_digest_failed(monkeypatch, capsys):
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(
        tui, "_summarize_many", lambda sources, day: (["claude"], [], False)
    )
    monkeypatch.setattr(tui, "run_digest", lambda day: "failed")
    compiled = []
    monkeypatch.setattr(tui, "run_compile", lambda day: compiled.append(day))

    tui.action_summarize_all()

    assert compiled == []
    assert "汇总没成功" in capsys.readouterr().out


def test_action_summarize_all_compiles_after_digest_skipped(monkeypatch):
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(
        tui, "_summarize_many", lambda sources, day: (["claude"], [], False)
    )
    monkeypatch.setattr(tui, "run_digest", lambda day: "skipped")
    compiled = []
    monkeypatch.setattr(tui, "run_compile", lambda day: compiled.append(day))

    tui.action_summarize_all()

    assert compiled == ["2026-11-30"]


def test_action_summarize_date_asks_date(monkeypatch):
    called = {}
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(
        tui,
        "run_summary",
        lambda source, day, **_k: called.update(source=source, day=day),
    )

    tui.action_summarize_date()

    assert called == {"source": "claude", "day": "2026-11-30"}


def test_action_summarize_date_cancelled_does_nothing(monkeypatch):
    called = {}
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "pick_date", lambda: None)
    monkeypatch.setattr(
        tui, "run_summary", lambda source, day, **_k: called.update(source=source)
    )

    tui.action_summarize_date()

    assert called == {}


# ---------------------------------------------------------------- q 全局退出


def test_confirm_quit_raises(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt="": "q")
    with pytest.raises(tui.QuitRequested):
        tui.confirm("继续？")


def test_ask_quit_raises(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt="": " Q ")
    with pytest.raises(tui.QuitRequested):
        tui.ask("日期：")


def test_choose_numbered_quit_raises(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _prompt="": "q")
    with pytest.raises(tui.QuitRequested):
        tui._choose_numbered(tui.MENU)


class _Tty:
    def isatty(self) -> bool:
        return True

    def fileno(self) -> int:
        return 0


def _pretend_tty(monkeypatch):
    monkeypatch.setattr(tui.sys, "stdin", _Tty())


def test_confirm_single_key_yes(monkeypatch, capsys):
    _pretend_tty(monkeypatch)
    monkeypatch.setattr(tui, "read_key", lambda: "yes")

    assert tui.confirm("继续？") is True
    assert "y\n" in capsys.readouterr().out


def test_confirm_single_key_no(monkeypatch, capsys):
    _pretend_tty(monkeypatch)
    monkeypatch.setattr(tui, "read_key", lambda: "no")

    assert tui.confirm("继续？", default=True) is False
    assert "n\n" in capsys.readouterr().out


def test_confirm_single_key_enter_uses_default(monkeypatch):
    _pretend_tty(monkeypatch)
    monkeypatch.setattr(tui, "read_key", lambda: "enter")

    assert tui.confirm("继续？", default=True) is True
    assert tui.confirm("继续？", default=False) is False


def test_confirm_single_key_quit(monkeypatch):
    _pretend_tty(monkeypatch)
    monkeypatch.setattr(tui, "read_key", lambda: "quit")

    with pytest.raises(tui.QuitRequested):
        tui.confirm("继续？")


def test_confirm_ignores_unknown_keys(monkeypatch):
    _pretend_tty(monkeypatch)
    keys = iter(["other", "up", "no"])
    monkeypatch.setattr(tui, "read_key", lambda: next(keys))

    assert tui.confirm("继续？", default=True) is False


def test_discard_pending_input_is_safe_without_tty():
    # pytest 下 stdin 不是终端，应当直接返回而不是抛异常
    tui.discard_pending_input()


def test_run_quits_when_action_asks_for_quit(monkeypatch, capsys):
    def boom():
        raise tui.QuitRequested

    monkeypatch.setitem(tui.ACTIONS, "settings", boom)
    monkeypatch.setattr(tui, "choose", lambda: "settings")

    assert tui.run() == 0
    out = capsys.readouterr().out
    assert "再见" in out
    assert "出错了" not in out


def test_run_returns_to_menu_without_confirmation(monkeypatch, capsys):
    calls = []
    monkeypatch.setitem(tui.ACTIONS, "settings", lambda: calls.append("ran"))
    keys = iter(["settings", "quit"])
    monkeypatch.setattr(tui, "choose", lambda: next(keys))

    assert tui.run() == 0
    out = capsys.readouterr().out
    assert calls == ["ran"]
    assert "回到菜单" not in out
    assert "再见" in out


def test_run_quits_from_menu(monkeypatch, capsys):
    monkeypatch.setattr(tui, "choose", lambda: None)

    assert tui.run() == 0
    assert "再见" in capsys.readouterr().out


def test_run_reports_action_error_and_continues(monkeypatch, capsys):
    def boom():
        raise RuntimeError("坏了")

    monkeypatch.setitem(tui.ACTIONS, "settings", boom)
    keys = iter(["settings", "quit"])
    monkeypatch.setattr(tui, "choose", lambda: next(keys))

    assert tui.run() == 0
    out = capsys.readouterr().out
    assert "出错了：坏了" in out
    assert "再见" in out


# ---------------------------------------------------------------- raw_keys / 连发按键


def test_raw_keys_is_noop_without_tty(monkeypatch):
    import termios

    touched = []
    monkeypatch.setattr(termios, "tcgetattr", lambda fd: touched.append(fd))

    with tui.raw_keys() as active:
        assert active is False

    assert touched == []


def test_raw_keys_switches_once_and_restores(monkeypatch):
    import termios
    import tty

    _pretend_tty(monkeypatch)
    log = []
    monkeypatch.setattr(termios, "tcgetattr", lambda fd: log.append(("get", fd)) or ["saved"])
    monkeypatch.setattr(tty, "setcbreak", lambda fd: log.append(("cbreak", fd)))
    monkeypatch.setattr(
        termios, "tcsetattr", lambda fd, how, attrs: log.append(("restore", fd, attrs))
    )

    with tui.raw_keys() as active:
        assert active is True
        with tui.raw_keys() as nested:
            assert nested is True
        assert log == [("get", 0), ("cbreak", 0)]

    assert log == [("get", 0), ("cbreak", 0), ("restore", 0, ["saved"])]
    assert tui._cbreak["depth"] == 0
    assert tui._cbreak["fd"] is None


def test_raw_keys_restores_even_if_body_raises(monkeypatch):
    import termios
    import tty

    _pretend_tty(monkeypatch)
    restored = []
    monkeypatch.setattr(termios, "tcgetattr", lambda fd: ["saved"])
    monkeypatch.setattr(tty, "setcbreak", lambda fd: None)
    monkeypatch.setattr(termios, "tcsetattr", lambda fd, how, attrs: restored.append(fd))

    with pytest.raises(RuntimeError):
        with tui.raw_keys():
            raise RuntimeError("boom")

    assert restored == [0]
    assert tui._cbreak["depth"] == 0


def test_raw_keys_gives_up_when_termios_unavailable(monkeypatch):
    import termios

    _pretend_tty(monkeypatch)
    monkeypatch.setattr(
        termios, "tcgetattr", lambda fd: (_ for _ in ()).throw(termios.error(25, "not a tty"))
    )

    with tui.raw_keys() as active:
        assert active is False

    assert tui._cbreak["depth"] == 0


def test_read_key_switches_mode_once_when_nested(monkeypatch):
    import termios
    import tty

    _pretend_tty(monkeypatch)
    switched = []
    monkeypatch.setattr(termios, "tcgetattr", lambda fd: ["saved"])
    monkeypatch.setattr(tty, "setcbreak", lambda fd: switched.append(fd))
    monkeypatch.setattr(termios, "tcsetattr", lambda *args: None)
    monkeypatch.setattr(tui, "_read_key_now", lambda: "other")

    with tui.raw_keys():
        for _ in range(5):
            tui.read_key()

    assert switched == [0]


def test_read_key_restores_when_called_alone(monkeypatch):
    import termios
    import tty

    _pretend_tty(monkeypatch)
    switched = []
    restored = []
    monkeypatch.setattr(termios, "tcgetattr", lambda fd: ["saved"])
    monkeypatch.setattr(tty, "setcbreak", lambda fd: switched.append(fd))
    monkeypatch.setattr(termios, "tcsetattr", lambda fd, how, attrs: restored.append(fd))
    monkeypatch.setattr(tui, "_read_key_now", lambda: "no")

    assert tui.read_key() == "no"
    assert switched == [0]
    assert restored == [0]


def test_choose_keeps_cbreak_for_the_whole_menu(monkeypatch):
    import termios
    import tty

    _pretend_tty(monkeypatch)
    switched = []
    monkeypatch.setattr(termios, "tcgetattr", lambda fd: ["saved"])
    monkeypatch.setattr(tty, "setcbreak", lambda fd: switched.append(fd))
    monkeypatch.setattr(termios, "tcsetattr", lambda *args: None)
    keys = iter(["down", "down", "down", "enter"])
    monkeypatch.setattr(tui, "read_key", lambda: next(keys))

    assert tui.choose(tui.MENU) == tui.MENU[3].key
    assert switched == [0]


# ---------------------------------------------------------------- 对齐（中文按两列算）


def test_display_width_counts_wide_chars():
    assert tui.display_width("总结今天") == 8
    assert tui.display_width("abc") == 3
    assert tui.display_width("""总结abc""") == 7
    assert tui.display_width("") == 0


def test_pad_to_uses_display_columns():
    padded = tui.pad_to("总结", 10)
    assert tui.display_width(padded) == 10
    # 已经够宽时至少留一列，不粘连
    assert tui.pad_to("很长很长很长的标签", 4) == "很长很长很长的标签 "


def test_render_menu_aligns_all_hints():
    lines = tui.render_menu(0)
    heads = []
    for item in tui.MENU:
        if not item.hint:
            continue
        line = next(line for line in lines if line.endswith(item.hint))
        heads.append(tui.display_width(line[: -len(item.hint)]))

    assert heads
    assert set(heads) == {tui.HINT_COLUMN}


def test_render_menu_aligns_custom_items():
    items = (
        tui.Item("a", "短", "提示一"),
        tui.Item("b", "很长很长的标签名字", "提示二"),
    )
    lines = tui.render_menu(0, items)
    widths = {tui.display_width(line[: -len(item.hint)]) for line, item in zip(lines[3:], items, strict=False)}
    assert widths == {tui.HINT_COLUMN}


def test_note_choices_aligns_sizes(tmp_path):
    import re

    from chatsift import vault

    day1 = tmp_path / "Daily" / "2026-11-30"
    day2 = tmp_path / "Daily" / "2026-12-01"
    day1.mkdir(parents=True)
    day2.mkdir(parents=True)
    (day1 / "claude.md").write_text("x" * 2048, encoding="utf-8")
    (day2 / "a-rather-long-source-name.md").write_text("x", encoding="utf-8")

    choices = tui.note_choices(vault.iter_notes(tmp_path))

    prefixes = [re.sub(r"\d+ KB$", "", choice) for choice in choices]
    assert len({tui.display_width(prefix) for prefix in prefixes}) == 1
    assert any(choice.endswith("2 KB") for choice in choices)


# ---------------------------------------------------------------- 设置二级菜单


def test_settings_returns_on_back(monkeypatch):
    monkeypatch.setattr(tui, "choose", lambda *a, **k: "back")
    tui.action_settings()  # 不抛异常、能返回就是通过


def test_settings_quit_raises(monkeypatch):
    monkeypatch.setattr(tui, "choose", lambda *a, **k: None)
    with pytest.raises(tui.QuitRequested):
        tui.action_settings()


def test_settings_dispatches_to_submenu_action(monkeypatch):
    calls = []
    keys = iter(["hook", "back"])
    monkeypatch.setattr(tui, "choose", lambda *a, **k: next(keys))
    monkeypatch.setitem(tui.SETTINGS_ACTIONS, "hook", lambda: calls.append("hook"))

    tui.action_settings()

    assert calls == ["hook"]


def test_settings_passes_title_and_vault_subtitle(monkeypatch):
    seen = {}

    def fake_choose(items=None, **kwargs):
        seen["items"] = items or tui.MENU
        seen.update(kwargs)
        return "back"

    monkeypatch.setattr(tui, "choose", fake_choose)
    tui.action_settings()

    assert seen["title"] == "设置"
    assert "笔记库" in seen["subtitle"]
    assert seen["items"] is tui.SETTINGS_MENU


def _vault_env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    before = os.environ.pop("SIFT_VAULT", None)
    return before


def test_action_vault_writes_new_path(tmp_path, monkeypatch):
    _vault_env(tmp_path, monkeypatch)
    target = tmp_path / "我的库"
    target.mkdir()
    monkeypatch.setattr(tui, "ask", lambda *_a, **_k: str(target))

    tui.action_vault()

    env_file = tmp_path / "config" / "chatsift" / ".env"
    assert str(target.resolve()) in env_file.read_text(encoding="utf-8")
    assert os.environ["SIFT_VAULT"] == str(target.resolve())


def test_action_vault_keeps_current_on_empty_input(tmp_path, monkeypatch):
    _vault_env(tmp_path, monkeypatch)
    monkeypatch.setattr(tui, "ask", lambda *_a, **_k: "")

    tui.action_vault()

    assert not (tmp_path / "config" / "chatsift" / ".env").exists()


def test_action_vault_creates_missing_directory(tmp_path, monkeypatch):
    _vault_env(tmp_path, monkeypatch)
    target = tmp_path / "还不存在的库"
    monkeypatch.setattr(tui, "ask", lambda *_a, **_k: str(target))
    monkeypatch.setattr(tui, "confirm", lambda *_a, **_k: True)

    tui.action_vault()

    assert target.is_dir()
    assert os.environ["SIFT_VAULT"] == str(target.resolve())


def test_action_vault_aborts_when_creation_declined(tmp_path, monkeypatch):
    _vault_env(tmp_path, monkeypatch)
    target = tmp_path / "不想建"
    monkeypatch.setattr(tui, "ask", lambda *_a, **_k: str(target))
    monkeypatch.setattr(tui, "confirm", lambda *_a, **_k: False)

    tui.action_vault()

    assert not target.exists()
    assert "SIFT_VAULT" not in os.environ


def test_action_vault_rejects_file_path(tmp_path, monkeypatch):
    _vault_env(tmp_path, monkeypatch)
    target = tmp_path / "文件.txt"
    target.write_text("x", encoding="utf-8")
    monkeypatch.setattr(tui, "ask", lambda *_a, **_k: str(target))

    tui.action_vault()

    assert "SIFT_VAULT" not in os.environ


def test_run_setup_dispatches_hook_and_skill(monkeypatch):
    from chatsift import tui as tui_module

    seen = []

    def fake_configure(agents, path, remove, dry_run):
        seen.append(("hook", agents, remove, dry_run))
        return ["hook ok"]

    def fake_install(agents, remove=False, dry_run=False):
        seen.append(("skill", agents, remove, dry_run))
        return ["skill ok"]

    monkeypatch.setattr(tui_module, "configure", fake_configure)
    monkeypatch.setattr(tui_module, "install", fake_install)
    answers = iter([0, 0])  # 两次「安装或更新」
    monkeypatch.setattr(tui_module, "choose_from", lambda *a, **k: next(answers))
    monkeypatch.setattr(tui_module, "choose_many", lambda *a, **k: [0])  # Claude Code

    tui_module.action_setup_hook()
    tui_module.action_setup_skill()

    assert seen == [("hook", {"claude"}, False, False), ("skill", {"claude"}, False, False)]


# ---------------------------------------------------------------- 卸载


def test_settings_menu_has_uninstall():
    keys = [item.key for item in tui.SETTINGS_MENU]
    assert "uninstall" in keys


def test_uninstall_removes_hook_and_skill_for_both_agents(monkeypatch, capsys):
    from chatsift import tui as tui_module

    seen = []
    monkeypatch.setattr(tui_module, "confirm", lambda *_a, **_k: True)
    monkeypatch.setattr(
        tui_module,
        "configure",
        lambda agents, path, remove, dry_run: seen.append(("hook", agents, remove, dry_run))
        or ["hook 已移除"],
    )
    monkeypatch.setattr(
        tui_module,
        "install",
        lambda agents, remove=False, dry_run=False: seen.append(("skill", agents, remove, dry_run))
        or ["skill 已移除"],
    )

    tui_module.action_uninstall()

    assert seen == [
        ("hook", {"claude", "codex", "opencode", "gemini", "antigravity"}, True, False),
        ("skill", {"claude", "codex", "opencode", "gemini", "antigravity"}, True, False),
    ]
    out = capsys.readouterr().out
    assert "hook 已移除" in out and "skill 已移除" in out
    assert "uv tool uninstall chatsift" in out
    assert "笔记与配置都没有动" in out


def test_uninstall_cancels_without_touching_configs(monkeypatch, capsys):
    from chatsift import tui as tui_module

    called = []
    monkeypatch.setattr(tui_module, "confirm", lambda *_a, **_k: False)
    monkeypatch.setattr(tui_module, "configure", lambda *a, **k: called.append("hook") or [])
    monkeypatch.setattr(tui_module, "install", lambda *a, **k: called.append("skill") or [])

    tui_module.action_uninstall()

    assert called == []
    assert "已取消" in capsys.readouterr().out


def test_uninstall_says_what_will_be_kept(monkeypatch, capsys):
    from chatsift import tui as tui_module

    monkeypatch.setattr(tui_module, "confirm", lambda *_a, **_k: False)
    tui_module.action_uninstall()

    out = capsys.readouterr().out
    assert "Obsidian 笔记" in out
    assert "~/.config/chatsift/.env" in out


# ---------------------------------------------------------------- 大模型接口配置


def test_settings_menu_has_model():
    assert "model" in [item.key for item in tui.SETTINGS_MENU]
    assert "model" in tui.SETTINGS_ACTIONS


def test_pick_model_returns_selected(monkeypatch):
    monkeypatch.setattr(tui.api, "list_models", lambda base, key: ["甲", "乙"])
    monkeypatch.setattr(tui, "choose_from", lambda options, title: 1)
    assert tui.pick_model("https://x/v1", "sk") == "乙"


def test_pick_model_manual_entry(monkeypatch):
    monkeypatch.setattr(tui.api, "list_models", lambda base, key: ["甲"])
    monkeypatch.setattr(tui, "choose_from", lambda options, title: 1)
    monkeypatch.setattr(tui, "ask", lambda prompt="": "自填模型")
    assert tui.pick_model("https://x/v1", "sk") == "自填模型"


def test_pick_model_falls_back_when_fetch_fails(monkeypatch, capsys):
    def boom(base, key):
        raise tui.api.ApiError("401 认证失败")

    monkeypatch.setattr(tui.api, "list_models", boom)
    monkeypatch.setattr(tui, "ask", lambda prompt="": "手输模型")

    assert tui.pick_model("https://x/v1", "sk") == "手输模型"
    assert "拉取失败" in capsys.readouterr().out


def test_pick_model_keeps_current_on_empty_input(monkeypatch):
    monkeypatch.setattr(
        tui.api,
        "list_models",
        lambda base, key: (_ for _ in ()).throw(tui.api.ApiError("断了")),
    )
    monkeypatch.setattr(tui, "ask", lambda prompt="": "")

    assert tui.pick_model("https://x/v1", "sk", current="旧模型") == "旧模型"


def test_action_model_saves_config_and_tests_connection(monkeypatch, tmp_path, capsys):
    from chatsift import tui as tui_module

    monkeypatch.setattr(
        tui_module.api,
        "current",
        lambda: {"base_url": "", "api_key": "", "model": ""},
    )
    answers = iter(["https://x/v1", "sk-secret"])
    monkeypatch.setattr(tui_module, "ask", lambda *_a, **_k: next(answers))
    monkeypatch.setattr(tui_module, "pick_model", lambda *a, **k: "gpt-4o-mini")
    saved = {}
    monkeypatch.setattr(
        tui_module,
        "set_api_config",
        lambda base, key, model: saved.update(base=base, key=key, model=model) or tmp_path / ".env",
    )
    tested = {}
    monkeypatch.setattr(
        tui_module.api,
        "test_connection",
        lambda base, key, model: tested.update(tested=(base, key, model)) or 0.6,
    )

    tui_module.action_model()

    assert saved == {"base": "https://x/v1", "key": "sk-secret", "model": "gpt-4o-mini"}
    assert tested["tested"] == ("https://x/v1", "sk-secret", "gpt-4o-mini")
    out = capsys.readouterr().out
    assert "连接成功" in out and "0.6 秒" in out


def test_action_model_reports_connection_failure(monkeypatch, tmp_path, capsys):
    from chatsift import tui as tui_module

    monkeypatch.setattr(
        tui_module.api,
        "current",
        lambda: {"base_url": "", "api_key": "", "model": ""},
    )
    answers = iter(["https://x/v1", "sk-bad"])
    monkeypatch.setattr(tui_module, "ask", lambda *_a, **_k: next(answers))
    monkeypatch.setattr(tui_module, "pick_model", lambda *a, **k: "m")
    called = []
    monkeypatch.setattr(tui_module, "set_api_config", lambda *a: called.append(a) or tmp_path / ".env")

    def boom(*args, **kwargs):
        raise tui_module.api.ApiError("401 Unauthorized（Key 不对或没权限）")

    monkeypatch.setattr(tui_module.api, "test_connection", boom)

    tui_module.action_model()

    assert called  # 配置照样保存
    out = capsys.readouterr().out
    assert "连接失败" in out
    assert "配置已保存" in out


def test_action_model_skips_write_when_nothing_changed(monkeypatch, capsys):
    from chatsift import tui as tui_module

    current = {"base_url": "https://x/v1", "api_key": "sk", "model": "m"}
    monkeypatch.setattr(tui_module.api, "current", lambda: current)
    monkeypatch.setattr(tui_module, "ask", lambda *_a, **_k: "")
    monkeypatch.setattr(tui_module, "pick_model", lambda *a, **k: "m")
    called = []
    monkeypatch.setattr(tui_module, "set_api_config", lambda *a: called.append(a))
    monkeypatch.setattr(tui_module.api, "test_connection", lambda *a, **k: 0.1)

    tui_module.action_model()

    assert called == []
    assert "配置没有变化" in capsys.readouterr().out


def test_action_model_aborts_without_address(monkeypatch, capsys):
    from chatsift import tui as tui_module

    monkeypatch.setattr(
        tui_module.api,
        "current",
        lambda: {"base_url": "", "api_key": "", "model": ""},
    )
    monkeypatch.setattr(tui_module, "ask", lambda *_a, **_k: "")
    called = []
    monkeypatch.setattr(tui_module, "set_api_config", lambda *a: called.append(a))

    tui_module.action_model()

    assert called == []
    assert "没填地址" in capsys.readouterr().out


def test_choose_from_passes_title(monkeypatch):
    seen = {}

    def fake_choose(items=None, **kwargs):
        seen.update(kwargs)
        return "1"

    monkeypatch.setattr(tui, "choose", fake_choose)

    assert tui.choose_from(["甲", "乙"], "模型") == 1
    assert seen["title"] == "模型"
    assert seen["subtitle"] == ""


def test_action_digest_shows_stages_and_paths(monkeypatch, tmp_path, capsys):
    from datetime import date

    from chatsift.digest import DigestResult

    called = {}

    def fake_digest(target, *, on_stage=None, **kwargs):
        called["target"] = target
        if on_stage:
            on_stage("读笔记：2 份（claude、codex）")
        return DigestResult(
            date=target,
            sources=["claude", "codex"],
            wiki_path=tmp_path / "DailySiftWiki" / "2026-11-30.md",
            todo_path=tmp_path / "DailySiftTODO" / "2026-11-30.md",
        )

    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(tui.digest, "digest", fake_digest)
    monkeypatch.setattr(tui, "confirm", lambda *a, **k: False)

    tui.action_digest()

    out = capsys.readouterr().out
    assert "读笔记：2 份" in out
    assert "Wiki：" in out
    assert "TODO：" in out
    assert "接着编译" not in out
    assert called["target"] == date(2026, 11, 30)


def test_action_digest_skips_quietly_when_unchanged(monkeypatch, capsys):
    from chatsift.digest import DigestResult

    def fake_digest(target, *, on_stage=None, **kwargs):
        if on_stage:
            on_stage("输入没变，跳过（--force 可强制重跑）")
        return DigestResult(date=target, sources=["claude"], skipped=True)

    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(tui.digest, "digest", fake_digest)

    tui.action_digest()

    out = capsys.readouterr().out
    assert "没有变化，跳过" in out
    assert "Wiki：" not in out


def test_run_compile_shows_stages_and_pages(monkeypatch, tmp_path, capsys):
    from chatsift.compile import CompileResult

    def fake_compile(target, *, on_stage=None, **kwargs):
        if on_stage:
            on_stage("调模型编译：一概念一页，等模型返回…")
        return CompileResult(
            date=target,
            pages=[tmp_path / "SiftWiki" / "concepts" / "git.md"],
            log="新增 concepts/git.md",
        )

    monkeypatch.setattr(tui.wiki_compile, "compile_wiki", fake_compile)

    tui.run_compile("2026-11-30")

    out = capsys.readouterr().out
    assert "调模型编译" in out
    assert "页面：1" in out
    assert "git.md" in out


def test_run_compile_reports_failure(monkeypatch, capsys):
    from chatsift.compile import CompileError

    def boom(*args, **kwargs):
        raise CompileError("没有可编译的条目")

    monkeypatch.setattr(tui.wiki_compile, "compile_wiki", boom)

    tui.run_compile("2026-11-30")

    assert "没成功：没有可编译的条目" in capsys.readouterr().out


def test_action_digest_handles_interrupt(monkeypatch, capsys):
    def boom(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(tui, "pick_date", lambda: "2026-11-30")
    monkeypatch.setattr(tui, "spin", boom)

    tui.action_digest()

    assert "已中断" in capsys.readouterr().out


def test_run_compile_handles_interrupt(monkeypatch, capsys):
    def boom(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(tui, "spin", boom)

    tui.run_compile("2026-11-30")

    assert "已中断" in capsys.readouterr().out


def test_pick_agent_multiselect(monkeypatch):
    monkeypatch.setattr(tui, "choose_many", lambda options, title, **k: [0, 1, 2, 3, 4])
    assert tui.pick_agent() == {"claude", "codex", "opencode", "gemini", "antigravity"}

    monkeypatch.setattr(tui, "choose_many", lambda options, title, **k: [2])
    assert tui.pick_agent() == {"opencode"}

    monkeypatch.setattr(tui, "choose_many", lambda options, title, **k: None)
    assert tui.pick_agent() is None


class _FakeThread:
    def __init__(self) -> None:
        self.alive = True

    def is_alive(self) -> bool:
        return self.alive


class _FakeWeb:
    """替身：记录是否被停止，url / 端口与真实 RunningServer 一致。"""

    def __init__(self, port: int = 9000) -> None:
        self.thread = _FakeThread()
        self.url = f"http://127.0.0.1:{port}/"
        self.server = type("Server", (), {"server_address": ("127.0.0.1", port)})()
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True
        self.thread.alive = False


def test_action_web_open_starts_once_then_reuses(tmp_path, monkeypatch, capsys):
    page = tmp_path / "concepts" / "a.md"
    page.parent.mkdir(parents=True)
    page.write_text("---\ntitle: A\n---\n", encoding="utf-8")

    started: list[int] = []
    fake = _FakeWeb()
    tui.stop_web()
    monkeypatch.setattr(tui, "compiled_dir", lambda: tmp_path)
    monkeypatch.setattr(tui, "web_port", lambda: 9000)
    monkeypatch.setattr(
        tui.wiki_view, "start_background", lambda **kwargs: started.append(kwargs["port"]) or fake
    )
    opened: list[str] = []
    monkeypatch.setattr(tui.webbrowser, "open", lambda url: opened.append(url) or True)

    tui.action_web_open()
    tui.action_web_open()
    out = capsys.readouterr().out
    tui.stop_web()

    assert started == [9000]  # 第二次复用，不再起新服务
    assert opened == [fake.url, fake.url]
    assert fake.stopped is True
    assert "服务已在运行" in out


def test_action_web_open_warns_when_wiki_is_empty(tmp_path, monkeypatch, capsys):
    tui.stop_web()
    monkeypatch.setattr(tui, "compiled_dir", lambda: tmp_path)
    started: list[int] = []
    monkeypatch.setattr(tui.wiki_view, "start_background", lambda **kwargs: started.append(1))

    tui.action_web_open()

    assert started == []
    assert "还没有页面" in capsys.readouterr().out


def test_action_web_open_reports_start_failure(tmp_path, monkeypatch, capsys):
    page = tmp_path / "concepts" / "a.md"
    page.parent.mkdir(parents=True)
    page.write_text("x", encoding="utf-8")
    tui.stop_web()
    monkeypatch.setattr(tui, "compiled_dir", lambda: tmp_path)

    def boom(**kwargs):
        raise OSError("端口被占用")

    monkeypatch.setattr(tui.wiki_view, "start_background", boom)

    tui.action_web_open()

    assert "启动失败" in capsys.readouterr().out


def test_action_web_port_writes_valid_value(cfg_env, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(tui, "ask", lambda prompt="": "8899")

    tui.action_web_port()

    from chatsift import config

    assert config.web_port() == 8899
    assert "已写入" in capsys.readouterr().out


def test_action_web_port_rejects_junk_without_writing(cfg_env, monkeypatch, capsys):
    monkeypatch.setattr(tui, "ask", lambda prompt="": "abc")

    tui.action_web_port()

    from chatsift import config

    assert not config.user_config_path().exists()
    assert "1–65535" in capsys.readouterr().out


def test_action_web_port_stops_running_server(cfg_env, monkeypatch, capsys):
    fake = _FakeWeb()
    tui.stop_web()
    monkeypatch.setattr(tui, "_WEB", fake)
    monkeypatch.setattr(tui, "ask", lambda prompt="": "8899")

    tui.action_web_port()

    assert fake.stopped is True
    assert tui._WEB is None
    assert "新端口" in capsys.readouterr().out


def test_render_menu_never_exceeds_terminal_width():
    """窄终端下也不能让终端自动换行，否则重绘的光标上移会算错。"""
    subtitle = "知识库：" + "很长的路径/" * 12 + "（/Users/you/.config/chatsift/.env） · Web 端口：8766（未设置）"
    lines = tui.render_menu(
        0, tui.SETTINGS_MENU, title="设置", subtitle=subtitle, columns=60
    )

    assert all(tui.display_width(line) <= 59 for line in lines)
    joined = "\n".join(lines)
    for item in tui.SETTINGS_MENU:
        assert item.label in joined


def test_render_menu_wraps_long_subtitle_into_extra_lines():
    subtitle = "笔记库：" + "x" * 200

    lines = tui.render_menu(0, tui.MENU, title="设置", subtitle=subtitle, columns=40)

    assert sum(1 for line in lines if "x" in line) >= 5  # 200 列 / 39 ≈ 6 行
    assert all(tui.display_width(line) <= 39 for line in lines)


def test_render_menu_without_columns_keeps_old_shape():
    lines = tui.render_menu(0)

    assert lines[0] == tui.TITLE
    assert lines[1] == tui.SUBTITLE
    assert len(lines) == len(tui.MENU) + 5


def test_render_many_never_exceeds_terminal_width():
    lines = tui.render_many(
        0,
        ["claude — /very/long/path/to/a/command/that/keeps/going/and/going"],
        set(),
        title="目标 agent",
        columns=40,
    )

    assert all(tui.display_width(line) <= 39 for line in lines)


# ---------------------------------------------------------------- 定时任务设置


def _schedule_env(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("SIFT_VAULT", raising=False)


def test_action_schedule_unconfigured_back(tmp_path, monkeypatch, capsys):
    _schedule_env(tmp_path, monkeypatch)
    monkeypatch.setattr(tui.schedule_mod, "is_installed", lambda: False)
    monkeypatch.setattr(tui, "choose_from", lambda options, title: len(options) - 1)

    tui.action_schedule()

    out = capsys.readouterr().out
    assert "未配置定时任务" in out
    assert not tui.schedule_mod.schedule_config_path().exists()


def test_action_schedule_configures_and_installs(tmp_path, monkeypatch, capsys):
    _schedule_env(tmp_path, monkeypatch)
    monkeypatch.setattr(tui.schedule_mod, "is_installed", lambda: False)
    monkeypatch.setattr(
        tui.schedule_mod, "default_sources", lambda: ("claude", "codex")
    )
    monkeypatch.setattr(tui.summarize, "agent_available", lambda key: key == "codex")
    monkeypatch.setattr(tui, "ask", lambda prompt="": "7:05")
    monkeypatch.setattr(
        tui, "choose_from", lambda options, title: 1 if "到点总结" in title else 0
    )
    monkeypatch.setattr(tui, "choose_many", lambda *a, **k: pytest.fail("不该选来源"))
    monkeypatch.setattr(tui, "confirm", lambda prompt, default=True: True)
    installed = []

    def fake_install(cfg):
        installed.append(cfg)
        return tui.schedule_mod.InstallResult("launchd", "/tmp/schedule.plist", True)

    monkeypatch.setattr(tui.schedule_mod, "install", fake_install)

    tui.action_schedule()

    cfg = tui.schedule_mod.load_schedule()
    assert cfg.time == "07:05"
    assert cfg.target == tui.schedule_mod.TARGET_YESTERDAY
    assert cfg.sources == ("claude", "codex")
    assert cfg.pipeline is True
    assert cfg.enabled is True
    assert installed == [cfg]
    out = capsys.readouterr().out
    assert "总结来源：claude、codex（默认来源）" in out
    assert "已安装" in out
    assert "下次执行" in out


def test_action_schedule_disable_keeps_config(tmp_path, monkeypatch, capsys):
    _schedule_env(tmp_path, monkeypatch)
    cfg = tui.schedule_mod.Schedule(
        time="23:30", target=tui.schedule_mod.TARGET_TODAY, sources=("claude",)
    )
    tui.schedule_mod.save_schedule(cfg)
    monkeypatch.setattr(tui.schedule_mod, "is_installed", lambda: True)
    monkeypatch.setattr(tui, "choose_from", lambda options, title: 1)
    monkeypatch.setattr(tui, "confirm", lambda prompt, default=False: True)
    removed = []
    monkeypatch.setattr(
        tui.schedule_mod, "uninstall", lambda: removed.append(True) or True
    )

    tui.action_schedule()

    assert removed == [True]
    saved = tui.schedule_mod.load_schedule()
    assert saved.enabled is False
    assert "已停用" in capsys.readouterr().out


def test_action_schedule_invalid_time_does_nothing(tmp_path, monkeypatch, capsys):
    _schedule_env(tmp_path, monkeypatch)
    monkeypatch.setattr(tui.schedule_mod, "is_installed", lambda: False)
    monkeypatch.setattr(tui, "choose_from", lambda options, title: 0)
    monkeypatch.setattr(tui, "ask", lambda prompt="": "99:99")

    tui.action_schedule()

    assert "超出范围" in capsys.readouterr().out
    assert tui.schedule_mod.load_schedule() is None


def test_action_schedule_install_failure_reports(tmp_path, monkeypatch, capsys):
    _schedule_env(tmp_path, monkeypatch)
    monkeypatch.setattr(tui.schedule_mod, "is_installed", lambda: False)
    monkeypatch.setattr(tui, "ask", lambda prompt="": "23:30")
    monkeypatch.setattr(tui, "choose_from", lambda options, title: 0)
    monkeypatch.setattr(tui, "choose_many", lambda options, title, **kw: [0])
    monkeypatch.setattr(tui, "confirm", lambda prompt, default=True: True)

    def boom(cfg):
        raise tui.schedule_mod.ScheduleError("launchctl 不可用")

    monkeypatch.setattr(tui.schedule_mod, "install", boom)

    tui.action_schedule()

    assert "安装失败" in capsys.readouterr().out
    assert tui.schedule_mod.load_schedule() is None


def test_action_schedule_shows_preflight_and_rejects_by_default(tmp_path, monkeypatch, capsys):
    _schedule_env(tmp_path, monkeypatch)
    existing = tui.schedule_mod.Schedule(
        time="22:00", sources=("claude",), pipeline=True
    )
    tui.schedule_mod.save_schedule(existing)
    monkeypatch.setattr(tui.schedule_mod, "is_installed", lambda: True)
    monkeypatch.setattr(tui.schedule_mod, "default_sources", lambda: ("claude",))
    issue = tui.schedule_mod.PreflightIssue(
        tui.schedule_mod.PREFLIGHT_MISSING_AGENT,
        "来源 Claude Code（claude）命令不可用",
        "先安装 Claude Code",
    )
    monkeypatch.setattr(tui.schedule_mod, "preflight", lambda cfg: [issue])
    monkeypatch.setattr(tui, "choose_from", lambda options, title: 0)
    monkeypatch.setattr(tui, "ask", lambda prompt="": "23:30")
    confirm_defaults = []

    def fake_confirm(prompt, default=True):
        confirm_defaults.append((prompt, default))
        if "安装" in prompt:
            return False
        return True

    monkeypatch.setattr(tui, "confirm", fake_confirm)
    installed = []
    monkeypatch.setattr(
        tui.schedule_mod,
        "install",
        lambda cfg: installed.append(cfg)
        or tui.schedule_mod.InstallResult("launchd", "/tmp/x.plist", True),
    )

    tui.action_schedule()

    out = capsys.readouterr().out
    assert "启用前检查发现 1 个问题" in out
    assert "Claude Code（claude）命令不可用" in out
    assert "建议：先安装 Claude Code" in out
    assert installed == []
    assert tui.schedule_mod.load_schedule().time == "22:00"
    install_prompts = [default for prompt, default in confirm_defaults if "安装" in prompt]
    assert install_prompts == [False]


def test_action_schedule_preflight_issue_confirmed_still_installs(
    tmp_path, monkeypatch, capsys
):
    _schedule_env(tmp_path, monkeypatch)
    monkeypatch.setattr(tui.schedule_mod, "is_installed", lambda: False)
    monkeypatch.setattr(tui.schedule_mod, "default_sources", lambda: ("claude",))
    issue = tui.schedule_mod.PreflightIssue(
        tui.schedule_mod.PREFLIGHT_MISSING_API,
        "汇总模型接口没配齐：缺模型",
        "运行 sift model set 补齐",
    )
    monkeypatch.setattr(tui.schedule_mod, "preflight", lambda cfg: [issue])
    monkeypatch.setattr(tui, "choose_from", lambda options, title: 0)
    monkeypatch.setattr(tui, "ask", lambda prompt="": "23:30")
    confirm_defaults = []

    def fake_confirm(prompt, default=True):
        confirm_defaults.append((prompt, default))
        return True

    monkeypatch.setattr(tui, "confirm", fake_confirm)
    installed = []
    monkeypatch.setattr(
        tui.schedule_mod,
        "install",
        lambda cfg: installed.append(cfg)
        or tui.schedule_mod.InstallResult("launchd", "/tmp/x.plist", True),
    )

    tui.action_schedule()

    cfg = tui.schedule_mod.load_schedule()
    assert cfg is not None
    assert cfg.time == "23:30"
    assert installed == [cfg]
    out = capsys.readouterr().out
    assert "缺模型" in out
    assert "启用前检查发现 1 个问题" in out
    install_prompts = [default for prompt, default in confirm_defaults if "安装" in prompt]
    assert install_prompts == [False]


def test_action_schedule_preflight_pass_keeps_default_confirm(tmp_path, monkeypatch, capsys):
    _schedule_env(tmp_path, monkeypatch)
    monkeypatch.setattr(tui.schedule_mod, "is_installed", lambda: False)
    monkeypatch.setattr(tui.schedule_mod, "default_sources", lambda: ("claude",))
    monkeypatch.setattr(tui.schedule_mod, "preflight", lambda cfg: [])
    monkeypatch.setattr(tui, "choose_from", lambda options, title: 0)
    monkeypatch.setattr(tui, "ask", lambda prompt="": "23:30")
    confirm_defaults = []

    def fake_confirm(prompt, default=True):
        confirm_defaults.append((prompt, default))
        return True

    monkeypatch.setattr(tui, "confirm", fake_confirm)
    installed = []
    monkeypatch.setattr(
        tui.schedule_mod,
        "install",
        lambda cfg: installed.append(cfg)
        or tui.schedule_mod.InstallResult("launchd", "/tmp/x.plist", True),
    )

    tui.action_schedule()

    out = capsys.readouterr().out
    assert "启用前检查：通过" in out
    install_prompts = [default for prompt, default in confirm_defaults if "安装" in prompt]
    assert install_prompts == [True]
    assert len(installed) == 1


# ---------------------------------------------------------------- IDEA-0024 公共操作锁


def test_tui_actions_busy_print_message_and_do_nothing(monkeypatch, capsys):
    from chatsift import locking

    calls = []
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-12-23")
    monkeypatch.setattr(
        tui, "run_summary", lambda *a, **k: calls.append("summary") or "ok"
    )
    monkeypatch.setattr(tui, "_summarize_many", lambda *a, **k: calls.append("many") or ([], [], False))
    monkeypatch.setattr(tui, "run_digest", lambda *a, **k: calls.append("digest") or "ok")
    monkeypatch.setattr(tui, "run_compile", lambda *a, **k: calls.append("compile"))

    with locking.operation_lock() as acquired:
        assert acquired is True
        for action in (
            tui.action_summarize,
            tui.action_summarize_date,
            tui.action_digest,
            tui.action_compile,
            tui.action_summarize_all,
        ):
            action()
            assert "已有任务正在运行，请稍后再试" in capsys.readouterr().out
    assert calls == []


def test_action_summarize_all_holds_lock_for_whole_chain_and_releases(monkeypatch):
    from chatsift import locking

    seen = []
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-12-23")
    monkeypatch.setattr(
        tui, "_summarize_many", lambda sources, day: (list(sources), [], False)
    )

    def fake_digest(day):
        with locking.operation_lock() as ok:
            seen.append(("digest", ok))
        return "ok"

    def fake_compile(day):
        with locking.operation_lock() as ok:
            seen.append(("compile", ok))

    monkeypatch.setattr(tui, "run_digest", fake_digest)
    monkeypatch.setattr(tui, "run_compile", fake_compile)

    tui.action_summarize_all()
    assert seen == [("digest", False), ("compile", False)]
    with locking.operation_lock() as after:
        assert after is True


def test_action_summarize_all_releases_lock_on_interrupt(monkeypatch):
    import pytest

    from chatsift import locking

    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "pick_date", lambda: "2026-12-23")

    def interrupt(*args, **kwargs):
        with locking.operation_lock() as ok:
            assert ok is False
        raise KeyboardInterrupt

    monkeypatch.setattr(tui, "_summarize_many", interrupt)
    with pytest.raises(KeyboardInterrupt):
        tui.action_summarize_all()
    with locking.operation_lock() as after:
        assert after is True


def test_tui_lock_system_error_prints_and_returns(monkeypatch, tmp_path, capsys):
    from chatsift import config

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    lock_path = config.operation_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.mkdir()
    calls = []
    monkeypatch.setattr(tui, "pick_summarize_sources", lambda: ["claude"])
    monkeypatch.setattr(tui, "_summarize_many", lambda *a, **k: calls.append(1))
    tui.action_summarize()
    assert "无法获取操作锁" in capsys.readouterr().out
    assert calls == []


def test_run_summary_prints_exclusion_line(monkeypatch, tmp_path, capsys):
    from datetime import date

    from chatsift import summarize

    note = tmp_path / "2026-12-01-claude.md"
    note.write_text("# 笔记", encoding="utf-8")
    result = summarize.SummaryResult(
        source="claude",
        day=date(2026, 12, 1),
        path=note,
        materials=summarize.collect.Materials(
            source="claude", day=date(2026, 12, 1), text="素材", excluded_sessions=3
        ),
        prompt_chars=100,
        output_chars=200,
        elapsed=12.5,
        counts={"done": 3},
    )
    monkeypatch.setattr(summarize, "summarize", lambda *a, **k: result)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "n")
    assert tui.run_summary("claude", "2026-12-01") == "ok"
    out = capsys.readouterr().out
    assert "排除：3 个会话（命中本地排除规则）" in out
