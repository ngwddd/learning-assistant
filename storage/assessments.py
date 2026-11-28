"""Evaluation, checkpoint and band completion records."""

from __future__ import annotations

from errors import ToolError
from storage.common import now, nid, _json, _load


class AssessmentRecords:
    def eval_save(self, sid: str, kind: str, body: dict) -> dict:
        with self.main:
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
        latest = {}
        for row in self.main.execute(
            "SELECT id, body FROM eval WHERE session_id=? AND kind='checkpoint' ORDER BY rowid DESC", (sid,)
        ):
            body = _load(row["body"], {})
            if body.get("path_id") == path_id:
                latest.setdefault(body["band_code"], {"eval_id": row["id"], **body})
        return latest

    def checkpoint_save(self, sid, path_id, band_code, body):
        body = {"path_id": path_id, "band_code": band_code, **body}
        with self.main:
            self.main.execute("BEGIN IMMEDIATE")
            active = self.path_active(sid)
            if not active or active["id"] != path_id:
                raise ToolError("E_CONFLICT", "生效路径已变，请重新读取阶段检查")
            latest = self.checkpoint_results(sid, path_id).get(band_code)
            if latest and all(latest.get(key) == value for key, value in body.items()):
                return latest
            if latest and latest["status"] == "pass":
                raise ToolError("E_CONFLICT", "该阶段已通过检查，请读取当前学习状态")
            return {**self._insert_eval(sid, "checkpoint", body), **body}

    def complete_session(self, sid: str, stats: dict) -> str:
        with self.main:
            updated = self.main.execute("UPDATE session SET stage='G' WHERE id=? AND stage='F'", (sid,))
            if updated.rowcount:
                self.main.execute(
                    "INSERT INTO eval(id, session_id, kind, body, created_at) VALUES(?,?,?,?,?)",
                    (nid("e"), sid, "graduation", _json(stats), now()),
                )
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
        with self.main:
            self.main.execute("BEGIN IMMEDIATE")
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
