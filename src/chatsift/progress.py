"""终端进度显示：阶段日志 + 转圈动画。

交互界面和 ``sift summarize`` 共用。终端里原地刷新一行（``\\r`` + 清行），
不是终端（管道、CI）就只打阶段日志，避免刷出一堆转义序列。
"""

from __future__ import annotations

import sys
import time

FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class Spinner:
    """一行进度条。

    ``stage()`` 打一条会被保留的日志；``tick()`` 原地刷新「生成中…」那一行。
    """

    def __init__(self, stream=None, enabled: bool | None = None) -> None:
        self.stream = stream or sys.stdout
        if enabled is None:
            enabled = getattr(self.stream, "isatty", lambda: False)()
        self.enabled = enabled
        self._frame = 0
        self._active = False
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
        self._clear()
        self._write(f"{message}\n")

    def tick(self, elapsed: float, chars: int, label: str = "生成中") -> None:
        """刷新转圈行。非终端环境只打一次起始提示。"""
        if not self.enabled:
            if not self._active:
                self._write(f"  {label}…（完成后一次性输出）\n")
                self._active = True
            return

        frame = FRAMES[self._frame % len(FRAMES)]
        self._frame += 1
        self._write(f"\r\033[K  {frame} {label}… {elapsed:.0f}s · 已收到 {chars:,} 字符")
        self._active = True

    def done(self, message: str = "") -> None:
        self._clear()
        if message:
            self._write(f"{message}\n")

    def __enter__(self) -> "Spinner":
        return self

    def __exit__(self, *exc_info) -> None:
        self._clear()
