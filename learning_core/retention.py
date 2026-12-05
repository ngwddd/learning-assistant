"""Recall evidence and scheduling for versioned knowledge items."""

from datetime import datetime, timedelta, timezone
import json
import re
from random import SystemRandom
import unicodedata
from uuid import uuid4

from storage.memory import (_read, aligned_recall_rows, complete_course_deck, due_candidates, item_revisions,
                            pending_review, pending_recall, mark_answer_shown, recently_exposed_cards, record_course_contact, schedule, supersede, supersede_open_recall)
from problem_identity import objective_digest
from teaching_policy import term_key
from learning_contracts.vocabulary import KINDS
from learning_policy import EVIDENCE_FRESH_DAYS
from errors import ToolError
from answer_verification import _number, bare_unit, quantity, width_fold
import learning_clock
from learning_core.lessons import lesson_inventory
from storage.common import content_digest
from .disposition import is_blocked

INTERVAL_DAYS = (1, 3, 7, 14, 30, 60)
ALGORITHM = "interval-v1"
RECENT_REVEAL_WINDOW = timedelta(minutes=15)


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
    return " ".join(width_fold(value).casefold().split())


def matches(given, expected, kind):
    if kind == "strict":
        return given.strip() == expected.strip()
    observed, reference = quantity(given), quantity(expected)
    if observed is not None or reference is not None:
        return observed == reference
    if _card_field(given, kind) == _card_field(expected, kind):
        return True
    return False


def _count(text):
    original = unicodedata.normalize("NFC", text).strip()
    count = original.removesuffix("个").strip()
    digits = "零一二三四五六七八九"
    count = count.translate(str.maketrans("〇两", "零二"))
    if len(count) == 1 and count in digits:
        return digits.index(count)
    numeral = re.fullmatch(r"(?:([一二三四五六七八九])百)?(?:([一二三四五六七八九]?)十|零)?([一二三四五六七八九])?", count)
    if numeral and (numeral[1] or "十" in count) and not re.fullmatch(r".百[一二三四五六七八九]", count):
        return (100 * digits.index(numeral[1] or "零") +
                (10 * digits.index(numeral[2] or "一") if "十" in count else 0) +
                digits.index(numeral[3] or "零"))
    return _number(count)


def _card_field(value, kind):
    if kind == "strict":
        return value.strip()
    measured = quantity(value)
    if measured is not None:
        return measured
    if unit := bare_unit(value):
        return ("unit", *unit)
    if (number := _count(value)) is not None:
        return ("number", number)
    folded = width_fold(value).strip()
    # Preserve case for short unrecognized unit-like symbols, while normalizing ordinary phrases.
    unit_like = re.fullmatch(r"[-+]?[0-9]+(?:\.[0-9]+)?\s*[A-Za-zµμΩ]{1,3}", folded)
    return " ".join(folded.split()) if unit_like else _normalized(value)


def card_duplicates(cards):
    seen = {}
    duplicates = []
    for index, card in enumerate(cards, 1):
        kind = card.get("kind", "front_back")
        key = (kind, *(_card_field(card[field], kind) for field in ("front", "back")))
        if key in seen:
            duplicates.append({"line": index, "same_as": seen[key]})
        else:
            seen[key] = index
    return duplicates


def unique_cards(cards):
    repeated = {item["line"] for item in card_duplicates(cards)}
    return [card for index, card in enumerate(cards, 1) if index not in repeated]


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


def recall_targets(path, lessons):
    """Canonical recall targets recorded in the published course lesson."""
    return {node["code"]: {
        "objective_digest": objective_digest(node),
        "lesson_digest": content_digest(lesson),
        "terms": {term_key(card["term"]): card for card in lesson.get("cards", [])},
    } for node in path["spec"]["nodes"] if (lesson := lessons.get(node["code"]))}


def card_digest(card):
    return content_digest([card["front"].strip(), card["back"].strip(), card.get("kind", "front_back")])


def bind_course_recall(store, source, cards):
    """Bind exact copies of a current lesson term and reference answer."""
    sid, code = source.get("session_id"), source.get("node_code")
    if not sid:
        return
    path = store.path_active(sid)
    if not path or path["id"] != source["path_id"]:
        return
    lessons, _ = lesson_inventory(store, path)
    target = recall_targets(path, lessons).get(code)
    if not target or target["lesson_digest"] != source.get("lesson_digest"):
        return
    for card in cards:
        key = term_key(card["front"])
        canonical = target["terms"].get(key)
        if (card.get("kind", "front_back") != "open" and canonical
                and card["front"].strip() == canonical["term"].strip()
                and card["back"].strip() == canonical["oneline"].strip()):
            store._insert_eval(sid, "course_recall_alignment", {
                "path_id": path["id"], "node_code": code, "objective_digest": target["objective_digest"],
                "lesson_digest": target["lesson_digest"], "concept": key, "item_id": card["id"],
                "revision": card["revision"], "content_digest": card_digest(card),
                "verification": "canonical_lesson_card_v1", "eligible_assurance": "exact",
            })


def course_recall(store, path):
    lessons, _ = lesson_inventory(store, path)
    targets = recall_targets(path, lessons)
    current = now()
    grouped = {}
    for row, binding in aligned_recall_rows(store.main, path["session_id"], path["id"]):
        target = targets.get(binding["node_code"])
        if not target or any(binding[k] != target[k] for k in ("objective_digest", "lesson_digest")):
            continue
        if (binding["concept"] not in target["terms"] or binding["content_digest"] != card_digest(row)
                or binding["verification"] != "canonical_lesson_card_v1" or binding["eligible_assurance"] != "exact"):
            continue
        grouped.setdefault(binding["node_code"], []).append({**row, "concept": binding["concept"]})
    return {code: recall_coverage(target["terms"], grouped.get(code, []), current)
            for code, target in targets.items() if target["terms"]}


def recall_coverage(terms, rows, current):
    observed = [(row, parse_time(row["submitted_at"])) for row in rows]
    observed = [(row, at) for row, at in observed if at <= current]
    recent = [row for row, at in observed if current - at <= timedelta(days=EVIDENCE_FRESH_DAYS)]
    good = {row["concept"] for row in recent if row["direction"] == "forward" and row["verdict"] == "correct"}
    missed = {row["concept"] for row in recent if row["verdict"] == "miss"}
    covered = len(good - missed)
    state = ("counterevidence" if missed else "verified" if covered == len(terms) else "partial" if recent
             else "stale" if observed else "unmeasured")
    return {"state": state, "covered": covered, "required": len(terms), "sample_count": len(recent),
            "last_at": stamp(max(at for _, at in observed)) if observed else None,
            "directions": {direction: sum(row["direction"] == direction for row in recent)
                           for direction in ("forward", "reverse")},
            "event_ids": [row["event_id"] for row in recent[:50]],
            "assurance": "canonical_lesson_exact" if recent else None}


def _revision(db, ident, revision, data):
    front, back = data["front"].strip(), data["back"].strip()
    if not front or not back or data.get("kind", "front_back") not in KINDS:
        raise ToolError("E_SCHEMA", "请填写问题、答案及有效的回忆类型")
    db.execute("INSERT INTO memory_content VALUES (?,?,?,?,?,?,?)",
               (ident, revision, front, back, data.get("kind", "front_back"), data.get("tag", ""), data.get("hint", "")))


def import_cards(db, cards, title, origin, *, legacy_id=None, store=None):
    batch = uuid4().hex
    created = []
    for card in cards:
        ident = uuid4().hex
        db.execute("INSERT INTO memory_item (id,batch,title,revision,source,state,legacy_id) VALUES (?,?,?,1,?,'quick',?)",
                   (ident, batch, title, json.dumps(origin, ensure_ascii=False), legacy_id))
        _revision(db, ident, 1, card)
        created.append({**card, "id": ident, "revision": 1})
    if store:
        bind_course_recall(store, origin, created)
    return batch


def import_lesson_cards(store, sid, code):
    origin = source(store, sid, code, pin_lesson=True)
    path = store.path_active(sid)
    lessons, _ = lesson_inventory(store, path)
    target = recall_targets(path, lessons).get(code)
    if not target or not target["terms"]:
        raise ToolError("E_CONFLICT", "本课还没有用于核验的术语卡")
    cards = [{"front": card["term"], "back": card["oneline"]} for card in target["terms"].values()]
    expected = {(card["front"].strip(), card["back"].strip(), "front_back") for card in cards}
    batch = complete_course_deck(store.main, path["id"], code, target["lesson_digest"], expected)
    if not batch:
        batch = import_cards(store.main, cards, "课程术语", {**origin, "origin": "course_lesson"}, store=store)
    return {"batch": batch}


def change(db, ident, action, args):
    item = _read(db, ident)
    state = item["state"]
    if action == "edit":
        if state == "archived":
            raise ToolError("E_CONFLICT", "已归档的记忆项不可编辑")
        if args.get("base_revision", item["revision"]) != item["revision"]:
            raise ToolError("E_CONFLICT", "卡片已在其他页面更新，请核对最新版本后重新保存。")
        edited = {"front": args["front"].strip(), "back": args.get("back", item["back"]).strip(),
                  "kind": args.get("kind", item["kind"]), "tag": args.get("tag", item["tag"]), "hint": args.get("hint", item["hint"])}
        if all(item[key] == value for key, value in edited.items()):
            return {**summary(db, item), "reused": True}
        if all(item[key] == edited[key] for key in ("front", "back", "kind", "hint")):
            # A grouping label is presentation metadata, not a different recall prompt or answer.
            db.execute("UPDATE memory_content SET tag=? WHERE item_id=? AND revision=?",
                       (edited["tag"], ident, item["revision"]))
            return {**summary(db, _read(db, ident)), "reused": True}
        revision = item["revision"] + 1
        _revision(db, ident, revision, edited)
        supersede(db, item)
        db.execute("UPDATE memory_item SET revision=? WHERE id=?", (revision, ident))
    elif action in ("pause", "resume", "archive", "promote", "restore"):
        if action == "restore":
            if state != "archived" or item["merged_into"]:
                raise ToolError("E_CONFLICT", "仅可恢复未合并的已归档记忆项")
            scheduled = any(schedule(db, item, name) for name in directions(item))
            target = "paused" if scheduled else "quick"
        else:
            transitions = {"pause": {"active": "paused"}, "resume": {"paused": "active"},
                           "archive": {"quick": "archived", "active": "archived", "paused": "archived"},
                           "promote": {"quick": "active"}}
            target = transitions[action].get(state)
            if target is None:
                raise ToolError("E_CONFLICT", "当前记忆状态不支持此操作")
        until = parse_time(args["until"]) if action != "restore" and args.get("until") else None
        if until and until <= now():
            raise ToolError("E_SCHEMA", "保持期限应晚于现在")
        db.execute("UPDATE memory_item SET state=?, hold_until=COALESCE(?,hold_until) WHERE id=?",
                   (target, stamp(until) if until else None, ident))
        if action == "archive":
            # Reversible archive leaves submitted reviews intact, but closes an in-flight prompt.
            supersede(db, item, include_pending=False)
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


def merge_candidates(db, ident):
    item = _read(db, ident)
    if item["state"] == "archived":
        return []
    peers = db.execute("SELECT i.id,i.title,i.revision,c.front,c.back,c.kind FROM memory_item i "
                       "JOIN memory_content c ON c.item_id=i.id AND c.revision=i.revision "
                       "WHERE i.id<>? AND i.state<>'archived' AND c.kind=? ORDER BY i.rowid DESC",
                       (ident, item["kind"]))
    return [{key: peer[key] for key in ("id", "title", "front", "revision")} for peer in peers
            if all(matches(item[key], peer[key], item["kind"]) for key in ("front", "back"))]


def round_items(db, batch, mode):
    if mode == "long":
        return [item for item in due(db, now()) if not batch or item["batch"] == batch]
    candidates = []
    current = now()
    pending = pending_recall(db)
    dispositions = memory_dispositions(db, current)
    attempts, outcomes = {}, {}
    for row in db.execute("SELECT rowid,item_id,revision,direction,verdict FROM recall_event "
                          "WHERE status='finished' AND submitted_at IS NOT NULL ORDER BY rowid"):
        key = (row["item_id"], row["revision"], row["direction"])
        attempts[key] = row["rowid"]
        if row["verdict"] not in ("skipped", "superseded"):
            outcomes[key] = row["verdict"]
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
            candidates.append(({"id": item["id"], "direction": name, "tag": item["tag"],
                                "revision": item["revision"]}, attempts.get(key, 0)))
    if mode == "test":
        SystemRandom().shuffle(candidates)
    else:
        # An upper limit should walk through new and least recently tested directions first.
        candidates.sort(key=lambda entry: (entry[1], entry[0]["tag"]))
    return [item for item, _ in candidates]


def memory_dispositions(db, current):
    return {row[0] for row in db.execute(
        "SELECT id FROM study_agenda WHERE id LIKE 'memory:%' AND disposition IN ('skip','defer','pause') "
        "AND (until IS NULL OR until>?)", (stamp(current),))}


def due(db, current, *, include_disposition=False, forecast_until=None):
    time = stamp(current)
    result = []
    pending = pending_recall(db)
    dispositions = set() if include_disposition else memory_dispositions(db, forecast_until or current)
    schedules, started, candidates = due_candidates(db, time, forecast=bool(forecast_until))
    if forecast_until:
        holds = dict(db.execute("SELECT id,until FROM study_agenda WHERE id LIKE 'memory:%' "
                                "AND disposition IN ('skip','defer','pause') AND until>?", (time,)))
        cutoff = stamp(forecast_until)
    for row in candidates:
        for direction in directions(row):
            key = (row["id"], row["revision"], direction)
            timing = schedules.get(key)
            task = f"memory:{row['id']}:{direction}"
            if key in pending or task in dispositions:
                continue
            due_at = timing["due_at"] if timing else time
            if forecast_until:
                due_at = max(due_at, time, row["snooze_until"] or time, holds.get(task, time))
                if due_at > cutoff or (row["hold_until"] and due_at >= row["hold_until"]):
                    continue
            elif due_at > time:
                continue
            result.append({"id": row["id"], "revision": row["revision"], "direction": direction, "batch": row["batch"],
                           "title": row["title"], "due_at": due_at, "new": timing is None and key not in started})
    return sorted(result, key=lambda row: row["due_at"])


def start(db, ident, direction, mode, timezone_offset, revision=None):
    item = _read(db, ident)
    if (item["state"] not in ("quick", "active") or direction not in directions(item)
            or (revision is not None and revision != item["revision"])):
        raise ToolError("E_RECALL_UNAVAILABLE", "当前记忆项不可回忆")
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
            raise ToolError("E_RECALL_UNAVAILABLE", "记忆项还未到期或已停止")
        introduced = int(timing is None)
    previous = db.execute("SELECT id,assistance,mode FROM recall_event WHERE item_id=? AND revision=? AND direction=? "
                          "AND status='open' ORDER BY rowid LIMIT 1", slug).fetchone()
    if previous and previous["mode"] != mode:
        supersede_open_recall(db, previous["id"])
        previous = None
    if previous:
        event_id = previous["id"]
        mode = previous["mode"]
    else:
        event_id = uuid4().hex
        db.execute( "INSERT INTO recall_event (id,item_id,revision,direction,mode,started_at,timezone_offset,exposed_at,introduced) "
                   "VALUES (?,?,?,?,?,?,?,?,?)", (event_id, *slug, mode, stamp(current), timezone_offset,
                                                  stamp(current), introduced))
    return _recall_prompt(item, event_id, direction, mode, previous["assistance"] if previous else "none")


def _recall_prompt(item, event_id, direction, mode, assistance):
    return {"event_id": event_id, "prompt": item["front" if direction == "forward" else "back"],
            "mode": mode, "assistance": assistance,
            "card_label": " · ".join(filter(None, (item["title"], item["tag"], item["id"][-6:])))}


def require_available(db, item, direction, current):
    time = stamp(current)
    if (item["snooze_until"] or "") > time or is_blocked(db, f"memory:{item['id']}:{direction}", time):
        raise ToolError("E_RECALL_UNAVAILABLE", "这项回忆已暂停或延后")


def lately_revealed(db, item, direction):
    current = now()
    since, until = stamp(current - RECENT_REVEAL_WINDOW), stamp(current)
    # The reverse prompt shows the very answer tested by the forward direction, and vice versa.
    if item["kind"] == "bidirectional" and db.execute(
            "SELECT 1 FROM recall_event WHERE item_id=? AND revision=? AND direction<>? AND started_at BETWEEN ? AND ? LIMIT 1",
            (item["id"], item["revision"], direction, since, until)).fetchone():
        return True
    rows = recently_exposed_cards(db, since, until)
    for row in rows:
        kind = "strict" if "strict" in (row["kind"], item["kind"]) else item["kind"]
        if matches(row["front"], item["front"], kind) and matches(row["back"], item["back"], kind):
            return True
    return False


def _open_recall(db, ident):
    event = db.execute("SELECT * FROM recall_event WHERE id=?", (ident,)).fetchone()
    if not event:
        raise ToolError("E_NOTFOUND", "回忆记录不存在")
    item = _read(db, event["item_id"])
    if item["revision"] != event["revision"] or item["state"] not in ("quick", "active"):
        raise ToolError("E_RECALL_UNAVAILABLE", "记忆项已更新或不可回忆")
    if event["status"] != "open":
        raise ToolError("E_RECALL_UNAVAILABLE", "回忆已经提交或轮次已有更新")
    require_available(db, item, event["direction"], now())
    return event, item


def current_recall(db, ident):
    event, item = _open_recall(db, ident)
    return _recall_prompt(item, ident, event["direction"], event["mode"], event["assistance"])


def evidence(db, ident, action, args):
    if action == "abandon":
        supersede_open_recall(db, ident)
        return {"abandoned": True}
    event, item = _open_recall(db, ident)
    if db.execute("SELECT 1 FROM recall_event WHERE item_id=? AND revision=? AND direction=? AND verdict='pending'",
                  (item["id"], item["revision"], event["direction"])).fetchone():
        raise ToolError("E_CONFLICT", "此记忆项仍有待复核的作答")
    correct = item["back" if event["direction"] == "forward" else "front"]
    if action in ("hint", "reveal"):
        if action == "hint" and not item["hint"]:
            return {"hint": None}
        db.execute("UPDATE recall_event SET assistance=?,exposed_at=? WHERE id=?",
                   ("reveal" if event["assistance"] == "reveal" else action, stamp(now()), ident))
        if action == "reveal":
            mark_answer_shown(db, ident, stamp(now()))
        return {"hint": item["hint"]} if action == "hint" else {"answer": correct}
    answer = args.get("answer", "").strip()
    if action != "skip" and not answer:
        raise ToolError("E_SCHEMA", "请填写回忆答案，或明确选择跳过")
    prior_reveal = action != "skip" and event["assistance"] == "none" and lately_revealed(db, item, event["direction"])
    if action == "skip":
        answer = ""
        verdict = "skipped"
    elif event["assistance"] != "none" or (prior_reveal and (item["kind"] == "open" or matches(answer, correct, item["kind"]))):
        verdict = "assisted"
    elif item["kind"] == "open":
        verdict = "pending"
    else:
        verdict = "correct" if matches(answer, correct, item["kind"]) else "miss"
    result = _finish(db, event, verdict, answer, "exact" if verdict in ("correct", "miss") else "recorded",
                     reveal=correct if verdict not in ("pending", "skipped") else None)
    return {**result, "recent_answer_exposure": True} if prior_reveal else result


def review_details(db, ident):
    event = db.execute("SELECT e.answer,e.direction,c.front,c.back FROM recall_event e "
                       "JOIN memory_content c ON c.item_id=e.item_id AND c.revision=e.revision "
                       "JOIN memory_item i ON i.id=e.item_id AND i.revision=e.revision "
                       "WHERE e.id=? AND e.verdict='pending' AND i.state<>'archived'", (ident,)).fetchone()
    if not event:
        raise ToolError("E_NOTFOUND", "没有待复核的回忆")
    db.execute("UPDATE recall_event SET exposed_at=? WHERE id=?", (stamp(now()), ident))
    mark_answer_shown(db, ident, stamp(now()))
    forward = event["direction"] == "forward"
    return {"prompt": event["front" if forward else "back"],
            "reference": event["back" if forward else "front"], "submitted": event["answer"]}


def review(db, ident, verdict, reference="self_review"):
    event, _ = pending_review(db, ident)
    return _finish(db, event, verdict, event["answer"], reference if verdict != "inconclusive" else "recorded")


def record_contact(db, ident, revision, channel):
    record_course_contact(db, ident, revision, channel)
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
        mark_answer_shown(db, event["id"], stamp(current))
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
    revisions = {row["id"]: (row["revision"], row["state"], row["merged_into"]) for row in item_revisions(db, batch)}
    active = {ident: record[0] for ident, record in revisions.items() if record[1] != "archived" and not record[2]}
    recent = ("SELECT id,item_id,revision,direction,mode,verdict,assistance,elapsed_s,assurance,started_at,submitted_at,"
              "evaluated_at,scheduled_at,retention_s,exposed_at,contact_source FROM recall_event" + filters)
    history = [{**dict(row), "reviewable": row["verdict"] == "pending" and active.get(row["item_id"]) == row["revision"]}
               for row in db.execute(ancestors + recent + " ORDER BY rowid DESC LIMIT 300", params)]
    history_items = {row["item_id"] for row in history}
    pending = [{**dict(row), "reviewable": True} for row in db.execute(
        ancestors + recent + (" AND " if filters else " WHERE ") + "verdict='pending' ORDER BY rowid", params)
        if active.get(row["item_id"]) == row["revision"]]
    covered, first, independent = set(), set(), set()
    historical_count = legacy_count = archived_count = 0
    rates = {key: {"correct": 0, "measured": 0} for key in ("immediate", "first_recall", "24h", "7d", "30d", "90d")}
    def measure(key, verdict):
        rates[key]["measured"] += 1
        rates[key]["correct"] += verdict == "correct"

    records.row_factory = None
    for item, revision, direction, mode, verdict, has_elapsed, assurance, scheduled, duration in records:
        if active.get(item) != revision:
            item_version = revisions.get(item)
            if item_version and item_version == (revision, "archived", None):
                archived_count += 1
            else:
                historical_count += 1
            continue
        if verdict not in (None, "skipped", "superseded"):
            covered.add(item)
        if has_elapsed and duration is None:
            legacy_count += 1
        if verdict not in ("correct", "miss") or assurance in ("self_review", "recorded"):
            continue
        independent.add(item)
        trial = (item, direction)
        if trial not in first:
            first.add(trial)
            measure("first_recall", verdict)
        if mode != "long":
            measure("immediate", verdict)
        elif duration is not None and scheduled and duration >= 86400:
            bucket = "24h" if duration < 604800 else "7d" if duration < 2592000 else "30d" if duration < 7776000 else "90d"
            measure(bucket, verdict)
    return {"total": len(active), "covered": len(covered), "uncovered": len(active) - len(covered),
            **rates, "independent_coverage": len(independent), "merged_historical_events": historical_count,
            "event_labels": {row["id"]: {"title": row["title"], "current_revision": row["revision"],
                                        "archived": row["state"] == "archived", "merged": bool(row["merged_into"])}
                             for row in db.execute(ancestors + "SELECT id,title,revision,state,merged_into FROM memory_item"
                                                   + (" WHERE id IN (SELECT id FROM selected)" if batch else ""), params)
                             if row["id"] in history_items},
            "archived_current_events": archived_count,
            "legacy_timed_records": legacy_count, "predicted": None, "events": history[::-1], "pending_reviews": pending}
