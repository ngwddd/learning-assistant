"""Print direct production imports for the Phase 0 baseline."""

import ast
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {"e2e_mcp", "run_goal", "selftest", "verify_mvp"}


def production_graph(ref):
    paths = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", ref], cwd=ROOT, text=True)
    modules = {}
    for name in paths.splitlines():
        if not name.endswith(".py") or name.startswith(("tests/", "scripts/", "test_", "demo_")):
            continue
        parts = name[:-3].split("/")
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        if module not in EXCLUDED:
            modules[module] = name
    graph = {}
    for module, path in modules.items():
        source = subprocess.check_output(["git", "show", f"{ref}:{path}"], cwd=ROOT, encoding="utf-8")
        imports = set()
        for node in ast.walk(ast.parse(source, filename=path)):
            if isinstance(node, ast.Import):
                imports.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                package = module.split(".") if path.endswith("/__init__.py") else module.split(".")[:-1]
                prefix = package[:len(package) + 1 - node.level] if node.level else []
                base = ".".join(prefix + ([node.module] if node.module else []))
                imports.add(base)
                imports.update(f"{base}.{alias.name}" for alias in node.names)
        graph[module] = sorted(imports.intersection(set(modules) | {"sqlite3"}))
    return graph


def reachable(graph, names):
    reached = set()
    pending = list(names)
    while pending:
        name = pending.pop()
        if name not in reached:
            reached.add(name)
            pending.extend(graph.get(name, ()))
    return reached


# SQLite boundaries retained for single-transaction operations (ADR 0002/0003).
STORAGE_EDGES = {
    # Date-window reads and the single workspace-local override share the agenda transaction.
    "learning_core.agenda": {"storage", "storage.agenda", "storage.memory"},
    # Cycle corrections must append audit records in the same transaction as their replacement slots.
    "learning_core.cycles": {"storage.agenda"},
    "learning_core.domain": {"storage.common", "storage.history"},
    "learning_core.knowledge": {"storage", "storage.common", "storage.knowledge"},
    "learning_core.lessons": {"storage.common"},
    "learning_core.method_execution": {"storage.common"},
    "learning_core.replanning": {"storage.common", "storage.history"},
    "learning_core.retention": {"storage.common", "storage.memory"},
    "learning_core.teaching": {"storage.common"},
    "term_reviews": {"storage.common"},
}


def layer_violations(graph):
    transports = {"learning_web", "mcp_tools", "server", "tools_registry"}
    forbidden = {
        "learning_contracts": transports | {"learning_core", "learning_services", "learning_ai", "store", "storage", "sqlite3"},
        "learning_core": transports | {"learning_ai", "learning_services"},
        "learning_ai": transports | {"learning_services"},
        "learning_services": transports,
        "storage": transports,
        "store": transports,
        "learning_web": {"mcp_tools", "tools_registry", "server"},
        "mcp_tools": {"learning_web", "server"},
    }
    violations = []
    for module, dependencies in graph.items():
        banned = forbidden.get(module.split(".")[0], set())
        for target in reachable(graph, dependencies):
            if target.split(".")[0] in banned:
                violations.append((module, target))
    core = [module for module in graph if module.split(".")[0] == "learning_core"]
    for module in reachable(graph, core):
        if module.split(".")[0] in {"store", "storage", "sqlite3"}:
            continue
        for target in graph[module]:
            if target.split(".")[0] in {"store", "storage", "sqlite3"} and target not in STORAGE_EDGES.get(module, ()):
                violations.append((module, target))
    return sorted(set(violations))


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("ref", nargs="?", default="v0.0.5-alpha")
    parser.add_argument("--check-core", action="store_true")
    args = parser.parse_args()
    graph = production_graph(args.ref)
    reach = {name: reachable(graph, imports) for name, imports in graph.items()}
    cycles = {tuple(sorted(other for other in reach[name] if name in reach.get(other, ())))
              for name in graph if name in reach[name]}
    print(f"Modules: {len(graph)} | Direct edges: {sum(map(len, graph.values()))}")
    print("Cycles: " + ("; ".join(", ".join(group) for group in sorted(cycles)) or "none"))
    if args.check_core:
        core = {name for name in graph if name == "learning_core" or name.startswith("learning_core.")}
        if not core:
            parser.exit(1, "Missing shared Core modules\n")
        violations = layer_violations(graph)
        if cycles or violations:
            parser.exit(1, "Circular imports or Core -> transport dependencies: %s\n" % (violations,))
    for name, imports in sorted(graph.items()):
        print(f"{name} -> {', '.join(imports) or '-'}")
