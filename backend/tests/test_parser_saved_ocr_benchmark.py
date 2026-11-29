import hashlib
import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

from backend.parser_saved_ocr_benchmark import (
    main,
    replay,
)


class SavedOCRReplayTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

        self.addCleanup(self.tmp.cleanup)

        root = Path(self.tmp.name)

        self.pdf = root / "source.pdf"
        self.report = root / "baseline.json"
        self.out = root / "new.json"

        self.text = (
            "Question 1. Choose a value.\n"
            "A. One\n"
            "B. Two"
        )

        with pymupdf.open() as doc:
            doc.new_page().insert_text(
                (72, 72),
                self.text,
            )

            doc.save(self.pdf)

        self.source = {
            "scope": "cached_ocr_pdf_parser_only",
            "source_sha256": hashlib.sha256(
                self.pdf.read_bytes()
            ).hexdigest(),
            "filename": "original.pdf",
            "model": "PaddleOCR-VL-1.6",
            "pdf_pages": 1,
            "summary": {
                "expected_questions": 1,
            },
            "raw_page_texts": [
                self.text,
            ],
        }

        self.save()

    def save(self):
        self.report.write_text(
            json.dumps(self.source),
            encoding="utf-8",
        )

    def test_replay_without_ocr_configuration(self):
        with patch.dict(
            "os.environ",
            {},
            clear=True,
        ):
            result = replay(
                self.pdf,
                self.report,
            )

        self.assertEqual(
            result["network_attempts"],
            [],
        )

        self.assertEqual(
            result["cache_hits"],
            [],
        )

        self.assertEqual(
            result["raw_page_texts"],
            [self.text],
        )

        self.assertEqual(
            result["summary"]["actual_questions"],
            1,
        )

        self.assertEqual(
            result["questions"][0]["composite_id"],
            "original_Q01",
        )

    def test_wrong_pdf_hash(self):
        self.source["source_sha256"] = "0" * 64

        self.save()

        with self.assertRaisesRegex(
            ValueError,
            "SHA-256",
        ):
            replay(
                self.pdf,
                self.report,
            )

    def test_wrong_page_count(self):
        self.source["raw_page_texts"].append(
            "Extra page"
        )

        self.save()

        with self.assertRaisesRegex(
            ValueError,
            "page counts",
        ):
            replay(
                self.pdf,
                self.report,
            )

    def test_invalid_raw_pages(self):
        self.source["raw_page_texts"] = [
            None,
        ]

        self.save()

        with self.assertRaisesRegex(
            ValueError,
            "raw_page_texts",
        ):
            replay(
                self.pdf,
                self.report,
            )

    def test_invalid_expected_count(self):
        self.source["summary"][
            "expected_questions"
        ] = True

        self.save()

        with self.assertRaisesRegex(
            ValueError,
            "expected_questions",
        ):
            replay(
                self.pdf,
                self.report,
            )

    def test_count_mismatch_is_reported(self):
        self.source["summary"][
            "expected_questions"
        ] = 2

        self.save()

        result = replay(
            self.pdf,
            self.report,
        )

        self.assertFalse(
            result["summary"]["count_matches"]
        )

    def test_replay_chain_and_checksum(self):
        self.source = replay(
            self.pdf,
            self.report,
        )

        self.save()

        result = replay(
            self.pdf,
            self.report,
        )

        self.assertTrue(
            result["baseline_comparison"][
                "questions_identical"
            ]
        )

        self.assertTrue(
            result["baseline_comparison"][
                "normalized_pages_identical"
            ]
        )

        self.source["raw_page_texts"][0] += " changed"

        self.save()

        with self.assertRaisesRegex(
            ValueError,
            "checksum",
        ):
            replay(
                self.pdf,
                self.report,
            )

    def test_network_is_blocked(self):
        def attempted_network(*args, **kwargs):
            socket.getaddrinfo(
                "example.invalid",
                443,
            )

        with patch(
            "backend.engine.parser_pipeline.parse_pdf_questions",
            side_effect=attempted_network,
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "forbidden",
            ):
                replay(
                    self.pdf,
                    self.report,
                )

    def test_cli_never_overwrites(self):
        self.out.write_text(
            "keep me",
            encoding="utf-8",
        )

        argv = [
            "benchmark",
            "--pdf",
            str(self.pdf),
            "--report",
            str(self.report),
            "--out",
            str(self.out),
        ]

        with patch(
            "sys.argv",
            argv,
        ):
            self.assertEqual(
                main(),
                2,
            )

        self.assertEqual(
            self.out.read_text(),
            "keep me",
        )


if __name__ == "__main__":
    unittest.main()