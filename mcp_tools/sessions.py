"""Compatibility names registered by the MCP adapter."""

from learning_services.sessions import (
    term_upsert as t_term_upsert,
    note_upsert as t_note_upsert,
    note_get as t_note_get,
    brief_check as t_brief_check,
    open_goal as t_session_open,
    confirm_goal as t_goal_confirm,
)
