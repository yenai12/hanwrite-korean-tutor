"""Google GenAI SDK mới (google-genai), structured output với Pydantic."""

import logging
import re
from itertools import islice

import httpx
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from models import TutorResponse
from prompts import SYSTEM_PROMPT, build_context
from settings import DEFAULT_MODEL, resolve_model_name
from workflow import LearningSession, ResponseContractError, validate_response

LOGGER = logging.getLogger(__name__)
FALLBACK_MODELS = (DEFAULT_MODEL, "gemini-3.1-flash-lite", "gemini-2.5-flash-lite")


class TutorServiceError(Exception):
    """Thông báo có thể hiển thị, không chứa khóa hay nội dung lỗi HTTP thô."""


def _available_fallback(client, failed_model: str) -> str | None:
    """Chỉ chọn Flash-Lite đã được API xác nhận hỗ trợ generateContent với khóa này."""
    available = set()
    models = client.models.list(config=types.ListModelsConfig(page_size=100))
    for model in islice(models, 200):
        name = (model.name or "").removeprefix("models/")
        if name in FALLBACK_MODELS and "generateContent" in (model.supported_actions or []):
            available.add(name)
        if DEFAULT_MODEL in available and DEFAULT_MODEL != failed_model:
            break
    return next((name for name in FALLBACK_MODELS if name != failed_model and name in available), None)


def validate_beginner_output(response: TutorResponse) -> None:
    # Lớp chặn bổ sung cho một số cấu trúc TOPIK II thường bị mô hình gợi ý nhầm.
    # Không dùng lớp này để tuyên bố tự động phân loại được toàn bộ từ vựng TOPIK.
    advanced = re.compile(r"더라도|는\s*바람에|기\s*마련이|기는커녕|뿐만\s*아니라|는\s*반면에|고자\s|는\s*셈이|으므로")
    korean_outputs = [response.corrected_sentence, response.reference_paragraph]
    korean_outputs += [entry.example for entry in response.vocab_expansion]
    korean_outputs += [entry.word for entry in response.vocab_expansion]
    korean_outputs += [word for entry in response.synonyms_antonyms for word in entry.synonyms + entry.antonyms]
    if any(advanced.search(text) for text in korean_outputs):
        raise ResponseContractError("Mô hình đưa vào cấu trúc vượt phạm vi Sơ cấp.")


def get_tutor_response(session: LearningSession, text: str, api_key: str, model: str) -> TutorResponse:
    if not api_key.strip():
        raise TutorServiceError("Gia sư chưa sẵn sàng. Vui lòng thử lại sau.")
    if not model.strip():
        raise TutorServiceError("Gia sư chưa sẵn sàng. Vui lòng thử lại sau.")
    try:
        # Tường minh chọn HTTPX để việc bắt lỗi mạng nhất quán cả SDK 1.x–3.x.
        # Dùng context manager để đóng kết nối sau mỗi lượt, không cache key toàn cục.
        with genai.Client(
            api_key=api_key.strip(),
            http_options=types.HttpOptions(
                timeout=45_000,
                api_version="v1beta",
                retry_options=types.HttpRetryOptions(attempts=1),
                httpx_client=httpx.Client(timeout=45),
            ),
        ) as client:
            selected_model = resolve_model_name(model)
            contents = build_context(session, text)
            config = types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                # Gemini mới không dùng temperature/top_p/top_k tùy chỉnh.
                max_output_tokens=8192,
                response_mime_type="application/json",
                response_json_schema=TutorResponse.model_json_schema(),
            )
            try:
                result = client.models.generate_content(model=selected_model, contents=contents, config=config)
            except errors.APIError as first_error:
                if first_error.code != 404:
                    raise
                fallback = _available_fallback(client, selected_model)
                if fallback is None:
                    raise
                # Giá trị này luôn từ allowlist hằng số, không lấy chuỗi lỗi/khóa để log.
                LOGGER.warning("Gemini selected an available fallback model: %s", fallback)
                result = client.models.generate_content(model=fallback, contents=contents, config=config)
        if not result.text:
            raise TutorServiceError("Gemini chưa trả về nội dung. Hãy thử gửi lại bài sau một lúc.")
        response = TutorResponse.model_validate_json(result.text)
        validate_beginner_output(response)
        validate_response(session, text, response)
        return response
    except TutorServiceError:
        raise
    except errors.APIError as exc:
        code = exc.code if isinstance(exc.code, int) else 0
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
