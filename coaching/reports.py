"""Daily summaries, weekly reviews and graduation."""

from __future__ import annotations

import cards
from collections import Counter
from datetime import timedelta
from answer_verification import assurance
from errors import ToolError
from learning_policy import verified_attempt, daily_cap
import learning_clock


class LearningReports:
    def wrap_up(self, sid):
        today = learning_clock.current().date().isoformat()
        mine = [a for a in self._attempts(sid) if a["created_at"].startswith(today)]
        names = self._names(sid)
        total = len(mine)
        rated = self._rated_attempts(sid, mine)
        clean = sum(1 for a in rated if a["result"] == "ok" and a["hint_level"] == 0)
        hinted = [a for a in rated if a["result"] == "ok" and a["hint_level"] >= 2]
        failed = [a for a in rated if a["result"] in ("partial", "fail")]
        pending = sum(self._pending(a) for a in mine)
        undecidable = sum(a["result"] == "undecidable" for a in mine)

        if total == 0:
            learned = "今天还没做题，所以没有可说的。明天从到期复习开始。"
        elif total == clean:
            learned = "今天 %d 道全部自己做对了，没用到提示。" % total
        else:
            learned = ("今天做了 %d 道，其中 %d 道没用提示就做对了。" % (total, clean))
            if hinted:
                learned += "另外 %d 道是看着二级以上提示做完的，" % len(hinted)
                learned += "这几道还不算会，明天会再出现。"

        if failed:
            by_node = {}
            for a in failed:
                code = a.get("node_code") or "-"
                by_node[code] = by_node.get(code, 0) + 1
            gaps_list = ["%s（错了 %d 次）" % (names.get(c, c), n) for c, n in by_node.items()]
        else:
            gaps_list = ["今天没有卡住的点"]
        if pending:
            gaps_list.append("%d 道答案待复核" % pending)
        if undecidable:
            gaps_list.append("%d 次待补证据" % undecidable)
        gaps = "；".join(gaps_list)

        due = self.st.review_due(sid)
        if pending:
            tomorrow = "先复核已经提交的答案，再安排下一轮练习。"
        elif due:
            first = names.get(due[0]["node_code"], due[0]["node_code"])
            tomorrow = "先复习「%s」，它今天到期；然后再做两道新题。" % first
        elif failed:
            code = failed[-1].get("node_code") or ""
            tomorrow = "把「%s」再补一道同类题，不给提示，过了再往下走。" % names.get(code, code)
        elif undecidable:
            tomorrow = "先补齐这几道题的作答证据。"
        elif total:
            limit = daily_cap((self.st.goal_get(sid) or {}).get("constraints", {}))
            tomorrow = ("接着做当前节点的题，每天不超过 %d 分钟。" % limit
                        if limit else "接着做当前节点的题，保持每天 20–30 分钟。")
        else:
            tomorrow = "明天先做两道题热身。"

        card = cards.wrap_up(learned=learned, gaps=gaps, tomorrow=tomorrow,
                             hints=max([a["hint_level"] for a in mine], default=0))
        return {"card": card, "stats": {"total": total, "clean": clean,
                                        "hinted": len(hinted), "failed": len(failed)}}

    def weekly(self, sid):
        since = (learning_clock.current() - timedelta(days=7)).isoformat(timespec="seconds")
        previous_since = (learning_clock.current() - timedelta(days=14)).isoformat(timespec="seconds")
        recent = self._attempts(sid, previous_since)
        week = [a for a in recent if a["created_at"] >= since]
        previous = [a for a in recent if a["created_at"] < since]
        names = self._names(sid)
        total = len(week)
        rated = self._rated_attempts(sid, week)
        clean = sum(1 for a in rated if a["result"] == "ok" and a["hint_level"] == 0)
        h1 = sum(1 for a in week if a["hint_level"] == 1)
        h2 = sum(1 for a in week if a["hint_level"] >= 2)
        fails = {}
        for a in rated:
            if a["result"] in ("fail", "partial"):
                code = a.get("node_code") or "-"
                fails[code] = fails.get(code, 0) + 1

        weak = [("%s（%d 次没做对）" % (names.get(c, c), n))
                for c, n in sorted(fails.items(), key=lambda kv: -kv[1])[:2]] or ["没有明显短板"]
        active_fails = {c: n for c, n in fails.items() if c in names}
        if not any(verified_attempt(a) for a in week):
            weak = ["本周已核实的作答证据不足，暂不能判断短板。"]
            advice = "先复核待评作答或完成一次可核验的练习，再决定下一步。"
        elif active_fails:
            top = max(active_fails, key=active_fails.get)
            advice = ("下周先把「%s」单独拉 20 分钟：看一眼解析，再做两道同类。"
                      "这一周错了 %d 次。" % (names.get(top, top), fails[top]))
        elif total and clean == total:
            advice = "这周没有错的。下周把复习清掉，再上一个新节点。"
        else:
            advice = "没有反复错的地方。下周把到期的复习做掉，别加新内容。"

        undecidable = sum(a["result"] == "undecidable" for a in week)
        verified = sum(verified_attempt(a) for a in week)
        pending = sum(self._pending(a) for a in week)
        self_reports = total - verified - pending
        previous_clean = sum(a["result"] == "ok" and a["hint_level"] == 0
                             for a in self._rated_attempts(sid, previous))
        delta = ("比上周：题量 %+d，独立做对 %+d" % (total - len(previous), clean - previous_clean)
                 if previous else "")
        hint_mix = ("独立 %d / 一级提示 %d / 二级及以上 %d ｜ 已判 %d / 待复核 %d / 自评 %d"
                    % (sum(a["hint_level"] == 0 for a in week), h1, h2, verified, pending, self_reports))
        if undecidable:
            hint_mix += " ｜ 证据不足 %d 条" % undecidable
        if delta:
            hint_mix += " ｜ " + delta
        remarks = list(dict.fromkeys(
            (a["note"] or "").strip()[:140] for a in reversed(week) if (a.get("note") or "").strip()
        ))[:2]
        weak.extend("作答备注：%s" % note for note in remarks)
        card = cards.weekly_review(
            done_rate=("做了 %d 道，其中 %d 道没靠提示就做对了。" % (total, clean))
            if total else "本周没有记录。",
            hint_mix=hint_mix, weak=weak, advice=advice)
        stats = {"total": total, "clean": clean, "h1": h1, "h2": h2,
                 "verified": verified, "pending_judge": pending, "self_report": self_reports,
                 "assurance_counts": dict(Counter(assurance(a.get("evidence")) for a in week)),
                 "undecidable": undecidable}
        self.st.eval_save(sid, "weekly", {**stats, "delta": delta, "weakest": weak,
                                          "advice": advice, "week": self._progress(sid)})
        stage = self.st.get_session(sid)["stage"]
        if stage == "D" and (total or self._all_bands_closed(sid)):
            stage = self.st.set_stage(sid, "E")["stage"]
        return {"card": card, "stage": stage, "stats": stats}

    def graduate(self, sid, preview=False):
        spec = self.st.path_active(sid)
        stage = self.st.get_session(sid)["stage"]
        if not spec or (not preview and stage not in ("F", "G")):
            raise ToolError("E_CONFLICT", "先完成当前路径的各带，再用 band_gate 确认进入 F 段")
        plan_issues = self.graduation_plan_issues(sid, spec)
        if plan_issues and not preview:
            raise ToolError("E_CONFLICT", "学习目标、考核要求或路径已变，请更新或复核后再确认结课")
        if not preview and stage in ("F", "G"):
            if self._unfinished_band(spec["spec"]["bands"], self._node_passed(sid), self._closed_bands(sid, spec),
                                     bool(spec["spec"].get("launch"))):
                raise ToolError("E_CONFLICT", "有阶段带仍待复测或确认，先查看 band_gate")
        names = self._names(sid)
        all_a = self._attempts(sid)
        ok = [a for a in self._rated_attempts(sid, all_a) if a["result"] == "ok"]
        clean = [a for a in ok if a["hint_level"] == 0]
        nodes = {node["code"] for node in spec["spec"]["nodes"]}
        practiced = {a["node_code"] for a in all_a} & nodes
        weakest = self._weakest(sid)
        if weakest:
            review = "最费劲的是「%s」——没做对次数最多。" % names.get(weakest, weakest)
        else:
            review = "没有反复卡住的点，节奏保持得不错；现在最难的是把复习队列清干净。"
        card = cards.graduation(
            result="一共做了 %d 道题，独立做对 %d 道，覆盖 %d 个能力点。"
                   % (len(all_a), len(clean), len(practiced)),
            evidence=["尝试 %d 次，记为做对 %d 次" % (len(all_a), len(ok)),
                      "复习队列里有 %d 个节点已到期" % len(self.st.review_due(sid)),
                      "路径版本 v%s" % (spec["version"] if spec else "-")],
            review=review,
            preview=preview,
        )
        mastery = self.mastery(sid, spec["spec"])
        mastery_gaps = self.mastery_gaps(sid, spec["spec"], mastery)
        if mastery_gaps and not preview:
            raise ToolError("E_CONFLICT", "以下能力尚未达到已确认的结课掌握度：" + "、".join(mastery_gaps))
        stats = {"attempts": len(all_a), "ok": len(ok)}
        if mastery:
            stats["mastery_counts"] = dict(Counter(item["status"] for item in mastery.values()))
        if not preview and stage in ("F", "G"):
            stage = self.st.complete_session(sid, stats, basis=self.graduation_basis(sid, spec))
        validity = self.graduation_validity(sid, spec, complete=self._all_bands_closed(sid),
                                             mastery_gaps=mastery_gaps, stage=stage, plan_issues=plan_issues)
        return {"card": card, "stage": stage, "stats": {**stats, "independent_correct": len(clean),
                                                        "covered": len(practiced)}, "review": review, "preview": preview,
                "mastery_gaps": mastery_gaps, "graduation_validity": validity,
                "graduation_history": self.st.graduation_history(sid)}

    def _weakest(self, sid):
        fails = {}
        for a in self._rated_attempts(sid, self._attempts(sid)):
            if a["result"] in ("partial", "fail"):
                code = a.get("node_code") or "-"
                fails[code] = fails.get(code, 0) + 1
        return max(fails, key=fails.get) if fails else ""
