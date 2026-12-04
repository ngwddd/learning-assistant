"""Phase 2 workflow and regression tests through the authenticated HTTP API."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from socket import create_connection
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch

from errors import ToolError
from learning_web.application import Application
from learning_web.http import make_server
from learning_web.provider import Generation
from mcp_tools.research import t_research_log, t_source_dig
from store import Store
from tests.test_phase1_http import FixtureModel, review_fixture, running


class WebModel(FixtureModel):
    aligned = True
    exercise_no = 0

    def generate(self, task, instructions, context, schema, *, max_output_tokens, on_request=None):
        if task in ("course_plan", "replan_segment"):
            sample = super().generate(task, instructions, context, schema,
                                      max_output_tokens=max_output_tokens, on_request=on_request)
            value = deepcopy(sample.value)
            if task == "replan_segment":
                band = value["bands"][0]
                skill = band["skills"][0]
                lesson = skill.pop("teaching")
                skill.update(requires=["B2", "n02"], lesson_minutes=lesson["minutes"], explanation=lesson["explanation"],
                             example_prompt=lesson["example"]["prompt"], walkthrough=lesson["example"]["walkthrough"])
                value = {"bands": [{"name": "应用：核对月度账单", "skills": [skill],
                                   **band["checkpoint"], "checkpoint_minutes": 3, "retest_minutes": 2}]}
            else:
                base = value["bands"][0]
                for n, title, dependency in ((2, "按类别核对支出", "n01"), (3, "整理季度记录", "n02"),
                                              (4, "识别记录格式", "n02")):
                    added = deepcopy(base)
                    added["name"] = title
                    added["skills"][0].update(code=f"n0{n}", name=title, requires=[dependency])
                    value["bands"].append(added)
            return Generation(value, "fixture", 100, 180)
        if on_request:
            on_request()
        if task == "guided_recall":
            return Generation({"category": "ready", "quote": ""}, "fixture", 50, 20)
        if task == "answer_review":
            value = review_fixture(context)
        elif task == "reasoning_check":
            value = {"supported": [item["id"] for item in context["checks"]]}
        elif task == "practice_alignment":
            value = {"aligned": self.aligned, "reason": "以本节实际知识点核对题目"}
        elif task == "course_first_exercise":
            sample = super().generate("course_plan", instructions, context, schema,
                                      max_output_tokens=max_output_tokens, on_request=None)
            value = {"first_exercises": sample.value["first_exercises"]}
        elif task == "practice_question":
            self.exercise_no += 1
            labels = ("图书与便当", "车费与文具", "衣物与打印", "水费与物业", "家居与电费")
            value = {"prompt": f"整理{labels[self.exercise_no - 1]}两笔独立支出，分别是7元和8元，合计多少？",
                     "reference": "两项相加得到十五元", "hints": ["找出两笔金额", "分别列出两项", "合计后核对"],
                     "minutes": 2, "answer_type": "numeric", "expected": "15",
                     "unit": "", "criteria": [{"text": "合计金额正确", "kind": "result"}]}
        elif task == "checkpoint_review":
            value = {"results": [{"id": item["id"], "status": "pass", "evidence": "按固定判据对照了两笔独立费用"}
                                  for item in context["criteria"]]}
        else:
            value = {"answer": "二细和三细的名称通常描述粗细分级。", "followups": ["为什么各店叫法不同？"]}
        return Generation(value, "fixture", 75, 40)


def expect(call, route, body, expected=200, **kwargs):
    status, value = call(route, body, **kwargs)
    if status != expected:
        raise AssertionError((route, status, value))
    return value


def create(call):
    sid = expect(call, "goals/open", {"raw_goal": "学习记账"})["session_id"]
    scope = {"session_id": sid}
    expect(call, "goals/confirm", {**scope, "terminal": "做出可核对的账单", "hours_week": 2})
    draft = expect(call, "plans/generate", scope)
    path = expect(call, "plans/publish", {"draft_id": draft["draft_id"]})
    return scope, path


class Phase2Test(unittest.TestCase):
    def test_followup_requires_every_previous_source_digest(self):
        class Tracked(WebModel):
            def generate(self, task, instructions, context, schema, **kwargs):
                if task == "knowledge_answer":
                    self.payload = context
                return super().generate(task, instructions, context, schema, **kwargs)

        model = Tracked()
        with TemporaryDirectory() as root, running(root, model) as call:
            original = expect(call, "knowledge/answer", {"question": "Explain the notes", "materials": ["Alpha", "Beta"]})
            follow = {"question": "A second question", "parent_id": original["knowledge_id"]}
            replaced = expect(call, "knowledge/answer", {**follow, "materials": ["Alpha", "Gamma"]})
            self.assertNotIn("previous_model_answer", model.payload["parent"])
            allowed = expect(call, "knowledge/answer", {**follow, "materials": ["Beta", "Alpha"]})
            self.assertIn("previous_model_answer", model.payload["parent"])
            self.assertTrue(allowed["used_materials"])
            for parent in (replaced, allowed):
                expect(call, "knowledge/answer", {**follow, "parent_id": parent["knowledge_id"], "materials": ["Alpha"]})
                self.assertNotIn("previous_model_answer", model.payload["parent"])
            expect(call, "network/translate", {"id": allowed["knowledge_id"]}, 409)

    def test_direct_and_explore_use_different_workflows_and_reference_material(self):
        class CapturingModel(WebModel):
            def generate(self, task, instructions, context, schema, **kwargs):
                self.last_prompt, self.last_context = instructions, context
                return super().generate(task, instructions, context, schema, **kwargs)

        model = CapturingModel()
        with TemporaryDirectory() as root, running(root, model) as call:
            question = "深入探索城市拥堵，我想学一点背景"
            self.assertEqual(expect(call, "knowledge/intent", {"question": question})["mode"], "explore")
            direct = expect(call, "knowledge/answer", {"mode": "answer", "question": question})
            prompt = model.last_prompt
            self.assertEqual(direct["followups"], [])
            explore = expect(call, "knowledge/answer", {"mode": "explore", "question": question,
                             "materials": ["课堂笔记摘录"]})
            self.assertTrue(explore["followups"])
            self.assertNotEqual(prompt, model.last_prompt)
            self.assertEqual(model.last_context["learner_materials"], ["课堂笔记摘录"])
            self.assertEqual(expect(call, "learning/state", {})["sessions"], [])

    def test_replanning_preserves_two_completed_chapters_and_sibling_pending_task(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, initial = create(call)
            sid = scope["session_id"]
            original = initial["first_session"]["tasks"][0]["id"]
            first_attempts = []
            for index in (1, 2):
                code = f"n0{index}"
                expect(call, "learning/lesson", {**scope, "node_code": code, "completed": True})
                ids = [original] if index == 1 else []
                for _ in range(2 - len(ids)):
                    ids.append(expect(call, "learning/next_exercise", {**scope, "node_code": code})["task_id"])
                for tid in ids:
                    submitted = expect(call, "learning/submit", {**scope, "task_id": tid, "answer": "15"})
                    self.assertEqual(submitted["assurance"], "deterministic")
                    first_attempts.append(submitted["attempt_id"])
                gate = expect(call, "learning/gate", scope)
                self.assertEqual(gate["band"]["code"], f"B{index}")
                checked = expect(call, "learning/checkpoint", {**scope, "band_code": f"B{index}",
                                 "submission": "我已分两行保存书籍和交通费，并逐笔核对实际金额。"})
                self.assertEqual((checked["status"], checked["assessment_origin"]), ("pass", "model_review"))
            with closing(Store(Path(root) / "alpha")) as store:
                untouched = store.task_add(sid, "n04", "旧课程的格式识别题")["task_id"]
                replaced = store.task_add(sid, "n03", "旧课程的季度辨析题")["task_id"]
                checks = store.checkpoint_results(sid, initial["path_id"])
            body = {**scope, "after_band": "B2", "band_codes": ["B3"], "instruction": "改成月度账单实战"}
            stale = expect(call, "plans/replan", body)
            with closing(Store(Path(root) / "alpha")) as store:
                store.task_add(sid, "n04", "其他设备新增的格式辨认练习")
            stale_result = expect(call, "plans/apply_replan", {"draft_id": stale["draft_id"]}, 409)
            self.assertEqual(stale_result["code"], "E_CONFLICT")
            new = expect(call, "plans/replan", body)
            self.assertEqual(new["diff"]["kept"], ["B1", "B2", "B4"])
            self.assertEqual(new["diff"]["removed"], ["B3"])
            req = {"draft_id": new["draft_id"]}
            other = expect(call, "plans/apply_replan", req, 404, token="beta")
            self.assertEqual(other["code"], "E_NOTFOUND")
            applied = expect(call, "plans/apply_replan", req, key="apply-once")
            self.assertEqual(applied, expect(call, "plans/apply_replan", req, key="apply-once"))
            state = expect(call, "learning/state", scope)
            self.assertEqual(state["path"]["version"], 2)
            self.assertEqual([item["code"] for item in state["path"]["spec"]["bands"]], ["B1", "B2", "B5", "B4"])
            with closing(Store(Path(root) / "alpha")) as store:
                self.assertEqual(store.get_task(untouched)["state"], "pending")
                self.assertEqual(store.get_task(replaced)["state"], "archived")
                self.assertEqual([row["id"] for row in store.attempts(sid)], first_attempts)
                latest = store.checkpoint_results(sid, applied["path_id"])
                self.assertEqual(latest["B1"]["inherited_from"], checks["B1"]["eval_id"])
                self.assertEqual(latest["B2"]["practice_evidence"], checks["B2"]["practice_evidence"])
                snapshot = store.snapshot()
                self.assertEqual(store.restore(snapshot["snapshot"])["scope"], "main")
            new_code = next(node["code"] for node in state["path"]["spec"]["nodes"] if node["code"] not in
                            {"n01", "n02", "n03", "n04"})
            self.assertIn(["n02", new_code], state["path"]["spec"]["edges"])
            expect(call, "learning/lesson", {**scope, "node_code": new_code, "completed": True})
            v2_attempts = []
            for _ in range(2):
                tid = expect(call, "learning/next_exercise", {**scope, "node_code": new_code})["task_id"]
                result = expect(call, "learning/submit", {**scope, "task_id": tid, "answer": "15"})
                v2_attempts.append(result["attempt_id"])
            checkpoint = expect(call, "learning/checkpoint", {**scope, "band_code": "B5",
                                "submission": "分两行汇总本月水费和物业费用，并逐笔对照原始账单。"})
            self.assertEqual(checkpoint["status"], "pass")
            restore = expect(call, "plans/restore_preview", {**scope, "version": 1})
            cancelled = expect(call, "plans/cancel_replan", {"draft_id": restore["draft_id"]})
            self.assertTrue(cancelled["cancelled"])
            self.assertEqual(expect(call, "learning/state", scope)["path"]["version"], 2)
            restore = expect(call, "plans/restore_preview", {**scope, "version": 1})
            expect(call, "plans/apply_replan", {"draft_id": restore["draft_id"]})
            history = expect(call, "plans/history", scope)
            self.assertEqual([row["version"] for row in history["versions"]], [3, 2, 1])
            restore = expect(call, "plans/restore_preview", {**scope, "version": 2})
            self.assertIn("B5", restore["diff"]["recovered_evidence"])
            restored = expect(call, "plans/apply_replan", {"draft_id": restore["draft_id"]})
            with closing(Store(Path(root) / "alpha")) as store:
                latest = store.checkpoint_results(sid, restored["path_id"])
                self.assertEqual(latest["B5"]["practice_evidence"][new_code], v2_attempts)
                _, completed = store.lesson_snapshot(sid, restored["path_id"])
                self.assertIn(new_code, completed)
                self.assertEqual([row["id"] for row in store.attempts(sid)], first_attempts + v2_attempts)
                snapshot = store.snapshot()
                self.assertEqual(store.restore(snapshot["snapshot"])["scope"], "main")

    def test_replan_drafts_track_pause_and_current_source_revision(self):
        with TemporaryDirectory() as root, running(root, WebModel()) as call:
            scope, _ = create(call)
            sid = scope["session_id"]
            directory = Path(root) / "alpha"
            source = directory / "notes.txt"
            contents = "用专业类别分行登记，保留原始金额用于核对。"
            source.write_bytes(contents.encode())
            with closing(Store(directory)) as store:
                scan = t_source_dig(store, {**scope, "root": str(directory), "keywords": ["登记"]})
                self.assertEqual(scan["hits"], 1)
                t_research_log(store, {**scope, "question": "如何核对记录", "findings": ["按类别分别登记"],
                                       "dig_id": scan["dig_id"], "sources": [{"title": "记录说明", "path": source.name,
                                       "locator": "首行", "quote": contents}]})
            body = {**scope, "after_band": "B2", "band_codes": ["B3"], "instruction": "改成月度账单实战"}
            self.assertEqual(expect(call, "learning/sources", scope)["sources"][0]["status"], "current")
            with patch("learning_core.planning_workflow.open_checked", side_effect=PermissionError("access denied")):
                self.assertEqual(expect(call, "learning/sources", scope)["sources"][0]["status"], "historical")
            self.assertEqual(expect(call, "learning/sources", scope)["sources"][0]["status"], "current")
            with closing(Store(directory)) as store:
                self.assertEqual(store.research_list(sid)[0]["sources"][0]["quote"], contents)
            draft = expect(call, "plans/replan", body)
            with closing(Store(directory)) as store:
                store.set_pause(sid, "2099-01-01")
            expect(call, "plans/apply_replan", {"draft_id": draft["draft_id"]}, 409)
            with closing(Store(directory)) as store:
                store.clear_pause(sid)
            draft = expect(call, "plans/replan", body)
            source.write_bytes("另一份已更新的材料".encode())
            self.assertEqual(expect(call, "learning/sources", scope)["sources"][0]["status"], "historical")
            expect(call, "plans/apply_replan", {"draft_id": draft["draft_id"]}, 409)
            source.unlink()
            self.assertEqual(expect(call, "learning/sources", scope)["sources"][0]["status"], "historical")
            self.assertEqual(expect(call, "learning/state", scope)["path"]["version"], 1)

    def test_mastery_gap_remains_actionable_after_last_checkpoint(self):
        model = WebModel()
        generate = model.generate

        def single_band(task, instructions, context, schema, **options):
            result = generate(task, instructions, context, schema, **options)
            if task == "course_plan":
                result.value["bands"] = result.value["bands"][:1]
            elif task == "practice_question" and context["assessment_purpose"] == "transfer":
                result.value.update(transfer_context="为社区活动核对跨类别预算",
                                    transfer_criterion="独立列出活动的两类开支并核对分项合计")
            return result

        model.generate = single_band
        with TemporaryDirectory() as root, running(root, model) as call:
            sid = expect(call, "goals/open", {"raw_goal": "学会分类记账"})["session_id"]
            scope = {"session_id": sid}
            expect(call, "goals/confirm", {**scope, "terminal": "独立分类记账", "constraints": {"required_mastery": "transfer"}})
            draft = expect(call, "plans/generate", scope)
            path = expect(call, "plans/publish", {"draft_id": draft["draft_id"]})
            expect(call, "learning/lesson", {**scope, "node_code": "n01", "completed": True})
            first = path["first_session"]["tasks"][0]["id"]
            second = expect(call, "learning/next_exercise", {**scope, "node_code": "n01"})["task_id"]
            for tid in (first, second):
                expect(call, "learning/submit", {**scope, "task_id": tid, "answer": "15"})
            expect(call, "learning/checkpoint", {**scope, "band_code": "B1",
                   "submission": "分别核对书籍和交通费，逐行记录类别与金额。"})
            progress = expect(call, "learning/state", scope)
            self.assertTrue(progress["practice"]["complete"])
            self.assertIn("n01", progress["mastery_gaps"])
            self.assertFalse(progress["practice"]["mastery_practice"]["n01"]["available"])
            with closing(Store(Path(root) / "alpha")) as store:
                with store.main:
                    store.main.execute("UPDATE attempt SET created_at=datetime(created_at, '-2 days') WHERE session_id=?", (sid,))
                    store.main.execute("UPDATE eval SET created_at=datetime(created_at, '-2 days') "
                                       "WHERE session_id=? AND kind='lesson_completed'", (sid,))
            exercise = {**scope, "node_code": "n01", "review": True}
            self.assertEqual(expect(call, "learning/day", scope)["next_task"]["kind"], "review")
            delayed = expect(call, "learning/next_exercise", exercise)["task_id"]
            expect(call, "learning/submit", {**scope, "task_id": delayed, "answer": "15"})
            self.assertEqual(expect(call, "learning/state", scope)["practice"]["mastery_practice"]["n01"]["purpose"],
                             "transfer")
            transfer = expect(call, "learning/next_exercise", exercise)["task_id"]
            with closing(Store(Path(root) / "alpha")) as store:
                task = store.get_task(transfer)
                self.assertEqual(task["practice_role"], "transfer")
                self.assertIn("分项合计", task["problem_context"])
            shallow = expect(call, "learning/submit", {**scope, "task_id": transfer, "answer": "15"})
            review = expect(call, "learning/evaluate", {**scope, "task_id": transfer, "attempt_id": shallow["attempt_id"]})
            self.assertEqual(review["review_status"], "needs_evidence")
            self.assertIn("n01", expect(call, "learning/state", scope)["mastery_gaps"])
            expect(call, "learning/graduate", scope, 409)
            expect(call, "learning/evaluate", {**scope, "task_id": transfer, "attempt_id": shallow["attempt_id"],
                   "supporting_evidence": "先分类为家居支出7元、电费8元。分别核对两个票据后再合计为15元。"})
            self.assertEqual(expect(call, "learning/state", scope).get("mastery_gaps", {}), {})
            expect(call, "learning/week", scope)
            expect(call, "learning/gate", scope)
            expect(call, "learning/graduate", scope)

    def test_bad_alignment_saves_an_unpublishable_outline_for_later_repair(self):
        model = WebModel()
        model.aligned = False
        with TemporaryDirectory() as root, running(root, model) as call:
            answer = expect(call, "knowledge/answer", {"question": "二细和三细有什么区别？"})
            self.assertEqual(answer["source_status"], "unverified")
            self.assertEqual(expect(call, "learning/state", {})["sessions"], [])
            saved = expect(call, "memory/save", {"front": "二细", "back": answer["answer"]})
            self.assertEqual(expect(call, "memory/list", {})["cards"][0], saved)
            self.assertEqual(expect(call, "memory/list", {}, token="beta")["cards"], [])
            sid = expect(call, "goals/open", {"raw_goal": "极限的定义"})["session_id"]
            scope = {"session_id": sid}
            expect(call, "goals/confirm", {**scope, "terminal": "学会极限定义"})
            saved = expect(call, "plans/generate", scope)
            self.assertTrue(saved["exercise_pending"])
            self.assertEqual(expect(call, "learning/state", scope)["draft"]["draft_id"], saved["draft_id"])
            expect(call, "plans/publish", {"draft_id": saved["draft_id"]}, 409)
            model.aligned = True
            fixed = expect(call, "plans/generate", {**scope, "repair_draft_id": saved["draft_id"]})
            self.assertFalse(fixed["exercise_pending"])
            self.assertEqual(fixed["outline"], saved["outline"])
            self.assertTrue(expect(call, "plans/publish", {"draft_id": fixed["draft_id"]})["first_session"]["tasks"])

    def test_explicit_banked_curve_transfer_rejects_flat_road_and_missing_component(self):
        with TemporaryDirectory() as root:
            app = Application(root, WebModel())
            context = {"first_exercise": True,
                       "learner_goal": "先讲水平路面静摩擦，再出一道独立简答，解释无摩擦倾斜弯道为什么能转弯。"}
            with self.assertRaisesRegex(ToolError, "水平分量"):
                app.check_alignment(context, [{"prompt": "平路汽车的最大速率", "reference": "静摩擦力提供向心力"}])
            with self.assertRaisesRegex(ToolError, "水平分量"):
                app.check_alignment(context, [{"prompt": "无摩擦倾斜弯道为什么能转弯", "reference": "支持力"}])

    def test_restoring_old_snapshot_does_not_reset_meter(self):
        with TemporaryDirectory() as root:
            app = Application(root, WebModel(), call_limit=1)
            with closing(Store(root)) as store:
                snapshot = store.snapshot()["snapshot"]
            app.execute("knowledge/answer", {"question": "二细是什么？"}, "one")
            with closing(Store(root)) as store:
                store.restore(snapshot)
            with self.assertRaises(ToolError) as blocked:
                app.execute("knowledge/answer", {"question": "三细是什么？"}, "two")
            self.assertEqual(blocked.exception.code, "E_MODEL_BUDGET")

    def test_repair_first_exercise_and_read_saved_feedback(self):
        class RepairThenAlign(WebModel):
            aligned = False
            repairs = 0

            def generate(self, task, instructions, context, schema, **kwargs):
                generation = super().generate(task, instructions, context, schema, **kwargs)
                if task == "course_first_exercise":
                    self.aligned = True
                    self.repairs += 1
                return generation

        with TemporaryDirectory() as root, running(root, model := RepairThenAlign()) as call:
            scope, published = create(call)
            self.assertEqual(model.repairs, 1)
            self.assertIsNone(expect(call, "learning/feedback", scope)["feedback"])
            task = published["first_session"]["tasks"][0]
            saved = expect(call, "learning/submit", {**scope, "task_id": task["id"], "answer": "15"})
            evidence = expect(call, "learning/feedback", {**scope, "attempt_id": saved["attempt_id"]})["feedback"]
            self.assertEqual(evidence["answer"], "15")
            self.assertEqual(evidence["task_id"], task["id"])
            self.assertNotIn("reference", evidence)
            expect(call, "learning/feedback", scope, 404, token="beta")

    def test_busy_model_status_and_replay_without_second_supplier_call(self):
        entered = Event()
        released = Event()

        class SlowModel(WebModel):
            def generate(self, *args, **options):
                entered.set()
                if not released.wait(30):
                    raise TimeoutError()
                return super().generate(*args, **options)

        with TemporaryDirectory() as root, running(root, SlowModel()) as call, ThreadPoolExecutor(1) as pool:
            args = {"question": "有什么区别？"}
            expect(call, "learning/state", {})
            request = pool.submit(call, "knowledge/answer", args, key="same")
            try:
                self.assertTrue(entered.wait(20))
                busy = expect(call, "knowledge/answer", args, 409, key="same")
                self.assertEqual((busy["code"], busy["status"]), ("E_MODEL_BUSY", "processing"))
            finally:
                released.set()
            status, data = request.result(timeout=30)
            self.assertEqual(status, 200)
            self.assertEqual(expect(call, "knowledge/answer", args, key="same"), data)
            with closing(Store(Path(root) / "alpha")) as store:
                self.assertEqual(store.main.execute("SELECT SUM(requests) FROM web_model_run").fetchone()[0], 1)

    def test_server_close_waits_for_disconnected_model_handler(self):
        started, release, stopped = Event(), Event(), Event()

        class DelayedModel(WebModel):
            def generate(self, *args, **options):
                started.set()
                if not release.wait(10):
                    raise TimeoutError()
                return super().generate(*args, **options)

        with TemporaryDirectory() as root:
            token = "a" * 40
            # This case times shutdown of an in-flight model, independently of first-run SQLite migration.
            with closing(Store(Path(root) / "alpha")):
                pass
            server = make_server(("127.0.0.1", 0), root, {"alpha": token}, provider=DelayedModel())
            acceptor = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            acceptor.start()

            def close_server():
                server.shutdown()
                server.server_close()
                stopped.set()

            closer = Thread(target=close_server)
            try:
                body = b'{"question":"disconnect test"}'
                headers = ("POST /v1/knowledge/answer HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                           f"Authorization: Bearer {token}\r\nIdempotency-Key: wait-close\r\n"
                           f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n").encode()
                with create_connection(server.server_address, timeout=5) as client:
                    client.sendall(headers + body)
                    self.assertTrue(started.wait(5))
                closer.start()
                self.assertFalse(stopped.wait(0.15))
            finally:
                release.set()
                if closer.ident is None:
                    closer.start()
                closer.join(10)
                acceptor.join(10)
            self.assertTrue(stopped.is_set())
            self.assertFalse(acceptor.is_alive())
            with closing(Store(Path(root) / "alpha")) as store:
                self.assertEqual(store.main.execute("SELECT SUM(requests) FROM web_model_run").fetchone()[0], 1)

    def test_retry_usage_estimates_separate_unobserved_requests(self):
        class RetryingModel(WebModel):
            def generate(self, *args, **options):
                options["on_request"]()
                return super().generate(*args, **options)

        with TemporaryDirectory() as root:
            app = Application(root, RetryingModel(), prices=(Decimal("0.3"), Decimal("1.2")))
            _, answer = app.execute("knowledge/answer", {"question": "回归用量"}, "usage")
            usage = answer["usage"]
            self.assertEqual(usage["requests"], 2)
            self.assertGreater(usage["estimated_unobserved_tokens"], 0)
            self.assertGreater(Decimal(usage["cost_usd_estimate"]), Decimal(usage["final_response_cost_usd_estimate"]))
