"""Consolidated view of due tasks. Source workflows own their completion state."""

from datetime import datetime, time, timedelta, timezone
from json import loads
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from learning_core.coach import Coach
from errors import ToolError
from storage import agenda as records, memory
from . import cycles, retention


def preferences(db):
    row = db.execute("SELECT minutes,new_cards FROM study_preferences WHERE id=1").fetchone()
    return dict(row) if row else {"minutes": 30, "new_cards": 20}


def update(db, args):
    if args.get("today_only"):
        local, begin, end = day_window(retention.now(), args.get("timezone_offset", 0), args.get("timezone"))
        override = {key: args[key] for key in ("minutes", "new_cards")}
        records.save_daily_budget(db, retention.stamp(begin), retention.stamp(end), override, local.date().isoformat())
        return override
    db.execute("INSERT INTO study_preferences VALUES (1,?,?) ON CONFLICT(id) DO UPDATE "
               "SET minutes=excluded.minutes,new_cards=excluded.new_cards", (args["minutes"], args["new_cards"]))
    return preferences(db)


def _course_tasks(store, cutoff, day):
    db = store.main
    tasks = {}
    for row in db.execute("SELECT r.*,s.raw_goal,s.paused_until,p.spec FROM review r JOIN session s ON s.id=r.session_id "
                          "JOIN path p ON p.session_id=s.id AND p.status='active'"):
        if not any(item["code"] == row["node_code"] for item in loads(row["spec"]).get("nodes", [])):
            continue
        if row["paused_until"] and row["paused_until"] > day:
            continue
        try:
            due_at = retention.parse_time(row["due_at"])
        except ToolError:
            due_at = datetime.fromisoformat(row["due_at"]).astimezone(retention.now().tzinfo)
        if due_at <= cutoff:
            key = (row["session_id"], row["node_code"])
            tasks[key] = {"id": f"course:{key[0]}:{key[1]}", "kind": "course",
                          "session_id": key[0], "node_code": key[1], "title": row["raw_goal"],
                          "minutes": 5, "due_at": retention.stamp(due_at)}
    coach = Coach(store)
    for row in db.execute("SELECT DISTINCT p.session_id,s.raw_goal FROM path p JOIN session s ON s.id=p.session_id "
                          "JOIN eval e ON e.session_id=s.id AND e.kind='method_review' WHERE p.status='active'"):
        sid = row["session_id"]
        if store.is_paused(sid):
            continue
        path = store.path_active(sid)
        for code, practice in coach.professional_retests(sid, path["spec"]).items():
            when = datetime.fromisoformat(practice["available_at"]).astimezone(cutoff.tzinfo)
            key = (sid, code)
            tasks.pop(key, None)
            if practice["available"]:
                kind = "专业延迟复测" if practice["purpose"] == "delayed" else "专业迁移练习"
                tasks[key] = {"id": f"course:{sid}:{code}", "kind": "course", "session_id": sid, "node_code": code,
                              "purpose": practice["purpose"], "title": kind + " · " + row["raw_goal"],
                              "minutes": 5, "due_at": retention.stamp(when)}
    return tasks.values()


def day_window(current, offset, zone=None):
    try:
        if zone in ("UTC", "Etc/UTC", "GMT"):
            local_tz = timezone.utc
        else:
            local_tz = ZoneInfo(zone) if zone else timezone(timedelta(minutes=offset))
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise ToolError("E_SCHEMA", "请选择有效的时区") from error
    local = current.astimezone(local_tz)
    begin = datetime.combine(local.date(), time.min, local_tz).astimezone(timezone.utc)
    end = datetime.combine(local.date() + timedelta(days=1), time.min, local_tz).astimezone(timezone.utc)
    return local, begin, end


def today(store, offset, zone=None):
    db = store.main
    current = retention.now()
    local, begin, end = day_window(current, offset, zone)
    until_today = end - timedelta(seconds=1)
    due_items = retention.due(db, current, include_disposition=True)
    estimate = memory.recent_recall_seconds(db)
    memory_minutes = max(1, int(((estimate or 60) + 59) // 60))
    tasks = [{"key": row["id"], **row, "id": f"memory:{row['id']}:{row['direction']}", "kind": "memory",
              "minutes": memory_minutes} for row in due_items]
    tasks.extend({"key": row["id"], **row, "id": "practice:" + row["id"], "kind": "practice"}
                 for row in cycles.due(db, retention.stamp(until_today)))
    course = list(_course_tasks(store, until_today, local.date().isoformat()))
    course_times = {row["session_id"]: max(1, int((row["seconds"] + 59) // 60)) for row in db.execute(
        "SELECT a.session_id,AVG(a.elapsed_s) seconds FROM attempt a JOIN task t ON t.id=a.task_id "
        "WHERE t.kind='review' AND a.elapsed_s BETWEEN 1 AND 3600 GROUP BY a.session_id")}
    tasks.extend({**item, "minutes": course_times.get(item["session_id"], item["minutes"])} for item in course)
    disposition = {row["id"]: row for row in db.execute("SELECT * FROM study_agenda")}
    ready, deferred = [], []
    for item in tasks:
        config = disposition.get(item["id"])
        if config and config["disposition"] in ("skip", "defer", "pause") and (
                not config["until"] or config["until"] > retention.stamp(current)):
            deferred.append({**item, "disposition": config["disposition"], "until": config["until"]})
            continue
        ready.append({**item, "priority": config["priority"] if config else 0})
    prefs = records.daily_budget(db, retention.stamp(begin), retention.stamp(end), local.date().isoformat()) or preferences(db)
    usage = db.execute(
        "SELECT COALESCE(SUM(COALESCE(e.introduced,NOT EXISTS(SELECT 1 FROM recall_event p "
         "WHERE p.item_id=e.item_id AND p.revision=e.revision AND p.direction=e.direction "
        "AND p.status='finished' AND (p.mode='long' AND p.verdict NOT IN ('skipped','superseded') "
        "OR p.mode<>'long' AND p.verdict='correct' AND p.assurance IN ('exact','model_review')) "
        "AND p.rowid<e.rowid))),0) AS introduced "
        "FROM recall_event e WHERE e.mode='long' AND (e.status='open' OR e.verdict NOT IN ('skipped','superseded')) "
        "AND e.started_at>=? AND e.started_at<=?",
        (retention.stamp(begin), retention.stamp(until_today))).fetchone()
    practice_minutes, course_minutes = records.daily_minutes(
        db, (retention.stamp(begin), retention.stamp(end)),
        tuple(boundary.astimezone().replace(tzinfo=None).isoformat(timespec="seconds") for boundary in (begin, end)),
    )
    recorded_recall = memory.recorded_recall(db, retention.stamp(begin), retention.stamp(end))
    spent = int((recorded_recall[0]+59)//60) + (recorded_recall[1] or 0) * memory_minutes + practice_minutes + course_minutes
    limit, new_left = max(0, prefs["minutes"] - spent), max(0, prefs["new_cards"] - usage["introduced"])
    selected, remaining = [], []
    for item in sorted(ready, key=lambda row: (-row["priority"], row["due_at"], row["id"])):
        is_new = item.get("new", False)
        if item["minutes"] > limit or (is_new and new_left == 0):
            remaining.append(item)
        else:
            selected.append(item)
            limit -= item["minutes"]
            new_left -= int(is_new)
    return {"date": local.date().isoformat(), "timezone_offset": int(local.utcoffset().total_seconds() // 60), "scheduled": selected,
            "remaining": remaining, "deferred": deferred, "minutes": prefs["minutes"], "new_cards": prefs["new_cards"],
            "pending_memory_reviews": len(retention.pending_recall(db)),
            "new_memory_introduced": usage["introduced"], "new_memory_budget_scope": "recommendation",
            "spent_minutes": spent, "estimated_recall_minutes": (recorded_recall[1] or 0) * memory_minutes,
            "measured_recall_seconds": recorded_recall[0], "load_minutes": sum(item["minutes"] for item in ready),
            "memory_due_within_7_days": len(retention.due(db, current, forecast_until=current + timedelta(days=7)))}


def change(db, args):
    action = args["action"]
    until = None
    if action == "skip":
        _, _, end = day_window(retention.now(), args.get("timezone_offset", 0), args.get("timezone"))
        until = retention.stamp(end)
    if action == "defer":
        date = retention.parse_time(args.get("until"))
        if date <= retention.now():
            raise ToolError("E_SCHEMA", "延后时间应晚于现在")
        until = retention.stamp(date)
    db.execute("INSERT INTO study_agenda VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
               "disposition=excluded.disposition,until=excluded.until,priority=COALESCE(?,study_agenda.priority)",
               (args["task"], action, until, args.get("priority", 0), args.get("priority")))
    return {"disposition": action, "until": until}
