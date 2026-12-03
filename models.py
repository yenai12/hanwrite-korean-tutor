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


class OutlineItem(BaseModel):
    heading: str
    idea: str = Field(description="Ý học sinh đã chia sẻ, không bịa thêm chi tiết.")
    source_quote: str = Field(description="Trích nguyên văn một cụm từ học sinh đã nói/viết làm căn cứ cho ý này.")


class TutorResponse(BaseModel):
    reply_markdown: str = Field(description="Phản hồi thân thiện bằng tiếng Việt; không tự đặt câu hỏi tiếp theo.")
    diff_html: str = Field(description="Trả chuỗi rỗng; ứng dụng tự tính diff an toàn từ bản gốc và bản sửa.")
    corrected_sentence: str = Field(description="Phần viết đã sửa: một/nhiều câu, một/nhiều đoạn; giữ ngắt đoạn. Rỗng nếu chưa có bài viết.")
    matched_grammars: list[str] = Field(description="Tên chính xác mục tiêu đã dùng ĐÚNG trong câu gốc, không tính phần AI thêm.")
    strengths: list[str] = Field(description="Ưu điểm cụ thể, trích dẫn chính xác từ/cụm từ người học thực sự viết.")
    vocab_expansion: list[VocabItem]
    synonyms_antonyms: list[WordRelation]
    next_stage: Literal[1, 2, 3, 4]
    # Các trường bổ sung giúp ứng dụng lưu lỗi và điểm mà không parse Markdown.
    accepted: bool = Field(description="Chỉ true nếu bài đúng loại yêu cầu, có tiếng Hàn và bám chủ đề; sai ngữ pháp vẫn nhận để sửa.")
    errors: list[WritingError]
    scores: list[CriterionScore] = Field(description="Chỉ khi học sinh yêu cầu chấm bài: đúng 4 tiêu chí, mỗi tiêu chí /25; lúc khác trả [].")
    reference_paragraph: str = Field(description="Bài tham khảo khi chấm bài, có thể nhiều đoạn, giới hạn TOPIK I; lúc khác rỗng.")
    next_question: str = Field(default="", description="Một câu hỏi gợi mở tiếng Việt, có thể kèm tiếng Hàn, dựa trên ý học sinh vừa chia sẻ.")
    outline: list[OutlineItem] = Field(default_factory=list, description="Dàn ý theo mạch học sinh chọn, mỗi ý có trích dẫn làm căn cứ.")
    ready_to_compose: bool = Field(default=False, description="Ý chính và ý hỗ trợ đã đủ rõ để đề nghị ghép bài; không dựa vào số câu.")
    readiness_reason: str = Field(default="", description="Nhận xét ngắn về mạch ý, phần đã rõ và phần có thể phát triển thêm.")
    draft_action: Literal["append", "replace_last", "replace_all"] = Field(
        default="append", description="append khi thêm ý; replace_last khi sửa phần cuối; replace_all khi học sinh gửi bản thay toàn bài.")
