"""Analyse saved table statements and retain the existing text report."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .engine.parser_table_statements import (
    build_table_statement_report,
)


def analyse_report(
    report,
    text_report,
):

    if (
        report.get("scope")
        != "saved_ocr_pdf_parser_only"

        or text_report.get("scope")
        != "saved_text_statement_analysis_only"
    ):

        raise ValueError(
            "Unexpected report scope"
        )

    for key in (
        "filename",
        "source_sha256",
        "raw_ocr_sha256",
    ):

        if report[key] != text_report[key]:

            raise ValueError(
                "Report identity mismatch: "
                + key
            )

    pages = report["normalized_page_texts"]

    raw = report["raw_page_texts"]

    if (
        not all(
            isinstance(p, str)
            for p in pages + raw
        )

        or len(pages) != len(raw)

        or len(pages) != report["pdf_pages"]
    ):

        raise ValueError(
            "Invalid pages"
        )

    checksum = hashlib.sha256(
        json.dumps(
            raw,

            ensure_ascii=False,

            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    if checksum != report["raw_ocr_sha256"]:

        raise ValueError(
            "Raw OCR checksum mismatch"
        )

    questions = report["questions"]

    text = text_report["text_statements"]

    expected_ids = [
        d["composite_id"]

        for d in report[
            "diagnostics"
        ][
            "question_type"
        ][
            "decisions"
        ]

        if d["question_type"] == "true_false"
    ]

    if (
        len(questions)
        != text_report["question_count"]

        or expected_ids != [
            d["composite_id"]

            for d in text["decisions"]
        ]
    ):

        raise ValueError(
            "Text report does not match semantic decisions"
        )

    table = build_table_statement_report(
        questions,
        pages,
        text,
    )

    return {
        "scope": (
            "saved_combined_statement_analysis_only"
        ),

        "filename": report["filename"],

        "source_sha256": report[
            "source_sha256"
        ],

        "raw_ocr_sha256": checksum,

        "question_count": len(questions),

        "text_statements": text,

        "table_statements": table,

        "combined_bounded_statements": (
            text["bounded_statements"]

            + table["bounded_statements"]
        ),
    }


def main():

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    for name in (
        "report",
        "text-report",
        "out",
    ):

        parser.add_argument(
            "--" + name,

            required=True,

            type=Path,
        )

    args = parser.parse_args()

    report = json.loads(
        args.report.read_text(
            encoding="utf-8-sig"
        )
    )

    text = json.loads(
        args.text_report.read_text(
            encoding="utf-8-sig"
        )
    )

    if text.get("input_report") != args.report.name:

        raise ValueError(
            "Text report input filename mismatch"
        )

    result = analyse_report(
        report,
        text,
    )

    result.update(
        input_report=args.report.name,

        input_text_report=args.text_report.name,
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

                for k, v in result[
                    "table_statements"
                ].items()

                if k != "decisions"
            },

            indent=2,
        )
    )

    print(
        "Combined bounded statements:",

        result[
            "combined_bounded_statements"
        ],
    )


if __name__ == "__main__":

    main()