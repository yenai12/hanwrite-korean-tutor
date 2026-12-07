"""Đối chiếu một số mẫu đã biết và nhận xét có trích dẫn của gia sư."""

import re

from assessment import evidence_span
from models import LevelConcern

VOCAB_SOURCE = "NIKL, 한국어 교육 어휘 내용 개발 (4단계), phụ lục (2015)"
# Năm gốc từ đã đối chiếu trong phụ lục chính thức; đây không phải toàn bộ từ vựng TOPIK.
# https://www.korean.go.kr/common/download.do?c_file_name=5e2f0471-a53f-46f0-a0ab-dde253ac0241_1.pdf&file_path=reportData
VOCAB_RULES = (
    ("섭취", "고급", "먹다 / 마시다, chọn theo ngữ cảnh"),
    ("향상", "중급", "더 잘하다, điều chỉnh theo câu gốc"),
    ("미각", "고급", "맛, hoặc diễn đạt cảm nhận bằng 맛있다"),
    ("영양소", "고급", "몸에 좋은 것, nếu giữ đúng ý muốn nói"),
    ("탄수화물", "고급", "Giải thích bằng từ quen thuộc, hoặc giữ thuật ngữ nếu đề yêu cầu rồi trao đổi với giáo viên"),
)
_NIEUN_SYLLABLES = "".join(chr(0xAC00 + i * 28 + 4) for i in range(19 * 21))
_RIEUL_SYLLABLES = "".join(chr(0xAC00 + i * 28 + 8) for i in range(19 * 21))

GRAMMAR_RULES = (
    ("-더라도", r"더라도", "Dùng hai câu ngắn và từ nối phù hợp; giữ ý nhượng bộ."),
    ("-는 바람에", r"(?<!(?<![가-힣])부)는\s*바람에", "Nêu sự việc và kết quả bằng hai câu ngắn, nối bằng 그래서 khi phù hợp."),
    ("-기 마련이다", r"기\s*마련(?:이[가-힣]*|입니다|이다)?", "Diễn đạt điều thường xảy ra bằng 보통 và câu ngắn."),
    ("-기는커녕", r"기는커녕", "Tách các ý phủ định thành hai câu, giải thích rõ sự đối chiếu."),
    ("-을 뿐만 아니라", r"뿐만\s*아니라", "Có thể dùng hai câu ngắn nối bằng 그리고 hoặc 또한 khi giữ đúng ý."),
    ("-는 반면에", r"는\s*반면에", "Dùng hai câu và 하지만 khi phù hợp với ý đối chiếu."),
    ("-고자", r"고자(?=[\s,.!?]|$)", "Diễn đạt ý muốn bằng -고 싶다 nếu phù hợp ngữ cảnh."),
    ("-는 셈이다", rf"(?:(?:는|은|ㄴ)\s*|[{_NIEUN_SYLLABLES}]\s+)셈(?:이[가-힣]*|입니다|이다)?", "Giải thích trực tiếp ý kết luận bằng những câu ngắn."),
    ("-(으)므로", r"(?:으|[가-힣])므로(?=[\s,.!?]|$)", "Có thể dùng hai câu nêu nguyên nhân và kết quả, nối bằng 그래서."),
    ("-느라고", r"(?<=[가-힣])느라고(?=[.!?,~\s]|$)", "Nêu lý do bằng -(으)니까 hoặc -아서/어서 với hai câu Sơ cấp rõ ý."),
    ("-(으)ㄹ 만하다", rf"(?:을|[{_RIEUL_SYLLABLES}])\s+만(?:하[가-힣]*|해[가-힣]*|했[가-힣]*|합[가-힣]*|한(?=\s|[.!?,~]|$))", "Diễn đạt bằng -아/어 보세요 hoặc -고 싶어요 theo ngữ cảnh Sơ cấp."),
    ("-(으)ㄹ까 하다", rf"(?:을까|[{_RIEUL_SYLLABLES}]까)\s*(?:하다|합니다|해요|해(?=[.!?,~\s]|$)|했[가-힣]*|하는|한다)", "Diễn đạt dự định bằng -(으)려고 해요 hoặc -(으)ㄹ 거예요."),
    ("-(으)ㄴ/는다고 할 수 있다", r"(?:는|ㄴ|다|라)고\s*할\s*수\s*(?:있|없)[가-힣]*", "Nêu nhận xét trực tiếp bằng câu Sơ cấp -아요/어요 hoặc -습니다."),
)


def _occurrence(text, quote, start):
    return sum(1 for match in re.finditer(re.escape(quote), text) if match.start() <= start)


def known_level_concerns(text):
    result = []
    for label, pattern, alternative in GRAMMAR_RULES:
        for match in re.finditer(pattern, text):
            quote = match.group()
            result.append(LevelConcern(quote=quote, occurrence=_occurrence(text, quote, match.start()),
                kind="Ngữ pháp", label=label, scope="Ngoài phạm vi Sơ cấp/TOPIK I",
                reason=f"Mẫu {label} nằm ngoài phạm vi ngữ pháp Sơ cấp mà ứng dụng đang hỗ trợ.",
                simpler_alternative=alternative, source="Quy tắc phạm vi ngữ pháp của ứng dụng"))
    for lemma, grade, alternative in VOCAB_RULES:
        for match in re.finditer(r"(?<![가-힣])" + re.escape(lemma) + r"[가-힣]*", text):
            quote = match.group()
            result.append(LevelConcern(quote=quote, occurrence=_occurrence(text, quote, match.start()),
                kind="Từ vựng", label=lemma, scope="Ngoài phạm vi Sơ cấp/TOPIK I",
                reason=f"Gốc từ {lemma} được xếp {grade} trong tài liệu đối chiếu; cần xét nghĩa và cách dùng trong bài.",
                simpler_alternative=alternative, source=VOCAB_SOURCE))
    return result


def _overlaps(first: tuple[int, int], second: tuple[int, int]) -> bool:
    return first[0] < second[1] and second[0] < first[1]


def review_levels(text, proposed):
    known = known_level_concerns(text)
    known_spans = [evidence_span(text, entry.quote, entry.occurrence) for entry in known]
    updated_known: set[int] = set()
    extra_proposed, extra_spans = [], []
    for item in proposed:
        span = evidence_span(text, item.quote, item.occurrence)
        if span is None or not item.reason.strip() or not item.label.strip() or not item.simpler_alternative.strip():
            continue
        overlapping = [
            index for index, other in enumerate(known_spans)
            if other is not None and _overlaps(span, other)
        ]
        if overlapping:
            target = next(
                (index for index in overlapping if known[index].kind == item.kind),
                overlapping[0],
            )
            if target not in updated_known:
                known[target] = known[target].model_copy(update={"simpler_alternative": item.simpler_alternative})
                updated_known.add(target)
            continue
        if any(_overlaps(span, other) for other in extra_spans):
            continue
        extra_proposed.append(item.model_copy(update={"source": "Ước lượng của gia sư AI; cần đối chiếu giáo trình"}))
        extra_spans.append(span)
    return sorted(known + extra_proposed, key=lambda item: evidence_span(text, item.quote, item.occurrence))
