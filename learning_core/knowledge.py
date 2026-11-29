"""Workspace-local references connecting inquiry, courses and memory."""

from coach import Coach
from errors import ToolError
from storage.common import nid, now
from .goals import open_goal
from . import domain


def get(db, ident):
    row = db.execute("SELECT * FROM knowledge_note WHERE id=?", (ident,)).fetchone()
    if not row:
        raise ToolError("E_NOTFOUND", "该知识节点不存在")
    return dict(row)


def record(db, question, answer, *, parent_id=None, memory_id=None):
    if parent_id:
        get(db, parent_id)
    if memory_id and not db.execute("SELECT 1 FROM memory_item WHERE id=?", (memory_id,)).fetchone():
        raise ToolError("E_NOTFOUND", "该记忆项不存在")
    ident = nid("kn")
    db.execute("INSERT INTO knowledge_note (id,parent_id,memory_id,question,answer,created_at) VALUES (?,?,?,?,?,?)",
               (ident, parent_id, memory_id, question, answer, now()))
    return ident


def list_notes(db, args):
    params = [int(args.get("include_archived", False))]
    filters = ["(? OR archived=0)"]
    if args.get("parent_id"):
        get(db, args["parent_id"])
        filters.append("parent_id=?")
        params.append(args["parent_id"])
    if args.get("before_id"):
        filters.append("rowid < (SELECT rowid FROM knowledge_note WHERE id=?)")
        params.append(args["before_id"])
    count = args.get("limit", 25)
    rows = [dict(row) for row in db.execute(
        f"SELECT id,parent_id,memory_id,question,created_at,archived FROM knowledge_note WHERE {' AND '.join(filters)} "
        "ORDER BY rowid DESC LIMIT ?", (*params, count+1))]
    return {"nodes": rows[:count], "next": rows[count-1]["id"] if len(rows) > count else None}


def detail(db, ident):
    entry = get(db, ident)
    courses = [dict(row) for row in db.execute(
        "SELECT s.id,s.title,s.stage FROM knowledge_course c JOIN session s ON s.id=c.session_id "
        "WHERE c.note_id=? ORDER BY c.rowid DESC", (ident,))]
    memory = [dict(row) for row in db.execute(
        "SELECT i.id,i.batch,i.state,c.front FROM memory_item i JOIN memory_content c ON i.id=c.item_id "
        "AND i.revision=c.revision WHERE json_extract(i.source,'$.knowledge_id')=? OR i.id=? "
        "ORDER BY i.rowid DESC LIMIT 25", (ident, entry["memory_id"]))]
    return {"note": {**entry, "source_status": "unverified_model"}, "courses": courses, "memory": memory}


def to_course(store, args):
    note = get(store.main, args["id"])
    sid = args.get("session_id")
    if sid:
        if not store.get_session(sid):
            raise ToolError("E_NOTFOUND", "该学习会话不存在")
        opened = {"session_id": sid}
    else:
        opened = open_goal(store, {"raw_goal": args.get("goal", note["question"])})
        sid = opened["session_id"]
    store.main.execute("INSERT OR IGNORE INTO knowledge_course (note_id,session_id) VALUES (?,?)", (note["id"], sid))
    return opened


def course_context(db, sid):
    return [{**dict(row), "source_status": "unverified_model"} for row in db.execute(
        "SELECT n.id,n.question,substr(n.answer,1,1800) AS answer FROM knowledge_course c "
        "JOIN knowledge_note n ON n.id=c.note_id WHERE c.session_id=? AND n.archived=0 ORDER BY c.rowid DESC LIMIT 5",
        (sid,))]


def profile(store, limit, before=None):
    coach = Coach(store)
    db = store.main
    upper = "AND s.rowid<(SELECT rowid FROM session WHERE id=?)" if before else ""
    rows = db.execute("SELECT s.id,s.title FROM session s WHERE EXISTS "
                      "(SELECT 1 FROM path p WHERE p.session_id=s.id AND p.status='active') " + upper +
                      " ORDER BY s.rowid DESC LIMIT ?", (before, limit+1) if before else (limit+1,)).fetchall()
    result = []
    for row in rows[:limit]:
        sid = row["id"]
        path, goal = store.path_active(sid), store.goal_get(sid)
        if not goal:
            continue
        confirmed = domain.confirmed_profile(store, sid, goal)
        strategies = domain.strategies(store, sid, goal, path["spec"]["nodes"])
        competency = coach.mastery(sid, path["spec"])
        nodes = [{ "code": node["code"], "title": node["name"], "domains": strategies[node["code"]]["domains"],
                   "status": competency.get(node["code"], {}).get("status", "unassessed"),
                   "assurance": competency.get(node["code"], {}).get("assurance", []),
                   "independent_tasks": competency.get(node["code"], {}).get("independent_tasks", 0),
                   "professional_evidence": competency.get(node["code"], {}).get("professional_evidence")}
                 for node in path["spec"]["nodes"]]
        observations = db.execute("SELECT COUNT(*) FROM practice_observation o JOIN practice_slot t ON o.slot_id=t.id "
                                  "JOIN practice_cycle c ON t.cycle_id=c.id JOIN practice_plan p ON c.plan_id=p.id "
                                  "WHERE json_extract(p.source,'$.session_id')=?", (sid,)).fetchone()[0]
        result.append({"session_id": sid, "title": row["title"], "domains": confirmed["domains"],
                       "self_report": {"level": confirmed["level"], "subjects": confirmed.get("subjects", []),
                                       "source": "learner_statement" if confirmed.get("profile_id") else "goal_inference"},
                       "observations": observations, "nodes": nodes})
    return {"courses": result, "next": rows[limit-1]["id"] if len(rows) > limit else None}
