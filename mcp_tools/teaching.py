"""MCP adapter for teaching operations."""

from learning_services import teaching as service


def t_lesson_upsert(st, args):
    return service.lesson_upsert(st, args)


def t_lesson_get(st, args):
    return service.get_lesson(st, args)
