"""MCP adapter for practice operations."""

from learning_services import practice as service
from learning_services.practice import _public_task


def t_task_add(st, args):
    return service.add_task(st, args)


def t_task_next(st, args):
    return service.task_next(st, args)


def t_hint_next(st, args):
    return service.next_hint(st, args)


def t_explain(st, args):
    return service.explain(st, args)


def t_week_report(st, args):
    return service.week_report(st, args)


def t_pause_session(st, args):
    return service.pause_session(st, args)


def t_resume_session(st, args):
    return service.resume_session(st, args)


def t_task_drop(st, args):
    return service.task_drop(st, args)


def t_attempt_log(st, args):
    return service.log_attempt(st, args)


def t_judge_answer(st, args):
    return service.record_feedback(st, args)


def t_day_start(st, args):
    return service.start_day(st, args)


def t_finish(st, args):
    return service.submit_attempt(st, args)
