"""MCP adapter for planning operations."""

from learning_services import planning as service


def t_map_upsert(st, args):
    return service.map_upsert(st, args)


def t_map_get(st, args):
    return service.map_get(st, args)


def t_gate_record(st, args):
    return service.gate_record(st, args)


def t_path_compile(st, args):
    return service.path_compile(st, args)


def t_learning_state(st, args):
    return service.get_learning_state(st, args)


def t_plan_upgrade_preview(st, args):
    return service.preview_legacy_upgrade(st, args)


def t_plan_launch(st, args):
    return service.publish_plan(st, args)
