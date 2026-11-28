"""Read-only extraction of observed, line-anchored true/false statements."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter


QUESTION = re.compile(
    r"^[ \t]*(?:Câu|Cau|Question|Q)\s*(\d{1,4})"
    r"(?:\s*(\[\d+\]))?\s*[.:)][ \t]*(.*)$",
    re.I,
)

SECTION = re.compile(
    r"^(?:PHAN|PART|SECTION)\s+(?:[IVXLCDM]+|\d+)\b"
)

LABEL = re.compile(
    r"^[ \t]*([a-h])\)[ \t]*(\S.*)$"
)

LABEL_LIST = re.compile(
    r"(?<!\w)a\)(?:\s*,\s*[b-h]\)){1,7}"
)

TABLE = re.compile(
    r"</?table\b|^\s*\|",
    re.I | re.M,
)

FENCE = re.compile(
    r"^\s*(?:`{3,}|~{3,})",
    re.M,
)


def _fold(text: str) -> str:
    text = unicodedata.normalize(
        "NFKD",
        text.upper().replace("Đ", "D"),
    )

    return "".join(
        c for c in text
        if not unicodedata.combining(c)
    )


def _space(text: str) -> str:
    return " ".join(text.split())


def _expected(question: dict) -> list[str]:
    heading = (
        question.get("section_instruction") or ""
    ).splitlines()

    matches = (
        list(LABEL_LIST.finditer(heading[0]))
        if heading else []
    )

    if len(matches) != 1:
        return []

    labels = re.findall(
        r"([a-h])\)",
        matches[0][0],
    )

    return (
        labels
        if labels == list("abcdefgh"[:len(labels)])
        else []
    )


def _boundary(text: str) -> bool:
    heading = _fold(
        text.strip()
        .lstrip("#*_ ")
        .rstrip("#*_ ")
    )

    return bool(
        QUESTION.match(text)
        or SECTION.match(heading)
        or re.match(
            r"^(?:HET|END OF (?:THE )?EXAM|"
            r"DAP AN|ANSWER KEY)(?:\b|$)",
            heading,
        )
    )


def _opaque_positions(
    lines: list[tuple],
) -> set[int]:
    blocked = set()

    fence = None
    math = None
    table_depth = 0

    for i, (_, _, text) in enumerate(lines):
        line = text.strip()

        m = re.match(
            r"^(`{3,}|~{3,})",
            line,
        )

        if fence is not None:
            blocked.add(i)

            if (
                m
                and m[0][0] == fence[0]
                and len(m[0]) >= len(fence)
                and line == m[0]
            ):
                fence = None

        elif math is not None:
            blocked.add(i)

            if (
                (
                    math == "$$"
                    and line.count("$$") % 2
                )
                or (
                    math != "$$"
                    and math in line
                )
            ):
                math = None

        elif (
            table_depth
            or re.search(
                r"</?table\b",
                line,
                re.I,
            )
        ):
            blocked.add(i)

            table_depth = max(
                0,
                table_depth
                + len(
                    re.findall(
                        r"<table\b",
                        line,
                        re.I,
                    )
                )
                - len(
                    re.findall(
                        r"</table\s*>",
                        line,
                        re.I,
                    )
                ),
            )

        elif m:
            blocked.add(i)
            fence = m[0]

        elif (
            line.count("$$") % 2
            or line.count(r"\[") > line.count(r"\]")
        ):
            blocked.add(i)

            math = (
                "$$"
                if line.count("$$") % 2
                else r"\]"
            )

    return blocked


def _region(
    question: dict,
    lines: list[tuple],
    blocked: set[int],
) -> list[tuple] | None:
    page = question.get("page_number")

    number = question.get(
        "source_question_number",
        question.get("question_id"),
    )

    blocks = question.get("question_content") or []

    stem = (
        blocks[0].get("value", "").splitlines()
        if blocks else []
    )

    if (
        not stem
        or type(page) is not int
        or type(number) is not int
    ):
        return None

    candidates = []

    for i, (p, _, text) in enumerate(lines):
        if p != page or i in blocked:
            continue

        m = QUESTION.match(text)

        if m and int(m[1]) == number:
            source = _space(m[3])

            with_id = (
                _space(f"{m[2]}: {m[3]}")
                if m[2] else source
            )

            if (
                source
                and _space(stem[0]) in {
                    source,
                    with_id,
                }
            ):
                candidates.append(i)

    if len(candidates) != 1:
        return None

    start = candidates[0]

    end = next(
        (
            i
            for i in range(start + 1, len(lines))
            if i not in blocked
            and _boundary(lines[i][2])
        ),
        len(lines),
    )

    return lines[start + 1:end]


def _trim(
    lines: list[tuple],
) -> list[tuple]:
    start, end = 0, len(lines)

    while start < end and not lines[start][2].strip():
        start += 1

    while end > start and not lines[end - 1][2].strip():
        end -= 1

    return lines[start:end]


def _span(
    lines: list[tuple],
) -> dict | None:
    lines = _trim(lines)

    if not lines:
        return None

    return {
        "start": {
            "page": lines[0][0],
            "line": lines[0][1],
        },
        "end": {
            "page": lines[-1][0],
            "line": lines[-1][1],
        },
        "source_text": "\n".join(
            line[2]
            for line in lines
        ),
    }


def _protected(
    lines: list[tuple],
) -> bool:
    for _, _, line in lines:
        if (
            line.count("$$") % 2
            or line.count("$") % 2
        ):
            return True

        if line.count(r"\[") != line.count(r"\]"):
            return True

        if line.count(r"\(") != line.count(r"\)"):
            return True

        if line.count("`") % 2:
            return True

        if (
            "<" in line
            and re.search(
                r"</?[a-zA-Z][^>]*",
                line,
            )
        ):
            if not re.fullmatch(
                r"\s*<div\b[^>]*>.*</div>\s*",
                line,
                re.I,
            ):
                return True

    return False


def _analyse(
    question: dict,
    lines: list[tuple],
    blocked: set[int],
) -> dict:
    expected = _expected(question)

    row = {
        "composite_id": question.get("composite_id"),
        "question_index": question.get("question_index"),
        "expected_labels": expected,
        "observed_labels": [],
        "missing_labels": [],
        "prefix": None,
        "prefix_status": "not_evaluated",
        "candidates": [],
        "status": "source_unresolved",
    }

    region = _region(
        question,
        lines,
        blocked,
    )

    if region is None:
        return row

    text = "\n".join(
        line[2]
        for line in region
    )

    first = next(
        (
            i
            for i, (_, _, line) in enumerate(region)
            if LABEL.match(line)
        ),
        len(region),
    )

    prefix = "\n".join(
        line[2]
        for line in region[:first]
    )

    tail = "\n".join(
        line[2]
        for line in region[first:]
    )

    # A complete data table in the stem is not a statement table.

    prefix_table = bool(
        TABLE.search(prefix)
    )

    simple_table = re.sub(
        r"<table\b[^>]*>[\s\S]*?</table\s*>",
        "",
        prefix,
        flags=re.I,
    )

    prefix_safe = (
        prefix_table
        and not TABLE.search(simple_table)
        and not re.search(
            r"(?<!\w)[a-h]\)\s*\S",
            prefix,
        )
        and [
            m[1]
            for _, _, line in region[first:]
            if (m := LABEL.match(line))
        ] == expected
        and bool(expected)
    )

    if TABLE.search(text) and (
        TABLE.search(tail)
        or not prefix_safe
    ):
        row["status"] = "deferred_table"
        return row

    protected_region = region

    if prefix_safe:
        protected_region = [
            (p, n, line)
            for p, n, line in region
            if not re.fullmatch(
                r"\s*<table\b[^>]*>.*</table\s*>\s*",
                line,
                re.I,
            )
        ]

    if FENCE.search(text) or _protected(protected_region):
        row["status"] = "deferred_protected_content"
        return row

    markers = [
        (i, m)
        for i, (_, _, line) in enumerate(region)
        if (m := LABEL.match(line))
    ]

    observed = [
        m[1]
        for _, m in markers
    ]

    row["observed_labels"] = observed

    row["missing_labels"] = [
        label
        for label in expected
        if label not in observed
    ]

    if not markers:
        row["status"] = "no_observed_labels"
        return row

    if (
        observed != sorted(set(observed))
        or (
            expected
            and not set(observed) <= set(expected)
        )
    ):
        row["status"] = "ambiguous_label_sequence"
        return row

    row["prefix"] = _span(
        region[:markers[0][0]]
    )

    row["prefix_status"] = (
        "before_expected_first_label"
        if expected and observed[0] == expected[0]
        else "unverified_before_first_label"
    )

    complete = (
        bool(expected)
        and observed == expected
    )

    for k, (start, marker) in enumerate(markers):
        following = (
            markers[k + 1]
            if k + 1 < len(markers)
            else None
        )

        end = (
            following[0]
            if following
            else len(region)
        )

        span = _span(
            region[start:end]
        )

        body = span["source_text"].splitlines()

        content = "\n".join([
            marker[2],
            *body[1:],
        ])

        simple = (
            all(line.strip() for line in body)
            and not re.search(
                r"</?[a-zA-Z]",
                content,
            )
            and not re.search(
                r"(?<!\w)[a-h]\)\s+",
                content,
            )
            and not any(
                re.match(
                    r"^\s*\d{1,4}[.)]\s",
                    line,
                )
                for line in body[1:]
            )
        )

        if (
            following
            and ord(following[1][1])
            == ord(marker[1]) + 1
            and simple
        ):
            status = "bounded_by_next_label"

        elif not following and complete and simple:
            status = "bounded_by_question_end"

        else:
            status = "unverified_boundary"

        row["candidates"].append({
            "label": marker[1],
            "boundary_status": status,
            "source": span,
            "content": (
                content
                if status.startswith("bounded_")
                else None
            ),
            "correct_answer": None,
        })

    row["status"] = (
        "bounded"
        if complete and all(
            c["content"] is not None
            for c in row["candidates"]
        )
        else "partial"
    )

    return row


def build_text_statement_report(
    questions: list[dict],
    pages: list[str],
    type_report: dict,
) -> dict:
    """Use semantic decisions without modifying legacy questions."""

    decisions = type_report["decisions"]

    if len(decisions) != len(questions):
        raise ValueError(
            "Type report count mismatch"
        )

    lines = [
        (p, n, line)
        for p, page in enumerate(pages, 1)
        for n, line in enumerate(
            page.splitlines(),
            1,
        )
    ]

    blocked = _opaque_positions(lines)

    rows = []
    seen = set()

    for q, d in zip(questions, decisions):
        identity = q.get("composite_id")

        if (
            not identity
            or identity in seen
            or identity != d.get("composite_id")
        ):
            raise ValueError(
                "Type report identity mismatch"
            )

        seen.add(identity)

        if d.get("question_type") == "true_false":
            rows.append(
                _analyse(
                    q,
                    lines,
                    blocked,
                )
            )

    candidates = [
        c
        for row in rows
        for c in row["candidates"]
    ]

    return {
        "schema_version": 1,
        "source": "normalized_page_texts",
        "total_true_false_questions": len(rows),
        "statuses": dict(
            Counter(
                row["status"]
                for row in rows
            )
        ),
        "observed_labels": sum(
            len(row["observed_labels"])
            for row in rows
        ),
        "bounded_statements": sum(
            c["content"] is not None
            for c in candidates
        ),
        "unverified_candidates": sum(
            c["content"] is None
            for c in candidates
        ),
        "decisions": rows,
    }