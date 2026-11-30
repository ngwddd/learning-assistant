"""Emit reviewable function, duplicate and SQLite dependency inventories as JSON."""
import argparse
import ast
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import subprocess

from baseline_imports import EXCLUDED, ROOT


class Inventory(ast.NodeVisitor):
    def __init__(self, module):
        self.scope = [module]
        self.functions = {}
        self.calls = defaultdict(list)
        self.sql_expressions = defaultdict(list)
        self.sql = Counter()
        self.bodies = defaultdict(list)

    def visit_ClassDef(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node):
        self.scope.append(node.name)
        name = ".".join(self.scope)
        self.functions[name] = node.lineno
        body = list(node.body)
        if ast.get_docstring(node) is not None:
            body = body[1:]
        tree = ast.Module(body=body, type_ignores=[])
        if sum(1 for _ in ast.walk(tree)) >= 12:
            key = hashlib.sha256(ast.dump(tree).encode()).hexdigest()
            self.bodies[key].append(name)
        self.generic_visit(node)
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        target = ast.unparse(node.func)
        self.calls[".".join(self.scope)].append(target)
        if isinstance(node.func, ast.Attribute) and node.func.attr in {"execute", "executemany", "executescript"}:
            owner = ".".join(self.scope)
            self.sql[owner] += 1
            if node.args:
                self.sql_expressions[owner].append(ast.dump(node.args[0]))
        self.generic_visit(node)


def collect():
    names = subprocess.check_output(["git", "ls-files", "*.py"], cwd=ROOT, text=True).splitlines()
    functions, calls, sql = {}, {}, {}
    sql_fingerprints, symbols, imports = {}, {}, {}
    duplicates = defaultdict(list)
    references = Counter()
    for name in names:
        path = Path(name)
        tree = ast.parse((ROOT / path).read_text(encoding="utf8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                references[node.id] += 1
            elif isinstance(node, ast.Attribute):
                references[node.attr] += 1
            elif isinstance(node, ast.alias):
                references[node.name.split(".")[-1]] += 1
        if path.parts[0] in {"tests", "scripts"} or path.stem in EXCLUDED or path.name.startswith(("test_", "demo_")):
            continue
        visitor = Inventory(".".join(path.with_suffix("").parts))
        visitor.visit(tree)
        module = visitor.scope[0]
        symbols[module] = list(visitor.functions)
        aliases = {}
        for statement in tree.body:
            if isinstance(statement, ast.ImportFrom):
                package = module.split(".")[:-statement.level] if statement.level else []
                prefix = ".".join(package + ([statement.module] if statement.module else []))
                for alias in statement.names:
                    aliases[alias.asname or alias.name] = ".".join(filter(None, (prefix, alias.name)))
            elif isinstance(statement, ast.Import):
                for alias in statement.names:
                    base = alias.name.split(".")[0]
                    aliases[alias.asname or base] = alias.name if alias.asname else base
        imports[module] = aliases
        functions.update(visitor.functions)
        calls.update({owner: sorted(set(targets)) for owner, targets in visitor.calls.items()})
        for key, values in visitor.bodies.items():
            duplicates[key].extend(values)
        if path.parts[0] == "learning_core":
            sql.update(visitor.sql)
            for owner, expressions in visitor.sql_expressions.items():
                sql_fingerprints[owner] = hashlib.sha256(json.dumps(expressions).encode()).hexdigest()
    edges = {}
    for module, names in symbols.items():
        for owner in names:
            targets = set()
            for expr in calls.get(owner, ()):
                base, _, attr = expr.partition(".")
                if base in ("self", "cls") and attr:
                    qualified = owner.rpartition(".")[0] + "." + attr
                elif base in imports[module]:
                    qualified = imports[module][base] + ("." + attr if attr else "")
                else:
                    qualified = module + "." + expr
                if qualified in functions:
                    targets.add(qualified)
            if targets:
                edges[owner] = sorted(targets)
    return {"resolved_call_candidates": edges, "core_sql_fingerprints": sql_fingerprints, "function_lines": functions, "call_expressions": calls,
            "unreferenced_name_candidates": sorted(f for f in functions if not references[f.split(".")[-1]]),
            "identical_bodies": [group for group in duplicates.values() if len(group) > 1],
            "core_database_calls": sql}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = collect()
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    counts = result["core_database_calls"]
    limits = json.loads((ROOT / "docs/architecture/sql-exceptions.json").read_text(encoding="utf8"))
    increased = {key: value for key, value in counts.items() if value > limits.get(key, 0)}
    print(f"{len(result['function_lines'])} functions; {len(result['unreferenced_name_candidates'])} candidates; "
          f"{len(result['identical_bodies'])} duplicate groups; {sum(counts.values())} direct Core DB calls")
    reviewed = json.loads((ROOT / "docs/architecture/sql-fingerprints.json").read_text(encoding="utf8"))
    changes = [name for name, digest in result["core_sql_fingerprints"].items() if reviewed.get(name) != digest]
    if changes:
        raise SystemExit(f"Review changed SQL expressions and their transaction tests: {changes}")
    if increased:
        raise SystemExit(f"Review new transaction-bound database calls: {increased}")


if __name__ == "__main__":
    main()
