"""Regression tests for section-local question numbering."""

import copy
import unittest

from backend.engine.exam_sections import (
    ordered_exam_questions,
    section_metadata,
)

from backend.engine.parser_pipeline import (
    parse_text_questions,
)

from backend.network.main import (
    _assign_unique_question_ids,
)


def mcq(number):
    return (
        f"Câu {number}: Nội dung câu hỏi?\n"
        "A. Một B. Hai C. Ba D. Bốn"
    )


class ExamSectionsTests(unittest.TestCase):

    def parse(self, counts):
        parts = []

        for index, count in enumerate(counts, 1):
            parts.append(
                f"Phần {index}: Chọn đáp án."
            )

            parts.extend(
                mcq(number)
                for number in range(1, count + 1)
            )

        questions = parse_text_questions(
            ["\n".join(parts)],
            "test",
        )

        _assign_unique_question_ids(questions)

        for question in questions:
            question["question_content"].insert(
                0,
                {
                    "type": "text",
                    "value": question["section_instruction"],
                },
            )

        return questions

    def test_numeric_section_headings(self):
        questions = self.parse([2, 2])

        self.assertEqual(len(questions), 4)

        self.assertEqual(
            [
                (
                    q["section_index"],
                    q["source_question_number"],
                )
                for q in questions
            ],
            [
                (1, 1),
                (1, 2),
                (2, 1),
                (2, 2),
            ],
        )

    def test_unique_database_ids(self):
        questions = self.parse([2, 4, 3])

        self.assertEqual(
            len({
                q["question_id"]
                for q in questions
            }),
            9,
        )

        self.assertEqual(
            len({
                q["composite_id"]
                for q in questions
            }),
            9,
        )

    def test_restore_order_with_unequal_sections(self):
        questions = self.parse([1, 4])

        stored = sorted(
            questions,
            key=lambda q: q["question_id"],
        )

        self.assertNotEqual(
            stored,
            questions,
        )

        restored = ordered_exam_questions(stored)

        self.assertEqual(
            restored,
            questions,
        )

    def test_original_questions_unchanged(self):
        questions = self.parse([1, 4])

        original = copy.deepcopy(questions)

        ordered_exam_questions(questions)

        for question in questions:
            section_metadata(question)

        self.assertEqual(
            questions,
            original,
        )

    def test_metadata_preserves_source_number(self):
        questions = self.parse([2, 3])

        result = section_metadata(questions[2])

        self.assertEqual(
            result,
            {
                "section_index": 2,
                "section_label": "Phần 2",
                "pdf_question_number": 1,
            },
        )

    def test_unknown_identity_preserves_order(self):
        questions = [
            {"question_id": 3},
            {"question_id": 1},
            {"question_id": 2},
        ]

        self.assertEqual(
            ordered_exam_questions(questions),
            questions,
        )

    def test_duplicate_identity_preserves_order(self):
        questions = self.parse([2, 2])

        questions.append(
            copy.deepcopy(questions[0])
        )

        self.assertEqual(
            ordered_exam_questions(questions),
            questions,
        )


if __name__ == "__main__":
    unittest.main()