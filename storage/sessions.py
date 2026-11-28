"""Sessions, confirmed goals and their notes."""

from __future__ import annotations

from datetime import datetime
from storage.common import now, nid, _json, _load, transaction


STAGES = ("A", "B", "C", "D", "E", "F", "G", "paused")
import learning_clock


class SessionRecords:
    def session_open(self, title: str, raw_goal: str) -> dict:
        sid = nid("s")
        with transaction(self.main):
            self.main.execute(
                "INSERT INTO session(id, title, raw_goal, stage, created_at) VALUES(?,?,?,?,?)",
                (sid, title, raw_goal, "A", now()),
            )
        return {"session_id": sid, "stage": "A"}

    def get_session(self, sid: str):
        row = self.main.execute("SELECT * FROM session WHERE id=?", (sid,)).fetchone()
        return dict(row) if row else None

    def set_stage(self, sid: str, stage: str) -> dict:
        if stage not in STAGES:
            raise ValueError("未知阶段 %r" % stage)
        if not self.get_session(sid):
            raise LookupError("会话不存在：%s" % sid)
        with transaction(self.main):
            self.main.execute("UPDATE session SET stage=? WHERE id=?", (stage, sid))
        return {"session_id": sid, "stage": stage}

    def goal_confirm(self, sid: str, terminal: str, deadline: str = "",
                     hours_week: float = 0, constraints=None, success_backup: str = "") -> dict:
        cons = dict(constraints or {})
        if success_backup:
            cons["success_backup"] = success_backup
        with transaction(self.main):
            self.main.execute(
                "INSERT INTO goal(session_id, terminal, deadline, hours_week, constraints, confirmed_at)"
                " VALUES(?,?,?,?,?,?)"
                " ON CONFLICT(session_id) DO UPDATE SET terminal=excluded.terminal,"
                " deadline=excluded.deadline, hours_week=excluded.hours_week,"
                " constraints=excluded.constraints, confirmed_at=excluded.confirmed_at",
                (sid, terminal, deadline, float(hours_week), _json(cons), now()),
            )
            # 状态机放在存储层：谁调用都跳不过这一步
            self.main.execute("UPDATE session SET stage='B' WHERE id=? AND stage='A'", (sid,))
        return {"session_id": sid, "terminal": terminal, "hours_week": float(hours_week),
                "stage": self.get_session(sid)["stage"]}

    def goal_get(self, sid: str):
        row = self.main.execute("SELECT * FROM goal WHERE session_id=?", (sid,)).fetchone()
        if not row:
            return None
        return {**dict(row), "constraints": _load(row["constraints"], {})}

    def sessions(self, limit: int, query: str = ""):
        rows = self.main.execute(
            "SELECT s.id AS session_id, s.title, s.stage, s.created_at, p.version AS path_version"
            " FROM session s LEFT JOIN path p ON p.session_id=s.id AND p.status='active'"
            " LEFT JOIN goal g ON g.session_id=s.id"
            " WHERE instr(lower(s.title || ' ' || s.raw_goal || ' ' || COALESCE(g.terminal, '')), lower(?))>0"
            " ORDER BY s.rowid DESC LIMIT ?", (query, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def term_upsert(self, sid: str, term: str, senses, chosen: str, basis) -> dict:
        tid = nid("t")
        with transaction(self.main):
            self.main.execute(
                "INSERT INTO term(id, session_id, term, senses, chosen, basis, created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (tid, sid, term, _json(senses), chosen, _json(basis), now()),
            )
        return {"term_id": tid, "term": term, "chosen": chosen}

    def note_upsert(self, sid: str, kind: str, body_md: str, sources=None,
                    replace: bool = True, audience: str = "") -> dict:
        if kind not in ("brief", "backdrop", "weekly", "report", "patch"):
            raise ValueError("note.kind 只能是 brief / backdrop / weekly / report / patch")
        n = nid("nt")
        with transaction(self.main):
            if replace:
                if kind == "brief" and audience:
                    # 同一目标、不同水平各存一份，互不覆盖
                    self.main.execute(
                        "DELETE FROM note WHERE session_id=? AND kind=? AND audience=?",
                        (sid, kind, audience))
                elif kind == "brief":
                    self.main.execute(
                        "DELETE FROM note WHERE session_id=? AND kind=?"
                        " AND (audience IS NULL OR audience='')", (sid, kind))
                else:
                    self.main.execute(
                        "DELETE FROM note WHERE session_id=? AND kind=?", (sid, kind))
            self.main.execute(
                "INSERT INTO note(id, session_id, kind, body_md, sources, audience,"
                " created_at) VALUES(?,?,?,?,?,?,?)",
                (n, sid, kind, body_md, _json(sources or []), audience, now()),
            )
            if kind == "brief":
                # B→C 的唯一触发点：有简报才允许出方案
                self.main.execute("UPDATE session SET stage='C' WHERE id=? AND stage='B'", (sid,))
        return {"note_id": n, "kind": kind, "chars": len(body_md),
                "stage": self.get_session(sid)["stage"]}

    def note_audiences(self, sid, kind):
        return [row[0] for row in self.main.execute(
            "SELECT audience FROM note WHERE session_id=? AND kind=? ORDER BY created_at DESC, rowid DESC",
            (sid, kind),
        )]

    def note_get(self, sid: str, kind: str, audience: str = None):
        if audience:
            row = self.main.execute(
                "SELECT * FROM note WHERE session_id=? AND kind=? AND audience=?"
                " ORDER BY created_at DESC, rowid DESC LIMIT 1", (sid, kind, audience)).fetchone()
        else:
            row = self.main.execute(
                "SELECT * FROM note WHERE session_id=? AND kind=?"
                " ORDER BY created_at DESC, rowid DESC LIMIT 1", (sid, kind)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["sources"] = _load(d.get("sources"), [])
        return d

    def set_pause(self, sid: str, until: str) -> dict:
        """考试周 / 比赛周让路：到 until（ISO 日期）之前不出日常任务。"""
        if not self.get_session(sid):
            raise LookupError("会话不存在：%s" % sid)
        with transaction(self.main):
            self.main.execute("UPDATE session SET paused_until=? WHERE id=?", (until, sid))
        return {"session_id": sid, "paused_until": until}

    def clear_pause(self, sid: str) -> dict:
        with transaction(self.main):
            self.main.execute("UPDATE session SET paused_until=NULL WHERE id=?", (sid,))
        return {"session_id": sid, "paused_until": None}

    def is_paused(self, sid: str):
        row = self.main.execute(
            "SELECT paused_until FROM session WHERE id=?", (sid,)
        ).fetchone()
        if not row or not row["paused_until"]:
            return None
        try:
            until = datetime.strptime(row["paused_until"], "%Y-%m-%d").date()
        except ValueError:
            return None
        if until > learning_clock.current().date():
            return row["paused_until"]
        return None
