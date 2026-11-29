"""OCR-only scan copies must not contain red answer circles."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

from backend.engine.ocr_transport import prepare_transport


class MarkedTransportTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()

        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)

        env = patch.dict(
            os.environ,
            {
                "PADDLEOCR_OPTIMIZE_TRANSPORT": "1",
                "PADDLEOCR_FAST_SCAN_TRANSPORT": "1",
                "PADDLEOCR_NORMALIZE_SCAN_PAGE_SIZE": "1",
            },
        )

        env.start()

        self.addCleanup(env.stop)

    def make_scan(
        self,
        name,
        width=300,
        height=400,
        other=False,
    ):
        path = self.root / name

        with pymupdf.open() as doc:
            page = doc.new_page(
                width=width,
                height=height,
            )

            pix = pymupdf.Pixmap(
                pymupdf.csRGB,
                300,
                400,
                bytes([235, 235, 235]) * 300 * 400,
                False,
            )

            page.insert_image(
                page.rect,
                stream=pix.tobytes("png"),
            )

            red = page.add_circle_annot(
                pymupdf.Rect(30, 40, 50, 60)
            )

            red.set_colors(
                stroke=(1, 0, 0)
            )

            red.update()

            if other:
                blue = page.add_circle_annot(
                    pymupdf.Rect(80, 90, 100, 110)
                )

                blue.set_colors(
                    stroke=(0, 0, 1)
                )

                blue.update()

            doc.save(
                path,
                garbage=4,
                deflate=True,
            )

        return path

    def test_lossless_clean_copy_and_stable_plan(self):
        source = self.make_scan("small.pdf")

        original = source.read_bytes()

        out, meta = prepare_transport(
            source,
            self.root / "clean.pdf",
            1572864,
        )

        second, again = prepare_transport(
            source,
            self.root / "again.pdf",
            1572864,
        )

        self.assertEqual(
            meta,
            again,
        )

        self.assertEqual(
            out.read_bytes(),
            second.read_bytes(),
        )

        self.assertEqual(
            meta["policy"],
            "scan_remove_red_circle_v1",
        )

        self.assertEqual(
            source.read_bytes(),
            original,
        )

        with (
            pymupdf.open(source) as a,
            pymupdf.open(out) as b,
        ):
            self.assertEqual(
                a[0].rect,
                b[0].rect,
            )

            self.assertIsNotNone(
                a[0].first_annot
            )

            self.assertIsNone(
                b[0].first_annot
            )

            self.assertEqual(
                a[0].get_pixmap(
                    annots=False
                ).samples,
                b[0].get_pixmap().samples,
            )

    def test_small_scan_keeps_other_annotations(self):
        source = self.make_scan(
            "other.pdf",
            other=True,
        )

        with patch.dict(
            os.environ,
            {
                "PADDLEOCR_NORMALIZE_SCAN_PAGE_SIZE": "0",
            },
        ):
            out, _ = prepare_transport(
                source,
                self.root / "clean.pdf",
                1572864,
            )

        with pymupdf.open(out) as doc:
            remaining = list(
                doc[0].annots() or ()
            )

            self.assertEqual(
                len(remaining),
                1,
            )

            self.assertEqual(
                remaining[0].colors["stroke"],
                [0.0, 0.0, 1.0],
            )

    def test_large_scan_still_normalizes(self):
        source = self.make_scan(
            "large.pdf",
            width=1500,
            height=2000,
        )

        out, meta = prepare_transport(
            source,
            self.root / "clean.pdf",
            1572864,
        )

        self.assertIn(
            "red_circle_free",
            meta["policy"],
        )

        with pymupdf.open(out) as doc:
            self.assertEqual(
                doc[0].rect.height,
                900,
            )

            self.assertIsNone(
                doc[0].first_annot
            )


if __name__ == "__main__":
    unittest.main()