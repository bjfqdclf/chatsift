"""终端着色测试：TTY 上色，管道 / NO_COLOR / TERM=dumb 保持纯文本。"""

from io import StringIO

from chatsift import style, tui


class _Tty(StringIO):
    def isatty(self) -> bool:
        return True


class _Pipe(StringIO):
    def isatty(self) -> bool:
        return False


def test_pipe_has_no_ansi():
    assert style.info("系统信息", stream=_Pipe()) == "系统信息"


def test_tty_gets_ansi(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("TERM", raising=False)
    out = style.info("系统信息", stream=_Tty())
    assert out.startswith("\033[36m")
    assert out.endswith(style.RESET)
    assert "系统信息" in out


def test_no_color_env_disables(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    assert style.ok("完成", stream=_Tty()) == "完成"


def test_dumb_term_disables(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "dumb")
    assert style.warn("注意", stream=_Tty()) == "注意"


def test_empty_text_is_not_wrapped(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert style.error("", stream=_Tty()) == ""


def test_render_menu_colors_selected_item_in_tty(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("TERM", raising=False)
    monkeypatch.setattr(tui.sys, "stdout", _Tty())

    lines = tui.render_menu(0)

    assert "\033[" in lines[0]  # 标题
    assert "\033[" in lines[3]  # 选中项
    assert any("\033[" in line for line in lines)


def test_render_menu_stays_plain_in_pipe(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(tui.sys, "stdout", _Pipe())

    lines = tui.render_menu(0)

    assert all("\033[" not in line for line in lines)
