"""Chạy: streamlit run app.py"""

from html import escape
import logging
from pathlib import Path

import streamlit as st
from pydantic import ValidationError

from exporter import export_session
from assessment import deduction_rows, format_score, total_score
from models import CRITERION_MAXIMA
from gemini_service import TutorServiceError, get_tutor_response
from rendering import character_counts, highlight_review, sentence_count
from settings import DEFAULT_GEMINI_THINKING_LEVEL, ServerSettings, load_server_settings
from topics import LEVELS, TOPIC_BY_ID, TOPIC_GROUPS
from workflow import (LearningSession, ResponseContractError, STAGE_NAMES, WRITING_TYPES, Stage, apply_control_request,
                      apply_response, combined_review, default_assignment, upgrade_session)

BASE_DIR = Path(__file__).resolve().parent
LOGGER = logging.getLogger(__name__)


def sidebar():
    with st.sidebar:
        st.markdown('<div class="brand"><div class="brand-mark">한</div><div><div class="brand-name">hanwrite</div>'
                    '<div class="brand-sub">Từng câu nhỏ, tiến bộ lớn</div></div></div>', unsafe_allow_html=True)
        st.caption("GIA SƯ LUYỆN VIẾT TIẾNG HÀN")
        st.divider()
        st.markdown("### Buổi học của bạn")
        level = st.selectbox("Trình độ", LEVELS, key="selected_level")
        groups = {group.id: group for group in TOPIC_GROUPS}
        # Giữ lựa chọn của phiên cũ khi cập nhật ứng dụng sang danh sách có nhóm.
        if "selected_topic_group" not in st.session_state:
            previous_topic = st.session_state.get("selected_topic_id")
            st.session_state.selected_topic_group = next(
                (group.id for group in TOPIC_GROUPS if previous_topic in group.topic_ids),
                TOPIC_GROUPS[0].id,
            )
        group_id = st.selectbox("Chủ đề bài viết", list(groups), key="selected_topic_group",
                                format_func=lambda value: groups[value].name)
        group = groups[group_id]
        if len(group.topic_ids) > 1:
            if st.session_state.get("selected_curriculum_lesson") not in group.topic_ids:
                st.session_state.selected_curriculum_lesson = group.topic_ids[0]
            topic_id = st.selectbox(
                "Tiểu bài", group.topic_ids, key="selected_curriculum_lesson",
                format_func=lambda value: f"{TOPIC_BY_ID[value].lesson_number}. {TOPIC_BY_ID[value].lesson_title}",
            )
        else:
            topic_id = group.topic_ids[0]
        writing_type = st.selectbox("Dạng bài", WRITING_TYPES, key="selected_writing_type")
        topic = TOPIC_BY_ID[topic_id]
        st.caption(topic.description)
        with st.expander("Câu hỏi / Đề bài", expanded=False):
            assignment = st.text_area("Đề bài để đối chiếu khi chấm", value=default_assignment(topic_id, writing_type),
                                      key=f"assignment_{topic_id}_{writing_type}", max_chars=3000,
                                      help="Mỗi câu hỏi của đề viết trên một dòng. Đổi đề mở phiên học mới.")
        assignment = assignment.strip() or default_assignment(topic_id, writing_type)
        if topic.unit_number is not None:
            st.markdown("#### Mục tiêu tiểu bài")
            for goal in topic.learning_goals:
                st.markdown(f"- {goal}")
            with st.expander("Nội dung giáo trình"):
                st.markdown(f"**{topic.unit_number}과 · {topic.korean}**")
                st.write(f"{topic.lesson_number}. {topic.lesson_title}")
                for goal in topic.learning_goals_ko:
                    st.write(goal)
        st.markdown("#### Ngữ pháp mục tiêu")
        for grammar in topic.grammars(level):
            st.markdown(f"**{grammar.label}** · {grammar.meaning}")
            st.caption(grammar.example)
        st.markdown("#### Từ vựng khởi động")
        for word in topic.vocabulary:
            st.markdown(f"**{word.word}** · {word.meaning}")
        st.divider()
        with st.expander("Rubric chấm bài · 5 điểm"):
            st.write("1. Phù hợp câu hỏi/đề bài: có → chấm tiếp; không → dừng chấm.")
            st.write("2. Nội dung /2: rất phong phú 2 (ít nhất 3 ý phù hợp cho mỗi câu hỏi); phong phú 0,8–1,2; không phong phú lắm 0,3–0,7; không phong phú 0–0,2.")
            st.write("3. Liên kết /1: mạch lạc và ít nhất 90% liên từ dùng tự nhiên, đúng logic → 1; trung bình → 0,5; không có liên từ → 0.")
            st.write("4. Độ chính xác /2: trừ 0,1 cho mỗi vị trí lỗi từ vựng/chính tả/giãn chữ; trừ 0,2 cho mỗi lỗi ngữ pháp hoặc sai ngữ cảnh; điểm thấp nhất 0.")
        reset = st.button("Bắt đầu lại phiên học mới", width="stretch")
        st.caption("Đổi chủ đề, tiểu bài, trình độ, dạng bài hoặc đề bài sẽ mở phiên mới. Hãy tải phiếu trước nếu muốn giữ bài.")
        with st.expander("Cách học cùng hanwrite"):
            st.write("Chọn chủ đề, tiểu bài và dạng bài. Chia sẻ ý tưởng hoặc viết một/nhiều câu theo điều bạn muốn nói. Gia sư sẽ hỏi tiếp, giúp phát triển ý và giữ dàn ý của bạn.")
            st.write("Gõ **ghép bài** khi muốn sắp xếp bản nháp, **viết tiếp** để phát triển thêm, **chấm bài** khi muốn nhận đánh giá. Bạn tự quyết định độ dài và lúc hoàn thiện.")
            st.write("Gửi **Bản mới:** kèm toàn bộ bài để thay bản nháp, hoặc **Chấm bài:** kèm bài mới để đánh giá bản đó. Bạn có thể sửa tiếp sau khi chấm.")
            st.caption("Đây là hoạt động luyện viết dành cho người học TOPIK I; không phải phần thi viết chính thức của TOPIK I.")
    return topic, level, writing_type, assignment, reset


def render_header(session):
    st.markdown('<div class="hero"><div><div class="eyebrow">Không gian luyện viết · TOPIK I</div>'
                '<h1>Luyện viết tiếng Hàn</h1><p>Từ ý tưởng của bạn đến bài viết trọn vẹn.</p></div>'
                '<div class="hero-korean">한 문장씩,<br>한 걸음씩.<br><small>Từng câu viết, từng bước tiến.</small></div></div>', unsafe_allow_html=True)
    items = []
    for number, name in enumerate(STAGE_NAMES, 1):
        state = "active" if number == session.stage else "done" if number < session.stage else ""
        icon = "✓" if number < session.stage else str(number)
        items.append(f'<div class="path-step {state}"><span class="step-number">{icon}</span><span>{name}</span></div>')
    st.markdown('<div class="lesson-path" aria-label="Tiến trình phiên học">' + "".join(items) + '</div>', unsafe_allow_html=True)
    progress = (int(session.stage) - 1) / 3
    st.progress(progress, text=f"Bước {int(session.stage)}/4 · {STAGE_NAMES[session.stage - 1]}")
    st.markdown("**Đề bài:**")
    st.text(session.assignment_prompt)
    topic = TOPIC_BY_ID[session.topic_id]
    if topic.unit_number is not None:
        goals = "".join(f"<li>{escape(goal)}</li>" for goal in topic.learning_goals)
        st.markdown(
            '<section class="curriculum-focus" aria-label="Tiểu bài đang học">'
            f'<div class="curriculum-meta">Bài {topic.unit_number} · {escape(topic.unit_name)} '
            f'· {escape(topic.korean)} · Tiểu bài {topic.lesson_number}</div>'
            f'<div class="curriculum-title">{escape(topic.lesson_title)}</div>'
            f'<ul>{goals}</ul></section>', unsafe_allow_html=True,
        )


def render_message(message):
    with st.chat_message(message.role, avatar="🌿" if message.role == "assistant" else "✍️"):
        concerns = getattr(message, "authorship_concerns", [])
        review = getattr(message, "writing_review", None)
        if message.role == "user" and review is not None:
            prefix, sep, tail = message.content.partition(review.original)
            if sep:
                highlighted = highlight_review(
                    review.original,
                    concerns or review.authorship_concerns,
                    review.errors,
                    review.level_concerns,
                    getattr(review, "positive_highlights", []),
                )
                rendered = f"{escape(prefix)}{highlighted}{escape(tail)}"
            else:
                rendered = escape(message.content)
            st.markdown(f'<div class="chat-review-text">{rendered}</div>', unsafe_allow_html=True)
        else:
            st.markdown(message.content)
        for error in message.errors:
            caption = f"{error.category} · {error.original} → {error.correction}: {error.explanation}"
            st.caption(caption.replace("~", "\\~"))


def render_chat(session, settings: ServerSettings):
    topic = TOPIC_BY_ID[session.topic_id]
    st.markdown('<div class="workspace-heading"><div><h2>Trò chuyện cùng gia sư</h2>'
                f'<p>{escape(topic.name)} · {escape(session.level)} · {escape(session.writing_type)}</p></div><span class="pill">Theo mạch ý của bạn</span></div>', unsafe_allow_html=True)
    with st.container(key="chat_shell"):
        with st.container(height=520, border=False, key="chat_history"):
            for message in session.messages:
                render_message(message)
        placeholder = ("Gửi bản đã ghép, viết thêm ý hoặc gõ chấm bài…" if session.stage == Stage.ASSEMBLY else
                       "Chia sẻ ý tưởng, viết một/nhiều câu hoặc gửi cả bài…")
        submitted = st.chat_input(placeholder, key=f"chat_input_{session.id}", max_chars=12000,
                                  disabled=not settings.has_api_key)
    if not settings.has_api_key:
        st.info("Gia sư chưa sẵn sàng. Bạn vẫn có thể xem và chọn bài học; vui lòng quay lại sau.")
    elif session.final_response and not session.final_response.task_relevance.on_topic:
        st.caption("Bài vừa gửi chưa phù hợp đề nên đã dừng chấm. Bạn có thể gửi lại bài đúng đề.")
    elif session.final_response:
        st.caption("Đã có đánh giá bên phải. Bạn vẫn có thể sửa hoặc phát triển thêm rồi yêu cầu chấm lại.")
    else:
        st.caption("Cứ viết theo cách của bạn. Mình sẽ cùng sửa từng chút một.")

    if submitted and submitted.strip():
        text = submitted.strip()
        controlled = apply_control_request(session, text)
        if controlled is not None:
            st.session_state.lesson = controlled
            st.session_state.pop("failed_submission", None)
            st.session_state.pop("service_error", None)
            st.rerun()
        try:
            with st.spinner("Gia sư đang đọc bài của bạn…"):
                provider_kwargs = {}
                if settings.deepseek_api_key:
                    provider_kwargs["deepseek_api_key"] = settings.deepseek_api_key
                    provider_kwargs["deepseek_model"] = settings.deepseek_model
                if settings.groq_api_key:
                    provider_kwargs["groq_api_key"] = settings.groq_api_key
                    provider_kwargs["groq_model"] = settings.groq_model
                if settings.thinking_level != DEFAULT_GEMINI_THINKING_LEVEL:
                    provider_kwargs["thinking_level"] = settings.thinking_level
                response = get_tutor_response(session, text, settings.api_key, settings.model, **provider_kwargs)
                updated = apply_response(session, text, response)
            st.session_state.lesson = updated
            st.session_state.pop("service_error", None)
            st.session_state.pop("failed_submission", None)
        except TutorServiceError as error:
            st.session_state.service_error = str(error)
            st.session_state.failed_submission = text
        except (ValidationError, ResponseContractError, ValueError):
            # Không log exception/traceback: có thể chứa bài viết hoặc bí mật.
            LOGGER.warning("Tutor response processing failed validation (R001)")
            st.session_state.service_error = (
                "Ứng dụng chưa xử lý được dữ liệu nhận xét. Bản nháp được giữ nguyên; "
                "bạn có thể gửi lại nội dung bên dưới. Mã hỗ trợ: R001.")
            st.session_state.failed_submission = text
        st.rerun()
    if st.session_state.get("service_error"):
        st.error(st.session_state.service_error)
        with st.expander("Nội dung chưa gửi thành công — sao chép để thử lại", expanded=True):
            st.code(st.session_state.get("failed_submission", ""), language=None)


def render_original_review(review):
    positives = getattr(review, "positive_highlights", [])
    with st.container(border=True, key="original_review"):
        st.markdown("#### Bài gốc · Lỗi & phần cần xem lại")
        st.markdown(
            f'<div class="draft-text">{highlight_review(review.original, review.authorship_concerns, review.errors, review.level_concerns, positives)}</div>',
            unsafe_allow_html=True,
        )
        st.caption("Đỏ: lỗi ngôn ngữ · Xanh: phần làm tốt · Cam: ngoài phạm vi đang học · Vàng: nghi vấn hỗ trợ AI. Khi trùng dấu, màu lỗi/phạm vi ưu tiên; gạch chân vàng giữ dấu nghi vấn AI.")
        if not review.language_reviewed:
            st.caption("Lượt này chưa phân tích lỗi ngôn ngữ vì bài chưa được nhận; xem hướng dẫn quay lại đề.")
        elif not review.errors:
            st.caption("Gia sư chưa ghi nhận lỗi ngôn ngữ trong lượt này.")
        if review.language_reviewed or review.errors or review.level_concerns or positives:
            with st.expander(
                "Giải thích phần làm tốt, lỗi và vượt phạm vi",
                expanded=bool(review.errors or review.level_concerns or positives),
            ):
                for item in positives:
                    st.write(f"Làm tốt: «{item.quote}» — {item.reason}".replace("~", "\\~"))
                for error in review.errors:
                    st.write(f"Lỗi {error.category}: {error.original} → {error.correction}".replace("~", "\\~"))
                    st.caption(error.explanation.replace("~", "\\~"))
                for item in review.level_concerns:
                    st.write(f"{item.kind} · {item.quote} · {item.scope}".replace("~", "\\~"))
                    st.write(item.reason.replace("~", "\\~"))
                    st.write(f"Cách diễn đạt đơn giản hơn: {item.simpler_alternative}".replace("~", "\\~"))
                    st.caption(item.source.replace("~", "\\~"))
                if not review.level_concerns and review.language_reviewed:
                    st.caption("Chưa ghi nhận phần vượt phạm vi. Nhận xét của gia sư không thay thế việc đối chiếu giáo trình.")
        if review.authorship_concerns:
            for concern in review.authorship_concerns:
                st.write(f"Nghi vấn AI cần xem lại («{concern.quote}»): {concern.reason}")
        else:
            st.caption("Chưa có căn cứ cụ thể để đánh dấu câu nghi vấn AI; điều này không xác nhận nguồn gốc bài viết.")
        st.caption("Dấu vượt trình độ và nghi vấn AI không tự trừ điểm. Văn hay/ít lỗi không đủ để kết luận AI viết.")


def render_draft(session):
    review = combined_review(session)
    if review:
        render_original_review(review)
    with st.container(border=True, key="draft_panel"):
        st.markdown('<div class="paper-korean">나의 글</div><div class="paper-heading"><strong>Bản nháp đã sửa</strong>'
                    f'<span class="pill">{sentence_count(session.paragraph)} câu</span></div>', unsafe_allow_html=True)
        if session.sentences:
            st.markdown(f'<div class="draft-text">{escape(session.paragraph)}</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty-draft"><span class="empty-glyph">✎</span>'
                        '<p>Một đoạn văn bắt đầu từ một câu.<br>Câu đã sửa sẽ xuất hiện tại đây.</p></div>', unsafe_allow_html=True)
        total, compact = character_counts(session.paragraph)
        st.markdown(f'<div class="counter-row"><span><strong>{total}</strong> ký tự có khoảng trắng</span>'
                    f'<span><strong>{compact}</strong> không khoảng trắng</span></div>', unsafe_allow_html=True)

    with st.expander("Mạch ý của bạn", expanded=bool(session.outline)):
        if session.outline:
            for index, item in enumerate(session.outline, 1):
                st.markdown(f"**{index}. {item.heading}**")
                st.write(item.idea)
        else:
            st.caption("Dàn ý sẽ hình thành từ những điều bạn chia sẻ. Bạn có thể đổi thứ tự hoặc bỏ ý bất cứ lúc nào.")
        if session.readiness_reason:
            st.write(session.readiness_reason)
        st.caption("Gõ ghép bài để sắp xếp ý, chấm bài để nhận đánh giá. Không có số câu bắt buộc.")

    with st.container(border=True, key="checklist_panel"):
        st.markdown("#### Ngữ pháp mình đã dùng")
        for grammar in TOPIC_BY_ID[session.topic_id].grammars(session.level):
            matched = grammar.label in session.matched_grammars
            st.markdown(f'<div class="grammar-item"><div class="grammar-title">{"✅" if matched else "○"} '
                        f'<strong>{escape(grammar.label)}</strong></div><div class="grammar-meaning">'
                        f'{escape(grammar.meaning)}</div></div>', unsafe_allow_html=True)
        target_count = len(TOPIC_BY_ID[session.topic_id].grammars(session.level))
        st.caption(f"Ghi nhận cách dùng đúng trong bài gốc của bạn, kể cả đoạn văn cuối. "
                   f"Tiểu bài này có {target_count} mục tiêu để thử sức.")

    if session.final_response:
        response = session.final_response
        st.markdown("### Đánh giá theo rubric giáo viên")
        if not response.task_relevance.on_topic:
            st.warning("Không phù hợp đề bài — Dừng chấm.")
            st.write(response.task_relevance.reason)
        else:
            st.success("Phù hợp đề bài — Chấm tiếp.")
            st.write(response.task_relevance.reason)
            st.metric("Tổng điểm", f"{format_score(total_score(response.scores))}/5")
            for score in response.scores:
                maximum = CRITERION_MAXIMA[score.criterion]
                st.progress(score.score / maximum, text=f"{score.criterion}: {format_score(score.score)}/{format_score(maximum)}")
                st.caption(score.comment)
            with st.expander("Chi tiết trừ điểm độ chính xác"):
                rows = deduction_rows(session.final_original, response.errors)
                if not rows:
                    st.write("Không có lỗi: 2 điểm.")
                for _, amount, error in rows:
                    st.write(f"−{format_score(float(amount))} · {error.category} · {error.original} → {error.correction}".replace("~", "\\~"))
                    st.caption(error.explanation.replace("~", "\\~"))
            with st.expander("Bản tham khảo tự nhiên hơn · TOPIK I", expanded=True):
                st.text(response.reference_paragraph)


def render_notebook(session):
    st.markdown("#### Điểm sáng của bài")
    if session.strengths:
        for strength in session.strengths:
            st.markdown(f"- {' '.join(strength.splitlines())}")
    else:
        st.caption("Những điểm sáng thật sự nổi bật trong bài sẽ được ghi lại ở đây.")
    st.divider()
    st.markdown("#### Mở rộng từ vựng")
    if session.vocabulary:
        for item in session.vocabulary:
            with st.container(border=True):
                st.markdown(f'<div class="vocab-word">{escape(item.word)}</div>'
                            f'<div class="vocab-meaning">{escape(item.meaning)}</div>'
                            f'<div class="vocab-example">{escape(item.example)}</div>', unsafe_allow_html=True)
    else:
        st.caption("Những từ mới liên quan đến bài viết sẽ được giữ trong sổ tay.")
    st.divider()
    st.markdown("#### Đồng nghĩa & Trái nghĩa")
    if session.relations:
        st.dataframe([{"Từ đã dùng": item.original_word,
                       "Đồng nghĩa": ", ".join(item.synonyms) or "Chưa có cặp phù hợp",
                       "Trái nghĩa": ", ".join(item.antonyms) or "Chưa có cặp phù hợp",
                       "Mẹo thay thế": item.usage_tip} for item in session.relations],
                     hide_index=True, width="stretch")
    else:
        st.caption("Gia sư sẽ gợi ý những cặp từ Sơ cấp phù hợp khi bạn viết.")


def render_tracker(session):
    st.markdown('<div class="workspace-heading"><div><h2>Trang viết của bạn</h2>'
                '<p>Ghi lại từng tiến bộ trong buổi học</p></div></div>', unsafe_allow_html=True)
    draft_tab, notebook_tab = st.tabs(["Bản nháp & Checklist", "Sổ tay phiên học"])
    with draft_tab:
        render_draft(session)
    with notebook_tab:
        render_notebook(session)
    if session.sentences or session.final_response:
        st.divider()
        st.caption("Mang bài viết và kiến thức đã học về ôn lại." if session.final_response else
                   "Bạn có thể lưu phiếu tạm thời. Gõ chấm bài khi muốn nhận điểm và bản tham khảo.")
        try:
            data = export_session(session)
            st.download_button("Tải phiếu tổng kết (.docx)", data=data,
                               file_name=f"hanwrite_{session.topic_id}_{session.id[:8]}.docx",
                               mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                               type="primary", width="stretch", on_click="ignore")
        except Exception:
            LOGGER.warning("Failed to export session to docx")
            st.error("Chưa tạo được phiếu Word. Bài vẫn còn trong phiên; hãy thử tải lại sau.")


def main():
    st.set_page_config(page_title="Hanwrite · Gia sư luyện viết tiếng Hàn", page_icon="🌿", layout="wide")
    st.markdown(f"<style>{(BASE_DIR / 'styles.css').read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)
    # Xóa dữ liệu của ô nhập khóa ở phiên bản cũ nếu người dùng còn giữ phiên mở.
    st.session_state.pop("deepseek_api_key", None)
    st.session_state.pop("gemini_api_key", None)
    st.session_state.pop("groq_api_key", None)
    settings = load_server_settings(BASE_DIR / ".env", st.secrets)
    topic, level, writing_type, assignment, reset = sidebar()
    session = st.session_state.get("lesson")
    if session is not None and (
        getattr(session, "topic_id", None) not in TOPIC_BY_ID
        or getattr(session, "level", None) not in LEVELS
        or getattr(session, "writing_type", None) not in WRITING_TYPES
    ):
        session = None
    if session is not None:
        session = upgrade_session(session)
    if session is None or session.topic_id != topic.id or session.level != level or session.writing_type != writing_type or session.assignment_prompt != assignment or reset:
        session = LearningSession.new(topic.id, level, writing_type, assignment)
        st.session_state.lesson = session
        st.session_state.pop("service_error", None)
        st.session_state.pop("failed_submission", None)
    render_header(session)
    left, right = st.columns([0.55, 0.45], gap="large")
    with left:
        render_chat(session, settings)
    with right:
        render_tracker(session)
    st.markdown('<div class="small-note">한 문장씩, 함께 써요. · Cùng viết, từng câu một.</div>', unsafe_allow_html=True)


if __name__ == "__main__":
    main()
