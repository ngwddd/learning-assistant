"""Study rhythm suggestions. Only learner-supplied limits constrain a sitting."""

from datetime import date
from math import ceil

import learning_clock
from learning_policy import daily_cap


def session_minutes(weekly_hours, sessions_per_week):
    return max(1, ceil(weekly_hours * 60 / sessions_per_week)) if weekly_hours else 30


def planned_minutes(bands):
    """Band hours already include first assessment and retest when scheduled."""
    return round(sum(band["hours"] for band in bands) * 60)


def course_timing(goal, draft, planned_minutes, first_work):
    weekly = goal["hours_week"]
    daily = daily_cap(goal["constraints"])
    requested_weeks = draft.get("weeks")
    frequency = draft.get("sessions_per_week", 3)
    preferred = draft.get("session_minutes", session_minutes(weekly, frequency))
    first_minutes = draft.get("first_session_minutes", max(preferred, first_work))
    # With no stated week budget, duration is an estimate from the suggested rhythm.
    # A stated daily cap limits a scheduled sitting, but does not redefine weekly hours.
    sitting_size = min(preferred, daily) if daily else preferred
    pace = sitting_size * frequency
    if weekly:
        pace = min(pace, weekly * 60)
    if daily:
        pace = min(pace, daily * 7)
    minimum_weeks = max(0.5, ceil(planned_minutes * 2 / pace) / 2)
    weeks = max(requested_weeks or minimum_weeks, minimum_weeks)
    available = round(weekly * 60 * weeks, 2) if weekly else None
    warnings = []
    if requested_weeks and weeks > requested_weeks:
        warnings.append("按目前内容和每周安排约需 %g 周。可以先按此顺序学，或调整范围和节奏。" % weeks)
    if daily and weekly and daily * 7 < weekly * 60:
        warnings.append("每天最多 %d 分钟时，完成这些内容至少需要 %d 个学习日。"
                        % (daily, ceil(planned_minutes / daily)))
    if daily and first_work > daily:
        warnings.append("首课和练习合计约 %d 分钟，可分次完成。" % first_work)

    deadline = goal.get("deadline") or ""
    try:
        end_date = date.fromisoformat(deadline)
    except ValueError:
        end_date = None
    if end_date:
        days = (end_date - learning_clock.current().date()).days + 1
        if weeks * 7 > days or (daily and planned_minutes > max(days, 0) * daily):
            warnings.append("按当前节奏可能赶不上目标日期。先开始核心内容，或调整范围和日期。")
    return {"weeks": weeks, "hours_week": weekly, "sessions_per_week": frequency,
            "session_minutes": preferred, "estimated_sitting_minutes": sitting_size,
            "first_session_minutes": first_minutes,
            "session_minutes_explicit": "session_minutes" in draft,
            "first_session_minutes_explicit": "first_session_minutes" in draft,
            "first_work_minutes": first_work, "planned_minutes": planned_minutes,
            "available_minutes": available, "unallocated_minutes": round(available - planned_minutes, 2)
            if available is not None else None,
            "estimated_sessions": ceil(planned_minutes / sitting_size), "warnings": warnings}
