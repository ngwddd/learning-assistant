"""Inventory trust boundaries and reject new unaudited SQLite entry points."""

import ast
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
CONNECTIONS = {
    "storage/security_gateway.py": 1,  # Scoped connection factory.
    "storage/backups.py": 4,          # Isolated candidates and schema validation.
    "storage/schema.py": 1,           # Read-only import of the retired ledger.
    "learning_web/backup.py": 3,      # Archive snapshots and isolated validation.
}
WATCH = frozenset({"eval", "exec", "compile", "loads", "Popen", "run", "urlopen", "build_opener",
                   "load_extension", "enable_load_extension", "execute", "executemany", "executescript"})


def inventory():
    files = subprocess.check_output(["git", "ls-files", "*.py"], cwd=ROOT, text=True).splitlines()
    report = {}
    failed = []
    for name in files:
        if name.startswith(("tests/", "scripts/", "test_", "demo_")):
            continue
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
        modules, direct = {"sqlite3"}, set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.update(alias.asname or alias.name for alias in node.names if alias.name == "sqlite3")
            if isinstance(node, ast.ImportFrom) and node.module == "sqlite3":
                direct.update(alias.asname or alias.name for alias in node.names if alias.name in ("connect", "*"))
        connects, review = [], []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            parts = ast.unparse(node.func).split(".")
            if ((len(parts) == 1 and parts[0] in direct)
                    or len(parts) == 2 and parts[0] in modules and parts[1] == "connect"):
                connects.append(node.lineno)
            if parts[-1] in WATCH:
                review.append({"operation": ".".join(parts), "line": node.lineno})
        if "*" in direct or len(connects) > CONNECTIONS.get(name, 0):
            failed.append(name)
        if connects or review:
            report[name] = {"direct_sqlite": sorted(connects), "review": sorted(review, key=lambda row: row["line"])}
    return report, failed


if __name__ == "__main__":
    report, failed = inventory()
    Path(sys.argv[1]).write_text(json.dumps(report, indent=2), encoding="utf-8")
    if failed:
        raise SystemExit("Review new SQLite paths: " + ", ".join(failed))
