"""Confirmed practice cycles and immutable observations."""

import json
from uuid import uuid4

from errors import ToolError
import storage.agenda as schedule_store
from .retention import now, parse_time, source, stamp
from .disposition import is_blocked


def _row(db, table, ident):
    result = db.execute(f"SELECT * FROM {table} WHERE id=?", (ident,)).fetchone()
    if not result:
        raise ToolError("E_NOTFOUND", "实践计划、周期或任务不存在")
    return dict(result)


def _slots(db, cycle, planned):
    ids = []
    for task in planned:
        ident = uuid4().hex
        ids.append(ident)
        date = parse_time(task["due_at"])
        db.execute("INSERT INTO practice_slot VALUES (?,?,?,?,?,?,'planned')",
                   (ident, cycle, task["title"], stamp(date), task["minutes"], task["recovery"]))
    return ids


def _new_cycle(db, plan, ordinal, args):
    cycle = uuid4().hex
    db.execute("INSERT INTO practice_cycle VALUES (?,?,?,?,'candidate',NULL)", (cycle, plan, ordinal, args["goal"]))
    _slots(db, cycle, args["tasks"])
    return cycle


def create(store, args):
    db = store.main
    source_id = source(store, args.get("session_id"), args.get("node_code"))
    plan = uuid4().hex
    db.execute("INSERT INTO practice_plan VALUES (?,?,?,?,'active')",
               (plan, args["title"], args["domain"], json.dumps(source_id, ensure_ascii=False)))
    return {"plan_id": plan, "cycle_id": _new_cycle(db, plan, 1, args)}


def change_plan(db, args):
    plan = _row(db, "practice_plan", args["plan_id"])
    transitions = {"pause": ("active", "paused"), "resume": ("paused", "active"),
                   "stop": (plan["state"], "stopped")}
    expected, target = transitions[args["action"]]
    if plan["state"] == "stopped" or plan["state"] != expected:
        raise ToolError("E_CONFLICT", "当前计划状态不能执行此操作")
    db.execute("UPDATE practice_plan SET state=? WHERE id=?", (target, plan["id"]))
    return {"state": target}


def inspect(db, plan_id=None):
    if plan_id:
        plans = [_row(db, "practice_plan", plan_id)]
    else:
        plans = [dict(row) for row in db.execute("SELECT * FROM practice_plan ORDER BY rowid DESC")]
    for plan in plans:
        plan["source"] = json.loads(plan["source"])
        plan["cycles"] = [dict(row) for row in db.execute(
            "SELECT * FROM practice_cycle WHERE plan_id=? ORDER BY ordinal", (plan["id"],))]
        for cycle in plan["cycles"]:
            cycle["tasks"] = []
            cycle["changes"] = [{**dict(row), "replaced": json.loads(row["replaced"]), "added": json.loads(row["added"])}
                                for row in db.execute("SELECT * FROM practice_cycle_change WHERE cycle_id=? ORDER BY rowid",
                                                      (cycle["id"],))]
            for row in schedule_store.cycle_slots(db, cycle["id"]):
                task = dict(row)
                task["observation"] = json.loads(task.pop("observed") or "null")
                cycle["tasks"].append(task)
    return {"plans": plans}


def confirm(db, ident):
    cycle = _row(db, "practice_cycle", ident)
    plan = _row(db, "practice_plan", cycle["plan_id"])
    if cycle["state"] != "candidate" or plan["state"] != "active":
        raise ToolError("E_CONFLICT", "仅能确认启动中的候选周期")
    db.execute("UPDATE practice_cycle SET state='active' WHERE id=?", (ident,))
    return {"cycle_id": ident, "state": "active"}


def record(db, args):
    slot = _row(db, "practice_slot", args["task_id"])
    cycle = _row(db, "practice_cycle", slot["cycle_id"])
    plan = _row(db, "practice_plan", cycle["plan_id"])
    if (slot["state"] != "planned" or cycle["state"] != "active" or plan["state"] != "active"):
        raise ToolError("E_CONFLICT", "任务尚未确认，或已经处理")
    current = now()
    # Skipping today's list allows explicitly logging an overdue item as missed.
    # A pause or genuine defer protects it from both completion and forfeiture.
    if is_blocked(db, f"practice:{slot['id']}", stamp(current), include_skip=args["outcome"] != "missed"):
        raise ToolError("E_CONFLICT", "这项实践已暂停或延后")
    occurred = parse_time(args["occurred_at"]) if "occurred_at" in args else current
    if occurred > current:
        raise ToolError("E_SCHEMA", "实际观察日期不能在未来")
    if args["outcome"] == "missed" and is_blocked(db, f"practice:{slot['id']}", stamp(occurred), include_skip=False):
        raise ToolError("E_CONFLICT", "实际记录时间早于延期结束时间")
    if args["outcome"] == "missed" and occurred < parse_time(slot["due_at"]):
        raise ToolError("E_CONFLICT", "计划时间未到，不能记为未完成。")
    if args["outcome"] == "completed" and (args.get("actual_minutes", 0) < 1 or not args.get("activity", "").strip()):
        raise ToolError("E_SCHEMA", "完成后请记录实际活动与时长")
    origin = args.get("origin", "user_report")
    if origin == "external_observation" and not args.get("reference", "").strip():
        raise ToolError("E_SCHEMA", "外部观测需要注明资料来源")
    body = {"outcome": args["outcome"], "actual_minutes": args.get("actual_minutes"), "activity": args.get("activity"),
            "fatigue": args.get("fatigue"), "recovery": args.get("recovery"), "performance": args.get("performance"),
            "conditions": args.get("conditions"), "origin": origin, "reference": args.get("reference"),
            "measurement_status": "reported" if args.get("performance") else "unknown"}
    ident = uuid4().hex
    db.execute("INSERT INTO practice_observation VALUES (?,?,?,?)",
               (ident, slot["id"], stamp(occurred), json.dumps(body, ensure_ascii=False)))
    db.execute("UPDATE practice_slot SET state=? WHERE id=?", (args["outcome"], slot["id"]))
    return {"id": ident, **body}


def correct_missed(db, ident):
    """Requeue a prematurely closed slot while retaining the original observation."""
    slot = _row(db, "practice_slot", ident)
    cycle = _row(db, "practice_cycle", slot["cycle_id"])
    observed = schedule_store.observation_time(db, ident)
    if slot["state"] != "missed" or not observed or parse_time(observed[0]) >= parse_time(slot["due_at"]):
        raise ToolError("E_CONFLICT", "只有计划时间前误记为未完成的任务可以重新安排")
    for change in schedule_store.changed_tasks(db, cycle["id"]):
        if ident in json.loads(change["replaced"]):
            return {"cycle_id": cycle["id"], "added": json.loads(change["added"])}
    plan = _row(db, "practice_plan", cycle["plan_id"])
    if plan["state"] == "paused" and cycle["state"] == "active":
        raise ToolError("E_CONFLICT", "请先恢复计划后重新安排任务")
    # A reviewed cycle or stopped plan can accept an audit correction only.
    active = cycle["state"] == "active" and plan["state"] == "active"
    added = _slots(db, cycle["id"], [slot]) if active else []
    schedule_store.record_adjustment(db, cycle, stamp(now()), cycle["goal"], [ident], added)
    return {"cycle_id": cycle["id"], "added": added}


def close(db, args):
    cycle = _row(db, "practice_cycle", args["cycle_id"])
    plan = _row(db, "practice_plan", cycle["plan_id"])
    if cycle["state"] != "active" or plan["state"] != "active":
        raise ToolError("E_CONFLICT", "仅可复盘进行中的周期")
    if db.execute("SELECT 1 FROM practice_slot WHERE cycle_id=? AND state='planned'", (cycle["id"],)).fetchone():
        raise ToolError("E_CONFLICT", "请先完成或记录未完成的任务")
    db.execute("UPDATE practice_cycle SET state='reviewed',feedback=? WHERE id=?", (args["feedback"], cycle["id"]))
    return {"state": "reviewed"}


def adjust(db, args):
    cycle = _row(db, "practice_cycle", args["cycle_id"])
    plan = _row(db, "practice_plan", cycle["plan_id"])
    if cycle["state"] not in ("active", "reviewed", "candidate") or plan["state"] != "active":
        raise ToolError("E_CONFLICT", "请先恢复实践计划")
    latest = db.execute("SELECT MAX(ordinal) FROM practice_cycle WHERE plan_id=?", (plan["id"],)).fetchone()[0]
    if cycle["ordinal"] != latest:
        raise ToolError("E_CONFLICT", "请从最新周期调整未来任务")
    if cycle["state"] == "reviewed":
        return {"cycle_id": _new_cycle(db, plan["id"], latest + 1, args)}
    selected = args.get("replace", [])
    future = {row[0] for row in db.execute("SELECT id FROM practice_slot WHERE cycle_id=? AND state='planned'", (cycle["id"],))}
    if len(set(selected)) != len(selected) or not set(selected) <= future:
        raise ToolError("E_CONFLICT", "请选择仍未执行的待办")
    for ident in selected:
        db.execute("UPDATE practice_slot SET state='superseded' WHERE id=?", (ident,))
    # Existing completed observations remain attached to their original task IDs.
    db.execute("UPDATE practice_cycle SET goal=? WHERE id=?", (args["goal"], cycle["id"]))
    added = _slots(db, cycle["id"], args["tasks"])
    schedule_store.record_adjustment(db, cycle, stamp(now()), args["goal"], selected, added)
    return {"cycle_id": cycle["id"], "replaced": selected, "added": added}


def due(db, time_limit):
    return [dict(row) for row in db.execute(
        "SELECT s.id,s.title,s.minutes,s.due_at,p.id AS plan_id FROM practice_slot s "
        "JOIN practice_cycle c ON c.id=s.cycle_id JOIN practice_plan p ON p.id=c.plan_id "
        "WHERE p.state='active' AND c.state='active' AND s.state='planned' AND s.due_at<=?", (time_limit,))]
