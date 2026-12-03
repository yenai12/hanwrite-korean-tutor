import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from gemini_service import TutorServiceError
from workflow import Stage
from test_workflow import PARAGRAPH, SENTENCES, feedback


class AppTests(unittest.TestCase):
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

    def test_server_api_key_is_used_without_prefilling_or_displaying_it(self):
        server_key = "server-only-test-secret"
        with patch("dotenv.dotenv_values", return_value={"GEMINI_API_KEY": server_key}):
            app = self.open_app()
        self.assertEqual(app.text_input[0].value, "")
        self.assertEqual(app.session_state.gemini_api_key, "")
        self.assertFalse(app.chat_input[0].disabled)
        visible_text = "\n".join(str(item.value) for group in (app.markdown, app.caption, app.info)
                                 for item in group)
        self.assertNotIn(server_key, visible_text)

    def test_all_four_steps_and_download_widget(self):
        app = self.open_app()
        app.text_input[0].set_value("not-a-real-key").run()
        with patch("gemini_service.get_tutor_response", side_effect=lambda session, text, key, model:
                   feedback(text, final=session.stage == Stage.ASSEMBLY)):
            for index, text in enumerate(SENTENCES, 1):
                app.chat_input[0].set_value(text).run()
                self.assertFalse(app.exception)
                self.assertEqual(len(app.session_state.lesson.sentences), index)
            self.assertEqual(app.session_state.lesson.stage, Stage.ASSEMBLY)
            app.chat_input[0].set_value(PARAGRAPH).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.lesson.stage, Stage.SUMMARY)
        self.assertTrue(app.chat_input[0].disabled)
        self.assertEqual(len(app.get("download_button")), 1)
        self.assertEqual(app.metric[0].value, "80/100")

    def test_api_failure_retains_user_text_and_draft(self):
        app = self.open_app()
        app.text_input[0].set_value("not-a-real-key").run()
        with patch("gemini_service.get_tutor_response", side_effect=TutorServiceError("Mất kết nối tạm thời.")):
            app.chat_input[0].set_value(SENTENCES[0]).run()
        self.assertFalse(app.exception)
        self.assertFalse(app.session_state.lesson.sentences)
        self.assertEqual(app.session_state.failed_submission, SENTENCES[0])
        self.assertTrue(app.error)
        self.assertEqual(app.code[0].value, SENTENCES[0])

    def test_reset_and_topic_change_start_new_session_but_keep_key(self):
        app = self.open_app()
        app.text_input[0].set_value("not-a-real-key").run()
        old_id = app.session_state.lesson.id
        app.selectbox[1].set_value("food").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.lesson.topic_id, "food")
        self.assertNotEqual(app.session_state.lesson.id, old_id)
        old_id = app.session_state.lesson.id
        app.button[0].click().run()
        self.assertNotEqual(app.session_state.lesson.id, old_id)
        self.assertEqual(app.text_input[0].value, "not-a-real-key")


if __name__ == "__main__":
    unittest.main()
