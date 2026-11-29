import hashlib
from pathlib import Path
import threading
from unittest.mock import MagicMock, patch

import httpx

from backend.cloud_review import (
    CloudReviewService,
    CloudReviewError,
)

from backend.source_pdf_cache import SourcePDFCache

from backend.tests.test_parallel_storage_upload import (
    make_repository,
    sample_bundle,
    ok_response,
    is_crop_post,
)


USER = "11111111-1111-4111-8111-111111111111"

EXAM = "22222222-2222-4222-8222-222222222222"

QUESTION = "33333333-3333-4333-8333-333333333333"

PDF = b"%PDF-1.4\nexample"

DIGEST = hashlib.sha256(PDF).hexdigest()

PATH = f"{USER}/pdfs/{EXAM}.pdf"


def test_cache_bounds_expiry_owner_and_digest():

    now = [0]

    c = SourcePDFCache(
        max_bytes=len(PDF),
        max_entry=len(PDF),
        ttl=2,
        clock=lambda: now[0],
    )

    key = c.key(
        "https://project",
        USER,
        PATH,
        DIGEST,
    )

    assert c.put(key, PDF)

    assert c.get(key) == PDF

    assert c.key(
        "https://project",
        "other",
        PATH,
        DIGEST,
    ) is None

    assert c.get(
        c.key(
            "https://other",
            USER,
            PATH,
            DIGEST,
        )
    ) is None

    assert not c.put(
        key,
        PDF + b"x",
    )

    other = c.key(
        "https://project",
        USER,
        PATH + "2",
        DIGEST,
    )

    assert c.put(other, PDF)

    assert c.get(key) is None

    now[0] = 3

    assert c.get(other) is None

    assert c.size == 0


def test_preview_does_not_write_and_second_crop_reuses_pdf():

    repo = MagicMock()

    repo.user_id = USER
    repo.base_url = "https://project"

    repo.download_object.return_value = PDF

    service = CloudReviewService(repo)

    exam = {
        "id": EXAM,
        "owner_id": USER,
        "source_path": PATH,
        "source_sha256": DIGEST,
        "extra": {},
    }

    question = {
        "id": QUESTION,
        "exam_id": EXAM,
        "question_id": 1,
        "source_question_number": 1,
        "page_number": 1,
        "asset": None,
    }

    def render(
        pdf_path,
        number,
        page,
        output,
        **kwargs,
    ):

        Path(output).write_bytes(
            b"fake-png"
        )

        return {
            "crop_status": "success",
            "page_number": 1,
            "source": "test",
        }

    with (
        patch.object(
            service,
            "_owned_crop_question",
            return_value=(exam, question),
        ) as owned,

        patch(
            "backend.cloud_review.SOURCE_PDF_CACHE",
            SourcePDFCache(),
        ),

        patch(
            "backend.cloud_review.crop_question_pdf",
            side_effect=render,
        ),
    ):

        for _ in range(2):

            result = service.crop_image(
                QUESTION,
                preview=True,
            )

            assert result["image_url"] == (
                "data:image/png;base64,ZmFrZS1wbmc="
            )

        assert owned.call_count == 2

    repo.download_object.assert_called_once_with(
        PATH
    )

    repo._request.assert_not_called()


def test_mismatched_source_digest_is_rejected():

    import pytest

    repo = MagicMock()

    repo.user_id = USER
    repo.base_url = "https://project"

    repo.download_object.return_value = (
        PDF + b"corrupt"
    )

    service = CloudReviewService(repo)

    with patch(
        "backend.cloud_review.SOURCE_PDF_CACHE",
        SourcePDFCache(),
    ):

        with pytest.raises(
            CloudReviewError
        ) as error:

            service._download_pdf({
                "source_path": PATH,
                "source_sha256": DIGEST,
            })

        assert error.value.status_code == 409


def test_preview_route_passes_flag_and_no_store():

    from fastapi.testclient import TestClient

    from backend.network.cloud_api import (
        app,
        authenticated_identity,
    )

    old = dict(
        app.dependency_overrides
    )

    app.dependency_overrides[
        authenticated_identity
    ] = lambda: (
        USER,
        "token",
    )

    try:

        with (
            patch(
                "backend.network.cloud_api.CloudRepository"
            ),

            patch(
                "backend.network.cloud_api.CloudReviewService"
            ) as cls,
        ):

            svc = cls.return_value

            svc.crop_image.return_value = {
                "image_url": "data:image/png;base64,eA=="
            }

            with TestClient(app) as client:

                response = client.post(
                    f"/api/questions/{QUESTION}/crop-image"
                    "?preview=true"
                )

            assert response.status_code == 200, response.text

            assert response.headers["cache-control"] == (
                "private, no-store"
            )

            svc.crop_image.assert_called_once_with(
                QUESTION,
                force=False,
                preview=True,
            )

    finally:

        app.dependency_overrides.clear()

        app.dependency_overrides.update(old)


def test_large_preview_keeps_persistent_crop_contract():

    repo = MagicMock()

    repo.user_id = USER
    repo.base_url = "https://project"

    repo.download_object.return_value = PDF

    service = CloudReviewService(repo)

    exam = {
        "id": EXAM,
        "source_path": PATH,
        "source_sha256": DIGEST,
    }

    question = {
        "id": QUESTION,
        "question_id": 1,
        "page_number": 1,
    }

    image_path = (
        f"{USER}/assets/{EXAM}/"
        f"question-{QUESTION}.png"
    )

    def render(
        pdf_path,
        number,
        page,
        output,
        **kwargs,
    ):

        Path(output).write_bytes(
            b"x" * (2 * 1024 * 1024 + 1)
        )

        return {
            "crop_status": "success",
            "page_number": 1,
            "source": "test",
        }

    with (
        patch.object(
            service,
            "_owned_crop_question",
            return_value=(exam, question),
        ),

        patch(
            "backend.cloud_review.SOURCE_PDF_CACHE",
            SourcePDFCache(),
        ),

        patch(
            "backend.cloud_review.crop_question_pdf",
            side_effect=render,
        ),

        patch.object(
            service,
            "_signed_image_url",
            return_value="https://project/image",
        ),
    ):

        result = service.crop_image(
            QUESTION,
            preview=True,
        )

    assert result["image_path"] == image_path

    assert result["image_url"] == (
        "https://project/image"
    )

    assert repo._request.call_count == 2


def test_parallel_pdf_and_images_finish_before_rpc(
    monkeypatch,
):

    monkeypatch.setenv(
        "QUIZPDF_PARALLEL_STORAGE_BUNDLE",
        "1",
    )

    monkeypatch.setenv(
        "QUIZPDF_STORAGE_UPLOAD_WORKERS",
        "2",
    )

    barrier = threading.Barrier(
        2,
        timeout=3,
    )

    finished = []

    lock = threading.Lock()

    def handler(request):

        if (
            request.method == "POST"
            and (
                "/pdfs/" in request.url.path
                or is_crop_post(request)
            )
        ):

            barrier.wait()

            with lock:
                finished.append(
                    request.url.path
                )

        elif "/rpc/" in request.url.path:

            assert len(finished) == 2

        return ok_response(request)

    with httpx.Client(
        transport=httpx.MockTransport(handler)
    ) as client:

        result = make_repository(
            client
        ).save_exam_bundle(
            *sample_bundle(1)
        )

    assert result["exam_id"] == "exam-123"


def test_parallel_failure_never_starts_rpc(
    monkeypatch,
):

    import pytest

    from backend.cloud_repository import (
        CloudRepositoryError,
    )

    monkeypatch.setenv(
        "QUIZPDF_PARALLEL_STORAGE_BUNDLE",
        "1",
    )

    monkeypatch.setenv(
        "QUIZPDF_STORAGE_UPLOAD_WORKERS",
        "2",
    )

    barrier = threading.Barrier(
        2,
        timeout=3,
    )

    paths = []

    lock = threading.Lock()

    def handler(request):

        with lock:
            paths.append(
                request.url.path
            )

        if (
            request.method == "POST"
            and (
                "/pdfs/" in request.url.path
                or is_crop_post(request)
            )
        ):

            barrier.wait()

            if "/pdfs/" in request.url.path:

                return httpx.Response(
                    403,
                    json={
                        "message": "forbidden",
                    },
                )

        return ok_response(request)

    with httpx.Client(
        transport=httpx.MockTransport(handler)
    ) as client:

        with pytest.raises(
            CloudRepositoryError
        ):

            make_repository(
                client
            ).save_exam_bundle(
                *sample_bundle(1)
            )

    assert not any(
        "/rpc/" in path
        for path in paths
    )
