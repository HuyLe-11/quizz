"""Prefer a verified PDF text layer in fast mode; PaddleOCR is the only OCR."""

from __future__ import annotations

import logging
import os
import time
import unicodedata

from pathlib import Path
from typing import Any

import pymupdf

from .paddle_resilient import recognize_pdf

from .parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)

from .quiz_parser import (
    QUESTION_START,
    _strip_answer_key_pages,
)


logger = logging.getLogger("quizpdf")


def _has_text(blocks):
    return any(
        isinstance(block, dict)
        and isinstance(block.get("value"), str)
        and block["value"].strip()
        for block in blocks or []
    )


def _native_pages(
    path: str,
) -> tuple[list[str] | None, str]:
    """Accept straightforward, complete text-only multiple-choice PDFs."""

    pages = []

    flags = (
        pymupdf.TEXTFLAGS_TEXT
        & ~pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE
    )

    with pymupdf.open(path) as doc:

        if doc.needs_pass or not len(doc):
            return None, "unreadable_pdf"

        for page in doc:

            if page.rotation:
                return None, "rotated_page"

            text = page.get_text(
                "text",
                flags=flags,
                sort=True,
            ).strip()

            if sum(c.isalpha() for c in text) < 40:
                return None, "sparse_text"

            if any(
                c == "\ufffd"
                or unicodedata.category(c) in {"Co", "Cs"}
                or (
                    unicodedata.category(c) == "Cc"
                    and c not in "\r\n\t"
                )
                for c in text
            ):
                return None, "invalid_glyphs"

            # Do not silently drop visual content
            # or attempt to reconstruct diagrams.
            if page.get_image_info() or page.get_drawings():
                return None, "visual_content"

            pages.append(text)

    body_pages = _strip_answer_key_pages(pages)

    headings = [
        int(match.group(1))
        for page in body_pages
        for line in page.splitlines()
        if (match := QUESTION_START.match(line))
    ]

    if not headings:
        return None, "no_explicit_headings"

    questions = parse_text_questions(
        normalize_option_layout(pages),
        Path(path).stem,
    )

    parsed_headings = [
        question.get(
            "source_question_number",
            question.get("question_id"),
        )
        for question in questions
    ]

    if headings != parsed_headings:
        return None, "question_count_or_order"

    for question in questions:

        options = question.get("mcp_options") or []

        if (
            question.get("type") != "mcp"
            or question.get("parse_fallback")
            or question.get("requires_source_image")
            or question.get("parser_warning")
            or not _has_text(
                question.get("question_content")
            )
            or len(options) != 4
            or [
                option.get("label")
                for option in options
            ] != list("ABCD")
            or not all(
                _has_text(option.get("content"))
                for option in options
            )
        ):
            return None, "uncertain_question_structure"

    return pages, "accepted"


def recognize_pdf_smart(
    path: str,
    model: str,
    *,
    user_id: str | None = None,
    filename: str | None = None,
) -> tuple[str, dict[str, Any]]:

    mode = os.getenv(
        "QUIZPDF_OCR_MODE",
        "paddle",
    ).strip().lower()

    if mode not in {"paddle", "auto", "fast"}:
        raise ValueError(
            "QUIZPDF_OCR_MODE must be "
            "'paddle', 'auto' or 'fast'."
        )

    if (user_id is None) != (filename is None):
        raise ValueError(
            "OCR journal requires both "
            "user_id and filename."
        )

    if mode == "fast" and model in {
        "PaddleOCR-VL-1.6",
        "PP-OCRv6",
    }:

        started = time.monotonic()

        try:
            pages, reason = _native_pages(path)

        except (
            OSError,
            ValueError,
            RuntimeError,
            TypeError,
            KeyError,
            IndexError,
            AttributeError,
        ):
            logger.warning(
                "quizpdf:native_text status=unavailable",
                exc_info=True,
            )

            pages, reason = (
                None,
                "native_extraction_error",
            )

        if pages is not None:

            logger.info(
                "quizpdf:native_text status=accepted "
                "pages=%d duration_seconds=%.2f",
                len(pages),
                time.monotonic() - started,
            )

            return "\n\n".join(pages), {
                "extraction_method": "native_pdf_text",
                "pages": [
                    {
                        "markdown_text": text,
                        "source_page_number": index,
                    }
                    for index, text in enumerate(
                        pages,
                        1,
                    )
                ],
            }

        logger.info(
            "quizpdf:native_text status=fallback "
            "reason=%s duration_seconds=%.2f",
            reason,
            time.monotonic() - started,
        )

    logger.info(
        "quizpdf:recognition engine=paddleocr "
        "mode=%s file=%s",
        mode,
        Path(path).name,
    )

    if user_id is None:

        markdown, raw_response = recognize_pdf(
            path,
            model,
        )

    else:

        markdown, raw_response = recognize_pdf(
            path,
            model,
            user_id=user_id,
            filename=filename,
        )

    logger.info(
        "quizpdf:recognition engine=paddleocr "
        "status=completed characters=%d",
        len(markdown),
    )

    return markdown, raw_response
