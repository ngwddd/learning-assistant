"""Public projections and transitions for optional media activities and independent papers."""
from datetime import datetime, timedelta, timezone
import json

from errors import ToolError
from learning_clock import parse_iso
from learning_core.teaching import get_lesson
from learning_contracts.studio import ROUTES, READ_ONLY
from storage import exam_records as records
from storage.common import nid, now, transaction
from . import exam_bank, video_resources as video
from .course import _method_target


def guard(store, route):
    records.guard(store.main, route.startswith("exam/") or route == "learning/state")


def exam_now():
    return datetime.now(timezone.utc)


def exam_event_time(p):
    instant = exam_now()
    for key in ("created_at", "started_at"):
        previous = p.get(key)
        if previous:
            stamp = parse_iso(previous)
            if stamp.tzinfo:
                instant = max(instant, stamp)
    return instant.isoformat(timespec="milliseconds")


def deadline(p):
    minutes = p["items"][0].get("duration_minutes", 0)
    if minutes and p["started_at"]:
        # Releases before 0.3 also wrote local wall timestamps without an offset.
        return parse_iso(p["started_at"]).astimezone(timezone.utc) + timedelta(minutes=minutes)
    return None


def project(p):
    if not p:
        return None
    out = {k: p[k] for k in ("id", "session_id", "path_id", "node_code", "track", "status",
                              "revision", "created_at", "started_at", "ended_at", "independent")}
    out["count"] = len(p["items"])
    cutoff = deadline(p)
    out["deadline"] = cutoff.isoformat() if cutoff else None
    out["duration_minutes"] = p["items"][0].get("duration_minutes", 0)
    out["purpose"] = "node" if all(i.get("node_bound") for i in p["items"]) else "specialty"
    out["objectives"] = [i["objective"] for i in p["items"]]
    if p["status"] == "active":
        if cutoff:
            sampled = exam_now()
            out["server_time"] = sampled.isoformat(timespec="milliseconds")
            out["expired"] = sampled >= cutoff
        out["items"] = [{"id": i["id"], "prompt": i["prompt"], "answer": p["answers"].get(i["id"], "")}
                        for i in p["items"]]
    if p["status"] == "scored":
        out["reviews"] = p["reviews"]
        out["score"], void = exam_bank.effective_grade(p["items"], p["answers"], out["reviews"])
        if void:
            original = exam_bank.grade(p["items"], p["answers"], set())
            out["original_score"] = {key: original[key] for key in ("correct", "possible")}
    return out


def exam(store, route, args):
    db = store.main
    if route == "exam/history":
        records.guard(db, False)
        rows = db.execute("SELECT p.id,p.session_id,p.node_code,p.track,p.ended_at,s.title,p.items,p.answers,p.reviews "
                          "FROM exam_paper p JOIN session s ON s.id=p.session_id "
                          "WHERE p.status='scored' AND (? IS NULL OR p.rowid < "
                          "(SELECT rowid FROM exam_paper WHERE status='scored' AND id=?)) "
                          "ORDER BY p.rowid DESC LIMIT 21", (args.get("before_id"), args.get("before_id"))).fetchall()
        history = []
        for row in rows[:20]:
            result = dict(row)
            items, answers, reviews = (json.loads(result.pop(key)) for key in ("items", "answers", "reviews"))
            score, _ = exam_bank.effective_grade(items, answers, reviews)
            history.append({**result, "subject": exam_bank.TRACKS[row["track"]],
                            "purpose": "node" if all(item.get("node_bound") for item in items) else "specialty",
                            "correct": score["correct"], "possible": score["possible"]})
        return {"papers": history, "next": rows[19]["id"] if len(rows) > 20 else None}
    node_tracks = []
    choices = None
    if route == "exam/state":
        if args.get("node_code") and args.get("session_id"):
            _, node, _ = _method_target(store, args["session_id"], args["node_code"])
            node_tracks = exam_bank.eligible_tracks(node)
        p = records.paper(db, args["paper_id"]) if args.get("paper_id") else records.latest(db, args.get("session_id"), args.get("node_code"))
        if p:
            if p["status"] == "scored":
                records.guard(db, False)
            if exam_bank.retirement_log():
                with transaction(db, immediate=True):
                    records.apply_retirements(db, p, exam_bank.retirement)
        if args.get("include_choices") and args.get("node_code") and args.get("session_id"):
            choices = {}
            practiced = {exam_bank.fingerprint(prompt) for prompt in records.practice_prompts(db)}
            for track in exam_bank.TRACKS:
                _, _, fingerprints = records.exposure(db, track, include_practice=False)
                candidates = exam_bank.candidate_groups(track, [], fingerprints | practiced)
                bound = {family: group for family, group in candidates.items()
                         if exam_bank.objective_matches(node, group[0]["objective"],
                                                       exam_bank.OBJECTIVE_ALIASES.get(family, ()))}
                choices[track] = {"specialty": exam_bank.available_sizes(candidates),
                                  "node": exam_bank.available_sizes(bound, bound=True)}
    elif route == "exam/prepare":
        path, node, _ = _method_target(store, args["session_id"], args["node_code"])
        if records.latest(db):
            raise ToolError("E_CONFLICT", "请先完成或中止当前试卷")
        track = args["track"]
        bound = node if args.get("purpose") == "node" else None
        items = exam_bank.freeze(track, *records.exposure(db, track), node=bound, size=args.get("size", 3))
        for item in items:
            item["node_bound"] = bound is not None
            item["duration_minutes"] = args.get("duration_minutes", 0)
        ident = nid("exam")
        records.insert(db, (ident, args["session_id"], path["id"], args["node_code"], track, now(), items))
        p = records.paper(db, ident)
    else:
        p = records.paper(db, args["paper_id"])
        ids = {i["id"] for i in p["items"]}
        if "revision" in args and args["revision"] != p["revision"]:
            raise ToolError("E_CONFLICT", "试卷已更新，请重新打开最新草稿")
        if route == "exam/start" and p["status"] == "active":
            return {"paper": project(p), "tracks": exam_bank.TRACKS, "node_tracks": node_tracks}
        if route == "exam/start" and p["status"] == "prepared":
            active, _, _ = _method_target(store, p["session_id"], p["node_code"])
            if active["id"] != p["path_id"]:
                raise ToolError("E_CONFLICT", "学习路径已修改，请中止旧卷并重新组卷")
            if any(r["action"] == "void" for r in p["reviews"]) or any(exam_bank.retirement(i) for i in p["items"]):
                raise ToolError("E_CONFLICT", "卷中有题目已退役，请中止并重新组卷")
            p.update(status="active", started_at=exam_event_time(p))
        elif route in ("exam/save", "exam/submit") and p["status"] == "active":
            answers = {a["id"]: a["answer"] for a in args["answers"]}
            if len(answers) != len(args["answers"]) or not set(answers) <= ids:
                raise ToolError("E_SCHEMA", "答案必须对应本卷唯一题号")
            cutoff = deadline(p)
            expired = cutoff is not None and exam_now() >= cutoff
            if expired and (route == "exam/save" or args.get("use_saved") is False):
                raise ToolError("E_CONFLICT", "测评时间已到，请交卷以核对最后一次保存的答案")
            if not expired and not args.get("use_saved", False):
                p["answers"] = answers
            if route == "exam/submit":
                if not expired and not any(value.strip() for value in p["answers"].values()) and not args.get("confirm_blank"):
                    raise ToolError("E_CONFLICT", "试卷尚未作答，交空卷前请明确确认")
                p.update(status="scored", ended_at=exam_event_time(p),
                         independent=int(args["independent"]) if "independent" in args else None)
        elif route == "exam/abort" and p["status"] in ("prepared", "active"):
            p.update(status="aborted", ended_at=exam_event_time(p))
        elif route == "exam/appeal" and p["status"] == "scored" and args["item_id"] in ids:
            appeal = {"action": "appeal", "item_id": args["item_id"], "reason": args["reason"].strip()}
            if not any(all(review.get(key) == value for key, value in appeal.items()) for review in p["reviews"]):
                p["reviews"].append({**appeal, "at": now()})
        else:
            raise ToolError("E_CONFLICT", "当前试卷状态不支持此操作")
        records.update(db, p)
        records.apply_retirements(db, p, exam_bank.retirement)
    # Viewing historical feedback must not bypass a different paper's independent mode.
    if p and p["status"] == "scored":
        records.guard(db, False)
    result = {"paper": project(p), "tracks": exam_bank.TRACKS, "node_tracks": node_tracks}
    if choices is not None:
        result["choices"] = choices
    return result


def media(store, route, args, checked=None, advance=None):
    sid, code = args["session_id"], args["node_code"]
    path, node, _ = _method_target(store, sid, code)
    entries = video.catalog()
    if "resource_id" in args and args["resource_id"] not in entries:
        raise ToolError("E_NOTFOUND", "资源未收录")
    checks, activities = {}, []
    for row in store.main.execute("SELECT kind,body FROM eval WHERE session_id=? AND kind IN "
                                  "('video_check','video_activity') ORDER BY rowid", (sid,)):
        body = json.loads(row["body"])
        if row["kind"] == "video_check":
            checks[body["resource_id"]] = body["check"]
        elif body["path_id"] == path["id"] and body["node_code"] == code:
            activities.append(body)
    if route == "media/check":
        if checked is None:
            raise ValueError("Missing resource verification")
        checks[args["resource_id"]] = checked
        store._insert_eval(sid, "video_check", {"resource_id": args["resource_id"], "check": checked})
    elif route == "media/record":
        if args["path_id"] != path["id"]:
            raise ToolError("E_CONFLICT", "学习路径已变化，请重新打开资源")
        if args["action"] == "recall" and not args.get("answer", "").strip():
            raise ToolError("E_SCHEMA", "请先写下自己的回忆")
        if args["action"] in ("opened", "watched"):
            entry = entries[args["resource_id"]]
            if not video.public_entry(entry, checks.get(entry["id"], entry["check"]))["url"]:
                raise ToolError("E_CONFLICT", "请先核验视频链接")
        if args["action"] == "recall" and args.get("activity_revision"):
            target = {"session_id": sid, "node_code": code}
            step = get_lesson(store, {**target, "activity": {"action": "view"}}, record_view=False)["activity"]
            if step["kind"] != "text_lesson" or not video.matches(entries[args["resource_id"]], node):
                raise ToolError("E_CONFLICT", "当前教学步骤或视频目标已变化")
            if advance:
                advance(store)
            else:
                get_lesson(store, {**target, "activity": {"action": "recall", "answer": args["answer"],
                                                          "revision": args["activity_revision"]}})
        body = {k: v for k, v in args.items() if k not in ("session_id", "activity_revision")}
        body["at"] = now()
        store._insert_eval(sid, "video_activity", body)
        activities.append(body)
    resources = [{**video.public_entry(e, checks.get(k, e["check"])), "matches": video.matches(e, node)}
                 for k, e in entries.items()]
    return {"path_id": path["id"], "objective": node["name"], "resources": resources, "activities": activities[-20:]}


def execute(store, route, args):
    return exam(store, route, args) if route.startswith("exam/") else media(store, route, args)
