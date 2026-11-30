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
        graph[module] = sorted(imports.intersection(modules))
    return graph


def reachable(graph, names):
    reached = set()
    pending = list(names)
    while pending:
        name = pending.pop()
        if name not in reached:
            reached.add(name)
            pending.extend(graph[name])
    return reached


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("ref", nargs="?", default="v0.0.5-alpha")
    parser.add_argument("--check-core", action="store_true")
    args = parser.parse_args()
    graph = production_graph(args.ref)
    reach = {name: reachable(graph, imports) for name, imports in graph.items()}
    cycles = {tuple(sorted(other for other in reach[name] if name in reach[other]))
              for name in graph if name in reach[name]}
    print(f"Modules: {len(graph)} | Direct edges: {sum(map(len, graph.values()))}")
    print("Cycles: " + ("; ".join(", ".join(group) for group in sorted(cycles)) or "none"))
    if args.check_core:
        core = {name for name in graph if name == "learning_core" or name.startswith("learning_core.")}
        if not core:
            parser.exit(1, "Missing shared Core modules\n")
        forbidden = {"mcp_tools", "server", "learning_web", "tools_registry", "learning_ai"}
        violations = [(module, target) for module in sorted(core) for target in sorted(reach[module])
                      if target.split(".")[0] in forbidden]
        for module in graph:
            if module.split(".")[0] in {"learning_contracts", "learning_services", "learning_ai"}:
                violations.extend((module, target) for target in sorted(reach[module])
                                  if target.split(".")[0] in {"server", "learning_web", "mcp_tools", "tools_registry"})
        if cycles or violations:
            parser.exit(1, "Circular imports or Core -> transport dependencies: %s\n" % (violations,))
    for name, imports in sorted(graph.items()):
        print(f"{name} -> {', '.join(imports) or '-'}")
