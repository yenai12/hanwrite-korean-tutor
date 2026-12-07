import json
import unittest
from io import BytesIO
from zipfile import ZipFile

from docx import Document

from exporter import export_session
from models import (AuthorshipConcern, CohesionReview, ConnectorUse, ContentReview, IdeaEvidence, OutlineItem,
                    QuestionReview, RubricAssessment, StrengthHighlight, TaskRelevance, TutorResponse, VocabItem,
                    WordRelation, WritingError)
from prompts import build_context
from rendering import character_counts, make_diff, sanitize_diff
from topics import LEVELS, TOPICS
from workflow import (LearningSession, ResponseContractError, Stage, WRITING_TYPES, apply_control_request,
                      apply_response, combined_review, is_final_request, split_submission, submission_hint,
                      submission_text, upgrade_session)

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

    def test_matched_grammars_pruned_when_replace_last_or_replace_all_removes_grammar(self):
        session = LearningSession.new("introduction", LEVELS[0])
        session = apply_response(session, "저는 민수예요.", feedback("저는 민수예요.", matched_grammars=["은/는", "이에요/예요"]))
        session = apply_response(session, "친구를 만나요.", feedback("친구를 만나요.", matched_grammars=["-아/어요"]))
        self.assertEqual(session.matched_grammars, {"은/는", "이에요/예요", "-아/어요"})
        session = apply_response(
            session, "학생이에요.",
            feedback("학생이에요.", matched_grammars=["이에요/예요"], draft_action="replace_last"),
        )
        self.assertEqual(session.matched_grammars, {"은/는", "이에요/예요"})
        session = apply_response(
            session, "Bản mới:\n만나요.",
            feedback("만나요.", matched_grammars=["-아/어요"]),
        )
        self.assertEqual(session.matched_grammars, {"-아/어요"})

    def test_finalize_with_vietnamese_note_falls_back_to_student_draft(self):
        empty = LearningSession.new("introduction", LEVELS[0])
        text = "Chấm bài\nEm xong rồi ạ"
        self.assertEqual(split_submission(text), ("finalize", "Em xong rồi ạ"))
        self.assertIsNotNone(submission_hint(empty, text))
        self.assertIsNotNone(apply_control_request(empty, text))

        session = apply_response(empty, SENTENCES[0], feedback())
        self.assertEqual(submission_text(session, text), SENTENCES[0])
        self.assertIsNone(submission_hint(session, text))
        self.assertIsNone(apply_control_request(session, text))
        graded = apply_response(session, text, feedback(SENTENCES[0], final=True))
        self.assertEqual(graded.stage, Stage.SUMMARY)
        self.assertEqual(graded.final_original, SENTENCES[0])

    def test_empty_revise_request_is_handled_locally(self):
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), SENTENCES[0], feedback())
        for text in ("Bản mới:", "Bản mới:\n   "):
            with self.subTest(text=text):
                updated = apply_control_request(session, text)
                self.assertIsNotNone(updated)
                self.assertEqual(updated.student_draft, SENTENCES[0])
                self.assertIn("Bản mới:", updated.messages[-1].content)

    def test_rejected_response_rejects_errors_or_corrected_sentence(self):
        session = LearningSession.new("introduction", LEVELS[0])
        error = WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")
        for changes in (
            {"corrected_sentence": "저는 학생이에요."},
            {"errors": [error]},
            {"corrected_sentence": "저는 학생이에요.", "task_relevance": TaskRelevance(on_topic=True, reason="Đúng chủ đề.")},
            {"errors": [error], "task_relevance": TaskRelevance(on_topic=True, reason="Đúng chủ đề.")},
        ):
            with self.subTest(changes=list(changes)), self.assertRaises(ResponseContractError):
                apply_response(session, "Em viết câu này thế nào?", feedback("", accepted=False, **changes))

    def test_replace_last_allowed_on_empty_draft_for_control_intents(self):
        session = LearningSession.new("introduction", LEVELS[0])
        with self.assertRaises(ResponseContractError):
            apply_response(session, SENTENCES[0], feedback(SENTENCES[0], draft_action="replace_last"))
        for text, final in (("Bản mới:\n" + SENTENCES[0], False), ("Ghép bài:\n" + SENTENCES[0], False),
                            ("Chấm bài:\n" + SENTENCES[0], True)):
            with self.subTest(text=text):
                updated = apply_response(session, text, feedback(SENTENCES[0], final=final, draft_action="replace_last"))
                self.assertEqual(len(updated.sentences), 1)
                self.assertEqual(updated.student_draft, SENTENCES[0])

    def test_positive_highlights_grounding_and_filtering(self):
        source = "AI 언어 모델로서 저는 학생 이에요. 김밥을 좋아해요."
        error = WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")
        concern = AuthorshipConcern(quote="AI 언어 모델로서 저는 학생 이에요.", basis="Dấu vết công cụ AI",
                                    evidence="AI 언어 모델로서", reason="Cần xem lại.")
        valid = StrengthHighlight(quote="김밥을 좋아해요.", reason="Dùng đúng tiểu từ và đuôi câu.")
        highlights = [
            valid,
            StrengthHighlight(quote="김밥을 좋아해요.", reason="Trùng vị trí đã chọn."),
            StrengthHighlight(quote="저는", reason="   "),
            StrengthHighlight(quote="없는 구절", reason="Không có trong bài."),
            StrengthHighlight(quote="학생 이에요", reason="Trùng chính xác lỗi."),
            StrengthHighlight(quote="AI 언어 모델로서 저는 학생 이에요.", reason="Trùng chính xác câu nghi vấn."),
        ]
        updated = apply_response(
            LearningSession.new("introduction", LEVELS[0]),
            source,
            feedback(source.replace("학생 이에요", "학생이에요"), errors=[error],
                     authorship_concerns=[concern], positive_highlights=highlights),
        )
        self.assertEqual(updated.last_review.positive_highlights, [valid])
        self.assertEqual(updated.sentences[0].positive_highlights, [valid])

    def test_combined_review_aggregates_multi_turn_annotations_and_remaps_occurrences(self):
        ai_sentence = "AI 언어 모델로서 저는 한국어를 도와줄 수 있어요."
        first = f"{ai_sentence} 저는 학생 이에요. 비가 오더라도 집에서 공부해요."
        second = f"동생도 학생 이에요. {ai_sentence} 눈이 오더라도 학교에서 공부해요."
        session = LearningSession.new("introduction", LEVELS[0])
        session = apply_response(
            session, first,
            feedback("저는 한국어를 공부해요. 저는 학생이에요.",
                     errors=[WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")],
                     positive_highlights=[StrengthHighlight(quote="공부해요.", reason="Chia đuôi đúng.")]),
        )
        session = apply_response(
            session, second,
            feedback("동생도 학생이에요. 학교에서 공부해요.",
                     errors=[WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")],
                     positive_highlights=[StrengthHighlight(quote="공부해요.", reason="Chia đuôi đúng ở lượt 2.")]),
        )
        review = combined_review(session)
        self.assertEqual(review.original, f"{first} {second}")
        self.assertEqual([(item.original, item.occurrence) for item in review.errors],
                         [("학생 이에요", 1), ("학생 이에요", 2)])
        self.assertEqual([(item.quote, item.occurrence) for item in review.positive_highlights],
                         [("공부해요.", 1), ("공부해요.", 2)])
        self.assertEqual([(item.quote, item.occurrence) for item in review.level_concerns],
                         [("더라도", 1), ("더라도", 2)])
        self.assertEqual([(item.quote, item.occurrence) for item in review.authorship_concerns],
                         [(ai_sentence, 1), (ai_sentence, 2)])

    def test_weak_or_choppy_essay_allows_empty_strengths_and_caps_green_highlights_at_two(self):
        choppy = "저는 학생이에요. 그래서 김치를 먹어요. 저는 학교에 가요."
        errors = [
            WritingError(category="Ngữ cảnh", original="그래서", correction="그리고", explanation="Không có quan hệ nhân quả."),
            WritingError(category="Ngữ pháp", original="저는 학생이에요.", correction="저는 학생이라서 학교에 가요.", explanation="Nối câu Sơ cấp."),
        ]
        weak = apply_response(
            LearningSession.new("introduction", LEVELS[0]),
            choppy,
            feedback("저는 학생이고 학교에 가요. 그리고 김치를 먹어요.", errors=errors, strengths=[], positive_highlights=[]),
        )
        self.assertEqual(weak.last_review.positive_highlights, [])
        self.assertEqual(weak.strengths, [])
        self.assertEqual(len(weak.last_review.errors), 2)

        rich = "저는 학생이고 매일 한국어를 열심히 공부해요. 주말에는 친구와 공원에서 같이 운동해요."
        three_positives = [
            StrengthHighlight(quote="저는 학생이고", reason="Nối ý bằng -고."),
            StrengthHighlight(quote="매일 한국어를 열심히 공부해요.", reason="Đủ thành phần rõ ràng."),
            StrengthHighlight(quote="주말에는 친구와 공원에서 같이 운동해요.", reason="Dùng tốt từ nối thời gian và địa điểm."),
        ]
        capped = apply_response(
            LearningSession.new("introduction", LEVELS[0]),
            rich,
            feedback(rich, strengths=["Nối câu tự nhiên với -고."], positive_highlights=three_positives),
        )
        self.assertEqual(len(capped.last_review.positive_highlights), 2)
        self.assertEqual([item.quote for item in capped.last_review.positive_highlights],
                         ["저는 학생이고", "매일 한국어를 열심히 공부해요."])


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
        for expected in ["3,9/5", "Giãn chữ", "학생이에요", "이름", "괜찮다", "나쁘다", "Mẹo sử dụng"]:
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

    def test_pre_grading_multi_turn_export_preserves_red_and_green_highlights(self):
        session = LearningSession.new("introduction", LEVELS[0])
        session = apply_response(
            session, "저는 학생 이에요. 김밥을 좋아해요.",
            feedback("저는 학생이에요. 김밥을 좋아해요.",
                     errors=[WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")],
                     positive_highlights=[StrengthHighlight(quote="김밥을 좋아해요.", reason="Đúng tiểu từ và đuôi câu.")]),
        )
        session = apply_response(
            session, "동생도 학생 이에요. 매일 운동해요.",
            feedback("동생도 학생이에요. 매일 운동해요.",
                     errors=[WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요", explanation="Viết liền.")],
                     positive_highlights=[StrengthHighlight(quote="매일 운동해요.", reason="Diễn đạt tự nhiên.")]),
        )
        doc = Document(BytesIO(export_session(session)))
        xml = doc.element.xml
        self.assertIn('w:fill="D7F3E3"', xml)
        self.assertIn('w:fill="FFE0E0"', xml)
        self.assertIn('w:val="clear"', xml)
        original_paragraph = next(p for p in doc.paragraphs if "김밥을 좋아해요." in p.text and "매일 운동해요." in p.text)
        fills_by_text = []
        for run in original_paragraph.runs:
            shd = run._r.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}shd")
            if shd is not None:
                val_attr = shd.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val")
                fill_attr = shd.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}fill")
                fills_by_text.append((run.text, fill_attr, val_attr))
        self.assertEqual(fills_by_text, [
            ("학생 이에요", "FFE0E0", "clear"),
            ("김밥을 좋아해요.", "D7F3E3", "clear"),
            ("학생 이에요", "FFE0E0", "clear"),
            ("매일 운동해요.", "D7F3E3", "clear"),
        ])
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("xanh: phần làm tốt", text)
        self.assertIn("Phần làm tốt cần ghi nhận", text)


if __name__ == "__main__":
    unittest.main()
