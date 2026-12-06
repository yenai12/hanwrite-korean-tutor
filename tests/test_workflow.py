import json
import unittest
from io import BytesIO
from zipfile import ZipFile

from docx import Document

from exporter import export_session
from models import (CohesionReview, ConnectorUse, ContentReview, IdeaEvidence, OutlineItem, QuestionReview,
                    RubricAssessment, TaskRelevance, TutorResponse, VocabItem, WordRelation, WritingError)
from prompts import build_context
from rendering import character_counts, make_diff, sanitize_diff
from topics import LEVELS, TOPICS
from workflow import (LearningSession, ResponseContractError, Stage, WRITING_TYPES, apply_control_request,
                      apply_response, is_final_request, split_submission, submission_hint, submission_text,
                      upgrade_session)

SENTENCES = ("저는 민수예요.", "저는 하노이에 살아요.", "저는 학생이에요.", "한국어를 배우고 싶어요.")
PARAGRAPH = "저는 민수예요. 저는 하노이에 살아요. 그리고 저는 학생이에요. 한국어를 배우고 싶어요."


def feedback(corrected=SENTENCES[0], *, final=False, source=None, **changes):
    source = corrected if source is None else source
    values = dict(
        reply_markdown='Bạn dùng “저는” đúng để giới thiệu bản thân.',
        diff_html="<del>untrusted</del>", corrected_sentence=corrected,
        matched_grammars=["은/는", "이에요/예요"],
        strengths=['Bạn dùng “저는” để nêu chủ đề rất rõ.'],
        vocab_expansion=[VocabItem(word="이름", meaning="tên", example="제 이름은 민수예요.")],
        synonyms_antonyms=[WordRelation(original_word="좋다", synonyms=["괜찮다"],
                                         antonyms=["나쁘다"], usage_tip="Chọn từ theo ngữ cảnh, không thay mọi trường hợp.")],
        next_stage=4, accepted=True, errors=[],
        scores=[],
        reference_paragraph=PARAGRAPH if final else "",
        task_relevance=TaskRelevance(on_topic=True, reason="Bài trả lời đề giới thiệu bản thân."),
        assessment=RubricAssessment(
            content=ContentReview(band="Phong phú", score=1.0, comment="Có thông tin giới thiệu.",
                                  questions=[QuestionReview(question_number=1, ideas=[IdeaEvidence(quote=source, description="Giới thiệu bản thân")] if source else [])]),
            cohesion=CohesionReview(coherent=True, connectors=[ConnectorUse(quote="그리고", occurrence=i + 1, appropriate=True,
                                    explanation="Nối thông tin phù hợp.") for i in range(source.count("그리고"))], comment="Các ý liên quan."),
            accuracy_comment="Đánh giá trên bài gốc.",
        ) if final else None,
    )
    values.update(changes)
    return TutorResponse(**values)


def assembly_session():
    session = LearningSession.new("introduction", LEVELS[0])
    for text in SENTENCES:
        session = apply_response(session, text, feedback(text))
    return apply_control_request(session, "ghép bài")


class WorkflowTests(unittest.TestCase):
    def test_topics_have_complete_learning_material(self):
        self.assertGreaterEqual(len(TOPICS), 5)
        for topic in TOPICS:
            self.assertEqual(len(topic.questions), 4)
            self.assertEqual(len(topic.vocabulary), 4)
            for level in LEVELS:
                target_count = len(topic.grammars(level))
                if topic.id in {"introduction", "weekend", "family", "food", "future"}:
                    self.assertEqual(target_count, 3)
                else:
                    self.assertIn(target_count, (2, 3))

    def test_more_than_four_turns_do_not_force_composition_or_overwrite_original(self):
        session = LearningSession.new("introduction", LEVELS[0])
        self.assertEqual(session.stage, Stage.IDEAS)
        for i, text in enumerate(SENTENCES * 3, 1):
            previous = session
            session = apply_response(session, text, feedback(text, next_stage=4))
            self.assertEqual(len(previous.sentences), i - 1)
            self.assertEqual(len(session.sentences), i)
            self.assertEqual(session.stage, Stage.SENTENCES)
            build_context(session, text)  # Không đánh chỉ số vào bốn câu hỏi hạt giống.
        self.assertIsNone(session.final_response)
        self.assertEqual(session.sentences[0].original, SENTENCES[0])

    def test_idea_question_does_not_count_as_sentence(self):
        session = LearningSession.new("introduction", LEVELS[0])
        updated = apply_response(session, "Tôi nên bắt đầu thế nào?",
                                 feedback("", accepted=False, matched_grammars=[], strengths=[]))
        self.assertEqual(updated.stage, Stage.IDEAS)
        self.assertEqual(updated.sentences, [])
        self.assertIn("bổ sung ý nào", updated.messages[-1].content)

    def test_incomplete_response_keeps_session_untouched(self):
        session = LearningSession.new("introduction", LEVELS[0])
        with self.assertRaises(ResponseContractError):
            apply_response(session, SENTENCES[0], feedback(""))
        self.assertEqual(len(session.messages), 1)
        self.assertFalse(session.sentences)

    def test_multiple_sentences_and_paragraphs_accepted_in_one_turn(self):
        session = LearningSession.new("introduction", LEVELS[0])
        text = "저는 민수예요. 학생이에요.\n\n한국어를 좋아해요. 매일 공부해요."
        self.assertIsNone(submission_hint(session, text))
        updated = apply_response(session, text, feedback(text))
        self.assertEqual(updated.student_draft, text)
        self.assertEqual(updated.paragraph, text)

    def test_no_grammar_credit_for_model_insertions_or_unknown_targets(self):
        session = LearningSession.new("introduction", LEVELS[0])
        updated = apply_response(session, "민수입니다.", feedback("저는 민수예요.",
                                 matched_grammars=["은/는", "이에요/예요", "있어요/없어요"]))
        self.assertEqual(updated.matched_grammars, set())

    def test_correct_grammar_is_recorded_and_persists(self):
        session = LearningSession.new("introduction", LEVELS[0])
        updated = apply_response(session, SENTENCES[0], feedback())
        self.assertEqual(updated.matched_grammars, {"은/는", "이에요/예요"})
        updated = apply_response(updated, SENTENCES[1], feedback(SENTENCES[1], matched_grammars=[]))
        self.assertIn("은/는", updated.matched_grammars)

    def test_composition_does_not_require_sentence_or_connector_quotas(self):
        session = assembly_session()
        self.assertIsNone(submission_hint(session, "저는 민수예요."))
        self.assertIsNone(submission_hint(session, " ".join(SENTENCES)))
        self.assertIsNone(submission_hint(session, PARAGRAPH))

    def test_summary_requires_all_scores_and_reference(self):
        session = assembly_session()
        with self.assertRaises(ResponseContractError):
            apply_response(session, "Chấm bài:\n" + PARAGRAPH, feedback(PARAGRAPH, final=True, assessment=None))
        with self.assertRaises(ResponseContractError):
            apply_response(session, "Chấm bài:\n" + PARAGRAPH, feedback(PARAGRAPH, final=True, reference_paragraph=""))
        self.assertEqual(session.stage, Stage.ASSEMBLY)

    def test_summary_uses_student_version_and_allows_continued_writing(self):
        session = apply_response(assembly_session(), "Chấm bài:\n" + PARAGRAPH, feedback(PARAGRAPH, final=True))
        self.assertEqual(session.stage, Stage.SUMMARY)
        self.assertEqual(session.student_draft, PARAGRAPH)
        self.assertEqual(session.final_original, PARAGRAPH)
        self.assertEqual(sum(score.score for score in session.final_response.scores), 4.0)
        updated = apply_response(session, "매일 공부해요.", feedback("매일 공부해요."))
        self.assertEqual(updated.stage, Stage.SENTENCES)
        self.assertIsNone(updated.final_response)
        self.assertEqual(updated.final_original, "")
        self.assertIn(PARAGRAPH, updated.student_draft)
        self.assertTrue(updated.student_draft.endswith("매일 공부해요."))

    def test_notebook_merges_duplicate_vocabulary(self):
        session = assembly_session()
        self.assertEqual(len(session.vocabulary), 1)
        self.assertEqual(len(session.relations), 1)
        self.assertEqual(len(session.strengths), 4)
        self.assertIn(SENTENCES[0], session.strengths[0])

    def test_next_question_follows_learner_idea_and_readiness_does_not_force_stage(self):
        session = LearningSession.new("introduction", LEVELS[0])
        question = "Bạn muốn kể thêm điều gì về việc học tiếng Hàn của mình?"
        updated = apply_response(session, SENTENCES[0], feedback(next_question=question,
                                 ready_to_compose=True, readiness_reason="Ý chính đã rõ."))
        self.assertEqual(updated.current_question, question)
        self.assertIn(question, updated.messages[-1].content)
        self.assertEqual(updated.stage, Stage.SENTENCES)
        self.assertTrue(updated.ready_to_compose)

    def test_planning_in_vietnamese_preserves_grounded_outline_only(self):
        session = LearningSession.new("family", LEVELS[0])
        text = "Em muốn kể về mẹ, mẹ nấu ăn rất ngon."
        outline = [OutlineItem(heading="Mẹ", idea="Kể về mẹ và món mẹ nấu.", source_quote="mẹ nấu ăn rất ngon"),
                   OutlineItem(heading="Du lịch", idea="Đi Hàn Quốc.", source_quote="Em đi Hàn Quốc")]
        updated = apply_response(session, text, feedback("", accepted=False, outline=outline))
        self.assertEqual(len(updated.outline), 1)
        self.assertEqual(updated.outline[0].heading, "Mẹ")
        self.assertFalse(updated.sentences)
        self.assertEqual(updated.stage, Stage.IDEAS)

    def test_student_can_compose_early_return_to_develop_and_grade_short_draft(self):
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), SENTENCES[0], feedback())
        session = apply_control_request(session, "ghép bài")
        self.assertEqual(session.stage, Stage.ASSEMBLY)
        session = apply_control_request(session, "viết tiếp")
        self.assertEqual(session.stage, Stage.SENTENCES)
        self.assertIsNone(apply_control_request(session, "chấm bài"))
        session = apply_response(session, "chấm bài", feedback(SENTENCES[0], final=True))
        self.assertEqual(session.stage, Stage.SUMMARY)
        self.assertEqual(session.final_original, SENTENCES[0])

    def test_grading_requires_student_request_even_if_ai_proposes_final_stage(self):
        session = LearningSession.new("introduction", LEVELS[0])
        with self.assertRaises(ResponseContractError):
            apply_response(session, PARAGRAPH, feedback(PARAGRAPH, final=True))
        self.assertFalse(session.sentences)
        with self.assertRaises(ResponseContractError):
            apply_response(session, "Tôi muốn thêm ý.", feedback("", final=True, accepted=False))

    def test_grade_current_draft_uses_original_instead_of_corrections(self):
        original = "저는 학생 이에요."
        corrected = "저는 학생이에요."
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), original, feedback(corrected))
        self.assertEqual(submission_text(session, "chấm bài"), original)
        context = json.loads(build_context(session, "chấm bài").split("APP_CONTEXT:\n")[1].split("\n\nSTUDENT_INPUT:")[0])
        self.assertTrue(context["grading_requested"])
        self.assertEqual(context["submitted_text"], original)
        self.assertEqual(context["current_corrected_draft"], corrected)
        updated = apply_response(session, "chấm bài", feedback(corrected, final=True, source=original))
        self.assertEqual(updated.final_original, original)
        self.assertNotIn("chấm bài", updated.messages[-1].diff_html)

    def test_revision_replaces_the_right_scope_and_keeps_learning_history(self):
        error = WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), "저는 학생 이에요.", feedback(errors=[error]))
        session = apply_response(session, SENTENCES[1], feedback(SENTENCES[1]))
        session = apply_response(session, "저는 서울에 살아요.", feedback("저는 서울에 살아요.", draft_action="replace_last"))
        self.assertEqual(len(session.sentences), 2)
        self.assertNotIn("하노이", session.student_draft)
        revised = SENTENCES[0] + "\n\n서울에 살아요."
        session = apply_response(session, "Bản mới:\n" + revised, feedback(revised))
        self.assertEqual(session.student_draft, revised)
        self.assertEqual(len(session.sentences), 1)
        self.assertIn(error, session.errors)

    def test_empty_control_requests_do_not_add_fabricated_writing(self):
        session = LearningSession.new("introduction", LEVELS[0])
        for text in ("ghép bài", "chấm bài", "viết tiếp"):
            updated = apply_control_request(session, text)
            self.assertIsNotNone(updated)
            self.assertFalse(updated.sentences)
            self.assertEqual(updated.stage, Stage.IDEAS)
        self.assertEqual(split_submission("Chấm bài: 저는 학생이에요."), ("finalize", "저는 학생이에요."))
        self.assertFalse(is_final_request("Em muốn nói về trường học."))

    def test_upgrade_existing_session_preserves_draft_and_adds_new_fields(self):
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), SENTENCES[0], feedback())
        for name in ("outline", "current_question", "writing_type", "readiness_reason"):
            del vars(session)[name]
        upgraded = upgrade_session(session)
        self.assertEqual(upgraded.student_draft, SENTENCES[0])
        self.assertTrue(upgraded.current_question)
        self.assertEqual(upgraded.writing_type, WRITING_TYPES[0])
        self.assertEqual(upgraded.outline, [])


class RenderingTests(unittest.TestCase):
    def test_diff_escapes_html_and_represents_particle_and_spacing_changes(self):
        value = make_diff("저를 학생 이에요.<script>", "저는 학생이에요.<script>")
        self.assertIn("<del>", value)
        self.assertIn("<ins>", value)
        self.assertIn("&lt;script&gt;", value)
        self.assertNotIn("<script>", value)

    def test_sanitizer_strips_attributes_links_and_script_tags(self):
        value = sanitize_diff('<del onclick="alert(1)">가</del><ins style="color:red">나</ins><img src=x><script>x</script>')
        self.assertIn("<del>가</del><ins>나</ins>", value)
        self.assertNotIn("onclick", value)
        self.assertNotIn("<script", value)
        self.assertNotIn("<img", value)

    def test_unicode_character_counts(self):
        self.assertEqual(character_counts("저는 학생이에요.\n"), (10, 8))


class ExportTests(unittest.TestCase):
    def test_export_requires_one_accepted_sentence(self):
        with self.assertRaises(ValueError):
            export_session(LearningSession.new("food", LEVELS[0]))

    def test_partial_export_is_real_docx_without_fabricated_score(self):
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), SENTENCES[0], feedback())
        data = export_session(session)
        doc = Document(BytesIO(data))
        text = "\n".join(paragraph.text for paragraph in doc.paragraphs)
        self.assertIn(SENTENCES[0], text)
        self.assertIn("Phiếu tạm thời", text)
        self.assertNotIn("Tổng điểm:", text)
        with ZipFile(BytesIO(data)) as archive:
            styles = archive.read("word/styles.xml").decode()
            self.assertIn('w:eastAsia="Malgun Gothic"', styles)
            self.assertIn("Times New Roman", styles)

    def test_final_export_contains_scores_errors_and_notebook(self):
        session = assembly_session()
        original = PARAGRAPH.replace("학생이에요", "학생 이에요")
        response = feedback(PARAGRAPH, final=True, source=original, errors=[WritingError(
            category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền danh từ với 이에요.")])
        session = apply_response(session, "Chấm bài:\n" + original, response)
        data = export_session(session)
        doc = Document(BytesIO(data))
        self.assertEqual(len(doc.tables), 3)
        text = "\n".join(paragraph.text for paragraph in doc.paragraphs)
        text += "\n".join(cell.text for table in doc.tables for row in table.rows for cell in row.cells)
        for expected in ["3,9/4,5", "Giãn chữ", "학생이에요", "이름", "괜찮다", "나쁘다", "Mẹo sử dụng"]:
            self.assertIn(expected, text)

    def test_essay_export_retains_multiple_native_paragraphs_and_outline(self):
        first, second = "저는 민수예요. 학생이에요.", "저는 한국어를 좋아해요. 매일 공부해요."
        essay = first + "\n\n" + second
        session = LearningSession.new("introduction", LEVELS[0], WRITING_TYPES[1])
        session = apply_response(session, "Chấm bài:\n" + essay, feedback(essay, final=True, reference_paragraph=essay,
                                 outline=[OutlineItem(heading="Việc học", idea="Học tiếng Hàn mỗi ngày.", source_quote="매일 공부해요.")]))
        paragraphs = [item.text for item in Document(BytesIO(export_session(session))).paragraphs]
        self.assertEqual(paragraphs.count(first), 3)
        self.assertEqual(paragraphs.count(second), 3)
        self.assertIn("Dạng bài: Bài văn nhiều đoạn.", paragraphs)
        self.assertIn("Mạch ý của học sinh", paragraphs)


if __name__ == "__main__":
    unittest.main()
