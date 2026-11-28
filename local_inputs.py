"""File access within project and explicitly configured local input roots."""

from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISLNK, S_ISREG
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
    resolved = root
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
