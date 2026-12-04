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
        self.complexity = Counter()
        self.calls = defaultdict(list)
        self.sql_expressions = defaultdict(list)
        self.sql = Counter()
        self.bodies = defaultdict(list)

    def generic_visit(self, node):
        owner = ".".join(self.scope)
        if owner in self.functions:
            if isinstance(node, (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.match_case)):
                self.complexity[owner] += 1
            elif isinstance(node, ast.BoolOp):
                self.complexity[owner] += len(node.values) - 1
            elif isinstance(node, ast.comprehension):
                self.complexity[owner] += 1 + len(node.ifs)
        super().generic_visit(node)

    def visit_ClassDef(self, node):
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node):
        self.scope.append(node.name)
        name = ".".join(self.scope)
        self.functions[name] = node.lineno
        self.complexity[name] = 1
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


def collect(root=ROOT):
    names = subprocess.check_output(["git", "ls-files", "*.py"], cwd=root, text=True).splitlines()
    functions, calls, sql = {}, {}, {}
    sql_fingerprints, symbols, imports = {}, {}, {}
    duplicates = defaultdict(list)
    references = Counter()
    complexity = {}
    for name in names:
        path = Path(name)
        tree = ast.parse((root / path).read_text(encoding="utf8"))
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
        complexity.update(visitor.complexity)
        calls.update({owner: sorted(set(targets)) for owner, targets in visitor.calls.items()})
        for key, values in visitor.bodies.items():
            duplicates[key].extend(values)
        if path.parts[0] == "learning_core":
            sql.update(visitor.sql)
            for owner, expressions in visitor.sql_expressions.items():
                sql_fingerprints[owner] = hashlib.sha256(json.dumps(expressions).encode()).hexdigest()
    edges = {}
    modules = {owner: module for module, owners in symbols.items() for owner in owners}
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
            **coupling(functions, edges, calls, modules, complexity),
            "unreferenced_name_candidates": sorted(f for f in functions if not references[f.split(".")[-1]]),
            "identical_bodies": [group for group in duplicates.values() if len(group) > 1],
            "core_database_calls": sql}


def coupling(functions, edges, calls, modules, complexity):
    incoming = defaultdict(set)
    for source, targets in edges.items():
        for target in targets:
            incoming[target].add(source)
    rows, cycles = {}, set()
    for name in functions:
        targets = edges.get(name, [])
        callers = incoming[name]
        influence, remaining = set(), list(callers)
        while remaining:
            item = remaining.pop()
            if item not in influence:
                influence.add(item)
                remaining.extend(incoming[item] - influence)
        if name in influence:
            # Intersect forward and reverse reachability to capture the entire SCC.
            forward, queue = {name}, list(targets)
            while queue:
                item = queue.pop()
                if item not in forward:
                    forward.add(item)
                    queue.extend(edges.get(item, ()))
            cycles.add(tuple(sorted(forward & influence)))
        rows[name] = {"in": len(callers), "out": len(targets), "transitive_in": len(influence - {name}),
                      "cross_module": sum(modules[name] != modules[target] for target in targets),
                      "cross_layer": sum(modules[name].partition(".")[0] != modules[target].partition(".")[0]
                                         for target in targets),
                      "complexity": complexity[name]}
    return {"function_coupling": rows, "cycles": sorted(cycles),
            "call_resolution": {"unique_expressions": sum(map(len, calls.values())),
                                "resolved_internal_pairs": sum(map(len, edges.values()))},
            "complexity_review": {name: value for name, value in complexity.items() if value > 15}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    result = collect(args.root)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    counts = result["core_database_calls"]
    limits = json.loads((args.root / "docs/architecture/sql-exceptions.json").read_text(encoding="utf8"))
    increased = {key: value for key, value in counts.items() if value > limits.get(key, 0)}
    print(f"{len(result['function_lines'])} functions; {len(result['unreferenced_name_candidates'])} candidates; "
          f"{len(result['identical_bodies'])} duplicate groups; {sum(counts.values())} direct Core DB calls")
    reviewed = json.loads((args.root / "docs/architecture/sql-fingerprints.json").read_text(encoding="utf8"))
    changes = [name for name, digest in result["core_sql_fingerprints"].items() if reviewed.get(name) != digest]
    if changes:
        raise SystemExit(f"Review changed SQL expressions and their transaction tests: {changes}")
    if increased:
        raise SystemExit(f"Review new transaction-bound database calls: {increased}")
    cycle_notes = args.root / "docs/architecture/function-cycles.json"
    if cycle_notes.is_file():
        permitted = json.loads(cycle_notes.read_text(encoding="utf8"))
        unexpected = [cycle for cycle in result["cycles"] if len(cycle) != 1 or cycle[0] not in permitted]
        if unexpected:
            raise SystemExit(f"Review newly resolved function call cycles: {unexpected}")


if __name__ == "__main__":
    main()
