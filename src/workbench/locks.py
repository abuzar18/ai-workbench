"""Cross-process file locks the operating system releases automatically if a process dies.

Why not 'pid files': two processes can both decide a stale lock is dead, both delete it and both create their own, so two
tasks run where one was allowed (or two tasks drive the mouse at once). An OS lock cannot be taken twice and needs no cleanup."""
from __future__ import annotations
import os
import time
from contextlib import contextmanager
from pathlib import Path

_held: dict[str, int] = {}          # lock path -> open fd, per process


def _os_lock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, 0)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def try_lock(path: Path, reentrant: bool = False) -> bool:
    key = str(path)
    if key in _held:
        return reentrant
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        _os_lock(fd)
    except OSError:
        os.close(fd)
        return False
    _held[key] = fd
    return True


def unlock(path: Path) -> None:
    fd = _held.pop(str(path), None)
    if fd is not None:
        try:
            os.close(fd)                      # closing the descriptor drops the lock
        except OSError:
            pass


def holds(path: Path) -> bool:
    return str(path) in _held


@contextmanager
def file_lock(path: Path, timeout: float = 5.0, poll: float = 0.02):
    """Short critical section (e.g. read-modify-write of one JSON file). Proceeds without the lock after `timeout`
    rather than hanging a task forever on a stuck holder."""
    end, got = time.time() + timeout, False
    while True:
        if try_lock(path):
            got = True
            break
        if time.time() >= end:
            break
        time.sleep(poll)
    try:
        yield got
    finally:
        if got:
            unlock(path)
