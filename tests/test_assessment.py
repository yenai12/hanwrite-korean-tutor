import unittest
from io import BytesIO

from docx import Document
from docx.enum.text import WD_COLOR_INDEX

from assessment import calculate_scores, deduction_rows, total_score
from authorship import grounded_concerns
from exporter import export_session
from models import (AuthorshipConcern, ConnectorUse, CriterionScore, IdeaEvidence, QuestionReview,
                    TaskRelevance, TutorReference, TutorResponse, WritingError)
from prompts import build_context
from rendering import highlight_suspicions
from topics import LEVELS
from workflow import LearningSession, ResponseContractError, Stage, apply_response, upgrade_session
from test_workflow import PARAGRAPH, SENTENCES, feedback


def off_topic():
    return feedback("", accepted=False, task_relevance=TaskRelevance(
        on_topic=False, reason="Đề yêu cầu giới thiệu bản thân nhưng bài chỉ kể cách nấu ăn."),
        strengths=[], vocab_expansion=[], synonyms_antonyms=[])


def points(response, source=PARAGRAPH, questions=None):
    return {item.criterion: item.score for item in calculate_scores(source, response, questions or ["Giới thiệu bản thân."])}


class RubricTests(unittest.TestCase):
    def test_off_topic_stops_without_zero_score_and_keeps_existing_draft(self):
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), SENTENCES[0], feedback())
        updated = apply_response(session, "Chấm bài:\n김밥을 만들어요.", off_topic())
        self.assertEqual(updated.student_draft, SENTENCES[0])
        self.assertEqual(updated.stage, Stage.ASSEMBLY)
        self.assertEqual(updated.final_response.scores, [])
        self.assertIsNone(updated.final_response.assessment)
        self.assertEqual(updated.final_original, "김밥을 만들어요.")
        self.assertIn("Dừng chấm", updated.messages[-1].content)

    def test_off_topic_cannot_smuggle_scores_or_corrections_past_gate(self):
        session = LearningSession.new("introduction", LEVELS[0])
        for change in ({"accepted": True}, {"corrected_sentence": "김밥을 만들어요."},
                       {"assessment": feedback(PARAGRAPH, final=True).assessment},
                       {"scores": [CriterionScore(criterion="Nội dung", score=0, comment="Sai đề.")]}):
            with self.subTest(change=change), self.assertRaises(ResponseContractError):
                apply_response(session, "Chấm bài:\n김밥을 만들어요.", off_topic().model_copy(update=change))
        self.assertFalse(session.sentences)

    def test_final_grading_requires_explicit_relevance_check(self):
        with self.assertRaises(ResponseContractError):
            apply_response(LearningSession.new("introduction", LEVELS[0]), "Chấm bài:\n" + PARAGRAPH,
                           feedback(PARAGRAPH, final=True, task_relevance=None))
        with self.assertRaises(ResponseContractError):
            apply_response(LearningSession.new("introduction", LEVELS[0]), SENTENCES[0],
                           feedback(task_relevance=None))

    def test_all_content_bands_have_exact_teacher_ranges(self):
        cases = [("Không phong phú", 0), ("Không phong phú", .2), ("Không phong phú lắm", .3),
                 ("Không phong phú lắm", .7), ("Phong phú", .8), ("Phong phú", 1.2), ("Rất phong phú", 2)]
        for band, score in cases:
            with self.subTest(band=band, score=score):
                response = feedback(PARAGRAPH, final=True)
                response.assessment.content.band, response.assessment.content.score = band, score
                response.assessment.content.questions[0].ideas = [
                    IdeaEvidence(quote=text, description=f"Ý {index}") for index, text in enumerate(SENTENCES[:3])]
                # Câu thứ ba có thêm 그리고 trong bài nhưng cụm gốc vẫn có thật.
                self.assertEqual(points(response)["Nội dung"], score)

    def test_very_rich_needs_three_distinct_ideas_for_every_question(self):
        response = feedback(PARAGRAPH, final=True)
        response.assessment.content.band, response.assessment.content.score = "Rất phong phú", 2
        with self.assertRaises(ValueError):
            points(response)
        ideas = [IdeaEvidence(quote=text, description=f"Ý {index}") for index, text in enumerate(SENTENCES[:3])]
        response.assessment.content.questions = [QuestionReview(question_number=1, ideas=ideas),
                                                QuestionReview(question_number=2, ideas=ideas[:2])]
        with self.assertRaises(ValueError):
            points(response, questions=["Câu hỏi 1", "Câu hỏi 2"])

    def test_repeated_ideas_or_missing_questions_do_not_inflate_content(self):
        response = feedback(PARAGRAPH, final=True)
        response.assessment.content.questions[0].ideas *= 2
        with self.assertRaises(ValueError):
            points(response)
        with self.assertRaises(ValueError):
            points(feedback(PARAGRAPH, final=True), questions=["Tên?", "Nơi sống?"])

    def test_out_of_band_content_score_is_rejected(self):
        response = feedback(PARAGRAPH, final=True)
        response.assessment.content.score = 1.3
        with self.assertRaises(ValueError):
            points(response)

    def test_connector_threshold_is_ninety_percent_and_requires_coherence(self):
        source = " ".join(["그리고 저는 공부해요."] * 10)
        response = feedback(source, final=True)
        response.assessment.cohesion.connectors[-1].appropriate = False
        self.assertEqual(points(response, source)["Liên kết"], 1)
        response.assessment.cohesion.connectors[-2].appropriate = False
        self.assertEqual(points(response, source)["Liên kết"], .5)
        response.assessment.cohesion.coherent = False
        self.assertEqual(points(response, source)["Liên kết"], .5)
        self.assertEqual(points(feedback(SENTENCES[0], final=True), SENTENCES[0])["Liên kết"], 0)

    def test_invented_or_double_counted_connector_is_rejected(self):
        response = feedback(PARAGRAPH, final=True)
        response.assessment.cohesion.connectors *= 2
        with self.assertRaises(ValueError):
            points(response)
        response.assessment.cohesion.connectors = []
        with self.assertRaises(ValueError):
            points(response)
        response = feedback(PARAGRAPH, final=True)
        response.assessment.cohesion.connectors[0].quote = "하지만"
        with self.assertRaises(ValueError):
            points(response)

    def test_accuracy_deducts_per_word_and_per_grammar_context_error(self):
        source = "저는 학생 이에요. 사과아 먹어요. 학교를 가요."
        errors = [WritingError(category=category, original=quote, correction="수정", explanation="Giải thích.")
                  for category, quote in [("Giãn chữ", "학생 이에요"), ("Từ vựng", "사과아"), ("Ngữ cảnh", "학교를")]]
        self.assertEqual(points(feedback(source, final=True, errors=errors), source)["Độ chính xác"], 1.6)
        self.assertEqual(points(feedback(source, final=True), source)["Độ chính xác"], 2)

    def test_same_error_is_not_deducted_twice_but_repeated_occurrences_count(self):
        source = "사과아 좋아해요. 사과아 먹어요."
        error = WritingError(category="Chính tả", original="사과아", correction="사과", explanation="Thừa 아.")
        duplicate = error.model_copy()
        response = feedback(source, final=True, errors=[error, duplicate])
        self.assertEqual(points(response, source)["Độ chính xác"], 1.9)
        response.errors[1] = error.model_copy(update={"occurrence": 2})
        self.assertEqual(points(response, source)["Độ chính xác"], 1.8)
        response.errors = [error, error.model_copy(update={"category": "Ngữ pháp"})]
        self.assertEqual(points(response, source)["Độ chính xác"], 1.8)

    def test_accuracy_is_floored_at_zero_and_errors_must_be_grounded(self):
        source = " ".join(f"오류{index}번" for index in range(25))
        errors = [WritingError(category="Chính tả", original=f"오류{index}번", correction="수정", explanation="Sai từ.") for index in range(25)]
        self.assertEqual(points(feedback(source, final=True, errors=errors), source)["Độ chính xác"], 0)
        with self.assertRaises(ValueError):
            deduction_rows(source, [errors[0].model_copy(update={"original": "Không có trong bài"})])

    def test_total_is_computed_by_python_even_if_ai_supplies_a_fake_score(self):
        response = feedback(PARAGRAPH, final=True, scores=[CriterionScore(criterion="Nội dung", score=0, comment="Điểm giả.")])
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), "Chấm bài:\n" + PARAGRAPH, response)
        self.assertEqual(total_score(session.final_response.scores), 4.0)
        self.assertEqual(len(session.final_response.scores), 3)

    def test_rich_content_reaches_two_and_total_five_in_word(self):
        response = feedback(PARAGRAPH, final=True)
        response.assessment.content.band, response.assessment.content.score = "Rất phong phú", 2
        response.assessment.content.questions[0].ideas = [
            IdeaEvidence(quote=text, description=f"Ý {index}") for index, text in enumerate(SENTENCES[:3])]
        response = TutorResponse.model_validate_json(response.model_dump_json())
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), "Chấm bài:\n" + PARAGRAPH, response)
        self.assertEqual(session.final_response.scores[0].score, 2)
        self.assertEqual(total_score(session.final_response.scores), 5)
        doc = Document(BytesIO(export_session(session)))
        self.assertIn("Tổng điểm: 5,0/5.", [item.text for item in doc.paragraphs])
        self.assertEqual(doc.tables[0].rows[1].cells[1].text, "2,0/2,0")

    def test_existing_top_band_grade_upgrades_to_two_without_losing_writing(self):
        session = LearningSession.new("introduction", LEVELS[0])
        response = feedback(PARAGRAPH, final=True)
        response.assessment.content.band, response.assessment.content.score = "Rất phong phú", 1.5
        response.assessment.content.questions[0].ideas = [
            IdeaEvidence(quote=text, description=f"Ý {index}") for index, text in enumerate(SENTENCES[:3])]
        # Mô phỏng phiên đã chấm bằng rubric cũ, trước khi nạp mã mới.
        session.final_response, session.final_original, session.stage = response, PARAGRAPH, Stage.SUMMARY
        upgraded = upgrade_session(session)
        self.assertEqual(upgraded.final_original, PARAGRAPH)
        self.assertEqual(upgraded.paragraph, PARAGRAPH)
        self.assertEqual(upgraded.final_response.assessment.content.score, 2)
        self.assertEqual(total_score(upgraded.final_response.scores), 5)

    def test_assignment_does_not_change_with_follow_up_question(self):
        session = LearningSession.new("introduction", LEVELS[0], assignment_prompt="Bạn tên gì?\nBạn sống ở đâu?")
        session.current_question = "Bạn thích món gì?"
        context = build_context(session, "chấm bài")
        self.assertIn('"assignment_questions": ["Bạn tên gì?", "Bạn sống ở đâu?"]', context)
        self.assertIn('"current_question": "Bạn thích món gì?"', context)

    def test_old_assessment_is_cleared_without_removing_writing(self):
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), "Chấm bài:\n" + PARAGRAPH, feedback(PARAGRAPH, final=True))
        session.final_response.task_relevance = None
        upgraded = upgrade_session(session)
        self.assertIsNone(upgraded.final_response)
        self.assertEqual(upgraded.student_draft, PARAGRAPH)

    def test_off_topic_word_export_has_no_score_or_corrected_old_draft(self):
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), "Chấm bài:\n김밥을 만들어요.", off_topic())
        doc = Document(BytesIO(export_session(session)))
        text = "\n".join(item.text for item in doc.paragraphs)
        self.assertIn("Dừng chấm", text)
        self.assertIn("김밥을 만들어요.", text)
        self.assertNotIn("Tổng điểm", text)
        self.assertNotIn("Bản đã sửa", text)

    def test_non_connector_korean_clauses_do_not_trigger_missing_connector_error(self):
        non_connectors = (
            "저는 그림을 그리고 싶어요.",
            "친구를 따라서 갔어요.",
            "공부하는 반면에 동생은 놀아요.",
            "그러면 안 돼요.",
        )
        for sentence in non_connectors:
            with self.subTest(sentence=sentence):
                response = feedback(sentence, final=True)
                response.assessment.cohesion.connectors = []
                self.assertEqual(points(response, sentence)["Liên kết"], 0.0)
        combined = " ".join(non_connectors)
        response = feedback(combined, final=True)
        response.assessment.cohesion.connectors = []
        self.assertEqual(points(response, combined)["Liên kết"], 0.0)

    def test_overlapping_or_nested_idea_evidence_cannot_inflate_very_rich_band(self):
        source = "저는 민수예요. 하노이에 살아요."
        for ideas in (
            [IdeaEvidence(quote="저는 민수예요.", description="Ý 1"),
             IdeaEvidence(quote="저는", description="Ý 2"),
             IdeaEvidence(quote="민수예요.", description="Ý 3")],
            [IdeaEvidence(quote="저는 민수", description="Ý 1"),
             IdeaEvidence(quote="민수예요.", description="Ý 2"),
             IdeaEvidence(quote="하노이에 살아요.", description="Ý 3")],
        ):
            with self.subTest(quotes=[item.quote for item in ideas]):
                response = feedback(source, final=True)
                response.assessment.content.band = "Rất phong phú"
                response.assessment.content.score = 2.0
                response.assessment.content.questions = [QuestionReview(question_number=1, ideas=ideas)]
                with self.assertRaises(ValueError):
                    points(response, source)

    def test_overlapping_connector_use_spans_are_rejected(self):
        source = "예를 들면 저는 김밥을 좋아해요."
        for pair in (("예를 들면", "들면"), ("예를", "예를 들면")):
            with self.subTest(pair=pair):
                response = feedback(source, final=True)
                response.assessment.cohesion.connectors = [
                    ConnectorUse(quote=pair[0], occurrence=1, appropriate=True, explanation="Liên từ 1."),
                    ConnectorUse(quote=pair[1], occurrence=1, appropriate=True, explanation="Liên từ 2."),
                ]
                with self.assertRaises(ValueError):
                    points(response, source)

    def test_empty_questions_list_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_scores(PARAGRAPH, feedback(PARAGRAPH, final=True), [])


class AuthorshipTests(unittest.TestCase):
    def test_only_full_grounded_sentence_can_be_flagged_and_html_is_escaped(self):
        sentence = "AI 언어 모델로서 저는 한국어를 공부하는 학생을 도와줄 수 있어요."
        concern = AuthorshipConcern(quote=sentence, basis="Dấu vết công cụ AI", evidence="AI 언어 모델로서",
                                    reason="Có dấu vết công cụ; cần trao đổi thêm.")
        source = sentence + " 저는 학생이에요.<script>x</script>"
        grounded = grounded_concerns(source, [concern, concern.model_copy(update={"quote": "저는 학생이에요."})], [], [])
        self.assertEqual(len(grounded), 1)
        html = highlight_suspicions(source, grounded)
        self.assertEqual(html.count('<mark class="ai-suspect">'), 1)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("<del>", html)
        self.assertNotIn("<ins>", html)

    def test_correct_student_text_is_not_flagged_even_if_in_ai_reference(self):
        sentence = "저는 한국어를 공부하고 친구들과 이야기하면서 매일 새로운 단어를 배우고 학교생활에 대해서도 글을 써요."
        reference = TutorReference(text=sentence, student_original="원래 글", corrected=sentence)
        concern = AuthorshipConcern(quote=sentence, basis="Trùng bài tham khảo của gia sư", evidence=sentence, reason="Trùng câu.")
        self.assertEqual(grounded_concerns(sentence, [concern], [reference], []), [])
        reference.corrected = "수정한 원래 글"
        self.assertEqual(len(grounded_concerns(sentence, [concern], [reference], [])), 1)

    def test_unsupported_style_claim_and_partial_quote_are_not_highlighted(self):
        sentence = "저는 한국어를 아주 잘해요."
        concern = AuthorshipConcern(quote=sentence, basis="Học sinh tự khai dùng AI", evidence="Văn hay, không có lỗi.", reason="Văn hay.")
        self.assertEqual(grounded_concerns(sentence, [concern], [], []), [])
        concern.quote = "한국어를 아주 잘해요."
        self.assertEqual(grounded_concerns(sentence, [concern], [], ["Em dùng AI viết câu này."]), [])

    def test_yellow_flags_do_not_change_rubric_score_and_are_exported_as_native_highlight(self):
        source = "AI 언어 모델로서 저는 한국어를 공부하는 학생을 도와줄 수 있어요."
        concern = AuthorshipConcern(quote=source, basis="Dấu vết công cụ AI", evidence="AI 언어 모델로서", reason="Cần trao đổi, chưa xác định tác giả.")
        response = feedback(source, final=True, authorship_concerns=[concern])
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), "Chấm bài:\n" + source, response)
        self.assertEqual(total_score(session.final_response.scores), 3.0)
        doc = Document(BytesIO(export_session(session)))
        highlighted = [run.text for paragraph in doc.paragraphs for run in paragraph.runs if run.font.highlight_color == WD_COLOR_INDEX.YELLOW]
        self.assertEqual(highlighted, [source])


if __name__ == "__main__":
    unittest.main()
