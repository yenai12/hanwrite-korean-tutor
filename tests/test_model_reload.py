"""Tái hiện các lớp Pydantic khác danh tính sau khi Streamlit nạp lại mô-đun."""

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from assessment import total_score
from models import CriterionScore, StrengthHighlight, TutorResponse, WritingError, WritingReview
from topics import LEVELS
from workflow import LearningSession, SentenceRecord, Stage, apply_response, upgrade_session
from test_workflow import PARAGRAPH, SENTENCES, feedback


class ReloadedModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        name = "_hanwrite_models_reloaded_for_test"
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "models.py")
        cls.reloaded = importlib.util.module_from_spec(spec)
        sys.modules[name] = cls.reloaded
        spec.loader.exec_module(cls.reloaded)
        cls.addClassCleanup(sys.modules.pop, name, None)

    def foreign_error(self):
        return self.reloaded.WritingError(category="Giãn chữ", original="학생 이에요", correction="학생이에요",
                                          explanation="Viết liền.")

    def test_review_normalizes_all_nested_models_from_a_reloaded_module(self):
        foreign = self.reloaded
        source = "AI 언어 모델로서 저는 학생 이에요. 비가 오더라도 가요."
        review = WritingReview(original=source, errors=[self.foreign_error()],
            level_concerns=[foreign.LevelConcern(quote="더라도", kind="Ngữ pháp", label="-더라도",
                scope="Ngoài phạm vi Sơ cấp/TOPIK I", reason="Ngoài phạm vi.", simpler_alternative="Viết hai câu ngắn.")],
            authorship_concerns=[foreign.AuthorshipConcern(quote="AI 언어 모델로서 저는 학생 이에요.",
                basis="Dấu vết công cụ AI", evidence="AI 언어 모델로서", reason="Cần xem lại.")])
        self.assertEqual(review.errors[0].category, "Giãn chữ")
        self.assertEqual(review.level_concerns[0].quote, "더라도")
        self.assertEqual(review.authorship_concerns[0].basis, "Dấu vết công cụ AI")
        self.assertIsNot(type(review.errors[0]), type(self.foreign_error()))

    def test_apply_response_accepts_mixed_producers_without_changing_student_text(self):
        foreign = self.reloaded
        source = "AI 언어 모델로서 저는 학생 이에요. 비가 오더라도 학교에 가요."
        corrected = "저는 학생이에요. 비가 와요. 그래도 학교에 가요."
        response = foreign.TutorResponse.model_validate(feedback(corrected, errors=[{
            "category": "Giãn chữ", "original": "학생 이에요", "correction": "학생이에요", "explanation": "Viết liền."
        }]).model_dump())
        session = LearningSession.new("introduction", LEVELS[0])
        with patch("level_review.LevelConcern", foreign.LevelConcern), patch("authorship.AuthorshipConcern", foreign.AuthorshipConcern):
            updated = apply_response(session, source, response)
        self.assertEqual(updated.student_draft, source)
        self.assertEqual(updated.last_review.original, source)
        self.assertEqual(len(updated.last_review.errors), 1)
        self.assertTrue(updated.last_review.level_concerns)
        self.assertTrue(updated.last_review.authorship_concerns)
        self.assertFalse(session.sentences)

    def test_old_session_can_build_review_with_reloaded_response_models(self):
        source, corrected = "저는 학생 이에요.", "저는 학생이에요."
        response = feedback(corrected, source=source, final=True, errors=[self.foreign_error().model_dump()])
        session = apply_response(LearningSession.new("introduction", LEVELS[0]), "Chấm bài:\n" + source, response)
        session.final_response = self.reloaded.TutorResponse.model_validate(session.final_response.model_dump())
        session.last_review = None
        updated = upgrade_session(session)
        self.assertEqual(updated.student_draft, source)
        self.assertEqual(updated.last_review.errors[0].original, "학생 이에요")

    def test_normalization_still_rejects_invalid_nested_values(self):
        malformed = self.foreign_error().model_copy(update={"occurrence": 0})
        with self.assertRaises(ValidationError) as caught:
            WritingReview(original="저는 학생 이에요.", errors=[malformed])
        self.assertEqual(caught.exception.errors(include_input=False)[0]["type"], "greater_than_equal")

    def test_mixed_producer_final_tutor_response_normalizes_nested_models(self):
        foreign = self.reloaded
        source = "AI 언어 모델로서 저는 학생 이에요. 비가 오더라도 김밥을 좋아해요."
        corrected = "저는 학생이에요. 비가 와요. 그래도 김밥을 좋아해요."
        foreign_response = foreign.TutorResponse(
            reply_markdown="Bài viết tốt.",
            diff_html="",
            corrected_sentence=corrected,
            matched_grammars=["은/는"],
            strengths=["Dùng tiểu từ đúng."],
            vocab_expansion=[foreign.VocabItem(word="김밥", meaning="cơm cuộn", example="김밥을 먹어요.")],
            synonyms_antonyms=[foreign.WordRelation(
                original_word="좋다", synonyms=["괜찮다"], antonyms=["나쁘다"], usage_tip="Chọn theo ngữ cảnh.",
            )],
            next_stage=4,
            accepted=True,
            errors=[self.foreign_error()],
            scores=[foreign.CriterionScore(criterion="Nội dung", score=1.0, comment="Cũ.")],
            reference_paragraph=corrected,
            task_relevance=foreign.TaskRelevance(on_topic=True, reason="Đúng đề."),
            assessment=foreign.RubricAssessment(
                content=foreign.ContentReview(
                    band="Phong phú", score=1.0, comment="Đủ ý.",
                    questions=[foreign.QuestionReview(
                        question_number=1,
                        ideas=[foreign.IdeaEvidence(quote="김밥을 좋아해요.", description="Nêu sở thích")],
                    )],
                ),
                cohesion=foreign.CohesionReview(coherent=True, connectors=[], comment="Mạch lạc."),
                accuracy_comment="Cần chú ý giãn chữ.",
            ),
            authorship_concerns=[foreign.AuthorshipConcern(
                quote="AI 언어 모델로서 저는 학생 이에요.", basis="Dấu vết công cụ AI",
                evidence="AI 언어 모델로서", reason="Cần xem lại.",
            )],
            level_concerns=[foreign.LevelConcern(
                quote="더라도", kind="Ngữ pháp", label="-더라도",
                scope="Ngoài phạm vi Sơ cấp/TOPIK I", reason="Ngoài phạm vi.", simpler_alternative="Viết hai câu ngắn.",
            )],
            positive_highlights=[foreign.StrengthHighlight(quote="김밥을 좋아해요.", reason="Đúng tiểu từ và đuôi câu.")],
        )
        normalized = TutorResponse.model_validate(foreign_response)
        self.assertIs(type(normalized), TutorResponse)
        self.assertIs(type(normalized.positive_highlights[0]), StrengthHighlight)
        self.assertIs(type(normalized.scores[0]), CriterionScore)
        self.assertIs(type(normalized.errors[0]), WritingError)
        self.assertIsNot(type(normalized.positive_highlights[0]), foreign.StrengthHighlight)
        self.assertIsNot(type(normalized.assessment), foreign.RubricAssessment)

    def test_upgrade_session_migrates_reloaded_final_response_and_missing_sentence_fields(self):
        foreign = self.reloaded
        session = LearningSession.new("introduction", LEVELS[0])
        old_part = SentenceRecord(SENTENCES[0], SENTENCES[0], [self.foreign_error()])
        for missing_field in ("level_concerns", "authorship_concerns", "positive_highlights", "matched_grammars"):
            del vars(old_part)[missing_field]
        session.sentences = [old_part]
        session.matched_grammars = {"은/는", "이에요/예요"}

        base_final = feedback(PARAGRAPH, final=True, positive_highlights=[
            StrengthHighlight(quote="저는 민수예요.", reason="Giới thiệu tên rõ ràng."),
        ])
        base_final.assessment.content.band = "Rất phong phú"
        base_final.assessment.content.score = 1.5
        base_final.assessment.content.questions[0].ideas = [
            base_final.assessment.content.questions[0].ideas[0].model_copy(update={"quote": text, "description": f"Ý {i}"})
            for i, text in enumerate(SENTENCES[:3])
        ]
        payload = base_final.model_dump()
        payload["scores"] = [{"criterion": "Nội dung", "score": 1.5, "comment": "Trần cũ."}]
        session.final_response = foreign.TutorResponse.model_validate(payload)
        session.final_original = PARAGRAPH
        session.stage = Stage.SUMMARY
        session.last_review = None

        upgraded = upgrade_session(session)
        self.assertEqual(upgraded.sentences[0].level_concerns, [])
        self.assertEqual(upgraded.sentences[0].authorship_concerns, [])
        self.assertEqual(upgraded.sentences[0].positive_highlights, [])
        self.assertEqual(upgraded.sentences[0].matched_grammars, {"은/는", "이에요/예요"})
        self.assertIs(type(upgraded.sentences[0].errors[0]), WritingError)
        self.assertIs(type(upgraded.final_response), TutorResponse)
        self.assertEqual(upgraded.final_response.assessment.content.score, 2.0)
        self.assertEqual(total_score(upgraded.final_response.scores), 5.0)
        self.assertIs(type(upgraded.final_response.scores[0]), CriterionScore)
        self.assertIs(type(upgraded.last_review.positive_highlights[0]), StrengthHighlight)
        self.assertEqual(upgraded.last_review.positive_highlights[0].quote, "저는 민수예요.")


if __name__ == "__main__":
    unittest.main()
