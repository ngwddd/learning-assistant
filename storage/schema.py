"""SQLite table declarations and backward-compatible migrations."""

from contextlib import closing
import json
import sqlite3

from storage.exam_records import DDL as EXAM_DDL
from storage.common import transaction
from storage.phase4_schema import DDL as PHASE4_DDL
from storage.quiz_fingerprints import backfill as backfill_quiz_fingerprints

WEB_MIGRATION = "web_ledger_merged"

MAIN_DDL = """
CREATE TABLE IF NOT EXISTS meta(
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session(
  id           TEXT PRIMARY KEY,
  title        TEXT NOT NULL,
  raw_goal     TEXT NOT NULL,
  stage        TEXT NOT NULL DEFAULT 'A',
  paused_until TEXT,
  created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS goal(
  session_id   TEXT PRIMARY KEY,
  terminal     TEXT NOT NULL,
  deadline     TEXT,
  hours_week   REAL,
  constraints  TEXT,
  confirmed_at TEXT
);
CREATE TABLE IF NOT EXISTS term(
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  term       TEXT NOT NULL,
  senses     TEXT,
  chosen     TEXT,
  basis      TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS note(
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  kind       TEXT NOT NULL,
  body_md    TEXT NOT NULL,
  sources    TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS node(
  session_id   TEXT NOT NULL,
  code         TEXT NOT NULL,
  name         TEXT NOT NULL,
  desc         TEXT,
  weight       REAL DEFAULT 0,
  hours        REAL DEFAULT 0,
  evidence_type TEXT,
  band         TEXT,
  map_version  INTEGER DEFAULT 1,
  PRIMARY KEY(session_id, code)
);
CREATE TABLE IF NOT EXISTS edge(
  session_id TEXT NOT NULL,
  src        TEXT NOT NULL,
  dst        TEXT NOT NULL,
  PRIMARY KEY(session_id, src, dst)
);
CREATE TABLE IF NOT EXISTS path(
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  version    INTEGER NOT NULL,
  spec       TEXT NOT NULL,
  status     TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gate(
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  stage      TEXT NOT NULL,
  dims       TEXT NOT NULL,
  reasons    TEXT,
  risks      TEXT,
  avg        REAL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task(
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  node_code  TEXT,
  kind       TEXT NOT NULL,
  task_kind  TEXT NOT NULL DEFAULT 'solve',
  samples    INTEGER NOT NULL DEFAULT 1,
  prompt     TEXT NOT NULL,
  ref_answer TEXT,
  hint1      TEXT,
  hint2      TEXT,
  hint3      TEXT,
  hint_used  INTEGER DEFAULT 0,
  due_at     TEXT,
  state      TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempt(
  id         TEXT PRIMARY KEY,
  task_id    TEXT NOT NULL,
  session_id TEXT NOT NULL,
  hint_level INTEGER DEFAULT 0,
  elapsed_s  INTEGER DEFAULT 0,
  result     TEXT NOT NULL,
  note       TEXT,
  created_at TEXT NOT NULL,
  evidence   TEXT
);
CREATE TABLE IF NOT EXISTS review(
  session_id    TEXT NOT NULL,
  node_code     TEXT NOT NULL,
  due_at        TEXT NOT NULL,
  interval_days INTEGER DEFAULT 1,
  ease          REAL DEFAULT 2.5,
  PRIMARY KEY(session_id, node_code)
);
CREATE TABLE IF NOT EXISTS eval(
  id         TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  kind       TEXT NOT NULL,
  body       TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_task_state ON task(session_id, state);
CREATE INDEX IF NOT EXISTS idx_attempt_session ON attempt(session_id);
CREATE INDEX IF NOT EXISTS idx_eval_session_kind ON eval(session_id, kind);
CREATE INDEX IF NOT EXISTS idx_review_due ON review(session_id, due_at);
"""

TPL_DDL = """
CREATE TABLE IF NOT EXISTS template(
  id         TEXT PRIMARY KEY,
  key        TEXT NOT NULL,
  version    INTEGER NOT NULL,
  body       TEXT NOT NULL,
  notes      TEXT,
  status     TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tpl_review(
  id         TEXT PRIMARY KEY,
  key        TEXT NOT NULL,
  verdict    TEXT,
  reason     TEXT,
  created_at TEXT NOT NULL,
  template_version INTEGER CHECK(template_version > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tpl_key_ver ON template(key, version);
"""


def apply_schema(conn, ddl):
    """Create a group of tables and indexes atomically on first open."""
    with conn:
        conn.executescript("BEGIN;\n" + ddl)


def migrate_tpl(conn):
    """Add review state and preserve unknown versions for historical verdicts."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(template)")}
        if "status" not in columns:
            conn.execute("ALTER TABLE template ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(tpl_review)")}
        if "template_version" not in columns:
            conn.execute("ALTER TABLE tpl_review ADD COLUMN template_version INTEGER CHECK(template_version > 0)")


WEB_DDL = """
CREATE TABLE IF NOT EXISTS knowledge_note (
 id TEXT PRIMARY KEY, parent_id TEXT REFERENCES knowledge_note(id), memory_id TEXT REFERENCES memory_item(id),
 question TEXT NOT NULL, answer TEXT NOT NULL, created_at TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS memory_contact (
 item_id TEXT NOT NULL, revision INTEGER NOT NULL, exposed_at TEXT NOT NULL,
 PRIMARY KEY (item_id,revision),
 FOREIGN KEY (item_id,revision) REFERENCES memory_content(item_id,revision));
CREATE INDEX IF NOT EXISTS idx_knowledge_parent ON knowledge_note(parent_id);
CREATE TABLE IF NOT EXISTS knowledge_course (
 note_id TEXT NOT NULL REFERENCES knowledge_note(id), session_id TEXT NOT NULL REFERENCES session(id),
 PRIMARY KEY (note_id,session_id));
CREATE INDEX IF NOT EXISTS idx_knowledge_course_session ON knowledge_course(session_id);
CREATE TABLE IF NOT EXISTS learner_preference (
 id INTEGER PRIMARY KEY CHECK(id=1), style TEXT NOT NULL, minutes INTEGER, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS learner_material (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, revision INTEGER NOT NULL, archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS learner_material_content (
 material_id TEXT NOT NULL REFERENCES learner_material(id), revision INTEGER NOT NULL, content TEXT NOT NULL,
 digest TEXT NOT NULL, PRIMARY KEY(material_id, revision));
CREATE TABLE IF NOT EXISTS learner_material_scope (
 material_id TEXT NOT NULL, revision INTEGER NOT NULL, truncated INTEGER NOT NULL CHECK(truncated IN (0,1)),
 page_limit INTEGER CHECK(page_limit IS NULL OR page_limit=12), PRIMARY KEY(material_id,revision),
 FOREIGN KEY(material_id,revision) REFERENCES learner_material_content(material_id,revision));
CREATE TABLE IF NOT EXISTS course_diagnostic (
 task_id TEXT PRIMARY KEY REFERENCES task(id), target_path TEXT NOT NULL REFERENCES path(id),
 source_path TEXT NOT NULL REFERENCES path(id), source_node TEXT NOT NULL, source_assurance TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_note_memory ON knowledge_note(memory_id);
CREATE TABLE IF NOT EXISTS web_receipt (
    id TEXT PRIMARY KEY, digest TEXT NOT NULL, response TEXT);
CREATE TABLE IF NOT EXISTS web_draft (
    id TEXT PRIMARY KEY, plan TEXT NOT NULL, goal TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS web_memory (id INTEGER PRIMARY KEY, front TEXT NOT NULL, back TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS web_inquiry_languages (
 note_id TEXT PRIMARY KEY REFERENCES knowledge_note(id),
 answer TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS web_hidden_course (
 session_id TEXT PRIMARY KEY REFERENCES session(id)
);
CREATE TABLE IF NOT EXISTS web_quiz (
 note_id TEXT PRIMARY KEY REFERENCES knowledge_note(id),
 items TEXT NOT NULL,
 answers TEXT NOT NULL DEFAULT '{}',
 session_id TEXT REFERENCES session(id),
 node_code TEXT,
 lesson_digest TEXT
);
CREATE INDEX IF NOT EXISTS idx_web_quiz_lesson ON web_quiz(session_id,node_code,lesson_digest);
CREATE TABLE IF NOT EXISTS web_quiz_retest (
 id TEXT PRIMARY KEY, note_id TEXT NOT NULL REFERENCES web_quiz(note_id),
 items TEXT NOT NULL, answers TEXT NOT NULL DEFAULT '{}', created_at TEXT,
 kind TEXT NOT NULL DEFAULT 'repeat' CHECK(kind IN ('repeat','variant'))
);
CREATE INDEX IF NOT EXISTS idx_web_quiz_retest_note ON web_quiz_retest(note_id);
CREATE TABLE IF NOT EXISTS learner_material_warning (
 material_id TEXT NOT NULL, revision INTEGER NOT NULL, warning TEXT NOT NULL,
 PRIMARY KEY(material_id,revision,warning),
 FOREIGN KEY(material_id,revision) REFERENCES learner_material_content(material_id,revision));
CREATE TABLE IF NOT EXISTS quiz_prompt_fingerprint (
 note_id TEXT NOT NULL REFERENCES knowledge_note(id), digest TEXT NOT NULL CHECK(length(digest)=64),
 PRIMARY KEY(note_id,digest));
CREATE TABLE IF NOT EXISTS quiz_erratum(
 fingerprint TEXT PRIMARY KEY, note_id TEXT NOT NULL REFERENCES web_quiz(note_id),
 item_index INTEGER NOT NULL CHECK(item_index>=0), reason TEXT NOT NULL, replacement TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quiz_erratum_history(
 fingerprint TEXT NOT NULL REFERENCES quiz_erratum(fingerprint), version INTEGER NOT NULL CHECK(version>0),
 reason TEXT NOT NULL, replacement TEXT NOT NULL, created_at TEXT NOT NULL,
 PRIMARY KEY(fingerprint,version)
);
CREATE TABLE IF NOT EXISTS web_model_run (
    id TEXT PRIMARY KEY, task TEXT NOT NULL, provider TEXT NOT NULL,
    model TEXT NOT NULL, prompt_version TEXT NOT NULL, schema_version TEXT NOT NULL,
    status TEXT NOT NULL, reserved_tokens INTEGER NOT NULL, request_id TEXT,
    elapsed_ms INTEGER, input_tokens INTEGER, output_tokens INTEGER,
    requests INTEGER NOT NULL DEFAULT 0, cost_usd_estimate TEXT);
"""


def migrate_main(conn):
    """给老库补列（SQLite 没有 ADD COLUMN IF NOT EXISTS，只能自己查）。"""
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attempt_session ON attempt(session_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_eval_session_kind ON eval(session_id, kind)")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(task)").fetchall()}
    for name in ("hint1", "hint2", "hint3"):
        if name not in cols:
            conn.execute("ALTER TABLE task ADD COLUMN %s TEXT" % name)
    acols = {r[1] for r in conn.execute("PRAGMA table_info(attempt)").fetchall()}
    for name, decl in (("evidence", "TEXT"), ("answer", "TEXT"),
                       ("judge", "TEXT"), ("judge_reason", "TEXT")):
        if acols and name not in acols:
            conn.execute("ALTER TABLE attempt ADD COLUMN %s %s" % (name, decl))
    if "est_minutes" not in cols:
        # 单题预计用时：项目题可能 10 小时，套历史中位数会把配额算错
        conn.execute("ALTER TABLE task ADD COLUMN est_minutes REAL DEFAULT 0")
    if "hint_used" not in cols:
        conn.execute("ALTER TABLE task ADD COLUMN hint_used INTEGER DEFAULT 0")
    if "task_kind" not in cols:
        # 老题一律算常规求解题；新题由 task_add(task_kind=...) 指定
        conn.execute(
            "ALTER TABLE task ADD COLUMN task_kind TEXT NOT NULL DEFAULT 'solve'")
    if "samples" not in cols:
        # 一道题默认产 1 份可判定样本；大题（12 个 SKU / 10 个场景）显式写
        conn.execute(
            "ALTER TABLE task ADD COLUMN samples INTEGER NOT NULL DEFAULT 1")
    if "verification" not in cols:
        conn.execute("ALTER TABLE task ADD COLUMN verification TEXT")
    if "problem_context" not in cols:
        conn.execute("ALTER TABLE task ADD COLUMN problem_context TEXT")
    if "practice_role" not in cols:
        conn.execute("ALTER TABLE task ADD COLUMN practice_role TEXT")
    if "assessment" not in cols:
        conn.execute("ALTER TABLE task ADD COLUMN assessment TEXT")
    ncols = {r[1] for r in conn.execute("PRAGMA table_info(note)").fetchall()}
    if "audience" not in ncols:
        conn.execute("ALTER TABLE note ADD COLUMN audience TEXT")
    acols = {r[1] for r in conn.execute("PRAGMA table_info(attempt)").fetchall()}
    for name in ("answer", "judge", "judge_reason", "judge_checks"):
        if name not in acols:
            conn.execute("ALTER TABLE attempt ADD COLUMN %s TEXT" % name)
    scols = {r[1] for r in conn.execute("PRAGMA table_info(session)").fetchall()}
    if "track" not in scols:
        # 多轨调度的接口位：现在都跑 main，将来并行时不改表
        conn.execute("ALTER TABLE session ADD COLUMN track TEXT DEFAULT 'main'")
    if "paused_until" not in scols:
        conn.execute("ALTER TABLE session ADD COLUMN paused_until TEXT")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS dig("
        " id TEXT PRIMARY KEY, session_id TEXT NOT NULL, root TEXT NOT NULL,"
        " query TEXT NOT NULL, hits INTEGER, created_at TEXT NOT NULL)"
    )
    dig_cols = {row[1] for row in conn.execute("PRAGMA table_info(dig)")}
    if "matched_paths" not in dig_cols:
        conn.execute("ALTER TABLE dig ADD COLUMN matched_paths TEXT")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS artifact("
        " id TEXT PRIMARY KEY, session_id TEXT NOT NULL, task_id TEXT,"
        " name TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,"
        " size INTEGER, created_at TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS research("
        " id TEXT PRIMARY KEY, session_id TEXT NOT NULL, question TEXT NOT NULL,"
        " findings TEXT, sources TEXT, conflicts TEXT, decision TEXT,"
        " created_at TEXT NOT NULL, dig_id TEXT)"
    )
    # 老库的 research 表没有 decision 列（CREATE IF NOT EXISTS 不会补）
    rcols = {r[1] for r in conn.execute("PRAGMA table_info(research)").fetchall()}
    if "decision" not in rcols:
        conn.execute("ALTER TABLE research ADD COLUMN decision TEXT")
    if "dig_id" not in rcols:
        conn.execute("ALTER TABLE research ADD COLUMN dig_id TEXT")
    conn.commit()
    _migrate_manual_passes(conn)
    apply_schema(conn, WEB_DDL + PHASE4_DDL + EXAM_DDL)
    model_columns = {row[1] for row in conn.execute("PRAGMA table_info(web_model_run)")}
    for name in ("policy_meta", "model_reported"):
        if name not in model_columns:
            conn.execute(f"ALTER TABLE web_model_run ADD COLUMN {name} TEXT")
    with conn:
        backfill_quiz_fingerprints(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_item_knowledge ON memory_item(json_extract(source,'$.knowledge_id'))")
        for table, column in (("memory_contact", "channel"), ("learner_material_content", "title"),
                              ("course_diagnostic", "source_digest"), ("web_quiz_retest", "created_at")):
            if column not in {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
        if "kind" not in {row[1] for row in conn.execute("PRAGMA table_info(web_quiz_retest)")}:
            conn.execute("ALTER TABLE web_quiz_retest ADD COLUMN kind TEXT NOT NULL DEFAULT 'repeat' "
                         "CHECK(kind IN ('repeat','variant'))")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_memory_lesson ON memory_item("
                     "json_extract(source,'$.path_id'),json_extract(source,'$.node_code'))")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_memory_material ON memory_item("
                     "json_extract(source,'$.material_id'),json_extract(source,'$.material_revision'))")
        note_columns = {row[1] for row in conn.execute("PRAGMA table_info(knowledge_note)")}
        for column in ("memory_basis", "generation", "relation"):
            if column not in note_columns:
                conn.execute(f"ALTER TABLE knowledge_note ADD COLUMN {column} TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_memory_merge ON memory_item(merged_into)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_recall_open_long ON recall_event(item_id,revision,direction) "
                     "WHERE status='open' AND mode='long'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_recall_budget ON recall_event(started_at) WHERE mode='long'")
        recall_columns = {row[1] for row in conn.execute("PRAGMA table_info(recall_event)")}
        for column in ("evaluated_at", "scheduled_at", "exposed_at", "retention_s", "introduced", "contact_source"):
            if column not in recall_columns:
                conn.execute(f"ALTER TABLE recall_event ADD COLUMN {column} " + ({"retention_s": "REAL", "introduced": "INTEGER"}.get(column, "TEXT")))
        if "evaluated_at" not in recall_columns:
            conn.execute("UPDATE recall_event SET evaluated_at=submitted_at WHERE assurance IN ('exact','recorded') "
                         "AND verdict NOT IN ('pending','superseded')")
            conn.execute("UPDATE recall_event SET verdict='superseded' WHERE verdict='pending' AND "
                         "rowid NOT IN (SELECT MIN(rowid) FROM recall_event WHERE verdict='pending' "
                         "GROUP BY item_id,revision,direction)")
            conn.execute("UPDATE recall_event SET verdict='superseded' WHERE verdict='pending' AND NOT EXISTS "
                         "(SELECT 1 FROM memory_item i WHERE i.id=recall_event.item_id "
                         "AND i.revision=recall_event.revision AND i.state<>'archived')")
        if "exposed_at" not in recall_columns:
            conn.execute("UPDATE recall_event SET exposed_at=COALESCE(submitted_at,started_at)")
            conn.execute("UPDATE recall_event AS e SET status='finished',verdict='superseded' WHERE e.status='open' "
                         "AND EXISTS (SELECT 1 FROM recall_event p WHERE p.item_id=e.item_id AND p.revision=e.revision "
                         "AND p.direction=e.direction AND p.verdict='pending')")
            open_groups = conn.execute("SELECT item_id,revision,direction FROM recall_event WHERE status='open' "
                                       "GROUP BY item_id,revision,direction HAVING COUNT(*)>1").fetchall()
            for item, revision, direction in open_groups:
                records = conn.execute("SELECT id,assistance,exposed_at FROM recall_event "
                                       "WHERE item_id=? AND revision=? AND direction=? AND status='open' ORDER BY rowid",
                                       (item, revision, direction)).fetchall()
                strongest = max((row[1] for row in records), key=("none", "hint", "reveal").index)
                conn.execute("UPDATE recall_event SET assistance=?,exposed_at=? WHERE id=?",
                             (strongest, max(row[2] for row in records), records[0][0]))
                conn.executemany("UPDATE recall_event SET status='finished',verdict='superseded' WHERE id=?",
                                 [(row[0],) for row in records[1:]])
        if "answer_shown_at" not in recall_columns:
            conn.execute("ALTER TABLE recall_event ADD COLUMN answer_shown_at TEXT")
            conn.execute("UPDATE recall_event SET answer_shown_at=exposed_at WHERE assistance='reveal' OR "
                         "(verdict IN ('correct','miss','assisted') AND assurance IN ('exact','recorded'))")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_recall_answer_shown ON recall_event(answer_shown_at) "
                     "WHERE answer_shown_at IS NOT NULL")
        import_legacy_cards(conn)


def import_legacy_cards(conn):
    """Older clients can add cards even after this schema has been initialized."""
    if conn.execute("SELECT 1 FROM web_memory LIMIT 1").fetchone() is None:
        return
    with conn:
        conn.execute("INSERT OR IGNORE INTO memory_item (id,batch,title,revision,source,state,legacy_id) "
                     "SELECT 'legacy-'||id,'legacy','原记忆卡',1,'{\"origin\":\"legacy\"}','quick',id FROM web_memory WHERE trim(front)<>'' AND trim(back)<>''")
        conn.execute("INSERT OR IGNORE INTO memory_content SELECT i.id,1,c.front,c.back,'front_back','','' "
                     "FROM web_memory c JOIN memory_item i ON i.legacy_id=c.id")


def migrate_web_ledger(conn, legacy_file):
    if not legacy_file.is_file() or conn.execute("SELECT 1 FROM meta WHERE key=?", (WEB_MIGRATION,)).fetchone():
        return
    if legacy_file.is_symlink() or legacy_file.resolve() != legacy_file:
        raise ValueError("旧 Web 账本必须是工作区内的普通文件")
    with closing(sqlite3.connect(legacy_file.as_uri() + "?mode=ro", uri=True)) as old, transaction(conn, immediate=True):
        if old.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("旧 Web 账本损坏")
        conn.executemany("INSERT OR IGNORE INTO web_receipt VALUES (?,?,?)",
                         old.execute("SELECT id,digest,response FROM receipts"))
        for row in old.execute("SELECT id,plan,goal FROM drafts"):
            if conn.execute("SELECT 1 FROM session WHERE id=?", (json.loads(row[1]).get("session_id"),)).fetchone():
                conn.execute("INSERT OR IGNORE INTO web_draft VALUES (?,?,?)", row)
        conn.executemany(
            "INSERT OR IGNORE INTO web_model_run (id,task,provider,model,prompt_version,schema_version,status,"
            "reserved_tokens,request_id,elapsed_ms,input_tokens,output_tokens,requests) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)",
            old.execute("SELECT id,task,provider,model,prompt_version,schema_version,status,reserved_tokens,"
                        "request_id,elapsed_ms,input_tokens,output_tokens FROM model_runs"))
        conn.execute("INSERT INTO meta VALUES (?, '1')", (WEB_MIGRATION,))


def _migrate_manual_passes(conn):
    definition = (
        "(session_id TEXT NOT NULL, band_code TEXT NOT NULL, note TEXT,"
        " created_at TEXT NOT NULL, path_id TEXT NOT NULL DEFAULT '',"
        " PRIMARY KEY(session_id, band_code, path_id))"
    )
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        cols = {row[1]: row[5] for row in conn.execute("PRAGMA table_info(manual_pass)")}
        if not cols:
            conn.execute("CREATE TABLE manual_pass" + definition)
        elif not cols.get("path_id"):
            conn.execute("CREATE TABLE manual_pass_by_path" + definition)
            original_path = "COALESCE(path_id, '')" if "path_id" in cols else (
                "COALESCE((SELECT id FROM path WHERE session_id=manual_pass.session_id"
                " AND created_at<=manual_pass.created_at ORDER BY version DESC LIMIT 1), '')"
            )
            conn.execute("INSERT INTO manual_pass_by_path"
                         " SELECT session_id, band_code, note, created_at, " + original_path
                         + " FROM manual_pass")
            conn.execute("DROP TABLE manual_pass")
            conn.execute("ALTER TABLE manual_pass_by_path RENAME TO manual_pass")
