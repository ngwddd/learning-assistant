"""MCP adapter for sessions operations."""

from learning_services import sessions as service


def t_term_upsert(st, args):
    return service.term_upsert(st, args)


def t_note_upsert(st, args):
    return service.note_upsert(st, args)


def t_note_get(st, args):
    return service.note_get(st, args)


def t_brief_check(st, args):
    return service.brief_check(st, args)


def t_session_open(st, args):
    return service.open_goal(st, args)


def t_goal_confirm(st, args):
    return service.confirm_goal(st, args)
