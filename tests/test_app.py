import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from streamlit.testing.v1 import AppTest
from pydantic import ValidationError

from gemini_service import TutorServiceError
from models import AuthorshipConcern, StrengthHighlight, TaskRelevance, WritingError, WritingReview
from exporter import export_session
from workflow import ResponseContractError, Stage, WRITING_TYPES, is_final_request, submission_text
from test_workflow import PARAGRAPH, SENTENCES, feedback


class AppTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(
            "os.environ",
            {
                "DEEPSEEK_API_KEY": "",
                "DEEPSEEK_MODEL": "",
                "GEMINI_API_KEY": "server-only-test-secret",
                "GOOGLE_API_KEY": "",
                "GROQ_API_KEY": "",
                "GROQ_MODEL": "",
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.local_config = patch("settings.dotenv_values", return_value={})
        self.local_config.start()
        self.addCleanup(self.local_config.stop)

    def open_app(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=25).run()
        self.assertFalse(app.exception)
        return app

    def test_missing_key_shows_onboarding_and_no_quick_actions(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}):
            app = self.open_app()
        self.assertTrue(app.chat_input[0].disabled)
        self.assertEqual(len(app.chat_message), 1)
        self.assertEqual(len(app.button), 1)  # Chỉ có nút mở phiên mới trong sidebar.
        self.assertEqual(len(app.tabs), 2)
        self.assertEqual(len(app.text_input), 0)
        self.assertNotIn("API Key", "\n".join(item.value for item in app.info))

    def test_server_api_key_is_used_without_prefilling_or_displaying_it(self):
        server_key = "server-only-test-secret"
        with patch("settings.dotenv_values", return_value={"GEMINI_API_KEY": server_key}):
            app = self.open_app()
        self.assertEqual(len(app.text_input), 0)
        self.assertNotIn("gemini_api_key", app.session_state)
        self.assertFalse(app.chat_input[0].disabled)
        visible_text = "\n".join(str(item.value) for group in (app.markdown, app.caption, app.info)
                                 for item in group)
        self.assertNotIn(server_key, visible_text)
        self.assertNotIn(server_key, repr(app.session_state.lesson))

    def test_all_four_steps_and_download_widget(self):
        app = self.open_app()
        with patch("gemini_service.get_tutor_response", side_effect=lambda session, text, key, model:
                   feedback(submission_text(session, text), final=is_final_request(text))) as provider:
            for index, text in enumerate(SENTENCES, 1):
                app.chat_input[0].set_value(text).run()
                self.assertFalse(app.exception)
                self.assertEqual(len(app.session_state.lesson.sentences), index)
            self.assertEqual(app.session_state.lesson.stage, Stage.SENTENCES)
            calls = provider.call_count
            app.chat_input[0].set_value("ghép bài").run()
            self.assertEqual(provider.call_count, calls)
            self.assertEqual(app.session_state.lesson.stage, Stage.ASSEMBLY)
            app.chat_input[0].set_value("Chấm bài:\n" + PARAGRAPH).run()
            self.assertEqual({call.args[2] for call in provider.call_args_list}, {"server-only-test-secret"})
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.lesson.stage, Stage.SUMMARY)
        self.assertFalse(app.chat_input[0].disabled)
        self.assertEqual(len(app.get("download_button")), 1)
        self.assertEqual(app.metric[0].value, "4,0/5")
        with ZipFile(BytesIO(export_session(app.session_state.lesson))) as document:
            for member in document.namelist():
                self.assertNotIn(b"server-only-test-secret", document.read(member))

    def test_essay_choice_and_long_draft_remain_editable_after_grading(self):
        app = self.open_app()
        old_id = app.session_state.lesson.id
        app.selectbox("selected_writing_type").set_value(WRITING_TYPES[1]).run()
        self.assertNotEqual(app.session_state.lesson.id, old_id)
        essay = "\n\n".join(SENTENCES * 2)
        question = "Bạn muốn nhấn mạnh điều gì ở đoạn kết?"
        with patch("gemini_service.get_tutor_response", side_effect=lambda session, text, key, model:
                   feedback(submission_text(session, text), final=is_final_request(text), next_question=question)):
            app.chat_input[0].set_value(essay).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state.lesson.paragraph, essay)
            self.assertEqual(app.session_state.lesson.current_question, question)
            self.assertEqual(app.session_state.lesson.stage, Stage.SENTENCES)
            self.assertTrue(any("8 câu" in item.value for item in app.markdown))
            app.chat_input[0].set_value("chấm bài").run()
            self.assertEqual(app.session_state.lesson.final_original, essay)
            self.assertEqual(app.metric[0].value, "3,0/5")
            app.chat_input[0].set_value("Bản mới:\n" + SENTENCES[0]).run()
            self.assertFalse(app.exception)
            self.assertIsNone(app.session_state.lesson.final_response)
            self.assertEqual(app.session_state.lesson.student_draft, SENTENCES[0])
            self.assertEqual(len(app.metric), 0)

    def test_empty_grading_request_is_guided_locally_without_calling_api(self):
        app = self.open_app()
        with patch("gemini_service.get_tutor_response") as provider:
            app.chat_input[0].set_value("chấm bài").run()
            provider.assert_not_called()
        self.assertFalse(app.exception)
        self.assertFalse(app.session_state.lesson.sentences)
        self.assertEqual(app.session_state.lesson.stage, Stage.IDEAS)

    def test_off_topic_grading_stops_without_metric_and_can_export_explanation(self):
        app = self.open_app()
        response = feedback("", accepted=False, task_relevance=TaskRelevance(on_topic=False,
                            reason="Đề giới thiệu bản thân, bài đang chỉ hướng dẫn nấu ăn."))
        with patch("gemini_service.get_tutor_response", return_value=response):
            app.chat_input[0].set_value("Chấm bài:\n김밥을 만들어요.").run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric), 0)
        self.assertTrue(any("Dừng chấm" in item.value for item in app.warning))
        self.assertFalse(app.session_state.lesson.sentences)
        self.assertEqual(len(app.get("download_button")), 1)

    def test_grounded_ai_sentence_is_yellow_and_language_errors_are_red(self):
        app = self.open_app()
        first = "AI 언어 모델로서 저는 한국어를 공부하는 학생을 도와줄 수 있어요."
        source = first + " 저는 학생 이에요."
        corrected = source.replace("학생 이에요", "학생이에요")
        response = feedback(corrected, source=source, final=True,
            authorship_concerns=[AuthorshipConcern(quote=first, basis="Dấu vết công cụ AI",
                                evidence="AI 언어 모델로서", reason="Dấu vết công cụ cần trao đổi thêm.")],
            errors=[WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")])
        with patch("gemini_service.get_tutor_response", return_value=response):
            app.chat_input[0].set_value("Chấm bài:\n" + source).run()
        self.assertFalse(app.exception)
        html = "\n".join(item.value for item in app.markdown)
        self.assertIn(f'<mark class="ai-suspect">{first}</mark>', html)
        self.assertNotIn('<mark class="ai-suspect">저는 학생 이에요.', html)
        self.assertIn('<mark class="language-error">학생 이에요</mark>', html)
        self.assertNotIn('class="diff-view"', html)
        self.assertEqual(app.metric[0].value, "2,9/5")

    def test_language_and_level_highlights_appear_before_grading(self):
        app = self.open_app()
        source = "저는 학생 이에요. 비가 오더라도 학교에 가요."
        response = feedback("저는 학생이에요. 비가 와요. 그래도 학교에 가요.", errors=[
            WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")])
        with patch("gemini_service.get_tutor_response", return_value=response):
            app.chat_input[0].set_value(source).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric), 0)
        html = "\n".join(item.value for item in app.markdown)
        self.assertIn('<mark class="language-error">학생 이에요</mark>', html)
        self.assertIn('<mark class="above-level">더라도</mark>', html)
        self.assertNotIn('<mark class="ai-suspect">', html)

    def test_changing_assignment_starts_new_session_with_fixed_questions(self):
        app = self.open_app()
        previous = app.session_state.lesson.id
        app.text_area[0].set_value("Bạn tên gì?\nBạn sống ở đâu?").run()
        self.assertFalse(app.exception)
        self.assertNotEqual(app.session_state.lesson.id, previous)
        self.assertEqual(app.session_state.lesson.assignment_questions, ["Bạn tên gì?", "Bạn sống ở đâu?"])

    def test_api_failure_retains_user_text_and_draft(self):
        app = self.open_app()
        with patch("gemini_service.get_tutor_response", side_effect=TutorServiceError("Mất kết nối tạm thời.")):
            app.chat_input[0].set_value(SENTENCES[0]).run()
        self.assertFalse(app.exception)
        self.assertFalse(app.session_state.lesson.sentences)
        self.assertEqual(app.session_state.failed_submission, SENTENCES[0])
        self.assertTrue(app.error)
        self.assertEqual(app.code[0].value, SENTENCES[0])

    def test_local_validation_failures_keep_draft_and_hide_exception_data(self):
        app = self.open_app()
        with patch("gemini_service.get_tutor_response", return_value=feedback()):
            app.chat_input[0].set_value(SENTENCES[0]).run()
        previous = app.session_state.lesson
        try:
            WritingReview(original=SENTENCES[1], language_reviewed={"secret": "server-only-test-secret"})
        except ValidationError as caught:
            validation_error = caught
        for error in (validation_error, ResponseContractError("private-error server-only-test-secret")):
            with self.subTest(error_type=type(error).__name__):
                with patch("gemini_service.get_tutor_response", return_value=feedback(SENTENCES[1])), \
                     patch("workflow.apply_response", side_effect=error), self.assertLogs(level="WARNING") as logs:
                    app.chat_input[0].set_value(SENTENCES[1]).run()
                self.assertFalse(app.exception)
                self.assertEqual(app.session_state.lesson.student_draft, previous.student_draft)
                self.assertEqual(app.session_state.lesson.messages, previous.messages)
                self.assertEqual(app.session_state.failed_submission, SENTENCES[1])
                self.assertIn("R001", app.error[0].value)
                self.assertNotIn("server-only-test-secret", app.error[0].value)
                self.assertNotIn("server-only-test-secret", "\n".join(logs.output))
                self.assertNotIn(SENTENCES[1], "\n".join(logs.output))
        with patch("gemini_service.get_tutor_response", return_value=feedback(SENTENCES[1])):
            app.chat_input[0].set_value(SENTENCES[1]).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.lesson.student_draft, " ".join(SENTENCES[:2]))
        self.assertNotIn("failed_submission", app.session_state)

    def test_503_preserves_existing_writing_and_resubmission_adds_it_only_once(self):
        app = self.open_app()
        with patch("gemini_service.get_tutor_response", return_value=feedback()):
            app.chat_input[0].set_value(SENTENCES[0]).run()
        previous = app.session_state.lesson
        with patch("gemini_service.get_tutor_response", side_effect=TutorServiceError(
                "Dịch vụ AI đang quá tải. Mã hỗ trợ: G503.")):
            app.chat_input[0].set_value(SENTENCES[1]).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.lesson.student_draft, previous.student_draft)
        self.assertEqual(app.session_state.lesson.messages, previous.messages)
        self.assertEqual(app.session_state.failed_submission, SENTENCES[1])
        self.assertIn("G503", app.error[0].value)
        with patch("gemini_service.get_tutor_response", return_value=feedback(SENTENCES[1])):
            app.chat_input[0].set_value(SENTENCES[1]).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.lesson.student_draft, " ".join(SENTENCES[:2]))
        self.assertNotIn("failed_submission", app.session_state)
        self.assertNotIn("service_error", app.session_state)

    def test_reset_and_topic_change_start_new_session_and_reuse_server_key(self):
        app = self.open_app()
        old_id = app.session_state.lesson.id
        app.selectbox("selected_topic_group").set_value("food").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.lesson.topic_id, "food")
        self.assertNotEqual(app.session_state.lesson.id, old_id)
        old_id = app.session_state.lesson.id
        app.button[0].click().run()
        self.assertNotEqual(app.session_state.lesson.id, old_id)
        self.assertEqual(len(app.text_input), 0)
        self.assertFalse(app.chat_input[0].disabled)
        self.assertNotIn("gemini_api_key", app.session_state)

    def test_old_session_key_is_removed_and_cannot_override_owner_key(self):
        app = self.open_app()
        app.session_state["gemini_api_key"] = "visitor-supplied-key"
        app.run()
        self.assertNotIn("gemini_api_key", app.session_state)
        with patch("gemini_service.get_tutor_response", return_value=feedback()) as provider:
            app.chat_input[0].set_value(SENTENCES[0]).run()
        self.assertFalse(app.exception)
        self.assertEqual(provider.call_args.args[2], "server-only-test-secret")

    def test_green_red_orange_yellow_highlights_render_in_ui_and_docx(self):
        app = self.open_app()
        ai_sentence = "AI 언어 모델로서 저는 한국어를 공부하는 학생을 도와줄 수 있어요."
        source = ai_sentence + " 저는 학생 이에요. 비가 오더라도 김밥을 좋아해요."
        corrected = source.replace("학생 이에요", "학생이에요").replace("비가 오더라도 ", "비가 와요. 그래도 ")
        response = feedback(
            corrected,
            source=source,
            final=True,
            authorship_concerns=[AuthorshipConcern(
                quote=ai_sentence, basis="Dấu vết công cụ AI",
                evidence="AI 언어 모델로서", reason="Dấu vết công cụ cần trao đổi thêm.",
            )],
            errors=[WritingError(
                category="Giãn chữ", original="학생 이에요",
                correction="학생이에요", explanation="Viết liền.",
            )],
            positive_highlights=[StrengthHighlight(
                quote="김밥을 좋아해요.", reason="Dùng đúng tiểu từ 을 và chia đuôi câu.",
            )],
        )
        with patch("gemini_service.get_tutor_response", return_value=response):
            app.chat_input[0].set_value("Chấm bài:\n" + source).run()
        self.assertFalse(app.exception)
        html = "\n".join(item.value for item in app.markdown)
        self.assertIn('<mark class="good-part">김밥을 좋아해요.</mark>', html)
        self.assertIn('<mark class="language-error">학생 이에요</mark>', html)
        self.assertIn('<mark class="above-level">더라도</mark>', html)
        self.assertIn(f'<mark class="ai-suspect">{ai_sentence}</mark>', html)
        captions = "\n".join(item.value for item in app.caption)
        self.assertIn("Xanh: phần làm tốt", captions)

        doc = Document(BytesIO(export_session(app.session_state.lesson)))
        xml = doc.element.xml
        self.assertIn('w:fill="D7F3E3"', xml)
        self.assertIn('w:fill="FFE0E0"', xml)
        self.assertIn('w:fill="FFE2BD"', xml)
        self.assertIn('w:val="clear"', xml)
        yellow_runs = [run.text for p in doc.paragraphs for run in p.runs
                       if run.font.highlight_color == WD_COLOR_INDEX.YELLOW]
        self.assertEqual(yellow_runs, [ai_sentence])
        doc_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("xanh: phần làm tốt", doc_text)
        self.assertIn("Phần làm tốt cần ghi nhận", doc_text)

    def test_multi_turn_pre_grading_retains_turn_one_red_and_green_highlights(self):
        app = self.open_app()
        first_res = feedback(
            "저는 학생이에요. 김밥을 좋아해요.",
            errors=[WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")],
            positive_highlights=[StrengthHighlight(quote="김밥을 좋아해요.", reason="Đúng tiểu từ và đuôi câu.")],
        )
        second_res = feedback(
            "동생도 학생이에요. 매일 운동해요.",
            errors=[WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")],
            positive_highlights=[StrengthHighlight(quote="매일 운동해요.", reason="Diễn đạt tự nhiên.")],
        )
        with patch("gemini_service.get_tutor_response", side_effect=[first_res, second_res]):
            app.chat_input[0].set_value("저는 학생 이에요. 김밥을 좋아해요.").run()
            app.chat_input[0].set_value("동생도 학생 이에요. 매일 운동해요.").run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric), 0)
        original_review_html = next(item.value for item in app.markdown if '<div class="draft-text">' in item.value and "<mark" in item.value)
        self.assertEqual(original_review_html.count('<mark class="language-error">학생 이에요</mark>'), 2)
        self.assertIn('<mark class="good-part">김밥을 좋아해요.</mark>', original_review_html)
        self.assertIn('<mark class="good-part">매일 운동해요.</mark>', original_review_html)

    def test_prefixed_submission_and_empty_grading_chat_rendering(self):
        app = self.open_app()
        ai_sentence = "AI 언어 모델로서 저는 한국어를 공부하는 학생을 도와줄 수 있어요."
        source = f"{ai_sentence} 저는 학생 이에요. 김밥을 좋아해요."
        corrected = source.replace("학생 이에요", "학생이에요")
        concern = AuthorshipConcern(
            quote=ai_sentence, basis="Dấu vết công cụ AI",
            evidence="AI 언어 모델로서", reason="Dấu vết công cụ cần trao đổi thêm.",
        )
        error = WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")
        positive = StrengthHighlight(quote="김밥을 좋아해요.", reason="Đúng tiểu từ và đuôi câu.")
        first_res = feedback(corrected, errors=[error], authorship_concerns=[concern], positive_highlights=[positive])
        final_res = feedback(corrected, source=source, final=True, errors=[error], authorship_concerns=[concern], positive_highlights=[positive])
        with patch("gemini_service.get_tutor_response", side_effect=[first_res, final_res]):
            app.chat_input[0].set_value("Bản mới:\n" + source).run()
            app.chat_input[0].set_value("chấm bài").run()
        self.assertFalse(app.exception)
        prefixed_user_html = "\n".join(item.value for item in app.chat_message[1].markdown)
        self.assertIn('<div class="chat-review-text">Bản mới:\n', prefixed_user_html)
        self.assertIn(f'<mark class="ai-suspect">{ai_sentence}</mark>', prefixed_user_html)
        self.assertIn('<mark class="language-error">학생 이에요</mark>', prefixed_user_html)
        self.assertIn('<mark class="good-part">김밥을 좋아해요.</mark>', prefixed_user_html)

        grading_user_html = "\n".join(item.value for item in app.chat_message[3].markdown)
        self.assertIn("chấm bài", grading_user_html)
        self.assertNotIn("draft-text", grading_user_html)
        self.assertNotIn("chat-review-text", grading_user_html)

    def test_off_topic_final_grading_preserves_prior_draft_in_exported_docx(self):
        app = self.open_app()
        first_res = feedback(
            "저는 학생이에요. 김밥을 좋아해요.",
            errors=[WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")],
            positive_highlights=[StrengthHighlight(quote="김밥을 좋아해요.", reason="Đúng tiểu từ và đuôi câu.")],
        )
        off_topic_res = feedback(
            "", accepted=False,
            task_relevance=TaskRelevance(on_topic=False, reason="Đề giới thiệu bản thân, bài đang chỉ hướng dẫn nấu ăn."),
            strengths=[], vocab_expansion=[], synonyms_antonyms=[],
        )
        with patch("gemini_service.get_tutor_response", side_effect=[first_res, off_topic_res]):
            app.chat_input[0].set_value("저는 학생 이에요. 김밥을 좋아해요.").run()
            app.chat_input[0].set_value("Chấm bài:\n김밥을 만들어요.").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Dừng chấm" in item.value for item in app.warning))
        doc = Document(BytesIO(export_session(app.session_state.lesson)))
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("Bản nháp trước đó", text)
        self.assertIn("저는 학생 이에요. 김밥을 좋아해요.", text)
        self.assertIn("저는 학생이에요. 김밥을 좋아해요.", text)
        self.assertIn("김밥을 만들어요.", text)
        self.assertNotIn("Tổng điểm", text)
        self.assertIn('w:fill="FFE0E0"', doc.element.xml)
        self.assertIn('w:fill="D7F3E3"', doc.element.xml)

    def test_groq_key_alone_unlocks_chat_and_stays_hidden_from_ui_and_state(self):
        groq_secret = "groq-only-owner-secret"
        with patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": "", "GROQ_API_KEY": groq_secret, "GROQ_MODEL": "qwen/qwen3.8-27b"}):
            app = self.open_app()
            app.session_state["groq_api_key"] = "visitor-groq-key"
            app.run()
            self.assertFalse(app.chat_input[0].disabled)
            self.assertNotIn("groq_api_key", app.session_state)
            visible_text = "\n".join(str(item.value) for group in (app.markdown, app.caption, app.info) for item in group)
            self.assertNotIn(groq_secret, visible_text)
            with patch("gemini_service.get_tutor_response", return_value=feedback()) as provider:
                app.chat_input[0].set_value(SENTENCES[0]).run()
        self.assertFalse(app.exception)
        self.assertEqual(provider.call_args.kwargs["groq_api_key"], groq_secret)
        self.assertEqual(provider.call_args.kwargs["groq_model"], "qwen/qwen3.8-27b")

    def test_choppy_essay_with_zero_green_highlights_renders_red_only_and_exports_cleanly(self):
        app = self.open_app()
        source = "저는 민수이에요. 그래서 밥 먹어요. 저는 학교에 가요."
        response = feedback(
            "저는 민수예요. 밥을 먹고 학교에 가요.",
            source=source,
            strengths=[],
            positive_highlights=[],
            errors=[
                WritingError(
                    category="Ngữ pháp", original="민수이에요", correction="민수예요",
                    explanation="Danh từ kết thúc bằng nguyên âm dùng 예요.",
                ),
                WritingError(
                    category="Tiểu từ", original="밥 먹어요", correction="밥을 먹어요",
                    explanation="Thiếu tiểu từ tân ngữ 을 sau 밥.",
                ),
            ],
            reply_markdown=(
                "Cần sửa tiểu từ và đuôi 예요.\n\n"
                "**Độ mạch lạc & liên kết**: Bài còn dùng `그래서` chưa hợp lý và lặp câu ngắn `저는 ...`; "
                "có thể ghép thành `밥을 먹고 학교에 가요.`"
            ),
        )
        with patch("gemini_service.get_tutor_response", return_value=response):
            app.chat_input[0].set_value(source).run()
        self.assertFalse(app.exception)
        html = "\n".join(item.value for item in app.markdown)
        self.assertIn('<mark class="language-error">민수이에요</mark>', html)
        self.assertIn('<mark class="language-error">밥 먹어요</mark>', html)
        self.assertNotIn('<mark class="good-part">', html)
        self.assertIn("Độ mạch lạc & liên kết", html)
        doc = Document(BytesIO(export_session(app.session_state.lesson)))
        self.assertIn('w:fill="FFE0E0"', doc.element.xml)
        self.assertNotIn('w:fill="D7F3E3"', doc.element.xml)

    def test_deepseek_key_alone_unlocks_chat_and_stays_hidden_from_ui_and_state(self):
        deepseek_secret = "deepseek-only-owner-secret"
        source = "배가 불러서 빵을 두 개 더 먹었습니다."
        semantic_reply = feedback(
            "배가 불렀지만 빵을 두 개 더 먹었습니다.",
            source=source,
            errors=[],
            positive_highlights=[],
            strengths=[],
            reply_markdown=(
                "**Độ mạch lạc & liên kết**: Bụng no không phải là nguyên nhân để ăn thêm bánh.\n"
                "- Đổi sang quan hệ tương phản: `배가 불렀지만 빵을 두 개 더 먹었습니다.`\n"
                "- Hoặc đổi ý nguyên nhân: `배가 고파서 빵을 두 개 더 먹었습니다.`"
            ),
        )
        with patch.dict(
            "os.environ",
            {
                "DEEPSEEK_API_KEY": deepseek_secret,
                "DEEPSEEK_MODEL": "deepseek-flash",
                "GEMINI_API_KEY": "",
                "GOOGLE_API_KEY": "",
                "GROQ_API_KEY": "",
            },
        ):
            app = self.open_app()
            app.session_state["deepseek_api_key"] = "visitor-deepseek-key"
            app.run()
            self.assertFalse(app.chat_input[0].disabled)
            self.assertNotIn("deepseek_api_key", app.session_state)
            visible_text = "\n".join(str(item.value) for group in (app.markdown, app.caption, app.info) for item in group)
            self.assertNotIn(deepseek_secret, visible_text)
            with patch("gemini_service.get_tutor_response", return_value=semantic_reply) as provider:
                app.chat_input[0].set_value(source).run()
        self.assertFalse(app.exception)
        self.assertEqual(provider.call_args.kwargs["deepseek_api_key"], deepseek_secret)
        self.assertEqual(provider.call_args.kwargs["deepseek_model"], "deepseek-flash")
        html = "\n".join(item.value for item in app.markdown)
        self.assertIn("Bụng no không phải là nguyên nhân để ăn thêm bánh", html)
        self.assertNotIn('<mark class="language-error">', html)


if __name__ == "__main__":
    unittest.main()
