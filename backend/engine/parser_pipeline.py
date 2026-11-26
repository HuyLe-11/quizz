"""Shared, read-only parsing pipeline for PDF ingestion and Parser Preview."""
from __future__ import annotations

import re
import time
import unicodedata
from collections import Counter
from typing import Any

import pymupdf

from .parser_recovery import recover_pdf_headings
from .pdf_fidelity import enhance_ocr_with_pdf_geometry
from .parser_text_normalizer import normalize_pdf_backed_ocr
from .parser_choice_fidelity import reconcile_pronunciation_choices
from .parser_review_flags import clear_verified_correction_warnings
from .parser_structure_review import review_question_structure
from .parser_format_fidelity import review_document_format

from .quiz_parser import (
    QUESTION_START,
    NUMBERED_START,
    parse_questions_by_pages,
    _strip_answer_key_pages,
    LAYOUT_MARKER,
    following_anchored_options,
    _join_split_question_headings,
    CODE_FENCE,
)

from .ocr_option_recovery import outside_inline_matches

from .parser_shared_context import (
    ScopedContext,
    locate_contexts,
    attach_context,
)

from .parser_markup import prepare_markup

from .parser_global_options import (
    recover_global_option_boundaries,
)

from .parser_question_identity import (
    plan_question_identities,
)

from .parser_type_report import (
    build_question_type_report,
)


MARKER = LAYOUT_MARKER

SECTION_HEADING = re.compile(
    r"^(?:(?:PHAN|PART|SECTION)\s+"
    r"(?:[IVXLCDM]+|\d+)|"
    r"QUESTION\s+[IVXLCDM]+)"
    r"(?:[. :)–—-]|$)"
)

UNSUPPORTED_SECTION = re.compile(
    r"\b(?:DUNG\s*[,/–-]?\s*SAI|"
    r"TRUE\s*[/–-]?\s*FALSE|"
    r"TRA LOI NGAN|SHORT ANSWER)\b"
)


def _marker_label(match: re.Match) -> str:
    return unicodedata.normalize(
        "NFKC",
        match.group(1) or match.group(2),
    )


def _consecutive(labels: list[str]) -> bool:
    return len(labels) >= 2 and all(
        ord(b) == ord(a) + 1
        for a, b in zip(labels, labels[1:])
    )


def _split_option_line(line: str) -> list[str]:
    matches = outside_inline_matches(MARKER, line)

    labels = [_marker_label(m) for m in matches]

    if not _consecutive(labels):
        return [line]

    prefix = line[:matches[0].start()].strip()

    if prefix and not (
        QUESTION_START.match(prefix)
        or NUMBERED_START.match(prefix)
    ):
        return [line]

    parts = [
        line[
            m.end():
            matches[i + 1].start()
            if i + 1 < len(matches)
            else len(line)
        ].strip()
        for i, m in enumerate(matches)
    ]

    if not all(parts) and not (
        not prefix
        and len(parts) >= 3
        and all(parts[:-1])
        and not parts[-1]
    ):
        return [line]

    return (
        [prefix] if prefix else []
    ) + [
        f"{label}. {part}".rstrip()
        for label, part in zip(labels, parts)
    ]


def _standalone_marker(line: str):
    matches = outside_inline_matches(MARKER, line)

    if len(matches) != 1:
        return None

    m = matches[0]

    if line[:m.start()].strip():
        return None

    return (
        _marker_label(m),
        line[m.end():].strip(),
        "," in m.group() or "，" in m.group(),
    )


def _normalize_comma_runs(
    lines: list[str],
    active: list[bool],
) -> list[str]:
    """Repair comma labels only in a contiguous A-starting option run."""

    output = list(lines)
    i = 0

    while i < len(lines):

        if not active[i]:
            i += 1
            continue

        first = _standalone_marker(lines[i])

        if (
            first is None
            or first[0] != "A"
            or not first[1]
        ):
            i += 1
            continue

        run = [first]
        j = i + 1

        while (
            j < len(lines)
            and active[j]
            and len(run) < 8
        ):
            item = _standalone_marker(lines[j])

            if item is None or not item[1]:
                break

            if ord(item[0]) != ord(run[-1][0]) + 1:
                break

            run.append(item)
            j += 1

        if (
            len(run) >= 2
            and any(item[2] for item in run)
        ):
            for k, (
                label,
                content,
                comma,
            ) in enumerate(run, i):

                if comma:
                    output[k] = f"{label}. {content}"

        i = j

    return output


def normalize_option_layout(
    pages: list[str],
) -> list[str]:
    """Normalize structure while preserving atomic markup content."""

    markup = prepare_markup(
        pages,
        _is_numbered_section,
    )

    normalized = _normalize_option_layout(
        markup.pages
    )

    return [
        markup.restore(page)
        for page in normalized
    ]


def _normalize_option_layout(
    pages: list[str],
) -> list[str]:
    """Normalize observed markers without changing page boundaries."""

    pages = _join_split_question_headings(pages)

    plan = locate_contexts(
        pages,
        _is_numbered_section,
    )

    output = []
    in_code = False
    in_question = False

    for page_index, page in enumerate(pages):

        lines = []
        active = []
        raw_lines = page.splitlines()

        for index, line in enumerate(raw_lines):

            if (page_index, index) in plan.protected:
                parts = [line]
                allowed = False
                in_question = False

            elif line.strip().startswith(CODE_FENCE):
                in_code = not in_code
                parts = [line]
                allowed = False

            elif in_code:
                parts = [line]
                allowed = False

            else:
                if SECTION_HEADING.match(
                    _heading_text(line)
                ):
                    in_question = False

                elif (
                    QUESTION_START.match(line)
                    or NUMBERED_START.match(line)
                ):
                    in_question = True

                parts = _split_option_line(line)

                if (
                    len(parts) > 1
                    and (
                        QUESTION_START.match(parts[0])
                        or NUMBERED_START.match(parts[0])
                    )
                    and following_anchored_options(
                        raw_lines,
                        index,
                    )
                ):
                    parts = [line]

                allowed = in_question

            lines.extend(parts)
            active.extend([allowed] * len(parts))

        output.append(
            "\n".join(
                _normalize_comma_runs(lines, active)
            )
        )

    return output


def _heading_text(line: str) -> str:
    value = (
        line.strip()
        .lstrip("#*_ ")
        .replace("Đ", "D")
        .replace("đ", "d")
    )

    value = unicodedata.normalize("NFKD", value)

    return "".join(
        char
        for char in value
        if not unicodedata.combining(char)
    ).upper()


def _is_numbered_section(line: str) -> bool:
    return bool(
        SECTION_HEADING.match(_heading_text(line))
    )


def _text(blocks: list[dict]) -> str:
    return "\n".join(
        str(block.get("value", ""))
        for block in blocks
    ).strip()


def parse_text_questions(
    pages: list[str],
    exam_name: str,
    *,
    option_repairs: list[dict] | None = None,
) -> list[dict]:
    """Parse structure, restore markup, and recover observed option gaps."""

    markup = prepare_markup(
        pages,
        _is_numbered_section,
        stop_at_end=True,
    )

    questions = _parse_text_questions(
        markup.pages,
        exam_name,
    )

    questions = markup.restore_questions(
        questions
    )

    repairs = recover_global_option_boundaries(
        questions,
        pages,
    )

    if option_repairs is not None:
        option_repairs.extend(repairs)

    return questions


def _parse_text_questions(
    pages: list[str],
    exam_name: str,
) -> list[dict]:
    """Respect section boundaries, page numbers, and document identity."""

    pages = _strip_answer_key_pages(pages)

    plan = locate_contexts(
        pages,
        _is_numbered_section,
    )

    segments: list[
        tuple[
            str,
            list[list[str]],
            ScopedContext | None,
            int,
        ]
    ] = [
        ("", [[] for _ in pages], None, 0)
    ]

    heading = ""
    section_index = 0
    in_code = False

    for index, page in enumerate(pages):

        for line_index, line in enumerate(
            page.splitlines()
        ):
            position = (index, line_index)

            if position in plan.headings:
                segments.append(
                    (
                        heading,
                        [[] for _ in pages],
                        plan.headings[position],
                        section_index,
                    )
                )
                continue

            if position in plan.protected:
                continue

            if line.strip().startswith(CODE_FENCE):
                in_code = not in_code

            if (
                not in_code
                and _is_numbered_section(line)
            ):
                heading = line.strip()
                section_index += 1

                segments.append(
                    (
                        heading,
                        [[] for _ in pages],
                        None,
                        section_index,
                    )
                )

            else:
                segments[-1][1][index].append(line)

    result = []
    section_indices = []

    for (
        heading,
        segment,
        context,
        section_index,
    ) in segments:

        text = [
            "\n".join(lines)
            for lines in segment
        ]

        if not any(page.strip() for page in text):
            continue

        if (
            not heading
            and len(segments) > 1
            and not any(
                QUESTION_START.match(line)
                or NUMBERED_START.match(line)
                for page in text
                for line in page.splitlines()
            )
        ):
            continue

        questions = parse_questions_by_pages(
            text,
            exam_name,
        )

        if context is not None:
            attach_context(
                questions,
                context,
            )

        for question in questions:

            if heading:
                question["section_instruction"] = "\n".join(
                    part
                    for part in (
                        heading,
                        question.get(
                            "section_instruction",
                            "",
                        ),
                    )
                    if part
                )

            if UNSUPPORTED_SECTION.search(
                _heading_text(heading)
            ):
                for option in question["mcp_options"]:
                    question["question_content"].append({
                        "type": "text",
                        "value": (
                            f"{option['label']}. "
                            f"{_text(option['content'])}"
                        ),
                    })

                question.update(
                    type="fill_in",
                    mcp_options=[],
                    multiple_choice=False,
                    parse_fallback=True,
                    requires_source_image=True,
                    parser_warning=(
                        "Dạng câu này chưa được parser hỗ trợ; "
                        "cần đối chiếu PDF gốc."
                    ),
                )

        result.extend(questions)

        section_indices.extend(
            [section_index] * len(questions)
        )

    identities = plan_question_identities(
        result,
        section_indices,
        allow_zero_source_number=True,
    )

    for question, identity in zip(
        result,
        identities,
    ):
        question.update(identity)

    return result


def _review_unresolved_media(
    questions: list[dict],
) -> None:

    for question in questions:

        text = (
            _text(question.get("question_content", []))
            + "\n"
            + question.get("shared_passage", "")
        )

        text += "\n" + "\n".join(
            _text(option.get("content", []))
            for option in question.get("mcp_options", [])
        )

        if re.search(
            r"<img\b|!\[[^\]]*\]"
            r"\((?!https?://|/api/assets/)[^)]+\)",
            text,
            re.I,
        ):
            question["parse_fallback"] = True
            question["requires_source_image"] = True

            if not question.get("parser_warning"):
                question["parser_warning"] = (
                    "Ảnh OCR chưa có đường dẫn lưu trữ ổn định; "
                    "cần xem PDF gốc."
                )


def _review_uncertain_scan(
    pdf: bytes,
    questions: list[dict],
) -> None:
    """Flag suspicious truncation without inventing missing content."""

    try:
        with pymupdf.open(
            stream=pdf,
            filetype="pdf",
        ) as document:

            scanned = {
                index
                for index, page in enumerate(document, 1)
                if not page.get_text().strip()
            }

    except (
        RuntimeError,
        ValueError,
        TypeError,
    ):
        return

    for question in questions:

        if question.get("page_number") not in scanned:
            continue

        options = [
            _text(option.get("content", []))
            for option in question.get("mcp_options", [])
        ]

        if len(options) < 3:
            continue

        ends = [
            bool(re.search(r"[.!?…]$", option))
            for option in options
        ]

        suspicious = (
            sum(ends) == len(options) - 1
            and any(
                len(option) >= 40 and not end
                for option, end in zip(options, ends)
            )
        )

        if suspicious:

            question["parse_fallback"] = True
            question["requires_source_image"] = True

            question.setdefault(
                "parser_warning",
                None,
            )

            if not question["parser_warning"]:
                question["parser_warning"] = (
                    "OCR có thể thiếu dòng ở một lựa chọn; "
                    "cần đối chiếu PDF gốc."
                )


def identity_summary(
    questions: list[dict],
) -> dict:

    counts = Counter(
        q["composite_id"]
        for q in questions
    )

    return {
        "unique_composite_ids": len(counts),

        "duplicate_composite_ids": sorted(
            value
            for value, count in counts.items()
            if count > 1
        ),

        "section_counts": dict(
            Counter(
                q.get("section_index", 0)
                for q in questions
            )
        ),
    }


def parse_pdf_questions(
    pdf_contents: bytes,
    raw_page_texts: list[str],
    exam_name: str,
    *,
    embed_context: bool = True,
) -> dict[str, Any]:
    """Apply evidence-based repairs without changing original OCR data."""

    original = list(raw_page_texts)

    started = time.perf_counter()

    enhanced, recovered = recover_pdf_headings(
        pdf_contents,
        original,
    )

    enriched, fidelity = enhance_ocr_with_pdf_geometry(
        pdf_contents,
        enhanced,
    )

    normalized, repairs = normalize_pdf_backed_ocr(
        pdf_contents,
        enriched,
    )

    normalized = normalize_option_layout(normalized)

    preprocess_seconds = time.perf_counter() - started

    started = time.perf_counter()

    global_option_repairs: list[dict] = []

    questions = parse_text_questions(
        normalized,
        exam_name,
        option_repairs=global_option_repairs,
    )

    final_choices = reconcile_pronunciation_choices(
        pdf_contents,
        questions,
    )

    fidelity_dicts = [
        item.as_dict()
        for item in fidelity
    ]

    verified = clear_verified_correction_warnings(
        questions,
        fidelity_dicts,
    )

    _review_uncertain_scan(
        pdf_contents,
        questions,
    )

    _review_unresolved_media(questions)

    review_document_format(
        pdf_contents,
        questions,
    )

    structure_review = review_question_structure(
        questions
    )

    question_type_report = build_question_type_report(
        questions
    )

    if embed_context:

        for question in questions:

            context = [
                question.get(key, "")
                for key in (
                    "section_instruction",
                    "shared_passage",
                )
            ]

            question["question_content"] = (
                [
                    {
                        "type": "text",
                        "value": value,
                    }
                    for value in context
                    if value
                ]
                + question["question_content"]
            )

    return {
        "raw_page_texts": original,

        "page_texts": normalized,

        "questions": questions,

        "diagnostics": {
            "recovered_headings": [
                item.as_dict()
                for item in recovered
            ],

            "pdf_fidelity_repairs": fidelity_dicts,

            "normalized_repairs": repairs,

            "global_option_repairs": global_option_repairs,

            "question_identity": identity_summary(
                questions
            ),

            "question_type": question_type_report,

            "final_choice_repairs": final_choices,

            "verified_correction_questions": verified,

            **structure_review,
        },

        "timings": {
            "preprocess_seconds": round(
                preprocess_seconds,
                4,
            ),

            "parser_seconds": round(
                time.perf_counter() - started,
                4,
            ),
        },
    }