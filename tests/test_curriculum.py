"""Các ca hồi quy từ nội dung giáo trình do giáo viên cung cấp."""

import json
import re
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from docx import Document
from streamlit.testing.v1 import AppTest

from exporter import export_session
from prompts import build_context
from topics import LEVELS, TOPICS, TOPIC_BY_ID, TOPIC_GROUPS
from workflow import LearningSession, Stage, apply_response, submission_hint
from test_workflow import feedback


# Nội dung đầu vào độc lập với dữ liệu triển khai, để phát hiện bỏ sót/đổi tiểu bài.
LESSONS = {
    "unit03_lesson1": (3, 1, "학교", "도서관이 어디에 있습니까?",
                       "학교 시설물의 위치를 설명할 수 있다.", (r"에.*있", r"은/는")),
    "unit03_lesson2": (3, 2, "학교", "교실이 작습니다",
                       "학교 시설물에 대해서 설명할 수 있다.", (r"과/와|와/과", r"하고", r"습니다", r"습니까")),
    "unit04_lesson1": (4, 1, "친구", "유키 씨가 일본에서 왔습니다",
                       "친구를 소개할 수 있다.", (r"에서\s*오다", r"을/를")),
    "unit04_lesson2": (4, 2, "친구", "유키 씨가 집에서 음악을 듣습니다",
                       "다양한 장소에서 하는 일을 설명할 수 있다.", (r"에서", r"과/와|와/과", r"같이", r"하고")),
    "unit05_lesson1": (5, 1, "고향", "저는 고향에 가고 싶습니다",
                       "하고 싶은 일을 설명할 수 있다.", (r"에\s*가다", r"고\s*싶")),
    "unit05_lesson2": (5, 2, "고향", "경복궁은 조용하고 아름답습니다",
                       "장소와 사람의 특징을 설명할 수 있다.", (r"지\s*않", r"고.*¹")),
    "unit06_lesson1": (6, 1, "학교생활", "저는 오전에 한국어를 공부합니다",
                       "시간을 사용해서 일과를 설명할 수 있다.", (r"에.*¹", r"부터.*까지")),
    "unit06_lesson2": (6, 2, "학교생활", "의자에 앉으십시오",
                       "학교생활을 이야기할 수 있다.", (r"십시오", r"까요.*¹")),
    "unit07_lesson1": (7, 1, "음식", "저는 한식을 좋아합니다",
                       "좋아하는 것을 말할 수 있다.", (r"무슨", r"ㄹ")),
    "unit07_lesson2": (7, 2, "음식", "몇 인분 주문할까요?",
                       "음식을 주문하고 음식에 대해서 설명할 수 있다.", (r"까요.*²", r"읍시다|ㅂ시다")),
    "unit08_lesson1": (8, 1, "하루 생활", "저는 내일 바쁘지 않아요",
                       "날짜와 요일을 말할 수 있다.", (r"이에요", r"어요")),
    "unit08_lesson2": (8, 2, "하루 생활", "저는 아침을 먹고 학교에 가요",
                       "하루 일과를 설명할 수 있다.", (r"고.*²", r"ㄷ")),
    "unit09_lesson1": (9, 1, "주말", "저는 주말에 친구들과 같이 농구를 해요",
                       "주말 활동에 대해서 이야기할 수 있다.", (r"러", r"지만")),
    "unit09_lesson2": (9, 2, "주말", "저는 집에서 쉴 거예요",
                       "여러 가지 계획을 말할 수 있다.", (r"거예요", r"ㅂ")),
}


def app_text(app):
    return "\n".join(str(element.value) for collection in
                     (app.markdown, app.caption, app.subheader, app.header) for element in collection)


def extract_context(session):
    prompt = build_context(session, "Tôi muốn xin một gợi ý.")
    return json.loads(prompt.split("APP_CONTEXT:\n", 1)[1].split("\n\nSTUDENT_INPUT:", 1)[0])


class CurriculumContentTests(unittest.TestCase):
    def test_original_topics_remain_and_all_fourteen_lessons_are_available(self):
        self.assertEqual(len(TOPICS), 19)
        self.assertEqual(len(TOPIC_BY_ID), len(TOPICS))
        for original in ("introduction", "weekend", "family", "food", "future"):
            self.assertIn(original, TOPIC_BY_ID)
            self.assertIsNone(TOPIC_BY_ID[original].unit_number)
        for topic_id, (unit, number, korean, title, goal, grammar_patterns) in LESSONS.items():
            with self.subTest(topic=topic_id):
                topic = TOPIC_BY_ID[topic_id]
                self.assertEqual(topic.unit_number, unit)
                self.assertEqual(topic.lesson_number, number)
                self.assertEqual(topic.korean, korean)
                self.assertEqual(topic.lesson_title, title)
                self.assertIn(goal, topic.learning_goals_ko)
                self.assertTrue(topic.unit_name)
                self.assertTrue(topic.learning_goals)
                self.assertEqual(len(topic.questions), 4)
                self.assertEqual(len(topic.vocabulary), 4)
                for level in LEVELS:
                    grammars = topic.grammars(level)
                    self.assertIn(len(grammars), (2, 3))
                    self.assertEqual(len({grammar.label for grammar in grammars}), len(grammars))
                    labels = " ; ".join(grammar.label for grammar in grammars)
                    for expected_pattern in grammar_patterns:
                        self.assertRegex(labels, expected_pattern)

    def test_groups_expose_each_lesson_once_with_a_stable_order(self):
        self.assertEqual(len(TOPIC_GROUPS), 12)
        self.assertEqual(len({group.id for group in TOPIC_GROUPS}), 12)
        curriculum_groups = [group for group in TOPIC_GROUPS if group.id.startswith("unit")]
        self.assertEqual([group.id for group in curriculum_groups], [f"unit{unit:02}" for unit in range(3, 10)])
        self.assertEqual([group.name for group in curriculum_groups], [
            "Trường học", "Bạn bè", "Quê hương", "Sinh hoạt ở trường", "Ẩm thực", "Sinh hoạt hằng ngày", "Cuối tuần",
        ])
        grouped_ids = [topic_id for group in TOPIC_GROUPS for topic_id in group.topic_ids]
        self.assertCountEqual(grouped_ids, TOPIC_BY_ID)
        self.assertEqual(len(grouped_ids), len(set(grouped_ids)))
        for unit, group in zip(range(3, 10), curriculum_groups):
            self.assertEqual(group.topic_ids, (f"unit{unit:02}_lesson1", f"unit{unit:02}_lesson2"))

    def test_each_curriculum_grammar_can_be_credited_for_its_example(self):
        for topic_id in LESSONS:
            topic = TOPIC_BY_ID[topic_id]
            for grammar in topic.grammars(LEVELS[0]):
                with self.subTest(topic=topic_id, grammar=grammar.label):
                    self.assertRegex(grammar.example, grammar.pattern)
                    self.assertIsNone(re.search(grammar.pattern, "한국어"))
                    self.assertIsNone(re.search(grammar.pattern, "Tôi học tiếng Hàn."))
                    session = LearningSession.new(topic_id, LEVELS[0])
                    updated = apply_response(session, grammar.example,
                                             feedback(grammar.example, matched_grammars=[grammar.label]))
                    self.assertIn(grammar.label, updated.matched_grammars)

    def test_distinct_go_meanings_and_question_functions_have_distinct_labels(self):
        for first, second in (("unit05_lesson2", "unit08_lesson2"), ("unit06_lesson2", "unit07_lesson2")):
            first_labels = {item.label for item in TOPIC_BY_ID[first].grammars(LEVELS[0])}
            second_labels = {item.label for item in TOPIC_BY_ID[second].grammars(LEVELS[0])}
            self.assertFalse(first_labels & second_labels)

    def test_grammar_patterns_cover_real_inflections_and_reject_unrelated_forms(self):
        cases = (
            ("unit03_lesson1", LEVELS[0], r"에 있습니다",
             ("도서관이 어디에 있습니까?",), ("공부가 재미있습니다.",)),
            ("unit03_lesson2", LEVELS[0], r"-습니까\? / -ㅂ니까\?",
             ("교실이 작습니까?",), ("날씨가 추우니까 집에 갑니다.", "그러니까 공부합니다.")),
            ("unit04_lesson1", LEVELS[0], r"에서 오다",
             ("어디에서 왔습니까?",), ("집에서 공부합니다.",)),
            ("unit06_lesson1", LEVELS[0], r"^에",
             ("저는 아홉 시에 학교에 갑니다.", "월요일에 한국어를 공부합니다.", "밤에 공부합니다.", "수업 시간에 질문합니다."),
             ("학교에 있습니다.", "도서관에서 공부합니다.")),
            ("unit06_lesson1", LEVELS[0], r"부터",
             ("아홉 시부터 열두 시까지예요.",), ("아홉 시에 만나요.",)),
            ("unit07_lesson1", LEVELS[0], r"^ㄹ",
             ("저는 하노이에 삽니다.", "김밥을 만듭니까?", "친구는 서울에 살아요.", "과일을 팔아요.", "그 이야기를 알아요."),
             ("저는 한국어를 배웁니다.", "학생이 앉아요.", "사과를 삽니다.", "식사는 맛있어요.")),
            ("unit08_lesson1", LEVELS[0], r"아/어요",
             ("친구를 만나요.", "저는 오늘 바빠요.", "저는 한국어를 배워요.", "김치가 매워요.", "사과를 사요.", "집에서 자요."),
             ("저는 학생이에요.", "저는 민수예요.")),
            ("unit08_lesson2", LEVELS[0], r"^ㄷ",
             ("학교까지 걸어요.", "음악을 들어요.", "친구에게 물어요.", "학교에 걸어가요."),
             ("음악을 듣어요.", "한국어를 배워요.", "김밥을 만들어요.", "일이 힘들어요.")),
            ("unit09_lesson1", LEVELS[0], r"러$",
             ("운동을 하러 공원에 가요.",), ("여러 가지 계획을 세워요.",)),
            ("unit09_lesson2", LEVELS[0], r"^ㅂ",
             ("겨울은 추워요.", "내일 더울 거예요.", "친구를 도와요.", "어제는 추웠어요.", "아름다운 공원이에요.", "날씨가 추우니까 집에 있어요."),
             ("날씨가 춥어요.", "밥을 먹어요.")),
            ("weekend", LEVELS[0], r"았/었어요",
             ("주말에 친구를 만났어요.", "주말이 어땠어요?"), ("주말에 친구를 만나요.",)),
            ("food", LEVELS[1], r"아/어서",
             ("요즘 바빠서 집에서 쉬어요.", "시장에 가서 사과를 사요."), ("집에서 먹어요.",)),
        )
        for topic_id, level, label_pattern, valid, unrelated in cases:
            grammar = next(item for item in TOPIC_BY_ID[topic_id].grammars(level)
                           if re.search(label_pattern, item.label))
            for text in valid:
                with self.subTest(topic=topic_id, grammar=grammar.label, example=text):
                    session = LearningSession.new(topic_id, level)
                    updated = apply_response(session, text, feedback(text, matched_grammars=[grammar.label]))
                    self.assertIn(grammar.label, updated.matched_grammars)
            for text in unrelated:
                with self.subTest(topic=topic_id, grammar=grammar.label, unrelated=text):
                    self.assertIsNone(re.search(grammar.pattern, text))


class CurriculumIntegrationTests(unittest.TestCase):
    def test_prompt_keeps_both_languages_and_all_targets_in_selected_scope(self):
        for topic_id in LESSONS:
            for level in LEVELS:
                with self.subTest(topic=topic_id, level=level):
                    topic = TOPIC_BY_ID[topic_id]
                    context = extract_context(LearningSession.new(topic_id, level))
                    serialized = json.dumps(context, ensure_ascii=False)
                    self.assertIn(topic.lesson_title, serialized)
                    for goal in topic.learning_goals + topic.learning_goals_ko:
                        self.assertIn(goal, serialized)
                    self.assertCountEqual([target["label"] for target in context["grammar_targets"]],
                                          [grammar.label for grammar in topic.grammars(level)])
                    for grammar in topic.grammars(level):
                        self.assertIn(grammar.label, context["grammar_allowlist"])

    def test_questions_commands_and_proposals_are_valid_sentence_turns(self):
        cases = (("unit03_lesson1", "도서관이 어디에 있습니까?"),
                 ("unit06_lesson2", "의자에 앉으십시오."),
                 ("unit07_lesson2", "같이 김밥을 먹읍시다."))
        for topic_id, text in cases:
            with self.subTest(topic=topic_id):
                session = LearningSession.new(topic_id, LEVELS[0])
                self.assertIsNone(submission_hint(session, text))
                updated = apply_response(session, text, feedback(text, matched_grammars=[]))
                self.assertEqual(updated.stage, Stage.SENTENCES)
                self.assertEqual(updated.sentences[0].original, text)
                self.assertEqual(updated.sentences[0].corrected, text)

    def test_greeting_and_word_export_identify_exact_lesson(self):
        for topic_id in ("unit03_lesson1", "unit03_lesson2", "unit09_lesson2"):
            with self.subTest(topic=topic_id):
                topic = TOPIC_BY_ID[topic_id]
                session = LearningSession.new(topic_id, LEVELS[0])
                greeting = session.messages[0].content
                self.assertIn(topic.lesson_title, greeting)
                self.assertIn(topic.learning_goals[0], greeting)
                # Câu hỏi dẫn dắt có thể có hai vế hỏi; bài nộp là một câu ví dụ.
                text = topic.grammars(LEVELS[0])[0].example
                session = apply_response(session, text, feedback(text, matched_grammars=[]))
                document = Document(BytesIO(export_session(session)))
                content = "\n".join(paragraph.text for paragraph in document.paragraphs)
                self.assertIn(topic.lesson_title, content)
                for goal in topic.learning_goals + topic.learning_goals_ko:
                    self.assertIn(goal, content)
                for grammar in topic.grammars(LEVELS[0]):
                    self.assertIn(grammar.label, content)


class CurriculumAppTests(unittest.TestCase):
    def setUp(self):
        environment = patch.dict("os.environ", {"GEMINI_API_KEY": "owner-curriculum-test-key", "GOOGLE_API_KEY": ""})
        environment.start()
        self.addCleanup(environment.stop)
        local_config = patch("settings.dotenv_values", return_value={})
        local_config.start()
        self.addCleanup(local_config.stop)

    def open_app(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=25).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.text_input), 0)
        return app

    def test_switching_group_lesson_and_level_resets_progress_and_keeps_key(self):
        app = self.open_app()
        with patch("gemini_service.get_tutor_response", side_effect=lambda session, text, key, model: feedback(text)):
            app.chat_input[0].set_value("저는 민수예요.").run()
        previous_id = app.session_state.lesson.id
        app.selectbox("selected_topic_group").set_value("unit03").run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state.lesson.topic_id, "unit03_lesson1")
        self.assertNotEqual(app.session_state.lesson.id, previous_id)
        self.assertFalse(app.session_state.lesson.sentences)
        previous_id = app.session_state.lesson.id
        app.selectbox("selected_curriculum_lesson").set_value("unit03_lesson2").run()
        self.assertEqual(app.session_state.lesson.topic_id, "unit03_lesson2")
        self.assertNotEqual(app.session_state.lesson.id, previous_id)
        previous_id = app.session_state.lesson.id
        app.selectbox("selected_level").set_value(LEVELS[1]).run()
        self.assertEqual(app.session_state.lesson.topic_id, "unit03_lesson2")
        self.assertEqual(app.session_state.lesson.level, LEVELS[1])
        self.assertNotEqual(app.session_state.lesson.id, previous_id)
        self.assertFalse(app.chat_input[0].disabled)
        self.assertNotIn("gemini_api_key", app.session_state)
        app.selectbox("selected_topic_group").set_value("unit09").run()
        self.assertEqual(app.session_state.lesson.topic_id, "unit09_lesson1")
        self.assertFalse(app.exception)
        app.selectbox("selected_topic_group").set_value("food").run()
        self.assertEqual(app.session_state.lesson.topic_id, "food")
        self.assertNotIn("selected_curriculum_lesson", [widget.key for widget in app.selectbox])

    def test_all_curriculum_lessons_render_their_own_goals_and_dynamic_checklist(self):
        app = self.open_app()
        for unit in range(3, 10):
            app.selectbox("selected_topic_group").set_value(f"unit{unit:02}").run()
            for lesson_number in (1, 2):
                topic_id = f"unit{unit:02}_lesson{lesson_number}"
                with self.subTest(topic=topic_id):
                    app.selectbox("selected_curriculum_lesson").set_value(topic_id).run()
                    self.assertFalse(app.exception)
                    self.assertEqual(app.session_state.lesson.topic_id, topic_id)
                    topic = TOPIC_BY_ID[topic_id]
                    content = app_text(app)
                    self.assertIn(topic.lesson_title, content)
                    self.assertIn(topic.learning_goals[0], content)
                    checklist = [item.value for item in app.markdown if 'class="grammar-item"' in item.value]
                    self.assertEqual(len(checklist), len(topic.grammars(LEVELS[0])))
                    self.assertEqual(len(app.button), 1)


if __name__ == "__main__":
    unittest.main()
