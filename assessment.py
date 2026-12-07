"""Rubric 5 điểm: Python tính điểm từ nhận xét có căn cứ trong bài gốc."""

import re
import unicodedata
from decimal import Decimal

from models import CriterionScore, TutorResponse

CONTENT_RANGES = {
    "Rất phong phú": (Decimal("2"), Decimal("2")),
    "Phong phú": (Decimal("0.8"), Decimal("1.2")),
    "Không phong phú lắm": (Decimal("0.3"), Decimal("0.7")),
    "Không phong phú": (Decimal("0"), Decimal("0.2")),
}
GRAMMAR_CATEGORIES = {"Tiểu từ", "Chia đuôi câu", "Ngữ pháp", "Ngữ cảnh"}
_NIEUN_SYLLABLES = "".join(chr(0xAC00 + i * 28 + 4) for i in range(19 * 21))
COMMON_CONNECTORS = re.compile(
    rf"(?<![가-힣])(?:"
    rf"(?<![가-힣][을를]\s)그리고(?!\s*(?:싶|있|보))"
    rf"|그래서|그러나|하지만|그런데|또한"
    rf"|(?<![가-힣][을를]\s)따라서"
    rf"|그러면(?!\s*안\s*(?:되|돼|됩))"
    rf"|그러니까"
    rf"|(?<![가-힣][는은ㄴ]\s)(?<![{_NIEUN_SYLLABLES}]\s)반면에"
    rf"|게다가|예를 들면|예를 들어"
    rf")(?![가-힣])"
)


def evidence_span(text, quote, occurrence=1):
    if not quote or not quote.strip() or occurrence < 1:
        return None
    matches = re.finditer(re.escape(quote), text)
    return next((match.span() for index, match in enumerate(matches, 1) if index == occurrence), None)


def _nfc_with_spans(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Chuẩn hóa NFC đồng thời giữ ánh xạ vị trí về chuỗi gốc."""
    groups: list[tuple[int, int]] = []
    for index, char in enumerate(text):
        code = ord(char)
        continues = (
            unicodedata.combining(char) != 0
            or 0x1161 <= code <= 0x1175
            or 0x11A8 <= code <= 0x11C2
        )
        if continues and groups:
            start, _ = groups[-1]
            groups[-1] = (start, index + 1)
        else:
            groups.append((index, index + 1))
    nfc_chars, spans = [], []
    for start, end in groups:
        part = unicodedata.normalize("NFC", text[start:end])
        for char in part:
            nfc_chars.append(char)
            spans.append((start, end))
    return "".join(nfc_chars), spans


def resolve_evidence_span(text, quote, occurrence=1):
    """Tìm vị trí trích dẫn khớp nguyên văn, hoặc thử NFC / bỏ khoảng trắng thừa."""
    if not quote or not quote.strip() or occurrence < 1:
        return None
    span = evidence_span(text, quote, occurrence)
    if span is not None:
        return quote, occurrence, span
    candidates = []
    for candidate in (
        unicodedata.normalize("NFC", quote),
        quote.strip(),
        unicodedata.normalize("NFC", quote.strip()),
    ):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    for candidate in candidates:
        if candidate != quote:
            span = evidence_span(text, candidate, occurrence)
            if span is not None:
                return candidate, occurrence, span
    if unicodedata.normalize("NFC", text) != text:
        nfc_text, char_spans = _nfc_with_spans(text)
        for candidate in candidates:
            nspan = evidence_span(nfc_text, candidate, occurrence)
            if nspan is None:
                continue
            raw_span = (char_spans[nspan[0]][0], char_spans[nspan[1] - 1][1])
            resolved_quote = text[raw_span[0]:raw_span[1]]
            resolved_occ = next(
                (idx for idx, match in enumerate(re.finditer(re.escape(resolved_quote), text), 1)
                 if match.start() == raw_span[0]),
                None,
            )
            if resolved_occ is not None:
                return resolved_quote, resolved_occ, raw_span
    return None


def deduction_rows(source, errors):
    """Một vị trí lỗi chỉ bị trừ một lần, ưu tiên mức trừ cao hơn khi trùng."""
    candidates = []
    for error in errors:
        span = evidence_span(source, error.original, error.occurrence)
        if span is None:
            raise ValueError("Lỗi chấm điểm không có trích dẫn đúng trong bài gốc.")
        amount = Decimal("0.2") if error.category in GRAMMAR_CATEGORIES else Decimal("0.1")
        candidates.append((span, amount, error))
    rows = []
    for span, amount, error in sorted(candidates, key=lambda row: (-row[1], row[0])):
        if not any(span[0] < previous[0][1] and previous[0][0] < span[1] for previous in rows):
            rows.append((span, amount, error))
    return sorted(rows, key=lambda row: row[0])


def _non_negative_float(value: Decimal) -> float:
    number = float(value)
    return 0.0 if number == 0 else number


def calculate_scores(source: str, response: TutorResponse, questions: list[str]):
    if not questions:
        raise ValueError("Chưa có câu hỏi đề bài để đối chiếu.")
    relevance, review = response.task_relevance, response.assessment
    if relevance is None:
        raise ValueError("Thiếu bước kiểm tra phù hợp đề bài.")
    if not relevance.on_topic:
        if review is not None or response.scores or response.errors or response.reference_paragraph.strip() or response.corrected_sentence.strip() or response.accepted:
            raise ValueError("Bài sai đề phải dừng chấm trước khi phân tích hoặc sửa bài.")
        return []
    if not response.accepted or review is None or review.content is None or review.cohesion is None:
        raise ValueError("Thiếu phân tích rubric cho bài đúng đề.")
    content, cohesion = review.content, review.cohesion
    expected = set(range(1, len(questions) + 1))
    if {item.question_number for item in content.questions} != expected or len(content.questions) != len(expected):
        raise ValueError("Chưa đối chiếu đầy đủ từng câu hỏi của đề bài.")
    counts = []
    for question in content.questions:
        spans, ideas = set(), set()
        for idea in question.ideas:
            span = evidence_span(source, idea.quote, idea.occurrence)
            if span is None or not idea.description.strip():
                raise ValueError("Ý triển khai phải có căn cứ trong bài gốc.")
            # Không đếm lặp hoặc lồng nhau cùng một trích dẫn để đạt ba ý cho cùng câu hỏi.
            if any(span[0] < prev[1] and prev[0] < span[1] for prev in spans) or idea.description.strip().casefold() in ideas:
                raise ValueError("Các ý triển khai bị đếm lặp.")
            spans.add(span)
            ideas.add(idea.description.strip().casefold())
        counts.append(len(spans))
    lower, upper = CONTENT_RANGES[content.band]
    content_score = Decimal(str(content.score))
    if not lower <= content_score <= upper:
        raise ValueError("Điểm nội dung không khớp mức độ phong phú.")
    if content.band == "Rất phong phú" and (not counts or min(counts) < 3):
        raise ValueError("Mức rất phong phú cần ít nhất ba ý phân biệt cho mỗi câu hỏi.")
    seen = set()
    for connector in cohesion.connectors:
        span = evidence_span(source, connector.quote, connector.occurrence)
        if span is None or any(span[0] < prev[1] and prev[0] < span[1] for prev in seen):
            raise ValueError("Liên từ bị thiếu căn cứ hoặc đếm trùng.")
        seen.add(span)
    if any(match.span() not in seen for match in COMMON_CONNECTORS.finditer(source)):
        raise ValueError("Chưa đánh giá đầy đủ các liên từ có trong bài gốc.")
    total = len(cohesion.connectors)
    appropriate = sum(item.appropriate for item in cohesion.connectors)
    cohesion_score = Decimal("0") if not total else (
        Decimal("1") if cohesion.coherent and appropriate * 10 >= total * 9 else Decimal("0.5"))
    deductions = deduction_rows(source, response.errors)
    accuracy = max(Decimal("0"), Decimal("2") - sum((row[1] for row in deductions), Decimal("0")))
    content_comment = content.comment + " Ý đã triển khai theo câu hỏi: " + "; ".join(
        f"{item.question_number}: {len(item.ideas)} ý" for item in content.questions)
    cohesion_comment = cohesion.comment + (f" Liên từ phù hợp: {appropriate}/{total}." if total else " Không có liên từ: 0 điểm.")
    accuracy_comment = review.accuracy_comment + f" Có {len(deductions)} vị trí lỗi tính trừ điểm."
    return [CriterionScore(criterion="Nội dung", score=_non_negative_float(content_score), comment=content_comment.strip()),
            CriterionScore(criterion="Liên kết", score=_non_negative_float(cohesion_score), comment=cohesion_comment.strip()),
            CriterionScore(criterion="Độ chính xác", score=_non_negative_float(accuracy), comment=accuracy_comment.strip())]


def total_score(scores):
    value = float(sum((Decimal(str(item.score)) for item in scores), Decimal("0")))
    return 0.0 if value == 0 else value


def format_score(value):
    formatted = f"{value:.1f}"
    if formatted == "-0.0":
        formatted = "0.0"
    return formatted.replace(".", ",")
