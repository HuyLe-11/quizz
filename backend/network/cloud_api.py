"""Authenticated Supabase API for QuizPDF.

Use this app through backend.network.secure_app.
The authentication gateway verifies the caller's JWT.
"""

import logging
import hashlib
import os
import threading
import time
import uuid

from contextlib import asynccontextmanager
from typing import Annotated, Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

try:
    from backend.cloud_pipeline import process_cloud_pdf
    from backend.engine.parser_production_model import apply_presentation, DOCUMENT_KEY
    from backend.engine.parser_inline_media import project_media
    from backend.engine.api_content_layout import normalize_exam_items
    from backend.engine.exam_sections import ordered_exam_questions, section_metadata
    from backend.cloud_repository import (
        BUCKET,
        CloudRepository,
        CloudRepositoryError,
    )
    from backend.cloud_review import (
        CloudReviewError,
        CloudReviewService,
    )
    from backend.network.main import (
        MAX_PDF_BYTES,
        _question_response,
        _read_upload,
    )
    from backend.rag.gemini_service import (
        GeminiAPIError,
        GeminiService,
        GeminiServiceError,
        GeminiValidationError,
    )
    from backend.rag.syllabus_ingestion import SyllabusEmbeddingError
    from backend.rag.syllabus_parser import (
        SyllabusPDFEncryptedError,
        SyllabusPDFError,
        SyllabusPDFNoTextError,
    )
    from backend.rag.syllabus_rag_service import (
        SyllabusRAGError,
        SyllabusRAGPersistenceError,
        SyllabusRAGService,
    )
    from backend.rag.question_generation import (
        MAX_TOP_K as MAX_QUESTION_TOP_K,
        LearningExamNotFound,
        QuestionGenerationService,
        QuestionOutputError,
    )
    from backend.network.upload_jobs import (
        Progress,
        UploadJobManager,
        UploadQueueFull,
        Work,
        _public_failure,
    )
except ModuleNotFoundError as exc:
    if exc.name != "backend":
        raise

    from cloud_pipeline import process_cloud_pdf
    from engine.parser_production_model import apply_presentation, DOCUMENT_KEY
    from engine.parser_inline_media import project_media
    from engine.api_content_layout import normalize_exam_items
    from engine.exam_sections import ordered_exam_questions, section_metadata
    from cloud_repository import (
        BUCKET,
        CloudRepository,
        CloudRepositoryError,
    )
    from cloud_review import (
        CloudReviewError,
        CloudReviewService,
    )
    from network.main import (
        MAX_PDF_BYTES,
        _question_response,
        _read_upload,
    )
    from rag.gemini_service import (
        GeminiAPIError,
        GeminiService,
        GeminiServiceError,
        GeminiValidationError,
    )
    from rag.syllabus_ingestion import SyllabusEmbeddingError
    from rag.syllabus_parser import (
        SyllabusPDFEncryptedError,
        SyllabusPDFError,
        SyllabusPDFNoTextError,
    )
    from rag.syllabus_rag_service import (
        SyllabusRAGError,
        SyllabusRAGPersistenceError,
        SyllabusRAGService,
    )
    from rag.question_generation import (
        MAX_TOP_K as MAX_QUESTION_TOP_K,
        LearningExamNotFound,
        QuestionGenerationService,
        QuestionOutputError,
    )
    from network.upload_jobs import (
        Progress,
        UploadJobManager,
        UploadQueueFull,
        Work,
        _public_failure,
    )


logger = logging.getLogger("quizpdf")
logger.info("app=quizpdf cloud_api_loaded module=%s", __file__)

Identity = tuple[str, str]
SIGNED_URL_EXPIRATION_SECONDS = 600
MAX_SYLLABUS_PDF_BYTES = MAX_PDF_BYTES


class SyllabusSearchPayload(BaseModel):
    query: str = Field(min_length=1, max_length=8000)
    top_k: int = Field(default=10, ge=1, le=100)


class SyllabusQuestionGenerationPayload(BaseModel):
    topic: str = Field(min_length=1, max_length=300)
    question_count: int = Field(default=5, ge=1, le=10)
    difficulty: str = Field(default="medium", pattern="^(easy|medium|hard)$")
    language: str = Field(default="Vietnamese", min_length=1, max_length=40)
    top_k: int = Field(default=8, ge=1, le=MAX_QUESTION_TOP_K)
    exam_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,128}$")


class AttemptPayload(BaseModel):
    score: int = Field(ge=0, le=100)
    total_questions: int = Field(ge=0)
    correct_answers_count: int = Field(ge=0)
    time_spent: int = Field(ge=0)
    answers: dict[str, Any]
    question_results: list[dict[str, Any]]
    completed_at: int = Field(ge=0)


class RedAnswerConfirmation(BaseModel):
    answer: str | None


def authenticated_identity(
    request: Request,
) -> Identity:
    """Read identity set by the verified authentication gateway."""

    user_id = getattr(
        request.state,
        "supabase_user_id",
        None,
    )

    authorization = request.headers.get(
        "Authorization",
        "",
    )

    scheme, separator, token = (
        authorization.partition(" ")
    )

    if (
        not isinstance(user_id, str)
        or not user_id
        or not separator
        or scheme.lower() != "bearer"
        or not token.strip()
    ):
        raise HTTPException(
            status_code=401,
            detail="Phiên đăng nhập không hợp lệ.",
        )

    return user_id, token.strip()


CurrentIdentity = Annotated[
    Identity,
    Depends(authenticated_identity),
]


class ScopedUploadJobs:
    """Bind in-memory upload jobs to their submitting owner."""

    def __init__(self) -> None:
        self.manager = UploadJobManager()
        self.lock = threading.Lock()
        self.owners: dict[str, str] = {}

    def submit(
        self,
        owner_id: str,
        work,
    ) -> dict:
        with self.lock:
            job = self.manager.submit(work)
            self.owners[job["job_id"]] = owner_id

            if len(self.owners) > 256:
                for job_id in list(self.owners):
                    if self.manager.get(job_id) is None:
                        del self.owners[job_id]

            return job

    def get(
        self,
        owner_id: str,
        job_id: str,
    ) -> dict | None:
        with self.lock:
            if self.owners.get(job_id) != owner_id:
                return None

            return self.manager.get(job_id)

    def shutdown(self) -> None:
        self.manager.shutdown()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("VERCEL"):
        app.state.cloud_jobs = ScopedUploadJobs()
    else:
        from .durable_upload_jobs import DurableUploadJobs
        app.state.cloud_jobs = await run_in_threadpool(DurableUploadJobs)

    try:
        yield
    finally:
        await run_in_threadpool(
            app.state.cloud_jobs.shutdown
        )


app = FastAPI(
    title="QuizPDF Cloud API",
    lifespan=lifespan,
)


@app.exception_handler(CloudRepositoryError)
async def handle_cloud_repository_error(
    request: Request,
    exc: CloudRepositoryError,
):
    logger.error(
        "cloud=request_failed path=%s error=%s",
        request.url.path,
        exc,
    )

    return JSONResponse(
        status_code=502,
        content={
            "detail": (
                "Chưa thể hoàn tất thao tác. "
                "Vui lòng kiểm tra kết nối và trạng thái dữ liệu trước khi thử lại."
            ),
        },
    )


@app.exception_handler(CloudReviewError)
async def handle_cloud_review_error(
    request: Request,
    exc: CloudReviewError,
):
    logger.warning(
        "cloud=review_failed path=%s "
        "status=%d detail=%s",
        request.url.path,
        exc.status_code,
        str(exc),
    )

    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": str(exc),
        },
    )


def _validate_image_path(
    repository: CloudRepository,
    image_path: str,
) -> None:
    """Reject any image outside the authenticated user's prefix."""
    prefix = f"{repository.user_id}/assets/"

    if (
        not isinstance(image_path, str)
        or not image_path.startswith(prefix)
        or len(image_path) <= len(prefix)
    ):
        raise CloudRepositoryError(
            "Question image is outside the user's Storage path."
        )


def _signed_image_url(
    repository: CloudRepository,
    image_path: str | None,
) -> str | None:
    """Create one signed URL for the existing review endpoints."""
    if not image_path:
        return None

    _validate_image_path(repository, image_path)
    encoded = quote(image_path, safe="/")

    result = repository._request(
        "POST",
        f"/storage/v1/object/sign/{BUCKET}/{encoded}",
        json_data={
            "expiresIn": SIGNED_URL_EXPIRATION_SECONDS,
        },
    )

    if not isinstance(result, dict):
        raise CloudRepositoryError(
            "Invalid Storage signed URL response."
        )

    signed_path = (
        result.get("signedURL")
        or result.get("signedUrl")
    )

    if not isinstance(signed_path, str):
        raise CloudRepositoryError(
            "Storage did not return a signed URL."
        )

    if signed_path.startswith("/storage/v1/"):
        return repository.base_url + signed_path

    if signed_path.startswith("/object/sign/"):
        return (
            repository.base_url
            + "/storage/v1"
            + signed_path
        )

    expected_prefix = (
        repository.base_url
        + "/storage/v1/object/sign/"
    )

    if signed_path.startswith(expected_prefix):
        return signed_path

    raise CloudRepositoryError(
        "Storage returned an unexpected URL."
    )


def _normalize_batch_signed_url(
    repository: CloudRepository,
    image_path: str,
    signed_path: str,
) -> str:
    """Verify that each signed URL targets its requested private image.

    The Storage API may return a path relative to /storage/v1,
    a full Storage path, or an absolute URL. Never accept an
    unrelated origin or an image path belonging to another item.
    """
    if signed_path.startswith("/storage/v1/object/sign/"):
        url = repository.base_url + signed_path
    elif signed_path.startswith("/object/sign/"):
        url = (
            repository.base_url
            + "/storage/v1"
            + signed_path
        )
    elif signed_path.startswith(
        repository.base_url + "/storage/v1/object/sign/"
    ):
        url = signed_path
    elif signed_path.startswith(
        quote(image_path, safe="/") + "?"
    ):
        url = (
            f"{repository.base_url}/storage/v1/object/sign/"
            f"{BUCKET}/{signed_path}"
        )
    else:
        raise CloudRepositoryError(
            "Storage returned an unexpected batch signed URL."
        )

    parsed = urlsplit(url)
    base = urlsplit(repository.base_url)

    expected_path = (
        f"/storage/v1/object/sign/{BUCKET}/{image_path}"
    )

    if (
        parsed.scheme != base.scheme
        or parsed.netloc != base.netloc
        or unquote(parsed.path) != expected_path
        or not parse_qs(parsed.query).get("token")
    ):
        raise CloudRepositoryError(
            "Storage signed URL does not match its requested image."
        )

    return url


def _signed_image_urls(
    repository: CloudRepository,
    image_paths: list[str],
) -> dict[str, str]:
    """Sign all distinct private image paths in one Storage request.

    The result is mapped by object path, never by response order.
    The single-image path remains backward compatible.
    """
    paths = list(dict.fromkeys(image_paths))

    for image_path in paths:
        _validate_image_path(repository, image_path)

    if not paths:
        return {}

    if len(paths) == 1:
        path = paths[0]
        signed_url = _signed_image_url(repository, path)

        if signed_url is None:
            raise CloudRepositoryError(
                "Storage did not return a signed URL."
            )

        return {path: signed_url}

    started = time.monotonic()

    result = repository._request(
        "POST",
        f"/storage/v1/object/sign/{BUCKET}",
        json_data={
            "expiresIn": SIGNED_URL_EXPIRATION_SECONDS,
            "paths": paths,
        },
    )

    if not isinstance(result, list):
        raise CloudRepositoryError(
            "Storage returned an invalid batch signing response."
        )

    requested = set(paths)
    signed_urls: dict[str, str] = {}

    for entry in result:
        if not isinstance(entry, dict):
            raise CloudRepositoryError(
                "Storage returned an invalid signed URL entry."
            )

        path = entry.get("path")

        if (
            not isinstance(path, str)
            or path not in requested
            or path in signed_urls
        ):
            raise CloudRepositoryError(
                "Storage returned an unexpected or duplicate image path."
            )

        if entry.get("error"):
            raise CloudRepositoryError(
                "Storage failed to sign one or more images."
            )

        signed_path = (
            entry.get("signedURL")
            or entry.get("signedUrl")
        )

        if not isinstance(signed_path, str):
            raise CloudRepositoryError(
                "Storage omitted a signed image URL."
            )

        signed_urls[path] = _normalize_batch_signed_url(
            repository,
            path,
            signed_path,
        )

    if len(signed_urls) != len(requested):
        raise CloudRepositoryError(
            "Storage returned an incomplete set of signed URLs."
        )

    logger.info(
        "cloud=image_signing status=completed images=%d "
        "requests=1 duration_seconds=%.2f",
        len(paths),
        time.monotonic() - started,
    )

    return signed_urls


def _preserve_section_boundary(item, question):
    """Restore a verified leading section block in display text."""

    import re
    import unicodedata

    blocks = question.get("question_content") or []
    text = item.get("question")

    if len(blocks) < 2 or not isinstance(text, str):
        return

    first = blocks[0]

    if not isinstance(first, dict) or first.get("type") != "text":
        return

    heading = first.get("value")

    if not isinstance(heading, str):
        return

    def fold(value):
        return "".join(
            c for c in unicodedata.normalize(
                "NFD", value.casefold()
            )
            if not unicodedata.combining(c)
        ).replace("đ", "d")

    prefix = (
        r"^(?:phan|part|section)\s+"
        r"(?:[ivxlcdm]+|\d+)\s*[.:)\-–—]"
    )

    heading = re.sub(
        r"^\s*#{1,6}\s+",
        "",
        heading,
    ).strip()

    if not re.match(
        prefix,
        fold(" ".join(heading.split())),
    ):
        return

    expected = heading.split()

    start = re.match(
        r"\s*(?:#{1,6}[ \t]+)?",
        text,
    ).end()

    words = list(
        re.finditer(r"\S+", text[start:])
    )

    if len(words) <= len(expected):
        return

    actual = [
        fold(m.group())
        for m in words[:len(expected)]
    ]

    if actual != [
        fold(w) for w in expected
    ]:
        return

    end = (
        start
        + words[len(expected) - 1].end()
    )

    rest = text[end:].lstrip()

    if rest:
        item["question"] = (
            text[:end] + "\n\n" + rest
        )


def _cloud_exam_response(
    repository: CloudRepository,
    exam: dict,
) -> dict:
    prepared: list[tuple[dict, str | None, dict]] = []
    image_paths: list[str] = []

    for question in ordered_exam_questions(exam["questions"]):
        item = apply_presentation(_question_response(question), question, exam)
        asset = question.get("asset")

        image_path = (
            asset.get("image_path")
            if isinstance(asset, dict)
            else None
        )

        if image_path is not None:
            _validate_image_path(repository, image_path)

        if image_path:
            image_paths.append(image_path)

        inline = project_media(item, question, exam)
        prefix = f"{repository.user_id}/assets/{exam['id']}/"
        for path in inline.values():
            if not isinstance(path, str) or not path.startswith(prefix) or not path[len(prefix):].startswith("question-") or "/" in path[len(prefix):] or "\\" in path:
                raise CloudRepositoryError("Invalid inline media path.")
        image_paths.extend(inline.values())
        _preserve_section_boundary(item, question)
        item.update(section_metadata(question))
        prepared.append((item, image_path, inline))

    signed_urls = _signed_image_urls(
        repository,
        image_paths,
    )

    questions = []

    for item, image_path, inline in prepared:
        if inline:
            item["inline_images"] = {key: signed_urls[path] for key, path in inline.items()}
        item["question_image_url"] = (
            signed_urls[image_path]
            if image_path
            else None
        )
        questions.append(item)

    normalize_exam_items(questions)

    return {
        "id": exam["id"],
        "subject_id": (
            exam.get("subject") or "uploaded"
        ),
        "title": exam["name"],
        "document_context": (exam.get("extra") or {}).get(DOCUMENT_KEY, ""),
        "question_count": len(questions),
        "questions": questions,
        "source_file": exam.get("source_file"),
        "uploaded_at": exam.get("uploaded_at"),
        "has_source_pdf": bool(
            exam.get("source_path")
        ),
    }


@app.get("/api/health")
def health():
    return {
        "success": True,
        "data": {
            "status": "ok",
            "storage_backend": "supabase",
        },
    }


async def _read_syllabus_upload(file: UploadFile) -> tuple[bytes, str]:
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    media_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    if not filename.lower().endswith(".pdf") or media_type != "application/pdf":
        await file.close()
        raise HTTPException(
            status_code=415,
            detail="Upload a PDF file with the application/pdf content type.",
        )

    try:
        contents = await file.read(MAX_SYLLABUS_PDF_BYTES + 1)
    finally:
        await file.close()
    if len(contents) > MAX_SYLLABUS_PDF_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Syllabus PDF exceeds the {MAX_SYLLABUS_PDF_BYTES // (1024 * 1024)} MiB limit.",
        )
    if not contents:
        raise HTTPException(status_code=400, detail="The uploaded PDF is empty.")
    return contents, filename


def _syllabus_public_document(document: dict[str, Any]) -> dict[str, Any]:
    """Return safe metadata only; never expose storage paths or vectors."""
    metadata = document.get("metadata") or {}
    public_metadata = {
        key: metadata[key]
        for key in ("embedding_model", "embedding_dimensions")
        if isinstance(metadata, dict) and key in metadata
    }
    return {
        "document_id": document.get("id"),
        "title": document.get("title"),
        "subject": document.get("subject"),
        "source_file": document.get("source_file"),
        "processing_status": document.get("processing_status"),
        "created_at": document.get("created_at"),
        "updated_at": document.get("updated_at"),
        "metadata": public_metadata,
    }


def _syllabus_http_error(exc: SyllabusRAGError) -> HTTPException:
    cause: BaseException | None = exc
    seen: set[int] = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        message = str(cause)
        if isinstance(cause, SyllabusPDFNoTextError):
            return HTTPException(status_code=422, detail=message)
        if isinstance(cause, (SyllabusPDFEncryptedError, SyllabusPDFError)):
            return HTTPException(status_code=400, detail=message)
        if isinstance(cause, SyllabusEmbeddingError):
            if "HTTP 429" in message:
                return HTTPException(
                    status_code=503,
                    detail="Dịch vụ AI đang bận. Vui lòng thử lại sau.",
                    headers={"Retry-After": "30"},
                )
            return HTTPException(
                status_code=502,
                detail="Chưa thể xử lý toàn bộ đề cương. Vui lòng thử lại sau.",
            )
        if "GEMINI_API_KEY" in message:
            return HTTPException(
                status_code=503,
                detail="Dịch vụ xử lý đề cương tạm thời không khả dụng.",
            )
        cause = cause.__cause__ or cause.__context__
    if isinstance(exc, SyllabusRAGPersistenceError):
        return HTTPException(
            status_code=502,
            detail="Chưa thể xác nhận đề cương đã được lưu. Vui lòng thử lại thao tác hiện tại.",
        )
    return HTTPException(
        status_code=502,
        detail="Không thể hoàn tất xử lý đề cương. Vui lòng thử lại sau.",
    )


def _ingest_syllabus_sync(
    identity: Identity,
    contents: bytes,
    filename: str,
    title: str,
    subject: str | None,
    document_id: str | None,
):
    with CloudRepository(*identity) as repository:
        source_digest = hashlib.sha256(contents).hexdigest()
        if document_id is not None:
            existing = repository.get_syllabus_document(document_id)
            if existing is not None:
                metadata = existing.get("metadata") or {}
                if (
                    metadata.get("source_sha256") != source_digest
                    or existing.get("title") != title
                    or existing.get("subject") != subject
                    or existing.get("source_file") != filename
                ):
                    raise HTTPException(
                        status_code=409,
                        detail="document_id is already associated with different syllabus input.",
                    )
                counts = existing.get("syllabus_chunks") or []
                count = counts[0].get("count", 0) if counts and isinstance(counts[0], dict) else 0
                return {
                    "document_id": existing["id"],
                    "status": existing.get("processing_status", "completed"),
                    "chunk_count": count,
                }
        service = SyllabusRAGService(repository)
        result = service.ingest_and_persist(
            contents,
            title=title,
            subject=subject,
            source_file=filename,
            document_id=document_id,
            metadata={"source_sha256": source_digest},
        )
        return {
            "document_id": result.document_id,
            "status": "completed",
            "chunk_count": result.chunk_count,
        }


@app.post("/api/syllabi")
async def create_syllabus(
    identity: CurrentIdentity,
    file: UploadFile = File(...),
    title: str = Form(...),
    subject: str | None = Form(None),
    document_id: str | None = Form(None),
):
    if not title.strip():
        await file.close()
        raise HTTPException(status_code=422, detail="title must not be empty.")
    if subject is not None and not subject.strip():
        subject = None
    if document_id is not None:
        try:
            document_id = str(uuid.UUID(document_id))
        except (ValueError, TypeError, AttributeError) as exc:
            await file.close()
            raise HTTPException(status_code=422, detail="document_id must be a UUID.") from exc
    contents, filename = await _read_syllabus_upload(file)
    try:
        result = await run_in_threadpool(
            _ingest_syllabus_sync,
            identity,
            contents,
            filename,
            title.strip(),
            subject,
            document_id,
        )
    except SyllabusRAGError as exc:
        http_error = _syllabus_http_error(exc)
        if isinstance(exc, SyllabusRAGPersistenceError):
            cause = exc.__cause__
            logger.error(
                "rag=syllabus stage=api_persistence status=failed document_id=%s "
                "http_status=%s error_code=%s error_type=%s",
                exc.prepared.document_id,
                getattr(cause, "status_code", None) or "none",
                getattr(cause, "error_code", None) or "unknown",
                type(cause).__name__ if cause is not None else "unknown",
            )
            http_error.headers = {
                **(http_error.headers or {}),
                "X-Syllabus-Document-ID": exc.prepared.document_id,
            }
        raise http_error from exc

    return {
        "success": True,
        "data": {
            "document_id": result["document_id"],
            "title": title.strip(),
            "subject": subject,
            "status": result["status"],
            "chunk_count": result["chunk_count"],
        },
    }


@app.get("/api/syllabi")
def list_syllabi(identity: CurrentIdentity):
    with CloudRepository(*identity) as repository:
        documents = repository.list_syllabus_documents()
    return {
        "success": True,
        "data": [_syllabus_public_document(document) for document in documents],
    }


@app.get("/api/syllabi/{document_id}")
def get_syllabus(document_id: str, identity: CurrentIdentity):
    try:
        with CloudRepository(*identity) as repository:
            document = repository.get_syllabus_document(document_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="document_id must be a UUID.") from exc
    if document is None:
        raise HTTPException(status_code=404, detail="Syllabus not found.")
    return {"success": True, "data": _syllabus_public_document(document)}


def _search_syllabus_sync(
    identity: Identity,
    document_id: str,
    query: str,
    top_k: int,
) -> list[dict[str, Any]] | None:
    with CloudRepository(*identity) as repository:
        document = repository.get_syllabus_document(document_id)
        if document is None:
            return None
        gemini = GeminiService()
        try:
            vector = gemini.embed_text(
                query,
                task_type="RETRIEVAL_QUERY",
                output_dimensionality=1536,
            )
        finally:
            gemini.close()
        return repository.match_syllabus_chunks(
            vector,
            match_count=top_k,
            document_id=document_id,
        )


@app.post("/api/syllabi/{document_id}/search")
async def search_syllabus(
    document_id: str,
    payload: SyllabusSearchPayload,
    identity: CurrentIdentity,
):
    if not payload.query.strip():
        raise HTTPException(status_code=422, detail="query must not be empty.")
    try:
        matches = await run_in_threadpool(
            _search_syllabus_sync,
            identity,
            document_id,
            payload.query.strip(),
            payload.top_k,
        )
    except GeminiAPIError as exc:
        if exc.status_code == 429:
            raise HTTPException(
                status_code=503,
                detail="Dịch vụ AI đang bận. Vui lòng thử lại sau.",
                headers={"Retry-After": "30"},
            ) from exc
        raise HTTPException(
            status_code=502,
            detail="Không thể tìm nội dung phù hợp lúc này. Vui lòng thử lại sau.",
        ) from exc
    except GeminiValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Dịch vụ tìm kiếm nội dung tạm thời không khả dụng.",
        ) from exc

    if matches is None:
        raise HTTPException(status_code=404, detail="Syllabus not found.")
    return {
        "success": True,
        "data": {
            "document_id": document_id,
            "query": payload.query.strip(),
            "matches": [
                {
                    "chunk_id": match.get("chunk_id"),
                    "chunk_index": match.get("chunk_index"),
                    "content": match.get("content"),
                    "similarity": match.get("similarity"),
                    "source_pages": match.get("source_pages"),
                    "section_heading": match.get("section_heading"),
                }
                for match in matches
            ],
        },
    }


def _generate_syllabus_questions_sync(
    identity: Identity,
    document_id: str,
    payload: SyllabusQuestionGenerationPayload,
) -> Any:
    with CloudRepository(*identity) as repository:
        service = QuestionGenerationService()
        try:
            return service.generate(
                repository,
                document_id=document_id,
                topic=payload.topic.strip(),
                question_count=payload.question_count,
                difficulty=payload.difficulty,
                language=payload.language.strip(),
                top_k=payload.top_k,
                exam_id=payload.exam_id,
            )
        finally:
            service.close()


@app.post("/api/syllabi/{document_id}/generate")
async def generate_syllabus_questions(
    document_id: str,
    payload: SyllabusQuestionGenerationPayload,
    identity: CurrentIdentity,
):
    if not payload.topic.strip() or not payload.language.strip():
        raise HTTPException(status_code=422, detail="topic and language must not be empty.")
    try:
        result = await run_in_threadpool(
            _generate_syllabus_questions_sync, identity, document_id, payload
        )
    except LearningExamNotFound as exc:
        raise HTTPException(status_code=404, detail="Exam not found.") from exc
    except GeminiAPIError as exc:
        if exc.status_code == 429:
            raise HTTPException(
                status_code=503,
                detail="Dịch vụ AI đang bận. Vui lòng thử lại sau.",
                headers={"Retry-After": "30"},
            ) from exc
        raise HTTPException(
            status_code=502,
            detail="Không thể tạo câu hỏi lúc này. Vui lòng thử lại sau.",
        ) from exc
    except QuestionOutputError as exc:
        logger.warning("rag=question_generation output_validation=failed reason=%s", str(exc))
        raise HTTPException(
            status_code=502,
            detail="Bộ câu hỏi chưa đạt yêu cầu. Vui lòng tạo lại.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except GeminiServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Dịch vụ tạo câu hỏi tạm thời không khả dụng.",
        ) from exc

    if result is None:
        raise HTTPException(status_code=404, detail="Syllabus not found.")
    return {
        "success": True,
        "data": {
            "document_id": result.document_id,
            "document_title": result.document_title,
            "topic": result.topic,
            "status": result.status,
            "message": result.message,
            "questions": [
                {
                    "question": question.question,
                    "options": [
                        {"label": chr(ord("A") + index), "content": option}
                        for index, option in enumerate(question.options)
                    ],
                    "correct_answer_index": question.correct_answer_index,
                    "correct_answer": chr(ord("A") + question.correct_answer_index),
                    "explanation": question.explanation,
                    "difficulty": question.difficulty,
                    "grounding_type": question.grounding_type,
                    "source_references": list(question.source_references),
                }
                for question in result.questions
            ],
        },
    }


@app.get("/api/exams")
def list_exams(
    identity: CurrentIdentity,
):
    with CloudRepository(*identity) as repository:
        exams = repository.list_exams()

    return {
        "success": True,
        "data": exams,
    }


class ExamRenamePayload(BaseModel):
    name: str = Field(
        min_length=1,
        max_length=120,
    )


@app.patch("/api/exams/{exam_id}")
def rename_exam(
    exam_id: str,
    payload: ExamRenamePayload,
    identity: CurrentIdentity,
):
    name = payload.name.strip()

    if not name:
        raise HTTPException(
            status_code=422,
            detail="Tên bài kiểm tra không được để trống.",
        )

    with CloudRepository(*identity) as repository:
        result = repository.rename_exam(
            exam_id,
            name,
        )

    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy đề thi.",
        )

    return {
        "success": True,
        "data": result,
    }


@app.get("/api/exams/{exam_id}")
def get_exam(
    exam_id: str,
    identity: CurrentIdentity,
):
    started = time.monotonic()

    with CloudRepository(*identity) as repository:
        exam = repository.get_exam_record(exam_id)

        if exam is None:
            raise HTTPException(
                status_code=404,
                detail="Không tìm thấy đề thi.",
            )

        result = _cloud_exam_response(
            repository,
            exam,
        )

    logger.info(
        "cloud=exam_read status=completed exam=%s "
        "questions=%d duration_seconds=%.2f",
        exam_id,
        result["question_count"],
        time.monotonic() - started,
    )

    return {
        "success": True,
        "data": result,
    }


@app.post("/api/upload")
async def upload_pdf(
    identity: CurrentIdentity,
    file: UploadFile = File(...),
    model: str = Form("PaddleOCR-VL-1.6"),
):
    """Legacy synchronous upload using Supabase persistence."""

    contents, filename = await _read_upload(
        file,
        model,
    )

    result = await run_in_threadpool(
        process_cloud_pdf,
        contents,
        filename,
        model,
        identity[0],
        identity[1],
    )

    return {
        "success": True,
        "data": result,
    }


def _run_sync_upload_job(work: Work) -> dict[str, Any]:
    """Execute an upload job synchronously inside serverless runtimes (e.g. Vercel)."""
    job_id = str(uuid.uuid4())
    current_phase = "starting"

    def update_phase(phase: str) -> None:
        nonlocal current_phase
        current_phase = phase

    try:
        result = work(update_phase)
    except HTTPException as exc:
        logger.info(
            "job=%s status=failed http_status=%s",
            job_id,
            exc.status_code,
        )
        return {
            "job_id": job_id,
            "status": "failed",
            "phase": current_phase,
            "result": None,
            "error": str(exc.detail),
            "error_status": exc.status_code,
        }
    except Exception as exc:
        status_code, message = _public_failure(exc)
        logger.exception(
            "job=%s status=failed http_status=%d error_type=%s",
            job_id,
            status_code,
            type(exc).__name__,
        )
        return {
            "job_id": job_id,
            "status": "failed",
            "phase": current_phase,
            "result": None,
            "error": message,
            "error_status": status_code,
        }

    logger.info("job=%s status=completed", job_id)
    return {
        "job_id": job_id,
        "status": "completed",
        "phase": "completed",
        "result": result,
        "error": None,
        "error_status": None,
    }


@app.post(
    "/api/upload/jobs",
    status_code=202,
)
async def create_upload_job(
    request: Request,
    response: Response,
    identity: CurrentIdentity,
    file: UploadFile = File(...),
    model: str = Form("PaddleOCR-VL-1.6"),
):
    contents, filename = await _read_upload(
        file,
        model,
    )

    owner_id, access_token = identity

    def run_pipeline(progress: Progress):
        return process_cloud_pdf(
            contents,
            filename,
            model,
            owner_id,
            access_token,
            progress,
        )

    if os.getenv("VERCEL"):
        job = await run_in_threadpool(
            _run_sync_upload_job,
            run_pipeline,
        )
        response.status_code = 200
        response.headers["Cache-Control"] = "no-store"
        return {
            "success": True,
            "data": job,
        }

    jobs: ScopedUploadJobs = (
        request.app.state.cloud_jobs
    )

    try:
        job = jobs.submit(
            owner_id,
            run_pipeline,
        )
    except UploadQueueFull as exc:
        raise HTTPException(
            status_code=429,
            detail="Hàng đợi PDF đã đầy.",
            headers={"Retry-After": "5"},
        ) from exc

    response.headers["Location"] = (
        f"/api/upload/jobs/{job['job_id']}"
    )
    response.headers["Retry-After"] = "2"
    response.headers["Cache-Control"] = "no-store"

    return {
        "success": True,
        "data": job,
    }


@app.get("/api/upload/jobs/{job_id}")
def get_upload_job(
    job_id: str,
    request: Request,
    response: Response,
    identity: CurrentIdentity,
):
    jobs: ScopedUploadJobs = (
        request.app.state.cloud_jobs
    )

    job = jobs.get(
        identity[0],
        job_id,
    )

    if job is None:
        raise HTTPException(
            status_code=404,
            detail="Không tìm thấy tác vụ xử lý PDF.",
        )

    response.headers["Cache-Control"] = "no-store"

    if job["status"] in {"queued", "processing"}:
        response.headers["Retry-After"] = "2"

    return {
        "success": True,
        "data": job,
    }


@app.post(
    "/api/questions/{question_record_id}/crop-image"
)
def crop_question_image(
    question_record_id: str,
    identity: CurrentIdentity,
    response: Response,
    force: bool = False,
    preview: bool = False,
):
    """Create or retrieve an owner-scoped cropped image."""

    with CloudRepository(*identity) as repository:
        service = CloudReviewService(repository)

        result = service.crop_image(
            question_record_id,
            force=force,
            **({"preview": True} if preview else {}),
        )

    response.headers["Cache-Control"] = "private, no-store"

    return {
        "success": True,
        "data": result,
    }


@app.post(
    "/api/questions/{question_record_id}/detect-red-mark"
)
def detect_question_red_mark(
    question_record_id: str,
    identity: CurrentIdentity,
    force: bool = False,
):
    """Detect red answer markings in the private source PDF."""

    with CloudRepository(*identity) as repository:
        service = CloudReviewService(repository)

        result = service.detect_red_mark(
            question_record_id,
            force=force,
        )

    return {
        "success": True,
        "data": result,
    }


@app.patch(
    "/api/questions/{question_record_id}/red-mark-confirmation"
)
def confirm_question_red_mark(
    question_record_id: str,
    payload: RedAnswerConfirmation,
    identity: CurrentIdentity,
):
    """Persist an explicitly selected answer with owner RLS."""

    with CloudRepository(*identity) as repository:
        service = CloudReviewService(repository)

        result = service.confirm_red_answer(
            question_record_id,
            payload.answer,
        )

    return {
        "success": True,
        "data": result,
    }


@app.post("/api/exams/{exam_id}/attempts")
def create_attempt(
    exam_id: str,
    payload: AttemptPayload,
    identity: CurrentIdentity,
):
    with CloudRepository(*identity) as repository:
        exam = repository.get_exam_record(exam_id)

        if exam is None:
            raise HTTPException(
                status_code=404,
                detail="Không tìm thấy đề thi.",
            )

        attempt = payload.model_dump()
        attempt["id"] = str(uuid.uuid4())
        attempt["exam_id"] = exam_id

        result = repository.save_attempt(
            attempt
        )

    return {
        "success": True,
        "data": result,
    }


@app.get("/api/attempts")
def list_attempts(
    identity: CurrentIdentity,
):
    with CloudRepository(*identity) as repository:
        attempts = repository.list_attempts()

    return {
        "success": True,
        "data": attempts,
    }


# Direct-upload path: the backend chooses the object identifier
# and never trusts a caller-supplied Storage path.

class DirectUploadSpec(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    model: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=1, le=30 * 1024 * 1024)


class DirectUploadJobSpec(DirectUploadSpec):
    exam_id: uuid.UUID


def _direct_plan(owner_id: str, payload: DirectUploadSpec) -> str:
    import json

    try:
        from backend.cloud_checkpoint import CloudOCRCheckpoint
        from backend.network.main import ALLOWED_MODELS
    except ModuleNotFoundError as exc:
        if exc.name != "backend":
            raise
        from cloud_checkpoint import CloudOCRCheckpoint
        from network.main import ALLOWED_MODELS

    if (
        payload.model not in ALLOWED_MODELS
        or not payload.filename.lower().endswith(".pdf")
    ):
        raise HTTPException(
            400,
            "PDF hoặc mô hình OCR không hợp lệ.",
        )

    checkpoint = CloudOCRCheckpoint.from_digest(
        owner_id,
        payload.filename,
        payload.model,
        payload.sha256,
    )

    cached = checkpoint.load()

    if cached is not None:
        return str(uuid.UUID(cached.exam["id"]))

    # Stable identifier for retries of the same upload.
    return str(uuid.uuid5(
        uuid.UUID(owner_id),
        json.dumps([
            "quizpdf-direct-v1",
            payload.filename,
            payload.model,
            payload.sha256,
        ], ensure_ascii=False),
    ))


@app.post("/api/upload/direct-plan")
def create_direct_plan(
    payload: DirectUploadSpec,
    identity: CurrentIdentity,
):
    exam_id = _direct_plan(identity[0], payload)

    return {
        "success": True,
        "data": {
            "exam_id": exam_id,
            "source_path": f"{identity[0]}/pdfs/{exam_id}.pdf",
        },
    }


def _run_direct_upload(
    payload: DirectUploadJobSpec,
    identity: Identity,
    progress: Progress,
):
    import hashlib

    owner_id, token = identity
    exam_id = str(payload.exam_id)

    if _direct_plan(owner_id, payload) != exam_id:
        raise HTTPException(
            409,
            "Phiên upload đã thay đổi. Hãy tạo lại kế hoạch upload.",
        )

    path = f"{owner_id}/pdfs/{exam_id}.pdf"

    with CloudRepository(owner_id, token) as repository:
        existing = repository.get_exam_record(exam_id)

        if existing is not None:
            if (
                existing.get("source_sha256") != payload.sha256
                or existing.get("source_path") != path
                or existing.get("source_file") != payload.filename
                or (existing.get("extra") or {}).get("ocr_model") != payload.model
            ):
                raise HTTPException(
                    409,
                    "Đề thi không khớp dữ liệu nguồn.",
                )

            return {
                "exam_id": exam_id,
                "title": existing["name"],
                "question_count": len(existing.get("questions") or []),
            }

        started = time.monotonic()

        contents = repository.download_object(path)

        if (
            len(contents) != payload.size
            or not contents.startswith(b"%PDF-")
            or hashlib.sha256(contents).hexdigest() != payload.sha256
        ):
            raise HTTPException(
                422,
                "PDF trên Storage không khớp dữ liệu đã chọn.",
            )

        logger.info(
            "cloud=direct_source status=verified bytes=%d duration_seconds=%.2f",
            len(contents),
            time.monotonic() - started,
        )

    return process_cloud_pdf(
        contents,
        payload.filename,
        payload.model,
        owner_id,
        token,
        progress,
        direct_exam_id=exam_id,
    )


@app.post("/api/upload/direct-jobs", status_code=202)
def create_direct_job(
    payload: DirectUploadJobSpec,
    request: Request,
    response: Response,
    identity: CurrentIdentity,
):
    if _direct_plan(identity[0], payload) != str(payload.exam_id):
        raise HTTPException(
            409,
            "Phiên upload không hợp lệ.",
        )

    if os.getenv("VERCEL"):
        job = _run_sync_upload_job(
            lambda progress: _run_direct_upload(
                payload,
                identity,
                progress,
            ),
        )
        response.status_code = 200
        response.headers["Cache-Control"] = "no-store"
        return {
            "success": True,
            "data": job,
        }

    try:
        job = request.app.state.cloud_jobs.submit(
            identity[0],
            lambda progress: _run_direct_upload(
                payload,
                identity,
                progress,
            ),
        )
    except UploadQueueFull as exc:
        raise HTTPException(
            429,
            "Hàng đợi PDF đã đầy.",
            headers={"Retry-After": "5"},
        ) from exc

    response.headers["Location"] = (
        f"/api/upload/jobs/{job['job_id']}"
    )
    response.headers["Retry-After"] = "2"
    response.headers["Cache-Control"] = "no-store"

    return {
        "success": True,
        "data": job,
    }
