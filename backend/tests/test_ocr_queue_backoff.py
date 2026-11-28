import tempfile
import unittest

from pathlib import Path
from unittest.mock import Mock, patch

import requests

from backend.engine import paddle_client as client
from backend.engine import paddle_resilient as r
from backend.engine import ocr_queue_backoff as q

from backend.engine.ocr_job_journal import (
    OCRJobJournal,
    JournalStateError,
)

from backend.network.upload_jobs import (
    _public_failure,
)

from backend.tests.test_paddle_resilient import (
    submitted,
    done,
    result,
)


def rejected():

    response = Mock(
        status_code=400,
        ok=False,
    )

    response.json.return_value = {
        "traceId": "diagnostic",
        "code": 10010,
        "msg": "\u4efb\u52a1\u63d0\u4ea4\u961f\u5217\u5df2\u6ee1\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5",
    }

    return response


class QueueTests(unittest.TestCase):

    def setUp(self):

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        path = Path(tmp.name) / "source.pdf"
        path.write_bytes(b"%PDF-test")

        self.batch = client.PDFBatch(
            path,
            0,
            1,
        )

        self.journal = OCRJobJournal(
            "a" * 64,
            Path(tmp.name) / "jobs.sqlite3",
        )

        self.args = dict(
            model="PaddleOCR-VL-1.6",
            job_url="https://example.invalid/jobs",
            headers={},
            timeout=(10, 180),
        )

        post_patch = (
            patch.object(r, "post_multipart")
            if hasattr(r, "post_multipart")
            else patch.object(r.requests, "post")
        )

        for name, p in (
            ("post", post_patch),

            (
                "wait",
                patch.object(r, "wait_for_queue"),
            ),

            (
                "defer",
                patch.object(
                    r,
                    "defer_submissions",
                    return_value=10,
                ),
            ),
        ):

            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    def process(self):

        return r._process_batch(
            self.batch,
            **self.args,
            poll_timeout=300,
            recovery=120,
            result_timeout=180,
            journal=self.journal,
        )

    def test_retry(self):

        self.post.side_effect = [
            rejected(),
            rejected(),
            submitted("j1"),
        ]

        self.assertEqual(
            r._submit_job(
                self.batch,
                **self.args,
            ),
            "j1",
        )

        self.assertEqual(
            self.post.call_count,
            3,
        )

        self.assertEqual(
            self.defer.call_count,
            2,
        )

    def test_exhaustion_release_resume(self):

        self.post.side_effect = [
            rejected()
            for _ in range(4)
        ]

        with self.assertRaises(
            q.QueueFullError
        ) as caught:

            self.process()

        self.assertEqual(
            _public_failure(caught.exception)[0],
            503,
        )

        self.assertEqual(
            self.post.call_count,
            4,
        )

        self.post.side_effect = [
            submitted("j1")
        ]

        with patch.object(
            client,
            "_get_with_retries",
            side_effect=[
                done("j1"),
                result("one"),
            ],
        ):

            self.assertEqual(
                self.process()[0],
                "j1",
            )

    def test_unknown_after_rejection(self):

        self.post.side_effect = [
            rejected(),
            requests.exceptions.ReadTimeout(
                "unknown"
            ),
        ]

        with self.assertRaises(
            client.PaddleOCRTimeoutError
        ):

            self.process()

        with self.assertRaises(
            JournalStateError
        ):

            self.process()

        self.assertEqual(
            self.post.call_count,
            2,
        )

    def test_other_400(self):

        response = rejected()
        response.json.return_value["code"] = 10011

        self.post.return_value = response

        with self.assertRaises(
            client.PaddleOCRAPIError
        ):

            self.process()

        self.post.assert_called_once()
        self.defer.assert_not_called()

    def test_queue_response(self):

        self.assertTrue(
            q.is_queue_full(rejected())
        )

        response = rejected()

        response.json.return_value["data"] = {
            "jobId": "j1",
        }

        self.assertFalse(
            q.is_queue_full(response)
        )

    def test_cooldown(self):

        with (
            patch.object(q, "_not_before", 0),
            patch.object(
                q.time,
                "monotonic",
                return_value=100,
            ),
        ):

            self.assertEqual(
                q.defer_submissions(1),
                10,
            )

            self.assertEqual(
                q.defer_submissions(2),
                20,
            )

            self.assertTrue(q.cooling_down())

            self.assertEqual(
                q._not_before,
                120,
            )


if __name__ == "__main__":
    unittest.main()
