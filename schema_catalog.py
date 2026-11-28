"""JSON schemas shared by compiler and tool handlers."""

import json
from pathlib import Path

SCHEMA_DIR = Path(__file__).resolve().parent / "schema"
SCHEMAS = {}


def read_schema(name):
    path = SCHEMA_DIR / ("%s.schema.json" % name)
    return json.loads(path.read_text(encoding="utf-8"))


def load_schemas():
    for name in ("pathspec", "domainmap", "gatereport", "termcard", "card"):
        SCHEMAS[name] = read_schema(name)


load_schemas()
