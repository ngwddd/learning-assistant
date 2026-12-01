"""Local learning clock, replaceable in deterministic workflow tests."""

from datetime import datetime


def parse_iso(value):
    """Read ISO-8601 timestamps with the UTC suffix supported by all target runtimes."""
    if not isinstance(value, str):
        raise TypeError("Timestamp must be a string")
    return datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)


def current():
    return datetime.now()
