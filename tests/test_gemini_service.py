import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from gemini_service import TutorServiceError, get_tutor_response
from settings import DEFAULT_MODEL
from topics import LEVELS
from workflow import LearningSession

from test_workflow import SENTENCES, feedback

REAL_HTTPX_CLIENT = httpx.Client


class GeminiServiceTests(unittest.TestCase):
    def setUp(self):
        self.session = LearningSession.new("introduction", LEVELS[0])

    def call_with_transport(self, handler, model=DEFAULT_MODEL):
        client = REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler))
        # Thay tham chiếu module cục bộ, giữ nguyên class HTTPX thật cho validator SDK.
        with patch("gemini_service.httpx", SimpleNamespace(Client=lambda **kwargs: client, HTTPError=httpx.HTTPError)):
            return get_tutor_response(self.session, SENTENCES[0], "not-a-real-key", model)

    def test_real_sdk_generates_schema_and_parses_mock_http_response(self):
        def handler(request):
            body = json.loads(request.content)
            config = body["generationConfig"]
            self.assertEqual(config["responseMimeType"], "application/json")
            schema = config.get("responseSchema", config.get("responseJsonSchema"))
            self.assertIn("corrected_sentence", schema["properties"])
            self.assertIn("systemInstruction", body)
            self.assertNotIn("not-a-real-key", json.dumps(body))
            self.assertIn(DEFAULT_MODEL, str(request.url))
            for deprecated in ("temperature", "topP", "topK"):
                self.assertNotIn(deprecated, config)
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]},
                "finishReason": "STOP"}]})
        response = self.call_with_transport(handler)
        self.assertEqual(response.corrected_sentence, SENTENCES[0])

    def test_legacy_model_requests_use_the_official_replacement(self):
        def handler(request):
            self.assertIn(DEFAULT_MODEL, request.url.path)
            self.assertNotIn("gemini-2.5-flash:", request.url.path)
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]},
                "finishReason": "STOP"}]})
        self.call_with_transport(handler, model="gemini-2.5-flash")

    def test_404_discovers_an_available_model_and_retries_once_with_same_schema(self):
        requests = []
        def handler(request):
            requests.append(request)
            if request.method == "GET":
                return httpx.Response(200, json={"models": [
                    {"name": f"models/{DEFAULT_MODEL}", "supportedGenerationMethods": ["generateContent"]}]})
            if "unavailable-custom-model" in request.url.path:
                return httpx.Response(404, json={"error": {"code": 404, "message": "not found"}})
            self.assertIn(DEFAULT_MODEL, request.url.path)
            self.assertEqual(json.loads(request.content)["generationConfig"]["responseMimeType"], "application/json")
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]},
                "finishReason": "STOP"}]})
        response = self.call_with_transport(handler, model="unavailable-custom-model")
        self.assertEqual(response.corrected_sentence, SENTENCES[0])
        self.assertEqual([item.method for item in requests], ["POST", "GET", "POST"])
        self.assertEqual(json.loads(requests[0].content), json.loads(requests[2].content))

    def test_404_does_not_select_embedding_or_unlisted_expensive_models(self):
        requests = []
        def handler(request):
            requests.append(request)
            if request.method == "GET":
                return httpx.Response(200, json={"models": [
                    {"name": "models/gemini-pro-custom", "supportedGenerationMethods": ["generateContent"]},
                    {"name": f"models/{DEFAULT_MODEL}", "supportedGenerationMethods": ["embedContent"]}]})
            return httpx.Response(404, json={"error": {"code": 404, "message": "not found"}})
        with self.assertRaisesRegex(TutorServiceError, "G404"):
            self.call_with_transport(handler, model="unavailable-custom-model")
        self.assertEqual([item.method for item in requests], ["POST", "GET"])

    def test_default_model_404_uses_another_available_lite_once_without_looping(self):
        for replacement_status in (200, 404):
            with self.subTest(replacement_status=replacement_status):
                requests = []
                def handler(request):
                    requests.append(request)
                    if request.method == "GET":
                        return httpx.Response(200, json={"models": [
                            {"name": f"models/{DEFAULT_MODEL}", "supportedGenerationMethods": ["generateContent"]},
                            {"name": "models/gemini-3.1-flash-lite", "supportedGenerationMethods": ["generateContent"]}]})
                    if DEFAULT_MODEL in request.url.path or replacement_status == 404:
                        return httpx.Response(404, json={"error": {"code": 404, "message": "unavailable"}})
                    self.assertIn("gemini-3.1-flash-lite", request.url.path)
                    return httpx.Response(200, json={"candidates": [{
                        "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]},
                        "finishReason": "STOP"}]})
                if replacement_status == 200:
                    self.assertEqual(self.call_with_transport(handler).corrected_sentence, SENTENCES[0])
                else:
                    with self.assertRaisesRegex(TutorServiceError, "G404"):
                        self.call_with_transport(handler)
                self.assertEqual([item.method for item in requests], ["POST", "GET", "POST"])

    def test_permission_and_quota_errors_never_switch_models(self):
        for status in (401, 403, 429):
            with self.subTest(status=status):
                requests = []
                def handler(request):
                    requests.append(request)
                    return httpx.Response(status, json={"error": {"code": status, "message": "denied"}})
                with self.assertRaisesRegex(TutorServiceError, f"G{status}"):
                    self.call_with_transport(handler)
                self.assertEqual(len(requests), 1)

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
