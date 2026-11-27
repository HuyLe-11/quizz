"""Fast imports preserve identifiers, media and exact Storage bytes."""

import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

import httpx
import pymupdf

from backend import cloud_pipeline as pipeline
from backend.cloud_repository import CloudRepository
from backend.tests.test_cloud_pipeline import make_question

USER = "11111111-1111-4111-8111-111111111111"


class FastImportTests(unittest.TestCase):

    @patch.dict("os.environ", {"QUIZPDF_EAGER_REVIEW_CROPS": "0"})
    def test_default_import_defers_full_crop(self):
        q = make_question(1)
        q["requires_source_image"] = True
        images = {}

        with tempfile.TemporaryDirectory() as folder, patch.object(
            pipeline, "crop_question_pdf"
        ) as crop:
            pipeline._prepare_question(
                q,
                exam_id="exam",
                pdf_path=Path(folder) / "source.pdf",
                crop_directory=Path(folder),
                ocr_pages=[],
                crop_images=images,
            )

        crop.assert_not_called()
        self.assertEqual(q["asset"]["crop_status"], "not_created")
        self.assertIsNone(q["asset"]["image_path"])
        self.assertTrue(q["requires_source_image"])
        self.assertTrue(q["id"])
        self.assertTrue(all(o["id"] for o in q["mcp_options"]))
        self.assertEqual(images, {})

    @patch.dict("os.environ", {"QUIZPDF_EAGER_REVIEW_CROPS": "0"})
    def test_import_keeps_inline_media(self):
        with pymupdf.open() as pdf:
            pdf.new_page()
            contents = pdf.tobytes()

        q = make_question(1)

        def media(pdf, pages, questions, exam_id):
            path = f"{exam_id}/question-media-test.png"

            return (
                {
                    questions[0]["id"]: {
                        "assets": {
                            "graph": {
                                "image_path": path,
                            },
                        },
                    },
                },
                {path: b"media"},
            )

        with (
            patch.object(pipeline, "CloudOCRCheckpoint") as cp,
            patch.object(pipeline, "CloudRepository") as repo,
            patch.object(
                pipeline,
                "recognize_pdf",
                return_value=(
                    "text",
                    {"pages": [{"markdown_text": "text"}]},
                ),
            ),
            patch.object(
                pipeline,
                "_parse_upload_questions",
                return_value=[q],
            ),
            patch.object(pipeline, "crop_question_pdf") as crop,
            patch.object(
                pipeline,
                "build_inline_media",
                side_effect=media,
            ),
        ):
            cp.return_value.load.return_value = None
            repository = repo.return_value.__enter__.return_value

            pipeline.process_cloud_pdf(
                contents,
                "test.pdf",
                "PaddleOCR-VL-1.6",
                USER,
                "token",
            )

        crop.assert_not_called()

        exam, questions, source, images = (
            repository.save_exam_bundle.call_args.args
        )

        self.assertEqual(source, contents)
        self.assertEqual(len(images), 1)

        asset = (
            exam["extra"]["inline_media_v1"]
            [questions[0]["id"]]["assets"]["graph"]
        )

        self.assertEqual(images[asset["image_path"]], b"media")
        self.assertEqual(
            questions[0]["asset"]["crop_status"],
            "not_created",
        )

    def test_storage_stream_keeps_exact_bytes(self):
        body = b"%PDF-1.4\\n" + bytes(range(256)) * 1000

        def handler(request):
            self.assertEqual(
                request.headers["content-length"],
                str(len(body)),
            )

            self.assertEqual(
                request.headers["authorization"],
                "Bearer token",
            )

            self.assertEqual(
                request.headers["x-upsert"],
                "false",
            )

            self.assertEqual(request.content, body)

            self.assertNotIn(
                "transfer-encoding",
                request.headers,
            )

            return httpx.Response(
                200,
                json={"Key": "saved"},
            )

        with httpx.Client(
            transport=httpx.MockTransport(handler)
        ) as client:
            with CloudRepository(
                USER,
                "token",
                client=client,
                base_url="https://example.test",
                publishable_key="test",
            ) as repo:
                repo.upload_object(
                    f"{USER}/pdfs/test.pdf",
                    body,
                    "application/pdf",
                )

    def test_owned_client_uses_fresh_stream(self):
        body = b"x" * (64 * 1024 + 1)

        with CloudRepository(
            USER,
            "token",
            base_url="https://example.test",
            publishable_key="test",
        ) as repo:
            with patch(
                "backend.cloud_repository.httpx.Client"
            ) as factory:
                fresh = factory.return_value.__enter__.return_value

                fresh.request.return_value = httpx.Response(
                    200,
                    json={"Key": "saved"},
                )

                repo.upload_object(
                    f"{USER}/assets/test.png",
                    body,
                    "image/png",
                )

                factory.assert_called_once()

                chunks = list(
                    fresh.request.call_args.kwargs["content"]
                )

                self.assertEqual(
                    [len(c) for c in chunks],
                    [64 * 1024, 1],
                )

                self.assertEqual(
                    b"".join(chunks),
                    body,
                )


if __name__ == "__main__":
    unittest.main()
