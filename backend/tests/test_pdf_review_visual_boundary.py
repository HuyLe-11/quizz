"""Review crops must not cut through detected visual blocks."""

import unittest

import fitz

from backend.engine.pdf_layout import question_segments


class ReviewVisualBoundaryTests(unittest.TestCase):

    def setUp(self):
        self.doc = fitz.open()

        self.page = self.doc.new_page(
            width=595,
            height=842,
        )

    def tearDown(self):
        self.doc.close()

    def pages(
        self,
        box,
        label="image",
        width=1190,
        height=1684,
    ):
        return [
            {
                "pruned_result": {
                    "width": width,
                    "height": height,
                    "parsing_res_list": [
                        {
                            "block_label": "text",
                            "block_content": (
                                "Question 3. See figure.\n"
                                "A. One\n"
                                "B. Two"
                            ),
                            "block_bbox": [
                                16, 547, 714, 795,
                            ],
                        },
                        {
                            "block_label": label,
                            "block_content": "",
                            "block_bbox": box,
                        },
                        {
                            "block_label": "text",
                            "block_content": (
                                "Question 4. Next question.\n"
                                "A. One\n"
                                "B. Two"
                            ),
                            "block_bbox": [
                                27, 793, 711, 845,
                            ],
                        },
                    ],
                },
            },
        ]

    def segments(self, pages, review=True):
        return question_segments(
            self.doc,
            3,
            0,
            14,
            pages,
            review_group=review,
        )

    def test_crossing_image_falls_back_to_full_page(self):
        segments, located = self.segments(
            self.pages(
                [721, 375, 1139, 827]
            )
        )

        self.assertEqual(
            segments,
            [(0, tuple(self.page.rect))],
        )

        self.assertIsNone(located)

    def test_contained_image_keeps_crop(self):
        segments, located = self.segments(
            self.pages(
                [721, 570, 1139, 750]
            )
        )

        self.assertLess(
            segments[0][1][3],
            self.page.rect.y1,
        )

        self.assertEqual(
            located["source"],
            "paddleocr",
        )

    def test_unrelated_image_keeps_crop(self):
        segments, _ = self.segments(
            self.pages(
                [721, 1000, 1139, 1200]
            )
        )

        self.assertLess(
            segments[0][1][3],
            self.page.rect.y1,
        )

    def test_nonvisual_block_keeps_crop(self):
        segments, _ = self.segments(
            self.pages(
                [721, 375, 1139, 827],
                "footer_image",
            )
        )

        self.assertLess(
            segments[0][1][3],
            self.page.rect.y1,
        )

    def test_non_review_geometry_is_unchanged(self):
        segments, located = self.segments(
            self.pages(
                [721, 375, 1139, 827]
            ),
            False,
        )

        self.assertLess(
            segments[0][1][3],
            self.page.rect.y1,
        )

        self.assertEqual(
            located["source"],
            "paddleocr",
        )

    def test_table_crossing_boundary_falls_back(self):
        segments, located = self.segments(
            self.pages(
                [721, 570, 1139, 827],
                "table",
            )
        )

        self.assertEqual(
            segments,
            [(0, tuple(self.page.rect))],
        )

        self.assertIsNone(located)


if __name__ == "__main__":
    unittest.main()