"""Prefer verified PDF text; PaddleOCR remains the only OCR engine."""

from __future__ import annotations

import logging
import os
import re
import time
import unicodedata

from pathlib import Path
from typing import Any

import pymupdf

from .paddle_resilient import recognize_pdf
from .parser_pipeline import parse_pdf_questions
from .pdf_fidelity import _page_rows

from .quiz_parser import (
    QUESTION_START,
    _strip_answer_key_pages,
    _is_answer_key_heading,
)


logger = logging.getLogger("quizpdf")

ANSWER_PAIR = re.compile(
    r"(?<!\w)(\d{1,4})[.):]\s*([A-D])(?=\s|$)"
)


def _has_text(blocks):

    return any(
        isinstance(block, dict)
        and isinstance(block.get("value"), str)
        and block["value"].strip()
        for block in blocks or []
    )


def _neutral(color):

    return (
        color is None
        or all(c <= 0.05 for c in color)
        or all(c >= 0.95 for c in color)
    )


def _formatting_only(
    page,
    drawings,
    rows,
    fragments,
):

    """Accept only text-aligned underlines or margin decoration."""

    for drawing in drawings:

        rect = drawing["rect"]

        items = drawing.get("items") or []

        width = drawing.get("width") or 0

        if (
            len(items) != 1
            or items[0][0] not in {"l", "re"}
            or width > 2
            or not _neutral(drawing.get("color"))
            or not _neutral(drawing.get("fill"))
        ):
            return False

        in_margin = (
            rect.y1 <= page.rect.height * 0.15
            or rect.y0 >= page.rect.height * 0.95
        )

        if rect.height <= 2.5:

            if in_margin and (
                rect.width >= page.rect.width * 0.5
                or (
                    rect.y1 <= page.rect.height * 0.15
                    and not any(
                        QUESTION_START.match(row["text"])
                        and row["y"] <= rect.y1
                        for row in rows
                    )
                    and rect.width >= page.rect.width * 0.2
                )
            ):
                continue

            if any(
                abs(rect.x0 - f["rect"].x0) <= 0.5
                and abs(rect.x1 - f["rect"].x1) <= 0.5
                and abs(rect.y0 - f["rect"].y0) <= 0.5
                and f["text"].strip()
                for f in fragments
            ):
                continue

        # Small header/footer boxes containing text.

        if (
            in_margin
            and items[0][0] == "re"
            and rect.height <= 30
            and rect.width <= page.rect.width * 0.5
            and any(
                rect.contains(part["rect"])
                for row in rows
                for part in row["lines"]
            )
        ):
            continue

        return False

    return True


def _answer_sheet(
    page,
    text,
    headings,
):

    """Recognize a separate, explicitly titled answer sheet."""

    if not headings or len(set(headings)) != len(headings):
        return False

    if not any(
        _is_answer_key_heading(line)
        for line in page.get_text().splitlines()
    ):
        return False

    if any(
        QUESTION_START.match(line)
        for line in text.splitlines()
    ):
        return False

    numbers = [
        int(match.group(1))
        for match in ANSWER_PAIR.finditer(text)
    ]

    return numbers == headings


def _native_pages(
    path: str,
) -> tuple[list[str] | None, str]:

    """Extract PDF text and glyph geometry without invoking OCR."""

    pages = []
    headings = []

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

            if (
                page.get_image_info()
                or page.first_annot is not None
                or page.first_widget is not None
            ):
                return None, "visual_content"

            drawings = page.get_drawings()

            if drawings:

                rows, fragments = _page_rows(page)

                plain = "\n".join(
                    row["text"]
                    for row in rows
                )

                if (
                    page.number == len(doc) - 1
                    and _answer_sheet(
                        page,
                        plain,
                        headings,
                    )
                ):
                    # Retain page numbering and answer text.
                    # Do not interpret grid lines as underlines.

                    pages.append(plain)

                    continue

                if not _formatting_only(
                    page,
                    drawings,
                    rows,
                    fragments,
                ):
                    return None, "visual_content"

                text = "\n".join(
                    row["rich"]
                    for row in rows
                )

                if any(
                    c == "\ufffd"
                    or unicodedata.category(c) in {"Co", "Cs"}
                    for c in text
                ):
                    return None, "invalid_glyphs"

            pages.append(text)

            headings.extend(
                int(match.group(1))
                for line in text.splitlines()
                if (match := QUESTION_START.match(line))
            )

    body_pages = _strip_answer_key_pages(pages)

    headings = [
        int(match.group(1))
        for page in body_pages
        for line in page.splitlines()
        if (match := QUESTION_START.match(line))
    ]

    if not headings:
        return None, "no_explicit_headings"

    # Validate using the actual production parser,
    # including the existing PDF geometry repairs.

    questions = parse_pdf_questions(
        Path(path).read_bytes(),
        pages,
        Path(path).stem,
        embed_context=False,
    )["questions"]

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
            or not (
                _has_text(question.get("question_content"))
                or question.get("section_instruction")
                or question.get("shared_passage")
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
