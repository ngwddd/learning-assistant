"""Shared timestamps and serialization for SQLite records."""

from contextlib import contextmanager
from hashlib import sha256
import json
import uuid
import learning_clock


def now() -> str:
    return learning_clock.current().isoformat(timespec="seconds")

def nid(prefix: str) -> str:
    return "%s_%s" % (prefix, uuid.uuid4().hex[:10])

def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)

def content_digest(value):
    return sha256(_json(value).encode()).hexdigest()


def _load(value, default=None):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


@contextmanager
def transaction(connection, *, immediate=False):
    """Join an outer write transaction without committing the caller's work."""
    if connection.in_transaction:
        connection.execute("SAVEPOINT store_write")
        try:
            yield
        except BaseException:
            connection.execute("ROLLBACK TO store_write")
            raise
        finally:
            connection.execute("RELEASE store_write")
    else:
        with connection:
            if immediate:
                connection.execute("BEGIN IMMEDIATE")
            yield
