"""Source review group crops use original PDF geometry, without OCR."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import pymupdf

from backend.engine.pdf_group_review import (
    crop_question_pdf,
    shared_review_segments,
)


def write_lines(page, lines):

    for y, text in lines:

        page.insert_text(
            (40, y),
            text,
        )


class SharedReviewTests(unittest.TestCase):

    def setUp(self):

        self.doc = pymupdf.open()

        self.addCleanup(
            self.doc.close
        )

    def test_full_group_includes_diagram_and_excludes_next_question(
        self,
    ):

        page = self.doc.new_page(
            width=500,
            height=700,
        )

        write_lines(
            page,
            [
                (70, "Question 1. Previous"),
                (
                    130,
                    "Use the following information "
                    "for questions 2-3:",
                ),
                (155, "Common information"),
                (240, "Question 2. First"),
                (300, "Question 3. Second"),
                (410, "Question 4. Next"),
            ],
        )

        diagram = pymupdf.Rect(
            280,
            165,
            420,
            360,
        )

        page.draw_rect(diagram)

        first = shared_review_segments(
            self.doc,
            2,
            0,
            14,
        )

        self.assertIsNotNone(first)

        self.assertEqual(
            first,
            shared_review_segments(
                self.doc,
                3,
                0,
                14,
            ),
        )

        clip = pymupdf.Rect(
            first[0][1]
        )

        self.assertTrue(
            clip.contains(diagram)
        )

        self.assertLess(
            clip.y1,
            410,
        )

        self.assertGreater(
            clip.y0,
            70,
        )

        with tempfile.TemporaryDirectory() as directory:

            pdf = Path(directory) / "source.pdf"
            image = Path(directory) / "review.png"

            self.doc.save(pdf)

            result = crop_question_pdf(
                pdf,
                3,
                1,
                image,
                review_group=True,
            )

            self.assertEqual(
                result["source"],
                "pymupdf_shared_group",
            )

            self.assertTrue(
                image.read_bytes().startswith(
                    b"\x89PNG"
                )
            )

            self.assertEqual(
                result["page_number"],
                1,
            )

    def test_wrapped_reading_across_pages_excludes_answer_key(
        self,
    ):

        page = self.doc.new_page(
            width=500,
            height=700,
        )

        write_lines(
            page,
            [
                (
                    100,
                    "Read the following passage "
                    "and mark the letter A, B, C or D",
                ),
                (
                    120,
                    "to answer questions from 1 to 2.",
                ),
                (150, "Common passage"),
                (300, "Question 1. First"),
            ],
        )

        page = self.doc.new_page(
            width=500,
            height=700,
        )

        write_lines(
            page,
            [
                (70, "Question 2. Second"),
                (100, "A. Alpha B. Beta"),
                (200, "Answer key"),
                (240, "1. A 2. B"),
            ],
        )

        segments = shared_review_segments(
            self.doc,
            2,
            1,
            14,
        )

        self.assertIsNotNone(
            segments
        )

        self.assertEqual(
            [i for i, _ in segments],
            [0, 1],
        )

        self.assertLess(
            segments[-1][1][3],
            200,
        )

        self.assertEqual(
            segments,
            shared_review_segments(
                self.doc,
                1,
                0,
                14,
            ),
        )

    def test_missing_member_or_section_reset_does_not_expand(
        self,
    ):

        page = self.doc.new_page()

        write_lines(
            page,
            [
                (
                    100,
                    "Use the following information "
                    "for questions 1-3:",
                ),
                (150, "Question 1. First"),
                (200, "Part II. New section"),
                (250, "Question 2. Second"),
                (300, "Question 3. Third"),
            ],
        )

        self.assertIsNone(
            shared_review_segments(
                self.doc,
                2,
                0,
                14,
            )
        )

    def test_standard_crop_delegates_without_group_search(
        self,
    ):

        with (
            patch(
                "backend.engine.pdf_group_review."
                "shared_review_segments"
            ) as search,
            patch(
                "backend.engine.pdf_group_review."
                "_crop_question_pdf"
            ) as crop,
        ):

            crop.return_value = {
                "crop_status": "success",
            }

            result = crop_question_pdf(
                "source.pdf",
                1,
                1,
                "out.png",
            )

            self.assertEqual(
                result,
                {"crop_status": "success"},
            )

            search.assert_not_called()
            crop.assert_called_once()


if __name__ == "__main__":
    unittest.main()