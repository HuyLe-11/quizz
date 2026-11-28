"""Offline tests for explicit wrapped section instructions."""

import unittest

from backend.engine.parser_pipeline import (
    parse_text_questions,
)

from backend.engine.parser_type_report import (
    build_question_type_report,
)


class WrappedSectionTests(unittest.TestCase):

    def parse(self, pages):
        questions = parse_text_questions(
            pages,
            "test",
        )

        report = build_question_type_report(
            questions
        )

        return questions, report["question_types"]

    def test_wrapped_true_false_variants(self):
        for heading in (
            "PHẦN II. Trong mỗi ý a), b), c), d) "
            "ở mỗi câu, thí sinh chọn\n"
            "đúng hoặc sai.",

            "PHẦN II. Trong mỗi ý a), b), c), d) "
            "ở mỗi câu,\n"
            "thí sinh chọn đúng hoặc sai.",

            "PHẦN II. Thí sinh chọn đúng hoặc\n"
            "sai.",

            "Part II. Mark each statement as\n"
            "true or false.",

            "PHẦN II.\n"
            "Trong mỗi ý a), b), c), d) "
            "ở mỗi câu, thí sinh chọn\n"
            "đúng hoặc sai.",
        ):
            with self.subTest(heading=heading):
                qs, types = self.parse([
                    heading
                    + "\nCâu 1. Nội dung?"
                    + "\na) Một."
                    + "\nb) Hai."
                    + "\nc) Ba."
                    + "\nd) Bốn."
                ])

                self.assertEqual(
                    types,
                    {"true_false": 1},
                )

                self.assertIn(
                    " ".join(heading.split()),
                    qs[0]["section_instruction"],
                )

                self.assertEqual(
                    qs[0]["page_number"],
                    1,
                )

    def test_section_reset_and_short_answer(self):
        qs, types = self.parse([
            (
                "PHẦN I. Chọn một\n"
                "phương án.\n"
                "Câu 1. Nội dung?\n"
                "A. Một B. Hai C. Ba D. Bốn"
            ),
            (
                "PHẦN II. Thí sinh chọn\n"
                "đúng hoặc sai.\n"
                "Câu 1. Nội dung?\n"
                "a) Một.\n"
                "b) Hai.\n"
                "c) Ba.\n"
                "d) Bốn."
            ),
            (
                "PHẦN III. Điền kết quả mỗi câu "
                "vào mỗi ô trả lời\n"
                "tương ứng theo hướng dẫn "
                "của phiếu trả lời.\n"
                "Câu 1. Tính x?"
            ),
        ])

        self.assertEqual(
            types,
            {
                "single_choice": 1,
                "true_false": 1,
                "short_answer": 1,
            },
        )

        self.assertEqual(
            [
                q["page_number"]
                for q in qs
            ],
            [1, 2, 3],
        )

        self.assertEqual(
            len({
                q["composite_id"]
                for q in qs
            }),
            3,
        )

    def test_does_not_consume_unrelated_prose_or_cross_page(self):
        qs, types = self.parse([
            (
                "PHẦN I.\n"
                "Một đoạn văn không phải chỉ dẫn.\n"
                "Câu 1. Nội dung?\n"
                "A. Một B. Hai C. Ba D. Bốn"
            ),
            (
                "PHẦN II. Thí sinh chọn"
            ),
            (
                "đúng hoặc sai.\n"
                "Câu 1. Nội dung?\n"
                "A. Một B. Hai C. Ba D. Bốn"
            ),
        ])

        self.assertEqual(
            types,
            {"single_choice": 2},
        )

        self.assertEqual(
            qs[0]["section_instruction"],
            "PHẦN I.",
        )

        self.assertEqual(
            qs[1]["section_instruction"],
            "PHẦN II. Thí sinh chọn",
        )

        self.assertEqual(
            qs[1]["page_number"],
            3,
        )

    def test_fenced_example_untouched(self):
        qs, _ = self.parse([
            (
                "Question 1. What is printed?\n"
                "```text\n"
                "PHẦN II. Thí sinh chọn\n"
                "đúng hoặc sai.\n"
                "```\n"
                "A. One B. Two C. Three D. Four"
            )
        ])

        self.assertEqual(
            len(qs),
            1,
        )

        self.assertIn(
            "PHẦN II. Thí sinh chọn\nđúng hoặc sai.",
            str(
                qs[0]["question_content"][0]["value"]
            ),
        )


if __name__ == "__main__":
    unittest.main()