"""State machine: tiến trình do Python kiểm soát, không tin next_stage từ AI."""

import re
from copy import deepcopy
from dataclasses import dataclass, field
from enum import IntEnum
from uuid import uuid4

from models import CRITERIA, TutorResponse, VocabItem, WordRelation, WritingError
from rendering import contains_hangul, make_diff, sentence_count
from topics import TOPIC_BY_ID


class Stage(IntEnum):
    IDEAS = 1
    SENTENCES = 2
    ASSEMBLY = 3
    SUMMARY = 4


STAGE_NAMES = ("Gợi ý ý tưởng", "Viết & Sửa từng câu", "Ghép đoạn văn", "Tổng kết & Xuất phiếu")
ASSEMBLY_GUIDANCE = (
    "Bạn đã viết đủ **4 câu** rồi! Bây giờ, hãy dùng bản nháp bên phải để ghép thành "
    "một đoạn văn, rồi **gõ hoặc dán lại toàn bộ đoạn vào ô chat**.\n\n"
    "Chọn ít nhất một từ nối phù hợp: **그리고** (và), **그래서** (vì vậy), "
    "**그런데** (nhưng/mà), **하지만** (tuy nhiên). Không cần dùng tất cả. "
    "Giữ đủ bốn ý và dùng dấu câu phù hợp kết thúc từng câu."
)
CONNECTOR = re.compile(r"(?<![가-힣])(?:그리고|그래서|그런데|하지만)(?![가-힣])")


def assembly_guidance(session: "LearningSession") -> str:
    """Giữ đúng chức năng giao tiếp của các tiểu bài có hỏi/đề nghị/mệnh lệnh."""
    topic = TOPIC_BY_ID[session.topic_id]
    if getattr(topic, "unit_number", None) is None:
        return ASSEMBLY_GUIDANCE
    return ASSEMBLY_GUIDANCE + (
        "\n\nVới tiểu bài **" + topic.lesson_title + "**, hãy đặt bốn câu trong cùng "
        "một ngữ cảnh. Nếu đang luyện câu hỏi, lời đề nghị hoặc lời hướng dẫn, bạn có thể "
        "giữ nguyên các kiểu câu đó trong một đoạn trao đổi/thông báo ngắn; "
        "không cần đổi tất cả sang câu kể. Câu hỏi dùng dấu **?**, câu kể hoặc lời hướng dẫn "
        "dùng dấu **.** hoặc **!**."
    )


@dataclass
class ChatMessage:
    role: str
    content: str
    diff_html: str = ""
    errors: list[WritingError] = field(default_factory=list)


@dataclass
class SentenceRecord:
    original: str
    corrected: str
    errors: list[WritingError]


@dataclass
class LearningSession:
    topic_id: str
    level: str
    id: str = field(default_factory=lambda: uuid4().hex)
    stage: Stage = Stage.IDEAS
    messages: list[ChatMessage] = field(default_factory=list)
    sentences: list[SentenceRecord] = field(default_factory=list)
    matched_grammars: set[str] = field(default_factory=set)
    strengths: list[str] = field(default_factory=list)
    vocabulary: list[VocabItem] = field(default_factory=list)
    relations: list[WordRelation] = field(default_factory=list)
    final_original: str = ""
    final_response: TutorResponse | None = None

    @classmethod
    def new(cls, topic_id: str, level: str):
        session = cls(topic_id, level)
        topic = TOPIC_BY_ID[topic_id]
        if getattr(topic, "unit_number", None) is not None:
            goals = "\n".join(f"- {goal}" for goal in topic.learning_goals)
            greeting = (
                f"안녕하세요! Hôm nay mình cùng học **Bài {topic.unit_number} · {topic.unit_name} "
                f"({topic.korean})**, tiểu bài {topic.lesson_number}:\n\n"
                f"**{topic.lesson_title}**\n\n"
                f"**Mục tiêu buổi học**\n{goals}\n\n"
                "Bạn viết một câu mỗi lượt, mình góp ý rồi cùng ghép bốn câu thành một đoạn "
                "phù hợp với tình huống của tiểu bài. Bạn có thể hỏi bằng tiếng Việt nếu cần gợi ý.\n\n"
            )
        else:
            greeting = (
                "안녕하세요! Mình là gia sư viết tiếng Hàn của bạn. Hôm nay mình cùng viết về "
                f"**{topic.name.lower()}** nhé.\n\n"
                "Mình sẽ đi từng câu với bạn: bạn viết, mình góp ý, rồi mình cùng ghép thành một đoạn. "
                "Bạn có thể hỏi bằng tiếng Việt nếu chưa biết bắt đầu thế nào.\n\n"
            )
        session.messages.append(ChatMessage("assistant", greeting + topic.questions[0].markdown()))
        return session

    @property
    def draft(self) -> str:
        return " ".join(sentence.corrected for sentence in self.sentences)

    @property
    def paragraph(self) -> str:
        return self.final_response.corrected_sentence if self.final_response else self.draft

    @property
    def errors(self) -> list[WritingError]:
        result, seen = [], set()
        candidates = [error for sentence in self.sentences for error in sentence.errors]
        if self.final_response:
            candidates += self.final_response.errors
        for error in candidates:
            identity = (error.category, error.original, error.correction, error.explanation)
            if identity not in seen:
                result.append(error)
                seen.add(identity)
        return result


class ResponseContractError(ValueError):
    pass


def submission_hint(session: LearningSession, text: str) -> str | None:
    if session.stage == Stage.SUMMARY:
        return "Phiên học đã hoàn tất. Bạn có thể tải phiếu tổng kết hoặc bắt đầu phiên mới."
    if session.stage in {Stage.IDEAS, Stage.SENTENCES} and sentence_count(text) > 1:
        return "Mình cùng sửa **một câu mỗi lượt** nhé. Hãy gửi một câu tiếng Hàn trước."
    if session.stage == Stage.ASSEMBLY and contains_hangul(text):
        if sentence_count(text) < 4:
            return ("Hãy gửi lại **toàn bộ đoạn văn có đủ 4 câu**, có dấu kết thúc câu (. ? !) "
                    "hoặc xuống dòng giữa các câu. " + assembly_guidance(session))
        if not CONNECTOR.search(text):
            return "Đoạn văn cần ít nhất một từ nối **그리고, 그래서, 그런데 hoặc 하지만**. Chọn từ phù hợp với ý của bạn rồi gửi lại nhé."
    return None


def validate_response(session: LearningSession, text: str, response: TutorResponse) -> None:
    if not response.reply_markdown.strip():
        raise ResponseContractError("Phản hồi hội thoại bị rỗng.")
    if not response.accepted:
        return
    if session.stage == Stage.SUMMARY:
        raise ResponseContractError("Phiên học đã hoàn tất.")
    if not contains_hangul(text) or not contains_hangul(response.corrected_sentence):
        raise ResponseContractError("Bài được nhận nhưng không có câu tiếng Hàn hợp lệ.")
    if not response.strengths:
        raise ResponseContractError("Thiếu nhận xét ưu điểm của bài viết.")
    if not response.vocab_expansion and not response.synonyms_antonyms:
        raise ResponseContractError("Thiếu kiến thức mở rộng cho bài viết.")
    if session.stage in {Stage.IDEAS, Stage.SENTENCES}:
        if sentence_count(text) != 1 or sentence_count(response.corrected_sentence) != 1:
            raise ResponseContractError("Lượt luyện câu phải có đúng một câu.")
    if session.stage == Stage.ASSEMBLY:
        if submission_hint(session, text):
            raise ResponseContractError("Đoạn văn chưa đáp ứng bước ghép đoạn.")
        if {score.criterion for score in response.scores} != set(CRITERIA) or len(response.scores) != 4:
            raise ResponseContractError("Chưa đủ bốn tiêu chí chấm điểm.")
        if not contains_hangul(response.reference_paragraph):
            raise ResponseContractError("Thiếu đoạn tham khảo tiếng Hàn.")


def _merge_by(items, additions, attribute):
    positions = {getattr(item, attribute): i for i, item in enumerate(items)}
    for item in additions:
        identity = getattr(item, attribute)
        if identity in positions:
            items[positions[identity]] = item
        else:
            positions[identity] = len(items)
            items.append(item)


def apply_response(session: LearningSession, text: str, response: TutorResponse) -> LearningSession:
    """Trả session mới sau khi kiểm tra xong; lỗi không gây cập nhật nửa chừng."""
    validate_response(session, text, response)
    updated = deepcopy(session)
    updated.messages.append(ChatMessage("user", text))
    content = response.reply_markdown.strip()
    diff = ""
    if response.accepted:
        # Sinh lại diff từ hai chuỗi thật, tránh HTML/diff bịa của mô hình.
        diff = make_diff(text, response.corrected_sentence.strip())
        if session.stage in {Stage.IDEAS, Stage.SENTENCES}:
            updated.sentences.append(SentenceRecord(text, response.corrected_sentence.strip(), response.errors))
            updated.stage = Stage.ASSEMBLY if len(updated.sentences) == 4 else Stage.SENTENCES
        elif session.stage == Stage.ASSEMBLY:
            updated.final_original = text
            updated.final_response = response
            updated.stage = Stage.SUMMARY

        for grammar in TOPIC_BY_ID[session.topic_id].grammars(session.level):
            if (grammar.label in response.matched_grammars
                    and re.search(grammar.pattern, text)
                    and re.search(grammar.pattern, response.corrected_sentence)):
                updated.matched_grammars.add(grammar.label)
        for strength in response.strengths:
            entry = f'“{text}” — {strength}'
            if entry not in updated.strengths:
                updated.strengths.append(entry)

    _merge_by(updated.vocabulary, response.vocab_expansion, "word")
    _merge_by(updated.relations, response.synonyms_antonyms, "original_word")

    if updated.stage in {Stage.IDEAS, Stage.SENTENCES}:
        content += "\n\n" + TOPIC_BY_ID[session.topic_id].questions[len(updated.sentences)].markdown()
    elif updated.stage == Stage.ASSEMBLY:
        content += "\n\n" + assembly_guidance(updated)
    elif updated.stage == Stage.SUMMARY:
        content += "\n\nBạn đã hoàn thành bài viết! Xem điểm và bản tham khảo trong **Bản nháp & Checklist**, " \
                   "rồi tải phiếu để ôn lại nhé. 수고했어요!"
    updated.messages.append(ChatMessage("assistant", content, diff, response.errors))
    return updated
