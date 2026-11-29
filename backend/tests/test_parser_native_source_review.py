"""Native source review is read-only and preserves response types."""

import unittest

import pymupdf

from backend.engine.parser_format_fidelity import (
    review_document_format,
)

from backend.engine.parser_pipeline import (
    parse_text_questions,
)

from backend.engine.parser_question_type import (
    classify_question,
)


def question(
    number,
    *,
    passage="",
    kind="mcp",
    warning=False,
):
    return {
        "question_id": number,
        "source_question_number": number,
        "page_number": 1,
        "section_index": 0,
        "type": kind,
        "section_instruction": "",
        "shared_passage": passage,
        "question_content": [
            {
                "type": "text",
                "value": "Example",
            }
        ],
        "mcp_options": [],
        "requires_source_image": warning,
        "parse_fallback": warning,
        "parser_warning": (
            "Existing warning"
            if warning
            else None
        ),
    }


class NativeSourceReviewTests(unittest.TestCase):

    def test_vector_and_answer_grid(self):

        with pymupdf.open() as doc:

            page = doc.new_page()

            page.insert_text(
                (50, 100),
                "Question 1. Example",
            )

            page.insert_text(
                (50, 200),
                "Question 2. Example",
            )

            page.draw_rect(
                pymupdf.Rect(70, 220, 140, 280)
            )

            page.draw_line(
                (70, 240),
                (140, 240),
            )

            page.insert_text(
                (50, 310),
                "Question 3. Example",
            )

            page.insert_text(
                (50, 400),
                "Answer key",
            )

            page.draw_rect(
                pymupdf.Rect(70, 420, 140, 480)
            )

            page.draw_line(
                (70, 440),
                (140, 440),
            )

            pdf = doc.tobytes()

        qs = [
            question(number)
            for number in range(1, 4)
        ]

        review_document_format(
            pdf,
            qs,
        )

        self.assertEqual(
            [
                q["requires_source_image"]
                for q in qs
            ],
            [False, True, False],
        )

    def test_fraction_and_ordinary_underline(self):

        with pymupdf.open() as doc:

            page = doc.new_page()

            page.insert_text(
                (50, 100),
                "Question 1. Example",
            )

            page.insert_text(
                (100, 130),
                "word",
            )

            page.draw_line(
                (100, 132),
                (128, 132),
            )

            page.insert_text(
                (50, 200),
                "Question 2. Example",
            )

            page.insert_text(
                (100, 230),
                "Q",
            )

            page.draw_line(
                (98, 235),
                (114, 235),
            )

            page.insert_text(
                (100, 246),
                "m",
            )

            pdf = doc.tobytes()

        qs = [
            question(1),
            question(2),
        ]

        review_document_format(
            pdf,
            qs,
        )

        self.assertEqual(
            [
                q["requires_source_image"]
                for q in qs
            ],
            [False, True],
        )

    def test_shared_visual_review(self):

        with pymupdf.open() as doc:

            page = doc.new_page()

            page.insert_text(
                (50, 100),
                "Question 1. Example",
            )

            page.insert_text(
                (50, 150),
                "Use the following information "
                "to answer questions 2-3:",
            )

            page.draw_circle(
                (100, 200),
                20,
            )

            page.insert_text(
                (50, 260),
                "Question 2. Example",
            )

            page.insert_text(
                (50, 320),
                "Question 3. Example",
            )

            pdf = doc.tobytes()

        qs = [
            question(1),
            question(
                2,
                passage="Common information",
            ),
            question(
                3,
                passage="Common information",
            ),
        ]

        review_document_format(
            pdf,
            qs,
        )

        self.assertEqual(
            [
                q["requires_source_image"]
                for q in qs
            ],
            [False, True, True],
        )

    def test_bad_glyph_does_not_change_answer_format(self):

        with pymupdf.open() as doc:

            doc.new_page()

            pdf = doc.tobytes()

        q = question(
            1,
            kind="fill_in",
        )

        q["question_content"][0]["value"] = (
            "Find x \uf03d 1"
        )

        review_document_format(
            pdf,
            [q],
        )

        self.assertTrue(
            q["requires_source_image"]
        )

        self.assertEqual(
            classify_question(q).question_type,
            "short_answer",
        )

        self.assertEqual(
            q["question_content"][0]["value"],
            "Find x \uf03d 1",
        )

        unresolved = question(
            1,
            kind="fill_in",
            warning=True,
        )

        unresolved["question_content"][0]["value"] = (
            "Find x \uf03d 1"
        )

        review_document_format(
            pdf,
            [unresolved],
        )

        self.assertEqual(
            classify_question(
                unresolved
            ).question_type,
            "unknown",
        )

        self.assertEqual(
            unresolved["parser_warning"],
            "Existing warning",
        )

    def test_missing_space_in_shared_context_heading(self):

        qs = parse_text_questions(
            [
                "Sửdụng các thông tin sau cho câu 1 "
                "và câu 2: Common data.\n"
                "Câu 1. First?\n"
                "A. One B. Two C. Three D. Four\n"
                "Câu 2. Second?\n"
                "A. One B. Two C. Three D. Four"
            ],
            "test",
        )

        self.assertEqual(
            len(qs),
            2,
        )

        self.assertEqual(
            [
                q["shared_passage"]
                for q in qs
            ],
            [
                "Common data.",
                "Common data.",
            ],
        )


if __name__ == "__main__":
    unittest.main()