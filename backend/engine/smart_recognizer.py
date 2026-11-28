"""Prefer a verified PDF text layer in fast mode; PaddleOCR is the only OCR."""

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
from .parser_context_heading import expand_context_heading
from .parser_shared_context import question_range
from .parser_production_model import attach_presentations

from .quiz_parser import (
    QUESTION_START,
    _strip_answer_key_pages,
    _is_answer_key_heading,
)


logger = logging.getLogger("quizpdf")


_ANSWER_PAIR = re.compile(
    r"(?<!\w)(\d{1,4})[.):]\s*([A-D])(?=\s|$)"
)

_READ = re.compile(
    r"^Read\s+the\s+(?:following\s+)?"
    r"(?:passage|text|flyer|leaflet|notice|"
    r"advertisement|brochure)\b",
    re.I,
)

_RANGE = re.compile(
    r"\b(?:questions|blanks)\s+from\s+"
    r"(\d{1,4})\s+to\s+(\d{1,4})[.:]?\s*$",
    re.I,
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
        or all(v <= 0.05 for v in color)
        or all(v >= 0.95 for v in color)
    )


def _formatting_only(page, drawings, rows, fragments):
    first = min(
        (
            row["y"]
            for row in rows
            if QUESTION_START.match(row["text"])
        ),
        default=0,
    )

    for drawing in drawings:
        rect = drawing["rect"]

        if (
            len(drawing["items"]) != 1
            or drawing["items"][0][0] not in {"l", "re"}
            or (drawing.get("width") or 0) > 2
            or not _neutral(drawing.get("color"))
            or not _neutral(drawing.get("fill"))
        ):
            return False

        margin = (
            rect.y1 <= page.rect.height * 0.15
            or rect.y0 >= page.rect.height * 0.95
        )

        if rect.height <= 2.5:
            if any(
                fragment["text"]
                and abs(
                    fragment["rect"].x0 - rect.x0
                ) <= 0.5
                and abs(
                    fragment["rect"].x1 - rect.x1
                ) <= 0.5
                and abs(
                    fragment["rect"].y0 - rect.y0
                ) <= 0.5
                for fragment in fragments
            ):
                continue

            if margin and (
                rect.width >= page.rect.width * 0.5
                or (
                    rect.y1 < first
                    and rect.width >= page.rect.width * 0.2
                )
            ):
                continue

        if (
            margin
            and rect.height <= 30
            and rect.width <= page.rect.width * 0.5
            and drawing["items"][0][0] == "re"
            and page.get_text(clip=rect).strip()
        ):
            continue

        return False

    return True


def _answer_sheet(page, text, headings):
    if (
        not headings
        or len(set(headings)) != len(headings)
    ):
        return False

    lines = text.splitlines()

    if not any(
        _is_answer_key_heading(line)
        for line in page.get_text().splitlines()
    ):
        return False

    if any(
        QUESTION_START.match(line)
        for line in lines
    ):
        return False

    pairs = [
        int(match[1])
        for match in _ANSWER_PAIR.finditer(text)
    ]

    return (
        len(pairs) == len(headings)
        and set(pairs) == set(headings)
    )


def _tiny_footer_image(page, image):
    """Ignore only very small source images at the page footer."""

    box = pymupdf.Rect(image["bbox"])

    return (
        max(image["width"], image["height"]) <= 2
        and box.y0 >= page.rect.height * 0.96
        and 0 < box.height <= 15
        and box.x0 >= page.rect.x0
        and box.x1 <= page.rect.x1
        and box.y1 <= page.rect.y1
    )


def _reading_scopes_ok(pages, questions):
    """Verify explicit reading ranges and their shared passages."""

    lines = [
        line.strip()
        for page in pages
        for line in page.splitlines()
    ]

    for index, line in enumerate(lines):
        if not _READ.match(line):
            continue

        text = line

        for offset in range(3):
            if offset:
                if (
                    index + offset >= len(lines)
                    or QUESTION_START.match(
                        lines[index + offset]
                    )
                    or _READ.match(
                        lines[index + offset]
                    )
                ):
                    break

                text += " " + lines[index + offset]

            match = _RANGE.search(text)

            if not match:
                continue

            first, last = map(
                int,
                match.groups(),
            )

            if not 0 < first <= last <= 9999:
                return False

            members = [
                question
                for question in questions
                if first
                <= question.get(
                    "source_question_number",
                    -1,
                )
                <= last
            ]

            if [
                question["source_question_number"]
                for question in members
            ] != list(range(first, last + 1)):
                return False

            expected = expand_context_heading(
                text,
                lambda value: bool(
                    question_range(value)
                ),
            )[0]

            passage = members[0].get(
                "shared_passage"
            )

            if not passage or any(
                question.get("shared_passage") != passage
                or " ".join(
                    question.get(
                        "section_instruction",
                        "",
                    ).split()
                ) != " ".join(expected.split())
                for question in members
            ):
                return False

            break

    return True


def _native_pages(
    path: str,
) -> tuple[list[str] | None, str]:
    """Accept only complete, verified native questions."""

    pages = []
    headings = []

    flags = (
        pymupdf.TEXTFLAGS_TEXT
        & ~pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE
    )

    with pymupdf.open(path) as document:

        if document.needs_pass or not len(document):
            return None, "unreadable_pdf"

        for page in document:

            if page.rotation:
                return None, "rotated_page"

            if page.first_annot or page.first_widget:
                return None, "interactive_or_marked_page"

            text = page.get_text(
                "text",
                flags=flags,
                sort=True,
            ).strip()

            if sum(
                char.isalpha()
                for char in text
            ) < 40:
                return None, "sparse_text"

            if any(
                char == "\ufffd"
                or unicodedata.category(char) in {
                    "Co",
                    "Cs",
                }
                or (
                    unicodedata.category(char) == "Cc"
                    and char not in "\r\n\t"
                )
                for char in text
            ):
                return None, "invalid_glyphs"

            if any(
                not _tiny_footer_image(page, image)
                for image in page.get_image_info()
            ):
                return None, "visual_content"

            if (
                page.number == len(document) - 1
                and _answer_sheet(
                    page,
                    text,
                    headings,
                )
            ):
                pages.append(text)
                continue

            drawings = page.get_drawings()

            if drawings:

                rows, fragments = _page_rows(page)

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

            pages.append(text)

            headings.extend(
                int(match[1])
                for line in text.splitlines()
                if (
                    match := QUESTION_START.match(line)
                )
            )

    body_pages = _strip_answer_key_pages(pages)

    headings = [
        int(match[1])
        for page in body_pages
        for line in page.splitlines()
        if (
            match := QUESTION_START.match(line)
        )
    ]

    if not headings:
        return None, "no_explicit_headings"

    pdf = Path(path).read_bytes()

    parsed = parse_pdf_questions(
        pdf,
        pages,
        Path(path).stem,
        embed_context=False,
    )

    questions = parsed["questions"]

    if headings != [
        question.get(
            "source_question_number",
            question.get("question_id"),
        )
        for question in questions
    ]:
        return None, "question_count_or_order"

    if not _reading_scopes_ok(
        body_pages,
        questions,
    ):
        return None, "uncertain_shared_context"

    decisions = {
        decision["composite_id"]: decision
        for decision in parsed["diagnostics"][
            "question_type"
        ]["decisions"]
    }

    needs_presentation = False

    for question in questions:

        if (
            question.get("parse_fallback")
            or question.get("requires_source_image")
            or question.get("parser_warning")
        ):
            return None, "uncertain_question_structure"

        decision = decisions[
            question["composite_id"]
        ]

        kind = decision["question_type"]

        options = question.get("mcp_options") or []

        if kind == "single_choice":

            if (
                question.get("type") != "mcp"
                or len(options) != 4
                or [
                    option.get("label")
                    for option in options
                ] != list("ABCD")
                or not all(
                    _has_text(option.get("content"))
                    for option in options
                )
                or not (
                    _has_text(
                        question.get("question_content")
                    )
                    or question.get(
                        "section_instruction"
                    )
                    or question.get("shared_passage")
                )
            ):
                return None, "uncertain_question_structure"

        elif (
            kind == "true_false"
            and decision["confidence"] == "high"
        ):
            needs_presentation = True

        else:
            return None, "uncertain_question_structure"

    if needs_presentation:

        for question in attach_presentations(
            pdf,
            parsed,
        ):

            if decisions[
                question["composite_id"]
            ]["question_type"] != "true_false":
                continue

            presentation = question.get(
                "question_presentation_v1"
            ) or {}

            statements = presentation.get(
                "statements"
            ) or []

            if (
                presentation.get("response_mode")
                != "true_false"
                or presentation.get("requires_review")
                or [
                    statement.get("label")
                    for statement in statements
                ] != list("abcd")
                or not all(
                    _has_text(
                        statement.get("content")
                    )
                    for statement in statements
                )
            ):
                return None, "uncertain_statement_structure"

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

    if mode not in {
        "paddle",
        "auto",
        "fast",
    }:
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