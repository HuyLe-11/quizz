import copy
import unittest

from backend.engine.parser_question_type import (
    classify_question,
)


def question(
    instruction="",
    kind="mcp",
    labels="ABCD",
    **extra,
):
    q = {
        "section_instruction": instruction,
        "type": kind,
        "multiple_choice": False,
        "question_content": [
            {
                "type": "text",
                "value": "Original stem",
            }
        ],
        "mcp_options": [
            {
                "label": label,
                "content": [
                    {
                        "type": "text",
                        "value": "Value",
                    }
                ],
            }
            for label in labels
        ],
        "match_pairs": [],
    }

    q.update(extra)

    return q


class QuestionTypeTests(unittest.TestCase):

    def test_single_choice(self):
        r = classify_question(
            question("Chỉ chọn một phương án.")
        )

        self.assertEqual(
            (r.question_type, r.confidence),
            ("single_choice", "high"),
        )

        self.assertFalse(r.requires_review)

    def test_multiple_choice(self):
        r = classify_question(
            question("Select all that apply.")
        )

        self.assertEqual(
            r.question_type,
            "multiple_choice",
        )

    def test_true_false_list(self):
        r = classify_question(
            question(
                "Trong mỗi ý, chọn đúng hoặc sai.",
                labels="BC",
            )
        )

        self.assertEqual(
            r.question_type,
            "true_false",
        )

        self.assertIn(
            "statement_extraction_pending",
            r.issues,
        )

    def test_true_false_table(self):
        r = classify_question(
            question(
                "Mark each statement as true or false.",
                "fill_in",
                "",
                question_content=[
                    {
                        "type": "text",
                        "value": "<table>...</table>",
                    }
                ],
            )
        )

        self.assertEqual(
            r.question_type,
            "true_false",
        )

    def test_choice_missing_options(self):
        r = classify_question(
            question(
                "Chọn một đáp án.",
                "fill_in",
                "",
                requires_source_image=True,
            )
        )

        self.assertEqual(
            r.question_type,
            "single_choice",
        )

        self.assertIn(
            "missing_choice_structure",
            r.issues,
        )

        self.assertTrue(r.requires_review)

    def test_short_answer(self):
        r = classify_question(
            question(
                "Thí sinh điện kết quả mỗi câu "
                "vào mỗi ô trả lời tương ứng.",
                "fill_in",
                "",
            )
        )

        self.assertEqual(
            (r.question_type, r.confidence),
            ("short_answer", "high"),
        )

    def test_short_answer_fallback(self):
        r = classify_question(
            question(
                "Thí sinh trả lời từ câu 1 đến câu 6.",
                "fill_in",
                "",
            )
        )

        self.assertEqual(
            (r.question_type, r.confidence),
            ("short_answer", "low"),
        )

        self.assertTrue(r.requires_review)

    def test_matching(self):
        r = classify_question(
            question(
                "Match each word with its definition.",
                "matching",
                "",
                match_pairs=[
                    {
                        "left": "A",
                        "right": "B",
                    }
                ],
            )
        )

        self.assertEqual(
            r.question_type,
            "matching",
        )

        self.assertFalse(r.requires_review)

    def test_matching_missing_pairs(self):
        r = classify_question(
            question(
                "Ghép nối các mục tương ứng.",
                "fill_in",
                "",
            )
        )

        self.assertEqual(
            r.question_type,
            "matching",
        )

        self.assertIn(
            "missing_match_pairs",
            r.issues,
        )

    def test_essay(self):
        r = classify_question(
            question(
                "Write an essay.",
                "fill_in",
                "",
            )
        )

        self.assertEqual(
            r.question_type,
            "essay",
        )

    def test_ambiguous(self):
        r = classify_question(
            question(
                "",
                "fill_in",
                "",
                requires_source_image=True,
            )
        )

        self.assertEqual(
            r.question_type,
            "unknown",
        )

        self.assertTrue(r.requires_review)

    def test_conflicting_instructions(self):
        r = classify_question(
            question(
                "Choose one answer. "
                "Select all that apply."
            )
        )

        self.assertEqual(
            r.question_type,
            "unknown",
        )

        self.assertIn(
            "conflicting_instructions",
            r.issues,
        )

    def test_context_and_stem_not_instructions(self):
        r = classify_question(
            question(
                "Choose one answer.\nWrite an essay.",
                shared_passage="Select all that apply.",
                question_content=[
                    {
                        "type": "text",
                        "value": "Chọn đúng hoặc sai.",
                    }
                ],
            )
        )

        self.assertEqual(
            r.question_type,
            "single_choice",
        )

    def test_legacy_multiple(self):
        r = classify_question(
            question(multiple_choice=True)
        )

        self.assertEqual(
            (r.question_type, r.confidence),
            ("multiple_choice", "medium"),
        )

    def test_legacy_single(self):
        r = classify_question(question())

        self.assertEqual(
            (r.question_type, r.confidence),
            ("single_choice", "medium"),
        )

    def test_selection_mode_conflict(self):
        r = classify_question(
            question(
                "Choose one answer.",
                multiple_choice=True,
            )
        )

        self.assertIn(
            "selection_mode_conflict",
            r.issues,
        )

    def test_incomplete_labels(self):
        r = classify_question(
            question(
                "Choose one answer.",
                labels="AC",
            )
        )

        self.assertIn(
            "incomplete_choice_structure",
            r.issues,
        )

    def test_empty_option(self):
        q = question("Choose one answer.")

        q["mcp_options"][0]["content"] = []

        self.assertIn(
            "incomplete_choice_structure",
            classify_question(q).issues,
        )

    def test_no_mutation(self):
        q = question("Chọn một phương án.")

        old = copy.deepcopy(q)

        self.assertEqual(
            classify_question(q),
            classify_question(q),
        )

        self.assertEqual(q, old)

    def test_not_broad_all(self):
        r = classify_question(
            question(
                "Select all files for upload.",
                "fill_in",
                "",
                requires_source_image=True,
            )
        )

        self.assertEqual(
            r.question_type,
            "unknown",
        )


if __name__ == "__main__":
    unittest.main()