import json
import os
import unittest
from unittest.mock import Mock, patch

import httpx

from backend.cloud_repository import CloudRepository
from backend.rag.learning_context import CONTEXT_BYTES, build_learning_context
from backend.rag.question_generation import LearningExamNotFound, QuestionGenerationService
from backend.tests.test_question_generation import CHUNK, DOC_ID, output


OWNER = "11111111-1111-4111-8111-111111111111"
EXAM = "exam-example"


def blocks(value):
    return [{"type": "text", "value": value}]


def question(number, **overrides):
    return {
        "exam_id": EXAM, "question_id": number, "type": "mcp",
        "question_content": blocks(f"Question {number}"),
        "mcp_options": [
            {"label": "A", "is_correct": True, "content": blocks("Mitochondria")},
            {"label": "B", "is_correct": False, "content": blocks("Ribosome")},
        ],
        **overrides,
    }


def exam(*questions):
    return {"id": EXAM, "owner_id": OWNER, "questions": list(questions)}


def attempt(*responses, completed_at=200):
    return {
        "owner_id": OWNER, "exam_id": EXAM, "completed_at": completed_at,
        "answers": {str(n): {"question_id": n, **answer}
                    for n, _, _, answer in responses if answer is not None},
        "question_results": [{"question_id": n, "type": kind, "is_correct": correct}
                             for n, kind, correct, _ in responses],
    }


def sample(record, *attempts):
    return build_learning_context(record, list(attempts), exam_id=EXAM, owner_id=OWNER)


class LearningContextTests(unittest.TestCase):
    def test_join_wrong_correct_blank_and_multiple_attempts(self):
        recent = attempt((1, "mcp", False, {"selected_options": ["B"]}),
                         (2, "mcp", True, {"selected_options": ["A"]}),
                         (3, "mcp", False, None))
        older = attempt((1, "mcp", True, {"selected_options": ["A"]}), completed_at=100)
        wrong, right, blank = sample(exam(*(question(i) for i in (1, 2, 3))), recent, older)
        self.assertEqual(wrong["options"]["B"], "Ribosome")
        self.assertEqual(wrong["correct_answer"], ["A"])
        self.assertEqual(wrong["observations"], [
            {"selected_answer": ["B"], "outcome": "incorrect", "completed_at_ms": 200},
            {"selected_answer": ["A"], "outcome": "correct", "completed_at_ms": 100},
        ])
        self.assertEqual(right["observations"][0]["outcome"], "correct")
        self.assertEqual(blank["observations"][0]["outcome"], "blank")

    def test_supported_types_and_confirmed_answer(self):
        record = exam(
            question(1, red_mark_detection={"user_confirmed_answer": "B"}),
            question(2, type="true_false_ng", mcp_options=[
                {"label": "ng", "is_correct": True, "content": []},
            ]),
            question(3, type="fill_in", fill_in_answers=[{"content": blocks("ATP")}]),
            question(4, type="matching", match_pairs=[
                {"description_content": blocks("Description"), "answer_content": blocks("Pair")},
                {"description_content": None, "answer_content": blocks("Distractor"), "is_distractor": True},
            ]),
        )
        history = attempt(
            (1, "mcp", True, {"selected_options": ["B"]}),
            (2, "true_false_ng", True, {"true_false_value": "ng"}),
            (3, "fill_in", True, {"fill_in_values": ["atp"]}),
            (4, "matching", False, {"matching_selections": {"0": "Distractor"}}),
        )
        items = {item["type"]: item for item in sample(record, history)}
        self.assertEqual(items["mcp"]["correct_answer"], ["B"])
        self.assertEqual(items["true_false_ng"]["correct_answer"], ["ng"])
        self.assertEqual(items["fill_in"]["correct_answer"], ["ATP"])
        self.assertEqual(items["matching"]["correct_answer"], {"0": "Pair"})

    def test_empty_bad_missing_and_foreign_data(self):
        record = exam(question(1), question(2, mcp_options=[]), question(3, exam_id="another"))
        valid = attempt((1, "mcp", False, {"selected_options": ["B"]}))
        self.assertEqual(sample(record), [])
        self.assertEqual(sample({**record, "owner_id": "other"}, valid), [])
        self.assertEqual(sample(record, {**valid, "exam_id": "other"},
                                {**valid, "owner_id": "other"}), [])
        self.assertEqual(sample(record, {**valid, "answers": []}, attempt(
            (1, "mcp", True, {"selected_options": ["invalid"]}),
            (2, "mcp", False, None), (3, "mcp", False, None),
        )), [])

    def test_question_and_byte_limits_privacy_and_correct_sample(self):
        large = question(100, question_content=blocks("x" * CONTEXT_BYTES))
        history = attempt((100, "mcp", False, None),
                          *((i, "mcp", i == 39, {"selected_options": ["A" if i == 39 else "B"]})
                            for i in range(1, 40)))
        record = exam(large, question(1, question_content=blocks(f"user@example.com {OWNER}")),
                      *(question(i) for i in range(2, 40)))
        items = sample(record, history)
        self.assertEqual(len(items), 30)
        self.assertTrue(any(item["observations"][0]["outcome"] == "correct" for item in items))
        raw = json.dumps(items, ensure_ascii=False).encode("utf-8")
        self.assertLessEqual(len(raw), CONTEXT_BYTES)
        self.assertNotIn(b"user@example.com", raw)
        self.assertNotIn(OWNER.encode(), raw)
        self.assertNotIn(b"xxxxx", raw)

    def test_postgrest_filters_and_bearer(self):
        valid = attempt()

        def handler(request):
            self.assertEqual(request.url.path, "/rest/v1/quiz_attempts")
            self.assertEqual(request.headers["authorization"], "Bearer dev-user-token")
            self.assertEqual(request.url.params["owner_id"], f"eq.{OWNER}")
            self.assertEqual(request.url.params["exam_id"], f"eq.{EXAM}")
            self.assertEqual(request.url.params["limit"], "5")
            self.assertEqual(request.url.params["order"], "completed_at.desc,id.desc")
            return httpx.Response(200, json=[valid, {**valid, "owner_id": "other"},
                                            {**valid, "exam_id": "other"}])

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            repo = CloudRepository(OWNER, "dev-user-token", client=client,
                                   base_url="https://dev.invalid", publishable_key="test")
            self.assertEqual(repo.list_attempts(exam_id=EXAM, limit=5), [valid])


class AdaptiveGenerationTests(unittest.TestCase):
    def setUp(self):
        self.repo = Mock(user_id=OWNER)
        self.repo.get_exam_record.return_value = exam(question(1))
        self.repo.list_attempts.return_value = [attempt((1, "mcp", False, None))]
        self.repo.get_syllabus_document.return_value = {"title": "Biology"}
        self.repo.match_syllabus_chunks.return_value = [CHUNK]
        self.gemini = Mock()
        self.gemini.generate_text.return_value = output()
        self.service = QuestionGenerationService(self.gemini, verify_questions=False, shuffle_answers=False)

    def generate(self, **kwargs):
        return self.service.generate(self.repo, document_id=DOC_ID, topic="Cell respiration",
                                     question_count=1, **kwargs)

    def test_adaptive_prompt_for_both_text_providers(self):
        for provider in ("gemini", "openrouter"):
            with self.subTest(provider=provider), patch.dict(os.environ, {
                "QUIZPDF_LLM_PROVIDER": provider,
            }), patch("backend.rag.question_generation.LLMService") as factory:
                generator = self.gemini if provider == "gemini" else factory.return_value.__enter__.return_value
                generator.generate_text.return_value = output()
                result = self.generate(exam_id=EXAM)
                generator.generate_text.assert_called_once()
                args, kwargs = generator.generate_text.call_args
                body = json.loads(args[0])
                self.assertEqual(result.status, "generated")
                self.assertEqual(result.questions[0].source_references[0]["source_pages"], [2])
                self.assertTrue(body["learning_history"]["is_sample"])
                self.assertEqual(body["learning_history"]["questions"][0]["observations"][0]["outcome"], "blank")
                self.assertEqual(body["output_schema"]["status"], "ok or insufficient_context")
                self.assertNotIn("learning_history", body["output_schema"])
                for name in ("Conceptual Understanding", "Knowledge Application", "Logical Reasoning",
                             "Problem-Solving Ability", "Error Recognition", "Topic Mastery",
                             "Difficulty Mastery", "Learning Improvement"):
                    self.assertIn(name, kwargs["system_instruction"])
                self.assertNotIn(OWNER, args[0])
                self.assertNotIn(EXAM, args[0])
                self.gemini.reset_mock()

    @patch.dict(os.environ, {"QUIZPDF_LLM_PROVIDER": "gemini"})
    def test_syllabus_only_and_empty_history(self):
        self.generate()
        self.repo.get_exam_record.assert_not_called()
        self.repo.list_attempts.assert_not_called()
        original = self.gemini.generate_text.call_args
        self.repo.list_attempts.return_value = []
        self.generate(exam_id=EXAM)
        self.repo.list_attempts.assert_called_once_with(exam_id=EXAM, limit=5)
        self.assertEqual(self.gemini.generate_text.call_args, original)

    def test_foreign_exam_is_rejected_before_embedding_or_history(self):
        self.repo.get_exam_record.return_value = {**exam(question(1)), "owner_id": "other"}
        with self.assertRaises(LearningExamNotFound):
            self.generate(exam_id=EXAM)
        self.repo.list_attempts.assert_not_called()
        self.gemini.embed_text.assert_not_called()
