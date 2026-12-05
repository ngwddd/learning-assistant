"""Private workspace-scoped exam storage. Callers hold the workspace transaction."""
import json
from errors import ToolError

DDL = """
CREATE TABLE IF NOT EXISTS exam_paper (
 id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES session(id), path_id TEXT NOT NULL REFERENCES path(id),
 node_code TEXT NOT NULL, track TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('prepared','active','scored','aborted')),
 revision INTEGER NOT NULL, created_at TEXT NOT NULL, started_at TEXT, ended_at TEXT,
 items TEXT NOT NULL, answers TEXT NOT NULL DEFAULT '{}', independent INTEGER, reviews TEXT NOT NULL DEFAULT '[]');
CREATE UNIQUE INDEX IF NOT EXISTS idx_exam_open ON exam_paper((1)) WHERE status IN ('prepared','active');
"""


def paper(db, ident):
    row = db.execute("SELECT * FROM exam_paper WHERE id=?", (ident,)).fetchone()
    if not row:
        raise ToolError("E_NOTFOUND", "找不到这份试卷")
    result = dict(row)
    for key in ("items", "answers", "reviews"):
        result[key] = json.loads(result[key])
    return result


def latest(db, sid=None, node_code=None):
    row = db.execute("SELECT id FROM exam_paper WHERE status IN ('prepared','active') LIMIT 1").fetchone()
    if not row and sid:
        row = db.execute("SELECT id FROM exam_paper WHERE session_id=? AND (? IS NULL OR node_code=?) "
                         "ORDER BY rowid DESC LIMIT 1", (sid, node_code, node_code)).fetchone()
    return paper(db, row[0]) if row else None


def guard(db, allowed):
    if not allowed and db.execute("SELECT 1 FROM exam_paper WHERE status='active' LIMIT 1").fetchone():
        raise ToolError("E_CONFLICT", "独立测评进行中。请交卷，或中止试卷后继续辅导。")


def practice_prompts(db):
    return [row[0] for row in db.execute("SELECT DISTINCT prompt FROM task")]


def exposure(db, track, *, include_practice=True):
    seen, recent = set(), []
    for index, row in enumerate(db.execute("SELECT items FROM exam_paper WHERE track=? AND started_at IS NOT NULL "
                                          "ORDER BY rowid DESC", (track,))):
        items = json.loads(row[0])
        seen.update(item["fingerprint"] for item in items)
        if index < 2:
            recent.extend(item["family"] for item in items)
    return recent, practice_prompts(db) if include_practice else [], seen


def insert(db, record):
    db.execute("INSERT INTO exam_paper(id,session_id,path_id,node_code,track,status,revision,created_at,items) "
               "VALUES(?,?,?,?,?,'prepared',1,?,?)", (*record[:-1], json.dumps(record[-1], ensure_ascii=False)))


def update(db, p):
    changed = db.execute("UPDATE exam_paper SET status=?, revision=revision+1, started_at=?,ended_at=?,answers=?,independent=?,"
               "reviews=? WHERE id=? AND revision=?", (p["status"], p["started_at"], p["ended_at"], json.dumps(p["answers"]),
               p["independent"], json.dumps(p["reviews"], ensure_ascii=False), p["id"], p["revision"])).rowcount
    if not changed:
        raise ToolError("E_CONFLICT", "试卷已更新，请重新打开最新草稿")
    p["revision"] += 1



def apply_retirements(db, p, lookup):
    """Persist decisions in the frozen paper so previous releases honor them on rollback."""
    seen = {(r["item_id"], r.get("policy_version")) for r in p["reviews"]
            if r.get("source") == "release_review" and r["action"] == "void"}
    new = []
    for item in p["items"]:
        entry = lookup(item)
        if entry and (item["id"], entry["policy_version"]) not in seen:
            new.append({"item_id": item["id"], "action": "void", "source": "release_review",
                        "reason": entry["reason"], "approved_by": entry["approved_by"],
                        "policy_version": entry["policy_version"], "at": entry["effective_at"]})
    if new:
        p["reviews"].extend(new)
        update(db, p)
    return len(new)
