"""Runtime sitting limits and scheduling alternatives."""

from datetime import timedelta
from math import ceil

import learning_clock
from learning_policy import daily_cap
from study_schedule import session_minutes


def first_study_day(store, sid):
    activity_days = (store.first_attempt_day(sid), store.first_lesson_day(sid))
    return min((day for day in activity_days if day), default=None)

def daily_budget(store, sid, spec, requested, extension_minutes):
    goal = store.goal_get(sid) or {}
    schedule = spec.get("schedule") or {}
    weekly = goal["hours_week"] if goal else schedule.get("hours_week", 0)
    daily = daily_cap(goal.get("constraints", {}))
    launch = spec.get("launch") or {}
    first_minutes = launch.get("first_session_minutes", 0)
    frequency = schedule.get("sessions_per_week") or 3
    saved_weekly = schedule.get("hours_week", 0)
    saved_minutes = schedule.get("session_minutes")
    explicit_sitting = (launch.get("time_plan") or {}).get(
        "session_minutes_explicit", bool(saved_minutes and saved_minutes != session_minutes(saved_weekly, frequency)))
    preferred = saved_minutes if explicit_sitting and saved_minutes else session_minutes(weekly, frequency)
    if saved_weekly != weekly and not (launch.get("time_plan") or {}).get(
            "first_session_minutes_explicit", first_minutes != max(saved_minutes or preferred,
                                                                    (launch.get("time_plan") or {}).get("first_work_minutes", 0))):
        first_minutes = max(preferred, (launch.get("time_plan") or {}).get("first_work_minutes", 0))
    today = learning_clock.current().date()
    day = today.isoformat()
    first_day = first_study_day(store, sid) if launch else None
    first_sitting = bool(first_minutes and first_day is None)
    extension = store.study_extension(sid, day, extension_minutes)
    asked = (requested if requested is not None else first_minutes if first_sitting else preferred) + extension
    wanted = asked
    budget_warnings = []
    available_week = None
    if weekly:
        monday = today - timedelta(days=today.weekday())
        following = monday + timedelta(days=7)
        spent = store.elapsed_between(sid, monday.isoformat(), following.isoformat())
        available_week = max(0, int((weekly * 3600 - spent) // 60))
        wanted = min(wanted, available_week)
        if requested is not None and asked > available_week:
            budget_warnings.append("本次计划 %d 分钟，本周仅余 %d 分钟。" % (asked, available_week))
    available_today = None
    daily_limit = daily + extension if daily else None
    if daily_limit is not None:
        available_today = max(0, (daily_limit * 60 - store.elapsed_on(sid, day)) // 60)
        if available_week is not None:
            available_today = min(available_today, available_week)
        if requested is not None and wanted > available_today:
            budget_warnings.append("今天的可用时间只剩 %d 分钟。" % available_today)
        wanted = min(wanted, available_today)
    source = ("explicit" if requested is not None else "daily_limit" if daily else
              "weekly_sessions" if weekly else "self_paced")
    return {
        "minutes": wanted, "remaining_daily_minutes": available_today,
        "remaining_weekly_minutes": available_week, "weekly_limit_minutes": int(weekly * 60) if weekly else None,
        "daily_limit_minutes": daily_limit,
        "budget_source": source, "session_minutes": preferred, "sessions_per_week": frequency,
        "first_session_minutes": first_minutes, "budget_warnings": budget_warnings,
        "first_study_day": first_day, "first_session_pending": first_sitting,
        "default_daily_limit_minutes": daily, "one_time_extension_active": extension > 0,
        "extension_minutes": extension,
    }

def time_options(budget, result, lessons, unread, teaching):
    options = []
    if lessons and not result["tasks"] and result["min_required_minutes"]:
        exercise_minutes = [result["exercise_minutes"][item["node_code"]] for item in lessons
                            if item["node_code"] in result["exercise_minutes"]]
        label = "先完成讲解，下次继续做题"
        if exercise_minutes:
            label += "，仅练习约 %d 分钟" % ceil(min(exercise_minutes))
        options.append({"action": "lesson_first", "label": label})
    needed = result["min_required_minutes"]
    if not result["tasks"] and not lessons and unread:
        needed = min(teaching[code]["minutes"] for code in unread)
    if needed and needed > budget["minutes"] and not result["tasks"]:
        minutes = ceil(needed)
        weekly = budget["remaining_weekly_minutes"]
        weekly_limit = budget["weekly_limit_minutes"]
        if weekly_limit is not None and minutes > weekly_limit:
            options.append({"action": "split_content", "label": "请教练把内容分成几次学习"})
            return options
        options.append({"action": "reschedule", "label": "下次留出约 %d 分钟" % minutes,
                        "minutes": minutes})
        if weekly is None or minutes <= weekly:
            additional = max(0, minutes - (budget["remaining_daily_minutes"]
                                          if budget["remaining_daily_minutes"] is not None else minutes))
            total_extension = budget["extension_minutes"] + additional
            options.append({"action": "study_longer_today", "label": "今天留出 %d 分钟" % minutes,
                            "tool": "day_start", "minutes": max(1, minutes - total_extension),
                            "extension_minutes": total_extension})
    return options
