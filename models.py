"""JSON contract sinh JSON Schema cho Google GenAI bằng model_json_schema()."""

from typing import Literal

from pydantic import BaseModel, Field

ErrorCategory = Literal["Tiểu từ", "Chia đuôi câu", "Chính tả", "Giãn chữ"]
Criterion = Literal["Hoàn thành đề bài", "Ngữ pháp & Tiểu từ", "Từ vựng", "Chính tả & Giãn chữ"]
CRITERIA = ("Hoàn thành đề bài", "Ngữ pháp & Tiểu từ", "Từ vựng", "Chính tả & Giãn chữ")


class VocabItem(BaseModel):
    word: str
    meaning: str
    example: str


class WordRelation(BaseModel):
    original_word: str
    synonyms: list[str]
    antonyms: list[str]
    usage_tip: str


class WritingError(BaseModel):
    category: ErrorCategory
    original: str
    correction: str
    explanation: str


class CriterionScore(BaseModel):
    criterion: Criterion
    score: int = Field(ge=0, le=25)
    comment: str


class TutorResponse(BaseModel):
    reply_markdown: str = Field(description="Phản hồi thân thiện bằng tiếng Việt; không tự đặt câu hỏi tiếp theo.")
    diff_html: str = Field(description="Chỉ dùng del và ins để so sánh câu gốc và câu sửa, không style hoặc script.")
    corrected_sentence: str = Field(description="Một câu đã sửa; ở bước 3 là toàn bộ đoạn đã sửa; rỗng nếu không nhận bài.")
    matched_grammars: list[str] = Field(description="Tên chính xác mục tiêu đã dùng ĐÚNG trong câu gốc, không tính phần AI thêm.")
    strengths: list[str] = Field(description="Ưu điểm cụ thể, trích dẫn chính xác từ/cụm từ người học thực sự viết.")
    vocab_expansion: list[VocabItem]
    synonyms_antonyms: list[WordRelation]
    next_stage: Literal[1, 2, 3, 4]
    # Các trường bổ sung giúp ứng dụng lưu lỗi và điểm mà không parse Markdown.
    accepted: bool = Field(description="Chỉ true nếu bài đúng loại yêu cầu, có tiếng Hàn và bám chủ đề; sai ngữ pháp vẫn nhận để sửa.")
    errors: list[WritingError]
    scores: list[CriterionScore] = Field(description="Chỉ ở bước chấm đoạn: đúng 4 tiêu chí, mỗi tiêu chí /25; bước khác trả [].")
    reference_paragraph: str = Field(description="Đoạn tham khảo tự nhiên ở bước chấm đoạn, giới hạn TOPIK I; bước khác rỗng.")
