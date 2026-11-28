"""Assessment gates, remediation and artifact verification."""

from __future__ import annotations

import cards
import csv
from io import TextIOWrapper
from artifact_files import fingerprint
from local_inputs import open_checked
from errors import ToolError


class BandAssessment:
    def _measure_gaps(self, sid, band):
        """门要的样本量 vs 这一带**计划 / 实际**有的题量。

        治的是「4 道题要求 10/12」这类算术上的不可达：编译时会拦（n_min ≤ band.samples），
        实际样本由题上的 task.samples 累加；老路径与跑到一半的路径也要能看见缺口。
        """
        gaps = []
        gate = (band or {}).get("gate") or {}
        measure = gate.get("measure") or {}
        checks = measure.get("checks") or []
        if not checks:
            gaps.append({"kind": "no_measure", "detail": "这道门没有可执行检查项，只能靠人看"})
            return gaps
        if not (measure.get("pass_if") or "").strip():
            gaps.append({"kind": "no_pass_if",
                         "detail": "没写 pass_if：不知道几条 check 全过才算过"})
        resample = measure.get("resample") or {}
        if not resample.get("seed") or not resample.get("n"):
            gaps.append({"kind": "no_resample",
                         "detail": "没有换一批题复采样的种子与次数，一次蒙对就算过"})
        nodes = set(band.get("nodes") or [])
        rows = self.st.task_samples(sid)
        have = sum(1 for task in rows if task["node_code"] in nodes)
        for c in checks:
            fk = c.get("from_task_kind")
            allow = set(c.get("from_nodes") or nodes)
            if fk and not any((r["task_kind"] or "solve") == fk for r in rows if r["node_code"] in allow):
                gaps.append({"kind": "no_task_of_kind", "check": c.get("id"), "task_kind": fk,
                             "detail": "这条 check 声明由 %s 型题产出，但这一带（%s）一道 %s 题都没有"
                                       " —— 样本永远是 0"
                                       % (fk, "、".join(sorted(allow)), fk)})
        planned = band.get("n_tasks")
        planned = int(planned) if isinstance(planned, int) and not isinstance(planned, bool) else None
        if planned and have < planned:
            gaps.append({"kind": "ntasks_short", "planned": planned, "have": have,
                         "detail": "这一带计划 %d 道题，现在只挂了 %d 道：门要的样本可能还没产出来"
                                   % (planned, have)})
        for c in checks:
            need = c.get("n_min")
            if not need:
                continue
            need = int(need)
            fk = c.get("from_task_kind")
            allow = set(c.get("from_nodes") or nodes)
            if fk:
                # 只算这一类题、这些节点产出的样本（题上写 samples，不在 check 里乘系数）
                cap = sum(int(r["samples"] or 1) for r in rows
                          if r["node_code"] in allow and (r["task_kind"] or "solve") == fk)
            else:
                cap = sum(int(r["samples"] or 1) for r in rows if r["node_code"] in allow)
            if need > cap:
                gaps.append({"kind": "n_min_gt_samples", "check": c.get("id"),
                             "need": need, "capacity": cap,
                             "task_kind": fk,
                             "detail": "门要求 %d 份样本，这一带现有题目只能产出 %d 份"
                                       "%s" % (need, cap,
                                               "（只算 %s 型题）" % fk if fk else "")})
        return gaps

    def verify_artifacts(self, sid, band_code=""):
        """执行器 v1：把这一带 check 引用的产物逐条核对（在不在、哈希对不对）。

        只做能机械判定的部分；判不了的老实说「要人跑」，不假装验过。
        """
        spec = self.st.path_active(sid)
        bands = (spec or {}).get("spec", {}).get("bands") or []
        targets = [b for b in bands if not band_code or b.get("code") == band_code]
        out = []
        for band in targets:
            checks = ((band.get("gate") or {}).get("measure") or {}).get("checks") or []
            for check in checks:
                item = self._artifact_check(sid, band["code"], check)
                if item:
                    out.append(item)
        seen = {item.get("artifact_id") for item in out if item.get("artifact_id")}
        if spec:
            path_id = spec["id"]
            checkpoints = self.st.checkpoint_results(sid, path_id)
            for band in targets:
                code = band["code"]
                result = checkpoints.get(code, {})
                evidence_ids = [item.get("artifact_id") for item in result.get("results", {}).values()]
                evidence_ids.extend([result.get("submission_artifact_id"),
                                     (result.get("measurement") or {}).get("artifact_id")])
                for artifact_id in dict.fromkeys(evidence_ids):
                    if artifact_id and artifact_id not in seen:
                        record = self.st.artifact_get(sid, artifact_id)
                        out.append(self._registered_file({"band": code, "artifact": (record or {}).get("name", ""),
                                                          "artifact_id": artifact_id, "present": False}, record))
                        seen.add(artifact_id)
        node_bands = {node: band["code"] for band in bands for node in band["nodes"]}
        for record in self.st.list_artifacts(sid):
            if record["id"] in seen:
                continue
            task = self.st.get_task(record["task_id"]) if record["task_id"] else None
            code = node_bands.get(task["node_code"], "") if task else ""
            if not band_code or code == band_code:
                out.append(self._registered_file({"band": code, "artifact": record["name"],
                                                  "present": False}, record))
        ok = sum(item["verdict"] == "ok" for item in out)
        return {"items": out, "total": len(out), "ok": ok,
                "note": ("产物核对 %d/%d 通过；其余 check 仍需人跑"
                         % (ok, len(out))) if out else "这个范围内没有登记或引用的产物"}

    def _artifact_check(self, sid, band_code, check):
        item = {"band": band_code, "check": check.get("id"), "artifact": "", "present": False}
        if check.get("kind") == "cell_value" and (check.get("provenance") or {}).get("source") == "manual":
            return {**item, "verdict": "needs_human", "note": "人工读数，机器验不了"}
        prior = check.get("artifact_from")
        if prior:
            task_ids = {task["id"] for state in ("done", "pending")
                        for task in self.st.tasks_for_node(sid, prior, state)}
            records = [rec for rec in self.st.list_artifacts(sid) if rec.get("task_id") in task_ids]
            if not records:
                return {**item, "artifact": "from %s" % prior, "verdict": "missing_from_node"}
            results = [self._registered_file({**item, "artifact": "from %s" % prior}, rec) for rec in records]
            return next((result for result in results if result["verdict"] == "ok"), results[0])
        art = check.get("artifact") or {}
        columns = check.get("record_schema") or []
        name = art.get("name")
        if not name and not columns:
            return None
        rec = self.st.find_artifact(sid, name) if name else None
        return self._registered_file({**item, "artifact": name or ""}, rec, art.get("sha256"), columns)

    def _registered_file(self, item, record, expected=None, columns=()):
        if not record:
            return {**item, "verdict": "missing"}
        item["artifact_id"] = record["id"]
        try:
            path = self.st.local_input(record["path"])
            if not path.is_file():
                return {**item, "verdict": "missing"}
            item["present"] = True
            with open_checked(path) as stream:
                actual, _, _ = fingerprint(stream)
                expected = expected or record["sha256"]
                if actual != record["sha256"] or actual != expected:
                    mismatch = record["sha256"] if actual != record["sha256"] else expected
                    return {**item, "verdict": "hash_mismatch", "expected": mismatch[:12], "actual": actual[:12]}
                if columns:
                    stream.seek(0)
                    with TextIOWrapper(stream, encoding="utf-8-sig", newline="") as source:
                        headers = next(csv.reader(source, strict=True), [])
                    missing = [name for name in columns if name not in {value.strip() for value in headers}]
                    if missing:
                        return {**item, "verdict": "missing_column", "missing": missing[:6]}
        except FileNotFoundError:
            return {**item, "verdict": "missing"}
        except (OSError, UnicodeError, csv.Error, ToolError):
            return {**item, "verdict": "unreadable"}
        return {**item, "verdict": "ok", "sha256": actual[:12]}

    def band_gate(self, sid):
        spec = self.st.path_active(sid)
        if not spec:
            raise LookupError("还没有正在跑的路径，先走 C 段")
        payload = spec["spec"]
        names = self._names(sid)
        done = self._node_passed(sid)
        manual = self._accepted_manual_passes(sid, payload)
        latest = self.st.checkpoint_results(sid, spec["id"])
        closed = self._closed_bands(sid, spec, results=latest, manual=manual)
        band = self._unfinished_band(payload["bands"], done, closed, bool(payload.get("launch")))
        complete = band is None
        band = band or payload["bands"][-1]

        gate_type = (band.get("gate") or {}).get("type", "score")
        items = {
            "score": ["5 道综合题，限时 25 分钟", "口头讲清一道错题为什么错"],
            "time": ["一次完整计时（真实条件，不中断）", "结束后报用时与配速/节奏"],
            "demo": ["现场演示一遍，不给提示", "边做边讲为什么这样做"],
            "recall": ["不看资料复述这一段的三条主线", "再回答两个追问"],
        }[gate_type]
        gate = band.get("gate") or {}
        if payload.get("launch"):
            items = [gate["note"]]
            rules = list(gate["rubric"])
            for cid, kind in gate.get("sensory_evidence", {}).items():
                rules.append("%s 需提交%s原件和可核对的观察。" % (cid, "音频" if kind == "audio" else "图片"))
        else:
            rules = ["不查资料", "一次机会", "做完等判分，不提前问答案"]
        has_data = bool(self._attempts(sid))
        if not has_data:
            rules.insert(0, "这一段还没有任何作答记录，放行前建议先做一次测评")
        scope = self.practice_scope(sid, payload, passed=done) if payload.get("launch") else None
        checkpoint_ready = scope["checkpoint_ready"] if scope else None
        stage = self.st.get_session(sid)["stage"]
        card = cards.gate_run(band, items, rules, complete=complete, ready=checkpoint_ready,
                              review_required=complete and stage == "D")
        checkpoint = None
        if payload.get("launch") and not complete:
            checkpoint = {"task": gate["note"], "minutes": gate.get("minutes"),
                          "retest_minutes": gate.get("retest_minutes"),
                          "criteria": [{"id": "c%d" % i, "criterion": criterion}
                                       for i, criterion in enumerate(gate["rubric"], 1)],
                          "latest": latest.get(band["code"]), "numeric_rules": gate.get("numeric_rules", []),
                          "covers": gate.get("covers", {}),
                          "sensory_evidence": gate.get("sensory_evidence", {})}
            previous_check = checkpoint["latest"] or {}
            if previous_check.get("status") == "needs_review":
                changed = list(dict.fromkeys(item["node_code"] for item in previous_check["reviews"]))
                card["fields"].append({"label": "阶段待复核",
                                       "value": "以下判定已修正，原通过记录仍留档：" + "、".join(names.get(code, code)
                                                                                        for code in changed)})
            if previous_check.get("status") == "fail":
                remediation = self._checkpoint_remediation(band, previous_check)
                checkpoint["remedial_nodes"] = remediation
                card["fields"].append({"label": "建议补练", "value": [names.get(code, code) for code in remediation],
                                       "kind": "list"})
                results = previous_check.get("results", {})
                failed = [item["criterion"] for item in checkpoint["criteria"]
                          if results.get(item["id"], {}).get("status") == "fail"]
                if failed:
                    card["fields"].append({"label": "需要补练的判据", "value": failed, "kind": "list"})
                if checkpoint_ready:
                    card["actions"].insert(0, "先补练，再复测")
                    card["next_hint"] = "可以针对未通过的判据补练，再提交新的检查结果。"
        remaining = [] if complete else sorted(set(band.get("nodes", [])) - done)
        patch = self._remediation_patch(sid, band, remaining, names)
        if complete and stage == "E":
            stage = self.st.set_stage(sid, "F")["stage"]
        measure = ((band or {}).get("gate") or {}).get("measure") or {}
        check_entries = measure.get("checks", [])
        if gate.get("numeric_rules") and not any(item.get("kind") == "numeric" for item in check_entries):
            check_entries = [*check_entries, *(
                {"id": band["code"] + "_" + rule["id"], "kind": "numeric",
                 "criterion_id": rule["id"], "rule": rule} for rule in gate["numeric_rules"])]
        report = self._measure_report(sid, {**measure, "checks": check_entries},
                                      latest.get(band["code"], {}).get("results", {}))
        return {"card": card, "stage": stage, "band": band, "gate_type": gate_type,
                "complete": complete, "checkpoint": checkpoint,
                "checkpoint_results": latest,
                "measure_report": report,
                "measure_gate": {"pass_if": measure.get("pass_if"),
                                 "resample": measure.get("resample"),
                                 "n_tasks": band.get("n_tasks")},
                "measure_gaps": self._measure_gaps(sid, band),
                "patch": patch,
                "remaining": remaining,
                "remaining_names": [names.get(c, c) for c in remaining],
                "manual_passes": manual, "no_attempts": not has_data}

    def _remediation_patch(self, sid, band, remaining, names):
        patch = None
        if remaining:
            items = []
            rated = self._rated_attempts(sid, self._attempts(sid))
            for code in remaining:
                att = [a for a in rated if a.get("node_code") == code]
                last2 = att[-2:]
                streak = 2 if len(last2) == 2 and all(a["result"] in ("partial", "fail") for a in last2) else 0
                max_hint = max((a["hint_level"] for a in att), default=0)
                if streak >= 2:
                    action = "回退一步：先看解析，再换一道更简单的同考点题"
                elif max_hint >= 2:
                    action = "换一道同考点新题，这次最多用一级提示"
                elif not att:
                    action = "还没做过：先做一道摸底"
                else:
                    action = "换一道同考点新题，限时重做"
                items.append({"node_code": code, "name": names.get(code, code),
                              "attempts": len(att), "hint_max": max_hint,
                              "streak_fail": streak, "action": action})
            patch = {"version": 1, "band": band.get("code"),
                     "band_name": band.get("name"), "items": items,
                     "protocol": "同一节点连续两次不过就回退一个子技能；补测间隔 3–5 天，换题不换考点"}
            self.st.patch_save(sid, patch)
        return patch

    def _measure_report(self, sid, measure, results=None):
        report = []
        for c in measure.get("checks") or []:
            entry = {"id": c.get("id"), "kind": c.get("kind"), "status": "pending"}
            for key, val in c.items():
                if key not in ("id", "kind"):
                    entry[key] = val
            outcome = (results or {}).get(c.get("criterion_id"))
            if outcome:
                entry.update(outcome)
            art = (c.get("artifact") or {}).get("name")
            if art:
                entry["artifact_attached"] = bool(self.st.find_artifact(sid, art))
            report.append(entry)
        return report
