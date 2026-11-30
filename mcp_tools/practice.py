"""Compatibility names registered by the MCP adapter."""

from learning_services.practice import (
    add_task as t_task_add,
    task_next as t_task_next,
    next_hint as t_hint_next,
    explain as t_explain,
    week_report as t_week_report,
    pause_session as t_pause_session,
    resume_session as t_resume_session,
    task_drop as t_task_drop,
    log_attempt as t_attempt_log,
    record_feedback as t_judge_answer,
    start_day as t_day_start,
    submit_attempt as t_finish,
    _public_task,
)
