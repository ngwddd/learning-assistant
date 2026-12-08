"""Persistent memory and cycle records kept inside the existing workspace backup."""

DDL = """
CREATE TABLE IF NOT EXISTS memory_item (
 id TEXT PRIMARY KEY, batch TEXT NOT NULL, title TEXT NOT NULL, revision INTEGER NOT NULL,
 source TEXT NOT NULL, state TEXT NOT NULL, legacy_id INTEGER UNIQUE, snooze_until TEXT, hold_until TEXT, merged_into TEXT);
CREATE TABLE IF NOT EXISTS memory_content (
 item_id TEXT NOT NULL, revision INTEGER NOT NULL, front TEXT NOT NULL, back TEXT NOT NULL,
 kind TEXT NOT NULL, tag TEXT NOT NULL, hint TEXT NOT NULL, PRIMARY KEY (item_id,revision),
 FOREIGN KEY(item_id) REFERENCES memory_item(id));
CREATE TABLE IF NOT EXISTS recall_event (
 id TEXT PRIMARY KEY, item_id TEXT NOT NULL, revision INTEGER NOT NULL, direction TEXT NOT NULL, mode TEXT NOT NULL,
 started_at TEXT NOT NULL, timezone_offset INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'open',
 assistance TEXT NOT NULL DEFAULT 'none', submitted_at TEXT, verdict TEXT, answer TEXT, assurance TEXT, elapsed_s REAL,
 FOREIGN KEY(item_id,revision) REFERENCES memory_content(item_id,revision));
CREATE INDEX IF NOT EXISTS idx_recall_long_submitted ON recall_event(submitted_at)
 WHERE mode='long' AND verdict NOT IN ('skipped','superseded');
CREATE INDEX IF NOT EXISTS idx_recall_item ON recall_event(item_id,revision,direction,mode);
CREATE INDEX IF NOT EXISTS idx_recall_started ON recall_event(started_at);
CREATE TABLE IF NOT EXISTS memory_schedule (
 item_id TEXT NOT NULL, revision INTEGER NOT NULL, direction TEXT NOT NULL, due_at TEXT NOT NULL, level INTEGER NOT NULL,
 last_at TEXT NOT NULL, last_event TEXT NOT NULL, algorithm TEXT NOT NULL, PRIMARY KEY (item_id,revision,direction),
 FOREIGN KEY(item_id,revision) REFERENCES memory_content(item_id,revision), FOREIGN KEY(last_event) REFERENCES recall_event(id));
CREATE TABLE IF NOT EXISTS practice_plan (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, domain TEXT NOT NULL, source TEXT NOT NULL, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS practice_cycle (
 id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, ordinal INTEGER NOT NULL, goal TEXT NOT NULL,
 state TEXT NOT NULL, feedback TEXT, UNIQUE(plan_id,ordinal), FOREIGN KEY(plan_id) REFERENCES practice_plan(id));
CREATE TABLE IF NOT EXISTS practice_slot (
 id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL, title TEXT NOT NULL, due_at TEXT NOT NULL, minutes INTEGER NOT NULL,
 recovery TEXT NOT NULL, state TEXT NOT NULL, FOREIGN KEY(cycle_id) REFERENCES practice_cycle(id));
CREATE INDEX IF NOT EXISTS idx_practice_due ON practice_slot(state,due_at);
CREATE TABLE IF NOT EXISTS practice_observation (
 id TEXT PRIMARY KEY, slot_id TEXT NOT NULL UNIQUE, occurred_at TEXT NOT NULL, body TEXT NOT NULL,
 FOREIGN KEY(slot_id) REFERENCES practice_slot(id));
CREATE INDEX IF NOT EXISTS idx_recall_pending ON recall_event(item_id,revision,direction) WHERE verdict='pending';
CREATE TABLE IF NOT EXISTS practice_cycle_change (
 id TEXT PRIMARY KEY, cycle_id TEXT NOT NULL, created_at TEXT NOT NULL, previous_goal TEXT NOT NULL,
 next_goal TEXT NOT NULL, replaced TEXT NOT NULL, added TEXT NOT NULL,
 FOREIGN KEY(cycle_id) REFERENCES practice_cycle(id));
CREATE TABLE IF NOT EXISTS study_agenda (
 id TEXT PRIMARY KEY, disposition TEXT NOT NULL, until TEXT, priority INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS study_preferences (
 id INTEGER PRIMARY KEY CHECK(id=1), minutes INTEGER NOT NULL, new_cards INTEGER NOT NULL);
"""
