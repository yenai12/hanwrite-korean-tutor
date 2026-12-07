"""Google GenAI SDK mới (google-genai), structured output với Pydantic."""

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
from settings import DEFAULT_MODEL, MODEL_PRIORITY_CHAIN, resolve_model_name
from workflow import LearningSession, ResponseContractError, validate_response

LOGGER = logging.getLogger(__name__)
TRANSIENT_RETRY_CODES = frozenset({500, 502, 504})
FAILOVER_STATUS_CODES = frozenset({503, 429})
RETRY_DELAYS = (1.0, 2.0)  # Hai lần thử lại cho lỗi 500/502/504 trên cùng mô hình.


class TutorServiceError(Exception):
    """Thông báo có thể hiển thị, không chứa khóa hay nội dung lỗi HTTP thô."""


def _generate_with_retry(client, *, model: str, contents: str, config):
    """Thử lại lỗi 500/502/504 tạm thời; 503 và 429 đẩy sang mô hình kế tiếp ngay."""
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            return client.models.generate_content(model=model, contents=contents, config=config)
        except errors.APIError as error:
            if error.code not in TRANSIENT_RETRY_CODES or attempt == len(RETRY_DELAYS):
                raise
            # Không log exception: thông báo thô có thể chứa khóa hoặc bài viết.
            LOGGER.warning("Gemini retrying temporary failure (HTTP %s, next attempt %s/3)",
                           error.code, attempt + 2)
            sleep(RETRY_DELAYS[attempt] + uniform(0.0, 0.5))


def _candidate_models(selected_model: str) -> list[str]:
    """Chuỗi mô hình dự phòng theo đúng thứ tự ưu tiên 1 -> 2 -> 3."""
    return [selected_model, *(model for model in MODEL_PRIORITY_CHAIN if model != selected_model)]


def _generate_with_failover(client, *, selected_model: str, contents: str, config):
    """Đẩy ngay yêu cầu sang model ưu tiên kế tiếp khi gặp 503 hoặc 429."""
    candidates = _candidate_models(selected_model)
    last_failover_error = None
    for index, model_name in enumerate(candidates):
        try:
            return _generate_with_retry(client, model=model_name, contents=contents, config=config)
        except errors.APIError as error:
            code = error.code if isinstance(error.code, int) and not isinstance(error.code, bool) else 0
            if index == 0 and code == 404:
                fallback = _available_fallback(client, selected_model)
                if fallback is None:
                    raise
                # Chỉ có mô hình mặc định đã được xác nhận, không lấy chuỗi lỗi/khóa để log.
                LOGGER.warning("Gemini selected an available fallback model: %s", fallback)
                return _generate_with_retry(client, model=fallback, contents=contents, config=config)
            if code in FAILOVER_STATUS_CODES or (index > 0 and code == 404):
                if code in FAILOVER_STATUS_CODES:
                    last_failover_error = error
                if index + 1 < len(candidates):
                    next_model = candidates[index + 1]
                    LOGGER.warning(
                        "Gemini failing over from model #%s after HTTP %s to %s",
                        index + 1,
                        code,
                        next_model,
                    )
                    continue
                if last_failover_error is not None:
                    raise last_failover_error
            raise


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


def get_tutor_response(session: LearningSession, text: str, api_key: str, model: str) -> TutorResponse:
    if not api_key.strip():
        raise TutorServiceError("Gia sư chưa sẵn sàng. Vui lòng thử lại sau.")
    if not model.strip():
        raise TutorServiceError("Gia sư chưa sẵn sàng. Vui lòng thử lại sau.")
    selected_model = resolve_model_name(model)
    if not selected_model:
        raise TutorServiceError("Gia sư chưa sẵn sàng. Vui lòng thử lại sau.")
    try:
        # Tường minh chọn HTTPX để việc bắt lỗi mạng nhất quán cả SDK 1.x–3.x.
        # Dùng context manager để đóng kết nối sau mỗi lượt, không cache key toàn cục.
        with httpx.Client(timeout=45) as http_client, genai.Client(
            api_key=api_key.strip(),
            http_options=types.HttpOptions(
                timeout=45_000,
                api_version="v1beta",
                # Tự quản lý retry có giới hạn ở trên; SDK log lỗi thô khi retry.
                retry_options=types.HttpRetryOptions(attempts=1),
                httpx_client=http_client,
            ),
        ) as client:
            contents = build_context(session, text)
            config = types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                # Gemini mới không dùng temperature/top_p/top_k tùy chỉnh.
                max_output_tokens=16384,
                response_mime_type="application/json",
                response_json_schema=TutorResponse.model_json_schema(),
            )
            result = _generate_with_failover(client, selected_model=selected_model, contents=contents, config=config)
        if not result.text or not result.text.strip():
            raise TutorServiceError("Gemini chưa trả về nội dung. Hãy thử gửi lại bài sau một lúc.")
        response = TutorResponse.model_validate_json(result.text)
        validate_beginner_output(response, session.assignment_prompt)
        validate_response(session, text, response)
        return response
    except TutorServiceError:
        raise
    except errors.APIError as exc:
        code = exc.code if isinstance(exc.code, int) and not isinstance(exc.code, bool) else 0
        # Chỉ ghi mã HTTP, không ghi exception, URL, headers, khóa hoặc bài viết.
        LOGGER.warning("Gemini request failed (HTTP %s)", code)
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
            message = "Dịch vụ Gemini tạm thời chưa phản hồi. Bài đã lưu vẫn còn; hãy thử lại sau."
        raise TutorServiceError(f"{message} Mã hỗ trợ: G{code:03d}.") from None
    except (httpx.HTTPError, TimeoutError, ConnectionError, OSError):
        raise TutorServiceError("Không kết nối được Gemini hoặc đã quá thời gian chờ. Hãy kiểm tra mạng và thử lại.") from None
    except (ValidationError, ResponseContractError, ValueError, TypeError):
        raise TutorServiceError("Phản hồi AI chưa đúng cấu trúc hoặc yêu cầu bài học. Bản nháp được giữ nguyên; hãy thử gửi lại.") from None
    except Exception:
        # Hàng rào cuối để demo vẫn dùng được khi SDK phát sinh lỗi ngoài dự kiến.
        # Không xuất exception vì request URL có thể chứa thông tin xác thực.
        raise TutorServiceError("Chưa thể xử lý lượt này. Bản nháp được giữ nguyên; bạn hãy thử lại sau.") from None
