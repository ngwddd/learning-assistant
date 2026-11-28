"""Private workspace ledger for model budgets, drafts and HTTP write receipts."""

from contextlib import closing
from hashlib import sha256
import json
import sqlite3
from pathlib import Path
from uuid import uuid4

from errors import ToolError


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


class WebRecords:
    def __init__(self, workspace):
        root = Path(workspace) / "data" / "web"
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "ledger.db"
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS receipts (
                    id TEXT PRIMARY KEY, digest TEXT NOT NULL, response TEXT);
                CREATE TABLE IF NOT EXISTS drafts (
                    id TEXT PRIMARY KEY, plan TEXT NOT NULL, goal TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS model_runs (
                    id TEXT PRIMARY KEY, task TEXT NOT NULL, provider TEXT NOT NULL,
                    model TEXT NOT NULL, prompt_version TEXT NOT NULL, schema_version TEXT NOT NULL,
                    status TEXT NOT NULL, reserved_tokens INTEGER NOT NULL, request_id TEXT,
                    elapsed_ms INTEGER, input_tokens INTEGER, output_tokens INTEGER);
            """)

    def connect(self):
        return sqlite3.connect(self.path)

    def begin(self, key, route, args):
        digest = sha256(encoded([route, args]).encode()).hexdigest()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT digest,response FROM receipts WHERE id=?", (key,)).fetchone()
            if row:
                previous, response = row
                if previous != digest:
                    raise ToolError("E_CONFLICT", "幂等键已用于其他请求")
                if response is None:
                    raise ToolError("E_CONFLICT", "该请求正在处理或中断，请先读取当前状态")
                return json.loads(response)
            db.execute("INSERT INTO receipts(id,digest) VALUES (?,?)", (key, digest))

    def finish(self, key, response):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE receipts SET response=? WHERE id=?", (encoded(response), key))

    def draft(self, plan, goal):
        draft_id = uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO drafts VALUES (?,?,?)", (draft_id, encoded(plan), encoded(goal)))
        return draft_id

    def read_draft(self, draft_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT plan,goal FROM drafts WHERE id=?", (draft_id,)).fetchone()
        if not row:
            raise ToolError("E_NOTFOUND", "草案不存在")
        return tuple(json.loads(value) for value in row)

    def reserve(self, task, provider, version, tokens, *, call_limit, token_limit):
        run_id = uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            count, total = db.execute(
                "SELECT COUNT(*),COALESCE(SUM(COALESCE(input_tokens+output_tokens,reserved_tokens)),0) FROM model_runs"
            ).fetchone()
            if count >= call_limit or total + tokens > token_limit:
                raise ToolError("E_MODEL_BUDGET", "工作区达到模型调用或令牌预算")
            db.execute("INSERT INTO model_runs VALUES (?,?,?,?,?,?,'reserved',?,NULL,NULL,NULL,NULL)",
                       (run_id, task, provider.name, provider.model, version, "1", tokens))
        return run_id

    def settle(self, run_id, status, elapsed, result=None):
        with closing(self.connect()) as db, db:
            db.execute("UPDATE model_runs SET status=?,elapsed_ms=?,request_id=?,input_tokens=?,output_tokens=? WHERE id=?",
                       (status, elapsed, result.request_id if result else None,
                        result.input_tokens if result else None, result.output_tokens if result else None, run_id))
