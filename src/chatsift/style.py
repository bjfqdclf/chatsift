"""终端着色：只在交互终端里输出 ANSI，管道 / CI / NO_COLOR 保持纯文本。

系统提示统一走这里，笔记正文、JSON、提示词这些「数据」不要着色，避免
复制出来带一堆转义序列。
"""

from __future__ import annotations

import os
import sys
from typing import TextIO

RESET = "\033[0m"

_CODES = {
    "title": "1;36",  # 标题：加粗青色
    "accent": "96",  # 小节标题：亮青
    "info": "36",  # 系统信息：青色
    "ok": "32",  # 成功：绿色
    "warn": "33",  # 警告 / 跳过：黄色
    "error": "31",  # 失败：红色
    "dim": "2",  # 次要说明：灰色
    "bold": "1",
}


def enabled(stream: TextIO | None = None) -> bool:
    """当前流要不要上色。

    ``NO_COLOR`` 与 ``TERM=dumb`` 优先；非 TTY（管道、CI、重定向到文件）
    一律不着色，测试里捕获的输出也能保持纯文本。
    """
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("TERM") == "dumb":
        return False
    stream = stream if stream is not None else sys.stdout
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


def paint(text: str, tone: str | None, *, stream: TextIO | None = None) -> str:
    """按 tone 给文本套 ANSI；tone 未知或不该着色时原样返回。"""
    code = _CODES.get(tone) if tone else None
    if not text or not code or not enabled(stream):
        return text
    return f"\033[{code}m{text}{RESET}"


def title(text: str, *, stream: TextIO | None = None) -> str:
    return paint(text, "title", stream=stream)


def accent(text: str, *, stream: TextIO | None = None) -> str:
    return paint(text, "accent", stream=stream)


def info(text: str, *, stream: TextIO | None = None) -> str:
    return paint(text, "info", stream=stream)


def ok(text: str, *, stream: TextIO | None = None) -> str:
    return paint(text, "ok", stream=stream)


def warn(text: str, *, stream: TextIO | None = None) -> str:
    return paint(text, "warn", stream=stream)


def error(text: str, *, stream: TextIO | None = None) -> str:
    return paint(text, "error", stream=stream)


def dim(text: str, *, stream: TextIO | None = None) -> str:
    return paint(text, "dim", stream=stream)


def bold(text: str, *, stream: TextIO | None = None) -> str:
    return paint(text, "bold", stream=stream)
