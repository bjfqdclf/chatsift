"""进度显示测试：TTY 原地刷新，非 TTY 只打日志。"""

from io import StringIO

from chatsift.progress import Spinner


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

    assert "完成\n" in out.getvalue()
    assert out.getvalue().endswith("完成\n")


def test_stage_clears_active_spinner():
    out = _Tty()
    spinner = Spinner(stream=out)
    spinner.tick(0.0, 0)
    spinner.stage("已写入")

    assert "已写入\n" in out.getvalue()
    assert "\r\033[K已写入" in out.getvalue()


def test_context_manager_does_not_raise():
    out = _Tty()
    with Spinner(stream=out) as spinner:
        spinner.tick(0.0, 0)


def test_enabled_flag_overrides_isatty():
    out = _Pipe()
    spinner = Spinner(stream=out, enabled=True)
    spinner.tick(0.0, 0)
    assert "\r" in out.getvalue()
