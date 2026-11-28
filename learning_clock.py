"""Local learning clock, replaceable in deterministic workflow tests."""

from datetime import datetime


def current():
    return datetime.now()
