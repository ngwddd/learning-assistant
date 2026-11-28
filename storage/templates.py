"""Operations in the isolated template library."""

from __future__ import annotations

from storage.common import now, nid, _json, _load


class TemplateRecords:
    def template_io(self, action: str, **kw):
        if action == "save":
            key = kw["key"]
            body = kw["body"]
            notes = kw.get("notes", "")
            tid = nid("tp")
            with self.tpl:
                self.tpl.execute("BEGIN IMMEDIATE")
                version = self.tpl.execute(
                    "SELECT COALESCE(MAX(version), 0) + 1 FROM template WHERE key=?", (key,)
                ).fetchone()[0]
                self.tpl.execute(
                    "INSERT INTO template(id, key, version, body, notes, status, created_at)"
                    " VALUES(?,?,?,?,?,?,?)",
                    # 新模板一律 pending：主流程只该用 approved 的
                    (tid, key, version, _json(body), notes, "pending", now()),
                )
            return {"template_id": tid, "key": key, "version": version,
                    "status": "pending",
                    "note": "已入库待审：人审通过后主流程才能拿它做路径"}
        if action == "review":
            key = kw["key"]
            verdict = kw.get("verdict", "approved")
            reason = kw.get("reason", "")
            if verdict not in ("approved", "rejected"):
                raise ValueError("verdict 只能是 approved 或 rejected")
            with self.tpl:
                self.tpl.execute("BEGIN IMMEDIATE")
                version = self.tpl.execute(
                    "SELECT MAX(version) FROM template WHERE key=?", (key,)
                ).fetchone()[0]
                if version is None:
                    raise LookupError("模板不存在：%s" % key)
                self.tpl.execute(
                    "UPDATE template SET status=? WHERE key=? AND version=?",
                    (verdict, key, version),
                )
                self.tpl.execute(
                    "INSERT INTO tpl_review(id, key, verdict, reason, created_at)"
                    " VALUES(?,?,?,?,?)",
                    (nid("tr"), key, verdict, reason, now()),
                )
            return {"key": key, "version": version, "status": verdict, "reason": reason}
        if action == "list":
            rows = self.tpl.execute(
                "SELECT t.key, t.version, latest.versions, t.status FROM template t"
                " JOIN (SELECT key, MAX(version) AS version, COUNT(*) AS versions"
                " FROM template GROUP BY key) latest"
                " ON t.key=latest.key AND t.version=latest.version ORDER BY t.key"
            ).fetchall()
            return {"templates": [dict(r) for r in rows]}
        if action == "load":
            key = kw["key"]
            row = self.tpl.execute(
                "SELECT * FROM template WHERE key=? ORDER BY version DESC LIMIT 1", (key,)
            ).fetchone()
            if not row:
                raise LookupError("模板不存在：%s" % key)
            d = dict(row)
            d["body"] = _load(d.get("body"), {})
            d["approved"] = d.get("status") == "approved"
            return d
        raise ValueError("template action 只能是 save / review / list / load")
