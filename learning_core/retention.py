"""Recall evidence and scheduling for versioned knowledge items."""

from datetime import datetime, timedelta, timezone
import json
from random import SystemRandom
import unicodedata
from uuid import uuid4

from errors import ToolError
import learning_clock
from lessons import lesson_inventory
from storage.common import content_digest
from .disposition import is_blocked

INTERVAL_DAYS = (1, 3, 7, 14, 30, 60)
ALGORITHM = "interval-v1"
KINDS = {"front_back", "cloze", "bidirectional", "open", "strict"}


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


def matches(given, expected, kind):
    if kind == "strict":
        return given.strip() == expected.strip()
    return _normalized(given) == _normalized(expected)


def source(store, session, node, *, pin_lesson=False):
    if not session:
        return {}
    path = store.path_active(session)
    if not path or not any(item["code"] == node for item in path["spec"]["nodes"]):
        raise ToolError("E_NOTFOUND", "课程能力点不存在")
    link = {"session_id": session, "path_id": path["id"], "node_code": node}
    if pin_lesson:
        lessons, _ = lesson_inventory(store, path)
        if node in lessons:
            link["lesson_digest"] = content_digest(lessons[node])
    return link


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
        supersede(db, item)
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
        if action == "archive":
            supersede(db, item)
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
                item["kind"] != other["kind"] or any(
                    not matches(item[key], other[key], item["kind"]) for key in ("front", "back"))):
            raise ToolError("E_CONFLICT", "可合并内容一致且未归档的记忆项")
        supersede(db, item)
        merge_schedule(db, item, other)
        db.execute("UPDATE memory_item SET state='archived', merged_into=? WHERE id=?", (other["id"], ident))
    elif action == "defer":
        if state != "active":
            raise ToolError("E_CONFLICT", "请先启动长期保持")
        due = parse_time(args.get("until"))
        if due <= now():
            raise ToolError("E_SCHEMA", "延后时间应晚于现在")
        db.execute("UPDATE memory_item SET snooze_until=? WHERE id=?", (stamp(due), ident))
    return summary(db, _read(db, ident))


def supersede(db, item):
    db.execute("UPDATE recall_event SET verdict='superseded',status='finished' WHERE item_id=? AND revision=? "
               "AND (verdict='pending' OR status='open')", (item["id"], item["revision"]))


def merge_schedule(db, duplicate, target):
    """Keep event provenance and carry the earlier due date to the surviving card."""
    if duplicate["state"] in ("active", "paused") and target["state"] == "quick":
        db.execute("UPDATE memory_item SET state=?,hold_until=?,snooze_until=? WHERE id=?",
                   (duplicate["state"], duplicate["hold_until"], duplicate["snooze_until"], target["id"]))
    for direction in directions(target):
        prior = schedule(db, duplicate, direction)
        existing = schedule(db, target, direction)
        if not prior or (existing and existing["due_at"] <= prior["due_at"]):
            continue
        db.execute("INSERT OR REPLACE INTO memory_schedule VALUES (?,?,?,?,?,?,?,?)",
                   (target["id"], target["revision"], direction, prior["due_at"],
                    min(prior["level"], existing["level"] if existing else prior["level"]),
                    prior["last_at"], prior["last_event"], ALGORITHM))


def schedule(db, item, direction):
    return db.execute("SELECT * FROM memory_schedule WHERE item_id=? AND revision=? AND direction=?",
                      (item["id"], item["revision"], direction)).fetchone()


def directions(item):
    return ("forward", "reverse") if item["kind"] == "bidirectional" else ("forward",)


def summary(db, item):
    result = {key: item[key] for key in ("id", "batch", "title", "revision", "front", "kind", "tag",
                                          "source", "state", "hold_until", "snooze_until", "merged_into")}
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
    current = now()
    pending = pending_recall(db)
    dispositions = memory_dispositions(db, current)
    outcomes = {(row["item_id"], row["revision"], row["direction"]): row["verdict"] for row in db.execute(
        "SELECT item_id,revision,direction,verdict FROM recall_event WHERE status='finished' "
        "AND verdict NOT IN ('skipped','superseded') ORDER BY rowid")}
    for item in items(db, batch):
        if item["state"] not in ("quick", "active"):
            continue
        for direction in item["directions"]:
            name = direction["name"]
            key = (item["id"], item["revision"], name)
            if key in pending or f"memory:{item['id']}:{name}" in dispositions or (item["snooze_until"] or "") > stamp(current):
                continue
            last = outcomes.get(key)
            if mode == "missed" and last != "miss":
                continue
            if mode == "reinforce" and last not in ("miss", "assisted", "inconclusive"):
                continue
            candidates.append({"id": item["id"], "direction": name, "tag": item["tag"]})
    if mode == "test":
        SystemRandom().shuffle(candidates)
    else:
        candidates.sort(key=lambda row: row["tag"])
    return candidates


def pending_recall(db):
    return {(row[0], row[1], row[2]) for row in db.execute(
        "SELECT item_id,revision,direction FROM recall_event WHERE verdict='pending'")}


def memory_dispositions(db, current):
    return {row[0] for row in db.execute(
        "SELECT id FROM study_agenda WHERE id LIKE 'memory:%' AND disposition IN ('skip','defer','pause') "
        "AND (until IS NULL OR until>?)", (stamp(current),))}


def due(db, current, *, include_disposition=False):
    time = stamp(current)
    result = []
    pending = pending_recall(db)
    dispositions = set() if include_disposition else memory_dispositions(db, current)
    schedules = {(r["item_id"], r["revision"], r["direction"]): r for r in db.execute("SELECT * FROM memory_schedule")}
    started = {(r[0], r[1], r[2]) for r in db.execute(
        "SELECT item_id,revision,direction FROM recall_event WHERE status='open' AND mode='long'")}
    sql = ("SELECT i.id,i.batch,i.title,i.revision,i.snooze_until,c.kind FROM memory_item i "
           "JOIN memory_content c ON c.item_id=i.id AND c.revision=i.revision "
           "WHERE i.state='active' AND (i.hold_until IS NULL OR i.hold_until>?) "
           "AND (i.snooze_until IS NULL OR i.snooze_until<=?)")
    for row in db.execute(sql, (time, time)):
        for direction in directions(row):
            key = (row["id"], row["revision"], direction)
            timing = schedules.get(key)
            if key not in pending and f"memory:{row['id']}:{direction}" not in dispositions and (not timing or timing["due_at"] <= time):
                result.append({"id": row["id"], "direction": direction, "batch": row["batch"],
                               "title": row["title"], "due_at": timing["due_at"] if timing else time,
                               "new": timing is None and key not in started})
    return sorted(result, key=lambda row: row["due_at"])


def start(db, ident, direction, mode, timezone_offset):
    item = _read(db, ident)
    if item["state"] not in ("quick", "active") or direction not in directions(item):
        raise ToolError("E_CONFLICT", "当前记忆项不可回忆")
    current = now()
    slug = (ident, item["revision"], direction)
    pending = db.execute("SELECT id FROM recall_event WHERE item_id=? AND revision=? AND direction=? "
                         "AND verdict='pending' ORDER BY rowid LIMIT 1", slug).fetchone()
    if pending:
        return {"event_id": pending["id"], "status": "pending_review"}
    require_available(db, item, direction, current)
    introduced = None
    if mode == "long":
        timing = schedule(db, item, direction)
        if (item["state"] != "active" or (item["hold_until"] and item["hold_until"] <= stamp(current))
                or (item["snooze_until"] and item["snooze_until"] > stamp(current))
                or (timing and timing["due_at"] > stamp(current))):
            raise ToolError("E_CONFLICT", "记忆项还未到期或已停止")
        introduced = int(timing is None)
    previous = db.execute("SELECT id,assistance,mode FROM recall_event WHERE item_id=? AND revision=? AND direction=? "
                          "AND status='open' ORDER BY rowid LIMIT 1", slug).fetchone()
    if previous:
        event_id = previous["id"]
        mode = previous["mode"]
    else:
        event_id = uuid4().hex
        db.execute( "INSERT INTO recall_event (id,item_id,revision,direction,mode,started_at,timezone_offset,exposed_at,introduced) "
                   "VALUES (?,?,?,?,?,?,?,?,?)", (event_id, *slug, mode, stamp(current), timezone_offset,
                                                  stamp(current), introduced))
    return {"event_id": event_id, "prompt": item["front" if direction == "forward" else "back"],
            "mode": mode, "assistance": previous["assistance"] if previous else "none"}


def require_available(db, item, direction, current):
    time = stamp(current)
    if (item["snooze_until"] or "") > time or is_blocked(db, f"memory:{item['id']}:{direction}", time):
        raise ToolError("E_CONFLICT", "这项回忆已暂停或延后")


def evidence(db, ident, action, args):
    event = db.execute("SELECT * FROM recall_event WHERE id=?", (ident,)).fetchone()
    if not event:
        raise ToolError("E_NOTFOUND", "回忆记录不存在")
    item = _read(db, event["item_id"])
    if event["status"] != "open" or item["revision"] != event["revision"] or item["state"] not in ("quick", "active"):
        raise ToolError("E_CONFLICT", "回忆已经提交或记忆项已更新")
    require_available(db, item, event["direction"], now())
    if db.execute("SELECT 1 FROM recall_event WHERE item_id=? AND revision=? AND direction=? AND verdict='pending'",
                  (item["id"], item["revision"], event["direction"])).fetchone():
        raise ToolError("E_CONFLICT", "此记忆项仍有待复核的作答")
    correct = item["back" if event["direction"] == "forward" else "front"]
    if action in ("hint", "reveal"):
        if action == "hint" and not item["hint"]:
            return {"hint": None}
        db.execute("UPDATE recall_event SET assistance=?,exposed_at=? WHERE id=?",
                   ("reveal" if event["assistance"] == "reveal" else action, stamp(now()), ident))
        return {"hint": item["hint"]} if action == "hint" else {"answer": correct}
    answer = args.get("answer", "").strip()
    if action == "skip" or not answer:
        verdict = "skipped"
    elif event["assistance"] != "none":
        verdict = "assisted"
    elif item["kind"] == "open":
        verdict = "pending"
    else:
        verdict = "correct" if matches(answer, correct, item["kind"]) else "miss"
    return _finish(db, event, verdict, answer, "exact" if verdict in ("correct", "miss") else "recorded",
                   reveal=correct if verdict != "pending" else None)


def review_details(db, ident):
    event = db.execute("SELECT e.answer,e.direction,c.front,c.back FROM recall_event e "
                       "JOIN memory_content c ON c.item_id=e.item_id AND c.revision=e.revision "
                       "WHERE e.id=? AND e.verdict='pending'", (ident,)).fetchone()
    if not event:
        raise ToolError("E_NOTFOUND", "没有待复核的回忆")
    db.execute("UPDATE recall_event SET exposed_at=? WHERE id=?", (stamp(now()), ident))
    forward = event["direction"] == "forward"
    return {"prompt": event["front" if forward else "back"],
            "reference": event["back" if forward else "front"], "submitted": event["answer"]}


def review(db, ident, verdict, reference="self_review"):
    event = db.execute("SELECT * FROM recall_event WHERE id=? AND verdict='pending'", (ident,)).fetchone()
    item = _read(db, event["item_id"]) if event else None
    if not item or item["state"] == "archived" or item["revision"] != event["revision"]:
        raise ToolError("E_CONFLICT", "回忆已复核或记忆内容已更新")
    return _finish(db, event, verdict, event["answer"], reference if verdict != "inconclusive" else "recorded")


def record_contact(db, ident, revision, channel):
    db.execute(
        "INSERT INTO memory_contact (item_id,revision,exposed_at,channel) VALUES (?,?,?,?) "
        "ON CONFLICT(item_id,revision) DO UPDATE SET exposed_at=excluded.exposed_at,channel=excluded.channel "
        "WHERE excluded.exposed_at>=memory_contact.exposed_at", (ident, revision, stamp(now()), channel))


def record_source_contact(db, channel, *, lesson_version=None, **source):
    clauses = " AND ".join(f"json_extract(i.source,'$.{key}')=?" for key in source)
    params = tuple(source.values())
    if lesson_version:
        version, allow_legacy = lesson_version
        clauses += " AND (json_extract(i.source,'$.lesson_digest')=? OR "
        clauses += "(? AND json_extract(i.source,'$.lesson_digest') IS NULL))"
        params += (version, allow_legacy)
    rows = db.execute("SELECT i.id,i.revision,o.front,o.back,o.kind,c.front,c.back,c.kind FROM memory_item i "
                      "JOIN memory_content o ON o.item_id=i.id AND o.revision=1 "
                      "JOIN memory_content c ON c.item_id=i.id AND c.revision=i.revision "
                      "WHERE " + clauses, params).fetchall()
    for ident, revision, old_front, old_back, old_kind, front, back, kind in rows:
        record_contact(db, ident, 1, channel)
        if (revision != 1 and kind == old_kind and matches(front, old_front, kind) and matches(back, old_back, kind)):
            record_contact(db, ident, revision, channel)


def _latest_contact(db, item, event, submitted):
    candidates = [(item["id"], item["revision"])]
    for row in db.execute(
            "WITH RECURSIVE merged(id) AS (SELECT id FROM memory_item WHERE merged_into=? UNION "
            "SELECT i.id FROM memory_item i JOIN merged m ON i.merged_into=m.id) "
            "SELECT c.* FROM merged m JOIN memory_item i ON i.id=m.id JOIN memory_content c "
            "ON c.item_id=i.id AND c.revision=i.revision", (item["id"],)):
        if row["kind"] == item["kind"] and all(matches(row[key], item[key], item["kind"]) for key in ("front", "back")):
            candidates.append((row["item_id"], row["revision"]))
    contacts = []
    for ident, revision in candidates:
        contacts.extend(tuple(row) for row in db.execute(
            "SELECT MAX(exposed_at),'recall' FROM recall_event WHERE item_id=? AND revision=? AND id<>? AND exposed_at<=? "
            "UNION ALL SELECT exposed_at,COALESCE(channel,'legacy') FROM memory_contact WHERE item_id=? AND revision=? AND exposed_at<=?",
            (ident, revision, event["id"], submitted, ident, revision, submitted)) if row[0])
    return max(contacts, default=None)


def _finish(db, event, verdict, answer, assurance, reveal=None):
    current = now()
    submitted = parse_time(event["submitted_at"]) if event["submitted_at"] else current
    item = _read(db, event["item_id"])
    direction = event["direction"]
    last = schedule(db, item, direction)
    correct = verdict == "correct" and assurance != "self_review"
    evaluated = stamp(current) if verdict != "pending" else None
    if not event["submitted_at"]:
        # Prompt views, quick practice and either direction can re-expose this material.
        contact = _latest_contact(db, item, event, stamp(submitted)) if event["mode"] == "long" else None
        # An exposure during an already open attempt invalidates its elapsed gap.
        start_at = parse_time(event["started_at"])
        gap = max(0, (start_at - parse_time(contact[0])).total_seconds()) if contact else None
        db.execute("UPDATE recall_event SET exposed_at=?,retention_s=?,contact_source=? WHERE id=?",
                   (stamp(submitted), gap, contact[1] if contact else None, event["id"]))
    db.execute("UPDATE recall_event SET status='finished', verdict=?, answer=?, assurance=?, submitted_at=?, evaluated_at=? "
               "WHERE id=?", (verdict, answer, assurance, stamp(submitted), evaluated, event["id"]))
    if verdict == "pending":
        db.execute("UPDATE recall_event SET verdict='superseded',status='finished' "
                   "WHERE item_id=? AND revision=? AND direction=? AND status='open'",
                   (item["id"], item["revision"], direction))
    result = {"verdict": verdict, "assurance": assurance}
    if reveal is not None:
        result["answer"] = reveal
    if verdict == "miss" and any(item["source"].get(key) for key in ("knowledge_id", "session_id")):
        recent = db.execute("SELECT verdict FROM recall_event WHERE item_id=? AND revision=? AND direction=? "
                            "AND verdict IN ('correct','miss') ORDER BY rowid DESC LIMIT 2",
                            (item["id"], item["revision"], direction)).fetchall()
        if [row[0] for row in recent] == ["miss", "miss"]:
            result["supplemental_learning"] = {key: item["source"][key] for key in ("knowledge_id", "session_id", "node_code")
                                               if item["source"].get(key)}
    if event["mode"] != "long" or verdict in ("pending", "skipped") or item["state"] not in ("active", "paused"):
        return result
    if last and last["last_event"] != event["id"] and last["due_at"] > stamp(parse_time(event["started_at"])):
        return result
    days = INTERVAL_DAYS[min(last["level"], len(INTERVAL_DAYS) - 1)] if correct and last else 1
    level = min((last["level"] if last else 0) + 1, len(INTERVAL_DAYS)) if correct else 0
    delay = timedelta(days=days) if correct else timedelta(minutes=15)
    due_at = stamp(submitted + delay)
    previous = db.execute("SELECT submitted_at FROM recall_event WHERE id=?", (last["last_event"],)).fetchone() if last else None
    elapsed = (submitted - parse_time(previous[0])).total_seconds() if previous and previous[0] else None
    db.execute("UPDATE recall_event SET elapsed_s=?,scheduled_at=? WHERE id=?", (elapsed, stamp(current), event["id"]))
    db.execute("INSERT INTO memory_schedule VALUES (?,?,?,?,?,?,?,?) ON CONFLICT (item_id,revision,direction) "
               "DO UPDATE SET due_at=excluded.due_at, level=excluded.level,last_at=excluded.last_at,last_event=excluded.last_event",
               (item["id"], item["revision"], direction, due_at, level, stamp(submitted), event["id"], ALGORITHM))
    db.execute("UPDATE memory_item SET snooze_until=NULL WHERE id=? AND snooze_until<=?", (item["id"], stamp(current)))
    return {**result, "due_at": due_at, "algorithm": ALGORITHM}


def statistics(db, batch):
    ancestors = ("WITH RECURSIVE selected(id) AS (SELECT id FROM memory_item WHERE batch=? UNION "
                 "SELECT i.id FROM memory_item i JOIN selected s ON i.merged_into=s.id) ") if batch else ""
    filters = " WHERE item_id IN (SELECT id FROM selected)" if batch else ""
    params = (batch,) if batch else ()
    records = db.execute(ancestors + "SELECT item_id,revision,direction,mode,verdict,elapsed_s IS NOT NULL,"
                         "assurance,scheduled_at,retention_s FROM recall_event" + filters + " ORDER BY rowid", params)
    active = dict(db.execute("SELECT id,revision FROM memory_item WHERE state<>'archived'"
                             + (" AND batch=?" if batch else ""), params).fetchall())
    recent = ("SELECT id,item_id,revision,direction,mode,verdict,assistance,elapsed_s,assurance,started_at,submitted_at,"
              "evaluated_at,scheduled_at,retention_s,exposed_at,contact_source FROM recall_event" + filters)
    history = [{**dict(row), "reviewable": row["verdict"] == "pending" and active.get(row["item_id"]) == row["revision"]}
               for row in db.execute(ancestors + recent + " ORDER BY rowid DESC LIMIT 300", params)]
    pending = [{**dict(row), "reviewable": True} for row in db.execute(
        ancestors + recent + (" AND " if filters else " WHERE ") + "verdict='pending' ORDER BY rowid", params)
        if active.get(row["item_id"]) == row["revision"]]
    covered, first, independent = set(), set(), set()
    historical_count = legacy_count = 0
    rates = {key: {"correct": 0, "measured": 0} for key in ("immediate", "first_recall", "24h", "7d", "30d", "90d")}
    def measure(key, verdict):
        rates[key]["measured"] += 1
        rates[key]["correct"] += verdict == "correct"

    records.row_factory = None
    for item, revision, direction, mode, verdict, has_elapsed, assurance, scheduled, duration in records:
        if active.get(item) != revision:
            historical_count += 1
            continue
        if verdict not in (None, "skipped", "superseded"):
            covered.add(item)
        if has_elapsed and duration is None:
            legacy_count += 1
        if verdict not in ("correct", "miss") or assurance in ("self_review", "recorded"):
            continue
        independent.add(item)
        if mode != "long":
            measure("immediate", verdict)
            trial = (item, direction)
            if trial not in first:
                first.add(trial)
                measure("first_recall", verdict)
        elif duration is not None and scheduled and duration >= 86400:
            bucket = "24h" if duration < 604800 else "7d" if duration < 2592000 else "30d" if duration < 7776000 else "90d"
            measure(bucket, verdict)
    return {"total": len(active), "covered": len(covered), "uncovered": len(active) - len(covered),
            **rates, "independent_coverage": len(independent), "merged_historical_events": historical_count,
            "legacy_timed_records": legacy_count, "predicted": None, "events": history[::-1], "pending_reviews": pending}
