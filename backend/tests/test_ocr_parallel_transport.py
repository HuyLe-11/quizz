import io
import os
import tempfile
import threading
import unittest

from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pymupdf
import requests

from backend.engine import (
    paddle_resilient as resilient,
)

from backend.engine.ocr_parallel_transport import (
    MultipartBody,
    run_batches,
)

from backend.tests.test_paddle_resilient import (
    submitted,
    done,
    result,
)


class OCRParallelTransportTests(unittest.TestCase):

    def test_multipart_preserves_fields_and_length(self):

        pdf = (
            b"%PDF-1.7\n"
            + bytes(range(256)) * 300
        )

        fields = {
            "model": "PaddleOCR-VL-1.6",
            "optionalPayload": "{}",
        }

        body = MultipartBody(
            fields,
            "test.pdf",
            io.BytesIO(pdf),
        )

        request = requests.Request(
            "POST",
            "https://example.invalid",
            data=body,
            headers={
                "Content-Type": body.content_type,
            },
        ).prepare()

        self.assertEqual(
            int(request.headers["Content-Length"]),
            len(body),
        )

        self.assertNotIn(
            "Transfer-Encoding",
            request.headers,
        )

        chunks = list(request.body)

        self.assertTrue(
            all(len(c) <= 16384 for c in chunks)
        )

        message = BytesParser(
            policy=policy.default,
        ).parsebytes(
            (
                f"Content-Type: {body.content_type}"
                "\r\nMIME-Version: 1.0\r\n\r\n"
            ).encode()
            + b"".join(chunks)
        )

        parts = {
            part.get_param(
                "name",
                header="content-disposition",
            ): part.get_payload(decode=True)

            for part in message.iter_parts()
        }

        self.assertEqual(
            parts,
            {
                "model": fields["model"].encode(),
                "optionalPayload": b"{}",
                "file": pdf,
            },
        )

    def test_failure_stops_new_batches(self):

        barrier = threading.Barrier(2)
        seen = []

        def run(index, value):

            seen.append(index)
            barrier.wait(timeout=3)

            raise RuntimeError("failed")

        with self.assertRaisesRegex(
            RuntimeError,
            "failed",
        ):

            list(
                run_batches(
                    [1, 2, 3, 4],
                    run,
                    2,
                )
            )

        self.assertEqual(
            sorted(seen),
            [1, 2],
        )

    def test_parallel_journal_order_and_cache(self):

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

            barrier = threading.Barrier(2)
            seen = []
            lock = threading.Lock()

            def post(url, **kwargs):

                body = kwargs["data"]
                content = b"".join(body)

                with lock:

                    for i in range(1, 4):

                        filename = (
                            f"ocr-part-{i:03d}.pdf"
                        )

                        if filename.encode() in content:
                            seen.append(i)
                            break

                    else:
                        raise AssertionError(
                            "Unexpected filename"
                        )

                if i in (1, 2):
                    barrier.wait(timeout=3)

                return submitted(f"j{i}")

            def get(url, **kwargs):

                job = kwargs["job_id"]

                if kwargs["stage"] == "job status polling":
                    return done(job)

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
                    sorted(seen),
                    [1, 2, 3],
                )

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
