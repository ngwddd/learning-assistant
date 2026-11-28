"""Local artifact file operations used by registration and verification."""

from hashlib import sha256
from os import fstat
from local_inputs import open_checked


MAX_ARTIFACT_BYTES = 64 * 1024 * 1024


def media_kind(head):
    if (head.startswith((b"fLaC", b"ID3")) or head[:4] == b"RIFF" and head[8:12] == b"WAVE"
            or head.startswith(b"OggS") and head[28:32] == b"Opus"):
        return "audio"
    if (head.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a"))
            or head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
        return "image"
    return None


def fingerprint(stream):
    digest = sha256()
    size = 0
    before = fstat(stream.fileno())
    head = b""
    for chunk in iter(lambda: stream.read(1 << 20), b""):
        if not size:
            head = chunk[:32]
        size += len(chunk)
        if size > MAX_ARTIFACT_BYTES:
            raise OSError("产物文件不能超过 64 MiB")
        digest.update(chunk)
    after = fstat(stream.fileno())
    if before.st_size != size or after.st_size != size or before.st_mtime_ns != after.st_mtime_ns:
        raise OSError("读取期间产物发生改变")
    return digest.hexdigest(), size, media_kind(head)


def file_fingerprint(path):
    with open_checked(path) as source:
        return fingerprint(source)
