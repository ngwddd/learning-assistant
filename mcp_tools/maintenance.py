"""MCP adapter for maintenance operations."""

from learning_services import maintenance as service


def t_template_io(st, args):
    return service.template_io(st, args)


def t_backup_io(st, args):
    return service.backup_io(st, args)


def t_template_review(st, args):
    return service.template_review(st, args)
