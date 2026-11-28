"""Research scans, sources and registered artifacts."""

from __future__ import annotations

from artifact_files import MAX_ARTIFACT_BYTES, file_sha256
from errors import ToolError
from storage.common import now, nid, _json, _load


class EvidenceRecords:
    def dig_save(self, sid: str, root: str, query: str, hits: int, matched_paths=()) -> dict:
        did = nid("dig")
        with self.main:
            self.main.execute(
                "INSERT INTO dig(id, session_id, root, query, hits, created_at, matched_paths)"
                " VALUES(?,?,?,?,?,?,?)", (did, sid, root, query, hits, now(), _json(matched_paths)))
        return {"dig_id": did, "hits": hits}

    def digs(self, sid: str):
        rows = self.main.execute(
            "SELECT * FROM dig WHERE session_id=? ORDER BY created_at, rowid", (sid,)).fetchall()
        return [{**dict(r), "matched_paths": _load(r["matched_paths"], [])} for r in rows]

    def attach_artifact(self, sid: str, name: str, path: str,
                        task_id: str = "") -> dict:
        """登记一份产物：算哈希、记大小。改过没有，靠哈希说得清。"""
        f = self.local_input(path)
        if not f.is_file():
            raise FileNotFoundError("产物文件不存在：%s" % path)
        size = f.stat().st_size
        if size > MAX_ARTIFACT_BYTES:
            raise ToolError("E_SCHEMA", "产物文件不能超过 64 MiB")
        checksum = file_sha256(f)
        aid = nid("art")
        with self.main:
            self.main.execute(
                "INSERT INTO artifact(id, session_id, task_id, name, path, sha256, size,"
                " created_at) VALUES(?,?,?,?,?,?,?,?)",
                (aid, sid, task_id or "", name, str(f), checksum,
                 f.stat().st_size, now()))
        return {"artifact_id": aid, "name": name, "sha256": checksum,
                "size": f.stat().st_size}

    def artifact_get(self, sid, artifact_id):
        row = self.main.execute("SELECT * FROM artifact WHERE session_id=? AND id=?",
                                (sid, artifact_id)).fetchone()
        return dict(row) if row else None

    def find_artifact(self, sid: str, name: str):
        row = self.main.execute(
            # created_at 只到秒，同一秒内两次登记会并列；用 rowid 兜底保证取最新
            "SELECT * FROM artifact WHERE session_id=? AND name=?"
            " ORDER BY created_at DESC, rowid DESC LIMIT 1", (sid, name)).fetchone()
        return dict(row) if row else None

    def list_artifacts(self, sid: str):
        rows = self.main.execute(
            "SELECT * FROM artifact WHERE session_id=? ORDER BY created_at", (sid,)).fetchall()
        return [dict(r) for r in rows]

    def research_add(self, sid: str, question: str, findings, sources,
                     conflicts=None, decision: str = "", dig_id: str = "") -> dict:
        """一条调研留痕：问了什么、查到什么、来源在哪、有没有互相打架的结论。"""
        rid = nid("rs")
        with self.main:
            self.main.execute(
                "INSERT INTO research(id, session_id, question, findings, sources, conflicts,"
                " decision, created_at, dig_id) VALUES(?,?,?,?,?,?,?,?,?)",
                (rid, sid, question, _json(findings), _json(sources),
                 _json(conflicts or []), decision, now(), dig_id or ""),
            )
        return {"research_id": rid, "question": question,
                "findings": len(findings or []), "sources": len(sources or []),
                "conflicts": len(conflicts or []), "decision": decision or ""}

    def research_list(self, sid: str):
        rows = self.main.execute(
            "SELECT * FROM research WHERE session_id=? ORDER BY created_at, rowid", (sid,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["findings"] = _load(d.get("findings"), [])
            d["sources"] = _load(d.get("sources"), [])
            d["conflicts"] = _load(d.get("conflicts"), [])
            out.append(d)
        return out
