"""Tokenize saved question and unified statement content without OCR or mutation."""
from __future__ import annotations

import argparse
import hashlib
import json

from collections import Counter
from pathlib import Path

from .engine.parser_content_blocks import (
    tokenize_content,
)


def _require(condition, message):

    if not condition:
        raise ValueError(message)


def analyse_report(baseline, unified):

    _require(
        baseline["scope"]
        == "saved_ocr_pdf_parser_only"

        and unified["scope"]
        == "saved_unified_statement_regression_only",

        "Unexpected report scope",
    )

    for key in (
        "filename",
        "source_sha256",
        "raw_ocr_sha256",
    ):

        _require(
            baseline[key] == unified[key],

            "Report mismatch: " + key,
        )

    raw = baseline["raw_page_texts"]

    checksum = hashlib.sha256(
        json.dumps(
            raw,

            ensure_ascii=False,

            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    _require(
        checksum == baseline["raw_ocr_sha256"],

        "Raw OCR checksum mismatch",
    )

    questions = baseline["questions"]

    model = unified["unified_statements"]

    decisions = baseline[
        "diagnostics"
    ][
        "question_type"
    ][
        "decisions"
    ]

    ids = [
        q["composite_id"]
        for q in questions
    ]

    _require(
        len(ids)
        == len(set(ids))
        == model["total_questions"]

        and ids == [
            d["composite_id"]
            for d in decisions
        ],

        "Question identity mismatch",
    )

    tf = [
        d["composite_id"]

        for d in decisions

        if d["question_type"] == "true_false"
    ]

    _require(
        tf == [
            r["composite_id"]
            for r in model["decisions"]
        ]

        and len(tf)
        == model["total_true_false_questions"],

        "Statement scope mismatch",
    )

    fields = []

    owners = set()

    def add(
        owner,
        scope,
        value,
        legacy_type=None,
    ):

        _require(
            owner not in owners

            and isinstance(value, str),

            "Invalid content owner",
        )

        owners.add(owner)

        blocks = tokenize_content(
            value,
            owner,
        )

        fields.append({
            "owner_id": owner,

            "scope": scope,

            "legacy_type": legacy_type,

            "source_length": len(value),

            "source_sha256": hashlib.sha256(
                value.encode("utf-8")
            ).hexdigest(),

            "blocks": blocks,
        })

    def add_list(owner, scope, blocks):

        for i, block in enumerate(
            blocks,
            1,
        ):

            add(
                f"{owner}:{i}",

                scope,

                block["value"],

                block.get("type"),
            )

    for q in questions:

        key = q["composite_id"]

        for name in (
            "question_content",
            "explanation_content",
        ):

            add_list(
                f"{key}:{name}",

                name,

                q.get(name, []),
            )

        for i, option in enumerate(
            q.get("mcp_options", []),
            1,
        ):

            add_list(
                f"{key}:option:{i}",

                "option_content",

                option["content"],
            )

        for name in (
            "section_instruction",
            "shared_passage",
        ):

            value = q.get(name, "")

            if value:

                add(
                    f"{key}:{name}",

                    name,

                    value,
                )

    statement_count = 0

    for row in model["decisions"]:

        for s in row["statements"]:

            expected_id = (
                f"{row['composite_id']}_ST_{s['label']}"
            )

            _require(
                s["statement_id"] == expected_id

                and s["correct_answer"] is None,

                "Invalid statement identity or answer",
            )

            add_list(
                expected_id,

                "statement_content",

                s["content"],
            )

            statement_count += 1

    _require(
        statement_count == model["total_statements"],

        "Statement count mismatch",
    )

    blocks = [
        b

        for f in fields

        for b in f["blocks"]
    ]

    _require(
        len(blocks) == len({
            b["block_id"]
            for b in blocks
        }),

        "Duplicate block identity",
    )

    return {
        "scope": (
            "saved_content_block_analysis_only"
        ),

        "schema_version": 1,

        "filename": baseline["filename"],

        "source_sha256": baseline[
            "source_sha256"
        ],

        "raw_ocr_sha256": checksum,

        "total_questions": len(questions),

        "total_statements": statement_count,

        "total_fields": len(fields),

        "total_blocks": len(blocks),

        "field_scopes": dict(
            Counter(
                f["scope"]
                for f in fields
            )
        ),

        "block_types": dict(
            Counter(
                b["type"]
                for b in blocks
            )
        ),

        "issues": dict(
            Counter(
                i

                for b in blocks

                for i in b["issues"]
            )
        ),

        "round_trip_verified_fields": len(fields),

        "fields": fields,
    }


def main():

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    for name in (
        "report",
        "unified-report",
        "out",
    ):

        parser.add_argument(
            "--" + name,

            required=True,

            type=Path,
        )

    args = parser.parse_args()

    baseline = json.loads(
        args.report.read_text(
            encoding="utf-8-sig"
        )
    )

    unified = json.loads(
        args.unified_report.read_text(
            encoding="utf-8-sig"
        )
    )

    _require(
        unified["input_report"] == args.report.name,

        "Report filename mismatch",
    )

    result = analyse_report(
        baseline,
        unified,
    )

    result.update(
        input_report=args.report.name,

        input_unified_report=args.unified_report.name,
    )

    with args.out.open(
        "x",

        encoding="utf-8",
    ) as file:

        json.dump(
            result,

            file,

            ensure_ascii=False,

            indent=2,
        )

        file.write("\n")

    print(
        json.dumps(
            {
                k: v

                for k, v in result.items()

                if k != "fields"
            },

            indent=2,
        )
    )


if __name__ == "__main__":

    main()