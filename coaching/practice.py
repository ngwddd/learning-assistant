"""Daily budget, tasks, hints and response settlement."""

from __future__ import annotations

import cards
import json
import statistics
from math import ceil
from datetime import datetime
from learning_policy import budget_seconds
from learning_core.lessons import lesson_inventory, lesson_view
from coaching.budget import daily_budget, time_options
import learning_clock
from term_reviews import due_term_reviews


def _public_task(task):
    """去掉提示与答案：题目给用户看，提示只能通过 hint_next 一级一级放。"""
    t = dict(task)
    for key in ("hint1", "hint2", "hint3", "ref_answer"):
        t.pop(key, None)
    context = t.pop("problem_context", None)
    if context:
        t.update({key: value for key, value in json.loads(context).items() if value and key != "grading_criteria"})
    rule = t.pop("verification", None)
    if rule:
        verification = json.loads(rule)
        t["verification_type"] = verification["type"]
        if verification.get("unit"):
            t["answer_unit"] = verification["unit"]
    assessment = t.pop("assessment", None)
    if assessment:
        t["assessment"] = json.loads(assessment)
    return t


class DailyPractice:
    def _per_task_minutes(self, sid, fallback=7.0):
        """优先取待做题的估时中位数，否则用历史用时。"""
        estimates = self.st.pending_task_estimates(sid)
        if estimates:
            return max(1.0, statistics.median(estimates))
        durs = [a["elapsed_s"] / 60.0 for a in self.st.attempts(sid) if a["elapsed_s"]]
        if len(durs) < 3:
            return fallback
        med = statistics.median(durs)
        return max(2.0, min(round(med, 1), 25.0))

    def _progress(self, sid):
        """第几周 / 共几周：用会话开始时间和路径里的 schedule 算。"""
        spec = self.st.path_active(sid)
        weeks = ((spec or {}).get("spec", {}).get("schedule", {}) or {}).get("weeks")
        session = self.st.get_session(sid)
        if not weeks or not session:
            return ""
        start = datetime.fromisoformat(session["created_at"])
        week_no = (learning_clock.current() - start).days // 7 + 1
        count = ceil(weeks)
        week_no = max(1, min(week_no, count))
        return "第 %d / %d 周" % (week_no, count)

    def daily_study(self, sid, minutes=None, *, extension_minutes=None, lesson_only=False):
        result = self.today(sid, minutes, extension_minutes=extension_minutes, lesson_only=lesson_only)
        if not result["paused_until"]:
            result.pop("paused_until")
        result["tasks"] = [_public_task(task) for task in result["tasks"]]
        return {"ok": True, "per_task_minutes": None, "practice": None, **result}

    def today(self, sid, minutes=None, *, extension_minutes=None, lesson_only=False):
        active = self.st.path_active(sid)
        spec = (active or {}).get("spec", {})
        budget = daily_budget(self.st, sid, spec, minutes, extension_minutes)
        requested_minutes = minutes
        minutes = budget["minutes"]
        available_today = budget["remaining_daily_minutes"]
        if available_today is None:
            available_today = budget["remaining_weekly_minutes"]
        paused = self.st.is_paused(sid)
        if paused:
            return {**budget, "minutes": 0, "card": None, "tasks": [], "quota": 0,
                    "lessons": [], "missing_lessons": [], "term_reviews": [], "estimated_minutes": 0,
                    "teaching_minutes": 0, "paused_until": paused,
                    "warnings": [], "time_options": [],
                    "message": "暂停至 %s，恢复后可以继续到期复习。" % paused}
        practice = self.practice_scope(sid, spec)
        teaching, completed_lessons = lesson_inventory(self.st, active)
        term_reviews = due_term_reviews(self.st, active, teaching, learning_clock.current().date())
        per = self._per_task_minutes(sid)
        patch = self.st.latest_patch(sid) or {}
        patch_nodes = [i["node_code"] for i in (patch.get("items") or [])]
        if practice:
            code = practice["band_code"]
            band = next((item for item in spec["bands"] if item["code"] == code), None)
        else:
            band = self.current_band(sid)
        band_nodes = set((band or {}).get("nodes") or [])
        res, unread, ready, minutes = self._schedule_work(
            sid, practice, teaching, completed_lessons, band_nodes, per, minutes, available_today,
            lesson_only=lesson_only, allow_longer=requested_minutes is None,
        )
        budget["minutes"] = minutes
        tasks = res["tasks"]
        if patch_nodes:                      # 补丁节点排前面（同带内优先）
            tasks.sort(key=lambda t: (0 if t.get("node_code") in band_nodes else 1,
                                      0 if t.get("node_code") in patch_nodes else 1))
        names = self._names(sid)
        focus = "今天先复习到期的题" if tasks and tasks[0]["kind"] == "review" else "新内容"
        if tasks:
            code = tasks[0].get("node_code") or ""
            mode = "新学"
            if tasks[0]["kind"] == "review":
                mode = "复习"
            elif practice and code in practice["remedial_nodes"]:
                mode = "补练"
            focus = "%s（%s）" % (names.get(code, code), mode)
        for t in tasks:
            t["in_band"] = (t.get("node_code") in band_nodes) if band else True
        today_lessons = [lesson_view(spec, code, teaching[code]) for code in res["lesson_nodes"]]
        missing_lessons = []
        if practice:
            missing_lessons = [code for code in ready if code not in teaching]
        if not tasks and not today_lessons:
            first = next((code for code in unread if teaching[code]["minutes"] <= minutes), None)
            if first:
                today_lessons.append(lesson_view(spec, first, teaching[first]))
                res["teaching_minutes"] = res["estimated_minutes"] = teaching[first]["minutes"]
        next_action, next_step, next_task, pending_task_id = self._next_work(
            sid, practice, res, today_lessons, missing_lessons, unread, names,
            minutes, available_today, lesson_only,
        )
        options = time_options(budget, res, today_lessons, unread, teaching)
        if lesson_only:
            for option in options:
                if option.get("tool") == "day_start":
                    option["lesson_only"] = True
        card = cards.daily_task(
            [{"kind": t["kind"], "node_code": t.get("node_code"), "prompt": t["prompt"],
              "in_band": t["in_band"], "est_minutes": budget_seconds(0, t.get("est_minutes")) / 60}
             for t in tasks],
            minutes, focus, node_names=names, progress=self._progress(sid), per_task=per,
            next_hint=next_step, lessons=today_lessons, time_options=options)
        handoff = self._day_handoff(sid, card, tasks, today_lessons, term_reviews, next_action, pending_task_id)
        if practice and practice["checkpoint_ready"] and practice["remedial_nodes"]:
            card["actions"].append("准备好后可以重新检查")
        warn = budget["budget_warnings"] + self._daily_warnings(sid, spec, practice, res, minutes)
        if missing_lessons:
            warn.append("以下考点可用 lesson_upsert 补充讲解：" + "、".join(missing_lessons))
        return {**budget, "card": card, "tasks": tasks, "quota": res["quota"], "warnings": warn,
                "per_task_minutes": per, "paused_until": None,
                "estimated_minutes": res["estimated_minutes"], "practice": practice,
                "lessons": today_lessons, "missing_lessons": missing_lessons, "term_reviews": term_reviews,
                "teaching_minutes": res["teaching_minutes"], "time_options": options, "next_action": card["next_tool"],
                "next_task": next_task, "pending_task_id": pending_task_id, "next_step": handoff}

    @staticmethod
    def _day_handoff(sid, card, tasks, lessons, term_reviews, next_action, pending_task_id):
        if next_action == "judge_answer":
            card["actions"] = ["复核已提交答案"]
        elif next_action == "task_add":
            card["actions"] = ["请教练准备下一道练习"]
            card["title"] = "下一道练习待准备"
        if term_reviews:
            names_to_review = [item["term"] for group in term_reviews for item in group["cards"]]
            card["fields"].append({"label": "术语回看", "value": names_to_review, "kind": "list"})
            card.setdefault("actions", []).append("回看今天到期的术语")
            if not next_action and not tasks and not lessons:
                card["title"] = "今天可以回看术语"
                next_action = "lesson_get"
        if next_action:
            card["next_tool"] = next_action
        handoff = None
        if pending_task_id:
            handoff = {"tool": "judge_answer", "arguments": {"session_id": sid, "task_id": pending_task_id}}
        elif lessons:
            handoff = {"tool": "lesson_get", "arguments": {"session_id": sid, "node_code": lessons[0]["node_code"]}}
        elif next_action == "lesson_get" and term_reviews:
            handoff = {"tool": "lesson_get", "arguments": {"session_id": sid, "node_code": term_reviews[0]["node_code"]}}
        elif next_action == "band_gate":
            handoff = {"tool": "band_gate", "arguments": {"session_id": sid}}
        return handoff

    def _schedule_work(self, sid, practice, teaching, completed_lessons, band_nodes, per,
                       minutes, available_today, *, lesson_only, allow_longer):
        selection = {
            "per_task": per, "prefer_nodes": band_nodes or None,
            "practice_nodes": set(practice["ready_nodes"]) if practice else None,
            "review_nodes": set(practice["review_nodes"]) if practice else None,
            "lesson_minutes": {code: item["minutes"] for code, item in teaching.items()
                               if code not in completed_lessons},
        }
        if lesson_only:
            selection.update(practice_nodes=set(), review_nodes=set())
        ready = practice["ready_nodes"] if practice else list(teaching)
        unread = [code for code in ready if code in selection["lesson_minutes"]]
        res = self.st.task_next(sid, minutes, **selection)
        # A flexible sitting can grow to fit the next complete lesson or exercise.
        if allow_longer and not res["tasks"]:
            next_work = [selection["lesson_minutes"][code] for code in unread]
            if res["min_required_minutes"]:
                next_work.append(res["min_required_minutes"])
            needed = min(next_work, default=minutes)
            if needed > minutes and (available_today is None or needed <= available_today):
                minutes = ceil(needed)
                res = self.st.task_next(sid, minutes, **selection)
        return res, unread, ready, minutes

    def _next_work(self, sid, practice, result, lessons, missing_lessons, unread, names,
                   minutes, available, lesson_only):
        tasks = result["tasks"]
        if lessons:
            return "lesson_get", "先读本节讲解和例子，理解后再练。", None, None
        if lesson_only:
            return None, "当前没有可安排的讲解，可以查看进度或调整本次时间。", None, None
        if practice and not tasks:
            pending = self.pending_for_scope(sid, practice)
            if pending:
                return "judge_answer", "先复核已经提交的答案，再决定要练哪一题。", None, pending[0]["task_id"]
            reviews = practice["review_nodes"]
            nodes = reviews or practice["ready_nodes"]
            if minutes and nodes and not (result["min_required_minutes"] or unread):
                code = nodes[0]
                task = {"node_code": code, "minutes": minutes}
                if reviews:
                    task["kind"] = "review"
                target = practice["mastery_practice"].get(code)
                if target and target["available"]:
                    task.update(practice_role=target["practice_role"], assessment_purpose=target["purpose"])
                    hint = "「%s」还需要 %s 练习。请教练准备一道没做过的题。"
                    label = {"transfer": "新情境迁移", "delayed": "延迟复测", "independent": "独立作答"}[target["purpose"]]
                    return "task_add", hint % (names.get(code, code), label), task, None
                kind = "复习题" if reviews else "补练题" if code in practice["remedial_nodes"] else "新题"
                hint = "还有 %d 个能力点可练。「%s」正在等教练准备%s，准备好后可继续。"
                return "task_add", hint % (len(nodes), names.get(code, code), kind), task, None
        if missing_lessons and minutes and not tasks:
            return None, "当前考点没有讲解，先请教练补上基础概念和例题。", None, None
        if practice and practice["checkpoint_ready"] and not tasks and not practice["remedial_nodes"]:
            return "band_gate", "准备好后可查看当前阶段的检查任务。", None, None
        if practice and practice["mastery_practice"] and not tasks and not any(
                item["available"] for item in practice["mastery_practice"].values()):
            earliest = min(item["available_at"] for item in practice["mastery_practice"].values())
            return None, "下一次专项复测可在 %s 开始。" % earliest.replace("T", " "), None, None
        return None, self._daily_next_step(practice, result, available, minutes), None, None

    @staticmethod
    def _daily_next_step(practice, res, available_today, minutes):
        next_step = ""
        if not res["tasks"] and (practice or available_today == 0):
            if available_today == 0:
                next_step = "当前时间已用完，下次从这个考点继续。"
            elif required := res["min_required_minutes"]:
                next_step = "当前最短题目约需 %g 分钟，可以请教练把它拆小。" % required
            elif practice["review_nodes"] or practice["ready_nodes"]:
                next_step = "请教练为当前能力点准备一道能在 %d 分钟内完成的题。" % minutes
            elif practice["checkpoint_ready"]:
                next_step = "完成本阶段检查，确认结果后再解锁下一阶段。"
            else:
                next_step = "查看结课总结，或等下一轮复习。"
        return next_step

    def _daily_warnings(self, sid, spec, practice, res, minutes):
        bands = spec.get("bands") or []
        warn = []
        required = res["min_required_minutes"]
        if not res["tasks"] and required is not None:
            warn.append("最短的待做题约需 %g 分钟，超出今天的 %d 分钟预算" % (required, minutes))
        if practice is None and bands:
            codes = {task["node_code"] for task in self.st.task_samples(sid)}
            covered = sum(bool(codes.intersection(band.get("nodes") or [])) for band in bands)
            if covered * 2 < len(bands):
                warn.append("样题只覆盖 %d / %d 个阶段带，可为后续阶段补练习。" % (covered, len(bands)))
        return warn
