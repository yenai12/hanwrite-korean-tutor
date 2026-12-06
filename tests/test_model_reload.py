"""Tái hiện các lớp Pydantic khác danh tính sau khi Streamlit nạp lại mô-đun."""

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from models import WritingReview
from topics import LEVELS
from workflow import LearningSession, apply_response, upgrade_session
from test_workflow import feedback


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


if __name__ == "__main__":
    unittest.main()
