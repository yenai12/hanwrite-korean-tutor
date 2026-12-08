"""Dịch vụ AI: ưu tiên DeepSeek Flash, dự phòng sang Groq Qwen và Gemini khi 503/429."""

from copy import deepcopy
import json
import logging
import re
from itertools import islice
from random import uniform
from time import sleep

import httpx
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from models import TutorResponse
from level_review import known_level_concerns
from prompts import SYSTEM_PROMPT, build_context
from settings import (
    DEFAULT_DEEPSEEK_MODEL,
    DEFAULT_GEMINI_THINKING_LEVEL,
    DEFAULT_MODEL,
    DEFAULT_QWEN_MODEL,
    DEEPSEEK_PRIORITY_CHAIN,
    MODEL_PRIORITY_CHAIN,
    QWEN_PRIORITY_CHAIN,
    resolve_deepseek_model_name,
    resolve_model_name,
    resolve_qwen_model_name,
    resolve_thinking_level,
)
from workflow import LearningSession, ResponseContractError, validate_response

LOGGER = logging.getLogger(__name__)
DEEPSEEK_CHAT_URL = "https://api.deepseek.com/chat/completions"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
TRANSIENT_RETRY_CODES = frozenset({500, 502, 504})
FAILOVER_STATUS_CODES = frozenset({503, 429})
RETRY_DELAYS = (1.0, 2.0)  # Hai lần thử lại cho lỗi 500/502/504 trên cùng mô hình.
_UNSUPPORTED_STRICT_KEYS = ("default", "multipleOf", "minimum", "maximum", "minLength", "maxLength", "title")


class TutorServiceError(Exception):
    """Thông báo có thể hiển thị, không chứa khóa hay nội dung lỗi HTTP thô."""


class _ProviderHTTPError(Exception):
    """Lỗi HTTP nội bộ chuẩn hóa theo mã trạng thái, không lưu nội dung nhạy cảm."""

    def __init__(self, code: int):
        super().__init__(f"HTTP {code}")
        self.code = code


def _clean_json_text(raw: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.S).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I).strip()
    return cleaned


def _normalize_strict_node(node):
    if isinstance(node, list):
        return [_normalize_strict_node(item) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        return {"$ref": node["$ref"]}
    cleaned = {
        key: _normalize_strict_node(value)
        for key, value in node.items()
        if key not in _UNSUPPORTED_STRICT_KEYS
    }
    if cleaned.get("type") == "object" or isinstance(cleaned.get("properties"), dict):
        props = cleaned.get("properties") if isinstance(cleaned.get("properties"), dict) else {}
        cleaned["additionalProperties"] = False
        cleaned["required"] = list(props.keys())
    return cleaned


def _openai_strict_schema(schema: dict) -> dict:
    """Chuẩn hóa JSON Schema của Pydantic theo quy tắc strict mode của Groq/OpenAI."""
    return _normalize_strict_node(deepcopy(schema))


def _response_error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
        return str(payload.get("error", {}).get("message", "")).lower()
    except Exception:
        return ""


def _is_schema_rejection(response: httpx.Response) -> bool:
    if response.status_code != 400:
        return False
    message = _response_error_message(response)
    return any(token in message for token in ("json_schema", "response_format", "strict"))


def _is_thinking_rejection(response: httpx.Response) -> bool:
    if response.status_code != 400:
        return False
    return "thinking" in _response_error_message(response)


def _json_mode_system_prompt(raw_schema: dict) -> str:
    return (
        SYSTEM_PROMPT
        + "\n\nYÊU CẦU JSON: Chỉ trả về MỘT đối tượng JSON hợp lệ (valid json object) đúng JSON_SCHEMA:\n"
        + json.dumps(raw_schema, ensure_ascii=False)
    )


def _parse_chat_completion(response: httpx.Response) -> str:
    if response.status_code != 200:
        raise _ProviderHTTPError(response.status_code)
    data = response.json()
    choices = data.get("choices") or []
    message = choices[0].get("message", {}) if choices else {}
    return _clean_json_text(message.get("content") or "")


def _call_deepseek_model(http_client: httpx.Client, api_key: str, model_name: str, contents: str) -> str:
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }
    raw_schema = TutorResponse.model_json_schema()
    base_payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": _json_mode_system_prompt(raw_schema)},
            {"role": "user", "content": contents},
        ],
        "max_tokens": 16384,
        "response_format": {"type": "json_object"},
    }
    response = http_client.post(
        DEEPSEEK_CHAT_URL,
        headers=headers,
        json={**base_payload, "thinking": {"type": "disabled"}},
    )
    if _is_thinking_rejection(response):
        response = http_client.post(DEEPSEEK_CHAT_URL, headers=headers, json=base_payload)
    return _parse_chat_completion(response)


def _call_groq_model(http_client: httpx.Client, api_key: str, model_name: str, contents: str) -> str:
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }
    raw_schema = TutorResponse.model_json_schema()
    strict_payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": contents},
        ],
        "max_completion_tokens": 8192,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "tutor_response",
                "strict": True,
                "schema": _openai_strict_schema(raw_schema),
            },
        },
    }
    response = http_client.post(GROQ_CHAT_URL, headers=headers, json=strict_payload)
    if _is_schema_rejection(response):
        fallback_payload = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": _json_mode_system_prompt(raw_schema)},
                {"role": "user", "content": contents},
            ],
            "max_completion_tokens": 8192,
            "response_format": {"type": "json_object"},
        }
        response = http_client.post(GROQ_CHAT_URL, headers=headers, json=fallback_payload)
    return _parse_chat_completion(response)


def _call_with_retry(fn):
    """Thử lại lỗi 500/502/504 tạm thời; 503 và 429 đẩy sang mô hình kế tiếp ngay."""
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            return fn()
        except (_ProviderHTTPError, errors.APIError) as error:
            code = error.code if isinstance(error.code, int) and not isinstance(error.code, bool) else 0
            if code not in TRANSIENT_RETRY_CODES or attempt == len(RETRY_DELAYS):
                raise
            # Không log exception: thông báo thô có thể chứa khóa hoặc bài viết.
            LOGGER.warning("AI retrying temporary failure (HTTP %s, next attempt %s/3)",
                           code, attempt + 2)
            sleep(RETRY_DELAYS[attempt] + uniform(0.0, 0.5))


def _build_candidates(
    *,
    gemini_key: str,
    gemini_model: str,
    groq_key: str,
    groq_model: str,
    deepseek_key: str = "",
    deepseek_model: str = DEFAULT_DEEPSEEK_MODEL,
) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    if deepseek_key:
        primary_deepseek = resolve_deepseek_model_name(deepseek_model)
        candidates.append(("deepseek", primary_deepseek))
        for candidate in DEEPSEEK_PRIORITY_CHAIN:
            if candidate != primary_deepseek:
                candidates.append(("deepseek", candidate))
    if groq_key:
        primary_qwen = resolve_qwen_model_name(groq_model)
        candidates.append(("groq", primary_qwen))
        for candidate in QWEN_PRIORITY_CHAIN:
            if candidate != primary_qwen:
                candidates.append(("groq", candidate))
    if gemini_key:
        primary_gemini = resolve_model_name(gemini_model)
        candidates.append(("gemini", primary_gemini))
        for candidate in MODEL_PRIORITY_CHAIN:
            if candidate != primary_gemini:
                candidates.append(("gemini", candidate))
    return candidates


def _available_fallback(client, failed_model: str) -> str | None:
    """Khôi phục cấu hình lỗi về Flash-Lite đã chọn, không đổi sang model khác."""
    if failed_model == DEFAULT_MODEL:
        return None
    models = client.models.list(config=types.ListModelsConfig(page_size=100))
    for model in islice(models, 200):
        name = (model.name or "").removeprefix("models/")
        if name == DEFAULT_MODEL and "generateContent" in (model.supported_actions or []):
            return DEFAULT_MODEL
    return None


def _gemini_config_for(model_name: str, thinking_level: str) -> types.GenerateContentConfig:
    supports_thinking = model_name in MODEL_PRIORITY_CHAIN or model_name.startswith(("gemini-3", "gemini-4"))
    thinking_config = (
        types.ThinkingConfig(thinking_level=resolve_thinking_level(thinking_level))
        if supports_thinking
        else None
    )
    return types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        # Gemini mới không dùng temperature/top_p/top_k tùy chỉnh.
        max_output_tokens=16384,
        response_mime_type="application/json",
        response_json_schema=TutorResponse.model_json_schema(),
        thinking_config=thinking_config,
    )


def _execute_candidates(
    http_client: httpx.Client,
    *,
    candidates: list[tuple[str, str]],
    contents: str,
    gemini_key: str,
    groq_key: str,
    deepseek_key: str = "",
    thinking_level: str = DEFAULT_GEMINI_THINKING_LEVEL,
) -> str:
    """Chạy lần lượt các model ưu tiên; đẩy ngay sang model kế tiếp khi gặp 503/429."""
    gemini_client = None
    last_failover_code: int | None = None
    try:
        for index, (provider, model_name) in enumerate(candidates):
            try:
                if provider == "deepseek":
                    return _call_with_retry(
                        lambda m=model_name: _call_deepseek_model(http_client, deepseek_key, m, contents)
                    )
                if provider == "groq":
                    return _call_with_retry(
                        lambda m=model_name: _call_groq_model(http_client, groq_key, m, contents)
                    )
                if gemini_client is None:
                    gemini_client = genai.Client(
                        api_key=gemini_key,
                        http_options=types.HttpOptions(
                            timeout=45_000,
                            api_version="v1beta",
                            # Tự quản lý retry có giới hạn ở trên; SDK log lỗi thô khi retry.
                            retry_options=types.HttpRetryOptions(attempts=1),
                            httpx_client=http_client,
                        ),
                    )
                gemini_config = _gemini_config_for(model_name, thinking_level)
                result = _call_with_retry(
                    lambda m=model_name, cfg=gemini_config: gemini_client.models.generate_content(
                        model=m, contents=contents, config=cfg
                    )
                )
                return result.text or ""
            except (_ProviderHTTPError, errors.APIError) as error:
                code = error.code if isinstance(error.code, int) and not isinstance(error.code, bool) else 0
                if index == 0 and provider == "gemini" and code == 404:
                    fallback = _available_fallback(gemini_client, model_name)
                    if fallback is None:
                        raise
                    LOGGER.warning("Gemini selected an available fallback model: %s", fallback)
                    fallback_config = _gemini_config_for(fallback, thinking_level)
                    result = _call_with_retry(
                        lambda: gemini_client.models.generate_content(
                            model=fallback, contents=contents, config=fallback_config
                        )
                    )
                    return result.text or ""
                if code in FAILOVER_STATUS_CODES or (code == 404 and (provider in {"deepseek", "groq"} or index > 0)):
                    if code in FAILOVER_STATUS_CODES:
                        last_failover_code = code
                    if index + 1 < len(candidates):
                        next_provider, next_model = candidates[index + 1]
                        LOGGER.warning(
                            "AI failing over from %s #%s after HTTP %s to %s (%s)",
                            provider,
                            index + 1,
                            code,
                            next_provider,
                            next_model,
                        )
                        continue
                    if last_failover_code is not None:
                        raise _ProviderHTTPError(last_failover_code) from None
                raise
    finally:
        if gemini_client is not None:
            gemini_client.close()
    raise _ProviderHTTPError(last_failover_code or 503)


def _disallowed_concerns(text: str, assignment_prompt: str):
    return [
        item for item in known_level_concerns(text)
        if not (item.kind == "Từ vựng" and assignment_prompt and item.label in assignment_prompt)
    ]


def validate_beginner_output(response: TutorResponse, assignment_prompt: str = "") -> None:
    # Lớp chặn bổ sung cho một số cấu trúc TOPIK II thường bị mô hình gợi ý nhầm.
    # Không dùng lớp này để tuyên bố tự động phân loại được toàn bộ từ vựng TOPIK.
    korean_outputs = [response.corrected_sentence, response.reference_paragraph, response.next_question]
    korean_outputs += [error.correction for error in response.errors]
    korean_outputs += [entry.example for entry in response.vocab_expansion]
    korean_outputs += [entry.word for entry in response.vocab_expansion]
    korean_outputs += [word for entry in response.synonyms_antonyms for word in entry.synonyms + entry.antonyms]
    if any(_disallowed_concerns(text, assignment_prompt) for text in korean_outputs):
        raise ResponseContractError("Mô hình đưa vào cấu trúc vượt phạm vi Sơ cấp.")
    for item in response.level_concerns:
        concerns = _disallowed_concerns(item.simpler_alternative, assignment_prompt)
        if not concerns:
            continue
        has_vi = bool(re.search(r"[A-Za-zÀ-ỹ]{2,}", item.simpler_alternative))
        if any(not (has_vi and (concern.label == item.label or concern.quote in item.quote)) for concern in concerns):
            raise ResponseContractError("Mô hình đưa vào cấu trúc vượt phạm vi Sơ cấp.")


def get_tutor_response(
    session: LearningSession,
    text: str,
    api_key: str,
    model: str,
    *,
    deepseek_api_key: str = "",
    deepseek_model: str = DEFAULT_DEEPSEEK_MODEL,
    groq_api_key: str = "",
    groq_model: str = DEFAULT_QWEN_MODEL,
    thinking_level: str = DEFAULT_GEMINI_THINKING_LEVEL,
) -> TutorResponse:
    clean_gemini_key = api_key.strip()
    clean_groq_key = groq_api_key.strip()
    clean_deepseek_key = deepseek_api_key.strip()
    if not clean_deepseek_key and not clean_groq_key and not clean_gemini_key:
        raise TutorServiceError("Gia sư chưa sẵn sàng. Vui lòng thử lại sau.")
    if not clean_deepseek_key and not clean_groq_key and not model.strip():
        raise TutorServiceError("Gia sư chưa sẵn sàng. Vui lòng thử lại sau.")
    candidates = _build_candidates(
        gemini_key=clean_gemini_key,
        gemini_model=model,
        groq_key=clean_groq_key,
        groq_model=groq_model,
        deepseek_key=clean_deepseek_key,
        deepseek_model=deepseek_model,
    )
    if not candidates:
        raise TutorServiceError("Gia sư chưa sẵn sàng. Vui lòng thử lại sau.")
    try:
        # Tường minh chọn HTTPX để dùng chung pool và bắt lỗi mạng nhất quán cho DeepSeek, Groq và Gemini.
        with httpx.Client(timeout=45) as http_client:
            contents = build_context(session, text)
            raw_text = _execute_candidates(
                http_client,
                candidates=candidates,
                contents=contents,
                gemini_key=clean_gemini_key,
                groq_key=clean_groq_key,
                deepseek_key=clean_deepseek_key,
                thinking_level=thinking_level,
            )
        if not raw_text or not raw_text.strip():
            raise TutorServiceError("Dịch vụ AI chưa trả về nội dung. Hãy thử gửi lại bài sau một lúc.")
        response = TutorResponse.model_validate_json(_clean_json_text(raw_text))
        validate_beginner_output(response, session.assignment_prompt)
        validate_response(session, text, response)
        return response
    except TutorServiceError:
        raise
    except (_ProviderHTTPError, errors.APIError) as exc:
        code = exc.code if isinstance(exc.code, int) and not isinstance(exc.code, bool) else 0
        # Chỉ ghi mã HTTP, không ghi exception, URL, headers, khóa hoặc bài viết.
        LOGGER.warning("AI request failed (HTTP %s)", code)
        if code == 401:
            message = "Gia sư chưa xác thực được với dịch vụ AI. Vui lòng liên hệ quản trị viên."
        elif code == 403:
            message = "Dịch vụ AI đang từ chối quyền truy cập của ứng dụng. Vui lòng liên hệ quản trị viên."
        elif code == 429:
            message = "Gia sư đã đạt hạn mức phục vụ tạm thời. Bạn hãy chờ một lúc rồi thử lại."
        elif code == 404:
            message = "Mô hình AI của gia sư hiện không khả dụng. Vui lòng liên hệ quản trị viên."
        elif code == 400:
            message = "Gia sư tạm thời chưa xử lý được bài viết. Vui lòng thử lại sau."
        elif code == 503:
            message = ("Dịch vụ AI đang quá tải hoặc tạm gián đoạn, chưa xử lý được lượt này. "
                       "Bản nháp được giữ nguyên; bạn hãy chờ một lúc rồi gửi lại nội dung bên dưới.")
        else:
            message = "Dịch vụ AI tạm thời chưa phản hồi. Bài đã lưu vẫn còn; hãy thử lại sau."
        raise TutorServiceError(f"{message} Mã hỗ trợ: G{code:03d}.") from None
    except (httpx.HTTPError, TimeoutError, ConnectionError, OSError):
        raise TutorServiceError("Không kết nối được dịch vụ AI hoặc đã quá thời gian chờ. Hãy kiểm tra mạng và thử lại.") from None
    except (ValidationError, ResponseContractError, ValueError, TypeError):
        raise TutorServiceError("Phản hồi AI chưa đúng cấu trúc hoặc yêu cầu bài học. Bản nháp được giữ nguyên; hãy thử gửi lại.") from None
    except Exception:
        # Hàng rào cuối để demo vẫn dùng được khi SDK phát sinh lỗi ngoài dự kiến.
        # Không xuất exception vì request URL có thể chứa thông tin xác thực.
        raise TutorServiceError("Chưa thể xử lý lượt này. Bản nháp được giữ nguyên; bạn hãy thử lại sau.") from None
