"""Block severe, observable question loss in scanned pages."""

from __future__ import annotations

import re
import unicodedata

import pymupdf

from .quiz_parser import _is_answer_key_heading, EXAM_END


HEADING = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*"
    r"(?:cau(?:\s+hoi|\s+so)?|question)\s+(\d{1,4})"
    r"\s*[.:)]\s*\S",
    re.I,
)

FENCE = re.compile(
    r"^\s*(`{3,}|~{3,})"
)


def _numbers(text):
    numbers = []
    fence = None

    for line in text.splitlines():
        marker = FENCE.match(line)

        if marker:
            token = marker[1]

            if fence is None:
                fence = token

            elif (
                token[0] == fence[0]
                and len(token) >= len(fence)
            ):
                fence = None

            continue

        if fence is not None:
            continue

        if (
            _is_answer_key_heading(line)
            or EXAM_END.match(line)
        ):
            break

        folded = "".join(
            c for c in unicodedata.normalize("NFD", line)
            if not unicodedata.combining(c)
        )

        match = HEADING.match(folded)

        if match:
            numbers.append(int(match[1]))

    return numbers


def severe_scan_loss(pdf, raw_pages, questions):
    """Return observable loss; never infer an exam's total size."""

    findings = []

    with pymupdf.open(
        stream=pdf,
        filetype="pdf",
    ) as doc:

        if len(doc) != len(raw_pages):
            return findings

        for pn, (page, text) in enumerate(
            zip(doc, raw_pages),
            1,
        ):
            if (
                page.get_text().strip()
                or not page.get_image_info()
            ):
                continue

            observed = _numbers(text)

            if (
                len(observed) < 5
                or observed != sorted(set(observed))
            ):
                continue

            if (
                observed[-1] - observed[0] + 1
                > len(observed) * 1.5
            ):
                continue

            local = [
                q for q in questions
                if q.get("page_number") == pn
            ]

            actual = {
                q.get(
                    "source_question_number",
                    q.get("question_id"),
                )
                for q in local
            }

            missing = sorted(
                set(observed) - actual
            )

            if (
                len(local) < len(observed)
                and len(missing) >= 2
                and len(missing) * 4 >= len(observed)
            ):
                findings.append({
                    "page": pn,
                    "observed": observed,
                    "missing": missing,
                    "parsed_count": len(local),
                })

    return findings
