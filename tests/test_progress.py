"""进度显示测试：TTY 原地刷新，非 TTY 只打日志。"""

import re
from io import StringIO

from chatsift.progress import Spinner

_ANSI = re.compile(r"\033\[[0-9;]*m")


def _plain(text: str) -> str:
    return _ANSI.sub("", text)


class _Tty(StringIO):
    def isatty(self) -> bool:
        return True


class _Pipe(StringIO):
    def isatty(self) -> bool:
        return False


def test_stage_prints_line_in_pipe():
    out = _Pipe()
    Spinner(stream=out).stage("素材：1 条")
    assert out.getvalue() == "素材：1 条\n"


def test_tick_in_pipe_prints_once():
    out = _Pipe()
    spinner = Spinner(stream=out)
    spinner.tick(0.1, 0)
    spinner.tick(1.0, 100)
    assert out.getvalue().count("生成中") == 1


def test_tick_in_tty_redraws_same_line():
    out = _Tty()
    spinner = Spinner(stream=out)
    spinner.tick(0.0, 0)
    spinner.tick(1.0, 100)

    text = out.getvalue()
    assert text.count("\r") == 2
    assert "已收到 100 字符" in text
    assert "1s" in text


def test_done_clears_spinner_line():
    out = _Tty()
    spinner = Spinner(stream=out)
    spinner.tick(0.0, 0)
    spinner.done("完成")

    assert "完成\n" in _plain(out.getvalue())
    assert _plain(out.getvalue()).endswith("完成\n")


def test_stage_clears_active_spinner():
    out = _Tty()
    spinner = Spinner(stream=out)
    spinner.tick(0.0, 0)
    spinner.stage("已写入")

    assert "已写入\n" in _plain(out.getvalue())
    assert "\r\033[K" in out.getvalue()


def test_context_manager_does_not_raise():
    out = _Tty()
    with Spinner(stream=out) as spinner:
        spinner.tick(0.0, 0)


def test_enabled_flag_overrides_isatty():
    out = _Pipe()
    spinner = Spinner(stream=out, enabled=True)
    spinner.tick(0.0, 0)
    assert "\r" in out.getvalue()


def test_spin_returns_value():
    from chatsift.progress import spin

    assert spin(lambda: "结果", label="测试") == "结果"


def test_spin_propagates_exception():
    import pytest

    from chatsift.progress import spin

    def boom():
        raise ValueError("炸了")

    with pytest.raises(ValueError, match="炸了"):
        spin(boom, label="测试")


def test_spin_ticks_while_waiting():
    import time

    from chatsift.progress import spin

    out = _Tty()
    spinner = Spinner(stream=out)

    spin(lambda: time.sleep(0.12) or "ok", label="编译中", spinner=spinner, interval=0.02)

    text = out.getvalue()
    assert "编译中" in text
    assert "\r" in text
    # 没有字符流时只报耗时，不谎报「已收到 0 字符」
    assert "已收到" not in text


def test_notify_skips_when_no_listener():
    from chatsift.progress import notify

    notify(None, "没人听")  # 不应抛错


def test_tick_in_pipe_reprints_after_interval():
    """管道 / 桌面端日志面板也要看得见进度，不能只打一行就不再动。"""
    out = _Pipe()
    spinner = Spinner(stream=out, print_every=0.0)
    spinner.update(10, 5)
    spinner.tick(1.0)
    spinner.tick(2.0)

    text = _plain(out.getvalue())
    assert text.count("正文") == 2
    assert "思考 5 字" in text
    assert "正文 10 字" in text


def test_tick_in_tty_shows_thinking_and_content():
    out = _Tty()
    spinner = Spinner(stream=out)
    spinner.update(1200, 3400)
    spinner.tick(42.0)

    text = _plain(out.getvalue())
    assert "思考 3.4k 字" in text
    assert "正文 1.2k 字" in text
    assert "42s" in text


def test_update_does_not_print_by_itself():
    out = _Tty()
    spinner = Spinner(stream=out)
    spinner.update(100, 200)
    assert out.getvalue() == ""
