"""跨进程数据操作锁：同一用户配置下只允许一个会调模型 / 写盘的命令运行。

基于 POSIX ``fcntl.flock`` 非阻塞独占锁：

* 拿不到锁立即返回忙碌（yield ``False``），不等待；
* 锁文件不写 PID / 元数据、**不删除**（保持 inode 稳定，残留空文件无害）；
* 进程正常退出 / 异常 / 被杀由内核自动释放锁；
* 打开目录、锁文件或 ``flock`` 失败是系统错误，抛 ``OperationLockError``，
  绝不降级为无锁执行。
"""

from __future__ import annotations

import fcntl
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from chatsift.config import operation_lock_path

# 忙碌时各入口统一使用的中文提示
BUSY_MESSAGE = "已有任务正在运行，请稍后再试"


class OperationLockError(RuntimeError):
    """操作锁文件打开 / 创建目录 / 加锁失败（系统错误，不是被占用）。"""


@contextmanager
def operation_lock(
    path: Path | None = None,
    *,
    blocking: bool = False,
) -> Iterator[bool]:
    """非阻塞独占公共操作锁，yield 是否拿到锁。

    拿不到锁时 yield ``False``；系统错误抛 ``OperationLockError``。
    退出上下文（含异常 / Ctrl-C）时释放锁，但保留锁文件。
    """
    lock_path = Path(path) if path is not None else operation_lock_path()
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OperationLockError(f"无法创建操作锁目录 {lock_path.parent}：{exc}") from exc

    try:
        handle = open(lock_path, "a+", encoding="utf-8")
    except OSError as exc:
        raise OperationLockError(f"无法打开操作锁 {lock_path}：{exc}") from exc

    locked = False
    try:
        flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        try:
            fcntl.flock(handle.fileno(), flags)
            locked = True
        except BlockingIOError:
            yield False
            return
        except OSError as exc:
            raise OperationLockError(f"无法锁定操作锁 {lock_path}：{exc}") from exc
        yield True
    finally:
        if locked:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()
