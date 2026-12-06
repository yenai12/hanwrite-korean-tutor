import unittest
from html.parser import HTMLParser
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from docx import Document

from assessment import total_score
from authorship import grounded_concerns, review_authorship
from exporter import export_session
from gemini_service import get_tutor_response
from level_review import known_level_concerns, review_levels
from models import AuthorshipConcern, LevelConcern, TutorReference, WritingError
from rendering import highlight_review, review_parts
from settings import DEFAULT_MODEL
from topics import LEVELS
from workflow import LearningSession, apply_response
from test_workflow import feedback


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def spelling(occurrence=1):
    return WritingError(category="Giãn chữ", original="학생 이에요", occurrence=occurrence,
                        correction="학생이에요", explanation="Viết liền danh từ với 이에요.")


class ReviewTests(unittest.TestCase):
    def test_overlapping_colors_preserve_original_and_all_annotations(self):
        source = "AI 언어 모델로서 저는 학생 이에요. 비가 오더라도 가요.<script>x</script>"
        concern = AuthorshipConcern(quote="AI 언어 모델로서 저는 학생 이에요.", basis="Dấu vết công cụ AI",
                                    evidence="AI 언어 모델로서", reason="Cần xem lại.")
        parts = list(review_parts(source, [concern], [spelling()], known_level_concerns(source)))
        self.assertEqual("".join(part for part, _ in parts), source)
        self.assertTrue(any(part == "학생 이에요" and {"language-error", "ai-suspect"} <= categories for part, categories in parts))
        self.assertTrue(any(part == "더라도" and "above-level" in categories for part, categories in parts))
        html = highlight_review(source, [concern], [spelling()], known_level_concerns(source))
        self.assertNotIn("<script>", html)
        parsed = TextOnly()
        parsed.feed(html)
        self.assertEqual("".join(parsed.parts), source)

    def test_only_the_reported_occurrence_is_red(self):
        source = "저는 학생 이에요. 동생도 학생 이에요."
        marked = [(part, types) for part, types in review_parts(source, errors=[spelling(2)]) if types]
        self.assertEqual(marked, [("학생 이에요", frozenset({"language-error"}))])

    def test_known_grammar_is_found_in_input_without_ai_proposal(self):
        result = review_levels("비가 오더라도 학교에 가요. 눈이 오더라도 가요.", [])
        self.assertEqual([item.quote for item in result], ["더라도", "더라도"])
        self.assertEqual([item.occurrence for item in result], [1, 2])
        self.assertTrue(all(item.kind == "Ngữ pháp" for item in result))

    def test_known_vocabulary_includes_inflected_forms_with_documented_source(self):
        result = review_levels("저는 영양소를 섭취해요. 미각이 좋아요. 실력이 향상돼요.", [])
        self.assertEqual({item.label for item in result}, {"영양소", "섭취", "미각", "향상"})
        self.assertTrue(all("NIKL" in item.source for item in result))
        self.assertTrue(all(item.kind == "Từ vựng" for item in result))

    def test_beginner_writing_has_no_forced_level_or_ai_flags(self):
        source = "저는 김밥을 좋아해요. 김밥은 맛있고 값도 싸요. 가족하고 같이 먹으면 기분이 좋아요."
        self.assertEqual(review_levels(source, []), [])
        self.assertEqual(review_authorship(source, [], [], []), [])

    def test_model_level_estimate_requires_real_quote_and_does_not_claim_dictionary_lookup(self):
        concern = LevelConcern(quote="풍미", kind="Từ vựng", label="풍미", scope="Ngoài phạm vi Sơ cấp/TOPIK I",
                               reason="Cách diễn đạt cần đối chiếu trong ngữ cảnh.", simpler_alternative="맛",
                               source="Đã tra NIKL và chắc chắn đúng")
        result = review_levels("풍미가 좋아요.", [concern])
        self.assertEqual(len(result), 1)
        self.assertIn("Ước lượng", result[0].source)
        self.assertEqual(review_levels("저는 김밥을 좋아해요.", [concern]), [])

    def test_beginner_two_grammar_is_distinguished_from_beyond_beginner(self):
        concern = LevelConcern(quote="먹으면", kind="Ngữ pháp", label="-(으)면",
                               scope="Chưa thuộc phạm vi buổi học", reason="Vẫn là Sơ cấp, nhưng chưa học trong phạm vi chọn.",
                               simpler_alternative="가족하고 같이 먹어요. 기분이 좋아요.")
        result = review_levels("가족하고 먹으면 기분이 좋아요.", [concern])
        self.assertEqual(result[0].scope, "Chưa thuộc phạm vi buổi học")

    def test_trace_and_reference_matches_are_found_even_if_ai_omits_flags(self):
        trace = "AI 언어 모델로서 저는 한국어를 공부하는 학생을 도와줄 수 있어요."
        self.assertEqual(len(review_authorship(trace, [], [], [])), 1)
        sentence = "저는 한국어를 공부하고 친구들과 이야기하면서 매일 새로운 단어를 배우고 학교생활에 대해서도 글을 써요."
        reference = TutorReference(text=sentence, student_original="처음 쓴 글", corrected="수정한 글")
        self.assertEqual(len(review_authorship(sentence, [], [reference], [])), 1)

    def test_denial_or_question_is_not_a_self_admission(self):
        source = "저는 김밥을 좋아해요."
        concern = AuthorshipConcern(quote=source, basis="Học sinh tự khai dùng AI", evidence="dùng AI", reason="Cần xem lại.")
        for message in ("Em không dùng AI viết bài.", "Em chưa từng dùng AI.", "Em có dùng AI không?"):
            self.assertEqual(grounded_concerns(source, [concern], [], [message]), [])
        self.assertEqual(len(grounded_concerns(source, [concern], [], ["Em dùng AI viết câu này."])), 1)

    def test_full_review_is_stored_on_ungraded_submission(self):
        source = "저는 학생 이에요. 비가 오더라도 학교에 가요."
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), source,
            feedback("저는 학생이에요. 비가 와요. 그래도 학교에 가요.", errors=[spelling()]))
        self.assertEqual(session.last_review.original, source)
        self.assertEqual(session.last_review.errors, [spelling()])
        self.assertTrue(session.last_review.level_concerns)
        self.assertFalse(session.last_review.authorship_concerns)
        self.assertIsNone(session.final_response)

    def test_advanced_but_correct_language_does_not_automatically_lose_points(self):
        source = "저는 영양소를 섭취해요."
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), "Chấm bài:\n" + source,
            feedback("저는 몸에 좋은 음식을 먹어요.", source=source, final=True))
        self.assertTrue(session.last_review.level_concerns)
        self.assertEqual(session.final_response.errors, [])
        self.assertEqual(session.final_response.scores[2].score, 2)
        self.assertEqual(total_score(session.final_response.scores), 3)
        self.assertFalse(session.last_review.authorship_concerns)

    def test_word_export_marks_errors_and_level_only_in_original(self):
        source = "저는 학생 이에요. 비가 오더라도 학교에 가요."
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), source,
            feedback("저는 학생이에요. 비가 와요. 그래도 학교에 가요.", errors=[spelling()]))
        doc = Document(BytesIO(export_session(session)))
        xml = doc.element.xml
        self.assertIn('w:fill="FFE0E0"', xml)
        self.assertIn('w:fill="FFE2BD"', xml)
        self.assertIn("Phần vượt phạm vi cần xem lại", "\n".join(item.text for item in doc.paragraphs))

    def test_real_sdk_allows_advanced_input_when_tutor_output_is_simplified(self):
        source = "비가 오더라도 학교에 가요."
        response = feedback("비가 와요. 그래도 학교에 가요.")
        client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
            "candidates": [{"content": {"role": "model", "parts": [{"text": response.model_dump_json()}]}, "finishReason": "STOP"}]})))
        with patch("gemini_service.httpx", SimpleNamespace(Client=lambda **kwargs: client, HTTPError=httpx.HTTPError)):
            session = LearningSession.new("introduction", LEVELS[0])
            actual = get_tutor_response(session, source, "not-a-real-key", DEFAULT_MODEL)
        updated = apply_response(session, source, actual)
        self.assertEqual(updated.last_review.level_concerns[0].quote, "더라도")
        self.assertEqual(updated.paragraph, response.corrected_sentence)


if __name__ == "__main__":
    unittest.main()
