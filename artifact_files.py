"""Local artifact file operations used by registration and verification."""

from hashlib import sha256
from pathlib import Path


MAX_ARTIFACT_BYTES = 64 * 1024 * 1024


def media_kind(path):
    with Path(path).open("rb") as source:
        head = source.read(32)
    if (head.startswith((b"fLaC", b"ID3")) or head[:4] == b"RIFF" and head[8:12] == b"WAVE"
            or head.startswith(b"OggS") and head[28:32] == b"Opus"):
        return "audio"
    if (head.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a"))
            or head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
        return "image"
    return None


def file_sha256(path):
    digest = sha256()
    size = 0
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            size += len(chunk)
            if size > MAX_ARTIFACT_BYTES:
                raise OSError("产物文件不能超过 64 MiB")
            digest.update(chunk)
    return digest.hexdigest()
