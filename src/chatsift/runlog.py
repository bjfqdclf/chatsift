"""失败留档：把报错原文追加到知识库 ``outputs/logs/<日期>.log``。

命令行出错只往 stderr 打一行；桌面端把 stderr 收进内存日志，重启就没了。
偶发失败（接口超时、模型输出不合格式）事后无从复盘，所以这里把
「时间 + 命令 + 退出码 + 完整报错」落到磁盘。

约定：

* 记录失败绝不影响命令本身的输出与退出码，内部异常一律吞掉；
* 没配知识库（``vault_path()`` 抛 ``SystemExit``）时退回
  ``~/.config/chatsift/logs/``，保证「没配置」这件事也能查；
* 单个日志文件超过 ``MAX_BYTES`` 时只保留后一半，避免无限增长。
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Sequence
from zoneinfo import ZoneInfo

from chatsift.config import user_config_path
from chatsift.vault import outputs_dir

TZ = ZoneInfo("Asia/Shanghai")
LOG_DIRNAME = "logs"
MAX_BYTES = 256 * 1024
_SECRET_FLAGS = frozenset({"--api-key", "--key", "-k"})


def _now(moment: datetime | None = None) -> datetime:
    return moment or datetime.now(TZ)


def logs_dir() -> Path:
    """日志目录：知识库 ``outputs/logs/``；知识库不可用时退回用户配置目录。"""
    try:
        return outputs_dir() / LOG_DIRNAME
    except SystemExit:
        return user_config_path().parent / LOG_DIRNAME


def log_path(day: date | None = None, *, now: datetime | None = None) -> Path:
    """当天日志文件；``day`` 缺省取当前上海日期。"""
    target = day or _now(now).date()
    return logs_dir() / f"{target.isoformat()}.log"


def mask_arguments(arguments: Sequence[str]) -> list[str]:
    """把 ``--api-key sk-…`` 这类参数的值换成掩码，别把 Key 写进日志。"""
    masked: list[str] = []
    hide_next = False
    for item in arguments:
        if hide_next:
            masked.append(_mask(item))
            hide_next = False
            continue
        masked.append(item)
        hide_next = item.split("=", 1)[0] in _SECRET_FLAGS and "=" not in item
    return masked


def _mask(value: str) -> str:
    if len(value) <= 8:
        return "•" * len(value)
    return f"{value[:3]}…{value[-4:]}"


def _trim(path: Path) -> None:
    """超过上限时只留后一半，从整行处切开。"""
    try:
        size = path.stat().st_size
    except OSError:
        return
    if size <= MAX_BYTES:
        return
    kept = path.read_bytes()[-(MAX_BYTES // 2) :]
    newline = kept.find(b"\n")
    if 0 <= newline < len(kept) - 1:
        kept = kept[newline + 1 :]
    path.write_bytes(kept)


def _render(
    moment: datetime,
    command: str,
    arguments: Sequence[str],
    message: str,
    code: int | None,
    traceback_text: str | None,
) -> str:
    command_line = " ".join(["sift", command, *mask_arguments(arguments)]).strip()
    head = [f"## {moment.strftime('%Y-%m-%d %H:%M:%S %z')}", command_line]
    if code is not None:
        head.append(f"exit {code}")
    lines = [" · ".join(head)]
    body = (message or "").strip()
    if body:
        lines.extend(f"  {line}" for line in body.splitlines())
    else:
        lines.append("  （没有错误信息）")
    if traceback_text:
        lines.extend(f"  | {line}" for line in traceback_text.strip().splitlines())
    return "\n".join(lines) + "\n\n"


def record(
    command: str,
    arguments: Sequence[str] = (),
    message: str = "",
    *,
    code: int | None = 1,
    traceback_text: str | None = None,
    now: datetime | None = None,
) -> Path | None:
    """追加一条失败记录，返回写到的文件；写不进去返回 ``None``。"""
    moment = _now(now)
    path = log_path(moment.date(), now=moment)
    entry = _render(moment, command, arguments, message, code, traceback_text)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _trim(path)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(entry)
    except OSError:
        return None
    return path
