import os
import sqlite3
import tempfile
import unittest

from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pymupdf

from backend.engine import paddle_resilient as paddle

from backend.parser_real_pdf_benchmark import (
    CacheUnavailable,
    replay,
)


OWNER = "00000000-0000-0000-0000-000000000001"

MODEL = "PaddleOCR-VL-1.6"


class RealPDFReplayTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

        self.addCleanup(
            self.tmp.cleanup
        )

        root = Path(self.tmp.name)

        self.pdf = root / "exam.pdf"

        self.journal = root / "jobs.sqlite3"

        self.pages = [
            "Question 1. Choose a value.\n"
            "A. One\n"
            "B. Two",

            "Question 2. Choose another value.\n"
            "A. Three\n"
            "B. Four",
        ]

        with pymupdf.open() as doc:

            for value in self.pages:
                doc.new_page().insert_text(
                    (50, 50),
                    value,
                )

            doc.save(self.pdf)

        env = patch.dict(
            os.environ,
            {
                "PADDLEOCR_ACCESS_TOKEN":
                    "synthetic-test-token",

                "PADDLEOCR_MAX_PAGES_PER_JOB":
                    "1",

                "PADDLEOCR_MAX_UPLOAD_MB":
                    "1.5",

                "PADDLEOCR_EMPTY_TEXT_FALLBACK_MODEL":
                    "PP-OCRv6",
            },
        )

        env.start()

        self.addCleanup(
            env.stop
        )

        def seed(
            batch,
            *,
            model,
            journal,
            **kwargs,
        ):
            key = journal.batch_key(
                batch.start_page,
                batch.page_count,
                model,
            )

            claim = journal.reserve(
                key
            ).record.claim_id

            job = (
                f"test-{batch.start_page}"
            )

            journal.accept(
                key,
                claim,
                job,
            )

            pages = [{
                "markdown_text":
                    self.pages[batch.start_page]
            }]

            journal.finish_with_result(
                key,
                claim,
                job,
                pages,
                {},
                page_count=1,
            )

            return job, pages, {}

        with patch.object(
            paddle,
            "_process_batch",
            side_effect=seed,
        ), patch.object(
            paddle,
            "supplemental_candidates",
            return_value=[],
        ):

            paddle.recognize_pdf(
                str(self.pdf),
                MODEL,
                user_id=OWNER,
                filename=self.pdf.name,
                journal_path=self.journal,
            )

    def run_replay(self, **kwargs):

        args = dict(
            pdf=self.pdf,
            owner=OWNER,
            filename=self.pdf.name,
            model=MODEL,
            journal_path=self.journal,
            expected_count=2,
        )

        args.update(kwargs)

        return replay(**args)

    def test_cached_replay(self):

        before = self.journal.read_bytes()

        result = self.run_replay()

        self.assertEqual(
            result["raw_page_texts"],
            self.pages,
        )

        self.assertEqual(
            result["summary"]["actual_questions"],
            2,
        )

        self.assertTrue(
            result["summary"]["count_matches"]
        )

        self.assertEqual(
            result["summary"]["answers_present"],
            0,
        )

        self.assertEqual(
            [
                q["page_number"]
                for q in result["questions"]
            ],
            [1, 2],
        )

        self.assertEqual(
            len(result["cache_hits"]),
            2,
        )

        self.assertEqual(
            result["network_attempts"],
            [],
        )

        self.assertEqual(
            self.journal.read_bytes(),
            before,
        )

    def test_wrong_filename(self):

        with self.assertRaises(
            CacheUnavailable
        ):
            self.run_replay(
                filename="other.pdf"
            )

    def test_wrong_owner(self):

        with self.assertRaises(
            CacheUnavailable
        ):
            self.run_replay(
                owner=(
                    "00000000-0000-0000-0000-000000000002"
                )
            )

    def test_changed_pdf(self):

        other = self.pdf.with_name(
            "changed.pdf"
        )

        with pymupdf.open(self.pdf) as doc:

            doc.set_metadata({
                "title": "Changed source"
            })

            doc.save(other)

        with self.assertRaises(
            CacheUnavailable
        ):
            self.run_replay(
                pdf=other
            )

    def test_changed_plan(self):

        with patch.dict(
            os.environ,
            {
                "PADDLEOCR_MAX_PAGES_PER_JOB":
                    "2"
            },
        ):

            with self.assertRaises(
                CacheUnavailable
            ):
                self.run_replay()

    def test_count_mismatch(self):

        result = self.run_replay(
            expected_count=3
        )

        self.assertFalse(
            result["summary"]["count_matches"]
        )

    def test_corrupt_cache(self):

        with closing(
            sqlite3.connect(self.journal)
        ) as conn:

            with conn:
                conn.execute(
                    "UPDATE ocr_results "
                    "SET sha256 = 'invalid'"
                )

        with self.assertRaises(
            CacheUnavailable
        ):
            self.run_replay()


if __name__ == "__main__":
    unittest.main()