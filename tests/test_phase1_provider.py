"""Exercise real-response wire format and error normalization with a local stub."""

from io import BytesIO
import json
from urllib.error import HTTPError
from unittest import TestCase
from unittest.mock import patch

from errors import ToolError
from learning_web.provider import OpenAIResponses
from learning_web.prompts import EVALUATION_SCHEMA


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
