import json
import os
import sqlite3
import tempfile
import unittest

from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

import pymupdf

from backend.engine import paddle_resilient as ocr


class PaddleGeometryProfileTests(unittest.TestCase):

    def setUp(self):

        folder = tempfile.TemporaryDirectory()

        self.addCleanup(folder.cleanup)

        self.pdf = Path(folder.name) / "exam.pdf"

        self.db = Path(folder.name) / "jobs.sqlite3"

        with pymupdf.open() as doc:

            doc.new_page().insert_text(
                (30, 40),
                "Question 1.",
            )

            doc.save(self.pdf)

        env = patch.dict(
            os.environ,
            {
                "PADDLEOCR_ACCESS_TOKEN": "test-token",
                "JOB_URL": "https://example.invalid/jobs",
                "PADDLEOCR_EMPTY_TEXT_FALLBACK_MODEL": "PP-OCRv6",
            },
            clear=True,
        )

        env.start()

        self.addCleanup(env.stop)

    def recognize(
        self,
        model="PP-OCRv6",
        **kwargs,
    ):

        return ocr.recognize_pdf(
            str(self.pdf),
            model,

            user_id=(
                "00000000-0000-4000-8000-000000000001"
            ),

            filename="exam.pdf",

            journal_path=self.db,

            **kwargs,
        )

    @staticmethod
    def response(job):

        return Mock(
            ok=True,
            status_code=200,

            json=lambda: {
                "data": {
                    "jobId": job,
                }
            },
        )

    @staticmethod
    def result():

        return Mock(
            text=json.dumps({
                "result": {
                    "ocrResults": [
                        {
                            "prunedResult": {
                                "rec_texts": [
                                    "A. 1",
                                ]
                            }
                        }
                    ]
                }
            })
        )

    def test_default_payload_unchanged(self):

        self.assertEqual(
            ocr._optional_payload("PP-OCRv6"),
            {},
        )

        self.assertEqual(
            ocr._optional_payload(
                "PaddleOCR-VL-1.6"
            ),
            {
                "useDocOrientationClassify": False,
                "useDocUnwarping": False,
            },
        )

    def test_geometry_payload(self):

        for model in (
            "PP-OCRv6",
            "PaddleOCR-VL-1.6",
        ):

            self.assertEqual(
                ocr._optional_payload(
                    model,
                    profile="geometry",
                ),
                {
                    "useDocOrientationClassify": False,
                    "useDocUnwarping": False,
                },
            )

    def test_profiles_have_separate_cache_and_exact_submit_options(self):

        with (
            patch.object(
                ocr.requests,
                "post",

                side_effect=[
                    self.response("content-job"),
                    self.response("geometry-job"),
                ],
            ) as post,

            patch.object(
                ocr,
                "_poll",

                return_value=(
                    "https://example.invalid/result"
                ),
            ),

            patch.object(
                ocr.client,
                "_get_with_retries",

                return_value=self.result(),
            ),
        ):

            _, content = self.recognize()

            _, geometry = self.recognize(
                profile="geometry",
            )

            self.assertEqual(
                content["job_id"],
                "content-job",
            )

            self.assertEqual(
                geometry["job_id"],
                "geometry-job",
            )

            self.assertEqual(
                json.loads(
                    post.call_args_list[0]
                    .kwargs["data"]["optionalPayload"]
                ),
                {},
            )

            self.assertEqual(
                json.loads(
                    post.call_args_list[1]
                    .kwargs["data"]["optionalPayload"]
                ),
                {
                    "useDocOrientationClassify": False,
                    "useDocUnwarping": False,
                },
            )

        with (
            patch.object(
                ocr.requests,
                "post",

                side_effect=AssertionError(
                    "No POST"
                ),
            ),

            patch.object(
                ocr,
                "_poll",

                side_effect=AssertionError(
                    "No GET"
                ),
            ),
        ):

            self.assertEqual(
                self.recognize()[1]["job_id"],
                "content-job",
            )

            self.assertEqual(
                self.recognize(
                    profile="geometry",
                )[1]["job_id"],
                "geometry-job",
            )

        with closing(sqlite3.connect(self.db)) as conn:

            self.assertEqual(
                conn.execute(
                    """
                    SELECT COUNT(DISTINCT scope)
                    FROM ocr_jobs
                    """
                ).fetchone()[0],
                2,
            )

    def test_geometry_resume_without_new_submission(self):

        with (
            patch.object(
                ocr.requests,
                "post",

                return_value=self.response(
                    "resume-job"
                ),
            ),

            patch.object(
                ocr,
                "_poll",

                side_effect=(
                    ocr.client.PaddleOCRTimeoutError(
                        "timeout"
                    )
                ),
            ),
        ):

            with self.assertRaises(
                ocr.client.PaddleOCRTimeoutError
            ):

                self.recognize(
                    profile="geometry",
                )

        with (
            patch.object(
                ocr.requests,
                "post",

                side_effect=AssertionError(
                    "No POST"
                ),
            ),

            patch.object(
                ocr,
                "_poll",

                return_value=(
                    "https://example.invalid/result"
                ),
            ) as poll,

            patch.object(
                ocr.client,
                "_get_with_retries",

                return_value=self.result(),
            ),
        ):

            _, raw = self.recognize(
                profile="geometry",
            )

            self.assertEqual(
                raw["job_id"],
                "resume-job",
            )

            self.assertEqual(
                poll.call_args.args[1],
                "resume-job",
            )

    def test_geometry_never_falls_back(self):

        with (
            patch.object(
                ocr.requests,
                "post",

                return_value=self.response(
                    "failed-job"
                ),
            ) as post,

            patch.object(
                ocr,
                "_poll",

                side_effect=(
                    ocr.client.PaddleOCRJobFailedError(
                        "failed"
                    )
                ),
            ),
        ):

            with self.assertRaises(
                ocr.client.PaddleOCRJobFailedError
            ):

                self.recognize(
                    "PaddleOCR-VL-1.6",
                    profile="geometry",
                )

            self.assertEqual(
                post.call_count,
                1,
            )

    def test_invalid_profiles_or_missing_owner_fail_before_post(self):

        with patch.object(
            ocr.requests,
            "post",
        ) as post:

            with self.assertRaises(ValueError):

                self.recognize(
                    profile="invalid",
                )

            with self.assertRaises(ValueError):

                self.recognize(
                    "invalid-model",
                    profile="geometry",
                )

            with self.assertRaises(ValueError):

                ocr.recognize_pdf(
                    str(self.pdf),
                    "PP-OCRv6",
                    profile="geometry",
                )

            post.assert_not_called()


if __name__ == "__main__":
    unittest.main()