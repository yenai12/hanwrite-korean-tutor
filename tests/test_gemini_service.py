import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from gemini_service import TutorServiceError, get_tutor_response
from models import VocabItem
from settings import (
    DEFAULT_DEEPSEEK_MODEL,
    DEFAULT_GEMINI_THINKING_LEVEL,
    DEFAULT_MODEL,
    DEFAULT_QWEN_MODEL,
    MODEL_PRIORITY_CHAIN,
    QWEN_PRIORITY_CHAIN,
)
from topics import LEVELS
from workflow import LearningSession

from test_workflow import SENTENCES, feedback

REAL_HTTPX_CLIENT = httpx.Client


class GeminiServiceTests(unittest.TestCase):
    def setUp(self):
        self.session = LearningSession.new("introduction", LEVELS[0])
        sleeper = patch("gemini_service.sleep")
        self.retry_sleep = sleeper.start()
        self.addCleanup(sleeper.stop)
        jitter = patch("gemini_service.uniform", return_value=0.25)
        jitter.start()
        self.addCleanup(jitter.stop)

    def call_with_transport(
        self,
        handler,
        model=DEFAULT_MODEL,
        *,
        api_key="not-a-real-key",
        deepseek_api_key="",
        deepseek_model=DEFAULT_DEEPSEEK_MODEL,
        groq_api_key="",
        groq_model=DEFAULT_QWEN_MODEL,
    ):
        client = REAL_HTTPX_CLIENT(transport=httpx.MockTransport(handler))
        # Thay tham chiếu module cục bộ, giữ nguyên class HTTPX thật cho validator SDK.
        with patch("gemini_service.httpx", SimpleNamespace(Client=lambda **kwargs: client, HTTPError=httpx.HTTPError)):
            return get_tutor_response(
                self.session,
                SENTENCES[0],
                api_key,
                model,
                deepseek_api_key=deepseek_api_key,
                deepseek_model=deepseek_model,
                groq_api_key=groq_api_key,
                groq_model=groq_model,
            )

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
            self.assertIn("gemini-4-hydrogen", request.url.path)
            self.assertEqual(config["thinkingConfig"]["thinking_level"], "LOW")
            for deprecated in ("temperature", "topP", "topK"):
                self.assertNotIn(deprecated, config)
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]},
                "finishReason": "STOP"}]})
        response = self.call_with_transport(handler)
        self.assertEqual(response.corrected_sentence, SENTENCES[0])

    def test_previous_application_models_use_hydrogen_low(self):
        def handler(request):
            body = json.loads(request.content)
            self.assertIn(DEFAULT_MODEL, request.url.path)
            self.assertEqual(body["generationConfig"]["thinkingConfig"]["thinking_level"], "LOW")
            self.assertNotIn("gemini-2.5-flash:", request.url.path)
            self.assertNotIn("gemini-3.5-flash-lite:", request.url.path)
            self.assertNotIn("gemini-3.8-flash:", request.url.path)
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]},
                "finishReason": "STOP"}]})
        for old_model in ("gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4.0-hydrogen", "gemini-4-hydrogen-low"):
            with self.subTest(model=old_model):
                self.call_with_transport(handler, model=old_model)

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
        first_payload = json.loads(requests[0].content)
        fallback_payload = json.loads(requests[2].content)
        self.assertEqual(first_payload["contents"], fallback_payload["contents"])
        self.assertEqual(first_payload["systemInstruction"], fallback_payload["systemInstruction"])
        self.assertEqual(
            fallback_payload["generationConfig"].pop("thinkingConfig"),
            {"thinking_level": "LOW"},
        )
        self.assertEqual(first_payload["generationConfig"], fallback_payload["generationConfig"])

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

    def test_default_gemini_unavailable_does_not_silently_switch_to_other_models(self):
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(404, json={"error": {"code": 404, "message": "unavailable"}})
        with self.assertRaisesRegex(TutorServiceError, "G404"):
            self.call_with_transport(handler)
        self.assertEqual(len(requests), 1)
        self.assertIn("gemini-4-hydrogen", requests[0].url.path)

    def test_permission_errors_never_switch_models(self):
        for status in (400, 401, 403):
            with self.subTest(status=status):
                requests = []
                def handler(request):
                    requests.append(request)
                    return httpx.Response(status, json={"error": {"code": status, "message": "denied"}})
                with self.assertRaisesRegex(TutorServiceError, f"G{status}"):
                    self.call_with_transport(handler)
                self.assertEqual(len(requests), 1)
                self.retry_sleep.assert_not_called()

    def test_503_and_429_immediately_fail_over_from_priority_1_to_2_and_3(self):
        for first_status in (503, 429):
            with self.subTest(first_status=first_status, target="priority_2"):
                requests = []
                def handler(request):
                    requests.append(request)
                    if "gemini-4-hydrogen" in request.url.path:
                        return httpx.Response(first_status, json={"error": {"code": first_status, "message": "busy"}})
                    return httpx.Response(200, json={"candidates": [{"content": {
                        "role": "model", "parts": [{"text": feedback().model_dump_json()}]}, "finishReason": "STOP"}]})
                response = self.call_with_transport(handler)
                self.assertEqual(response.corrected_sentence, SENTENCES[0])
                self.assertEqual(len(requests), 2)
                self.assertIn("gemini-4-hydrogen", requests[0].url.path)
                self.assertIn("gemini-3.8-flash", requests[1].url.path)
                self.assertEqual(requests[0].content, requests[1].content)
                self.assertEqual(requests[1].headers["x-goog-api-key"], "not-a-real-key")
                self.retry_sleep.assert_not_called()

        for statuses in ((503, 503), (429, 429), (503, 429), (429, 503)):
            with self.subTest(statuses=statuses, target="priority_3"):
                requests = []
                def handler(request):
                    requests.append(request)
                    if len(requests) <= 2:
                        code = statuses[len(requests) - 1]
                        return httpx.Response(code, json={"error": {"code": code, "message": "busy"}})
                    return httpx.Response(200, json={"candidates": [{"content": {
                        "role": "model", "parts": [{"text": feedback().model_dump_json()}]}, "finishReason": "STOP"}]})
                response = self.call_with_transport(handler)
                self.assertEqual(response.corrected_sentence, SENTENCES[0])
                self.assertEqual(len(requests), 3)
                for request, expected_model in zip(requests, MODEL_PRIORITY_CHAIN):
                    self.assertIn(expected_model, request.url.path)
                self.assertEqual({request.content for request in requests}, {requests[0].content})
                self.assertEqual({request.headers["x-goog-api-key"] for request in requests}, {"not-a-real-key"})
                self.retry_sleep.assert_not_called()
                self.assertEqual(len(self.session.messages), 1)
                self.assertFalse(self.session.sentences)

    def test_failover_skips_unavailable_priority_2_and_reaches_priority_3(self):
        requests = []
        def handler(request):
            requests.append(request)
            if "gemini-4-hydrogen" in request.url.path:
                return httpx.Response(503, json={"error": {"code": 503, "message": "overloaded"}})
            if "gemini-3.8-flash" in request.url.path:
                return httpx.Response(404, json={"error": {"code": 404, "message": "not found"}})
            return httpx.Response(200, json={"candidates": [{"content": {
                "role": "model", "parts": [{"text": feedback().model_dump_json()}]}, "finishReason": "STOP"}]})
        response = self.call_with_transport(handler)
        self.assertEqual(response.corrected_sentence, SENTENCES[0])
        self.assertEqual([next(m for m in MODEL_PRIORITY_CHAIN if m in req.url.path) for req in requests],
                         list(MODEL_PRIORITY_CHAIN))
        self.retry_sleep.assert_not_called()

    def test_persistent_503_stops_after_all_three_models_and_hides_private_error_data(self):
        requests = []
        private_message = "not-a-real-key https://private.example " + SENTENCES[0]
        def handler(request):
            requests.append(request)
            return httpx.Response(503, json={"error": {
                "code": 503, "message": private_message, "status": "UNAVAILABLE"}})
        with self.assertLogs(level="INFO") as recorded:
            with self.assertRaises(TutorServiceError) as raised:
                self.call_with_transport(handler)
        self.assertEqual(len(requests), 3)
        for request, expected_model in zip(requests, MODEL_PRIORITY_CHAIN):
            self.assertIn(expected_model, request.url.path)
        self.retry_sleep.assert_not_called()
        message = str(raised.exception)
        self.assertIn("G503", message)
        self.assertIn("quá tải hoặc tạm gián đoạn", message)
        self.assertIn("Bản nháp được giữ nguyên", message)
        for text in (message, "\n".join(recorded.output)):
            self.assertNotIn("not-a-real-key", text)
            self.assertNotIn("private.example", text)
            self.assertNotIn(SENTENCES[0], text)
        self.assertEqual(len(self.session.messages), 1)

    def test_other_transient_server_errors_also_recover(self):
        for status in (500, 502, 504):
            with self.subTest(status=status):
                requests = []
                def handler(request):
                    requests.append(request)
                    if len(requests) == 1:
                        return httpx.Response(status, json={"error": {"code": status, "message": "temporary"}})
                    return httpx.Response(200, json={"candidates": [{"content": {
                        "role": "model", "parts": [{"text": feedback().model_dump_json()}]}, "finishReason": "STOP"}]})
                self.call_with_transport(handler)
                self.assertEqual(len(requests), 2)

    def test_503_followed_by_permission_error_stops_immediately(self):
        requests = []
        def handler(request):
            requests.append(request)
            status = 503 if len(requests) == 1 else 403
            return httpx.Response(status, json={"error": {"code": status, "message": "private error"}})
        with self.assertRaisesRegex(TutorServiceError, "G403"):
            self.call_with_transport(handler)
        self.assertEqual(len(requests), 2)
        self.assertIn("gemini-4-hydrogen", requests[0].url.path)
        self.assertIn("gemini-3.8-flash", requests[1].url.path)
        self.retry_sleep.assert_not_called()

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
        requests = []
        def handler(request):
            requests.append(request)
            return httpx.Response(429, json={"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "not-a-real-key"}})
        with self.assertRaises(TutorServiceError) as raised:
            self.call_with_transport(handler)
        self.assertEqual(len(requests), 3)
        for request, expected_model in zip(requests, MODEL_PRIORITY_CHAIN):
            self.assertIn(expected_model, request.url.path)
        self.assertIn("hạn mức", str(raised.exception))
        self.assertIn("G429", str(raised.exception))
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

    def test_whitespace_only_response_text_raises_tutor_service_error(self):
        def handler(request):
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": "   \n\t  "}]}, "finishReason": "STOP"}]})
        with self.assertRaisesRegex(TutorServiceError, "chưa trả về nội dung"):
            self.call_with_transport(handler)

    def test_topik_ii_grammar_in_next_question_is_rejected(self):
        def handler(request):
            value = feedback(next_question="비가 오더라도 더 써 볼까요?")
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": value.model_dump_json()}]}, "finishReason": "STOP"}]})
        with self.assertRaisesRegex(TutorServiceError, "cấu trúc"):
            self.call_with_transport(handler)

    def test_assignment_prompt_vocab_is_allowed_only_when_present_in_prompt(self):
        value = feedback(
            "저는 탄수화물을 적당히 먹어요.",
            vocab_expansion=[VocabItem(word="탄수화물", meaning="tinh bột", example="밥에는 탄수화물이 있어요.")],
        )
        def handler(request):
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": value.model_dump_json()}]}, "finishReason": "STOP"}]})
        self.session.assignment_prompt = "탄수화물이 있는 음식을 소개하세요."
        actual = self.call_with_transport(handler)
        self.assertEqual(actual.corrected_sentence, "저는 탄수화물을 적당히 먹어요.")
        self.session.assignment_prompt = "좋아하는 음식을 소개하세요."
        with self.assertRaisesRegex(TutorServiceError, "cấu trúc"):
            self.call_with_transport(handler)

    def test_participle_wind_phrase_is_allowed_in_tutor_output(self):
        value = feedback("시원하게 부는 바람에 기분이 좋아요.")
        def handler(request):
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": value.model_dump_json()}]}, "finishReason": "STOP"}]})
        actual = self.call_with_transport(handler)
        self.assertEqual(actual.corrected_sentence, "시원하게 부는 바람에 기분이 좋아요.")

    def test_empty_models_prefix_resolves_to_default_model_and_blank_rejects(self):
        def handler(request):
            self.assertIn(DEFAULT_MODEL, request.url.path)
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]}, "finishReason": "STOP"}]})
        actual = self.call_with_transport(handler, model="models/ ")
        self.assertEqual(actual.corrected_sentence, SENTENCES[0])
        with self.assertRaisesRegex(TutorServiceError, "chưa sẵn sàng"):
            get_tutor_response(self.session, SENTENCES[0], "not-a-real-key", "   ")

    def test_groq_qwen_primary_sends_strict_schema_and_strips_think_block(self):
        seen = []
        def handler(request):
            seen.append(request)
            self.assertEqual(str(request.url), "https://api.groq.com/openai/v1/chat/completions")
            self.assertEqual(request.headers["authorization"], "Bearer groq-secret")
            body = json.loads(request.content)
            self.assertEqual(body["model"], DEFAULT_QWEN_MODEL)
            self.assertEqual(body["response_format"]["type"], "json_schema")
            json_schema = body["response_format"]["json_schema"]
            self.assertTrue(json_schema["strict"])
            schema = json_schema["schema"]
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["required"]), set(schema["properties"]))
            for definition in schema["$defs"].values():
                self.assertFalse(definition["additionalProperties"])
                self.assertEqual(set(definition["required"]), set(definition["properties"]))
                for prop in definition["properties"].values():
                    for unsupported in ("default", "multipleOf", "minimum", "maximum", "minLength"):
                        self.assertNotIn(unsupported, prop)
            wrapped = f"<think>reasoning</think>\n```json\n{feedback().model_dump_json()}\n```"
            return httpx.Response(200, json={"choices": [{"message": {"content": wrapped}}]})
        actual = self.call_with_transport(handler, api_key="", groq_api_key="groq-secret")
        self.assertEqual(actual.corrected_sentence, SENTENCES[0])
        self.assertEqual(len(seen), 1)
        self.retry_sleep.assert_not_called()

    def test_groq_qwen_503_and_429_immediately_fail_over_to_second_qwen_then_gemini(self):
        for status in (503, 429):
            with self.subTest(status=status):
                calls = []
                def handler(request):
                    body = json.loads(request.content)
                    if "groq.com" in str(request.url):
                        calls.append(("groq", body["model"]))
                        if body["model"] == QWEN_PRIORITY_CHAIN[0]:
                            return httpx.Response(status, json={"error": {"message": "busy"}})
                        return httpx.Response(200, json={"choices": [{"message": {"content": feedback().model_dump_json()}}]})
                    calls.append(("gemini", str(request.url)))
                    return httpx.Response(500)
                actual = self.call_with_transport(handler, groq_api_key="groq-secret")
                self.assertEqual(actual.corrected_sentence, SENTENCES[0])
                self.assertEqual(calls, [("groq", QWEN_PRIORITY_CHAIN[0]), ("groq", QWEN_PRIORITY_CHAIN[1])])
                self.retry_sleep.assert_not_called()

        calls = []
        def all_qwen_busy_handler(request):
            body = json.loads(request.content)
            if "groq.com" in str(request.url):
                calls.append(("groq", body["model"]))
                return httpx.Response(429, json={"error": {"message": "groq-secret quota"}})
            for model_name in MODEL_PRIORITY_CHAIN:
                if model_name in request.url.path:
                    calls.append(("gemini", model_name))
                    if model_name == MODEL_PRIORITY_CHAIN[0]:
                        return httpx.Response(503, json={"error": {"code": 503, "message": "overloaded"}})
                    return httpx.Response(200, json={"candidates": [{
                        "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]}, "finishReason": "STOP"}]})
            raise AssertionError("Unexpected request URL")

        actual = self.call_with_transport(all_qwen_busy_handler, groq_api_key="groq-secret")
        self.assertEqual(actual.corrected_sentence, SENTENCES[0])
        self.assertEqual(
            calls,
            [
                ("groq", "qwen/qwen3.8-27b"),
                ("groq", "qwen/qwen3-32b"),
                ("gemini", "gemini-4-hydrogen"),
                ("gemini", "gemini-3.8-flash"),
            ],
        )
        self.retry_sleep.assert_not_called()

    def test_groq_schema_400_falls_back_to_json_object_and_auth_error_never_leaks(self):
        requests = []
        def schema_fallback_handler(request):
            body = json.loads(request.content)
            requests.append(body["response_format"]["type"])
            if len(requests) == 1:
                return httpx.Response(400, json={"error": {"message": "json_schema strict mode unsupported"}})
            return httpx.Response(200, json={"choices": [{"message": {"content": feedback().model_dump_json()}}]})
        actual = self.call_with_transport(schema_fallback_handler, api_key="", groq_api_key="groq-secret")
        self.assertEqual(actual.corrected_sentence, SENTENCES[0])
        self.assertEqual(requests, ["json_schema", "json_object"])

        auth_calls = []
        def auth_handler(request):
            auth_calls.append(str(request.url))
            return httpx.Response(401, json={"error": {"message": "Invalid API Key groq-secret"}})
        with self.assertRaises(TutorServiceError) as raised:
            self.call_with_transport(auth_handler, groq_api_key="groq-secret")
        self.assertEqual(len(auth_calls), 1)
        self.assertIn("G401", str(raised.exception))
        self.assertNotIn("groq-secret", str(raised.exception))

    def test_groq_only_persistent_429_reports_g429_without_leaking_key(self):
        calls = []
        def handler(request):
            calls.append(json.loads(request.content)["model"])
            return httpx.Response(429, json={"error": {"message": "groq-secret exhausted " + SENTENCES[0]}})
        with self.assertLogs("gemini_service", level="WARNING") as logs:
            with self.assertRaises(TutorServiceError) as raised:
                self.call_with_transport(handler, api_key="", groq_api_key="groq-secret")
        self.assertEqual(calls, list(QWEN_PRIORITY_CHAIN))
        self.assertIn("G429", str(raised.exception))
        for text in (str(raised.exception), "\n".join(logs.output)):
            self.assertNotIn("groq-secret", text)
            self.assertNotIn(SENTENCES[0], text)

    def test_gemini_prompt_separates_red_orange_and_puts_coherence_in_general_review(self):
        captured = {}
        sample_source = "좋아해서 자주 먹습니다. 날씨가 추웠습니다. 그래서 비빔밥이 맛있었습니다."
        payload = feedback(
            "좋아해서 자주 먹습니다. 날씨가 추웠지만 비빔밥이 맛있었습니다.",
            source=sample_source,
            strengths=[],
            positive_highlights=[],
            errors=[],
            level_concerns=[],
            reply_markdown=(
                "**Độ mạch lạc & liên kết**: Câu `날씨가 추웠습니다. 그래서 비빔밥이 맛있었습니다` dùng `그래서` sai logic vì thời tiết lạnh không phải nguyên nhân làm cơm ngon.\n\n"
                "- Gợi ý ghép câu Sơ cấp: `날씨가 추웠지만 비빔밥이 맛있었습니다.` hoặc `저는 비빔밥을 좋아해서 자주 먹고 오늘도 맛있게 먹었습니다.`"
            ),
        )

        def handler(request):
            captured["body"] = json.loads(request.content)
            return httpx.Response(200, json={"candidates": [{
                "content": {"role": "model", "parts": [{"text": payload.model_dump_json()}]},
                "finishReason": "STOP",
            }]})

        self.session = LearningSession.new("introduction", LEVELS[0])
        actual = self.call_with_transport(handler)
        self.assertEqual(actual.positive_highlights, [])
        self.assertEqual(actual.strengths, [])
        self.assertEqual(actual.errors, [])
        self.assertEqual(actual.level_concerns, [])
        self.assertIn("Độ mạch lạc & liên kết", actual.reply_markdown)
        sys_text = json.dumps(captured["body"]["systemInstruction"], ensure_ascii=False)
        for keyword in (
            "TÁCH BIỆT TUYỆT ĐỐI MÀU ĐỎ VÀ MÀU CAM",
            "TÁCH RÕ PHẠM VI BÔI MÀU TRÊN VĂN BẢN VÀ PHẦN NHẬN XÉT CHUNG",
            "Độ mạch lạc & liên kết",
            "KIỂM TRA LOGIC NGỮ NGHĨA",
            "배가 불러서 빵을 두 개 더 먹었습니다",
            "Bụng no không phải là nguyên nhân để ăn thêm",
            "배가 불렀지만",
            "배가 고파서",
            "KHÔNG làm sai lệch hay báo lỗi cấu trúc JSON",
            "좋아해서 자주 먹습니다",
            "날씨가 추웠습니다. 그래서 비빔밥이 맛있었습니다",
            "-(으)ㄹ 만하다",
            "-느라고",
            "-(으)ㄹ까 하다",
            "-는 바람에",
            "-는 편이다",
            "-(으)ㄴ/는다고 할 수 있다",
            "CẤM KHEN XÃ GIAO",
            "TỐI ĐA 1–2 mục",
        ):
            self.assertIn(keyword, sys_text)
        user_text = json.dumps(captured["body"]["contents"], ensure_ascii=False)
        self.assertIn("자주, 항상, 보통, 가끔, 아주, 정말, 조금", user_text)

    def test_deepseek_flash_is_primary_with_json_object_and_no_thinking(self):
        seen = []
        logic_source = "배가 불러서 빵을 두 개 더 먹었습니다."
        logic_reply = feedback(
            "배가 불렀지만 빵을 두 개 더 먹었습니다.",
            source=logic_source,
            errors=[],
            positive_highlights=[],
            strengths=[],
            reply_markdown=(
                "**Độ mạch lạc & liên kết**: Bụng no không phải là nguyên nhân để ăn thêm.\n"
                "- Đổi sang tương phản: `배가 불렀지만 빵을 두 개 더 먹었습니다.`\n"
                "- Hoặc đổi ý nguyên nhân: `배가 고파서 빵을 두 개 더 먹었습니다.`"
            ),
        )

        def handler(request):
            seen.append(request)
            self.assertEqual(str(request.url), "https://api.deepseek.com/chat/completions")
            self.assertEqual(request.headers["authorization"], "Bearer ds-secret")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "deepseek-flash")
            self.assertEqual(body["max_tokens"], 16384)
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertEqual(body["thinking"], {"type": "disabled"})
            sys_msg = body["messages"][0]["content"]
            self.assertIn("JSON_SCHEMA:", sys_msg)
            self.assertIn("KIỂM TRA LOGIC NGỮ NGHĨA", sys_msg)
            return httpx.Response(200, json={"choices": [{"message": {"content": logic_reply.model_dump_json()}}]})

        actual = self.call_with_transport(
            handler,
            api_key="gemini-backup",
            groq_api_key="groq-backup",
            deepseek_api_key="ds-secret",
            deepseek_model="deepseek-v4.1-flash",
        )
        self.assertEqual(len(seen), 1)
        self.assertEqual(actual.errors, [])
        self.assertIn("Bụng no không phải là nguyên nhân để ăn thêm", actual.reply_markdown)
        self.retry_sleep.assert_not_called()

    def test_deepseek_thinking_400_retries_without_thinking_and_503_429_fail_over(self):
        thinking_calls = []

        def thinking_fallback_handler(request):
            body = json.loads(request.content)
            thinking_calls.append("thinking" in body)
            if len(thinking_calls) == 1:
                return httpx.Response(400, json={"error": {"message": "Unknown parameter: thinking"}})
            return httpx.Response(200, json={"choices": [{"message": {"content": feedback().model_dump_json()}}]})

        actual = self.call_with_transport(thinking_fallback_handler, api_key="", deepseek_api_key="ds-secret")
        self.assertEqual(actual.corrected_sentence, SENTENCES[0])
        self.assertEqual(thinking_calls, [True, False])

        for first_status in (503, 429):
            with self.subTest(first_status=first_status):
                route = []

                def failover_handler(request):
                    url = str(request.url)
                    if "deepseek.com" in url:
                        route.append(("deepseek", json.loads(request.content)["model"]))
                        return httpx.Response(first_status, json={"error": {"message": "busy"}})
                    if "groq.com" in url:
                        route.append(("groq", json.loads(request.content)["model"]))
                        return httpx.Response(first_status, json={"error": {"message": "busy"}})
                    for model_name in MODEL_PRIORITY_CHAIN:
                        if model_name in request.url.path:
                            route.append(("gemini", model_name))
                            return httpx.Response(200, json={"candidates": [{
                                "content": {"role": "model", "parts": [{"text": feedback().model_dump_json()}]},
                                "finishReason": "STOP",
                            }]})
                    raise AssertionError("Unexpected URL")

                failed_over = self.call_with_transport(
                    failover_handler,
                    deepseek_api_key="ds-secret",
                    groq_api_key="groq-secret",
                    api_key="gemini-secret",
                )
                self.assertEqual(failed_over.corrected_sentence, SENTENCES[0])
                self.assertEqual(
                    route,
                    [
                        ("deepseek", "deepseek-flash"),
                        ("groq", "qwen/qwen3.8-27b"),
                        ("groq", "qwen/qwen3-32b"),
                        ("gemini", "gemini-4-hydrogen"),
                    ],
                )
                self.retry_sleep.assert_not_called()

        def ds_only_429(request):
            return httpx.Response(429, json={"error": {"message": "ds-secret exhausted " + SENTENCES[0]}})

        with self.assertLogs("gemini_service", level="WARNING") as logs:
            with self.assertRaises(TutorServiceError) as raised:
                self.call_with_transport(ds_only_429, api_key="", deepseek_api_key="ds-secret")
        self.assertIn("G429", str(raised.exception))
        for output in (str(raised.exception), "\n".join(logs.output)):
            self.assertNotIn("ds-secret", output)
            self.assertNotIn(SENTENCES[0], output)


if __name__ == "__main__":
    unittest.main()
