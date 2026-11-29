"""Workspace-local references connecting inquiry, courses and memory."""

import re
import unicodedata

from coach import Coach
from errors import ToolError
from storage.common import _json, _load, content_digest, nid, now
from .goals import open_goal
from .requirements import require_current_plan
from . import domain


def get(db, ident):
    row = db.execute("SELECT * FROM knowledge_note WHERE id=?", (ident,)).fetchone()
    if not row:
        raise ToolError("E_NOTFOUND", "该知识节点不存在")
    return dict(row)


RELATIONS = ("followup", "explanation", "prerequisite", "counterexample", "application")


def memory_basis(db, ident, revision=None):
    row = db.execute(
        "SELECT i.id AS memory_id,c.revision,c.front,c.back,c.kind,c.tag,i.source FROM memory_item i "
        "JOIN memory_content c ON c.item_id=i.id AND c.revision=COALESCE(?,i.revision) WHERE i.id=?",
        (revision, ident)).fetchone()
    if not row:
        raise ToolError("E_NOTFOUND", "该记忆项或内容版本不存在")
    data = dict(row)
    data["source"] = _load(data["source"], {})
    return {**data, "source_digest": content_digest(data)}


def record(db, question, answer, *, parent_id=None, basis=None, generation=None, relation=None):
    if parent_id:
        get(db, parent_id)
    ident = nid("kn")
    db.execute("INSERT INTO knowledge_note (id,parent_id,memory_id,question,answer,created_at,memory_basis,generation,relation) "
               "VALUES (?,?,?,?,?,?,?,?,?)", (ident, parent_id, basis["memory_id"] if basis else None, question, answer, now(),
               _json(basis) if basis else None, _json(generation) if generation else None, relation))
    return ident


def list_notes(db, args):
    params = [int(args.get("include_archived", False))]
    filters = ["(? OR archived=0)"]
    if args.get("parent_id"):
        get(db, args["parent_id"])
        filters.append("parent_id=?")
        params.append(args["parent_id"])
    if query := args.get("query", "").strip():
        filters.append("(instr(lower(question),lower(?))>0 OR instr(lower(answer),lower(?))>0)")
        params.extend((query, query))
    if args.get("before_id"):
        filters.append("rowid < (SELECT rowid FROM knowledge_note WHERE id=?)")
        params.append(args["before_id"])
    count = args.get("limit", 25)
    rows = [dict(row) for row in db.execute(
        f"SELECT id,parent_id,memory_id,question,created_at,archived,relation FROM knowledge_note WHERE {' AND '.join(filters)} "
        "ORDER BY rowid DESC LIMIT ?", (*params, count+1))]
    return {"nodes": rows[:count], "next": rows[count-1]["id"] if len(rows) > count else None}


def detail(db, ident):
    entry = get(db, ident)
    courses = [dict(row) for row in db.execute(
        "SELECT s.id,s.title,s.stage FROM knowledge_course c JOIN session s ON s.id=c.session_id "
        "WHERE c.note_id=? ORDER BY c.rowid DESC", (ident,))]
    memory = [dict(row) for row in db.execute(
        "SELECT i.id,i.batch,i.state,i.revision,c.front FROM memory_item i JOIN memory_content c ON i.id=c.item_id "
        "AND i.revision=c.revision WHERE json_extract(i.source,'$.knowledge_id')=? OR i.id=? "
        "ORDER BY i.rowid DESC LIMIT 25", (ident, entry["memory_id"]))]
    basis = _load(entry.pop("memory_basis"), None)
    generation = _load(entry.pop("generation"), None)
    current = next((card for card in memory if card["id"] == entry["memory_id"]), None)
    if basis:
        basis["current"] = bool(current and current["revision"] == basis["revision"])
    return {"note": {**entry, "source_status": "unverified_model", "memory_basis": basis,
                     "generation": generation}, "courses": courses, "memory": memory}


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


def _terms(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    words = set(re.findall(r"[a-z][a-z0-9+]{2,}", text))
    words.difference_update({"the", "and", "for", "learn", "with", "using", "how", "practice", "from"})
    for segment in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(a+b for a,b in zip(segment, segment[1:]))
    words.difference_update({"学习", "掌握", "基础", "如何", "练习", "使用", "理解", "应用", "方法"})
    return words


def reuse_candidates(store, sid, goal, target_nodes=()):
    """Find prior assessed skills as hints for fresh assessment."""
    targets = [_terms(value) for value in (goal, *target_nodes)]
    ranked = []
    rows = store.main.execute(
        "SELECT p.session_id,p.id,p.version,p.spec FROM path p JOIN goal g ON g.session_id=p.session_id "
        "WHERE p.status='active' AND p.session_id<>? ORDER BY p.rowid DESC LIMIT 24", (sid,)).fetchall()
    coach = Coach(store)
    for row in rows:
        spec = _load(row["spec"], {})
        matches = []
        for node in spec["nodes"]:
            terms = _terms(node["name"])
            shared = max((terms & target for target in targets), key=len, default=set())
            if shared and len(shared) / len(terms) >= 0.34:
                matches.append((len(shared), sorted(shared), node))
        if not matches:
            continue
        try:
            require_current_plan(store, row["session_id"], spec)
        except ToolError as error:
            if error.code != "E_CONFLICT":
                raise
            continue
        evidence = coach.mastery(row["session_id"], spec)
        for score, shared, node in matches:
            state = evidence.get(node["code"], {})
            level = state.get("status")
            if level not in ("independent", "delayed", "transfer") and not state.get("professional_evidence"):
                continue
            ranked.append((score, {"course_id": row["session_id"], "path_version": row["version"],
                                   "node_code": node["code"], "ability": node["name"][:120],
                                   "source_status": level, "matched_terms": shared[:8],
                                   "professional_evidence": bool(state.get("professional_evidence")),
                                   "assessment_required": True}))
    return [item for _, item in sorted(ranked, key=lambda pair: -pair[0])[:6]]
