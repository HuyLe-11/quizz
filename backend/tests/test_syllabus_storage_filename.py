"""Regression tests for Storage-safe syllabus filenames."""

from __future__ import annotations

import json
import unittest
from uuid import uuid4

import httpx

from backend.cloud_repository import (
    BUCKET,
    SYLLABUS_EMBEDDING_DIMENSIONS,
    CloudRepository,
)


USER_ID = "11111111-1111-4111-8111-111111111111"
DOC_ID = "22222222-2222-4222-8222-222222222222"

BASE_URL = "https://example.supabase.co"

PDF = b"%PDF-mocked"

VECTOR = [
    1.0 / (SYLLABUS_EMBEDDING_DIMENSIONS ** 0.5)
] * SYLLABUS_EMBEDDING_DIMENSIONS


def make_document(
    filename: str,
    document_id: str = DOC_ID,
) -> dict:
    return {
        "id": document_id,
        "title": "Test syllabus",
        "subject": "Information Technology",
        "source_file": filename,
        "metadata": {
            "origin": "regression_test",
        },
    }


def make_chunks() -> list[dict]:
    text = "Artificial intelligence syllabus."

    return [
        {
            "chunk_index": 0,
            "content": text,
            "source_pages": [1],
            "section_heading": "Artificial intelligence",
            "character_count": len(text),
            "token_estimate": 5,
            "embedding": list(VECTOR),
            "metadata": {},
        }
    ]


class SyllabusStorageFilenameTests(unittest.TestCase):

    def persist(
        self,
        filename: str,
        storage_filename: str,
        document_id: str = DOC_ID,
    ) -> dict:

        expected_path = (
            f"{USER_ID}/syllabi/"
            f"{document_id}/{storage_filename}"
        )

        requests = []

        document = make_document(
            filename,
            document_id,
        )

        chunks = make_chunks()

        def handler(request: httpx.Request):
            requests.append(request)

            self.assertEqual(
                request.headers["authorization"],
                "Bearer mock-user-token",
            )

            self.assertEqual(
                request.headers["apikey"],
                "mock-publishable-key",
            )

            if request.url.path.startswith(
                f"/storage/v1/object/{BUCKET}/"
            ):
                self.assertEqual(
                    request.method,
                    "POST",
                )

                self.assertEqual(
                    request.url.path,
                    f"/storage/v1/object/{BUCKET}/{expected_path}",
                )

                self.assertTrue(
                    request.url.path.isascii()
                )

                self.assertEqual(
                    request.content,
                    PDF,
                )

                self.assertEqual(
                    request.headers["content-type"],
                    "application/pdf",
                )

                self.assertEqual(
                    request.headers["x-upsert"],
                    "false",
                )

                return httpx.Response(
                    200,
                    json={"Key": expected_path},
                )

            if request.url.path.endswith(
                "/quizpdf_create_syllabus_bundle"
            ):
                body = json.loads(request.content)

                stored_document = body["p_document"]
                stored_chunks = body["p_chunks"]

                self.assertEqual(
                    stored_document["id"],
                    document_id,
                )

                self.assertEqual(
                    stored_document["source_file"],
                    filename,
                )

                self.assertEqual(
                    stored_document["source_path"],
                    expected_path,
                )

                self.assertEqual(
                    stored_document["title"],
                    document["title"],
                )

                self.assertEqual(
                    stored_document["subject"],
                    document["subject"],
                )

                self.assertEqual(
                    stored_document["metadata"],
                    document["metadata"],
                )

                self.assertEqual(
                    len(stored_chunks),
                    1,
                )

                self.assertEqual(
                    len(stored_chunks[0]["embedding"]),
                    SYLLABUS_EMBEDDING_DIMENSIONS,
                )

                return httpx.Response(
                    200,
                    json={
                        "document_id": document_id,
                        "chunk_count": 1,
                    },
                )

            self.fail(
                f"Unexpected HTTP request: "
                f"{request.method} {request.url.path}"
            )

        with httpx.Client(
            transport=httpx.MockTransport(handler),
        ) as client:

            with CloudRepository(
                USER_ID,
                "mock-user-token",
                client=client,
                base_url=BASE_URL,
                publishable_key="mock-publishable-key",
            ) as repository:

                result = repository.save_syllabus_bundle(
                    document,
                    chunks,
                    PDF,
                )

        self.assertEqual(
            result["document_id"],
            document_id,
        )

        self.assertEqual(
            result["source_path"],
            expected_path,
        )

        self.assertEqual(
            result["chunk_count"],
            1,
        )

        self.assertEqual(
            len(requests),
            2,
        )

        # The original caller-owned payload must remain unchanged.
        self.assertEqual(
            document["source_file"],
            filename,
        )

        self.assertNotIn(
            "source_path",
            document,
        )

        return result

    def test_vietnamese_filename(self):
        self.persist(
            "Đề bài tập lớn giữa kỳ AI 26-27.pdf",
            "syllabus.pdf",
        )

    def test_ascii_filename_is_preserved(self):
        self.persist(
            "course.pdf",
            "course.pdf",
        )

    def test_ascii_filename_with_safe_punctuation(self):
        self.persist(
            "AI_midterm-2026.PDF",
            "AI_midterm-2026.PDF",
        )

    def test_filename_with_spaces(self):
        self.persist(
            "Artificial Intelligence.pdf",
            "syllabus.pdf",
        )

    def test_filename_with_special_characters(self):
        filenames = [
            "Chapter #1.pdf",
            "AI & Machine Learning.pdf",
            "Lecture 100%.pdf",
            "AI?.pdf",
            "人工智能.pdf",
            "Knowledge.pdf",
        ]

        for filename in filenames:
            with self.subTest(filename=filename):
                self.persist(
                    filename,
                    "syllabus.pdf",
                )

    def test_different_documents_have_unique_storage_paths(self):
        first_id = str(uuid4())
        second_id = str(uuid4())

        first = self.persist(
            "Giáo trình AI.pdf",
            "syllabus.pdf",
            document_id=first_id,
        )

        second = self.persist(
            "Giáo trình AI.pdf",
            "syllabus.pdf",
            document_id=second_id,
        )

        self.assertNotEqual(
            first["source_path"],
            second["source_path"],
        )

    def test_same_document_produces_stable_storage_path(self):
        first = self.persist(
            "Giáo trình AI.pdf",
            "syllabus.pdf",
            document_id=DOC_ID,
        )

        second = self.persist(
            "Giáo trình AI.pdf",
            "syllabus.pdf",
            document_id=DOC_ID,
        )

        self.assertEqual(
            first["source_path"],
            second["source_path"],
        )


if __name__ == "__main__":
    unittest.main()