"""Public projections and transitions for optional media activities and independent papers."""
from datetime import datetime, timedelta
import json

from errors import ToolError
from learning_core.teaching import get_lesson
from learning_contracts.studio import ROUTES, READ_ONLY
from storage import exam_records as records
from storage.common import nid, now
from . import exam_bank, video_resources as video
from .course import _method_target


def guard(store, route):
    records.guard(store.main, route.startswith("exam/") or route == "learning/state")


def deadline(p):
    minutes = p["items"][0].get("duration_minutes", 0)
    if minutes and p["started_at"]:
        return datetime.fromisoformat(p["started_at"]) + timedelta(minutes=minutes)
    return None


def project(p):
    if not p:
        return None
    out = {k: p[k] for k in ("id", "session_id", "path_id", "node_code", "track", "status",
                              "revision", "created_at", "started_at", "ended_at", "independent")}
    out["count"] = len(p["items"])
    out["deadline"] = deadline(p).isoformat() if deadline(p) else None
    out["duration_minutes"] = p["items"][0].get("duration_minutes", 0)
    out["purpose"] = "node" if all(i.get("node_bound") for i in p["items"]) else "specialty"
    out["objectives"] = [i["objective"] for i in p["items"]]
    if p["status"] == "active":
        out["items"] = [{"id": i["id"], "prompt": i["prompt"], "answer": p["answers"].get(i["id"], "")}
                        for i in p["items"]]
    if p["status"] == "scored":
        out["reviews"] = p["reviews"] + [
            {"item_id": item["id"], "action": "void", "source": "release_review", "reason": reason}
            for item in p["items"] if (reason := exam_bank.retirement(item))]
        void = {r["item_id"] for r in out["reviews"] if r["action"] == "void"}
        out["score"] = exam_bank.grade(p["items"], p["answers"], void)
    return out


def exam(store, route, args):
    db = store.main
    node_tracks = []
    if route == "exam/state":
        if args.get("node_code") and args.get("session_id"):
            _, node, _ = _method_target(store, args["session_id"], args["node_code"])
            node_tracks = exam_bank.eligible_tracks(node)
        p = records.paper(db, args["paper_id"]) if args.get("paper_id") else records.latest(db, args.get("session_id"))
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
        if route == "exam/start" and p["status"] == "prepared":
            active, _, _ = _method_target(store, p["session_id"], p["node_code"])
            if active["id"] != p["path_id"]:
                raise ToolError("E_CONFLICT", "学习路径已修改，请中止旧卷并重新组卷")
            p.update(status="active", started_at=datetime.now().astimezone().isoformat(timespec="seconds"))
        elif route in ("exam/save", "exam/submit") and p["status"] == "active":
            answers = {a["id"]: a["answer"] for a in args["answers"]}
            if len(answers) != len(args["answers"]) or not set(answers) <= ids:
                raise ToolError("E_SCHEMA", "答案必须对应本卷唯一题号")
            cutoff = deadline(p)
            if cutoff and datetime.now(cutoff.tzinfo) >= cutoff:
                if route == "exam/save":
                    raise ToolError("E_CONFLICT", "测评时间已到，请交卷以核对最后一次保存的答案")
            else:
                p["answers"] = answers
            if route == "exam/submit":
                p.update(status="scored", ended_at=now(), independent=int(args["independent"]))
        elif route == "exam/abort" and p["status"] in ("prepared", "active"):
            p.update(status="aborted", ended_at=now())
        elif route == "exam/appeal" and p["status"] == "scored" and args["item_id"] in ids:
            p["reviews"].append({"action": "appeal", "at": now(), "item_id": args["item_id"], "reason": args["reason"]})
        else:
            raise ToolError("E_CONFLICT", "当前试卷状态不支持此操作")
        records.update(db, p)
        p = records.paper(db, p["id"])
    # Viewing historical feedback must not bypass a different paper's independent mode.
    if p and p["status"] == "scored":
        records.guard(db, False)
    return {"paper": project(p), "tracks": exam_bank.TRACKS, "node_tracks": node_tracks}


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
        if args["action"] == "watched":
            entry = entries[args["resource_id"]]
            if not video.public_entry(entry, checks.get(entry["id"], entry["check"]))["url"]:
                raise ToolError("E_CONFLICT", "请先核验视频链接")
        if args["action"] == "recall" and args.get("activity_revision"):
            target = {"session_id": sid, "node_code": code}
            step = get_lesson(store, {**target, "activity": {"action": "view"}})["activity"]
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
