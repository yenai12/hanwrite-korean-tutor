"""JSON contract sinh JSON Schema cho Google GenAI bằng model_json_schema()."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

ErrorCategory = Literal["Tiểu từ", "Chia đuôi câu", "Ngữ pháp", "Ngữ cảnh", "Từ vựng", "Chính tả", "Giãn chữ"]
Criterion = Literal["Nội dung", "Liên kết", "Độ chính xác"]
CRITERIA = ("Nội dung", "Liên kết", "Độ chính xác")
CRITERION_MAXIMA = {"Nội dung": 2.0, "Liên kết": 1.0, "Độ chính xác": 2.0}


class TextEvidence(BaseModel):
    quote: str = Field(min_length=1, description="Trích nguyên văn trong bài gốc, không sửa chữ.")
    occurrence: int = Field(default=1, ge=1, description="Lần xuất hiện của trích dẫn trong bài gốc, đếm từ 1.")


class StrengthHighlight(TextEvidence):
    quote: str = Field(min_length=1, description="Trích nguyên văn cụm/câu học sinh làm tốt trong bài gốc.")
    reason: str = Field(min_length=1, description="Giải thích ngắn vì sao phần này làm tốt.")


class IdeaEvidence(TextEvidence):
    description: str


class QuestionReview(BaseModel):
    question_number: int = Field(ge=1)
    ideas: list[IdeaEvidence]


class ContentReview(BaseModel):
    band: Literal["Rất phong phú", "Phong phú", "Không phong phú lắm", "Không phong phú"]
    score: float = Field(ge=0, le=2, multiple_of=0.1)
    questions: list[QuestionReview]
    comment: str


class ConnectorUse(TextEvidence):
    quote: str = Field(min_length=1, description="Chỉ trích đúng từ/cụm liên từ như 그리고, không trích cả câu.")
    appropriate: bool
    explanation: str


class CohesionReview(BaseModel):
    coherent: bool
    connectors: list[ConnectorUse]
    comment: str


class TaskRelevance(BaseModel):
    on_topic: bool
    reason: str = Field(min_length=1, description="Đối chiếu đề bài cố định và nội dung thực tế, không dùng lỗi ngữ pháp để kết luận sai đề.")


class RubricAssessment(BaseModel):
    content: ContentReview | None = None
    cohesion: CohesionReview | None = None
    accuracy_comment: str = ""


class AuthorshipConcern(TextEvidence):
    basis: Literal["Trùng bài tham khảo của gia sư", "Học sinh tự khai dùng AI", "Dấu vết công cụ AI"]
    evidence: str = Field(description="Căn cứ nguyên văn từ bài tham khảo cũ, lời tự khai hoặc dấu vết công cụ; không dựa vào văn hay/ít lỗi.")
    reason: str


class TutorReference(BaseModel):
    text: str
    student_original: str
    corrected: str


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
    original: str = Field(min_length=1)
    correction: str
    explanation: str
    occurrence: int = Field(default=1, ge=1)


class LevelConcern(TextEvidence):
    kind: Literal["Ngữ pháp", "Từ vựng"]
    label: str
    scope: Literal["Ngoài phạm vi Sơ cấp/TOPIK I", "Chưa thuộc phạm vi buổi học"]
    reason: str
    simpler_alternative: str
    source: str = Field(default="", description="Ứng dụng xác định nguồn đối chiếu; mô hình để rỗng.")


def _plain_model_data(value):
    """Tách dữ liệu khỏi danh tính lớp của mô-đun trước khi nạp lại Streamlit."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python", warnings=False)
    if isinstance(value, dict):
        return {key: _plain_model_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_model_data(item) for item in value]
    return value


class WritingReview(BaseModel):
    original: str
    errors: list[WritingError] = Field(default_factory=list)
    level_concerns: list[LevelConcern] = Field(default_factory=list)
    authorship_concerns: list[AuthorshipConcern] = Field(default_factory=list)
    positive_highlights: list[StrengthHighlight] = Field(default_factory=list)
    language_reviewed: bool = True

    @model_validator(mode="before")
    @classmethod
    def normalize_related_models(cls, value):
        # Lớp cùng tên sau reload là lớp Python khác. Dùng dữ liệu thuần rồi
        # kiểm tra lại đầy đủ, thay vì bỏ validation hoặc xóa bài trong phiên.
        return _plain_model_data(value)


class CriterionScore(BaseModel):
    criterion: Criterion
    score: float = Field(ge=0, le=2, multiple_of=0.1)
    comment: str


class OutlineItem(BaseModel):
    heading: str
    idea: str = Field(description="Ý học sinh đã chia sẻ, không bịa thêm chi tiết.")
    source_quote: str = Field(description="Trích nguyên văn một cụm từ học sinh đã nói/viết làm căn cứ cho ý này.")


class TutorResponse(BaseModel):
    reply_markdown: str = Field(
        description="Phản hồi tiếng Việt; khi accepted=true bắt buộc có mục 'Độ mạch lạc & liên kết' chỉ rõ câu cộc lốc/lặp cấu trúc/nhảy ý/mâu thuẫn logic ngữ nghĩa nhân–quả hoặc tương phản (nếu có) kèm 1–2 gợi ý ghép/sửa câu Sơ cấp; không tự đặt câu hỏi tiếp theo."
    )
    diff_html: str = Field(description="Trả chuỗi rỗng; ứng dụng tự tô xanh lá phần làm tốt, đỏ vị trí lỗi ngôn ngữ cụ thể, cam phần vượt Sơ cấp TOPIK 3+, vàng câu nghi vấn AI có căn cứ.")
    corrected_sentence: str = Field(description="Phần viết đã sửa: một/nhiều câu, một/nhiều đoạn; giữ ngắt đoạn. Rỗng nếu chưa có bài viết.")
    matched_grammars: list[str] = Field(description="Tên chính xác mục tiêu đã dùng ĐÚNG trong câu gốc, không tính phần AI thêm.")
    strengths: list[str] = Field(
        default_factory=list,
        description="Ưu điểm thực chất kèm trích dẫn; cấm khen xã giao hay câu đơn cơ bản. Trả [] nếu bài yếu hoặc lủng củng.",
    )
    vocab_expansion: list[VocabItem]
    synonyms_antonyms: list[WordRelation]
    next_stage: Literal[1, 2, 3, 4]
    # Các trường bổ sung giúp ứng dụng lưu lỗi và điểm mà không parse Markdown.
    accepted: bool = Field(description="Chỉ true nếu bài đúng loại yêu cầu, có tiếng Hàn và bám chủ đề; sai ngữ pháp vẫn nhận để sửa.")
    errors: list[WritingError] = Field(
        description="CHỈ lỗi ngôn ngữ cụ thể (sai tiểu từ, chia thì/đuôi câu, bất quy tắc, chính tả, giãn chữ, sai kết hợp từ). Tuyệt đối KHÔNG đưa vượt cấp hay lỗi lủng củng/lặp câu/bố cục vào đây."
    )
    scores: list[CriterionScore] = Field(default_factory=list, description="Trả []; ứng dụng tự tính ba điểm thành phần theo rubric 5 điểm từ assessment và errors.")
    reference_paragraph: str = Field(description="Bài tham khảo khi chấm bài, có thể nhiều đoạn, giới hạn TOPIK I; lúc khác rỗng.")
    next_question: str = Field(default="", description="Một câu hỏi gợi mở tiếng Việt, có thể kèm tiếng Hàn, dựa trên ý học sinh vừa chia sẻ.")
    outline: list[OutlineItem] = Field(default_factory=list, description="Dàn ý theo mạch học sinh chọn, mỗi ý có trích dẫn làm căn cứ.")
    ready_to_compose: bool = Field(default=False, description="Ý chính và ý hỗ trợ đã đủ rõ để đề nghị ghép bài; không dựa vào số câu.")
    readiness_reason: str = Field(default="", description="Nhận xét ngắn về mạch ý, phần đã rõ và phần có thể phát triển thêm.")
    draft_action: Literal["append", "replace_last", "replace_all"] = Field(
        default="append", description="append khi thêm ý; replace_last khi sửa phần cuối; replace_all khi học sinh gửi bản thay toàn bài.")
    task_relevance: TaskRelevance | None = None
    assessment: RubricAssessment | None = Field(default=None, description="Chỉ phân tích điểm khi yêu cầu chấm và đúng đề; sai đề dừng ngay, trả null.")
    authorship_concerns: list[AuthorshipConcern] = Field(default_factory=list, description="Chỉ câu nguyên văn có căn cứ cụ thể cần xem lại; không khẳng định tác giả, không dùng để trừ điểm.")
    level_concerns: list[LevelConcern] = Field(
        default_factory=list,
        description="CHỈ trích phần ĐÚNG ngữ pháp nhưng dùng cấu trúc Trung–Cao cấp (TOPIK 3+) hoặc từ Hán Hàn học thuật; tuyệt đối không đánh dấu ngữ pháp/trạng từ TOPIK 1–2 (như -아서/어서, 자주...) hay câu sai ngữ pháp.",
    )
    positive_highlights: list[StrengthHighlight] = Field(
        default_factory=list,
        description="Tối đa 1–2 cụm/câu làm tốt nổi bật để tô xanh lá; không khen câu đơn cơ bản/xã giao, trả [] nếu bài yếu hoặc lủng củng.",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_related_models(cls, value):
        return _plain_model_data(value)
