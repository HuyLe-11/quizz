"""Native eligibility checks, no OCR requests or cloud access."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

from backend.engine import smart_recognizer as native
from backend.engine.parser_pipeline import parse_text_questions


CHOICE = (
    "Question 1. Which statement is correct in this example?\n"
    "A. First answer.\n"
    "B. Second answer.\n"
    "C. Third answer.\n"
    "D. Fourth answer."
)

TF = (
    "Part II. For a), b), c), d) mark true or false.\n"
    "Question 1. Consider the following example.\n"
    "a) First statement.\n"
    "b) Second statement.\n"
    "c) Third statement.\n"
    "d) Fourth statement."
)


class NativeEligibilityTests(unittest.TestCase):

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "exam.pdf"

    def write(self, text=CHOICE, *, image_y=None, mark=False):
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 70), text)

            if image_y is not None:
                pix = pymupdf.Pixmap(
                    pymupdf.csRGB,
                    pymupdf.IRect(0, 0, 2, 2),
                    False,
                )

                pix.clear_with(80)

                page.insert_image(
                    pymupdf.Rect(
                        50,
                        image_y,
                        100,
                        image_y + 10,
                    ),
                    pixmap=pix,
                )

            if mark:
                page.add_circle_annot(
                    pymupdf.Rect(40, 80, 60, 100)
                )

            doc.save(self.path)

    def test_tiny_footer_only(self):
        self.write(image_y=815)

        self.assertEqual(
            native._native_pages(str(self.path))[1],
            "accepted",
        )

    def test_tiny_image_in_body_rejected(self):
        self.write(image_y=300)

        self.assertEqual(
            native._native_pages(str(self.path))[1],
            "visual_content",
        )

    def test_marked_page_rejected(self):
        self.write(mark=True)

        self.assertEqual(
            native._native_pages(str(self.path))[1],
            "interactive_or_marked_page",
        )

    def test_verified_true_false(self):
        self.write(TF)

        with (
            patch.dict(
                "os.environ",
                {"QUIZPDF_OCR_MODE": "fast"},
            ),
            patch.object(
                native,
                "recognize_pdf",
            ) as ocr,
        ):
            _, raw = native.recognize_pdf_smart(
                str(self.path),
                "PaddleOCR-VL-1.6",
            )

        ocr.assert_not_called()

        self.assertEqual(
            raw["extraction_method"],
            "native_pdf_text",
        )

    def test_incomplete_true_false_rejected(self):
        self.write(TF.rsplit("\n", 1)[0])

        self.assertIsNone(
            native._native_pages(str(self.path))[0]
        )

    def test_reading_scope_rejected_if_wrong(self):
        pages = [
            "Read the following passage and "
            "answer questions from 1 to 2.\n"
            "Common text."
        ]

        questions = [
            {
                "source_question_number": i,
                "section_instruction": (
                    pages[0].splitlines()[0]
                ),
                "shared_passage": (
                    "Wrong"
                    if i == 2
                    else "Common text."
                ),
            }
            for i in (1, 2)
        ]

        self.assertFalse(
            native._reading_scopes_ok(
                pages,
                questions,
            )
        )

    def test_english_end_does_not_pollute_last_choice(self):
        qs = parse_text_questions(
            [
                CHOICE
                + "\n------ THE END ------"
                + "\nDo not use materials."
            ],
            "test",
        )

        self.assertEqual(
            qs[0]["mcp_options"][-1]
            ["content"][0]["value"],
            "Fourth answer.",
        )

    def test_flyer_starts_new_section(self):
        pages = [
            CHOICE
            + "\nRead the following flyer and mark "
            "the letter A, B, C or D to indicate "
            "the option that\n"
            "best fits each of the numbered blanks "
            "from 2 to 3.\n"
            "A new flyer with blanks.\n"
            "Question 2. A. One B. Two C. Three D. Four\n"
            "Question 3. A. One B. Two C. Three D. Four"
        ]

        qs = parse_text_questions(
            pages,
            "test",
        )

        self.assertEqual(len(qs), 3)

        self.assertEqual(
            qs[0]["mcp_options"][-1]
            ["content"][0]["value"],
            "Fourth answer.",
        )

        self.assertEqual(
            qs[1]["shared_passage"],
            "A new flyer with blanks.",
        )

        self.assertEqual(
            qs[2]["shared_passage"],
            qs[1]["shared_passage"],
        )

        self.assertTrue(
            native._reading_scopes_ok(
                pages,
                qs,
            )
        )


if __name__ == "__main__":
    unittest.main()