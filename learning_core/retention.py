"""Recall evidence and scheduling for versioned knowledge items."""

from datetime import datetime, timedelta, timezone
import json
from random import SystemRandom
import unicodedata
from uuid import uuid4

from errors import ToolError
import learning_clock

INTERVAL_DAYS = (1, 3, 7, 14, 30, 60)
ALGORITHM = "interval-v1"
KINDS = {"front_back", "cloze", "bidirectional", "open"}


def now():
    return learning_clock.current().astimezone(timezone.utc)


def stamp(value):
    return value.isoformat(timespec="seconds")


def parse_time(value):
    try:
        if isinstance(value, str) and value.endswith('Z'):
            value = value[:-1] + '+00:00'
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError):
        raise ToolError("E_SCHEMA", "请提供带时区的 ISO 日期时间") from None


def _normalized(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def source(store, session, node):
    if not session:
        return {}
    path = store.path_active(session)
    if not path or not any(item["code"] == node for item in path["spec"]["nodes"]):
        raise ToolError("E_NOTFOUND", "课程能力点不存在")
    return {"session_id": session, "path_id": path["id"], "node_code": node}


def _revision(db, ident, revision, data):
    front, back = data["front"].strip(), data["back"].strip()
    if not front or not back or data.get("kind", "front_back") not in KINDS:
        raise ToolError("E_SCHEMA", "请填写问题、答案及有效的回忆类型")
    db.execute("INSERT INTO memory_content VALUES (?,?,?,?,?,?,?)",
               (ident, revision, front, back, data.get("kind", "front_back"), data.get("tag", ""), data.get("hint", "")))


def _read(db, ident):
    row = db.execute("SELECT i.*, c.front,c.back,c.kind,c.tag,c.hint FROM memory_item i "
                     "JOIN memory_content c ON c.item_id=i.id AND c.revision=i.revision WHERE i.id=?",
                     (str(ident),)).fetchone()
    if row is None:
        raise ToolError("E_NOTFOUND", "记忆项不存在")
    result = dict(row)
    result["source"] = json.loads(result["source"])
    return result


def import_cards(db, cards, title, origin, *, legacy_id=None):
    batch = uuid4().hex
    for card in cards:
        ident = uuid4().hex
        db.execute("INSERT INTO memory_item (id,batch,title,revision,source,state,legacy_id) VALUES (?,?,?,1,?,'quick',?)",
                   (ident, batch, title, json.dumps(origin, ensure_ascii=False), legacy_id))
        _revision(db, ident, 1, card)
    return batch


def change(db, ident, action, args):
    item = _read(db, ident)
    state = item["state"]
    if action == "edit":
        if state == "archived":
            raise ToolError("E_CONFLICT", "已归档的记忆项不可编辑")
        revision = item["revision"] + 1
        _revision(db, ident, revision, args)
        db.execute("UPDATE memory_item SET revision=? WHERE id=?", (revision, ident))
    elif action in ("pause", "resume", "archive", "promote"):
        transitions = {"pause": {"active": "paused"}, "resume": {"paused": "active"},
                       "archive": {"quick": "archived", "active": "archived", "paused": "archived"},
                       "promote": {"quick": "active"}}
        target = transitions[action].get(state)
        if target is None:
            raise ToolError("E_CONFLICT", "当前记忆状态不支持此操作")
        until = parse_time(args["until"]) if args.get("until") else None
        if until and until <= now():
            raise ToolError("E_SCHEMA", "保持期限应晚于现在")
        db.execute("UPDATE memory_item SET state=?, hold_until=COALESCE(?,hold_until) WHERE id=?",
                   (target, stamp(until) if until else None, ident))
        if action == "promote":
            for direction in directions(item):
                last = db.execute("SELECT id,submitted_at,verdict,assurance FROM recall_event WHERE item_id=? AND revision=? "
                                  "AND direction=? AND status='finished' ORDER BY rowid DESC LIMIT 1",
                                  (ident, item["revision"], direction)).fetchone()
                if last and last["verdict"] == "correct" and last["assurance"] != "self_review":
                    due_at = stamp(parse_time(last["submitted_at"]) + timedelta(days=1))
                    db.execute("INSERT OR IGNORE INTO memory_schedule VALUES (?,?,?,?,?,?,?,?)",
                               (ident, item["revision"], direction, due_at, 1, last["submitted_at"], last["id"], ALGORITHM))
    elif action == "merge":
        other = _read(db, args["other_id"])
        if (ident == other["id"] or "archived" in (state, other["state"]) or
                any(_normalized(item[key]) != _normalized(other[key]) for key in ("front", "back", "kind"))):
            raise ToolError("E_CONFLICT", "可合并内容一致且未归档的记忆项")
        db.execute("UPDATE memory_item SET state='archived', merged_into=? WHERE id=?", (ident, other["id"]))
    elif action == "defer":
        if state != "active":
            raise ToolError("E_CONFLICT", "请先启动长期保持")
        due = parse_time(args.get("until"))
        if due <= now():
            raise ToolError("E_SCHEMA", "延后时间应晚于现在")
        db.execute("UPDATE memory_item SET snooze_until=? WHERE id=?", (stamp(due), ident))
    return summary(db, _read(db, ident))


def schedule(db, item, direction):
    return db.execute("SELECT * FROM memory_schedule WHERE item_id=? AND revision=? AND direction=?",
                      (item["id"], item["revision"], direction)).fetchone()


def directions(item):
    return ("forward", "reverse") if item["kind"] == "bidirectional" else ("forward",)


def summary(db, item):
    result = {key: item[key] for key in ("id", "batch", "title", "revision", "front", "kind", "tag",
                                          "source", "state", "hold_until", "merged_into")}
    result["directions"] = [{"name": name, "due_at": (schedule(db, item, name) or {"due_at": None})["due_at"]}
                            for name in directions(item)]
    return result


def items(db, batch=None):
    sql = "SELECT id FROM memory_item" + (" WHERE batch=?" if batch else "") + " ORDER BY rowid DESC"
    return [summary(db, _read(db, row[0])) for row in db.execute(sql, (batch,) if batch else ())]


def round_items(db, batch, mode):
    if mode == "long":
        return [item for item in due(db, now()) if not batch or item["batch"] == batch]
    candidates = []
    for item in items(db, batch):
        if item["state"] not in ("quick", "active"):
            continue
        for direction in item["directions"]:
            name = direction["name"]
            last = db.execute("SELECT verdict FROM recall_event WHERE item_id=? AND revision=? AND direction=? "
                              "AND mode!='long' AND status='finished' ORDER BY rowid DESC LIMIT 1",
                              (item["id"], item["revision"], name)).fetchone()
            if mode == "missed" and (not last or last[0] != "miss"):
                continue
            candidates.append({"id": item["id"], "direction": name, "tag": item["tag"]})
    if mode == "test":
        SystemRandom().shuffle(candidates)
    else:
        candidates.sort(key=lambda row: row["tag"])
    return candidates


def due(db, current):
    time = stamp(current)
    result = []
    sql = ("SELECT i.id,i.batch,i.title,i.revision,i.snooze_until,c.kind FROM memory_item i "
           "JOIN memory_content c ON c.item_id=i.id AND c.revision=i.revision "
           "WHERE i.state='active' AND (i.hold_until IS NULL OR i.hold_until>?) "
           "AND (i.snooze_until IS NULL OR i.snooze_until<=?)")
    for row in db.execute(sql, (time, time)):
        for direction in directions(row):
            timing = schedule(db, row, direction)
            if not timing or timing["due_at"] <= time:
                result.append({"id": row["id"], "direction": direction, "batch": row["batch"],
                               "title": row["title"], "due_at": timing["due_at"] if timing else time})
    return sorted(result, key=lambda row: row["due_at"])


def start(db, ident, direction, mode, timezone_offset):
    item = _read(db, ident)
    if item["state"] not in ("quick", "active") or direction not in directions(item):
        raise ToolError("E_CONFLICT", "当前记忆项不可回忆")
    current = now()
    slug = (ident, item["revision"], direction)
    if mode == "long":
        timing = schedule(db, item, direction)
        if (item["state"] != "active" or (item["hold_until"] and item["hold_until"] <= stamp(current))
                or (item["snooze_until"] and item["snooze_until"] > stamp(current))
                or (timing and timing["due_at"] > stamp(current))):
            raise ToolError("E_CONFLICT", "记忆项还未到期或已停止")
    previous = db.execute("SELECT id,assistance FROM recall_event WHERE item_id=? AND revision=? AND direction=? "
                          "AND mode=? AND status='open'", (*slug, mode)).fetchone()
    if previous:
        event_id = previous["id"]
    else:
        event_id = uuid4().hex
        db.execute("INSERT INTO recall_event (id,item_id,revision,direction,mode,started_at,timezone_offset) "
                   "VALUES (?,?,?,?,?,?,?)", (event_id, *slug, mode, stamp(current), timezone_offset))
    return {"event_id": event_id, "prompt": item["front" if direction == "forward" else "back"],
            "assistance": previous["assistance"] if previous else "none"}


def evidence(db, ident, action, args):
    event = db.execute("SELECT * FROM recall_event WHERE id=?", (ident,)).fetchone()
    if not event:
        raise ToolError("E_NOTFOUND", "回忆记录不存在")
    item = _read(db, event["item_id"])
    if event["status"] != "open" or item["revision"] != event["revision"] or item["state"] not in ("quick", "active"):
        raise ToolError("E_CONFLICT", "回忆已经提交或记忆项已更新")
    correct = item["back" if event["direction"] == "forward" else "front"]
    if action in ("hint", "reveal"):
        if action == "hint" and not item["hint"]:
            return {"hint": None}
        if event["assistance"] != "reveal":
            db.execute("UPDATE recall_event SET assistance=? WHERE id=?", (action, ident))
        return {"hint": item["hint"]} if action == "hint" else {"answer": correct}
    answer = args.get("answer", "").strip()
    if action == "skip" or not answer:
        verdict = "skipped"
    elif event["assistance"] != "none":
        verdict = "assisted"
    elif item["kind"] == "open":
        verdict = "pending"
    else:
        verdict = "correct" if _normalized(answer) == _normalized(correct) else "miss"
    return _finish(db, event, verdict, answer, "exact" if verdict in ("correct", "miss") else "recorded",
                   reveal=correct if verdict != "pending" else None)


def review_details(db, ident):
    event = db.execute("SELECT e.answer,e.direction,c.front,c.back FROM recall_event e "
                       "JOIN memory_content c ON c.item_id=e.item_id AND c.revision=e.revision "
                       "WHERE e.id=? AND e.verdict='pending'", (ident,)).fetchone()
    if not event:
        raise ToolError("E_NOTFOUND", "没有待复核的回忆")
    forward = event["direction"] == "forward"
    return {"prompt": event["front" if forward else "back"],
            "reference": event["back" if forward else "front"], "submitted": event["answer"]}


def review(db, ident, verdict, reference="self_review"):
    event = db.execute("SELECT * FROM recall_event WHERE id=? AND verdict='pending'", (ident,)).fetchone()
    if not event or _read(db, event["item_id"])["revision"] != event["revision"]:
        raise ToolError("E_CONFLICT", "回忆已复核或记忆内容已更新")
    return _finish(db, event, verdict, event["answer"], reference)


def _finish(db, event, verdict, answer, assurance, reveal=None):
    current = now()
    item = _read(db, event["item_id"])
    direction = event["direction"]
    last = schedule(db, item, direction)
    correct = verdict == "correct" and assurance != "self_review"
    db.execute("UPDATE recall_event SET status='finished', verdict=?, answer=?, assurance=?, submitted_at=COALESCE(submitted_at,?) WHERE id=?",
               (verdict, answer, assurance, stamp(current), event["id"]))
    result = {"verdict": verdict, "assurance": assurance}
    if reveal is not None:
        result["answer"] = reveal
    if event["mode"] != "long" or verdict in ("pending", "skipped") or item["state"] != "active":
        return result
    if last and last["last_event"] != event["id"] and last["due_at"] > stamp(parse_time(event["started_at"])):
        return result
    days = INTERVAL_DAYS[min(last["level"], len(INTERVAL_DAYS) - 1)] if correct and last else 1
    level = min((last["level"] if last else 0) + 1, len(INTERVAL_DAYS)) if correct else 0
    delay = timedelta(days=days) if correct else timedelta(minutes=15)
    due_at = stamp(current + delay)
    elapsed = (parse_time(event["started_at"]) - parse_time(last["last_at"])).total_seconds() if last else None
    db.execute("UPDATE recall_event SET elapsed_s=? WHERE id=?", (elapsed, event["id"]))
    db.execute("INSERT INTO memory_schedule VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (item_id,revision,direction) "
               "DO UPDATE SET due_at=excluded.due_at, level=excluded.level,last_at=excluded.last_at,last_event=excluded.last_event",
               (item["id"], item["revision"], direction, due_at, level, stamp(current), event["id"], ALGORITHM))
    db.execute("UPDATE memory_item SET snooze_until=NULL WHERE id=?", (item["id"],))
    return {**result, "due_at": due_at, "algorithm": ALGORITHM}


def statistics(db, batch):
    filters = " WHERE item_id IN (SELECT id FROM memory_item WHERE batch=?)" if batch else ""
    events = [dict(row) for row in db.execute("SELECT id,item_id,revision,direction,mode,verdict,assistance,elapsed_s,"
                                            "assurance,submitted_at FROM recall_event" + filters + " ORDER BY rowid",
                                            (batch,) if batch else ())]
    def rate(records):
        measured = [record for record in records if record["verdict"] in ("correct", "miss")
                    and record["assurance"] not in ("self_review", "recorded")]
        return {"correct": sum(record["verdict"] == "correct" for record in measured), "measured": len(measured)}

    cards = [card for card in items(db, batch) if card["state"] != "archived"]
    active = {card["id"]: card["revision"] for card in cards}
    present = [event for event in events if active.get(event["item_id"]) == event["revision"]]
    covered = {event["item_id"] for event in present if event["verdict"] not in (None, "skipped")}
    timed = [event for event in present if event["elapsed_s"] is not None]
    return {"total": len(cards), "covered": len(covered), "uncovered": len(cards) - len(covered),
            "immediate": rate([event for event in present if event["mode"] != "long"]),
            "24h": rate([event for event in timed if 86400 <= event["elapsed_s"] < 604800]),
            "7d": rate([event for event in timed if 604800 <= event["elapsed_s"] < 2592000]),
            "30d": rate([event for event in timed if event["elapsed_s"] >= 2592000]),
            "predicted": None, "events": events[-300:]}
