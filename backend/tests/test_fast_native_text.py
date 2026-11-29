"""Fast-mode recognition regression tests."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import pymupdf

from backend.engine import smart_recognizer as recognizer

from backend.engine.paddle_client import (
    extract_page_texts,
)

from backend.engine.parser_pipeline import (
    parse_pdf_questions,
)


class FastNativeTextTests(unittest.TestCase):

    def setUp(self):

        self.directory = tempfile.TemporaryDirectory()

        self.addCleanup(
            self.directory.cleanup,
        )

        self.path = (
            Path(self.directory.name) / "exam.pdf"
        )

        self.mode = patch.dict(
            "os.environ",
            {"QUIZPDF_OCR_MODE": "fast"},
        )

        self.mode.start()
        self.addCleanup(self.mode.stop)

        self.model = "PaddleOCR-VL-1.6"

    def write_pdf(
        self,
        *,
        incomplete=False,
        mixed=False,
        diagram=False,
        header_rule=False,
        scan=False,
    ):

        with pymupdf.open() as pdf:

            for index in range(2):

                page = pdf.new_page()

                if scan or (mixed and index == 1):
                    continue

                text = (
                    f"Question {index + 1}: "
                    "Which statement is correct "
                    "about this example?\n"
                    "A. The first statement is correct.\n"
                    "B. The second statement is correct.\n"
                    "C. The third statement is correct.\n"
                )

                if not incomplete:
                    text += (
                        "D. The fourth statement "
                        "is correct.\n"
                    )

                page.insert_text(
                    (60, 70),
                    text,
                    fontsize=12,
                )

                if header_rule:
                    page.draw_line((40, 35), (page.rect.width - 40, 35))

                if diagram:
                    page.draw_rect(
                        pymupdf.Rect(
                            100,
                            220,
                            200,
                            320,
                        )
                    )

            pdf.save(self.path)

    @patch.object(recognizer, "recognize_pdf")
    def test_native_pages_pass_production_parser(
        self,
        ocr,
    ):

        self.write_pdf()

        original = self.path.read_bytes()

        markdown, raw = recognizer.recognize_pdf_smart(
            str(self.path),
            self.model,
        )

        ocr.assert_not_called()

        self.assertEqual(
            raw["extraction_method"],
            "native_pdf_text",
        )

        pages = extract_page_texts(raw)

        self.assertEqual(len(pages), 2)

        self.assertIn(
            "Question 2",
            markdown,
        )

        parsed = parse_pdf_questions(
            original,
            pages,
            "exam",
            embed_context=False,
        )

        self.assertEqual(
            len(parsed["questions"]),
            2,
        )

        self.assertTrue(
            all(
                len(question["mcp_options"]) == 4
                for question in parsed["questions"]
            )
        )

        self.assertEqual(
            self.path.read_bytes(),
            original,
        )

    @patch.object(recognizer, "recognize_pdf")
    def test_header_rule_does_not_force_ocr(self, ocr):
        self.write_pdf(header_rule=True)
        _, raw = recognizer.recognize_pdf_smart(str(self.path), self.model)
        self.assertEqual(raw["extraction_method"], "native_pdf_text")
        ocr.assert_not_called()

    @patch.object(
        recognizer,
        "recognize_pdf",
        return_value=("OCR", {"pages": []}),
    )
    def test_incomplete_choices_fall_back(
        self,
        ocr,
    ):

        self.write_pdf(incomplete=True)

        recognizer.recognize_pdf_smart(
            str(self.path),
            self.model,
        )

        ocr.assert_called_once_with(
            str(self.path),
            self.model,
        )

    @patch.object(
        recognizer,
        "recognize_pdf",
        return_value=("OCR", {"pages": []}),
    )
    def test_mixed_pdf_falls_back(
        self,
        ocr,
    ):

        self.write_pdf(mixed=True)

        recognizer.recognize_pdf_smart(
            str(self.path),
            self.model,
        )

        ocr.assert_called_once()

    @patch.object(
        recognizer,
        "recognize_pdf",
        return_value=("OCR", {"pages": []}),
    )
    def test_vector_diagram_falls_back(
        self,
        ocr,
    ):

        self.write_pdf(diagram=True)

        recognizer.recognize_pdf_smart(
            str(self.path),
            self.model,
        )

        ocr.assert_called_once()

    @patch.object(
        recognizer,
        "recognize_pdf",
        return_value=("OCR", {"pages": []}),
    )
    def test_scan_falls_back_with_owner_scope(
        self,
        ocr,
    ):

        self.write_pdf(scan=True)

        recognizer.recognize_pdf_smart(
            str(self.path),
            self.model,
            user_id="owner",
            filename="exam.pdf",
        )

        ocr.assert_called_once_with(
            str(self.path),
            self.model,
            user_id="owner",
            filename="exam.pdf",
        )


if __name__ == "__main__":
    unittest.main()
