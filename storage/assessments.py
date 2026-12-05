"""Evaluation, checkpoint and band completion records."""

from __future__ import annotations

from errors import ToolError
from storage.common import now, nid, _json, _load, transaction


class AssessmentRecords:
    def latest_answer_correction(self, sid, task_id):
        row = self.main.execute(
            "SELECT body FROM eval WHERE session_id=? AND kind='judgment_revision' "
            "AND json_extract(body,'$.task_id')=? AND json_type(body,'$.corrected_key')='object' "
            "ORDER BY rowid DESC LIMIT 1", (sid, task_id)).fetchone()
        return _load(row[0], {}) if row else None

    def activity_transaction(self):
        return transaction(self.main, immediate=True)

    def activity_snapshot(self, sid, path_id, code, digest):
        row = self.main.execute(
            "SELECT body FROM eval WHERE session_id=? AND kind='node_activity' "
            "AND json_extract(body,'$.path_id')=? AND json_extract(body,'$.node_code')=? "
            "AND json_extract(body,'$.content_digest')=? ORDER BY rowid DESC LIMIT 1",
            (sid, path_id, code, digest)).fetchone()
        return _load(row[0]) if row else None

    def task_watermark(self, sid):
        return self.main.execute("SELECT COALESCE(MAX(rowid),0) FROM task WHERE session_id=?", (sid,)).fetchone()[0]

    def previous_prompts(self, sid, code, sequence):
        return [row[0] for row in self.main.execute(
            "SELECT prompt FROM task WHERE session_id=? AND node_code=? AND rowid<?",
            (sid, code, sequence))]

    def activity_task_ids(self, sid, code):
        return [row[0] for row in self.main.execute(
            "SELECT id FROM task WHERE session_id=? AND node_code=? ORDER BY rowid", (sid, code))]

    def activity_pending(self, sid, code, watermark, prior_task_ids=None):
        previous = set(prior_task_ids or ())
        rows = self.main.execute(
            "SELECT id,prompt FROM task WHERE session_id=? AND node_code=? AND state='pending' "
            "AND (? OR rowid>?) ORDER BY rowid",
            (sid, code, prior_task_ids is not None, watermark))
        return [dict(row) for row in rows if row["id"] not in previous]

    def activity_attempts(self, sid, code, watermark, prior_task_ids=None):
        previous = set(prior_task_ids or ())
        rows = self.main.execute(
            "SELECT a.*,t.prompt,t.rowid AS task_seq FROM attempt a JOIN task t ON t.id=a.task_id "
            "WHERE a.session_id=? AND t.session_id=? AND t.node_code=? "
            "AND (? OR t.rowid>?) ORDER BY a.rowid",
            (sid, sid, code, prior_task_ids is not None, watermark))
        return [dict(row) for row in rows if row["task_id"] not in previous]

    def method_events(self, sid, node_code):
        return self.main.execute(
            "SELECT id,kind,body,created_at FROM eval WHERE session_id=? AND kind IN ('node_method','method_step','method_review') "
            "AND json_extract(body,'$.node_code')=? ORDER BY rowid", (sid, node_code)
        )

    def schedule_method_retest(self, sid, node_code, due):
        self.main.execute("INSERT OR IGNORE INTO review (session_id,node_code,due_at) VALUES (?,?,?)",
                          (sid, node_code, due))

    def eval_save(self, sid: str, kind: str, body: dict) -> dict:
        with transaction(self.main):
            return self._insert_eval(sid, kind, body)

    def _insert_eval(self, sid, kind, body, *, recorded_at=None):
        eid = nid("e")
        self.main.execute(
            "INSERT INTO eval(id, session_id, kind, body, created_at) VALUES(?,?,?,?,?)",
            (eid, sid, kind, _json(body), recorded_at or now()),
        )
        return {"eval_id": eid, "kind": kind}

    def checkpoint_results(self, sid, path_id=None):
        if path_id is None:
            active = self.path_active(sid)
            if not active:
                return {}
            path_id = active["id"]
        latest, reviews = {}, {}
        for row in self.main.execute(
            "SELECT id, kind, body, created_at FROM eval WHERE session_id=?"
            " AND kind IN ('checkpoint','checkpoint_review') ORDER BY rowid DESC", (sid,)
        ):
            body = _load(row["body"], {})
            if body.get("path_id") != path_id:
                continue
            if row["kind"] == "checkpoint_review":
                reviews.setdefault(body["checkpoint_id"], []).append({"eval_id": row["id"], **body})
                continue
            item = {"eval_id": row["id"], "recorded_at": row["created_at"], **body}
            if row["id"] in reviews:
                changes = reviews[row["id"]]
                item.update(status="needs_review", original_status=body["status"], review=changes[0], reviews=changes)
            latest.setdefault(body["band_code"], item)
        return latest

    def _flag_checkpoint_reviews(self, sid, node, attempt, revision_id):
        active = self.path_active(sid)
        if not active or not active["spec"].get("launch"):
            return []
        latest = self.checkpoint_results(sid, active["id"])
        flagged = []
        for band in active["spec"]["bands"]:
            code = band["code"]
            item = latest.get(code, {})
            if item.get("status") not in ("pass", "needs_review") or any(
                    change["attempt_id"] == attempt["id"] for change in item.get("reviews", [])):
                continue
            if "practice_evidence" in item:
                dependent = attempt["id"] in item["practice_evidence"].get(node, [])
            else:
                sources = set(band["nodes"])
                for check in band["gate"].get("measure", {}).get("checks", []):
                    sources.update(check.get("from_nodes", []))
                dependent = node in sources and attempt["created_at"] <= item["recorded_at"]
            if dependent:
                self._insert_eval(sid, "checkpoint_review", {
                    "path_id": active["id"], "band_code": code, "checkpoint_id": item["eval_id"],
                    "node_code": node, "attempt_id": attempt["id"], "judgment_revision_id": revision_id,
                })
                flagged.append(code)
        return flagged

    def judgment_history_page(self, sid, *, task_id=None, since=None, until=None, before=None, limit=50):
        sql = "SELECT rowid, id, body, created_at FROM eval WHERE session_id=? AND kind='judgment_revision'"
        parameters = [sid]
        for condition, value in (
            ("json_extract(body, '$.task_id')=?", task_id), ("created_at>=?", since),
            ("created_at<?", until), ("rowid<?", before),
        ):
            if value is not None:
                sql += " AND " + condition
                parameters.append(value)
        rows = self.main.execute(sql + " ORDER BY rowid DESC LIMIT ?", [*parameters, limit + 1]).fetchall()
        entries = [{"revision_id": row["id"], "recorded_at": row["created_at"], **_load(row["body"], {})}
                   for row in rows[:limit]]
        return entries, rows[limit - 1]["rowid"] if len(rows) > limit else None

    def judgment_history(self, sid):
        return self.judgment_history_page(sid)[0]

    def checkpoint_save(self, sid, path_id, band_code, body):
        body = {"path_id": path_id, "band_code": band_code, **body}
        with transaction(self.main, immediate=True):
            active = self.path_active(sid)
            if not active or active["id"] != path_id:
                raise ToolError("E_CONFLICT", "生效路径已变，请重新读取阶段检查")
            latest = self.checkpoint_results(sid, path_id).get(band_code)
            if latest and all(latest.get(key) == value for key, value in body.items()):
                return latest
            if latest and latest["status"] == "pass":
                raise ToolError("E_CONFLICT", "该阶段已通过检查，请读取当前学习状态")
            return {**self._insert_eval(sid, "checkpoint", body), **body}

    def latest_score_revision(self, sid):
        row = self.main.execute(
            "SELECT id FROM eval WHERE session_id=? AND kind='judgment_revision' "
            "AND json_extract(body, '$.previous.result') <> json_extract(body, '$.current.result') "
            "ORDER BY rowid DESC LIMIT 1", (sid,)).fetchone()
        return row["id"] if row else None

    def latest_assurance_revision(self, sid, *, after_graduation=False):
        sql = (
            "SELECT id FROM eval WHERE session_id=? AND kind='judgment_revision' "
            "AND json_extract(body, '$.previous.result') = json_extract(body, '$.current.result') "
            "AND json_extract(body, '$.previous.assurance') IS NOT json_extract(body, '$.current.assurance') "
        )
        params = (sid,)
        if after_graduation:
            sql += "AND rowid > COALESCE((SELECT MAX(rowid) FROM eval WHERE session_id=? AND kind='graduation'),0) "
            params += (sid,)
        row = self.main.execute(sql + "ORDER BY rowid DESC LIMIT 1", params).fetchone()
        return row["id"] if row else None

    def graduation_history(self, sid, limit=10):
        return [{"eval_id": row["id"], "recorded_at": row["created_at"], **_load(row["body"], {})}
                for row in self.main.execute(
                    "SELECT id, body, created_at FROM eval WHERE session_id=? AND kind='graduation'"
                    " ORDER BY rowid DESC LIMIT ?", (sid, limit))]

    def complete_session(self, sid: str, stats: dict, *, basis=None) -> str:
        with transaction(self.main, immediate=True):
            stage = self.get_session(sid)["stage"]
            previous = next(iter(self.graduation_history(sid, 1)), {})
            if stage == "F":
                self.main.execute("UPDATE session SET stage='G' WHERE id=?", (sid,))
            if stage == "F" or (stage == "G" and basis is not None and previous.get("basis") != basis):
                self._insert_eval(sid, "graduation", {**stats, "basis": basis})
            return self.get_session(sid)["stage"]

    def patch_save(self, sid: str, patch: dict) -> dict:
        """过关不过时生成的补丁：补哪几个节点、各自什么症状、建议怎么补。"""
        import json as _j
        note = self.note_upsert(sid, "patch", _j.dumps(patch, ensure_ascii=False),
                                ["band_gate"])
        return {"patch_note": note["note_id"], "items": len(patch.get("items") or [])}

    def latest_patch(self, sid: str):
        note = self.note_get(sid, "patch")
        if not note:
            return None
        import json as _j
        try:
            return _j.loads(note["body_md"])
        except Exception:
            return None

    def manual_pass(self, sid: str, band_code: str, note: str = "", *, path_id=None) -> dict:
        """记录当前版本的人工确认，据此放行阶段，节点证据仍单独核对。"""
        with transaction(self.main, immediate=True):
            path = self.path_active(sid)
            active_id = path["id"] if path else ""
            if path_id is not None and path_id != active_id:
                raise ToolError("E_CONFLICT", "生效路径已变，请重新核对该阶段")
            self.main.execute(
                "INSERT INTO manual_pass(session_id, band_code, note, created_at, path_id)"
                " VALUES(?,?,?,?,?) ON CONFLICT(session_id, band_code, path_id)"
                " DO UPDATE SET note=excluded.note, created_at=excluded.created_at",
                (sid, band_code, note, now(), active_id),
            )
        return {"session_id": sid, "band_code": band_code, "note": note}

    def manual_passes(self, sid: str):
        return [dict(r) for r in self.main.execute(
            "SELECT * FROM manual_pass WHERE session_id=?"
            " AND path_id=(SELECT id FROM path WHERE session_id=? AND status='active')"
            " ORDER BY created_at", (sid, sid)
        ).fetchall()]
