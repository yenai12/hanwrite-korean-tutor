import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from gemini_service import TutorServiceError, get_tutor_response
from topics import LEVELS
from workflow import LearningSession

from test_workflow import SENTENCES, feedback

REAL_HTTPX_CLIENT = httpx.Client


class GeminiServiceTests(unittest.TestCase):
    def setUp(self):
        self.session = LearningSession.new("introduction", LEVELS[0])

    def call_with_transport(self, handler):
        client = REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler))
        # Thay tham chiếu module cục bộ, giữ nguyên class HTTPX thật cho validator SDK.
        with patch("gemini_service.httpx", SimpleNamespace(Client=lambda **kwargs: client, HTTPError=httpx.HTTPError)):
            return get_tutor_response(self.session, SENTENCES[0], "not-a-real-key", "gemini-2.5-flash")

    def test_real_sdk_generates_schema_and_parses_mock_http_response(self):
        def handler(request):
            body = json.loads(request.content)
            config = body["generationConfig"]
            self.assertEqual(config["responseMimeType"], "application/json")
            schema = config.get("responseSchema", config.get("responseJsonSchema"))
            self.assertIn("corrected_sentence", schema["properties"])
            self.assertIn("systemInstruction", body)
            self.assertNotIn("not-a-real-key", json.dumps(body))
            self.assertIn("gemini-2.5-flash", str(request.url))
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]},
                "finishReason": "STOP"}]})
        response = self.call_with_transport(handler)
        self.assertEqual(response.corrected_sentence, SENTENCES[0])

    def test_missing_key_is_handled_before_network(self):
        with self.assertRaisesRegex(TutorServiceError, "chưa sẵn sàng"):
            get_tutor_response(self.session, SENTENCES[0], "", "gemini-2.5-flash")

    def test_authentication_error_hides_secret_and_configuration_details(self):
        def handler(request):
            return httpx.Response(403, json={"error": {"code": 403, "status": "PERMISSION_DENIED",
                                                      "message": "not-a-real-key is invalid"}})
        with self.assertRaises(TutorServiceError) as raised:
            self.call_with_transport(handler)
        self.assertNotIn("not-a-real-key", str(raised.exception))
        self.assertNotIn("thanh bên", str(raised.exception))

    def test_auth_permission_and_model_failures_have_distinct_safe_support_codes(self):
        for status in (401, 403, 404):
            with self.subTest(status=status):
                def handler(request):
                    return httpx.Response(status, json={"error": {
                        "code": status, "message": "private request not-a-real-key", "status": "ERROR"}})
                with self.assertLogs("gemini_service", level="WARNING") as recorded:
                    with self.assertRaises(TutorServiceError) as raised:
                        self.call_with_transport(handler)
                message = str(raised.exception)
                self.assertIn(f"G{status}", message)
                self.assertNotIn("not-a-real-key", message)
                logs = "\n".join(recorded.output)
                self.assertIn(f"HTTP {status}", logs)
                self.assertNotIn("not-a-real-key", logs)
                self.assertNotIn(SENTENCES[0], logs)

    def test_malformed_json_is_a_friendly_error(self):
        def handler(request):
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": '{"reply_markdown":'}]}, "finishReason": "STOP"}]})
        with self.assertRaisesRegex(TutorServiceError, "cấu trúc"):
            self.call_with_transport(handler)

    def test_quota_error_does_not_leak_api_key(self):
        def handler(request):
            return httpx.Response(429, json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "not-a-real-key"}})
        with self.assertRaises(TutorServiceError) as raised:
            self.call_with_transport(handler)
        self.assertIn("hạn mức", str(raised.exception))
        self.assertNotIn("not-a-real-key", str(raised.exception))

    def test_timeout_is_a_friendly_error(self):
        def handler(request):
            raise httpx.ReadTimeout("private request data", request=request)
        with self.assertRaisesRegex(TutorServiceError, "kết nối"):
            self.call_with_transport(handler)

    def test_advanced_grammar_is_rejected(self):
        def handler(request):
            value = feedback("비가 오더라도 갈 거예요.")
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": value.model_dump_json()}]}, "finishReason": "STOP"}]})
        with self.assertRaisesRegex(TutorServiceError, "cấu trúc"):
            self.call_with_transport(handler)


if __name__ == "__main__":
    unittest.main()
