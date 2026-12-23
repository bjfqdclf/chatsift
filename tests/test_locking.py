"""公共跨进程操作锁：路径、互斥、释放、崩溃自动释放与系统错误。"""

import os
import subprocess
import sys
import time

import pytest

from chatsift import config, locking


def test_operation_lock_path_follows_xdg_and_creates_parent(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    expected = tmp_path / "xdg" / "chatsift" / "chatsift-operation.lock"
    assert config.operation_lock_path() == expected
    assert config.schedule_lock_path() == expected

    with locking.operation_lock() as acquired:
        assert acquired is True
        assert expected.is_file()
        assert expected.read_text(encoding="utf-8") == ""
    # 不删除锁文件；文件残留仍可再次获取
    assert expected.is_file()
    assert expected.read_text(encoding="utf-8") == ""


def test_operation_lock_path_defaults_to_dot_config(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert (
        config.operation_lock_path()
        == tmp_path / ".config" / "chatsift" / "chatsift-operation.lock"
    )


def test_operation_lock_mutual_exclusion_and_release(tmp_path):
    lock_path = tmp_path / "nested" / "op.lock"
    with locking.operation_lock(lock_path) as first:
        assert first is True
        with locking.operation_lock(lock_path) as second:
            assert second is False
    with locking.operation_lock(lock_path) as again:
        assert again is True


def test_operation_lock_releases_on_exception(tmp_path):
    lock_path = tmp_path / "op.lock"
    with pytest.raises(RuntimeError, match="boom"):
        with locking.operation_lock(lock_path) as acquired:
            assert acquired is True
            raise RuntimeError("boom")
    with locking.operation_lock(lock_path) as acquired:
        assert acquired is True
    assert lock_path.is_file()


def test_schedule_lock_wrapper_uses_public_lock(tmp_path, monkeypatch):
    from chatsift import schedule

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    with schedule.schedule_lock() as acquired:
        assert acquired is True
        assert config.operation_lock_path().exists()
        assert not (tmp_path / "config" / "chatsift" / "schedule-state.lock").exists()
        with schedule.schedule_lock(state_path=tmp_path / "state.json") as other:
            assert other is False


def test_operation_lock_system_errors_are_not_degraded(tmp_path, monkeypatch):
    # 锁路径被目录占用：打开失败 -> 可识别错误，不返回成功
    bad = tmp_path / "op.lock"
    bad.mkdir()
    with pytest.raises(locking.OperationLockError, match="无法打开操作锁"):
        with locking.operation_lock(bad):
            pass

    # flock 本身抛系统错误
    good = tmp_path / "good.lock"
    real_flock = locking.fcntl.flock

    def broken_flock(fd, flags):
        if flags & locking.fcntl.LOCK_EX:
            raise PermissionError("权限不足")
        return real_flock(fd, flags)

    monkeypatch.setattr(locking.fcntl, "flock", broken_flock)
    with pytest.raises(locking.OperationLockError, match="无法锁定操作锁"):
        with locking.operation_lock(good):
            pass

    # 父目录无法创建（路径中间是文件）
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(locking.OperationLockError, match="无法创建操作锁目录"):
        with locking.operation_lock(blocker / "op.lock"):
            pass


def test_operation_lock_released_after_sigkill(tmp_path):
    xdg = tmp_path / "xdg"
    env = os.environ.copy()
    env["XDG_CONFIG_HOME"] = str(xdg)
    script = (
        "import time\n"
        "from chatsift.locking import operation_lock\n"
        "with operation_lock() as ok:\n"
        "    print('locked' if ok else 'busy', flush=True)\n"
        "    time.sleep(60)\n"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        line = proc.stdout.readline().strip()
        assert line == "locked", proc.stderr.read()
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = str(xdg)
        try:
            with locking.operation_lock() as while_alive:
                assert while_alive is False
            proc.kill()  # SIGKILL
            proc.wait(timeout=5)
            deadline = time.monotonic() + 3
            while True:
                with locking.operation_lock() as after_kill:
                    if after_kill:
                        break
                if time.monotonic() > deadline:
                    raise AssertionError("SIGKILL 后锁未释放")
                time.sleep(0.05)
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
