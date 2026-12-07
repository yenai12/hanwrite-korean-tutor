"""Chỉ giữ dấu hiệu có căn cứ; không suy đoán tác giả từ văn phong hay điểm số."""

import re

from assessment import evidence_span
from models import AuthorshipConcern

TOOL_TRACE = re.compile(r"as an AI (?:language )?model|AI 언어 모델로서|인공지능 언어 모델로서|"
                        r"là một (?:mô hình ngôn ngữ|trợ lý) AI", re.I)


_DUNG_PREFIXES = (
    "nội", "noi", "ứng", "ung", "tác", "tac",
    "công", "cong", "hình", "hinh", "bao", "chân", "chan",
)
_NOT_NOI_DUNG = "".join(rf"(?<!{prefix}\s)" for prefix in _DUNG_PREFIXES)


def _affirmative_claim(evidence, messages):
    claim = re.compile(
        rf"\b(?:dùng|{_NOT_NOI_DUNG}dung|nhờ|nho|sử dụng|su dung)\b.{{0,35}}(?:\bAI\b|ChatGPT|Gemini)|"
        r"\b(?:viết|viet)\b.{0,20}\b(?:bằng|bang)\b.{0,10}(?:\bAI\b|ChatGPT|Gemini)|"
        r"(?:\bAI\b|ChatGPT|Gemini).{0,35}\b(?:(?<!tự\s)(?<!tu\s)(?:viết|viet)|tạo|tao|wrote|generated)\b",
        re.I,
    )
    negative = re.compile(
        r"\b(?:không|khong|chưa|chua|chẳng|chang|never|did not|don['’]t|didn['’]t)\b",
        re.I,
    )
    # Xét phủ định trong cửa sổ cục bộ quanh lời tự khai thay vì cả câu dài.
    for message in messages:
        for start, end in sentence_spans(message):
            sentence = message[start:end]
            if evidence not in sentence or "?" in sentence:
                continue
            collapsed = " ".join(sentence.split())
            for match in claim.finditer(collapsed):
                window = collapsed[max(0, match.start() - 40):match.end()]
                if not negative.search(window):
                    return True
    return False


def sentence_spans(text):
    pattern = r'(?:[^.!?。！？\n]|(?<=\d)\.(?=\d))+(?:(?:(?<!\d)\.|\.(?!\d)|[!?。！？])+["”’\']?)?'
    for match in re.finditer(pattern, text):
        part = match.group().strip()
        if part:
            start = match.start() + len(match.group()) - len(match.group().lstrip())
            yield start, start + len(part)


def grounded_concerns(source, concerns, references, learner_messages):
    sentences = set(sentence_spans(source))
    learner_text = "\n".join(learner_messages)
    result, seen = [], set()
    for item in concerns:
        span = evidence_span(source, item.quote, item.occurrence)
        if span not in sentences or span in seen or not item.reason.strip() or not item.evidence.strip():
            continue
        if item.basis == "Trùng bài tham khảo của gia sư":
            # Loại câu ngắn thông dụng và phần chỉ là câu học sinh đã viết/được sửa ở bất kỳ tham khảo nào.
            supported = (
                len(re.sub(r"\s", "", item.quote)) >= 40
                and not any(item.quote in reference.student_original or item.quote in reference.corrected
                            for reference in references)
                and any(item.quote in reference.text and item.evidence in reference.text
                        for reference in references)
            )
        elif item.basis == "Học sinh tự khai dùng AI":
            supported = item.evidence in learner_text and _affirmative_claim(item.evidence, learner_messages)
        else:
            supported = item.evidence in item.quote and bool(TOOL_TRACE.search(item.evidence))
        if supported:
            reason = {
                "Trùng bài tham khảo của gia sư": "Câu trùng phần mới trong bài tham khảo trước đó của gia sư; cần trao đổi thêm về cách sử dụng hỗ trợ.",
                "Học sinh tự khai dùng AI": "Có lời tự khai sử dụng AI trong hội thoại; cần xác nhận mức độ hỗ trợ đối với câu này.",
                "Dấu vết công cụ AI": "Câu có dấu vết cách xưng hô của công cụ AI; cần trao đổi thêm, chưa xác định được tác giả.",
            }[item.basis]
            result.append(item.model_copy(update={"reason": reason}))
            seen.add(span)
    return result


def review_authorship(source, proposed, references, learner_messages):
    candidates = list(proposed)
    # Vẫn tìm dấu vết rõ và câu trùng nguồn ngay cả khi mô hình bỏ sót trường này.
    for start, end in sentence_spans(source):
        quote = source[start:end]
        occurrence = sum(1 for match in re.finditer(re.escape(quote), source) if match.start() <= start)
        trace = TOOL_TRACE.search(quote)
        if trace:
            candidates.append(AuthorshipConcern(quote=quote, occurrence=occurrence, basis="Dấu vết công cụ AI",
                              evidence=trace.group(), reason="Cần trao đổi thêm về dấu vết công cụ."))
        if any(quote in item.text for item in references):
            candidates.append(AuthorshipConcern(quote=quote, occurrence=occurrence, basis="Trùng bài tham khảo của gia sư",
                              evidence=quote, reason="Câu trùng nguồn đã biết; cần trao đổi thêm."))
    return grounded_concerns(source, candidates, references, learner_messages)
