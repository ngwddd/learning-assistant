"""Serialize SQLite operations for MCP processes sharing the same workspace."""

from contextlib import contextmanager
import os
from hashlib import sha256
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
def workspace_lock(path, *, timeout=5, model=False):
    with path.open("a+b") as stream:
        deadline = monotonic() + timeout
        while True:
            try:
                _acquire(stream)
                break
            except OSError as exc:
                if monotonic() >= deadline:
                    if model:
                        raise ToolError("E_MODEL_BUSY", "本工作区正在处理模型请求，请稍后用同一请求重试") from exc
                    raise ToolError("E_CONFLICT", "另一个学习助手进程正在使用数据，请稍后重试") from exc
                sleep(0.05)
        try:
            yield
        finally:
            _release(stream)


@contextmanager
def workspace_lifecycle(workspace, *, maintenance=False):
    signature = sha256(os.fsencode(os.path.normcase(str(workspace)))).hexdigest()[:32]
    lock = workspace.parent / (".study-lifecycle-" + signature)
    if lock.resolve() != lock:
        raise ToolError("E_STORAGE", "工作区维护锁无效")
    with workspace_lock(lock, timeout=10):
        tombstone = lock.with_suffix(".erased")
        if not maintenance and (tombstone.exists() or tombstone.is_symlink()):
            raise ToolError("E_STORAGE", "此工作区已停止使用")
        yield tombstone
