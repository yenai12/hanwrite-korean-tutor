"""Chỉ giữ dấu hiệu có căn cứ; không suy đoán tác giả từ văn phong hay điểm số."""

import re

from assessment import evidence_span


def sentence_spans(text):
    for match in re.finditer(r'[^.!?。！？\n]+(?:[.!?。！？]+["”’\']?)?', text):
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
            # Loại câu ngắn thông dụng và phần chỉ là câu học sinh đã được sửa.
            supported = len(re.sub(r"\s", "", item.quote)) >= 40 and any(
                item.quote in reference.text and item.evidence in reference.text
                and item.quote not in reference.student_original and item.quote not in reference.corrected
                for reference in references)
        elif item.basis == "Học sinh tự khai dùng AI":
            supported = item.evidence in learner_text and bool(re.search(
                r"(?:dùng|dung|nhờ|nho|sử dụng|su dung).{0,35}(?:\bAI\b|ChatGPT|Gemini)|"
                r"(?:\bAI\b|ChatGPT|Gemini).{0,35}(?:viết|viet|tạo|tao|wrote|generated)", item.evidence, re.I))
        else:
            supported = item.evidence in item.quote and bool(re.search(
                r"as an AI (?:language )?model|AI 언어 모델로서|인공지능 언어 모델로서|"
                r"là một (?:mô hình ngôn ngữ|trợ lý) AI", item.evidence, re.I))
        if supported:
            reason = {
                "Trùng bài tham khảo của gia sư": "Câu trùng phần mới trong bài tham khảo trước đó của gia sư; cần trao đổi thêm về cách sử dụng hỗ trợ.",
                "Học sinh tự khai dùng AI": "Có lời tự khai sử dụng AI trong hội thoại; cần xác nhận mức độ hỗ trợ đối với câu này.",
                "Dấu vết công cụ AI": "Câu có dấu vết cách xưng hô của công cụ AI; cần trao đổi thêm, chưa xác định được tác giả.",
            }[item.basis]
            result.append(item.model_copy(update={"reason": reason}))
            seen.add(span)
    return result
