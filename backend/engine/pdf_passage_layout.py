"""Restore paragraph boundaries only when PDF text and geometry agree."""

from __future__ import annotations

import re
from statistics import median

import pymupdf

from .pdf_fidelity import _page_rows


_ATTRIBUTION = re.compile(
    r"^\s*\((?:adapted\s+from|source\s*:|nguồn\s*:|trích\s+từ)[^\n]*\)\s*$",
    re.IGNORECASE,
)

_STRUCTURED = re.compile(
    r"```|~~~|`|\$|\\[\[(]|<[^>]+>|!\[|\||\t"
)

_LIST = re.compile(
    r"^\s*(?:[-–—*+•]\s+|\d+[.):]\s+|[A-H][.):]\s+)"
)


def _key(text: str) -> str:
    """Ignore underline markers and whitespace when matching."""

    return " ".join(
        text.replace("\u0332", "").split()
    )


def _restore(lines, rows):

    if len(lines) < 4:
        return None

    body = [
        row
        for line, row in zip(lines, rows)
        if not _ATTRIBUTION.fullmatch(line)
    ]

    if len(body) < 4:
        return None

    xs = [
        min(part["rect"].x0 for part in row["lines"])
        for row in body
    ]

    left = min(xs)

    if sum(abs(x - left) <= 2 for x in xs) < 2:
        return None

    right = max(
        max(part["rect"].x1 for part in row["lines"])
        for row in body
    )

    steps = [
        following["y"] - previous["y"]
        for previous, following in zip(
            body,
            body[1:],
        )
    ]

    step = median(steps)

    if step <= 0:
        return None

    result = [lines[0]]

    for i in range(1, len(lines)):

        previous = rows[i - 1]
        current = rows[i]

        x = min(
            part["rect"].x0
            for part in current["lines"]
        )

        end_x = max(
            part["rect"].x1
            for part in previous["lines"]
        )

        sentence_end = bool(
            re.search(
                r"[.!?…][\"'”’)]*\s*$",
                lines[i - 1],
            )
        )

        indent = (
            5 <= x - left <= 40
            and right - end_x >= 8
        )

        gap = (
            current["y"] - previous["y"]
            >= 1.5 * step
        )

        paragraph = (
            sentence_end
            and (indent or gap)
        )

        separator = (
            "\n\n"
            if paragraph
            or _ATTRIBUTION.fullmatch(lines[i])
            else "\n"
        )

        result.append(separator + lines[i])

    return "".join(result)


def restore_passage_layout(
    pdf: bytes,
    questions: list[dict],
) -> dict[str, str]:

    """Restore uniquely matched single-page prose passages."""

    candidates = {
        question["shared_passage"]
        for question in questions
        if question.get("shared_passage")
        and not _STRUCTURED.search(
            question["shared_passage"]
        )
    }

    if not candidates:
        return {}

    try:

        with pymupdf.open(
            stream=pdf,
            filetype="pdf",
        ) as document:

            page_rows = [
                _page_rows(page)[0]
                for page in document
                if not page.rotation
            ]

    except (
        ValueError,
        RuntimeError,
        TypeError,
        KeyError,
        IndexError,
    ):
        return {}

    indexed = [
        (
            rows,
            [_key(row["text"]) for row in rows],
        )
        for rows in page_rows
    ]

    result = {}

    for passage in candidates:

        lines = passage.splitlines()

        if len(lines) < 4 or any(
            not line.strip()
            or _LIST.match(line)
            for line in lines
        ):
            continue

        keys = [
            _key(line)
            for line in lines
        ]

        matches = [
            rows[i:i + len(keys)]
            for rows, row_keys in indexed
            for i, key in enumerate(row_keys)
            if key == keys[0]
            and row_keys[i:i + len(keys)] == keys
        ]

        if len(matches) != 1:
            continue

        restored = _restore(
            lines,
            matches[0],
        )

        if restored is not None:
            result[passage] = restored

    return result
