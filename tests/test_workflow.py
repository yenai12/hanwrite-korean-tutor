import unittest
from io import BytesIO
from zipfile import ZipFile

from docx import Document

from exporter import export_session
from models import CRITERIA, CriterionScore, TutorResponse, VocabItem, WordRelation, WritingError
from rendering import character_counts, make_diff, sanitize_diff
from topics import LEVELS, TOPICS
from workflow import (LearningSession, ResponseContractError, Stage, apply_response,
                      submission_hint)

SENTENCES = ("저는 민수예요.", "저는 하노이에 살아요.", "저는 학생이에요.", "한국어를 배우고 싶어요.")
PARAGRAPH = "저는 민수예요. 저는 하노이에 살아요. 그리고 저는 학생이에요. 한국어를 배우고 싶어요."


def feedback(corrected=SENTENCES[0], *, final=False, **changes):
    values = dict(
        reply_markdown='Bạn dùng “저는” đúng để giới thiệu bản thân.',
        diff_html="<del>untrusted</del>", corrected_sentence=corrected,
        matched_grammars=["은/는", "이에요/예요"],
        strengths=['Bạn dùng “저는” để nêu chủ đề rất rõ.'],
        vocab_expansion=[VocabItem(word="이름", meaning="tên", example="제 이름은 민수예요.")],
        synonyms_antonyms=[WordRelation(original_word="좋다", synonyms=["괜찮다"],
                                         antonyms=["나쁘다"], usage_tip="Chọn từ theo ngữ cảnh, không thay mọi trường hợp.")],
        next_stage=4, accepted=True, errors=[],
        scores=[CriterionScore(criterion=name, score=20, comment="Bài thể hiện rõ ý.") for name in CRITERIA] if final else [],
        reference_paragraph=PARAGRAPH if final else "",
    )
    values.update(changes)
    return TutorResponse(**values)


def assembly_session():
    session = LearningSession.new("introduction", LEVELS[0])
    for text in SENTENCES:
        session = apply_response(session, text, feedback(text))
    return session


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

    def test_progression_ignores_ai_stage_and_never_overwrites_original(self):
        session = LearningSession.new("introduction", LEVELS[0])
        self.assertEqual(session.stage, Stage.IDEAS)
        for i, text in enumerate(SENTENCES, 1):
            previous = session
            session = apply_response(session, text, feedback(text, next_stage=4))
            self.assertEqual(len(previous.sentences), i - 1)
            self.assertEqual(len(session.sentences), i)
            self.assertEqual(session.stage, Stage.ASSEMBLY if i == 4 else Stage.SENTENCES)
        self.assertIsNone(session.final_response)
        self.assertEqual(session.sentences[0].original, SENTENCES[0])

    def test_idea_question_does_not_count_as_sentence(self):
        session = LearningSession.new("introduction", LEVELS[0])
        updated = apply_response(session, "Tôi nên bắt đầu thế nào?",
                                 feedback("", accepted=False, matched_grammars=[], strengths=[]))
        self.assertEqual(updated.stage, Stage.IDEAS)
        self.assertEqual(updated.sentences, [])
        self.assertIn("이름이 뭐예요?", updated.messages[-1].content)

    def test_incomplete_response_keeps_session_untouched(self):
        session = LearningSession.new("introduction", LEVELS[0])
        with self.assertRaises(ResponseContractError):
            apply_response(session, SENTENCES[0], feedback(""))
        self.assertEqual(len(session.messages), 1)
        self.assertFalse(session.sentences)

    def test_single_sentence_required(self):
        session = LearningSession.new("introduction", LEVELS[0])
        self.assertIsNotNone(submission_hint(session, "저는 민수예요. 학생이에요."))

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

    def test_assembly_requires_four_sentences_and_connector(self):
        session = assembly_session()
        self.assertIsNotNone(submission_hint(session, "저는 민수예요."))
        self.assertIsNotNone(submission_hint(session, " ".join(SENTENCES)))
        self.assertIsNone(submission_hint(session, PARAGRAPH))

    def test_summary_requires_all_scores_and_reference(self):
        session = assembly_session()
        with self.assertRaises(ResponseContractError):
            apply_response(session, PARAGRAPH, feedback(PARAGRAPH, final=True, scores=[]))
        with self.assertRaises(ResponseContractError):
            apply_response(session, PARAGRAPH, feedback(PARAGRAPH, final=True, reference_paragraph=""))
        self.assertEqual(session.stage, Stage.ASSEMBLY)

    def test_summary_preserves_four_sentence_draft_and_original_paragraph(self):
        session = apply_response(assembly_session(), PARAGRAPH, feedback(PARAGRAPH, final=True))
        self.assertEqual(session.stage, Stage.SUMMARY)
        self.assertEqual(len(session.sentences), 4)
        self.assertEqual(session.final_original, PARAGRAPH)
        self.assertEqual(sum(score.score for score in session.final_response.scores), 80)
        with self.assertRaises(ResponseContractError):
            apply_response(session, SENTENCES[0], feedback())

    def test_notebook_merges_duplicate_vocabulary(self):
        session = assembly_session()
        self.assertEqual(len(session.vocabulary), 1)
        self.assertEqual(len(session.relations), 1)
        self.assertEqual(len(session.strengths), 4)
        self.assertIn(SENTENCES[0], session.strengths[0])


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
        response = feedback(PARAGRAPH, final=True, errors=[WritingError(
            category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền danh từ với 이에요.")])
        session = apply_response(session, PARAGRAPH, response)
        data = export_session(session)
        doc = Document(BytesIO(data))
        self.assertEqual(len(doc.tables), 3)
        text = "\n".join(paragraph.text for paragraph in doc.paragraphs)
        text += "\n".join(cell.text for table in doc.tables for row in table.rows for cell in row.cells)
        for expected in ["80/100", "Giãn chữ", "학생이에요", "이름", "괜찮다", "나쁘다", "Mẹo sử dụng"]:
            self.assertIn(expected, text)


if __name__ == "__main__":
    unittest.main()
