"""Prerequisite graph validation shared by maps and plans."""

from graphlib import CycleError, TopologicalSorter


def check_dependencies(nodes, edges):
    """检查前置边和节点依赖合并后的图，边方向为「前置到后续」。"""
    graph = {node["code"]: set(node.get("requires", [])) for node in nodes}
    missing = set()
    for source, target in edges:
        if target in graph:
            graph[target].add(source)
        else:
            missing.add(target)
        if source not in graph:
            missing.add(source)
    for prerequisites in graph.values():
        missing.update(prerequisites - graph.keys())
    if missing:
        raise LookupError("前置节点不存在：%s（E_EDGE）" % sorted(missing))
    try:
        return list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise LookupError("前置依赖成环：%s" % " → ".join(exc.args[1])) from exc
