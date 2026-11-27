"""Verify saved structural evidence and resolve statements without OCR requests."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re

from collections import Counter
from copy import deepcopy
from pathlib import Path

import pymupdf

from .engine.parser_table_statements import (
    build_table_statement_report,
)

from .engine.parser_statement_recovery import (
    build_recovery_report,
    read_native_lines,
)

from .engine.parser_unified_statements import (
    build_unified_statement_report,
)


def _require(condition, message):

    if not condition:
        raise ValueError(message)


def _sha(value):

    return hashlib.sha256(
        value
    ).hexdigest()


def _verify_text(pages, report):

    lines = [
        (p, i, t)

        for p, page in enumerate(pages, 1)

        for i, t in enumerate(
            page.splitlines(),
            1,
        )
    ]

    positions = {
        (p, i): k

        for k, (p, i, _) in enumerate(lines)
    }

    count = 0

    for row in report["decisions"]:

        spans = (
            [row["prefix"]]
            if row["prefix"]
            else []
        ) + [
            c["source"]
            for c in row["candidates"]
        ]

        cursor = -1

        for span in spans:

            start = span["start"]
            end = span["end"]

            lo = positions.get((
                start["page"],
                start["line"],
            ))

            hi = positions.get((
                end["page"],
                end["line"],
            ))

            _require(
                lo is not None
                and hi is not None
                and cursor < lo <= hi,
                "Invalid or overlapping OCR source spans",
            )

            _require(
                "\n".join(
                    t
                    for _, _, t in lines[lo:hi + 1]
                ) == span["source_text"],
                "Text source mismatch",
            )

            cursor = hi

            count += 1

    candidates = [
        c

        for row in report["decisions"]

        for c in row["candidates"]
    ]

    _require(
        report["total_true_false_questions"]
        == len(report["decisions"])

        and report["statuses"] == dict(
            Counter(
                r["status"]
                for r in report["decisions"]
            )
        )

        and report["observed_labels"] == sum(
            len(r["observed_labels"])
            for r in report["decisions"]
        )

        and report["bounded_statements"] == sum(
            c["content"] is not None
            for c in candidates
        )

        and report["unverified_candidates"] == sum(
            c["content"] is None
            for c in candidates
        ),

        "Text report counts mismatch",
    )

    return count


def _compare_recovery(saved, current):

    # PyMuPDF versions may differ slightly in line geometry.
    # All other evidence must match exactly.
    # Tolerate at most 3 PDF points per coordinate.

    a = deepcopy(saved)
    b = deepcopy(current)

    ar = a["decisions"]
    br = b["decisions"]

    _require(
        len(ar) == len(br),
        "Recovery row count mismatch",
    )

    delta = 0.0

    for old, new in zip(ar, br):

        _require(
            len(old["statements"]) == len(new["statements"]),
            "Recovery count mismatch",
        )

        for x, y in zip(
            old["statements"],
            new["statements"],
        ):

            box1 = x["native_evidence"].pop(
                "bbox"
            )

            box2 = y["native_evidence"].pop(
                "bbox"
            )

            _require(
                len(box1) == len(box2) == 4

                and all(
                    math.isfinite(v)

                    for v in box1 + box2
                ),

                "Invalid native box",
            )

            delta = max(
                delta,

                *(
                    abs(v - w)

                    for v, w in zip(box1, box2)
                ),
            )

    _require(
        a == b
        and delta <= 3.0,
        "Recovery replay mismatch",
    )

    return round(delta, 6)


def _strings(value):

    if isinstance(value, str):

        yield value

    elif isinstance(value, dict):

        for child in value.values():

            yield from _strings(child)

    elif isinstance(value, list):

        for child in value:

            yield from _strings(child)


def _table_counts(raw, questions):

    tables = [
        m[0]

        for page in raw

        for m in re.finditer(
            r"<table\b[^>]*>.*?</table\s*>",
            page,
            re.I | re.S,
        )
    ]

    content = list(
        _strings(questions)
    )

    return {
        "raw_flat_table_matches": len(tables),

        "raw_flat_tables_in_questions": sum(
            any(
                t in v
                for v in content
            )

            for t in tables
        ),
    }


def analyse_report(
    pdf,
    previous,
    baseline,
    combined,
    recovered,
):

    scopes = [
        "saved_ocr_pdf_parser_only",

        "saved_ocr_pdf_parser_only",

        "saved_combined_statement_analysis_only",

        "saved_statement_boundary_recovery_only",
    ]

    reports = [
        previous,
        baseline,
        combined,
        recovered,
    ]

    for report, scope in zip(reports, scopes):

        _require(
            report["scope"] == scope,
            "Unexpected report scope",
        )

        for field in (
            "filename",
            "source_sha256",
            "raw_ocr_sha256",
        ):

            _require(
                report[field] == baseline[field],
                "Report identity mismatch: " + field,
            )

    raw = baseline["raw_page_texts"]

    pages = baseline["normalized_page_texts"]

    _require(
        _sha(pdf) == baseline["source_sha256"],
        "PDF checksum mismatch",
    )

    _require(
        _sha(
            json.dumps(
                raw,

                ensure_ascii=False,

                separators=(",", ":"),
            ).encode("utf-8")
        ) == baseline["raw_ocr_sha256"],

        "Raw OCR checksum mismatch",
    )

    with pymupdf.open(
        stream=pdf,
        filetype="pdf",
    ) as doc:

        _require(
            len(doc)
            == len(raw)
            == len(pages)
            == baseline["pdf_pages"],

            "Page count mismatch",
        )

    for field in (
        "questions",
        "raw_page_texts",
        "normalized_page_texts",
        "summary",
    ):

        _require(
            previous[field] == baseline[field],
            "Structural regression: " + field,
        )

    other = {
        k: v

        for k, v in baseline["diagnostics"].items()

        if k != "question_type"
    }

    _require(
        previous["diagnostics"] == other,
        "Unexpected diagnostic regression",
    )

    _require(
        previous["network_attempts"]
        == baseline["network_attempts"]
        == [],

        "Unexpected saved network attempts",
    )

    questions = baseline["questions"]

    types = baseline["diagnostics"]["question_type"]

    _require(
        len(questions)
        == combined["question_count"]
        == recovered["question_count"]
        == types["total_questions"]
        == len(types["decisions"]),

        "Question count mismatch",
    )

    for i, (q, d) in enumerate(
        zip(questions, types["decisions"]),
        1,
    ):

        _require(
            q["question_index"]
            == d["question_index"]
            == i

            and q["composite_id"]
            == d["composite_id"]

            and q["section_index"]
            == d["section_index"]

            and q["source_question_number"]
            == d["source_question_number"]
            == q["question_id"]

            and q["type"] == d["legacy_type"],

            "Question metadata mismatch",
        )

    _require(
        types["question_types"] == dict(
            Counter(
                d["question_type"]
                for d in types["decisions"]
            )
        ),

        "Semantic type count mismatch",
    )

    text = recovered["text_statements"]

    table = recovered["table_statements"]

    _require(
        text == combined["text_statements"]

        and table == combined["table_statements"],

        "Prior statement evidence changed",
    )

    span_count = _verify_text(
        pages,
        text,
    )

    replay_table = build_table_statement_report(
        questions,

        pages,

        text,
    )

    _require(
        table == replay_table,
        "Table replay mismatch",
    )

    native = (
        read_native_lines(pdf)

        if any(
            r["status"] == "partial"
            for r in text["decisions"]
        )

        else []
    )

    replay_recovery = build_recovery_report(
        questions,

        pages,

        text,

        native,
    )

    delta = _compare_recovery(
        recovered["boundary_recovery"],

        replay_recovery,
    )

    unified = build_unified_statement_report(
        questions,

        types,

        text,

        table,

        recovered["boundary_recovery"],
    )

    before = (
        text["bounded_statements"]

        + table["bounded_statements"]
    )

    _require(
        before
        == combined["combined_bounded_statements"]
        == recovered["previous_bounded_statements"]

        and before + replay_recovery[
            "added_bounded_statements"
        ]
        == recovered["combined_bounded_statements"]
        == unified["total_statements"],

        "Unified statement count mismatch",
    )

    return {
        "scope": (
            "saved_unified_statement_regression_only"
        ),

        "filename": baseline["filename"],

        "source_sha256": baseline["source_sha256"],

        "raw_ocr_sha256": baseline["raw_ocr_sha256"],

        "regression": {
            "legacy_questions_unchanged": True,

            "raw_and_normalized_pages_unchanged": True,

            "previous_statement_reports_unchanged": True,

            "text_source_spans_verified": span_count,

            "table_replay_identical": True,

            "recovery_replay_verified": True,

            "native_bbox_max_delta_pt": delta,

            "semantic_question_types": deepcopy(
                types["question_types"]
            ),

            "questions_with_shared_passage": sum(
                bool(q.get("shared_passage"))
                for q in questions
            ),

            **_table_counts(
                raw,
                questions,
            ),
        },

        "unified_statements": unified,
    }


def main():

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    for name in (
        "pdf",
        "previous-report",
        "report",
        "combined-report",
        "recovery-report",
        "out",
    ):

        parser.add_argument(
            "--" + name,

            required=True,

            type=Path,
        )

    args = parser.parse_args()

    previous, baseline, combined, recovered = [
        json.loads(
            p.read_text(
                encoding="utf-8-sig"
            )
        )

        for p in (
            args.previous_report,

            args.report,

            args.combined_report,

            args.recovery_report,
        )
    ]

    _require(
        baseline["input_report"]
        == args.previous_report.name

        and combined["input_report"]
        == recovered["input_report"]
        == args.report.name

        and recovered["input_combined_report"]
        == args.combined_report.name,

        "Report filename chain mismatch",
    )

    result = analyse_report(
        args.pdf.read_bytes(),

        previous,

        baseline,

        combined,

        recovered,
    )

    result.update(
        input_report=args.report.name,

        input_previous_report=args.previous_report.name,

        input_combined_report=args.combined_report.name,

        input_recovery_report=args.recovery_report.name,
    )

    with args.out.open(
        "x",
        encoding="utf-8",
    ) as f:

        json.dump(
            result,

            f,

            ensure_ascii=False,

            indent=2,
        )

        f.write("\n")

    print(
        json.dumps(
            {
                k: v

                for k, v in result[
                    "unified_statements"
                ].items()

                if k != "decisions"
            },

            indent=2,
        )
    )

    print(
        json.dumps(
            result["regression"],

            indent=2,
        )
    )


if __name__ == "__main__":

    main()