"""Scan media ownership and source fidelity, without OCR."""

import copy
import unittest

import pymupdf

from backend.engine.parser_inline_media import (
    build_scan_inline_media,
    project_media,
)


PATH = "imgs/img_in_image_box_320_250_520_420.jpg"

MARKUP = f'<img src="{PATH}" alt="Image" />'


def block(label, text, rect):
    return {
        "block_label": label,
        "block_content": text,
        "block_bbox": rect,
    }


class ScanInlineMediaTests(unittest.TestCase):

    def setUp(self):
        with pymupdf.open() as image_doc:
            page = image_doc.new_page(
                width=300,
                height=400,
            )

            page.draw_rect(
                (165, 130, 255, 205),
                color=(0, 0, 0),
            )

            raster = page.get_pixmap().tobytes("png")

        with pymupdf.open() as doc:
            page = doc.new_page(
                width=300,
                height=400,
            )

            page.insert_image(
                page.rect,
                stream=raster,
            )

            annot = page.add_circle_annot(
                (175, 140, 190, 155)
            )

            annot.set_colors(
                stroke=(1, 0, 0)
            )

            annot.update()

            self.pdf = doc.tobytes()

        self.raw = [
            "Câu 1. Xem hình bên.\n"
            + MARKUP
            + "\nCâu 2. Tiếp theo."
        ]

        self.questions = [
            {
                "id": "q1",
                "question_id": 1,
                "page_number": 1,
                "type": "mcp",
                "multiple_choice": False,
                "question_content": [
                    {
                        "type": "text",
                        "value": (
                            "Xem hình bên.\n"
                            + MARKUP
                        ),
                    }
                ],
                "mcp_options": [],
            }
        ]

        self.pages = [
            {
                "pruned_result": {
                    "width": 600,
                    "height": 800,
                    "parsing_res_list": [
                        block(
                            "text",
                            "Câu 1. Xem hình bên.",
                            [40, 180, 300, 230],
                        ),
                        block(
                            "image",
                            "",
                            [320, 250, 520, 420],
                        ),
                        block(
                            "text",
                            "Câu 2. Tiếp theo.",
                            [40, 500, 540, 550],
                        ),
                    ],
                },
            },
        ]

    def run_media(self):
        return build_scan_inline_media(
            self.pdf,
            self.raw,
            self.questions,
            "exam",
            self.pages,
        )

    def test_unique_crop_and_no_annotation(self):
        before = copy.deepcopy(
            self.questions
        )

        entries, crops = self.run_media()

        asset = entries["q1"]["assets"][PATH]

        self.assertEqual(
            asset["bbox"],
            [160, 125, 260, 210],
        )

        with pymupdf.open(
            stream=self.pdf,
            filetype="pdf",
        ) as doc:
            expected = doc[0].get_pixmap(
                matrix=pymupdf.Matrix(2.5, 2.5),
                clip=pymupdf.Rect(asset["bbox"]),
                alpha=False,
                annots=False,
            ).tobytes("png")

        self.assertEqual(
            crops[asset["image_path"]],
            expected,
        )

        item = {
            "response_mode": "legacy",
            "question": "original",
        }

        refs = project_media(
            item,
            self.questions[0],
            {
                "extra": {
                    "inline_media_v1": entries,
                },
            },
        )

        self.assertEqual(
            refs,
            {
                PATH: asset["image_path"],
            },
        )

        self.assertEqual(
            item["question"],
            "original",
        )

        self.assertEqual(
            self.questions,
            before,
        )

    def test_crossing_question_boundary(self):
        blocks = self.pages[0][
            "pruned_result"
        ]["parsing_res_list"]

        blocks[2]["block_bbox"][1] = 400

        self.assertEqual(
            self.run_media(),
            ({}, {}),
        )

    def test_combined_question_block(self):
        blocks = self.pages[0][
            "pruned_result"
        ]["parsing_res_list"]

        blocks[0]["block_content"] += (
            "\nCâu 2. Another"
        )

        self.assertEqual(
            self.run_media(),
            ({}, {}),
        )

    def test_geometry_mismatch(self):
        blocks = self.pages[0][
            "pruned_result"
        ]["parsing_res_list"]

        blocks[1]["block_bbox"][0] += 1

        self.assertEqual(
            self.run_media(),
            ({}, {}),
        )

    def test_unwarped_geometry(self):
        self.pages[0][
            "pruned_result"
        ]["model_settings"] = {
            "use_doc_unwarping": True,
        }

        self.assertEqual(
            self.run_media(),
            ({}, {}),
        )

    def test_duplicate_claim(self):
        self.questions.append(
            copy.deepcopy(
                self.questions[0]
            )
        )

        self.assertEqual(
            self.run_media(),
            ({}, {}),
        )

    def test_non_red_annotation(self):
        with pymupdf.open(
            stream=self.pdf,
            filetype="pdf",
        ) as doc:
            annot = doc[0].add_rect_annot(
                (175, 140, 190, 155)
            )

            annot.update()

            self.pdf = doc.tobytes()

        self.assertEqual(
            self.run_media(),
            ({}, {}),
        )

    def test_overlapping_text(self):
        blocks = self.pages[0][
            "pruned_result"
        ]["parsing_res_list"]

        blocks.append(
            block(
                "text",
                "text",
                [330, 300, 400, 350],
            )
        )

        self.assertEqual(
            self.run_media(),
            ({}, {}),
        )


if __name__ == "__main__":
    unittest.main()