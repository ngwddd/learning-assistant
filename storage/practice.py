"""Task queues, grading records and scheduled reviews."""

from __future__ import annotations

import learning_clock
from datetime import datetime, timedelta
from answer_verification import assurance, check_answer, validate_key
from problem_identity import check_problem_context
from errors import ToolError
from learning_policy import PENDING_PER_NODE, budget_seconds, has_answer, has_observation, verified_attempt
from domain_constants import TASK_KINDS
from storage.common import now, nid, _json, _load, transaction
from problem_identity import objective_digest


class PracticeRecords:
    def task_add(self, sid: str, node_code: str, prompt: str, kind: str = "new",
                 ref_answer: str = "", due_at: str = "", hints=None,
                 task_kind: str = "solve", samples: int = 1,
                 est_minutes: float = 0, assessment=None, verification=None, practice_role="practice",
                 problem_family=None, transfer_context=None, transfer_criterion=None, criteria=None) -> dict:
        with transaction(self.main, immediate=True):
            return self._task_add(sid, node_code, prompt, kind, ref_answer, due_at,
                                  hints, task_kind, samples, est_minutes, assessment, verification, practice_role,
                                  problem_family, transfer_context, transfer_criterion, criteria=criteria)

    def _task_add(self, sid, node_code, prompt, kind="new", ref_answer="", due_at="",
                  hints=None, task_kind="solve", samples=1, est_minutes=0, assessment=None,
                  verification=None, practice_role="practice", problem_family=None,
                  transfer_context=None, transfer_criterion=None, objective=None, criteria=None):
        """hints 是 [H1, H2, H3] 三级提示，只给方向不给答案。

        task_kind 是题型（solve/build/debug/judge/explain），和 kind（new/review）分开：
        后者是调度属性，前者是「这道题让人做什么」。
        samples 是这道题**真的能产出几份可判定样本**（如「12 个 SKU」=12）。
        门的 n_min 只能靠题上写的 samples 累加，不许在 check 里凭空乘一个系数。
        """
        validate_key(verification)
        check_problem_context(practice_role, problem_family, transfer_context, transfer_criterion)
        context = {"problem_family": problem_family or "", "transfer_context": transfer_context or "",
                   "transfer_criterion": transfer_criterion or ""}
        if criteria:
            context["grading_criteria"] = criteria
        if objective is None:
            active = self.path_active(sid)
            node = next((item for item in (active or {}).get("spec", {}).get("nodes", [])
                         if item["code"] == node_code), None)
            if node:
                objective = (active["id"], node)
        if objective:
            path_id, node = objective
            context.update(objective_digest=objective_digest(node), path_id=path_id)
        if task_kind not in TASK_KINDS:
            raise ValueError("task_kind 只能是 %s 之一" % " / ".join(TASK_KINDS))
        if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
            raise ValueError("samples 要是 ≥1 的整数（这道题产出几份样本）")
        pending = self.main.execute(
            "SELECT node_code, prompt FROM task WHERE session_id=? AND state='pending'",
            (sid,)).fetchall()
        for row in pending:
            if row["prompt"] == prompt:
                raise ValueError("这个会话里已经有一模一样的题，先做掉或删掉它")
        same = sum(1 for row in pending if row["node_code"] == node_code)
        if same >= PENDING_PER_NODE:
            raise ValueError("考点 %s 已经有 %d 道待做，先做一批再加" % (node_code, same))
        hints = list(hints or [])
        h = [*hints[:2], "\n".join(hints[2:])] if len(hints) >= 3 else hints + [""] * (3 - len(hints))
        tid = nid("k")
        self.main.execute(
            "INSERT INTO task(id, session_id, node_code, kind, task_kind, samples, prompt,"
            " ref_answer, hint1, hint2, hint3, due_at, state, created_at, est_minutes, assessment, verification, practice_role, problem_context)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (tid, sid, node_code, kind, task_kind, samples, prompt, ref_answer,
             h[0], h[1], h[2], due_at or now(), "pending", now(),
             float(est_minutes or 0), _json(assessment) if assessment else None,
             _json(verification) if verification else None, practice_role, _json(context)),
        )
        return {"task_id": tid, "node_code": node_code, "kind": kind,
                "est_minutes": float(est_minutes or 0),
                "task_kind": task_kind, "samples": samples,
                "hints": sum(1 for x in h[:3] if x)}

    def get_task(self, task_id: str):
        row = self.main.execute("SELECT * FROM task WHERE id=?", (task_id,)).fetchone()
        return dict(row) if row else None

    def pending_task_estimates(self, sid):
        return [row[0] for row in self.main.execute(
            "SELECT est_minutes FROM task WHERE session_id=? AND state='pending' AND est_minutes>0", (sid,))]

    def task_samples(self, sid):
        return [dict(row) for row in self.main.execute(
            "SELECT node_code, task_kind, samples FROM task WHERE session_id=?", (sid,))]

    def tasks_for_node(self, sid: str, node_code: str, state: str = "pending"):
        rows = self.main.execute(
            "SELECT * FROM task WHERE session_id=? AND node_code=? AND state=?"
            " ORDER BY created_at", (sid, node_code, state),
        ).fetchall()
        return [dict(r) for r in rows]

    def task_next(self, sid: str, minutes: int = 30, per_task: float = 7.0,
                  prefer_nodes=None, practice_nodes=None, review_nodes=None, lesson_minutes=None) -> dict:
        """优先安排带内到期复习，再安排新题，累计工时不超过预算。"""
        per_task = max(2.0, float(per_task))
        quota = int(minutes // per_task)
        current = now()
        rows = self.main.execute(
            "SELECT * FROM task WHERE session_id=? AND state='pending' AND due_at<=?"
            " ORDER BY (kind='review') DESC, due_at, rowid",
            (sid, current),
        ).fetchall()
        candidates = [dict(row) for row in rows]
        if practice_nodes is not None:
            candidates = [task for task in candidates
                          if task["node_code"] in (review_nodes if task["kind"] == "review" else practice_nodes)]
        elif prefer_nodes:
            in_band = [task for task in candidates if task["node_code"] in prefer_nodes]
            candidates = in_band or candidates
        tasks, lessons = [], []
        lesson_minutes = lesson_minutes or {}
        remaining = minutes
        for task in candidates:
            code = task["node_code"]
            reading = lesson_minutes.get(code, 0) if code not in lessons and task["kind"] != "review" else 0
            cost = budget_seconds(0, task["est_minutes"]) / 60 + reading
            if cost <= remaining + 1e-9:
                tasks.append(task)
                remaining -= cost
                if reading:
                    lessons.append(code)
        exercise_minutes = {}
        for task in candidates:
            node = task["node_code"]
            estimate = budget_seconds(0, task["est_minutes"]) / 60
            exercise_minutes[node] = min(exercise_minutes.get(node, estimate), estimate)
        return {"tasks": tasks, "exercise_minutes": exercise_minutes, "quota": max(quota, len(tasks)), "minutes": minutes,
                "per_task_minutes": round(per_task, 1), "lesson_nodes": lessons,
                "teaching_minutes": sum(lesson_minutes[code] for code in lessons),
                "estimated_minutes": round(minutes - remaining, 2),
                "min_required_minutes": min(
                    (budget_seconds(0, task["est_minutes"]) / 60 +
                     (lesson_minutes.get(task["node_code"], 0) if task["kind"] != "review" else 0)
                     for task in candidates), default=None)}

    def task_drop(self, tid: str) -> dict:
        """删一道题。已经有作答的不许删，免得统计口径断裂。"""
        with transaction(self.main, immediate=True):
            row = self.main.execute("SELECT id FROM task WHERE id=?", (tid,)).fetchone()
            if not row:
                raise KeyError("题不存在")
            used = self.main.execute(
                "SELECT COUNT(*) FROM attempt WHERE task_id=?", (tid,)).fetchone()[0]
            if used:
                raise ValueError("这道题已经有 %d 次作答，不能删" % used)
            self.main.execute("DELETE FROM task WHERE id=?", (tid,))
        return {"task_id": tid, "dropped": True}

    def set_hint_used(self, task_id: str, level: int) -> int:
        """把提示级落到库里，服务重启也不丢。"""
        level = max(0, min(int(level), 3))
        with transaction(self.main):
            self.main.execute("UPDATE task SET hint_used=? WHERE id=?", (level, task_id))
        return level

    def reviews(self, sid: str):
        return [dict(r) for r in self.main.execute(
            "SELECT * FROM review WHERE session_id=? ORDER BY due_at", (sid,)
        ).fetchall()]

    def attempt_log(self, task_id: str, hint_level: int | None, elapsed_s: int,
                    result: str, note: str = "", judged_by: str = "", *, answer: str = "",
                    judge_reason: str = "") -> dict:
        if result not in ("ok", "partial", "fail", "undecidable"):
            raise ValueError("result 只能是 ok / partial / fail / undecidable（证据不足）")
        aid = nid("a")
        with transaction(self.main, immediate=True):
            task = self.get_task(task_id)
            if not task:
                raise LookupError("题目不存在：%s" % task_id)
            if task["state"] != "pending":
                raise ToolError("E_CONFLICT", "这道题已经结算，请用新题复测或用 judge_answer 补充判定")
            rule = _load(task.get("verification"))
            # A behavioral transfer rubric needs the actual work even when a final key exists.
            if task["practice_role"] == "transfer" and has_answer(answer):
                result = "undecidable"
                evidence = "pending-judge"
            elif rule:
                result, judge_reason = check_answer(rule, answer)
                if result == "undecidable":
                    return {"attempt_id": None, "result": result, "assurance": "pending", "evidence": "missing",
                            "next_action": "provide_evidence", "review_interval_days": None,
                            "hint_level": int(task.get("hint_used") or 0), "checks": [], "checks_total": 0,
                            "budget_charge_s": 0, "time_is_estimated": False, "verification_note": judge_reason}
                evidence = "deterministic"
            elif judged_by == "coach":
                if not has_observation(judge_reason):
                    raise ToolError("E_SCHEMA", "教练判分须单独填写可核对的观察理由 judge_reason，说明答案或产物满足了什么")
                evidence = "coach_judged"
            else:
                evidence = "pending-judge" if has_answer(answer) else "self-report"
            checks = ([{"id": "overall", "status": result, "evidence": judge_reason.strip()}]
                      if evidence in ("coach_judged", "deterministic") else [])
            sid = task["session_id"]
            level = max(int(task.get("hint_used") or 0), hint_level or 0)
            attempted_at = now()
            self.main.execute(
                "INSERT INTO attempt(id, task_id, session_id, hint_level, elapsed_s, result,"
                " note, answer, created_at, evidence, judge_reason, judge_checks) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, task_id, sid, level, elapsed_s, result, note, answer, attempted_at, evidence, judge_reason, _json(checks)),
            )
            self.main.execute("UPDATE task SET state='done' WHERE id=?", (task_id,))
            guided = bool((self.path_active(sid) or {}).get("spec", {}).get("launch"))
            interval = None
            if self._counts_for_review({"result": result, "evidence": evidence, "answer": answer, "judge_reason": judge_reason}, guided):
                interval = self._bump_review(sid, task["node_code"], result, level, attempted_at)
        next_action = "new_task" if result == "ok" else "retry_same_node"
        if evidence == "pending-judge":
            next_action = "judge_answer"
        return {"attempt_id": aid, "next_action": next_action, "result": result, "assurance": assurance(evidence),
                "review_interval_days": interval, "hint_level": level, "evidence": evidence,
                "checks_total": len(checks), "checks": checks,
                **({"reason": judge_reason} if evidence == "deterministic" else {}),
                "budget_charge_s": budget_seconds(elapsed_s, task.get("est_minutes")),
                "time_is_estimated": not bool(elapsed_s)}

    @staticmethod
    def _counts_for_review(attempt, guided):
        verified = verified_attempt(attempt)
        if attempt.get("evidence") == "coach_judged" and not verified:
            return False
        if attempt["result"] == "undecidable":
            return False
        if has_answer(attempt.get("answer")) or guided:
            return verified
        return True

    def study_extension(self, sid, day, minutes=None):
        query = ("SELECT body FROM eval WHERE session_id=? AND kind='study_extension'"
                 " AND substr(created_at,1,10)=? ORDER BY rowid DESC LIMIT 1")
        if minutes is None:
            row = self.main.execute(query, (sid, day)).fetchone()
            return _load(row[0], {}).get("minutes", 0) if row else 0
        with transaction(self.main, immediate=True):
            if minutes != self.study_extension(sid, day):
                self._insert_eval(sid, "study_extension", {"minutes": minutes})
        return minutes

    def first_attempt_day(self, sid):
        row = self.main.execute(
            "SELECT MIN(created_at) FROM attempt WHERE session_id=?", (sid,)).fetchone()
        return row[0][:10] if row[0] else None

    def elapsed_on(self, sid, day):
        return self.elapsed_between(sid, day, (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat())

    def elapsed_between(self, sid, start, end):
        rows = self.main.execute(
            "SELECT a.elapsed_s, t.est_minutes FROM attempt a LEFT JOIN task t ON t.id=a.task_id"
            " WHERE a.session_id=? AND a.created_at>=? AND a.created_at<?", (sid, start, end),
        )
        return (sum(budget_seconds(row["elapsed_s"], row["est_minutes"]) for row in rows)
                + self.lesson_elapsed_between(sid, start, end))

    def _bump_review(self, sid: str, node_code: str, result: str, hint: int,
                     attempted_at: str) -> int:
        if not node_code:
            return 0
        row = self.main.execute(
            "SELECT * FROM review WHERE session_id=? AND node_code=?", (sid, node_code)
        ).fetchone()
        prev_int = row["interval_days"] if row else 0
        ease = row["ease"] if row else 2.5
        if result == "ok" and hint == 0:
            interval = 1 if prev_int <= 0 else min(int(round(prev_int * ease)), 60)
            ease = min(3.0, ease + 0.05)
        elif result == "ok":
            interval = max(1, int(round(max(prev_int, 1) * 0.7)))
        else:
            interval = 1
            ease = max(1.3, ease - 0.2)
        due = (datetime.fromisoformat(attempted_at) + timedelta(days=interval)).isoformat(timespec="seconds")
        self.main.execute(
            "INSERT INTO review(session_id, node_code, due_at, interval_days, ease)"
            " VALUES(?,?,?,?,?) ON CONFLICT(session_id, node_code) DO UPDATE SET"
            " due_at=excluded.due_at, interval_days=excluded.interval_days, ease=excluded.ease",
            (sid, node_code, due, interval, ease),
        )
        return interval

    def latest_attempt_id(self, sid):
        row = self.main.execute("SELECT id FROM attempt WHERE session_id=? ORDER BY rowid DESC LIMIT 1", (sid,)).fetchone()
        return row["id"] if row else None

    def attempts(self, sid: str):
        """带上所属节点和题目口径，支持归因与当前考试进度判定。"""
        rows = self.main.execute(
            "SELECT a.*, t.node_code, t.task_kind, t.kind AS task_queue_kind, t.prompt AS task_prompt, t.assessment AS task_assessment, t.practice_role AS task_practice_role,"
            " t.problem_context AS task_problem_context"
            " FROM attempt a LEFT JOIN task t ON t.id = a.task_id"
            " WHERE a.session_id=? ORDER BY a.created_at, a.rowid", (sid,)
        )
        attempts = [{**dict(row), "task_assessment": _load(row["task_assessment"]),
                     "task_problem_context": _load(row["task_problem_context"], {})} for row in rows]
        transfer = {item["id"]: item for item in attempts if item["task_practice_role"] == "transfer"}
        if transfer:
            for row in self.main.execute(
                "SELECT body FROM eval WHERE session_id=? AND kind='judgment_revision'", (sid,)
            ):
                revision = _load(row[0], {})
                item = transfer.get(revision.get("attempt_id"))
                if item is not None and has_observation(revision.get("supporting_evidence")):
                    item["transfer_support"] = True
        return attempts

    def mastery_contacts(self, sid):
        """Known exposures that can invalidate a delayed observation."""
        contacts = {}
        for row in self.main.execute(
            "SELECT kind,body,created_at FROM eval WHERE session_id=? "
            "AND kind IN ('lesson_completed','node_activity','term_review','lesson_view','video_activity','knowledge_contact')", (sid,)):
            body = _load(row["body"], {})
            if row["kind"] == "node_activity" and not body.get("exposure_event"):
                continue
            if row["kind"] == "video_activity" and body.get("action") == "skip":
                continue
            if code := body.get("node_code"):
                contacts.setdefault(code, []).append(learning_clock.parse_iso(row["created_at"]).astimezone())
        for row in self.main.execute(
            "SELECT json_extract(i.source,'$.node_code') AS code, r.exposed_at AS at "
            "FROM memory_item i JOIN recall_event r ON r.item_id=i.id "
            "WHERE json_extract(i.source,'$.session_id')=? AND r.exposed_at IS NOT NULL "
            "UNION ALL SELECT json_extract(i.source,'$.node_code'), c.exposed_at "
            "FROM memory_item i JOIN memory_contact c ON c.item_id=i.id "
            "WHERE json_extract(i.source,'$.session_id')=?", (sid, sid)):
            if row["code"]:
                contacts.setdefault(row["code"], []).append(learning_clock.parse_iso(row["at"]).astimezone())
        return contacts

    def review_due(self, sid: str):
        return [dict(r) for r in self.main.execute(
            "SELECT * FROM review WHERE session_id=? AND due_at<=? ORDER BY due_at",
            (sid, now()),
        ).fetchall()]

    def judge_answer(self, task_id: str, verdict: str, reason: str, checks=None, *, human=False, corrected_key=None, supporting_evidence=None) -> dict:
        """对最近一次作答做判定。这是「验算」的落点：谁判、判什么、凭什么。"""
        if verdict not in ("ok", "partial", "fail", "undecidable"):
            raise ValueError("verdict 只能是 ok / partial / fail / undecidable")
        checks = checks or [{"id": "overall", "status": verdict, "passed": verdict == "ok",
                             "evidence": (reason or "").strip()}]
        for check in checks:
            if not isinstance(check, dict) or not check.get("id"):
                raise ValueError("checks 每项要有 id（可选 passed / evidence）")
        with transaction(self.main, immediate=True):
            row = self.main.execute(
                "SELECT a.*, t.node_code, t.verification FROM attempt a JOIN task t ON t.id=a.task_id"
                " WHERE a.task_id=? ORDER BY a.created_at DESC, a.rowid DESC LIMIT 1",
                (task_id,)).fetchone()
            if not row:
                raise KeyError("这道题还没有作答记录")
            if row["evidence"] in ("deterministic", "human_review") and not human:
                raise ValueError("已有系统或人工判分记录")
            if not has_answer(row["answer"]):
                raise ValueError("这道题没有交有效答案，判卷没有依据 —— 先让学习者提交作答")
            if not has_observation(reason):
                raise ValueError("复核要记录具体的判定理由")
            sid = row["session_id"]
            previous_key = _load(row["verification"])
            if corrected_key is not None:
                if not human or not previous_key:
                    raise ValueError("需由人工审核修正已有答案键")
                validate_key(corrected_key)
                if check_answer(corrected_key, row["answer"])[0] != verdict:
                    raise ValueError("修正后的答案键与人工判定不一致")
                self.main.execute("UPDATE task SET verification=? WHERE id=?", (_json(corrected_key), task_id))
            current = {"result": verdict, "reason": reason, "checks": checks,
                       "assurance": "human_review" if human else "model_review"}
            previous = {"result": row["result"], "reason": row["judge_reason"], "checks": _load(row["judge_checks"], []),
                        "assurance": assurance(row["evidence"])}
            revision = self._insert_eval(sid, "judgment_revision", {
                "attempt_id": row["id"], "task_id": task_id, "node_code": row["node_code"],
                "previous": previous, "current": current,
                **({"supporting_evidence": supporting_evidence} if supporting_evidence else {}),
                **({"previous_key": previous_key, "corrected_key": corrected_key} if corrected_key is not None else {}),
            })
            self.main.execute(
                "UPDATE attempt SET judge=?, judge_reason=?, judge_checks=?,"
                " evidence=?, result=? WHERE id=?",
                (verdict, reason, _json(checks), "human_review" if human else "judged", verdict, row["id"]))
            node = row["node_code"]
            if node and (verdict != row["result"] or not row["judge"]):
                guided = bool((self.path_active(sid) or {}).get("spec", {}).get("launch"))
                self.main.execute("DELETE FROM review WHERE session_id=? AND node_code=?", (sid, node))
                history = self.main.execute(
                    "SELECT a.result, a.hint_level, a.created_at, a.judge, a.evidence, a.answer, a.judge_reason"
                    " FROM attempt a JOIN task t ON t.id=a.task_id"
                    " WHERE a.session_id=? AND t.node_code=? ORDER BY a.created_at, a.rowid",
                    (sid, node)).fetchall()
                for attempt in history:
                    if self._counts_for_review(dict(attempt), guided):
                        self._bump_review(sid, node, attempt["result"], attempt["hint_level"], attempt["created_at"])
            pending_review = []
            if node and row["result"] == "ok" and verdict != "ok" and previous["assurance"] in (
                    "deterministic", "human_review", "model_review"):
                pending_review = self._flag_checkpoint_reviews(sid, node, row, revision["eval_id"])
        passed = [c["id"] for c in checks if c.get("passed")]
        return {"attempt_id": row["id"], "judge": verdict, "reason": reason,
                "answer_chars": len(row["answer"] or ""), "assurance": "human_review" if human else "model_review",
                "checks_total": len(checks), "checks_passed": passed, "checks": checks,
                "revision_id": revision["eval_id"], "checkpoint_reviews": pending_review,
                "note": "判定依据已留痕：%d 项记录" % len(checks)}

    def unjudged(self, sid: str, *, include_inconclusive=False):
        rows = self.main.execute(
            "SELECT a.*, t.node_code, t.prompt, t.assessment FROM attempt a JOIN task t ON t.id=a.task_id"
            " WHERE a.session_id=? AND (a.judge IS NULL OR a.judge='' "
            " OR (? AND a.judge='undecidable' AND a.evidence='judged'))"
            " AND TRIM(COALESCE(a.answer, ''))<>'' AND COALESCE(a.evidence, '') NOT IN ('coach_judged','deterministic','human_review')"
            " ORDER BY a.created_at, a.rowid", (sid, include_inconclusive)).fetchall()
        return [dict(r) for r in rows if has_answer(r["answer"])]


def daily_minutes(db, observation_window, review_window):
    practice = db.execute(
        "SELECT COALESCE(SUM(json_extract(body,'$.actual_minutes')),0) FROM practice_observation "
        "WHERE occurred_at>=? AND occurred_at<?", observation_window).fetchone()[0]
    review = db.execute(
        "SELECT COALESCE(SUM(CASE WHEN a.elapsed_s>0 THEN (a.elapsed_s+59)/60 ELSE 5 END),0) "
        "FROM attempt a JOIN task t ON t.id=a.task_id WHERE t.kind='review' AND a.created_at>=? AND a.created_at<?",
        review_window).fetchone()[0]
    return practice, review

def save_daily_budget(db, begin, end, budget):
    db.execute("INSERT INTO meta VALUES ('agenda_daily_budget',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (_json({"begin": begin, "end": end, "budget": budget}),))


def daily_budget(db, begin, end):
    row = db.execute("SELECT value FROM meta WHERE key='agenda_daily_budget'").fetchone()
    override = _load(row[0], {}) if row else {}
    return override.get("budget") if override.get("begin") == begin and override.get("end") == end else None
