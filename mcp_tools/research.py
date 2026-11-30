"""MCP adapter for research operations."""

from learning_services import research as service


def t_evidence_read(st, args):
    return service.evidence_read(st, args)


def t_source_dig(st, args):
    return service.source_dig(st, args)


def t_research_log(st, args):
    return service.research_log(st, args)


def t_research_list(st, args):
    return service.research_list(st, args)


def t_goal_feasibility(st, args):
    return service.goal_feasibility(st, args)
