"""Consolidated view of due tasks. Source workflows own their completion state."""

from datetime import datetime, timedelta
from json import loads

from errors import ToolError
from . import cycles, retention


def preferences(db):
    row = db.execute("SELECT minutes,new_cards FROM study_preferences WHERE id=1").fetchone()
    return dict(row) if row else {"minutes": 30, "new_cards": 20}


def update(db, args):
    db.execute("INSERT INTO study_preferences VALUES (1,?,?) ON CONFLICT(id) DO UPDATE "
               "SET minutes=excluded.minutes,new_cards=excluded.new_cards", (args["minutes"], args["new_cards"]))
    return preferences(db)


def _course_tasks(db, cutoff):
    for row in db.execute("SELECT r.*,s.raw_goal,s.paused_until,p.spec FROM review r JOIN session s ON s.id=r.session_id "
                          "JOIN path p ON p.session_id=s.id AND p.status='active'"):
        if not any(item["code"] == row["node_code"] for item in loads(row["spec"]).get("nodes", [])):
            continue
        if row["paused_until"] and row["paused_until"] >= cutoff.date().isoformat():
            continue
        try:
            due_at = retention.parse_time(row["due_at"])
        except ToolError:
            due_at = datetime.fromisoformat(row["due_at"]).astimezone(retention.now().tzinfo)
        if due_at <= cutoff:
            yield {"id": f"course:{row['session_id']}:{row['node_code']}", "kind": "course",
                   "session_id": row["session_id"], "node_code": row["node_code"],
                   "title": row["raw_goal"], "minutes": 5, "due_at": retention.stamp(due_at)}


def today(db, offset):
    current = retention.now()
    local = current + timedelta(minutes=offset)
    begin = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(minutes=offset)
    until_today = begin + timedelta(days=1, seconds=-1)
    memory = retention.due(db, current)
    tasks = [{"key": row["id"], **row, "id": f"memory:{row['id']}:{row['direction']}", "kind": "memory",
              "minutes": 1} for row in memory]
    tasks.extend({"key": row["id"], **row, "id": "practice:" + row["id"], "kind": "practice"}
                 for row in cycles.due(db, retention.stamp(until_today)))
    tasks.extend(_course_tasks(db, until_today))
    disposition = {row["id"]: row for row in db.execute("SELECT * FROM study_agenda")}
    ready, deferred = [], []
    for item in tasks:
        config = disposition.get(item["id"])
        if config and config["disposition"] in ("skip", "defer", "pause") and (
                not config["until"] or config["until"] > retention.stamp(current)):
            deferred.append({**item, "disposition": config["disposition"], "until": config["until"]})
            continue
        ready.append({**item, "priority": config["priority"] if config else 0})
    prefs = preferences(db)
    usage = db.execute(
        "SELECT COUNT(*) AS recalled, COALESCE(SUM(NOT EXISTS(SELECT 1 FROM recall_event p "
        "WHERE p.item_id=e.item_id AND p.revision=e.revision AND p.direction=e.direction AND p.mode='long' "
        "AND p.status='finished' AND p.verdict NOT IN ('skipped','pending') AND p.rowid<e.rowid)),0) AS introduced "
        "FROM recall_event e WHERE e.mode='long' AND e.status='finished' AND e.verdict!='skipped' AND e.submitted_at>=?",
        (retention.stamp(begin),)).fetchone()
    practice_minutes = db.execute(
        "SELECT COALESCE(SUM(json_extract(body,'$.actual_minutes')),0) FROM practice_observation WHERE occurred_at>=?",
        (retention.stamp(begin),)).fetchone()[0]
    course_minutes = 5 * db.execute(
        "SELECT COUNT(*) FROM attempt a JOIN task t ON t.id=a.task_id "
        "WHERE t.kind='review' AND a.created_at>=?",
        (begin.astimezone().replace(tzinfo=None).isoformat(timespec="seconds"),)).fetchone()[0]
    spent = usage["recalled"] + practice_minutes + course_minutes
    limit, new_left = max(0, prefs["minutes"] - spent), max(0, prefs["new_cards"] - usage["introduced"])
    selected, remaining = [], []
    for item in sorted(ready, key=lambda row: (-row["priority"], row["due_at"], row["id"])):
        is_new = item["kind"] == "memory" and not db.execute(
            "SELECT 1 FROM memory_schedule s JOIN memory_item i ON i.id=s.item_id AND i.revision=s.revision "
            "WHERE s.item_id=? AND s.direction=?", (item["key"], item["direction"])).fetchone()
        if item["minutes"] > limit or (is_new and new_left == 0):
            remaining.append(item)
        else:
            selected.append(item)
            limit -= item["minutes"]
            new_left -= int(is_new)
    return {"date": local.date().isoformat(), "timezone_offset": offset, "scheduled": selected,
            "remaining": remaining, "deferred": deferred, "minutes": prefs["minutes"], "new_cards": prefs["new_cards"],
            "spent_minutes": spent, "load_minutes": sum(item["minutes"] for item in ready),
            "memory_due_within_7_days": len(retention.due(db, current + timedelta(days=7)))}


def change(db, args):
    action = args["action"]
    until = None
    if action == "skip":
        offset = timedelta(minutes=args.get("timezone_offset", 0))
        local = retention.now() + offset
        until = retention.stamp((local + timedelta(days=1)).replace(hour=0, minute=0, second=0) - offset)
    if action == "defer":
        date = retention.parse_time(args.get("until"))
        if date <= retention.now():
            raise ToolError("E_SCHEMA", "延后时间应晚于现在")
        until = retention.stamp(date)
    db.execute("INSERT INTO study_agenda VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
               "disposition=excluded.disposition,until=excluded.until,priority=excluded.priority",
               (args["task"], action, until, args.get("priority", 0)))
    return {"disposition": action, "until": until}
