"""Compatibility names registered by the MCP adapter."""

from learning_services.planning import (
    map_upsert as t_map_upsert,
    map_get as t_map_get,
    gate_record as t_gate_record,
    path_compile as t_path_compile,
    get_learning_state as t_learning_state,
    preview_legacy_upgrade as t_plan_upgrade_preview,
    publish_plan as t_plan_launch,
)
