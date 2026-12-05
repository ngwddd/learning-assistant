"""Prerequisite readiness, progression and assessment history."""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta, timezone
import json

import learning_clock
from learning_core.disposition import is_blocked
from learning_core.domain import profile
from learning_core.method_execution import course_evidence, receipt
from assessment_policy import assessment_needs_recompile, plan_goal_changed
from learning_core.plan_upgrade import path_upgrade_status
from answer_verification import assurance
from problem_identity import QuestionSet, changed_context, objective_digest, structure_fingerprint

from learning_policy import (
    EVIDENCE_FRESH_DAYS, PASS_HINT_MAX, assessment_tag_issue, checkpoint_requires_record, has_answer, has_observation, verified_attempt,
)
from measurement import checkpoint_requires_recheck


PASS_INTERVAL_DAYS = 3


APPLICATION_TASKS = {
    "mathematics": {"solve", "judge", "build"},
    "science": {"solve", "judge", "build"},
    "programming": {"build", "debug"},
    "writing": {"build"},
    "language": {"build", "solve"},
    "running": set(),
    "general": {"solve", "build", "debug", "judge"},
}


def application_basis(attempts):
    structures = {structure_fingerprint(attempt["task_prompt"]) for attempt in attempts}
    families = {attempt["task_problem_context"].get("problem_family") for attempt in attempts}
    # The common Web generation token identifies an objective, not a certified problem family.
    declared = families - {None, "", "web_learning_objective"}
    verified = len(structures) >= 2 and (len(declared) >= 2 or not declared)
    return verified, len(structures), len(declared)


class LearningProgress:
    def _names(self, sid):
        spec = self.st.path_active(sid)
        nodes = (spec or {}).get("spec", {}).get("nodes", [])
        if not nodes:
            nodes = (self.st.map_get(sid) or {}).get("nodes", [])
        return {n["code"]: n.get("name", n["code"]) for n in nodes}

    def _attempts(self, sid, since=None):
        rows = self.st.attempts(sid)
        if not since:
            return rows
        return [a for a in rows if a["created_at"] >= since]

    def current_band(self, sid):
        """当前该过的那一带：从前往后，第一个还有未通过节点的带。"""
        spec = self.st.path_active(sid)
        if not spec:
            return None
        bands = spec["spec"]["bands"]
        done = self._node_passed(sid)
        closed = self._closed_bands(sid, spec)
        return self._unfinished_band(bands, done, closed, bool(spec["spec"].get("launch"))) or (
            bands[-1] if bands else None)

    def _accepted_manual_passes(self, sid, spec):
        protected = {band["code"] for band in spec.get("bands", [])
                     if checkpoint_requires_record(band["gate"])}
        return {row["band_code"]: row["note"] for row in self.st.manual_passes(sid)
                if row["band_code"] not in protected and has_observation(row["note"])}

    def _closed_bands(self, sid, path, *, results=None, manual=None):
        if not path:
            return set()
        if manual is None:
            manual = self._accepted_manual_passes(sid, path["spec"])
        if results is None:
            results = self.st.checkpoint_results(sid, path["id"])
        pending = {code for code, item in results.items() if item["status"] == "needs_review"}
        passed = {band["code"] for band in path["spec"].get("bands", [])
                  if (entry := results.get(band["code"])) and entry["status"] == "pass"
                  and not checkpoint_requires_recheck(band, entry)}
        method = course_evidence(self.st, sid, path)
        for band in path["spec"]["bands"]:
            required = {code: method[code] for code in band["nodes"] if code in method}
            if required and (not all(state["execution_passed"] for state in required.values())
                             or results.get(band["code"], {}).get("method_evidence") !=
                             {code: receipt(state) for code, state in required.items()}):
                pending.add(band["code"])
        return (manual.keys() | passed) - pending

    def _all_bands_closed(self, sid):
        path = self.st.path_active(sid)
        if not path:
            return False
        spec = path["spec"]
        return self._unfinished_band(spec["bands"], self._node_passed(sid), self._closed_bands(sid, path),
                                     bool(spec.get("launch"))) is None

    @staticmethod
    def _unfinished_band(bands, done, manual, require_checkpoint=False):
        return next((band for band in bands if band["code"] not in manual
                     and (require_checkpoint or not set(band["nodes"]) <= done)), None)

    def practice_scope(self, sid, spec, *, passed=None, mastery=None):
        """返回可出新题与待复习的节点，前置与阶段检查约束新路径。"""
        if not spec.get("launch"):
            return None
        bands = spec["bands"]
        active = self.st.path_active(sid)
        results = self.st.checkpoint_results(sid, active["id"])
        closed = self._closed_bands(sid, active, results=results)
        method = course_evidence(self.st, sid, active)
        done = self._node_passed(sid) if passed is None else set(passed)
        band = self._unfinished_band(bands, done, closed, require_checkpoint=True)
        completed = done | {code for item in bands if item["code"] in closed for code in item["nodes"]}
        current = set(band["nodes"]) if band else set()
        latest = results.get(band["code"], {}) if band else {}
        remedial = self._checkpoint_remediation(band, latest) if band else []
        nodes = {node["code"]: node for node in spec["nodes"]}
        ready, locked = [], {}
        missing_recheck = [item["node_code"] for item in latest.get("reviews", []) if item["node_code"] not in done]
        unfinished = [code for code in (band["nodes"] if band else []) if code not in completed]
        unfinished.extend(missing_recheck)
        for code in dict.fromkeys([*unfinished, *remedial]):
            missing = [req for req in nodes[code]["requires"] if req not in completed]
            if missing:
                locked[code] = missing
            else:
                ready.append(code)
        review = [row["node_code"] for row in self.st.review_due(sid)
                  if row["node_code"] in nodes and row["node_code"] in completed | set(ready)]
        mastery = self.mastery(sid, spec) if mastery is None else mastery
        professional = self.professional_retests(sid, spec, mastery)
        mastery_practice = self.mastery_practice(sid, spec, mastery) if band is None else {}
        for code, task in professional.items():
            if code in completed | set(ready):
                mastery_practice[code] = {**mastery_practice.get(code, {}), **task}
                if not task["available"] and code in review:
                    review.remove(code)
        ready_to_review = [code for code, item in mastery_practice.items() if item["available"]]
        current_time = learning_clock.current().astimezone(timezone.utc).isoformat(timespec="seconds")
        review = [code for code in dict.fromkeys([*ready_to_review, *review])
                  if not is_blocked(self.st.main, f"course:{sid}:{code}", current_time)]
        optional_transfer = [] if spec["launch"].get("assessment_profile") else [
            code for code, record in mastery.items()
            if code in completed and record["evidence_vector"]["D"] is True and record["evidence_vector"]["T"] is not True
            and not is_blocked(self.st.main, f"course:{sid}:{code}", current_time)]
        return {"band_code": band["code"] if band else None, "ready_nodes": ready, "locked_nodes": locked,
                "optional_transfer_nodes": optional_transfer,
                "review_nodes": review, "checkpoint_ready": bool(band) and current <= completed and not missing_recheck,
                "complete": band is None, "remedial_nodes": remedial,
                "checkpoint_reviews": [code for code, item in results.items() if item["status"] == "needs_review"],
                "mastery_practice": mastery_practice,
                "method_nodes": {code: state["status"] for code, state in method.items() if code in current},
                "method_assurance": {code: {"status": state["status"], "verified": state["verified"]}
                                     for code, state in method.items()}}

    def pending_for_scope(self, sid, scope, *, include_inconclusive=False):
        pending = self.st.unjudged(sid, include_inconclusive=include_inconclusive)
        if scope is None:
            return pending
        if not pending:
            return []
        spec = self.st.path_active(sid)["spec"]
        profile = spec["launch"].get("assessment_profile")
        allowed = set(scope["ready_nodes"]) | set(scope["review_nodes"]) | set(scope.get("optional_transfer_nodes", ()))
        allowed.update(next((band["nodes"] for band in spec["bands"] if band["code"] == scope["band_code"]), ()))
        return [row for row in pending if row["node_code"] in allowed
                and not assessment_tag_issue(profile, json.loads(row["assessment"]) if row["assessment"] else None,
                                             row["prompt"])]

    @staticmethod
    def _checkpoint_remediation(band, latest):
        if latest.get("status") != "fail":
            return []
        results = latest.get("results", {})
        checks = band["gate"].get("measure", {}).get("checks", [])
        nodes = [code for check in checks
                 if results.get(check.get("criterion_id"), {}).get("status") == "fail"
                 for code in check.get("from_nodes", band["nodes"])]
        return list(dict.fromkeys(nodes or band["nodes"]))

    def _pending(self, attempt):
        return has_answer(attempt.get("answer")) and not verified_attempt(attempt)

    def _rated_attempts(self, sid, attempts):
        guided = bool((self.st.path_active(sid) or {}).get("spec", {}).get("launch"))
        return [a for a in attempts if verified_attempt(a) or (not guided and not self._pending(a))]

    def _guided_assessments(self, sid, launch):
        profile = launch.get("assessment_profile")
        for attempt in self._attempts(sid):
            if not verified_attempt(attempt) or assessment_tag_issue(
                    profile, attempt.get("task_assessment"), attempt.get("task_prompt") or ""):
                continue
            grade = attempt.get("judge") or attempt["result"]
            if attempt.get("node_code") and grade != "undecidable":
                yield attempt, grade

    def mastery(self, sid, spec, *, evaluated=None):
        """Expose retention evidence independently from the practice unlock threshold."""
        launch = spec.get("launch")
        if not launch:
            return {}
        observed, identities, disputed, profession_attempts = {}, {}, {}, {}
        latest, explanation, helped, delayed_failures = {}, {}, set(), {}
        objectives = {node["code"]: objective_digest(node) for node in spec["nodes"]}
        objective_history = self.st.path_objective_history(sid)
        contacts = self.st.mastery_contacts(sid)
        goal = self.st.goal_get(sid) or {}
        course_domain = profile(goal)["domain"] if goal.get("terminal") else "general"
        domains = {node["code"]: profile({"terminal": node["name"]})["domain"] for node in spec["nodes"]}
        domains = {code: course_domain if domain == "general" else domain for code, domain in domains.items()}
        cutoff = learning_clock.current().astimezone(timezone.utc) - timedelta(days=EVIDENCE_FRESH_DAYS)
        for attempt, grade in (self._guided_assessments(sid, launch) if evaluated is None else evaluated):
            node = attempt["node_code"]
            objective = objectives.get(node)
            context = attempt["task_problem_context"]
            if not objective or context.get("objective_digest", objective) != objective:
                continue
            if not context.get("objective_digest") and objective_history.get(node, set()) != {objective}:
                continue
            if attempt["hint_level"]:
                helped.add(node)
                contacts.setdefault(node, []).append(datetime.fromisoformat(attempt["created_at"]).astimezone())
                continue
            family = context.get("problem_family") or ""
            if family.startswith("professional_review:"):
                profession_attempts.setdefault((node, family), []).append((attempt, grade))
                continue
            latest[node] = (attempt, grade)
            if attempt.get("task_kind") == "explain":
                explanation[node] = (attempt, grade)
                if grade != "ok":
                    # Concept explanation is its own dimension; it does not
                    # invalidate separately verified application work.
                    continue
            if grade != "ok":
                if grade == "fail" and attempt.get("task_queue_kind") == "review" and attempt.get("task_practice_role") != "transfer":
                    kinds = APPLICATION_TASKS[domains[node]]
                    application = [item for item in observed.get(node, []) if item.get("task_kind") in kinds]
                    if application_basis(application)[0] and attempt.get("task_kind") in kinds:
                        instant = learning_clock.parse_iso(attempt["created_at"]).astimezone(timezone.utc)
                        recent = [learning_clock.parse_iso(item["created_at"]).astimezone(timezone.utc) for item in application]
                        recent.extend(contact.astimezone(timezone.utc) for contact in contacts.get(node, []) if contact <= instant)
                        interval = (instant - max(recent)).total_seconds()
                        if interval >= 86400:
                            delayed_failures[node] = (attempt, int(interval))
                observed.pop(node, None)
                identities.pop(node, None)
                disputed.pop(node, None)
                continue
            history = observed.setdefault(node, [])
            if attempt["hint_level"] == 0:
                if node not in identities:
                    identities[node] = QuestionSet()
                match = identities[node].add(attempt["task_prompt"])
                if match == "distinct":
                    history.append(attempt)
                elif match == "review":
                    pending = disputed.setdefault(node, [])
                    if len(pending) < 10:
                        pending.append(attempt["task_id"])

        active = self.st.path_active(sid)
        professional = course_evidence(self.st, sid, active) if active and active["spec"] == spec else {}
        result = {}
        for node in spec["nodes"]:
            code = node["code"]
            domain = domains[code]
            successes = observed.get(code, [])
            attempts = [a for a in successes if a.get("task_kind") in APPLICATION_TASKS[domain]]
            independent, structures, families = application_basis(attempts)
            status = "independent" if independent else "initial" if code in observed else "unassessed"
            delayed = False
            delay_interval = None
            delay_record = transfer_record = None
            last_contact = None
            practice_contexts = []
            node_contacts = sorted(contacts.get(code, []))
            known_contact = node_contacts[-1] if node_contacts else None
            if attempts:
                last_contact = datetime.fromisoformat(attempts[0]["created_at"]).astimezone(timezone.utc)
            if independent:
                practice_contexts.append(attempts[0]["task_problem_context"])
                for attempt in attempts[1:]:
                    context = attempt["task_problem_context"]
                    instant = datetime.fromisoformat(attempt["created_at"]).astimezone(timezone.utc)
                    exposure_index = bisect_right(node_contacts, instant)
                    if exposure_index:
                        last_contact = max(last_contact, node_contacts[exposure_index - 1])
                    if (delayed and attempt["task_practice_role"] == "transfer"
                            and attempt.get("evidence") in ("judged", "human_review", "coach_judged")
                            and (has_observation(attempt.get("answer")) or attempt.get("transfer_support"))
                            and has_observation(context.get("transfer_criterion"))
                            and changed_context(context, practice_contexts)):
                        status = "transfer"
                        transfer_record = attempt
                        break
                    interval = instant - last_contact
                    if interval >= timedelta(hours=24):
                        delayed = True
                        delay_interval = int(interval.total_seconds())
                        delay_record = attempt
                        status = "delayed"
                    last_contact = instant
                    practice_contexts.append(context)
            outcome = ("passed" if code in observed else "needs_practice" if code in latest
                       else "assisted_only" if code in helped else None)
            if code in latest and status == "unassessed":
                status = "initial"
            if known_contact and last_contact:
                last_contact = max(last_contact, known_contact)
            delay = (last_contact + timedelta(hours=24)).astimezone(timezone.utc) if last_contact else None
            evidence = professional.get(code, {})
            verified_at = evidence.get("verified_at")
            professional_state = None
            if verified_at and (domain != "running" or evidence.get("method") == "training"):
                baseline = learning_clock.parse_iso(verified_at).astimezone(timezone.utc) + timedelta(days=1)
                professional_contacts = sorted(contacts.get(code, []))
                delay = min(baseline, delay) if delay else baseline
                family = "professional_review:" + evidence["review_id"]
                repeated, transferred, setback = None, None, None
                for record, grade in profession_attempts.get((code, family), []):
                    when = learning_clock.parse_iso(record["created_at"]).astimezone(timezone.utc)
                    seen = bisect_right(professional_contacts, when.astimezone(timezone.utc))
                    if seen and when.astimezone(timezone.utc) - professional_contacts[seen - 1] < timedelta(hours=24):
                        continue
                    if when < baseline or record.get("evidence") not in ("judged", "human_review", "coach_judged"):
                        continue
                    if grade != "ok":
                        setback = record
                        transferred = None
                        if record["task_practice_role"] != "transfer":
                            repeated = None
                        continue
                    if record["hint_level"] or not has_observation(record.get("answer")):
                        continue
                    context = record["task_problem_context"]
                    if record["task_practice_role"] != "transfer":
                        repeated = record
                        setback = None
                    elif (repeated and has_observation(context.get("transfer_criterion"))
                          and changed_context(context, [repeated["task_problem_context"]])):
                        transferred = record
                        setback = None
                if transferred:
                    status, outcome = "transfer", "passed"
                elif repeated:
                    status, outcome = "delayed", "needs_practice" if setback else "passed"
                else:
                    status, outcome = "initial", "needs_practice" if setback else "professional_pass"
                if transferred:
                    transfer_record = transferred
                if repeated:
                    delay_record = repeated
                    delay_interval = int((datetime.fromisoformat(repeated["created_at"]) -
                                          datetime.fromisoformat(verified_at)).total_seconds())
                professional_state = {"type": "professional_review", "review_id": evidence["review_id"],
                                      "verified_at": verified_at, "retest_at": baseline.isoformat(timespec="seconds"),
                                      "reassessment_attempt_id": (setback or {}).get("id"),
                                      "retest_attempt_id": (repeated or {}).get("id"),
                                      "transfer_attempt_id": (transferred or {}).get("id")}
            grade = latest.get(code, ({}, None))[1]
            failed = grade == "fail"
            explanation_result = explanation.get(code, ({}, None))[1]
            transfer_failed = (failed and latest[code][0]["task_practice_role"] == "transfer") or bool(
                professional_state and professional_state["reassessment_attempt_id"])
            latest_row = latest.get(code, ({}, None))[0]
            transfer_attempt = latest_row if latest_row.get("task_practice_role") == "transfer" else {}
            delayed_attempt = latest_row if latest_row.get("task_queue_kind") == "review" and not transfer_attempt else {}
            delay_failure, fail_interval = delayed_failures.get(code, ({}, None))
            delayed_counterevidence = bool(delay_failure and delay_failure.get("id") == latest_row.get("id"))
            if delayed_counterevidence and delay_interval is None:
                delay_interval = fail_interval
            application_attempt = latest_row if latest_row.get("task_kind") in APPLICATION_TASKS[domain] else {}
            vector = {
                "R": None,
                "U": explanation_result == "ok" if explanation_result in ("ok", "fail") else None,
                "I": True if independent else False if failed and application_attempt else None,
                "T": True if status == "transfer" else False if transfer_failed else None,
                "D": True if status in ("delayed", "transfer") else False if delayed_counterevidence else None,
            }
            basis = {"U": explanation.get(code, ({}, None))[0], "I": attempts[-1] if attempts else application_attempt,
                     "T": transfer_record or transfer_attempt, "D": delay_record or delayed_attempt}
            detail = {}
            for key, row in basis.items():
                value = vector[key]
                checked = row.get("created_at")
                state = "verified" if value is True else "counterevidence" if value is False else "unmeasured"
                if value is None and (
                    key == "U" and explanation_result == "partial" or
                    key == "I" and grade == "partial" and bool(application_attempt) or
                    key == "T" and grade == "partial" and row.get("task_practice_role") == "transfer" or
                    key == "D" and grade == "partial" and row.get("task_queue_kind") == "review"
                ):
                    state = "partial"
                stale = bool(checked and datetime.fromisoformat(checked).astimezone(timezone.utc) < cutoff)
                if key == "I" and value is True:
                    fresh_attempts = [item for item in attempts
                                      if datetime.fromisoformat(item["created_at"]).astimezone(timezone.utc) >= cutoff]
                    stale = not application_basis(fresh_attempts)[0]
                if value is not None and stale:
                    vector[key] = None
                    state = "stale"
                detail[key] = {"state": state, "last_at": checked,
                               "attempt_id": row.get("id"),
                               "task_id": row.get("task_id"),
                               "assurance": assurance(row["evidence"]) if row else None}
            detail["I"].update(structures=structures, declared_families=families,
                               sample_count=len(attempts), scope="unassisted_workspace", threshold=2,
                               attempt_ids=[attempt["id"] for attempt in attempts[-20:] if attempt.get("id")])
            if not independent and attempts and detail["I"]["state"] == "unmeasured":
                detail["I"]["state"] = "partial"
            detail["D"].update(interval_seconds=delay_interval,
                               last_known_exposure=known_contact.isoformat(timespec="seconds") if known_contact else None,
                               scope="recorded_contacts_only")
            historical_status = status
            stale = any(item["state"] == "stale" for item in detail.values())
            recent_initial = any(learning_clock.parse_iso(a["created_at"]).astimezone(timezone.utc) >= cutoff
                                 for a in successes)
            fresh_professional = bool(professional_state and
                learning_clock.parse_iso(verified_at).astimezone(timezone.utc) >= cutoff)
            if stale or professional_state and not fresh_professional:
                status = ("transfer" if vector["T"] is True and (vector["I"] is True or fresh_professional)
                          and vector["D"] is True else
                          "delayed" if vector["D"] is True and (vector["I"] is True or fresh_professional) else
                          "independent" if vector["I"] is True else
                          "initial" if recent_initial or fresh_professional else "unassessed")
                if historical_status != status:
                    outcome = "needs_practice"
            elif status == "initial" and not recent_initial and not fresh_professional and code in latest:
                if learning_clock.parse_iso(latest_row["created_at"]).astimezone(timezone.utc) < cutoff:
                    status, outcome, stale = "unassessed", "needs_practice", True
            result[code] = {"status": status, "current_mastery": status, "historical_mastery": historical_status,
                            "evidence_freshness": "stale" if stale or professional_state and not fresh_professional else
                            "unmeasured" if status == "unassessed" else "current",
                            "revalidation_required": status != historical_status,
                            "assessment_outcome": outcome, "evidence_vector": vector,
                            "evidence_details": detail,
                            "assistance_observed": code in helped,
                            "professional_evidence": professional_state,
                            "delay_due_at": delay.isoformat(timespec="seconds") if delay else None, "independent_tasks": len(attempts), "question_reviews": disputed.get(code, []),
                            "assurance": sorted({assurance(attempt["evidence"]) for attempt in attempts})}
        return result

    def professional_retests(self, sid, spec, mastery=None):
        mastery = self.mastery(sid, spec) if mastery is None else mastery
        current = learning_clock.current().astimezone(timezone.utc)
        result = {}
        for code, item in mastery.items():
            evidence = item["professional_evidence"]
            if not evidence or evidence["transfer_attempt_id"] and item["status"] == "transfer":
                continue
            transfer = bool(evidence["retest_attempt_id"] and item["evidence_vector"]["D"] is True)
            due = current if transfer else learning_clock.parse_iso(evidence["retest_at"]).astimezone(timezone.utc)
            result[code] = {"available": due <= current, "available_at": due.isoformat(timespec="seconds"),
                            "current": item["status"], "required": "transfer" if transfer else "delayed",
                            "practice_role": "transfer" if transfer else "practice",
                            "purpose": "transfer" if transfer else "delayed",
                            "professional_review_id": evidence["review_id"]}
        return result

    def mastery_practice(self, sid, spec, mastery=None):
        if not ((self.st.goal_get(sid) or {}).get("constraints") or {}).get("required_mastery"):
            return {}
        mastery = self.mastery(sid, spec) if mastery is None else mastery
        now = learning_clock.current().astimezone(timezone.utc)
        items = {}
        for code, gap in self.mastery_gaps(sid, spec, mastery).items():
            current = mastery[code]
            practice_role = "transfer" if current["status"] == "delayed" else "practice"
            needs_delay = current["status"] == "independent" and gap["required"] in ("delayed", "transfer")
            due = datetime.fromisoformat(current["delay_due_at"]) if needs_delay else now
            items[code] = {**gap, "available": due <= now, "available_at": due.isoformat(timespec="seconds"),
                           "practice_role": practice_role,
                           "purpose": "transfer" if practice_role == "transfer" else "delayed" if needs_delay
                           else "independent"}
        return items

    def graduation_plan_issues(self, sid, path, *, goal=None, upgrade=None):
        spec = path["spec"]
        if goal is None:
            goal = self.st.goal_get(sid)
        if upgrade is None:
            upgrade = path_upgrade_status(path, self.st.checkpoint_results(sid, path["id"]))
        issues = {}
        if plan_goal_changed(goal, spec):
            issues["goal_changed"] = True
        if assessment_needs_recompile(goal, spec):
            issues["assessment_changed"] = True
        if upgrade["measurement_recheck_bands"]:
            issues["measurement_recheck_bands"] = upgrade["measurement_recheck_bands"]
        if spec.get("launch") and upgrade["older_contract"]:
            issues["plan_upgrade_required"] = True
        return issues

    def graduation_basis(self, sid, path):
        checkpoints = self.st.checkpoint_results(sid, path["id"])
        latest = self.st.latest_score_revision(sid)
        attempt = self.st.latest_attempt_id(sid)
        assurance_revision = self.st.latest_assurance_revision(sid)
        return {"path_id": path["id"],
                **({"latest_attempt_id": attempt} if attempt else {}),
                "checkpoints": {code: item["eval_id"] for code, item in checkpoints.items() if item["status"] == "pass"},
                "manual_passes": {row["band_code"]: row["created_at"] for row in self.st.manual_passes(sid)},
                **({"latest_score_revision": latest} if latest else {}),
                **({"latest_assurance_revision": assurance_revision} if assurance_revision else {})}

    def _same_graduation_basis(self, sid, path, history):
        current = self.graduation_basis(sid, path)
        confirmed = history.get("basis") or {}
        if "latest_assurance_revision" not in confirmed and not self.st.latest_assurance_revision(
                sid, after_graduation=True):
            # Alpha 0.0.5/6 did not persist revisions that changed only assurance.
            current.pop("latest_assurance_revision", None)
        return confirmed == current

    def graduation_validity(self, sid, path, *, complete, mastery_gaps, stage, plan_issues=None):
        last = next(iter(self.st.graduation_history(sid, 1)), None)
        if plan_issues is None:
            plan_issues = self.graduation_plan_issues(sid, path)
        if last and plan_issues:
            status = "needs_review"
        elif stage != "G":
            status = "not_confirmed"
        elif not complete or mastery_gaps:
            status = "needs_review"
        elif not last or not self._same_graduation_basis(sid, path, last):
            status = "needs_confirmation"
        else:
            status = "valid"
        return {"status": status, "last_confirmation": last, "plan_issues": plan_issues}

    def mastery_gaps(self, sid, spec, mastery=None):
        required = ((self.st.goal_get(sid) or {}).get("constraints") or {}).get("required_mastery")
        levels = ("unassessed", "initial", "independent", "delayed", "transfer")
        if required not in levels:
            return {}
        current = self.mastery(sid, spec) if mastery is None else mastery
        return {node["code"]: {"required": required, "current": status} for node in spec["nodes"]
                if levels.index(status := current.get(node["code"], {}).get("status", "unassessed"))
                < levels.index(required)}

    def practice_evidence(self, sid, launch, *, evaluated=None):
        streak, identities = {}, {}
        for attempt, grade in (self._guided_assessments(sid, launch) if evaluated is None else evaluated):
            code = attempt["node_code"]
            if grade != "ok" or attempt["hint_level"] > PASS_HINT_MAX:
                streak.pop(code, None)
                identities.pop(code, None)
                continue
            history = streak.setdefault(code, [])
            if len(history) < 2:
                if code not in identities:
                    identities[code] = QuestionSet()
                if identities[code].add(attempt["task_prompt"]) == "distinct":
                    history.append(attempt)
        return {code: [row["id"] for row in rows] for code, rows in streak.items() if len(rows) >= 2}

    def method_aware_passes(self, sid, active, ordinary):
        method = course_evidence(self.st, sid, active)
        return (set(ordinary) - method.keys()) | {code for code, state in method.items() if state["execution_passed"]}

    def _node_passed(self, sid):
        """节点算过：最后一次做对、提示 ≤1，且复习间隔已经 ≥3 天。"""
        active = self.st.path_active(sid)
        launch = (active or {}).get("spec", {}).get("launch")
        if launch:
            return self.method_aware_passes(sid, active, self.practice_evidence(sid, launch))
        latest = {}
        for a in self._attempts(sid):
            if a.get("node_code"):
                latest[a["node_code"]] = a          # attempts 按时间升序，最后一条胜出
        reviews = {r["node_code"]: r for r in self.st.reviews(sid)}
        passed = set()
        for code, a in latest.items():
            if has_answer(a.get("answer")) and not verified_attempt(a):
                continue
            if (a.get("judge") or a["result"]) != "ok" or a["hint_level"] > PASS_HINT_MAX:
                continue
            rv = reviews.get(code)
            if rv and rv["interval_days"] >= PASS_INTERVAL_DAYS:
                passed.add(code)
        return passed

    def passed_nodes(self, sid):
        return sorted(self._node_passed(sid))
