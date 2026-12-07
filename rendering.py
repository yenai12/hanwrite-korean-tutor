"""Không hiển thị HTML tùy ý do mô hình hoặc học sinh cung cấp."""

import re
import unicodedata
from difflib import SequenceMatcher
from html import escape
from html.parser import HTMLParser

from assessment import evidence_span


class _DiffSanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.output: list[str] = []
        self.stack: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in {"del", "ins"}:
            self.output.append(f"<{tag}>")
            self.stack.append(tag)
        elif tag == "br":
            self.output.append("<br>")

    def handle_endtag(self, tag):
        if tag in self.stack:
            while self.stack:
                item = self.stack.pop()
                self.output.append(f"</{item}>")
                if item == tag:
                    break

    def handle_data(self, data):
        self.output.append(escape(data))

    def finish(self):
        self.output.extend(f"</{item}>" for item in reversed(self.stack))
        return "".join(self.output)


def sanitize_diff(value: str) -> str:
    parser = _DiffSanitizer()
    parser.feed(value)
    parser.close()
    return parser.finish()


def make_diff(original: str, corrected: str) -> str:
    """Diff ký tự giữ rõ cả lỗi giãn chữ và tiểu từ; luôn escape dữ liệu."""
    pieces = []
    for operation, a, b, c, d in SequenceMatcher(None, original, corrected, autojunk=False).get_opcodes():
        if operation == "equal":
            pieces.append(escape(original[a:b]))
        else:
            if operation in {"delete", "replace"}:
                pieces.append(f"<del>{escape(original[a:b])}</del>")
            if operation in {"insert", "replace"}:
                pieces.append(f"<ins>{escape(corrected[c:d])}</ins>")
    return "".join(pieces)


def character_counts(text: str) -> tuple[int, int]:
    normalized = unicodedata.normalize("NFC", text)
    return len(normalized), len(re.sub(r"\s", "", normalized))


def contains_hangul(text: str) -> bool:
    return bool(re.search(r"[가-힣]", text))


def sentence_count(text: str) -> int:
    return len([piece for piece in re.split(r"(?:(?<!\d)\.(?!\d)|[!?\n。！？])+", text.strip()) if contains_hangul(piece)])


def highlighted_parts(text, concerns):
    spans = sorted({span for item in concerns
                    if (span := evidence_span(text, item.quote, item.occurrence)) is not None})
    cursor = 0
    for start, end in spans:
        if start < cursor:
            continue
        yield text[cursor:start], False
        yield text[start:end], True
        cursor = end
    yield text[cursor:], False


def highlight_suspicions(text, concerns):
    return "".join(f'<mark class="ai-suspect">{escape(part)}</mark>' if marked else escape(part)
                   for part, marked in highlighted_parts(text, concerns))


def review_parts(text, concerns=(), errors=(), levels=(), positives=()):
    """Chia tại mọi ranh giới, giữ cảnh báo lồng nhau, gộp đoạn liền kề cùng nhãn và ưu tiên màu lỗi."""
    annotations = []
    for items, category, quote_field in (
        (concerns, "ai-suspect", "quote"),
        (levels, "above-level", "quote"),
        (errors, "language-error", "original"),
        (positives, "good-part", "quote"),
    ):
        for item in items:
            span = evidence_span(text, getattr(item, quote_field), item.occurrence)
            if span:
                annotations.append((*span, category))
    boundaries = sorted({0, len(text)} | {value for start, end, _ in annotations for value in (start, end)})
    current_start = current_end = 0
    current_classes = None
    for start, end in zip(boundaries, boundaries[1:]):
        raw_classes = {category for left, right, category in annotations if left < end and start < right}
        if raw_classes & {"language-error", "above-level", "ai-suspect"}:
            raw_classes.discard("good-part")
        classes = frozenset(raw_classes)
        if current_classes is not None and classes == current_classes:
            current_end = end
        else:
            if current_classes is not None:
                yield text[current_start:current_end], current_classes
            current_start, current_end, current_classes = start, end, classes
    if current_classes is not None:
        yield text[current_start:current_end], current_classes


def highlight_review(text, concerns=(), errors=(), levels=(), positives=()):
    pieces = []
    for part, categories in review_parts(text, concerns, errors, levels, positives):
        classes = " ".join(sorted(categories))
        pieces.append(f'<mark class="{classes}">{escape(part)}</mark>' if classes else escape(part))
    return "".join(pieces)
