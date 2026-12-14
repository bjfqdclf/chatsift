"""终端进度显示：阶段日志 + 转圈动画。

交互界面和 ``sift summarize`` 共用。终端里原地刷新一行（``\\r`` + 清行），
不是终端（管道、CI）就只打阶段日志，避免刷出一堆转义序列。

``spin()`` 用来给「没有流式输出」的调用（调大模型接口）补上转圈：
调用放到后台线程，主线程负责刷新那一行。
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from typing import TypeVar

from chatsift import style

FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

T = TypeVar("T")

StageFn = Callable[[str], None]


def _short(count: int) -> str:
    """字数缩写：1200 → 1.2k，免得进度行太长。"""
    return f"{count / 1000:.1f}k" if count >= 1000 else str(count)



def notify(on_stage: StageFn | None, message: str) -> None:
    """把阶段变化报给界面；没人监听就静默。"""
    if on_stage:
        on_stage(message)


class Spinner:
    """一行进度条。

    ``stage()`` 打一条会被保留的日志；``tick()`` 原地刷新「生成中…」那一行。
    两个方法可能来自不同线程（见 ``spin``），所以写操作加锁。

    ``update()`` 用来喂流式进度（已收多少正文 / 思考字符）：调用方在收数据的
    线程里调，``tick()`` 在主线程里渲染。非终端（管道、桌面端日志面板）不能
    原地刷新，改成每隔 ``print_every`` 秒打一行新的，至少让人看见在动。
    """

    def __init__(self, stream=None, enabled: bool | None = None, print_every: float = 5.0) -> None:
        self.stream = stream or sys.stdout
        if enabled is None:
            enabled = getattr(self.stream, "isatty", lambda: False)()
        self.enabled = enabled
        self.print_every = print_every
        self._frame = 0
        self._active = False
        self._lock = threading.Lock()
        self._content = 0
        self._thinking = 0
        self._streaming = False
        self._last_print = 0.0
        self.started = time.monotonic()

    def _write(self, text: str) -> None:
        self.stream.write(text)
        self.stream.flush()

    def _clear(self) -> None:
        if self._active and self.enabled:
            self._write("\r\033[K")
        self._active = False

    def stage(self, message: str) -> None:
        """打一条终态日志，并清掉正在转圈的行。"""
        with self._lock:
            self._clear()
            self._last_print = time.monotonic()
            self._write(f"{style.info(message, stream=self.stream)}\n")

    def update(self, content_chars: int, thinking_chars: int = 0) -> None:
        """记下流式已收到的字数；渲染交给 ``tick()``。"""
        with self._lock:
            self._content = content_chars
            self._thinking = thinking_chars
            self._streaming = True

    def _detail(self, chars: int | None, streaming: bool, content: int, thinking: int) -> str:
        """进度细节：显式 chars 沿用旧文案，流式则分别报思考与正文。"""
        if chars is not None:
            return f" · 已收到 {chars:,} 字符"
        if not streaming:
            return ""
        parts = []
        if thinking:
            parts.append(f"思考 {_short(thinking)} 字")
        parts.append(f"正文 {_short(content)} 字")
        return " · " + " · ".join(parts)

    def tick(self, elapsed: float, chars: int | None = None, label: str = "生成中") -> None:
        """刷新转圈行。

        ``chars`` 为空时只显示耗时；``update()`` 喂过流式进度后会带上字数。
        非终端环境只按 ``print_every`` 打几行，避免刷屏。
        """
        with self._lock:
            content = self._content
            thinking = self._thinking
            detail = self._detail(chars, self._streaming, content, thinking)

            if not self.enabled:
                now = time.monotonic()
                if self._active and now - self._last_print < self.print_every:
                    return
                suffix = detail or "（完成后一次性输出）"
                line = style.dim(f"  {label}… {elapsed:.0f}s{suffix}", stream=self.stream)
                self._write(f"{line}\n")
                self._active = True
                self._last_print = now
                return

            frame = FRAMES[self._frame % len(FRAMES)]
            self._frame += 1
            line = f"  {frame} {label}… {elapsed:.0f}s{detail}"
            self._write(f"\r\033[K{style.info(line, stream=self.stream)}")
            self._active = True

    def done(self, message: str = "") -> None:
        with self._lock:
            self._clear()
            if message:
                self._write(f"{style.ok(message, stream=self.stream)}\n")

    def __enter__(self) -> "Spinner":
        return self

    def __exit__(self, *exc_info) -> None:
        self._clear()


def spin(
    call: Callable[[], T],
    *,
    label: str = "生成中",
    spinner: Spinner | None = None,
    interval: float = 0.1,
) -> T:
    """在后台线程跑 ``call()``，主线程转圈，返回它的返回值。

    用于没有流式输出、但耗时较长的调用（比如一次性调模型接口）。
    异常会原样抛回调用方，``KeyboardInterrupt`` 也能立刻打断。
    """
    spinner = spinner or Spinner()
    outcome: list[T] = []
    failure: list[BaseException] = []
    finished = threading.Event()

    def worker() -> None:
        try:
            outcome.append(call())
        except BaseException as exc:  # noqa: BLE001 - 原样带回主线程
            failure.append(exc)
        finally:
            finished.set()

    thread = threading.Thread(target=worker, name="sift-spin", daemon=True)
    started = time.monotonic()
    thread.start()
    try:
        while not finished.wait(interval):
            spinner.tick(time.monotonic() - started, label=label)
    finally:
        spinner.done()

    if failure:
        raise failure[0]
    return outcome[0]
