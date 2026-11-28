"""File access within project and explicitly configured local input roots."""

from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISLNK, S_ISREG
import os
from os import scandir

from errors import ToolError


MAX_SCAN_ENTRIES = 5000


def _local_path(value):
    value = str(value)
    if value.startswith(("\\\\", "//")):
        raise ToolError("E_SCHEMA", "只支持本地资料目录中的普通文件")
    path = Path(value).expanduser()
    if path.drive.startswith("\\\\") or ":" in path.name:
        raise ToolError("E_SCHEMA", "只支持本地资料目录中的普通文件")
    return path


def _linked(info):
    return S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)


def input_path(value, roots, excluded=()):
    raw = _local_path(value)
    absolute = raw.absolute()
    candidates = [root for root in roots if absolute.is_relative_to(root)]
    if not candidates or ".." in absolute.parts:
        raise ToolError("E_SCHEMA", "此路径不在项目或已授权的本地资料目录中")
    root = max(candidates, key=lambda item: len(item.parts))
    resolved = roots[root]
    for part in absolute.relative_to(root).parts:
        resolved = resolved / part
        if should_skip(resolved, excluded):
            raise ToolError("E_SCHEMA", "此路径是项目内部文件，不能作为资料读取")
        if _linked(resolved.lstat()):
            raise ToolError("E_SCHEMA", "资料路径不能经过链接或目录联接")
    return resolved


def should_skip(path, excluded):
    return path.name.startswith(".") or any(path.is_relative_to(item) for item in excluded)


def scan_inputs(root, excluded, limit):
    """Yield one counted entry at a time, including skipped entries and directories."""
    pending = [root]
    seen = 0
    while pending and seen < limit:
        directory = pending.pop()
        try:
            with scandir(directory) as entries:
                for entry in entries:
                    seen += 1
                    path = Path(entry.path)
                    result = None
                    if not should_skip(path, excluded):
                        try:
                            info = entry.stat(follow_symlinks=False)
                        except OSError:
                            info = None
                        if info is not None and not _linked(info):
                            if S_ISDIR(info.st_mode):
                                pending.append(path)
                            elif S_ISREG(info.st_mode):
                                result = (path, info.st_size)
                    yield result
                    if seen >= limit:
                        break
        except OSError:
            continue


def open_checked(path):
    """Verify the opened handle before exposing bytes to callers."""
    path = Path(path)
    if os.name != "nt":
        flags = os.O_RDONLY | os.O_NOFOLLOW
        directory = os.open(path.anchor, flags | os.O_DIRECTORY)
        try:
            for part in path.parts[1:-1]:
                child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
                os.close(directory)
                directory = child
            fd = os.open(path.name, flags | os.O_NONBLOCK, dir_fd=directory)
        finally:
            os.close(directory)
        stream = os.fdopen(fd, "rb")
    else:
        stream = path.open("rb")
    try:
        if not S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("只支持普通文件")
        if os.name == "nt" and _windows_handle_path(stream) != os.path.normcase(str(path)):
            raise OSError("资料打开时路径已变化")
        return stream
    except BaseException:
        stream.close()
        raise


def _windows_handle_path(stream):
    from ctypes import WinDLL, create_unicode_buffer, wintypes
    from msvcrt import get_osfhandle

    get_path = WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    get_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    get_path.restype = wintypes.DWORD
    buffer = create_unicode_buffer(32768)
    size = get_path(get_osfhandle(stream.fileno()), buffer, len(buffer), 0)
    if not 0 < size < len(buffer):
        raise OSError("无法核对资料的实际路径")
    result = buffer.value
    # The Win32 API returns an extended DOS path. The requested local path uses DOS form.
    prefix = chr(92) * 2 + "?" + chr(92)
    return os.path.normcase(result.removeprefix(prefix))
