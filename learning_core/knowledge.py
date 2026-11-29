"""Workspace-local references connecting inquiry, courses and memory."""

import re
import unicodedata

from coach import Coach
from errors import ToolError
from storage.common import _json, _load, content_digest, nid, now
from .goals import open_goal
from .requirements import need_session, require_current_plan
from .retention import record_contact, record_source_contact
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
    if basis:
        current = db.execute("SELECT revision FROM memory_item WHERE id=?", (entry["memory_id"],)).fetchone()
        basis["current"] = bool(current and current[0] == basis["revision"])
    return {"note": {**entry, "source_status": "unverified_model", "memory_basis": basis,
                     "generation": generation}, "courses": courses, "memory": memory}


def open_note(db, ident):
    result = detail(db, ident)
    basis = result["note"]["memory_basis"]
    if basis:
        record_contact(db, basis["memory_id"], basis["revision"], "knowledge")
    record_source_contact(db, "knowledge", knowledge_id=ident)
    return result


def preferences(db):
    row = db.execute("SELECT style,minutes,updated_at FROM learner_preference WHERE id=1").fetchone()
    return dict(row) if row else {"style": "balanced", "minutes": None, "updated_at": None}


def set_preferences(db, args):
    db.execute("INSERT INTO learner_preference VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET "
               "style=excluded.style,minutes=excluded.minutes,updated_at=excluded.updated_at",
               (args["style"], args.get("minutes"), now()))
    return preferences(db)


def save_material(db, args):
    ident = args.get("id")
    digest = content_digest(args["content"])
    if ident:
        row = db.execute("SELECT revision,archived FROM learner_material WHERE id=?", (ident,)).fetchone()
        if not row:
            raise ToolError("E_NOTFOUND", "资料不存在")
        if row["archived"] or row["revision"] != args.get("base_revision"):
            raise ToolError("E_CONFLICT", "资料已归档或版本已更改，请重新打开")
        revision = row["revision"] + 1
        db.execute("UPDATE learner_material SET title=?,revision=? WHERE id=?", (args["title"], revision, ident))
    else:
        ident, revision = nid("mat"), 1
        db.execute("INSERT INTO learner_material (id,title,revision) VALUES (?,?,?)", (ident, args["title"], revision))
    db.execute("INSERT INTO learner_material_content (material_id,revision,content,digest,title) VALUES (?,?,?,?,?)",
               (ident, revision, args["content"], digest, args["title"]))
    return {"id": ident, "revision": revision, "digest": digest}


def library(db, include_archived=False, before_id=None):
    rows = [dict(row) for row in db.execute(
        "SELECT id,title,revision,archived FROM learner_material WHERE (? OR archived=0) "
        "AND (? IS NULL OR rowid < (SELECT rowid FROM learner_material WHERE id=?)) ORDER BY rowid DESC LIMIT 51",
        (include_archived, before_id, before_id))]
    return {"items": rows[:50], "next": rows[49]["id"] if len(rows) > 50 else None}


def read_material(db, ident, revision=None, *, for_planning=False):
    row = db.execute("SELECT m.id,m.revision AS current_revision,m.archived,c.title AS saved_title,"
                     "m.title AS current_title,c.revision,c.content,c.digest "
                     "FROM learner_material m JOIN learner_material_content c ON c.material_id=m.id "
                     "AND c.revision=COALESCE(?,m.revision) WHERE m.id=?", (revision, ident)).fetchone()
    if not row:
        raise ToolError("E_NOTFOUND", "资料不存在")
    if for_planning and row["archived"]:
        raise ToolError("E_CONFLICT", "引用资料已归档，请重新选择")
    data = dict(row)
    data["title"] = data.pop("saved_title") or (data["current_title"] if data["revision"] == data["current_revision"] else None)
    data.pop("current_title")
    return data


def material_versions(db, ident):
    read_material(db, ident)
    return [dict(row) for row in db.execute(
        "SELECT revision,title,digest FROM learner_material_content WHERE material_id=? ORDER BY revision DESC", (ident,))]


def open_material(db, ident, revision=None):
    entry = read_material(db, ident, revision)
    record_source_contact(db, "material", material_id=ident, material_revision=entry["revision"])
    return entry


def archive_material(db, ident, archive):
    read_material(db, ident)
    db.execute("UPDATE learner_material SET archived=? WHERE id=?", (int(archive), ident))
    return {"id": ident, "archived": archive}


def planning_inputs(db, sid, path_id):
    row = db.execute("SELECT body FROM eval WHERE session_id=? AND kind='planning_materials' "
                     "AND json_extract(body,'$.path_id')=? ORDER BY rowid DESC LIMIT 1", (sid, path_id)).fetchone()
    return _load(row[0], {}) if row else {}


def pinned_materials(db, sid, path_id):
    return [{**ref, "content": row[0]} for ref in planning_inputs(db, sid, path_id).get("materials", [])
            if (row := db.execute("SELECT content FROM learner_material_content "
                                  "WHERE material_id=? AND revision=? AND digest=?",
                                  (ref["id"], ref["revision"], ref["digest"])).fetchone())]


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
        evidence_fingerprints = {}
        for attempt in store.attempts(row["session_id"]):
            evidence_fingerprints.setdefault(attempt["node_code"], []).append(
                [attempt.get(key) for key in ("id", "result", "evidence", "judge", "hint_level")])
        for score, shared, node in matches:
            state = evidence.get(node["code"], {})
            level = state.get("status")
            if level not in ("independent", "delayed", "transfer") and not state.get("professional_evidence"):
                continue
            ranked.append((score, {"course_id": row["session_id"], "path_version": row["version"],
                                   "source_path": row["id"],
                                   "node_code": node["code"], "ability": node["name"][:120],
                                   "source_status": level, "matched_terms": shared[:8],
                                   "evidence_digest": content_digest([state, evidence_fingerprints.get(node["code"], [])]),
                                   "professional_evidence": bool(state.get("professional_evidence")),
                                   "assessment_required": True}))
    return [item for _, item in sorted(ranked, key=lambda pair: -pair[0])[:6]]


def diagnostic_history(store, sid):
    need_session(store, sid)
    rows = [dict(row) for row in store.main.execute(
        "SELECT t.id AS task_id,t.node_code,p.version AS target_version,s.session_id AS source_course,"
        "s.version AS source_version,d.source_node,d.source_assurance,d.source_digest,a.id AS attempt_id,a.result,a.evidence,a.hint_level,a.judge_reason "
        "FROM course_diagnostic d JOIN task t ON t.id=d.task_id JOIN path p ON p.id=d.target_path "
        "JOIN path s ON s.id=d.source_path LEFT JOIN attempt a ON a.id="
        "(SELECT i.id FROM attempt i WHERE i.task_id=t.id ORDER BY i.rowid DESC LIMIT 1) "
        "WHERE t.session_id=? ORDER BY d.rowid DESC LIMIT 50", (sid,))]
    attempts = {row["task_id"]: [] for row in rows}
    if not attempts:
        return rows
    keys = ",".join("?" for _ in attempts)
    histories = {}
    for entry in store.main.execute(
            "SELECT id,task_id,result,evidence,hint_level,created_at,judge_reason FROM attempt "
            f"WHERE session_id=? AND task_id IN ({keys}) ORDER BY rowid", (sid, *attempts)):
        attempt = {**dict(entry), "revisions": []}
        attempts[entry["task_id"]].append(attempt)
        histories[entry["id"]] = attempt["revisions"]
    for entry in store.main.execute("SELECT id,created_at,body FROM eval "
                                    "WHERE session_id=? AND kind='judgment_revision' ORDER BY rowid", (sid,)):
        review = _load(entry["body"], {})
        if (attempt := review.get("attempt_id")) in histories:
            histories[attempt].append({"id": entry["id"], "at": entry["created_at"], "previous": review["previous"],
                                       "current": review["current"]})
    for row in rows:
        row["attempts"] = attempts[row["task_id"]]
        row["revisions"] = histories.get(row["attempt_id"], [])
    return rows
