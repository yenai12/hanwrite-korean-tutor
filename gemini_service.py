"""Google GenAI SDK mới (google-genai), structured output với Pydantic."""

import re

import httpx
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from models import TutorResponse
from prompts import SYSTEM_PROMPT, build_context
from workflow import LearningSession, ResponseContractError, validate_response


class TutorServiceError(Exception):
    """Thông báo có thể hiển thị, không chứa khóa hay nội dung lỗi HTTP thô."""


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
        raise TutorServiceError("Bạn hãy nhập Gemini API Key trong thanh bên để bắt đầu viết.")
    if not model.strip():
        raise TutorServiceError("Tên mô hình đang trống. Hãy kiểm tra GEMINI_MODEL trong .env.")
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
            result = client.models.generate_content(
                model=model.strip(),
                contents=build_context(session, text),
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    temperature=0.35,
                    max_output_tokens=8192,
                    response_mime_type="application/json",
                    # Dùng JSON Schema gốc của Pydantic: next_stage có enum số.
                    # response_schema qua lớp OpenAPI của SDK chỉ nhận enum chuỗi.
                    response_json_schema=TutorResponse.model_json_schema(),
                ),
            )
        if not result.text:
            raise TutorServiceError("Gemini chưa trả về nội dung. Hãy thử gửi lại bài sau một lúc.")
        response = TutorResponse.model_validate_json(result.text)
        validate_beginner_output(response)
        validate_response(session, text, response)
        return response
    except TutorServiceError:
        raise
    except errors.APIError as exc:
        code = exc.code
        if code in {401, 403}:
            message = "API Key chưa hợp lệ hoặc chưa được cấp quyền cho mô hình. Hãy kiểm tra khóa trong thanh bên."
        elif code == 429:
            message = "Gemini đang giới hạn lượt gọi hoặc tài khoản đã hết hạn mức. Hãy chờ một lúc hoặc kiểm tra hạn mức API."
        elif code == 404:
            message = "Không tìm thấy mô hình. Hãy kiểm tra GEMINI_MODEL trong .env và quyền truy cập của API Key."
        elif code == 400:
            message = "Gemini từ chối yêu cầu. Hãy kiểm tra API Key và mô hình có hỗ trợ Structured Output."
        else:
            message = "Dịch vụ Gemini tạm thời chưa phản hồi. Bài đã lưu vẫn còn; hãy thử lại sau."
        raise TutorServiceError(message) from None
    except (httpx.HTTPError, TimeoutError, ConnectionError, OSError):
        raise TutorServiceError("Không kết nối được Gemini hoặc đã quá thời gian chờ. Hãy kiểm tra mạng và thử lại.") from None
    except (ValidationError, ResponseContractError, ValueError, TypeError):
        raise TutorServiceError("Phản hồi AI chưa đúng cấu trúc hoặc yêu cầu bài học. Bản nháp được giữ nguyên; hãy thử gửi lại.") from None
    except Exception:
        # Hàng rào cuối để demo vẫn dùng được khi SDK phát sinh lỗi ngoài dự kiến.
        # Không xuất exception vì request URL có thể chứa thông tin xác thực.
        raise TutorServiceError("Chưa thể xử lý lượt này. Bản nháp được giữ nguyên; bạn hãy thử lại sau.") from None
