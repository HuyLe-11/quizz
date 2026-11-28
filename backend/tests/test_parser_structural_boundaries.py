"""Structural regressions using synthetic text and PDF fixtures."""

import unittest

import pymupdf

from backend.engine.parser_pipeline import (
    parse_text_questions,
    parse_pdf_questions,
)

from backend.engine.parser_production_model import (
    attach_presentations,
)

from backend.engine.parser_text_normalizer import (
    _normalize_statement_indent,
    normalize_pdf_backed_ocr,
)


class StructuralBoundaryTests(unittest.TestCase):

    def test_lowercase_items_are_not_choices(self):
        q = parse_text_questions([
            "Question 1. a. First sentence.\n"
            "b. Second sentence.\n"
            "c. Third sentence.\n"
            "A. a - b - c\n"
            "B. b - a - c\n"
            "C. c - a - b\n"
            "D. c - b - a"
        ], "test")[0]

        self.assertEqual(
            [o["label"] for o in q["mcp_options"]],
            list("ABCD"),
        )

        self.assertEqual(
            q["question_content"][0]["value"],
            "a. First sentence.\n"
            "b. Second sentence.\n"
            "c. Third sentence.",
        )

    def test_choice_on_heading_line(self):
        q = parse_text_questions([
            "Question 1. A. First\n"
            "B. Second\n"
            "C. Third\n"
            "D. Fourth"
        ], "test")[0]

        self.assertEqual(
            [o["label"] for o in q["mcp_options"]],
            list("ABCD"),
        )

        self.assertEqual(
            q["mcp_options"][0]["content"][0]["value"],
            "First",
        )

        self.assertFalse(
            q["question_content"]
        )

    def test_lowercase_only_choices_preserved(self):
        q = parse_text_questions([
            "Question 1. Choose one?\n"
            "a. First\n"
            "b. Second\n"
            "c. Third\n"
            "d. Fourth"
        ], "test")[0]

        self.assertEqual(
            [o["label"] for o in q["mcp_options"]],
            list("ABCD"),
        )

    def test_fenced_statement_like_text_is_opaque(self):
        pages = [
            "Question 1. Code\n"
            "```text\n"
            "Question 2. Example\n"
            "a) A\n"
            "  continued\n"
            "b) B\n"
            "c) C\n"
            "d) D\n"
            "```"
        ]

        self.assertEqual(
            _normalize_statement_indent(pages),
            pages,
        )

    def test_margin_and_cross_page_true_false(self):
        with pymupdf.open() as doc:
            p = doc.new_page()

            p.insert_text(
                (70, 20),
                "Repeated title",
            )

            p.insert_text(
                (70, 80),
                "Part II. For a), b), c), d) mark true or false.",
            )

            p.insert_text(
                (70, 100),
                "Question 1. Consider these statements.",
            )

            p.insert_text(
                (70, 120),
                "a) First statement.",
            )

            p.insert_text(
                (70, 140),
                "b) Second statement.",
            )

            p.insert_text(
                (70, 160),
                "c) Third statement.",
            )

            p.insert_text(
                (70, 810),
                "11",
            )

            p = doc.new_page()

            p.insert_text(
                (70, 20),
                "Repeated title",
            )

            p.insert_text(
                (70, 80),
                "d) Fourth statement",
            )

            p.insert_text(
                (90, 100),
                "continues here.",
            )

            p.insert_text(
                (70, 810),
                "12",
            )

            pdf = doc.tobytes()

        pages = [
            "Repeated title\n"
            "Part II. For a), b), c), d) mark true or false.\n"
            "Question 1. Consider these statements.\n"
            "a) First statement.\n"
            "b) Second statement.\n"
            "c) Third statement.\n\n"
            "11",

            "Repeated title\n"
            "d) Fourth statement\n"
            "    continues here.\n\n"
            "12",
        ]

        normalized, _ = normalize_pdf_backed_ocr(
            pdf,
            pages,
        )

        self.assertNotIn(
            "Repeated title",
            "\n".join(normalized),
        )

        self.assertNotIn(
            "\n11",
            normalized[0],
        )

        self.assertNotIn(
            "\n12",
            normalized[1],
        )

        data = parse_pdf_questions(
            pdf,
            pages,
            "test",
            embed_context=False,
        )

        qs = attach_presentations(
            pdf,
            data,
        )

        presentation = qs[0]["question_presentation_v1"]

        self.assertEqual(
            presentation["response_mode"],
            "true_false",
        )

        self.assertEqual(
            [
                s["label"]
                for s in presentation["statements"]
            ],
            list("abcd"),
        )

        self.assertTrue(
            all(
                s["correct_answer"] is None
                for s in presentation["statements"]
            )
        )

        self.assertEqual(
            presentation["statements"][-1]["content"][0]["value"],
            "Fourth statement\ncontinues here.",
        )


if __name__ == "__main__":
    unittest.main()