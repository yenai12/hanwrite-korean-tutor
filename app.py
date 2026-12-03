"""Chạy: streamlit run app.py"""

import os
from html import escape
from pathlib import Path

import streamlit as st
from dotenv import dotenv_values

from exporter import export_session
from gemini_service import TutorServiceError, get_tutor_response
from rendering import character_counts, sanitize_diff
from topics import LEVELS, TOPIC_BY_ID, TOPIC_GROUPS
from workflow import ChatMessage, LearningSession, STAGE_NAMES, Stage, apply_response, submission_hint

BASE_DIR = Path(__file__).resolve().parent


def sidebar():
    config = dotenv_values(BASE_DIR / ".env")
    default_key = (config.get("GEMINI_API_KEY") or os.getenv("GEMINI_API_KEY")
                   or os.getenv("GOOGLE_API_KEY") or "")
    model = config.get("GEMINI_MODEL") or os.getenv("GEMINI_MODEL") or "gemini-2.5-flash"
    with st.sidebar:
        st.markdown('<div class="brand"><div class="brand-mark">한</div><div><div class="brand-name">hanwrite</div>'
                    '<div class="brand-sub">Từng câu nhỏ, tiến bộ lớn</div></div></div>', unsafe_allow_html=True)
        st.caption("GIA SƯ LUYỆN VIẾT TIẾNG HÀN")
        entered_key = st.text_input("Gemini API Key", value="", type="password", key="gemini_api_key",
                                   placeholder="Dán API Key của bạn",
                                   help="Dùng khóa đã cấu hình trên máy chủ nếu có. Khóa bạn nhập chỉ giữ trong phiên hiện tại.")
        api_key = entered_key.strip() or default_key
        if entered_key.strip():
            st.caption("Đã nhập khóa cho phiên này.")
        elif default_key:
            st.caption("Ứng dụng đã có khóa được cấu hình. Bạn có thể bắt đầu trò chuyện.")
        else:
            st.caption("Thêm khóa để trò chuyện với gia sư.")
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
        topic = TOPIC_BY_ID[topic_id]
        st.caption(topic.description)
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
        reset = st.button("Bắt đầu lại phiên học mới", width="stretch")
        st.caption("Đổi chủ đề, tiểu bài hoặc trình độ sẽ mở phiên học mới. Hãy tải phiếu trước nếu muốn giữ bài.")
        with st.expander("Cách học cùng hanwrite"):
            st.write("Chọn chủ đề; với bài 3–9, chọn thêm tiểu bài. Viết một câu mỗi lượt, đọc góp ý và theo dõi bản nháp. Sau 4 câu, tự ghép đoạn và gửi lại để nhận tổng kết.")
            st.caption("Đây là hoạt động luyện viết dành cho người học TOPIK I; không phải phần thi viết chính thức của TOPIK I.")
            st.caption(f"Mô hình: {model}")
    return api_key, model, topic, level, reset


def render_header(session):
    st.markdown('<div class="hero"><div><div class="eyebrow">Không gian luyện viết · TOPIK I</div>'
                '<h1>Luyện viết tiếng Hàn</h1><p>Mỗi lần một câu. Có gia sư đồng hành cùng bạn.</p></div>'
                '<div class="hero-korean">한 문장씩,<br>한 걸음씩.<br><small>Từng câu viết, từng bước tiến.</small></div></div>', unsafe_allow_html=True)
    items = []
    for number, name in enumerate(STAGE_NAMES, 1):
        state = "active" if number == session.stage else "done" if number < session.stage else ""
        icon = "✓" if number < session.stage else str(number)
        items.append(f'<div class="path-step {state}"><span class="step-number">{icon}</span><span>{name}</span></div>')
    st.markdown('<div class="lesson-path" aria-label="Tiến trình phiên học">' + "".join(items) + '</div>', unsafe_allow_html=True)
    progress = 1.0 if session.stage == Stage.SUMMARY else len(session.sentences) / 5
    st.progress(progress, text=f"Bước {int(session.stage)}/4 · {STAGE_NAMES[session.stage - 1]}")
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
        st.markdown(message.content)
        if message.diff_html:
            st.markdown('<div class="diff-legend">Phần bỏ: đỏ gạch ngang · Phần sửa: nền xanh</div>'
                        f'<div class="diff-view">{sanitize_diff(message.diff_html)}</div>', unsafe_allow_html=True)
        for error in message.errors:
            st.caption(f"{error.category} · {error.original} → {error.correction}: {error.explanation}")


def render_chat(session, api_key, model):
    topic = TOPIC_BY_ID[session.topic_id]
    st.markdown('<div class="workspace-heading"><div><h2>Trò chuyện cùng gia sư</h2>'
                f'<p>{escape(topic.name)} · {escape(session.level)}</p></div><span class="pill">Cùng bạn từng câu</span></div>', unsafe_allow_html=True)
    with st.container(key="chat_shell"):
        with st.container(height=520, border=False, key="chat_history"):
            for message in session.messages:
                render_message(message)
        completed = session.stage == Stage.SUMMARY
        placeholder = ("Phiên học đã hoàn tất. Hẹn gặp bạn ở bài viết tiếp theo!" if completed else
                       "Gõ đoạn văn đã ghép của bạn…" if session.stage == Stage.ASSEMBLY else
                       "Gõ một câu tiếng Hàn hoặc hỏi gia sư…")
        submitted = st.chat_input(placeholder, key=f"chat_input_{session.id}", max_chars=2000,
                                  disabled=not bool(api_key.strip()) or completed)
    if not api_key.strip():
        st.info("Nhập Gemini API Key trong thanh bên để bắt đầu. Câu hỏi đầu tiên đã sẵn sàng ở trên.")
    elif completed:
        st.caption("Bạn đã hoàn thành buổi học. Phiếu tổng kết đang sẵn sàng ở cột bên phải.")
    else:
        st.caption("Cứ viết theo cách của bạn. Mình sẽ cùng sửa từng chút một.")

    if submitted and submitted.strip():
        text = submitted.strip()
        hint = submission_hint(session, text)
        if hint:
            session.messages.extend([ChatMessage("user", text), ChatMessage("assistant", hint)])
            st.session_state.pop("failed_submission", None)
            st.session_state.pop("service_error", None)
            st.rerun()
        try:
            with st.spinner("Gia sư đang đọc bài của bạn…"):
                response = get_tutor_response(session, text, api_key, model)
                updated = apply_response(session, text, response)
            st.session_state.lesson = updated
            st.session_state.pop("service_error", None)
            st.session_state.pop("failed_submission", None)
        except TutorServiceError as error:
            st.session_state.service_error = str(error)
            st.session_state.failed_submission = text
        st.rerun()
    if st.session_state.get("service_error"):
        st.error(st.session_state.service_error)
        with st.expander("Nội dung chưa gửi thành công — sao chép để thử lại", expanded=True):
            st.code(st.session_state.get("failed_submission", ""), language=None)


def render_draft(session):
    with st.container(border=True, key="draft_panel"):
        st.markdown('<div class="paper-korean">나의 글</div><div class="paper-heading"><strong>Bản nháp của bạn</strong>'
                    f'<span class="pill">{len(session.sentences)}/4 câu</span></div>', unsafe_allow_html=True)
        if session.sentences:
            st.markdown(f'<div class="draft-text">{escape(session.paragraph)}</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="empty-draft"><span class="empty-glyph">✎</span>'
                        '<p>Một đoạn văn bắt đầu từ một câu.<br>Câu đã sửa sẽ xuất hiện tại đây.</p></div>', unsafe_allow_html=True)
        total, compact = character_counts(session.paragraph)
        st.markdown(f'<div class="counter-row"><span><strong>{total}</strong> ký tự có khoảng trắng</span>'
                    f'<span><strong>{compact}</strong> không khoảng trắng</span></div>', unsafe_allow_html=True)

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
        st.markdown("### Bài viết của bạn đã hoàn thành")
        st.metric("Tổng điểm", f"{sum(score.score for score in session.final_response.scores)}/100")
        for score in session.final_response.scores:
            st.progress(score.score / 25, text=f"{score.criterion}: {score.score}/25")
            st.caption(score.comment)
        with st.expander("Bản tham khảo tự nhiên hơn · TOPIK I", expanded=True):
            st.write(session.final_response.reference_paragraph)
        with st.expander("Đoạn văn gốc bạn đã gửi"):
            st.write(session.final_original)


def render_notebook(session):
    st.markdown("#### Điểm sáng của bài")
    if session.strengths:
        for strength in session.strengths:
            st.markdown(f"- {strength}")
    else:
        st.caption("Sau câu đầu tiên, những điều bạn làm tốt sẽ được ghi lại ở đây.")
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
    if session.sentences:
        st.divider()
        st.caption("Mang bài viết và kiến thức đã học về ôn lại." if session.final_response else
                   "Bạn có thể lưu phiếu tạm thời ngay bây giờ. Điểm và bản tham khảo có sau khi gửi đoạn văn.")
        try:
            data = export_session(session)
            st.download_button("Tải phiếu tổng kết (.docx)", data=data,
                               file_name=f"hanwrite_{session.topic_id}_{session.id[:8]}.docx",
                               mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                               type="primary", width="stretch", on_click="ignore")
        except Exception:
            st.error("Chưa tạo được phiếu Word. Bài vẫn còn trong phiên; hãy thử tải lại sau.")


def main():
    st.set_page_config(page_title="Hanwrite · Gia sư luyện viết tiếng Hàn", page_icon="🌿", layout="wide")
    st.markdown(f"<style>{(BASE_DIR / 'styles.css').read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)
    api_key, model, topic, level, reset = sidebar()
    session = st.session_state.get("lesson")
    if session is None or session.topic_id != topic.id or session.level != level or reset:
        session = LearningSession.new(topic.id, level)
        st.session_state.lesson = session
        st.session_state.pop("service_error", None)
        st.session_state.pop("failed_submission", None)
    render_header(session)
    left, right = st.columns([0.55, 0.45], gap="large")
    with left:
        render_chat(session, api_key, model)
    with right:
        render_tracker(session)
    st.markdown('<div class="small-note">한 문장씩, 함께 써요. · Cùng viết, từng câu một.</div>', unsafe_allow_html=True)


if __name__ == "__main__":
    main()
