"""Serialize SQLite operations for MCP processes sharing the same workspace."""

from contextlib import contextmanager
import os
from time import monotonic, sleep

from errors import ToolError

if os.name == "nt":
    from msvcrt import LK_NBLCK, LK_UNLCK, locking

    def _acquire(stream):
        stream.seek(0)
        locking(stream.fileno(), LK_NBLCK, 1)

    def _release(stream):
        stream.seek(0)
        locking(stream.fileno(), LK_UNLCK, 1)
else:
    from fcntl import LOCK_EX, LOCK_NB, LOCK_UN, flock

    def _acquire(stream):
        flock(stream.fileno(), LOCK_EX | LOCK_NB)

    def _release(stream):
        flock(stream.fileno(), LOCK_UN)


@contextmanager
def workspace_lock(path):
    with path.open("a+b") as stream:
        deadline = monotonic() + 5
        while True:
            try:
                _acquire(stream)
                break
            except OSError as exc:
                if monotonic() >= deadline:
                    raise ToolError("E_CONFLICT", "另一个学习助手进程正在使用数据，请稍后重试") from exc
                sleep(0.05)
        try:
            yield
        finally:
            _release(stream)
