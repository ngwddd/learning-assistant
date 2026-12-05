"""Hints, explanations and settlement feedback for a single exercise."""

from learning_policy import PASS_HINT_MAX, has_answer
from storage.common import _load


HINT_LABELS = {1: "H1 指向概念", 2: "H2 给第一步", 3: "H3 给关键中间步"}


class PracticeFeedback:
    def hint(self, task_id):
        task = self.st.get_task(task_id)
        if not task:
            raise LookupError("题目不存在：%s" % task_id)
        used = int(task.get("hint_used") or 0)
        for level in range(used + 1, 4):
            text = (task.get("hint%d" % level) or "").strip()
            if text:
                break
        else:
            return {"level": used, "text": "", "exhausted": True,
                    "note": "没有更多提示，可继续尝试或查看解析。"}
        self.st.set_hint_used(task_id, level)
        return {"level": level, "label": HINT_LABELS[level], "text": text,
                "next": "再试一次；还不行再说一声。"}

    def explanation(self, task_id):
        task = self.st.get_task(task_id)
        if not task:
            raise LookupError("题目不存在：%s" % task_id)
        if task["state"] == "pending" and task.get("ref_answer"):
            self.st.set_hint_used(task_id, 3)
        answer = task.get("ref_answer") or "这道题还没写解析。"
        revision = self.st.main.execute(
            "SELECT body FROM eval WHERE session_id=? AND kind='judgment_revision' "
            "AND json_extract(body,'$.task_id')=? AND json_type(body,'$.corrected_key')='object' "
            "ORDER BY rowid DESC LIMIT 1", (task["session_id"], task_id)).fetchone()
        if revision:
            correction = _load(revision[0], {})
            key = correction["corrected_key"]
            expected = key["expected"] + (" " + key["unit"] if key.get("unit") else "")
            answer = "原解析已撤回。更正后的参考答案：" + expected + "。"
            if reason := correction.get("current", {}).get("reason"):
                answer += "\n\n人工复核说明：" + reason
        return {
            "answer": answer,
            "rule": "看完必须再做一道同考点的新题，过了才算会。",
            "node_code": task.get("node_code"),
        }

    def finish(self, task_id, result, elapsed_s=0, note="", answer="", judged_by: str = "", judge_reason=""):
        res = self.st.attempt_log(task_id, None, elapsed_s, result, note,
                                  answer=answer, judged_by=judged_by, judge_reason=judge_reason)
        result = res["result"]
        level = res["hint_level"]
        if result == "ok" and level <= PASS_HINT_MAX:
            verdict = "本题过了"
            nxt = "下一题"
        elif result == "ok":
            verdict = "做出来了，但用了 %d 级提示 —— 记为没真会，明天再测" % level
            nxt = "复习时换一道同考点的题，验证能独立完成。"
            res["next_action"] = "retry_same_node"
        elif result == "undecidable":
            verdict = "证据不足，暂不判定 —— 补上缺失的证据再来，别用「没测」冒充「不会」"
            nxt = "补齐证据，包括缺少的记录、量测或产物。"
            res["next_action"] = "provide_evidence" if not has_answer(answer) else res["next_action"]
        elif result == "partial":
            kind = self.st.get_task(task_id)["task_kind"]
            detail = {"build": "部分做到了，按判据补练未达标的操作",
                      "debug": "定位或修正完成了一部分，核对遗漏的步骤",
                      "judge": "部分判断成立，再核对遗漏的依据",
                      "explain": "讲清了一部分，再补上遗漏的依据"}
            verdict = detail.get(kind, "部分达标，先核对具体判据")
            nxt = "换一道同考点的题复测，需要时先用 explain 看解析。"
        else:
            verdict = "没过。先别急着重做，看一眼解析再回来"
            nxt = "查看未达标的判据，需要时用 explain 看解析，再换一道同考点的新题复测。"
        res["verdict"] = verdict
        res["next"] = nxt
        if result == "undecidable":
            reason = "证据不足：既不算过也不算没过，先把证据补齐（记录/量测/产物）"
        elif result != "ok":
            reason = "复习同一考点，使用新题，间隔从 1 天起。"
        elif level > PASS_HINT_MAX:
            reason = "靠 %d 级提示做出来的：明天再测一次，间隔不放大" % level
        elif level == 1:
            reason = "借助一级提示做对：按当前复习系数延长间隔，封顶 60 天"
        else:
            reason = "独立做对：按当前复习系数延长间隔，封顶 60 天"
        res["interval_reason"] = reason
        res["answer_given"] = has_answer(answer)
        if res["assurance"] == "deterministic":
            res["verification_basis"] = "preset_answer_key"
        if res["evidence"] == "self-report" and res["review_interval_days"] is None and result != "undecidable":
            res["verdict"] = "自评已记录"
            res["next_action"] = "new_task"
            res["next"] = "下一题请提交原答案供复核，或由教练依据作答现场判分。"
            res["interval_reason"] = "等有判定依据后再更新复习安排。"
        elif res["evidence"] == "self-report":
            res["next"] = "这次是自评。下次可随 finish 提交答案供 judge_answer 复核；" + nxt
        elif res["evidence"] == "pending-judge":
            res["verdict"] = "待复核"
            res["next"] = "答案已存，请用 judge_answer 记录复核结果。"
            res["interval_reason"] = "待复核后再更新复习安排。"
        if res.get("verification_note"):
            res["next"] = res["verification_note"]
        if res["review_interval_days"] is None and result == "undecidable":
            res["interval_reason"] = "等证据补齐后再更新复习安排。"
        return res
