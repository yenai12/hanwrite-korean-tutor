import unittest
import unicodedata
from html.parser import HTMLParser
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from docx import Document

from assessment import total_score
from authorship import grounded_concerns, review_authorship, sentence_spans
from exporter import export_session
from gemini_service import get_tutor_response
from level_review import known_level_concerns, review_levels
from models import AuthorshipConcern, LevelConcern, StrengthHighlight, TutorReference, WritingError
from rendering import character_counts, highlight_review, review_parts, sentence_count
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

    def test_positive_highlights_coalesce_and_suppress_under_warnings(self):
        adjacent_text = "저는 김밥을 좋아해요."
        adjacent_positives = [
            StrengthHighlight(quote="저는 ", reason="Chủ ngữ đúng."),
            StrengthHighlight(quote="김밥을 ", reason="Tân ngữ đúng."),
            StrengthHighlight(quote="김밥을 좋아해요.", reason="Vị ngữ đúng."),
        ]
        parts = list(review_parts(adjacent_text, positives=adjacent_positives))
        self.assertEqual(parts, [(adjacent_text, frozenset({"good-part"}))])
        html = highlight_review(adjacent_text, positives=adjacent_positives)
        self.assertEqual(html, f'<mark class="good-part">{adjacent_text}</mark>')

        error_text = "저는 학생 이에요 공부해요. 김밥을 좋아해요."
        error_parts = list(review_parts(
            error_text,
            errors=[spelling()],
            positives=[StrengthHighlight(quote="저는 학생 이에요 공부해요.", reason="Có chủ ngữ và vị ngữ rõ.")],
        ))
        self.assertEqual(error_parts, [
            ("저는 ", frozenset({"good-part"})),
            ("학생 이에요", frozenset({"language-error"})),
            (" 공부해요.", frozenset({"good-part"})),
            (" 김밥을 좋아해요.", frozenset()),
        ])
        self.assertEqual(
            highlight_review(
                error_text,
                errors=[spelling()],
                positives=[StrengthHighlight(quote="저는 학생 이에요 공부해요.", reason="Có chủ ngữ và vị ngữ rõ.")],
            ),
            '<mark class="good-part">저는 </mark><mark class="language-error">학생 이에요</mark>'
            '<mark class="good-part"> 공부해요.</mark> 김밥을 좋아해요.',
        )

        level_text = "비가 오더라도 가요."
        level_parts = list(review_parts(
            level_text,
            levels=known_level_concerns(level_text),
            positives=[StrengthHighlight(quote=level_text, reason="Câu trọn vẹn.")],
        ))
        self.assertEqual(level_parts, [
            ("비가 오", frozenset({"good-part"})),
            ("더라도", frozenset({"above-level"})),
            (" 가요.", frozenset({"good-part"})),
        ])

        ai_text = "AI 언어 모델로서 저는 가요."
        concern = AuthorshipConcern(quote=ai_text, basis="Dấu vết công cụ AI",
                                    evidence="AI 언어 모델로서", reason="Cần xem lại.")
        ai_parts = list(review_parts(
            ai_text,
            concerns=[concern],
            positives=[StrengthHighlight(quote="저는 가요.", reason="Đúng cấu trúc.")],
        ))
        self.assertEqual(ai_parts, [(ai_text, frozenset({"ai-suspect"}))])

    def test_character_counts_normalizes_nfc_and_sentence_count_handles_decimals(self):
        nfd = unicodedata.normalize("NFD", "저는 학생이에요.\n")
        self.assertEqual(character_counts(nfd), (10, 8))
        self.assertEqual(sentence_count("저는 3.5시간 공부해요. 친구는 1.2km 걸어요."), 2)
        self.assertEqual(sentence_count("하루에 3.5시간씩 한국어를 공부해요."), 1)

    def test_level_review_preserves_overlapping_kinds_and_refines_patterns(self):
        vocab_proposal = LevelConcern(
            quote="섭취하더라도", kind="Từ vựng", label="섭취",
            scope="Ngoài phạm vi Sơ cấp/TOPIK I", reason="Từ khó.", simpler_alternative="먹더라도",
        )
        updated_vocab = review_levels("섭취하더라도", [vocab_proposal])
        self.assertEqual([(item.kind, item.label) for item in updated_vocab], [("Từ vựng", "섭취"), ("Ngữ pháp", "-더라도")])
        self.assertEqual(updated_vocab[0].simpler_alternative, "먹더라도")
        self.assertNotEqual(updated_vocab[1].simpler_alternative, "먹더라도")

        grammar_proposal = LevelConcern(
            quote="더라도", kind="Ngữ pháp", label="-더라도",
            scope="Ngoài phạm vi Sơ cấp/TOPIK I", reason="Ngữ pháp khó.", simpler_alternative="먹어요",
        )
        updated_grammar = review_levels("섭취하더라도", [grammar_proposal])
        self.assertEqual([(item.kind, item.label) for item in updated_grammar], [("Từ vựng", "섭취"), ("Ngữ pháp", "-더라도")])
        self.assertEqual(updated_grammar[1].simpler_alternative, "먹어요")
        self.assertIn("먹다", updated_grammar[0].simpler_alternative)

        self.assertEqual(review_levels("시원하게 부는 바람에 기분이 좋아요.", []), [])
        for beginner_text in (
            "좋아해서 자주 먹습니다.",
            "주말에 영화를 보고 친구를 만날 겁니다.",
            "같이 갈까요? 학교에 가요.",
            "우리는 같은 편이에요.",
            "이제 그만해요.",
        ):
            with self.subTest(beginner_text=beginner_text):
                self.assertEqual(review_levels(beginner_text, []), [])
        for text, expected_label in (
            ("그러므로 학교에 가요.", "-(으)므로"),
            ("열심히 공부하므로 잘해요.", "-(으)므로"),
            ("매일 연습한 셈이다.", "-는 셈이다"),
            ("한국어를 배우고자, 매일 공부해요.", "-고자"),
            ("한국어 숙제를 하느라고 늦게 잤어요.", "-느라고"),
            ("이 책은 초보자도 읽을 만합니다.", "-(으)ㄹ 만하다"),
            ("이번 주말에 부산에 갈까 해요.", "-(으)ㄹ까 하다"),
            ("매일 복습하는 것은 좋은 습관이라고 할 수 있습니다.", "-(으)ㄴ/는다고 할 수 있다"),
        ):
            with self.subTest(text=text):
                labels = [item.label for item in review_levels(text, [])]
                self.assertIn(expected_label, labels)

    def test_authorship_confession_non_triggers_decimals_and_prior_student_original(self):
        source = "저는 김밥을 좋아해요."
        concern = AuthorshipConcern(quote=source, basis="Học sinh tự khai dùng AI", evidence="dùng AI", reason="Cần xem lại.")
        self.assertEqual(
            len(grounded_concerns(source, [concern], [], ["Em dùng AI viết câu này vì em không biết viết tiếng Hàn."])),
            1,
        )
        self.assertEqual(
            len(grounded_concerns(source, [concern], [], ["Em dùng AI để change vài từ."])),
            1,
        )
        for evidence, message in (
            ("nội dung AI", "Em xem nội dung AI."),
            ("nội dung AI", "Em xem nội dung AI gợi ý rồi tự viết."),
            ("noi dung AI", "Em doc noi dung AI thoi."),
            ("change", "Em chỉ change từ này với gợi ý AI."),
            ("dùng AI", "Em không dùng AI để change bài."),
        ):
            with self.subTest(message=message):
                item = concern.model_copy(update={"evidence": evidence})
                self.assertEqual(grounded_concerns(source, [item], [], [message]), [])

        decimal_text = "저는 하루에 3.5시간 공부해요. 친구는 2.5시간 운동해요."
        self.assertEqual(
            [decimal_text[start:end] for start, end in sentence_spans(decimal_text)],
            ["저는 하루에 3.5시간 공부해요.", "친구는 2.5시간 운동해요."],
        )

        long_sentence = "저는 한국어를 공부하고 친구들과 이야기하면서 매일 새로운 단어를 배우고 학교생활에 대해서도 글을 써요."
        prior_ref = TutorReference(
            text="다른 모범 문장입니다. " + long_sentence,
            student_original=long_sentence,
            corrected="수정한 다른 문장입니다.",
        )
        self.assertEqual(review_authorship(long_sentence, [], [prior_ref], []), [])
        reused_concern = AuthorshipConcern(
            quote=long_sentence, basis="Trùng bài tham khảo của gia sư",
            evidence=long_sentence, reason="Trùng.",
        )
        self.assertEqual(grounded_concerns(long_sentence, [reused_concern], [prior_ref], []), [])


if __name__ == "__main__":
    unittest.main()
