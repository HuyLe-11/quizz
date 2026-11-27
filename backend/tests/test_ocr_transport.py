import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pymupdf

from backend.engine.ocr_transport import (
    prepare_transport,
    validate_transport_batches,
)

from backend.engine.paddle_client import PDFBatch, _batches
from backend.engine import paddle_resilient


class OCRTransportTests(unittest.TestCase):

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)

        self.root = Path(temp.name)
        self.source = self.root / 'original.pdf'
        self.output = self.root / 'transport.pdf'

        env = patch.dict(
            os.environ,
            {'PADDLEOCR_OPTIMIZE_TRANSPORT': '1'},
        )

        env.start()
        self.addCleanup(env.stop)

        pixels = np.random.default_rng(42).integers(
            0,
            256,
            (1200, 1200, 3),
            dtype=np.uint8,
        )

        pix = pymupdf.Pixmap(
            pymupdf.csRGB,
            1200,
            1200,
            pixels.tobytes(),
            False,
        )

        with pymupdf.open() as d:
            p = d.new_page(width=300, height=400)

            p.insert_text(
                (20, 30),
                'Keep the original text',
            )

            p.insert_image(
                pymupdf.Rect(20, 80, 240, 300),
                stream=pix.tobytes('png'),
            )

            p = d.new_page(width=300, height=400)

            p.insert_text(
                (20, 30),
                'Page two',
            )

            d.save(
                self.source,
                garbage=4,
                deflate=True,
            )

    def test_disabled(self):
        with patch.dict(
            os.environ,
            {'PADDLEOCR_OPTIMIZE_TRANSPORT': '0'},
        ):
            self.assertEqual(
                prepare_transport(
                    self.source,
                    self.output,
                    100,
                ),
                (self.source, None),
            )

        self.assertFalse(self.output.exists())

    def test_small(self):
        p = self.root / 'small.pdf'

        with pymupdf.open() as d:
            d.new_page().insert_text(
                (20, 30),
                'small',
            )
            d.save(p)

        self.assertEqual(
            prepare_transport(
                p,
                self.output,
                1024**2,
            ),
            (p, None),
        )

    def test_source_preservation(self):
        original = self.source.read_bytes()

        out, meta = prepare_transport(
            self.source,
            self.output,
            1024**2,
        )

        self.assertEqual(out, self.output)

        self.assertLess(
            out.stat().st_size,
            self.source.stat().st_size,
        )

        self.assertEqual(
            meta['sha256'],
            hashlib.sha256(
                out.read_bytes()
            ).hexdigest(),
        )

        self.assertEqual(
            self.source.read_bytes(),
            original,
        )

        with (
            pymupdf.open(self.source) as a,
            pymupdf.open(out) as b,
        ):
            self.assertEqual(len(a), len(b))

            for x, y in zip(a, b):
                self.assertEqual(x.rect, y.rect)

                self.assertEqual(
                    x.get_text(),
                    y.get_text(),
                )

    def test_deterministic_plan(self):
        a, p = prepare_transport(
            self.source,
            self.output,
            1024**2,
        )

        b, q = prepare_transport(
            self.source,
            self.root / 'second.pdf',
            1024**2,
        )

        self.assertEqual(p, q)

        self.assertEqual(
            a.read_bytes(),
            b.read_bytes(),
        )

    def test_same_path_rejected(self):
        with self.assertRaises(ValueError):
            prepare_transport(
                self.source,
                self.source,
                1024**2,
            )

    def test_cap(self):
        with self.assertRaisesRegex(
            ValueError,
            'exceeds configured size',
        ):
            validate_transport_batches(
                [PDFBatch(self.source, 0, 2)],
                1024**2,
            )

        out, _ = prepare_transport(
            self.source,
            self.output,
            1024**2,
        )

        batches = _batches(
            out,
            self.root,
            max_pages=1,
            max_bytes=3 * 1024**2,
        )

        validate_transport_batches(
            batches,
            3 * 1024**2,
        )

        self.assertEqual(
            [b.start_page for b in batches],
            [0, 1],
        )

    def test_preflight_blocks_before_submission(self):
        with (
            patch.dict(
                os.environ,
                {
                    'PADDLEOCR_ACCESS_TOKEN': 'fake',
                    'PADDLEOCR_MAX_UPLOAD_MB': '0.0001',
                },
            ),
            patch.object(
                paddle_resilient,
                '_process_batch',
            ) as submit,
        ):
            with self.assertRaisesRegex(
                ValueError,
                'exceeds configured size',
            ):
                paddle_resilient.recognize_pdf(
                    str(self.source),
                    'PaddleOCR-VL-1.6',
                )

            submit.assert_not_called()


if __name__ == '__main__':
    unittest.main()