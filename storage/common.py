"""Shared timestamps and serialization for SQLite records."""

import json
import uuid
import learning_clock


def now() -> str:
    return learning_clock.current().isoformat(timespec="seconds")

def nid(prefix: str) -> str:
    return "%s_%s" % (prefix, uuid.uuid4().hex[:10])

def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)

def _load(value, default=None):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default
