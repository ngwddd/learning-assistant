"""Versioned workspace knowledge, material and preference records."""

import re
import unicodedata

from errors import ToolError
from .common import _json, _load, content_digest, nid, now


def get(db, ident):
    row = db.execute("SELECT * FROM knowledge_note WHERE id=?", (ident,)).fetchone()
    if not row:
        raise ToolError("E_NOTFOUND", "该知识节点不存在")
    return dict(row)


def material_scope(excerpts):
    # Keep meaningful whitespace (for example indentation in code). Only line endings,
    # representation of Unicode, and edge whitespace are normalized.
    return {content_digest(unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n").strip()))
            for text in excerpts}


def source_scope(db, note):
    """Known excerpt fingerprints, or None when an older lineage cannot be reconstructed."""
    seen = set()
    while note["id"] not in seen and len(seen) < 64:
        seen.add(note["id"])
        generation = _load(note.get("generation"), {})
        if "material_digests" in generation:
            return set(generation["material_digests"])
        if generation.get("used_materials") or generation.get("material_sources"):
            return None
        if not note["parent_id"]:
            return set()
        note = get(db, note["parent_id"])
    return None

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
        cjk = re.fullmatch(r"[\u3400-\u9fff\s]+", query)
        fold = "study_compact" if cjk else "study_casefold"
        filters.append(f"(instr({fold}(question),{fold}(?))>0 OR instr({fold}(answer),{fold}(?))>0 OR "
                       f"EXISTS(SELECT 1 FROM web_inquiry_languages l WHERE l.note_id=knowledge_note.id "
                       f"AND instr({fold}(l.answer),{fold}(?))>0))")
        params.extend((query, query, query))
    if args.get("before_id"):
        filters.append("rowid < (SELECT rowid FROM knowledge_note WHERE id=?)")
        params.append(args["before_id"])
    count = args.get("limit", 25)
    rows = [dict(row) for row in db.execute(
        f"SELECT id,parent_id,memory_id,question,created_at,archived,relation FROM knowledge_note WHERE {' AND '.join(filters)} "
        "ORDER BY rowid DESC LIMIT ?", (*params, count+1))]
    return {"nodes": rows[:count], "next": rows[count-1]["id"] if len(rows) > count else None}

def detail(db, ident, *, memory_before_id=None):
    entry = get(db, ident)
    courses = [dict(row) for row in db.execute(
        "SELECT s.id,s.title,s.stage FROM knowledge_course c JOIN session s ON s.id=c.session_id "
        "WHERE c.note_id=? ORDER BY c.rowid DESC", (ident,))]
    clause = "(json_extract(i.source,'$.knowledge_id')=? OR i.id=?)"
    params = (ident, entry["memory_id"])
    if memory_before_id:
        clause += " AND i.rowid<(SELECT rowid FROM memory_item WHERE id=?)"
        params += (memory_before_id,)
    memory = [dict(row) for row in db.execute(
        "SELECT i.id,i.batch,i.state,i.revision,c.front FROM memory_item i JOIN memory_content c ON i.id=c.item_id "
        f"AND i.revision=c.revision WHERE {clause} ORDER BY i.rowid DESC LIMIT 26", params)]
    basis = _load(entry.pop("memory_basis"), None)
    generation = _load(entry.pop("generation"), None)
    if generation is not None:
        scope = source_scope(db, get(db, ident))
        generation["used_materials"] = scope is None or bool(scope)
        generation.pop("material_digests", None)
    if basis:
        current = db.execute("SELECT revision FROM memory_item WHERE id=?", (entry["memory_id"],)).fetchone()
        basis["current"] = bool(current and current[0] == basis["revision"])
    return {"note": {**entry, "source_status": "unverified_model", "memory_basis": basis,
                     "generation": generation}, "courses": courses, "memory": memory[:25],
            "memory_next": memory[24]["id"] if len(memory) > 25 else None}

def preferences(db):
    row = db.execute("SELECT style,minutes,updated_at FROM learner_preference WHERE id=1").fetchone()
    return dict(row) if row else {"style": "balanced", "minutes": None, "updated_at": None}

def set_preferences(db, args):
    current = preferences(db)
    if current["style"] == args["style"] and current["minutes"] == args.get("minutes"):
        return current
    db.execute("INSERT INTO learner_preference VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET "
               "style=excluded.style,minutes=excluded.minutes,updated_at=excluded.updated_at",
               (args["style"], args.get("minutes"), now()))
    return preferences(db)

def save_material(db, args):
    ident = args.get("id")
    digest = content_digest(args["content"])
    extraction = args.get("extraction")
    if extraction is not None and "warnings" in extraction:
        extraction = {**extraction, "warnings": sorted(set(extraction["warnings"]))}
    if ident:
        row = db.execute("SELECT m.revision,m.archived,m.title,c.content FROM learner_material m "
                         "JOIN learner_material_content c ON c.material_id=m.id AND c.revision=m.revision "
                         "WHERE m.id=?", (ident,)).fetchone()
        if not row:
            raise ToolError("E_NOTFOUND", "资料不存在")
        if row["archived"] or row["revision"] != args.get("base_revision"):
            raise ToolError("E_CONFLICT", "资料已归档或版本已更改，请重新打开")
        old_scope = read_material_scope(db, ident, row["revision"])
        normalized = lambda text: text.replace("\r\n", "\n").replace("\r", "\n")
        same_content = normalized(row["content"]) == normalized(args["content"])
        if args.get("full_replacement"):
            if same_content or extraction is not None:
                raise ToolError("E_SCHEMA", "清除摘录提示需要用完整新正文替换。")
        elif extraction is None:
            extraction = old_scope
        elif old_scope:
            warnings = sorted(set(old_scope.get("warnings", [])) | set(extraction.get("warnings", [])))
            extraction = {**old_scope, **extraction, "truncated": extraction["truncated"] or old_scope["truncated"],
                          **({"warnings": warnings} if warnings else {})}
        if row["title"] == args["title"] and same_content and extraction == old_scope:
            return {"id": ident, "revision": row["revision"], "digest": content_digest(row["content"])}
        revision = row["revision"] + 1
        db.execute("UPDATE learner_material SET title=?,revision=? WHERE id=?", (args["title"], revision, ident))
    else:
        ident, revision = nid("mat"), 1
        db.execute("INSERT INTO learner_material (id,title,revision) VALUES (?,?,?)", (ident, args["title"], revision))
    db.execute("INSERT INTO learner_material_content (material_id,revision,content,digest,title) VALUES (?,?,?,?,?)",
               (ident, revision, args["content"], digest, args["title"]))
    if extraction is not None:
        db.execute("INSERT INTO learner_material_scope VALUES (?,?,?,?)",
                   (ident, revision, int(extraction["truncated"]), extraction.get("page_limit")))
        db.executemany("INSERT INTO learner_material_warning VALUES (?,?,?)",
                       ((ident, revision, warning) for warning in extraction.get("warnings", ())))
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
    scope = read_material_scope(db, ident, data["revision"])
    if scope is not None:
        data["extraction"] = scope
    return data


def read_material_scope(db, ident, revision):
    row = db.execute("SELECT truncated,page_limit FROM learner_material_scope WHERE material_id=? AND revision=?",
                     (ident, revision)).fetchone()
    if row:
        warnings = [entry[0] for entry in db.execute(
            "SELECT warning FROM learner_material_warning WHERE material_id=? AND revision=? ORDER BY warning",
            (ident, revision))]
        return {"truncated": bool(row[0]), **({"page_limit": row[1]} if row[1] else {}),
                **({"warnings": warnings} if warnings else {})}

def material_versions(db, ident):
    read_material(db, ident)
    return [dict(row) for row in db.execute(
        "SELECT revision,title,digest FROM learner_material_content WHERE material_id=? ORDER BY revision DESC", (ident,))]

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

def course_context(db, sid):
    rows = db.execute(
        "SELECT n.id,n.question,n.parent_id,n.generation,substr(n.answer,1,1800) AS answer FROM knowledge_course c "
        "JOIN knowledge_note n ON n.id=c.note_id WHERE c.session_id=? AND n.archived=0 ORDER BY c.rowid DESC LIMIT 5",
        (sid,))
    return [{"id": row["id"], "question": row["question"], "source_status": "unverified_model",
             **({"answer": row["answer"]} if source_scope(db, dict(row)) == set() else {})} for row in rows]


def link_course(db, note_id, sid):
    db.execute("INSERT OR IGNORE INTO knowledge_course (note_id,session_id) VALUES (?,?)", (note_id, sid))


def profile_courses(db, limit, before):
    upper = "AND s.rowid<(SELECT rowid FROM session WHERE id=?)" if before else ""
    return db.execute("SELECT s.id,s.title FROM session s WHERE EXISTS "
                      "(SELECT 1 FROM path p WHERE p.session_id=s.id AND p.status='active') " + upper +
                      " ORDER BY s.rowid DESC LIMIT ?", (before, limit+1) if before else (limit+1,)).fetchall()


def observation_count(db, sid):
    return db.execute("SELECT COUNT(*) FROM practice_observation o JOIN practice_slot t ON o.slot_id=t.id "
                              "JOIN practice_cycle c ON t.cycle_id=c.id JOIN practice_plan p ON c.plan_id=p.id "
                              "WHERE json_extract(p.source,'$.session_id')=?", (sid,)).fetchone()[0]


def prior_paths(db, sid):
    return db.execute(
        "SELECT p.session_id,p.id,p.version,p.spec FROM path p JOIN goal g ON g.session_id=p.session_id "
        "WHERE p.status='active' AND p.session_id<>? ORDER BY p.rowid DESC LIMIT 24", (sid,)).fetchall()


def diagnostic_attempts(db, sid):
    rows = [dict(row) for row in db.execute(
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
    for entry in db.execute(
            "SELECT id,task_id,result,evidence,hint_level,created_at,judge_reason FROM attempt "
            f"WHERE session_id=? AND task_id IN ({keys}) ORDER BY rowid", (sid, *attempts)):
        attempt = {**dict(entry), "revisions": []}
        attempts[entry["task_id"]].append(attempt)
        histories[entry["id"]] = attempt["revisions"]
    for entry in db.execute("SELECT id,created_at,body FROM eval "
                                    "WHERE session_id=? AND kind='judgment_revision' ORDER BY rowid", (sid,)):
        review = _load(entry["body"], {})
        if (attempt := review.get("attempt_id")) in histories:
            histories[attempt].append({"id": entry["id"], "at": entry["created_at"], "previous": review["previous"],
                                       "current": review["current"]})
    for row in rows:
        row["attempts"] = attempts[row["task_id"]]
        row["revisions"] = histories.get(row["attempt_id"], [])
    return rows
