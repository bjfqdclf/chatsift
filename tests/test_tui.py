"""交互界面的纯逻辑测试：菜单渲染、选择移动、编号降级、日期解析。

真正的 TTY 交互不在这里测（需要终端），这里覆盖的是容易写错的纯函数。
"""

import pytest

from chatsift import tui


def test_render_menu_marks_only_selected_item():
    lines = tui.render_menu(2)
    marked = [line for line in lines if line.startswith(" ❯")]
    assert len(marked) == 1
    assert "查看笔记" in marked[0]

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
    monkeypatch.setattr("builtins.input", lambda _prompt="": "3")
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


def test_parse_date_accepts_iso_and_rejects_junk():
    assert tui.parse_date("2026-11-30") == "2026-11-30"
    assert tui.parse_date(" 2026-01-02 ") == "2026-01-02"
    assert tui.parse_date("2026-13-01") is None
    assert tui.parse_date("今天") is None


def test_detect_sources_falls_back_to_common_two(monkeypatch):
    monkeypatch.setattr(tui, "SOURCE_MARKERS", (("claude", tui.Path("/nope")),))
    assert tui.detect_sources() == ["claude", "codex"]


def test_detect_sources_prefers_existing_markers(monkeypatch, tmp_path):
    marker = tmp_path / "codex"
    marker.mkdir()
    monkeypatch.setattr(tui, "SOURCE_MARKERS", (("codex", marker), ("claude", tmp_path / "missing")))
    assert tui.detect_sources() == ["codex"]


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


@pytest.mark.parametrize("key", ["prompt", "prompt_date", "browse", "parse", "setup", "doctor"])
def test_menu_keys_are_unique_and_known(key):
    assert [item.key for item in tui.MENU].count(key) == 1


class _NotATty:
    def isatty(self) -> bool:
        return False


def test_read_key_falls_back_to_enter_without_tty(monkeypatch):
    monkeypatch.setattr(tui.sys, "stdin", _NotATty())
    assert tui.read_key() == "enter"
