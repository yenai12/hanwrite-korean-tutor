"""Lộ trình viết mở: học sinh sở hữu mạch ý và quyết định khi ghép/chấm bài."""

import re
import unicodedata
from copy import deepcopy
from dataclasses import MISSING, dataclass, field, fields
from enum import IntEnum
from uuid import uuid4

from pydantic import ValidationError

from assessment import calculate_scores, evidence_span, resolve_evidence_span
from authorship import review_authorship
from level_review import review_levels
from models import (AuthorshipConcern, LevelConcern, OutlineItem, StrengthHighlight, TutorReference,
                    TutorResponse, VocabItem, WordRelation, WritingError, WritingReview, _plain_model_data)
from rendering import contains_hangul
from topics import TOPIC_BY_ID


class Stage(IntEnum):
    IDEAS = 1
    SENTENCES = 2
    ASSEMBLY = 3
    SUMMARY = 4


WRITING_TYPES = ("Đoạn văn", "Bài văn nhiều đoạn")
STAGE_NAMES = ("Khám phá ý tưởng", "Phát triển bài viết", "Sắp xếp & Hoàn thiện", "Tổng kết & Xuất phiếu")
ASSEMBLY_GUIDANCE = (
    "Mình cùng sắp xếp bài theo **mạch ý của bạn** nhé. Đọc bản nháp, chọn ý mở đầu, "
    "triển khai các ý liên quan rồi khép lại bằng điều bạn muốn nhấn mạnh. "
    "Có thể dùng 그리고, 그래서, 그런데, 하지만 khi phù hợp; không cần chèn từ nối gượng ép.\n\n"
    "Bạn có thể gửi cả bản đã ghép để mình góp ý, hoặc tiếp tục bổ sung ý. "
    "Khi muốn nhận điểm và tổng kết, gõ **chấm bài**; mình sẽ xem bản viết hiện tại. "
    "Nếu có bản mới, gửi **Chấm bài:** kèm toàn bộ bài ở bên dưới."
)
DEVELOP_QUESTION = "Bạn muốn bổ sung ý nào hoặc chỉnh sửa phần nào để bài thể hiện đúng điều mình muốn nói?"


def default_assignment(topic_id, writing_type):
    topic = TOPIC_BY_ID[topic_id]
    goals = "; ".join(topic.learning_goals) if topic.unit_number is not None else topic.description
    return f"Viết {writing_type.lower()} về {topic.unit_name or topic.name}. {goals}"


def _normalize(text: str) -> str:
    text = text.casefold().replace("đ", "d")
    return " ".join("".join(char for char in unicodedata.normalize("NFD", text)
                            if unicodedata.category(char) != "Mn").split()).strip(" /:.,!?：")


_REQUESTS = {
    "compose": {"ghep", "ghep bai", "ghep doan", "ghep doan van", "hoan thien bai", "sap xep bai",
                "em muon ghep bai", "minh muon ghep bai", "em muon ghep doan", "ghep bai giup em"},
    "finalize": {"cham", "cham bai", "cham bai giup em", "cham bai giup minh", "tong ket", "tong ket bai",
                 "em da viet xong", "minh da viet xong", "bai da xong", "danh gia bai viet"},
    "develop": {"viet tiep", "em muon viet tiep", "minh muon viet tiep", "bo sung y", "phat trien them"},
}
_REVISION_LABELS = {"ban moi", "bai moi", "sua toan bai", "viet lai", "bai viet cua em", "doan van cua em"}


def split_submission(text: str) -> tuple[str, str]:
    """Tách lời điều khiển khỏi bài viết, không đưa lời điều khiển vào diff/điểm."""
    stripped = text.strip()
    header, separator, body = stripped.partition("\n")
    colon = re.search(r"[:：]", header)
    if colon:
        label = header[:colon.start()]
        same_line = header[colon.end():]
        rest = same_line + ("\n" + body if separator else "")
    else:
        label, rest = header, body if separator else ""
    normalized = _normalize(label)
    for intent, phrases in _REQUESTS.items():
        if normalized in phrases:
            return intent, rest.strip()
    if normalized in _REVISION_LABELS:
        return "revise", rest.strip()
    return "", stripped


def is_final_request(text: str) -> bool:
    return split_submission(text)[0] == "finalize"


def submission_text(session: "LearningSession", text: str) -> str:
    intent, body = split_submission(text)
    if intent == "finalize" and not contains_hangul(body) and contains_hangul(session.student_draft):
        return session.student_draft
    return body


def assembly_guidance(session: "LearningSession") -> str:
    topic = TOPIC_BY_ID[session.topic_id]
    guidance = ASSEMBLY_GUIDANCE
    if session.writing_type == WRITING_TYPES[1]:
        guidance += "\n\nVới bài văn nhiều đoạn, mỗi đoạn nên triển khai một ý chính; bạn tự chọn thứ tự và cách chia đoạn phù hợp."
    if session.outline:
        guidance += "\n\n**Những ý bạn đã chia sẻ**\n" + "\n".join(
            f"{index}. **{item.heading}**: {item.idea}" for index, item in enumerate(session.outline, 1)
        )
        guidance += "\n\nBạn có thể giữ thứ tự này hoặc nói cho mình cách sắp xếp bạn muốn."
    if topic.unit_number is not None:
        guidance += (f"\n\nTrong tiểu bài **{topic.lesson_title}**, vẫn có thể giữ câu hỏi, "
                     "lời đề nghị hoặc lời hướng dẫn nếu đúng tình huống; không cần đổi tất cả thành câu kể.")
    return guidance


@dataclass
class ChatMessage:
    role: str
    content: str
    diff_html: str = ""
    errors: list[WritingError] = field(default_factory=list)
    authorship_concerns: list[AuthorshipConcern] = field(default_factory=list)
    writing_review: WritingReview | None = None


@dataclass
class SentenceRecord:
    """Một phần viết có thể chứa nhiều câu và nhiều đoạn."""
    original: str
    corrected: str
    errors: list[WritingError]
    level_concerns: list[LevelConcern] = field(default_factory=list)
    authorship_concerns: list[AuthorshipConcern] = field(default_factory=list)
    positive_highlights: list[StrengthHighlight] = field(default_factory=list)
    matched_grammars: set[str] = field(default_factory=set)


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
    writing_type: str = WRITING_TYPES[0]
    current_question: str = ""
    outline: list[OutlineItem] = field(default_factory=list)
    ready_to_compose: bool = False
    readiness_reason: str = ""
    assignment_prompt: str = ""
    ai_references: list[TutorReference] = field(default_factory=list)
    last_review: WritingReview | None = None

    @classmethod
    def new(cls, topic_id: str, level: str, writing_type: str = WRITING_TYPES[0], assignment_prompt: str = ""):
        session = cls(topic_id, level, writing_type=writing_type)
        session.assignment_prompt = assignment_prompt.strip() or default_assignment(topic_id, writing_type)
        topic = TOPIC_BY_ID[topic_id]
        if topic.unit_number is not None:
            goals = "\n".join(f"- {goal}" for goal in topic.learning_goals)
            greeting = (f"안녕하세요! Hôm nay mình cùng học **Bài {topic.unit_number} · {topic.unit_name} "
                        f"({topic.korean})**, tiểu bài {topic.lesson_number}:\n\n"
                        f"**{topic.lesson_title}**\n\n**Mục tiêu buổi học**\n{goals}\n\n")
        else:
            greeting = ("안녕하세요! Mình là gia sư viết tiếng Hàn của bạn. Hôm nay mình cùng viết về "
                        f"**{topic.name.lower()}** nhé.\n\n")
        greeting += (f"Mình sẽ cùng bạn xây dựng **{writing_type.lower()}** theo những điều bạn muốn nói. "
                     "Bạn có thể chia sẻ ý tưởng bằng tiếng Việt, gửi từng ý, nhiều câu hoặc cả phần nháp. "
                     "Mình sẽ hỏi tiếp dựa trên ý của bạn, góp ý cách diễn đạt và giúp nối thành bài mạch lạc.\n\n"
                     "Khi muốn sắp xếp bài, gõ **ghép bài**; khi đã hài lòng, gõ **chấm bài**. "
                     "Bạn vẫn có thể viết tiếp hoặc chỉnh sửa sau đó. "
                     "Hãy bắt đầu từ ý bạn thích; câu hỏi dưới đây chỉ là gợi ý.\n\n")
        session.current_question = topic.questions[0].markdown()
        session.messages.append(ChatMessage("assistant", greeting + session.current_question))
        return session

    @property
    def assignment_questions(self):
        return [line.strip() for line in self.assignment_prompt.splitlines() if line.strip()]

    @property
    def draft(self) -> str:
        return " ".join(part.corrected for part in self.sentences)

    @property
    def student_draft(self) -> str:
        return " ".join(part.original for part in self.sentences)

    @property
    def paragraph(self) -> str:
        return self.final_response.corrected_sentence if self.final_response and self.final_response.accepted else self.draft

    @property
    def errors(self) -> list[WritingError]:
        result, seen = [], set()
        candidates = [error for message in self.messages for error in message.errors]
        candidates += [error for part in self.sentences for error in part.errors]
        if self.final_response:
            candidates += self.final_response.errors
        for error in candidates:
            identity = (error.category, error.original, error.correction, error.explanation)
            if identity not in seen:
                result.append(error)
                seen.add(identity)
        return result


def _fill_dataclass_defaults(instance, cls) -> None:
    for item in fields(cls):
        if item.name not in vars(instance):
            if item.default_factory is not MISSING:
                setattr(instance, item.name, item.default_factory())
            elif item.default is not MISSING:
                setattr(instance, item.name, deepcopy(item.default))


def _normalize_model_list(items, cls):
    return [item if isinstance(item, cls) else cls.model_validate(_plain_model_data(item)) for item in items]


def upgrade_session(session: LearningSession) -> LearningSession:
    """Giữ bản nháp phiên cũ khi cập nhật mã, bổ sung trường mới chưa có."""
    _fill_dataclass_defaults(session, LearningSession)
    for part in session.sentences:
        _fill_dataclass_defaults(part, SentenceRecord)
        part.errors = _normalize_model_list(part.errors, WritingError)
        part.level_concerns = _normalize_model_list(part.level_concerns, LevelConcern)
        part.authorship_concerns = _normalize_model_list(part.authorship_concerns, AuthorshipConcern)
        part.positive_highlights = _normalize_model_list(part.positive_highlights, StrengthHighlight)
    if session.matched_grammars and session.sentences and not any(part.matched_grammars for part in session.sentences):
        grammars = TOPIC_BY_ID[session.topic_id].grammars(session.level)
        for part in session.sentences:
            for grammar in grammars:
                if (grammar.label in session.matched_grammars and re.search(grammar.pattern, part.original)
                        and re.search(grammar.pattern, part.corrected)):
                    part.matched_grammars.add(grammar.label)
    for message in session.messages:
        _fill_dataclass_defaults(message, ChatMessage)
        message.errors = _normalize_model_list(message.errors, WritingError)
        message.authorship_concerns = _normalize_model_list(message.authorship_concerns, AuthorshipConcern)
        if message.writing_review is not None:
            message.writing_review = WritingReview.model_validate(message.writing_review)
    session.outline = _normalize_model_list(session.outline, OutlineItem)
    session.vocabulary = _normalize_model_list(session.vocabulary, VocabItem)
    session.relations = _normalize_model_list(session.relations, WordRelation)
    session.ai_references = _normalize_model_list(session.ai_references, TutorReference)
    if session.last_review is not None:
        session.last_review = WritingReview.model_validate(session.last_review)
    if session.final_response is not None:
        try:
            session.final_response = TutorResponse.model_validate(session.final_response)
        except ValidationError:
            session.final_response, session.final_original = None, ""
            if session.stage == Stage.SUMMARY:
                session.stage = Stage.ASSEMBLY
    if not session.current_question:
        session.current_question = DEVELOP_QUESTION if session.sentences else TOPIC_BY_ID[session.topic_id].questions[0].markdown()
    if not session.assignment_prompt:
        session.assignment_prompt = default_assignment(session.topic_id, session.writing_type)
    # Phiên cũ dùng thang /100: giữ bài, yêu cầu chấm lại theo rubric mới.
    if session.final_response and getattr(session.final_response, "task_relevance", None) is None:
        session.final_response, session.final_original = None, ""
        if session.stage == Stage.SUMMARY:
            session.stage = Stage.ASSEMBLY
    # Cập nhật bài đã chấm mức cao nhất theo trần nội dung mới: 1,5 -> 2.
    if session.final_response and session.final_response.assessment and session.final_response.assessment.content:
        content = session.final_response.assessment.content
        if content.band == "Rất phong phú" and content.score == 1.5:
            response = session.final_response.model_copy(deep=True)
            response.assessment.content.score = 2.0
            try:
                response.scores = calculate_scores(session.final_original, response, session.assignment_questions)
                session.final_response = response
            except ValueError:
                session.final_response, session.final_original = None, ""
                if session.stage == Stage.SUMMARY:
                    session.stage = Stage.ASSEMBLY
    if session.last_review is None and session.final_response and session.final_original:
        response = session.final_response
        levels = review_levels(session.final_original, getattr(response, "level_concerns", [])) if response.accepted else []
        concerns = review_authorship(session.final_original, getattr(response, "authorship_concerns", []), session.ai_references,
                                     [item.content for item in session.messages if item.role == "user"])
        session.last_review = WritingReview(
            original=session.final_original,
            errors=response.errors,
            level_concerns=levels,
            authorship_concerns=concerns,
            positive_highlights=getattr(response, "positive_highlights", []),
            language_reviewed=response.accepted,
        )
    return session


class ResponseContractError(ValueError):
    pass


def submission_hint(session: LearningSession, text: str) -> str | None:
    if is_final_request(text) and not contains_hangul(submission_text(session, text)):
        return "Bạn hãy gửi phần viết tiếng Hàn của mình trước nhé. Mình sẽ giúp phát triển ý rồi cùng hoàn thiện bài."
    return None


def apply_control_request(session: LearningSession, text: str) -> LearningSession | None:
    """Điều hướng do học sinh chủ động, không gọi AI cho yêu cầu thuần túy."""
    intent, body = split_submission(text)
    hint = submission_hint(session, text)
    if hint:
        content = hint
    elif body or intent not in {"compose", "develop", "revise"}:
        return None
    elif intent == "compose":
        content = assembly_guidance(session) if session.sentences else "Mình cần một phần nháp tiếng Hàn của bạn trước. Bạn muốn bắt đầu bằng ý nào?"
    elif intent == "revise":
        content = "Bạn hãy gửi lại toàn bộ đoạn hoặc bài tiếng Hàn đã chỉnh sửa ngay sau nhãn **Bản mới:** hoặc **Sửa toàn bài:** nhé."
    else:
        content = "Mình tiếp tục phát triển bài theo ý của bạn nhé. " + DEVELOP_QUESTION
    updated = deepcopy(session)
    if intent == "compose" and session.sentences:
        updated.stage = Stage.ASSEMBLY
    elif intent == "develop":
        updated.stage = Stage.SENTENCES if session.sentences else Stage.IDEAS
        updated.current_question = DEVELOP_QUESTION
    updated.messages.extend([ChatMessage("user", text), ChatMessage("assistant", content)])
    return updated


def validate_response(session: LearningSession, text: str, response: TutorResponse) -> None:
    if not response.reply_markdown.strip():
        raise ResponseContractError("Phản hồi hội thoại bị rỗng.")
    if not is_final_request(text) and (response.scores or response.reference_paragraph.strip() or response.assessment is not None):
        raise ResponseContractError("Chưa có yêu cầu chấm bài từ học sinh.")
    if response.accepted and response.task_relevance is None:
        raise ResponseContractError("Thiếu bước kiểm tra phù hợp đề bài.")
    if response.task_relevance is not None and not response.task_relevance.on_topic:
        if response.accepted or response.corrected_sentence.strip() or response.errors:
            raise ResponseContractError("Bài sai đề phải dừng chấm và sửa bài.")
    if is_final_request(text):
        try:
            calculate_scores(submission_text(session, text), response, session.assignment_questions)
        except ValueError as error:
            raise ResponseContractError(str(error)) from None
    if not response.accepted:
        if response.corrected_sentence.strip() or response.errors:
            raise ResponseContractError("Bài chưa được nhận không thể có bản sửa hoặc lỗi ngôn ngữ.")
        return
    source = submission_text(session, text)
    if not contains_hangul(source) or not contains_hangul(response.corrected_sentence):
        raise ResponseContractError("Bài được nhận nhưng chưa có phần viết tiếng Hàn.")
    if not response.vocab_expansion and not response.synonyms_antonyms:
        raise ResponseContractError("Thiếu kiến thức mở rộng cho bài viết.")
    intent, _ = split_submission(text)
    if response.draft_action == "replace_last" and not session.sentences and intent not in {"finalize", "compose", "revise"}:
        raise ResponseContractError("Chưa có phần viết trước để thay thế.")
    if is_final_request(text):
        if not contains_hangul(response.reference_paragraph):
            raise ResponseContractError("Thiếu bài tham khảo tiếng Hàn.")


def _merge_by(items, additions, attribute):
    positions = {getattr(item, attribute): index for index, item in enumerate(items)}
    for item in additions:
        identity = getattr(item, attribute)
        if identity in positions:
            items[positions[identity]] = item
        else:
            positions[identity] = len(items)
            items.append(item)


def _ground_errors(source: str, errors: list[WritingError]) -> list[WritingError]:
    grounded = []
    for item in errors:
        resolved = resolve_evidence_span(source, item.original, item.occurrence)
        if resolved is None:
            continue
        resolved_quote, resolved_occurrence, _ = resolved
        grounded.append(item.model_copy(update={"original": resolved_quote, "occurrence": resolved_occurrence}))
    return grounded


MAX_POSITIVE_HIGHLIGHTS = 2


def _ground_positive_highlights(
    source: str,
    highlights: list[StrengthHighlight],
    errors: list[WritingError],
    concerns: list[AuthorshipConcern],
) -> list[StrengthHighlight]:
    blocked_spans = {
        span
        for span in (
            [evidence_span(source, item.original, item.occurrence) for item in errors]
            + [evidence_span(source, item.quote, item.occurrence) for item in concerns]
        )
        if span is not None
    }
    grounded, seen_spans = [], set()
    for item in highlights:
        if len(grounded) >= MAX_POSITIVE_HIGHLIGHTS:
            break
        if not item.reason.strip():
            continue
        resolved = resolve_evidence_span(source, item.quote, item.occurrence)
        if resolved is None:
            continue
        resolved_quote, resolved_occurrence, span = resolved
        if span in blocked_spans or span in seen_spans:
            continue
        seen_spans.add(span)
        grounded.append(item.model_copy(update={"quote": resolved_quote, "occurrence": resolved_occurrence}))
    return grounded


def apply_response(session: LearningSession, text: str, response: TutorResponse) -> LearningSession:
    """Cập nhật nguyên tử; số câu không quyết định bước, AI không được tự chấm bài."""
    validate_response(session, text, response)
    response = response.model_copy(deep=True)
    updated = deepcopy(session)
    source = submission_text(session, text)
    if not response.accepted:
        response.errors = []
        response.level_concerns = []
        response.positive_highlights = []
    elif not is_final_request(text):
        response.errors = _ground_errors(source, response.errors)
    learner_messages = [item.content for item in session.messages if item.role == "user"] + [text]
    response.authorship_concerns = review_authorship(source, response.authorship_concerns, session.ai_references, learner_messages)
    response.level_concerns = review_levels(source, response.level_concerns) if response.accepted else []
    response.positive_highlights = (
        _ground_positive_highlights(source, response.positive_highlights, response.errors, response.authorship_concerns)
        if response.accepted else []
    )
    review = None
    if contains_hangul(source):
        review = WritingReview(
            original=source,
            errors=response.errors,
            level_concerns=response.level_concerns,
            authorship_concerns=response.authorship_concerns,
            positive_highlights=response.positive_highlights,
            language_reviewed=response.accepted,
        )
        updated.last_review = review
    in_user_message = bool(review and source in text)
    updated.messages.append(
        ChatMessage(
            "user",
            text,
            authorship_concerns=response.authorship_concerns if in_user_message else [],
            writing_review=review if in_user_message else None,
        )
    )
    intent, _ = split_submission(text)
    content, diff = response.reply_markdown.strip(), ""
    if response.accepted:
        corrected = response.corrected_sentence.strip()
        turn_grammars = {
            grammar.label
            for grammar in TOPIC_BY_ID[session.topic_id].grammars(session.level)
            if (
                grammar.label in response.matched_grammars
                and re.search(grammar.pattern, source)
                and re.search(grammar.pattern, corrected)
            )
        }
        record = SentenceRecord(
            source,
            corrected,
            response.errors,
            level_concerns=response.level_concerns,
            authorship_concerns=response.authorship_concerns,
            positive_highlights=response.positive_highlights,
            matched_grammars=turn_grammars,
        )
        action = "replace_all" if intent in {"finalize", "compose", "revise"} else response.draft_action
        if action == "replace_all":
            updated.sentences = [record]
        elif action == "replace_last":
            updated.sentences[-1] = record
        else:
            updated.sentences.append(record)
        updated.matched_grammars = {label for part in updated.sentences for label in part.matched_grammars}
        if is_final_request(text):
            response.scores = calculate_scores(source, response, session.assignment_questions)
            updated.final_original, updated.final_response = source, response
            updated.stage = Stage.SUMMARY
            updated.ai_references.append(TutorReference(text=response.reference_paragraph,
                                                        student_original=source, corrected=corrected))
        else:
            updated.final_original, updated.final_response = "", None
            updated.stage = Stage.ASSEMBLY if intent == "compose" or (session.stage == Stage.ASSEMBLY and action == "replace_all") else Stage.SENTENCES
        for strength in response.strengths:
            cleaned_strength = strength.strip()
            if not cleaned_strength:
                continue
            quote = source if len(source) <= 240 else source[:237] + "…"
            entry = f'“{quote}” — {cleaned_strength}'
            if entry not in updated.strengths:
                updated.strengths.append(entry)
    if is_final_request(text) and response.task_relevance is not None and not response.task_relevance.on_topic:
        updated.final_original, updated.final_response = source, response
        updated.stage = Stage.ASSEMBLY if session.sentences else Stage.IDEAS
        content = "**Không phù hợp đề bài — Dừng chấm.**\n\n" + response.task_relevance.reason
        content += "\n\nBạn hãy viết lại theo đề bài ở trên. Bản nháp trước đó được giữ nguyên."
    _merge_by(updated.vocabulary, response.vocab_expansion, "word")
    _merge_by(updated.relations, response.synonyms_antonyms, "original_word")
    learner_text = "\n".join(message.content for message in updated.messages if message.role == "user") + "\n" + updated.student_draft
    grounded = [item for item in response.outline if item.source_quote.strip() and item.source_quote.strip() in learner_text]
    if grounded or not response.outline:
        updated.outline = grounded
    updated.ready_to_compose, updated.readiness_reason = response.ready_to_compose, response.readiness_reason.strip()
    if updated.stage == Stage.SUMMARY and is_final_request(text) and response.accepted:
        content += "\n\nBạn có thể xem điểm, bài tham khảo và tải phiếu bên phải. Nếu muốn sửa hoặc viết thêm, cứ gửi ý tiếp theo nhé."
    else:
        updated.current_question = response.next_question.strip() or DEVELOP_QUESTION
        content += "\n\n" + updated.current_question
        if response.ready_to_compose and updated.stage != Stage.ASSEMBLY:
            content += "\n\nKhi muốn sắp xếp bản nháp, bạn có thể gõ **ghép bài**; nếu còn ý, mình tiếp tục viết cùng bạn."
    updated.messages.append(ChatMessage("assistant", content, diff, response.errors))
    return updated


def _remap_items(items, part_original: str, combined_text: str, base_offset: int, quote_attr: str):
    remapped = []
    for item in items:
        quote = getattr(item, quote_attr)
        local_span = evidence_span(part_original, quote, item.occurrence)
        if local_span is None:
            continue
        global_start = base_offset + local_span[0]
        occurrence = next(
            (index for index, match in enumerate(re.finditer(re.escape(quote), combined_text), 1)
             if match.start() == global_start),
            None,
        )
        if occurrence is not None:
            remapped.append(item.model_copy(update={"occurrence": occurrence}))
    return remapped


def combined_review(session: LearningSession) -> WritingReview | None:
    """Gộp đánh dấu các phần đã viết để hiển thị khớp vị trí trên toàn bộ bản nháp gốc."""
    if session.final_response and session.final_original:
        return session.last_review
    if session.last_review and not session.last_review.language_reviewed:
        return session.last_review
    if not session.sentences:
        return session.last_review
    if len(session.sentences) == 1 and session.last_review and session.last_review.original == session.sentences[0].original:
        return session.last_review
    combined_text = " ".join(part.original for part in session.sentences)
    errors, levels, concerns, highlights = [], [], [], []
    offset = 0
    for part in session.sentences:
        errors.extend(_remap_items(part.errors, part.original, combined_text, offset, "original"))
        levels.extend(_remap_items(getattr(part, "level_concerns", []), part.original, combined_text, offset, "quote"))
        concerns.extend(_remap_items(getattr(part, "authorship_concerns", []), part.original, combined_text, offset, "quote"))
        highlights.extend(_remap_items(getattr(part, "positive_highlights", []), part.original, combined_text, offset, "quote"))
        offset += len(part.original) + 1
    return WritingReview(
        original=combined_text,
        errors=errors,
        level_concerns=levels,
        authorship_concerns=concerns,
        positive_highlights=highlights,
        language_reviewed=True,
    )
