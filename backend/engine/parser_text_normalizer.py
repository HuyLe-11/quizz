"""Conservative cleanup of PDF-backed OCR text before parsing."""
from __future__ import annotations

import logging
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from typing import Any

try:
    import pymupdf
except ImportError:
    import fitz as pymupdf

from .pdf_fidelity import LOW_LINE, _page_rows


logger = logging.getLogger("quizpdf.parser_normalizer")

HEADING_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*"
    r"(?:Question|Câu|Cau|Q)\s*(\d{1,4})\s*[.:)\-]\s*",
    re.I,
)

SECTION_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*"
    r"(?:Mark\s+the\s+letter|"
    r"Read\s+the\s+(?:following\s+)?(?:passage|text)|"
    r"Choose\s+the|Select\s+the|Identify\s+the)",
    re.I,
)

OPTION_RE = re.compile(
    r"(?<![\w])([A-D])[.):]\s+",
    re.I,
)

PRONUNCIATION_RE = re.compile(
    r"word\s+whose\s+underlined\s+part\s+differs",
    re.I,
)

CORRECTION_RE = re.compile(
    r"underlined\s+part\s+that\s+needs\s+correction",
    re.I,
)


def _options(text: str) -> dict[str, str]:
    matches = list(OPTION_RE.finditer(text))
    found: dict[str, str] = {}

    for index, match in enumerate(matches):
        label = match.group(1).upper()

        if label in found:
            return {}

        end = (
            matches[index + 1].start()
            if index + 1 < len(matches)
            else len(text)
        )

        found[label] = text[match.end():end].strip()

    return found


def _bare(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)

    text = text.replace(LOW_LINE, "")

    text = re.sub(
        r"</?u>|\*\*|__",
        "",
        text,
        flags=re.I,
    )

    return "".join(
        char
        for char in text.casefold()
        if char.isalnum()
    )


def _similar(original: str, source: str) -> bool:
    left = _bare(original)
    right = _bare(source)

    if not left or not right:
        return False

    if left == right:
        return True

    return (
        len(left) >= 3
        and len(right) >= 3
        and SequenceMatcher(
            None,
            left,
            right,
            autojunk=False,
        ).ratio() >= 0.83
    )


def _source_pronunciation_options(
    page: Any,
    rows=None,
) -> dict[int, str]:
    """Find a PDF row with four independently underlined options."""

    result: dict[int, str] = {}

    if rows is None:
        rows, _ = _page_rows(page)

    for row in rows:
        found = HEADING_RE.match(row["text"])

        if not found:
            continue

        number = int(found.group(1))

        raw = row["text"][found.end():]
        rich = row["rich"]

        # Never overwrite a substantial question stem.
        if not OPTION_RE.match(raw):
            continue

        plain_choices = _options(row["text"])
        rich_choices = _options(rich)

        if (
            list(plain_choices) != list("ABCD")
            or list(rich_choices) != list("ABCD")
        ):
            continue

        if any(
            LOW_LINE not in rich_choices[label]
            for label in "ABCD"
        ):
            continue

        if number in result:
            # Duplicated numbering is ambiguous.
            result[number] = ""
            continue

        result[number] = rich

    return {
        number: rich
        for number, rich in result.items()
        if rich
    }


def _find_blocks(
    lines: list[str],
) -> list[tuple[int, int, int, str]]:
    positions = []

    for index, line in enumerate(lines):
        found = HEADING_RE.match(line)

        if found:
            positions.append(
                (index, int(found.group(1)))
            )

    blocks = []

    for index, (start, number) in enumerate(positions):
        end = (
            positions[index + 1][0]
            if index + 1 < len(positions)
            else len(lines)
        )

        for position in range(start + 1, end):
            if SECTION_RE.match(lines[position]):
                end = position
                break

        previous_sections = [
            position
            for position in range(start)
            if SECTION_RE.match(lines[position])
        ]

        instruction = (
            "\n".join(lines[previous_sections[-1]:start])
            if previous_sections
            else ""
        )

        blocks.append(
            (start, end, number, instruction)
        )

    return blocks


def _margin_key(text: str) -> str:
    return "".join(
        text.replace(LOW_LINE, "").split()
    )


def _margin_signature(text: str) -> str:
    key = _margin_key(text)

    if re.match(r"(?:Trang|Page)\d", key, re.I):
        return re.sub(r"\d+", "#", key)

    return key


def _strip_page_furniture(
    document,
    pages,
    source_rows,
):
    """Remove source-matched recurring margin text or serial page numbers."""

    margins = []

    offsets = Counter()
    repeated = Counter()

    for index, page in enumerate(document):
        if index >= len(pages):
            break

        rows = source_rows[index]

        height = page.rect.height

        top = [
            row["text"]
            for row in rows
            if row["y"] < height * 0.05
        ]

        bottom = [
            row["text"]
            for row in rows
            if row["y"] > height * 0.94
        ]

        margins.append((top, bottom))

        keys = set()

        for side, values in enumerate((top, bottom)):
            for value in values:
                key = _margin_key(value)

                if side == 1 and re.fullmatch(r"\d{1,4}", key):
                    offsets[int(key) - index] += 1

                elif key:
                    keys.add(
                        (side, _margin_signature(value))
                    )

        repeated.update(keys)

    result = list(pages)

    for index, (top, bottom) in enumerate(margins[:len(pages)]):
        lines = result[index].splitlines()

        if any(
            re.match(r"^\s*(?:`{3,}|~{3,})", line)
            for line in lines
        ):
            continue

        remove = set()

        for side, values in enumerate((top, bottom)):
            approved = []

            for value in values:
                key = _margin_key(value)

                numeric = bool(
                    re.fullmatch(r"\d{1,4}", key)
                )

                if side == 1 and numeric:
                    safe = offsets[int(key) - index] >= 2

                else:
                    safe = repeated[
                        side, _margin_signature(value)
                    ] >= 2

                    # Never treat a question or a choice as page furniture.
                    safe = safe and not re.match(
                        r"^(?:Câu|Cau|Question|Phần|Part|"
                        r"Section|[A-Ha-h][.)])",
                        value.strip(),
                        re.I,
                    )

                approved.append(key if safe else None)

            keys = set()

            for i in range(len(approved)):
                key = ""

                for value in approved[i:]:
                    if value is None:
                        break

                    key += value

                    if key:
                        keys.add(key)

            positions = [
                i
                for i, line in enumerate(lines)
                if line.strip()
            ]

            if side:
                positions.reverse()

            # Stop on the first non-matching content line.
            used = set()

            for i in positions:
                key = _margin_key(lines[i])

                if key not in keys or key in used:
                    break

                used.add(key)
                remove.add(i)

        if remove:
            result[index] = "\n".join(
                line
                for i, line in enumerate(lines)
                if i not in remove
            )

    return result


_STATEMENT_LABEL = re.compile(
    r"^\s*([a-h])\)\s*\S"
)

_STATEMENT_BOUNDARY = re.compile(
    r"^\s*(?:Phần|Part|Section)\s+"
    r"(?:[IVXLCDM]+|\d+)\b",
    re.I,
)


def _normalize_statement_indent(pages):
    """Match parser line trimming for verified plain statement sequences."""

    from .quiz_parser import (
        QUESTION_START,
        _is_answer_key_heading,
    )

    result = [
        page.splitlines()
        for page in pages
    ]

    region = []
    active = False
    fence = None

    def finish():
        if not region:
            return

        values = [
            result[p][i]
            for p, i in region
        ]

        if any(
            re.search(r"```|~~~|`|\$|[<>|\\\t]", value)
            for value in values
        ):
            return

        markers = [
            (i, m[1])
            for i, value in enumerate(values)
            if (m := _STATEMENT_LABEL.match(value))
        ]

        labels = [
            label
            for _, label in markers
        ]

        if (
            len(labels) < 2
            or labels != list("abcdefgh"[:len(labels)])
        ):
            return

        # A full a-d sequence is required.
        # Partial sequences remain reviewable.
        if len(labels) != 4:
            return

        for p, i in region[markers[0][0]:]:
            result[p][i] = result[p][i].strip()

    for p, lines in enumerate(result):
        for i, value in enumerate(lines):
            marker = re.match(
                r"^\s*(`{3,}|~{3,})(.*)$",
                value,
            )

            if fence is not None:
                if (
                    marker
                    and marker[1][0] == fence[0]
                    and len(marker[1]) >= len(fence)
                    and not marker[2].strip()
                ):
                    fence = None

                if active:
                    region.append((p, i))

                continue

            if marker:
                fence = marker[1]

                if active:
                    region.append((p, i))

                continue

            if (
                QUESTION_START.match(value)
                or _STATEMENT_BOUNDARY.match(value)
                or _is_answer_key_heading(value)
            ):
                finish()

                region = []

                active = bool(
                    QUESTION_START.match(value)
                )

            elif active:
                region.append((p, i))

    finish()

    return [
        "\n".join(lines)
        for lines in result
    ]


def normalize_pdf_backed_ocr(
    pdf_contents: bytes,
    page_texts: list[str],
) -> tuple[list[str], list[dict[str, Any]]]:
    """Normalize verified text before the main question parser."""

    result = list(page_texts)

    repairs: list[dict[str, Any]] = []

    if not pdf_contents.startswith(b"%PDF-"):
        return result, repairs

    try:
        document = pymupdf.open(
            stream=pdf_contents,
            filetype="pdf",
        )

    except (RuntimeError, ValueError, TypeError):
        return result, repairs

    with document:
        source_rows = [
            _page_rows(document[i])[0]
            for i in range(
                min(len(document), len(page_texts))
            )
        ]

        result = _normalize_statement_indent(
            _strip_page_furniture(
                document,
                page_texts,
                source_rows,
            )
        )

        for page_index, original_text in enumerate(result):
            if (
                page_index >= len(document)
                or not original_text.strip()
            ):
                continue

            source_options = _source_pronunciation_options(
                document[page_index],
                source_rows[page_index],
            )

            lines = original_text.splitlines()

            patches = []

            for start, end, number, instruction in _find_blocks(lines):
                block = "\n".join(lines[start:end])

                if (
                    PRONUNCIATION_RE.search(instruction)
                    and number in source_options
                ):
                    pdf_line = source_options[number]

                    pdf_choices = _options(pdf_line)
                    ocr_choices = _options(block)

                    if (
                        list(ocr_choices) == list("ABCD")
                        and all(
                            _similar(
                                ocr_choices[label],
                                pdf_choices[label],
                            )
                            for label in "ABCD"
                        )
                    ):
                        patches.append(
                            (
                                start,
                                end,
                                [pdf_line],
                                number,
                                "pronunciation_choices",
                            )
                        )

                        continue

                if CORRECTION_RE.search(instruction):
                    option_matches = list(
                        OPTION_RE.finditer(block)
                    )

                    labels = [
                        match.group(1).upper()
                        for match in option_matches
                    ]

                    if labels != list("ABCD"):
                        continue

                    before_options = block[
                        :option_matches[0].start()
                    ]

                    clean = re.sub(
                        r"\s*\n\s*",
                        " ",
                        before_options,
                    ).strip()

                    remaining = block[
                        option_matches[0].start():
                    ].strip()

                    if (
                        clean
                        and clean != before_options.strip()
                    ):
                        replacement = (
                            clean + "\n" + remaining
                        ).splitlines()

                        patches.append(
                            (
                                start,
                                end,
                                replacement,
                                number,
                                "unwrap_correction_stem",
                            )
                        )

            for (
                start,
                end,
                replacement,
                number,
                kind,
            ) in reversed(patches):
                lines[start:end] = replacement

                repairs.append({
                    "page_number": page_index + 1,
                    "question_number": number,
                    "kind": kind,
                })

            result[page_index] = "\n".join(lines)

    repairs.sort(
        key=lambda item: (
            item["page_number"],
            item["question_number"],
        )
    )

    if repairs:
        logger.info(
            "parser=text_normalize repairs=%s",
            repairs,
        )

    return result, repairs