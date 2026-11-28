import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pymupdf
from backend.engine import paddle_resilient as resilient
from backend.tests.test_paddle_resilient import submitted, done, result


class OCRSequentialTransportTests(unittest.TestCase):

    def test_sequential_journal_order_and_cache(self):

        with tempfile.TemporaryDirectory() as tmp:

            pdf = Path(tmp) / "source.pdf"
            db = Path(tmp) / "jobs.sqlite3"

            with pymupdf.open() as doc:

                for i in range(3):

                    doc.new_page().insert_text(
                        (40, 70),
                        f"Page {i + 1}",
                    )

                doc.save(pdf)

            env = {
                "PADDLEOCR_ACCESS_TOKEN": "test-token",
                "JOB_URL":
                    "https://example.invalid/jobs",

                "PADDLEOCR_MAX_PAGES_PER_JOB": "1",
                "PADDLEOCR_MAX_UPLOAD_MB": "1.5",

                "PADDLEOCR_BATCH_WORKERS": "2",
                "PADDLEOCR_STREAM_MULTIPART": "1",

                "PADDLEOCR_OPTIMIZE_TRANSPORT": "0",

                "QUIZPDF_REGISTERED_MARKS_ENABLED": "0",

                "QUIZPDF_REGISTERED_MARKS_SUPPLEMENTAL_OCR":
                    "0",
            }

            seen = []
            events = []

            def post(url, **kwargs):

                filename, file, mime = kwargs["files"]["file"]
                self.assertEqual(mime, "application/pdf")
                self.assertTrue(file.read(5).startswith(b"%PDF-"))
                i = int(Path(filename).stem.split("-")[-1])
                seen.append(i)
                events.append(f"submit-{i}")

                return submitted(f"j{i}")

            def get(url, **kwargs):

                job = kwargs["job_id"]

                if kwargs["stage"] == "job status polling":
                    return done(job)

                events.append(f"result-{job[1:]}")
                return result(f"page {job[1:]}")

            owner = str(uuid4())

            def recognize():

                return resilient.recognize_pdf(
                    str(pdf),
                    "PaddleOCR-VL-1.6",
                    user_id=owner,
                    filename="source.pdf",
                    journal_path=db,
                )

            with (
                patch.dict(os.environ, env),
                patch.object(
                    resilient.requests,
                    "post",
                    side_effect=post,
                ) as p,
                patch.object(
                    resilient.client,
                    "_get_with_retries",
                    side_effect=get,
                ) as g,
            ):

                text, raw = recognize()

                self.assertEqual(
                    text,
                    "page 1\n\npage 2\n\npage 3",
                )

                self.assertEqual(
                    raw["job_ids"],
                    ["j1", "j2", "j3"],
                )

                self.assertEqual(
                    seen,
                    [1, 2, 3],
                )
                self.assertEqual(events, [
                    "submit-1", "result-1", "submit-2", "result-2",
                    "submit-3", "result-3",
                ])

                p.reset_mock()
                g.reset_mock()

                self.assertEqual(
                    recognize()[0],
                    text,
                )

                p.assert_not_called()
                g.assert_not_called()


if __name__ == "__main__":
    unittest.main()
