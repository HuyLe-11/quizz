"""Offline acceptance tests for scan quality and failed OCR retry."""

import sqlite3
import tempfile
import unittest

from contextlib import closing
from pathlib import Path

import pymupdf

from backend.engine.scan_quality_gate import severe_scan_loss
from backend.engine.ocr_job_journal import OCRJobJournal
from scripts.retry_failed_ocr import release_failed


class ScanQualityGateTests(unittest.TestCase):

    def pdf(self, scan=True):
        with pymupdf.open() as doc:
            page = doc.new_page()

            page.insert_text(
                (50, 50),
                "sample",
            )

            if scan:
                pix = page.get_pixmap()

                with pymupdf.open() as raster:
                    target = raster.new_page(
                        width=page.rect.width,
                        height=page.rect.height,
                    )

                    target.insert_image(
                        target.rect,
                        stream=pix.tobytes("png"),
                    )

                    return raster.tobytes()

            return doc.tobytes()

    def run_gate(
        self,
        numbers,
        parsed,
        scan=True,
        prefix="",
    ):
        raw = prefix + "\n".join(
            f"Câu {n}. Nội dung?"
            for n in numbers
        )

        questions = [
            {
                "page_number": 1,
                "source_question_number": n,
            }
            for n in parsed
        ]

        return severe_scan_loss(
            self.pdf(scan),
            [raw],
            questions,
        )

    def test_loss(self):
        findings = self.run_gate(
            [2, 3, 4, 6, 7, 9, 10],
            [3, 4, 5, 6, 9, 10],
        )

        self.assertEqual(
            findings[0]["missing"],
            [2, 7],
        )

    def test_valid(self):
        self.assertEqual(
            self.run_gate(
                range(1, 10),
                range(1, 10),
            ),
            [],
        )

    def test_partial_exam(self):
        self.assertEqual(
            self.run_gate(
                range(1, 6),
                range(1, 6),
                prefix="PHẦN I. Câu 1 đến câu 18.\n",
            ),
            [],
        )

    def test_native_unchanged(self):
        self.assertEqual(
            self.run_gate(
                range(1, 8),
                [3, 4, 5],
                False,
            ),
            [],
        )

    def test_repeated_number_ignored(self):
        self.assertEqual(
            self.run_gate(
                [1, 2, 3, 1, 2, 3],
                [1, 2],
            ),
            [],
        )

    def test_fenced_ignored(self):
        self.assertEqual(
            self.run_gate(
                [1, 2],
                [1, 2],
                prefix=(
                    "```\n"
                    "Câu 3. Code\n"
                    "Câu 4. Code\n"
                    "Câu 5. Code\n"
                    "```\n"
                ),
            ),
            [],
        )


class FailedRetryTests(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()

        self.addCleanup(tmp.cleanup)

        self.path = (
            Path(tmp.name) / "jobs.sqlite3"
        )

        self.scope = "a" * 64

        self.journal = OCRJobJournal(
            self.scope,
            self.path,
        )

        self.key = self.journal.batch_key(
            0,
            1,
            "PaddleOCR-VL-1.6",
        )

        self.claim = (
            self.journal.reserve(self.key)
            .record.claim_id
        )

        self.journal.accept(
            self.key,
            self.claim,
            "job1",
        )

    def test_accepted_blocked(self):
        with self.assertRaises(ValueError):
            release_failed(
                self.path,
                self.scope,
                "job1",
                apply=True,
            )

    def test_completed_blocked(self):
        self.journal.finish(
            self.key,
            self.claim,
        )

        with self.assertRaises(ValueError):
            release_failed(
                self.path,
                self.scope,
                "job1",
                apply=True,
            )

    def test_preview_no_write(self):
        self.journal.finish(
            self.key,
            self.claim,
            failed=True,
        )

        release_failed(
            self.path,
            self.scope,
            "job1",
        )

        self.assertEqual(
            self.journal.reserve(self.key).record.state,
            "failed",
        )

    def test_archive_and_new_claim(self):
        self.journal.finish(
            self.key,
            self.claim,
            failed=True,
        )

        release_failed(
            self.path,
            self.scope,
            "job1",
            apply=True,
        )

        new = self.journal.reserve(self.key)

        self.assertTrue(new.created)

        self.assertNotEqual(
            new.record.claim_id,
            self.claim,
        )

        with closing(
            sqlite3.connect(self.path)
        ) as conn:

            self.assertEqual(
                conn.execute(
                    "SELECT job_id "
                    "FROM ocr_failed_retry_history"
                ).fetchone()[0],
                "job1",
            )

        with self.assertRaises(ValueError):
            release_failed(
                self.path,
                self.scope,
                "job1",
                apply=True,
            )


if __name__ == "__main__":
    unittest.main()
