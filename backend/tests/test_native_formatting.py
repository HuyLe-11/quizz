import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import pymupdf

from backend.engine import smart_recognizer as recognizer
from backend.network.main import _parse_upload_questions


class NativeFormattingTests(unittest.TestCase):

    def setUp(self):

        directory = tempfile.TemporaryDirectory()

        self.addCleanup(directory.cleanup)

        self.path = Path(directory.name) / "exam.pdf"

    def write_pdf(
        self,
        *,
        diagram=False,
        red=False,
        annotation=False,
        answer_sheet=False,
    ):

        with pymupdf.open() as doc:

            for number in (1, 2):

                page = doc.new_page()

                page.insert_text(
                    (50, 80),
                    f"Question {number}: "
                    "Which statement is correct?",
                )

                page.insert_text(
                    (50, 110),
                    "A. The first statement\n"
                    "B. The second statement\n"
                    "C. The third statement\n"
                    "D. The fourth statement",
                )

                page.draw_line(
                    (40, 30),
                    (550, 30),
                )

                word = page.search_for("first")[0]

                page.draw_rect(
                    pymupdf.Rect(
                        word.x0,
                        word.y1 - 1,
                        word.x1,
                        word.y1,
                    ),
                    color=None,
                    fill=(1, 0, 0) if red else (0, 0, 0),
                )

                if annotation:
                    page.add_highlight_annot(word)

                if diagram:
                    page.draw_rect(
                        pymupdf.Rect(
                            100, 220, 200, 320
                        )
                    )

            if answer_sheet:

                page = doc.new_page()

                page.insert_text(
                    (50, 80),
                    "Answer key",
                )

                page.insert_text(
                    (50, 100),
                    "Reference answers for the examination above",
                )

                page.insert_text(
                    (60, 135),
                    "1. B     2. C",
                )

                page.draw_rect(
                    pymupdf.Rect(
                        50, 120, 250, 150
                    )
                )

                page.draw_line(
                    (150, 120),
                    (150, 150),
                )

            doc.save(self.path)

    @patch.dict(
        "os.environ",
        {"QUIZPDF_OCR_MODE": "fast"},
    )
    @patch.object(recognizer, "recognize_pdf")
    def test_underlines_and_answer_grid(self, ocr):

        self.write_pdf(answer_sheet=True)

        markdown, raw = recognizer.recognize_pdf_smart(
            str(self.path),
            "PaddleOCR-VL-1.6",
        )

        ocr.assert_not_called()

        self.assertEqual(
            raw["extraction_method"],
            "native_pdf_text",
        )

        self.assertEqual(
            len(raw["pages"]),
            3,
        )

        pages = [
            page["markdown_text"]
            for page in raw["pages"]
        ]

        questions = _parse_upload_questions(
            self.path.read_bytes(),
            pages,
            markdown,
            "exam",
        )

        self.assertEqual(
            [
                question["source_question_number"]
                for question in questions
            ],
            [1, 2],
        )

        self.assertIn(
            "\u0332",
            questions[0]["mcp_options"][0]["content"][0]["value"],
        )

        self.assertEqual(
            len(questions[0]["mcp_options"]),
            4,
        )

    def test_diagram_still_requires_ocr(self):

        self.write_pdf(diagram=True)

        self.assertEqual(
            recognizer._native_pages(str(self.path))[1],
            "visual_content",
        )

    def test_red_mark_still_requires_ocr(self):

        self.write_pdf(red=True)

        self.assertEqual(
            recognizer._native_pages(str(self.path))[1],
            "visual_content",
        )

    def test_annotation_still_requires_ocr(self):

        self.write_pdf(annotation=True)

        self.assertEqual(
            recognizer._native_pages(str(self.path))[1],
            "interactive_or_marked_page",
        )


if __name__ == "__main__":
    unittest.main()
