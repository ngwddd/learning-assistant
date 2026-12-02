"""Exercise real-response wire format and error normalization with a local stub."""

from io import BytesIO
import json
from threading import Event
from time import monotonic
from urllib.error import HTTPError
from unittest import TestCase
from unittest.mock import patch

from errors import ToolError
from learning_web.provider import DeepSeekResponses, OpenAIResponses
from learning_web.prompts import EVALUATION_SCHEMA
from tests.test_phase1_http import review_fixture


class Response(BytesIO):
    headers = {"x-request-id": "test-request"}


class ProviderTest(TestCase):
    def test_responses_structured_wire_contract(self):
        val = {"verdict": "ok", "reason": "作答与量表描述一致"}
        body = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": json.dumps(val)}]}],
            "usage": {"input_tokens": 30, "output_tokens": 21}}
        with patch("learning_web.provider.build_opener") as opener:
            opener.return_value.open.return_value = Response(json.dumps(body).encode())
            model = OpenAIResponses("test-placeholder", "configured-model", timeout=15)
            result = model.generate("answer_review", "instructions", {"answer": "test"}, EVALUATION_SCHEMA,
                                    max_output_tokens=700)
            request = opener.return_value.open.call_args.args[0]
            data = json.loads(request.data)
            self.assertEqual((result.value, result.request_id, result.input_tokens), (val, "test-request", 30))
            self.assertEqual(data["text"]["format"]["schema"], EVALUATION_SCHEMA)
            self.assertFalse(data["store"])
            self.assertNotIn("test-placeholder", request.data.decode())

    def test_quota_and_invalid_content_report_distinct_errors(self):
        model = OpenAIResponses("test-placeholder", "model")
        with patch("learning_web.provider.build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError(
                model.url, 429, "rate", {}, BytesIO(b'{"error":{"code":"insufficient_quota"}}'))
            with self.assertRaises(ToolError) as quota:
                model.generate("answer_review", "instructions", {}, EVALUATION_SCHEMA, max_output_tokens=700)
            self.assertEqual(quota.exception.code, "E_MODEL_QUOTA")
            self.assertEqual(opener.return_value.open.call_count, 1)
        with patch("learning_web.provider.build_opener") as opener:
            opener.return_value.open.return_value = Response(b'{"status":"completed","output":[null]}')
            with self.assertRaises(ToolError) as malformed:
                model.generate("answer_review", "instructions", {}, EVALUATION_SCHEMA, max_output_tokens=700)
            self.assertEqual(malformed.exception.code, "E_MODEL_OUTPUT")


    def test_deepseek_defaults_to_flash_and_accounts_for_a_429_retry(self):
        result = {"status": "completed", "id": "deepseek-response", "output": [
            {"type": "reasoning", "content": []},
            {"type": "message", "content": [{"type": "output_text",
                "text": json.dumps(review_fixture({"answer": "Both entries have a distinct category and amount."}))}]}]}
        model = DeepSeekResponses("temporary-fixture", plan_timeout=70, review_timeout=20)
        starts = []
        with patch("learning_web.provider.build_opener") as opener, patch("learning_web.provider.time.sleep"):
            opener.return_value.open.side_effect = [
                HTTPError(model.url, 429, "rate", {}, BytesIO(b'{}')),
                Response(json.dumps(result).encode())]
            actual = model.generate("answer_review", "instructions", {}, EVALUATION_SCHEMA,
                                    max_output_tokens=900, on_request=lambda: starts.append("dial"))
            calls = opener.return_value.open.call_args_list
        request = calls[0].args[0]
        body = json.loads(request.data)
        self.assertEqual(request.full_url, "https://api.deepseek.com/responses")
        self.assertEqual(body["model"], "deepseek-flash")
        self.assertEqual(body["reasoning"], {"effort": "none"})
        self.assertNotIn("strict", body["text"]["format"])
        self.assertNotIn("store", body)
        self.assertEqual((len(starts), actual.value["verdict"]), (2, "ok"))
        self.assertLessEqual(calls[1].kwargs["timeout"], calls[0].kwargs["timeout"])
        self.assertLessEqual(calls[0].kwargs["timeout"], 20)


    def test_deepseek_schema_fallback_reuses_validation_and_request_counter(self):
        def response(text):
            return Response(json.dumps({"status": "completed", "output": [
                {"type": "message", "content": [{"type": "output_text", "text": text}]}]}).encode())
        model = DeepSeekResponses("temporary-fixture")
        starts = []
        with patch("learning_web.provider.build_opener") as opener:
            opener.return_value.open.side_effect = [response('{"verdict":'), response(
                json.dumps(review_fixture({"answer": "Both amounts were checked separately."})))]
            result = model.generate("answer_review", "instructions", {}, EVALUATION_SCHEMA,
                                    max_output_tokens=900, on_request=lambda: starts.append(1))
            requests = opener.return_value.open.call_args_list
        self.assertEqual((len(starts), result.value["verdict"]), (2, "ok"))
        self.assertEqual(json.loads(requests[1].args[0].data)["text"]["format"]["type"], "json_object")

    def test_header_wait_has_wall_clock_deadline(self):
        release = Event()
        model = OpenAIResponses("fixture", "model", timeout=0.06)
        with patch("learning_web.provider.build_opener") as opener:
            opener.return_value.open.side_effect = lambda *args, **kwargs: release.wait(2)
            start = monotonic()
            try:
                with self.assertRaises(ToolError) as timeout:
                    model.generate("answer_review", "instructions", {}, EVALUATION_SCHEMA, max_output_tokens=700)
                self.assertEqual(timeout.exception.code, "E_MODEL_TIMEOUT")
                self.assertLess(monotonic() - start, 1)
            finally:
                release.set()
