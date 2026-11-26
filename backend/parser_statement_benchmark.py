"""Analyse saved parser reports without OCR, PDF loading or network access."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .engine.parser_text_statements import (
    build_text_statement_report,
)


def analyse_report(report: dict) -> dict:

    if (
        report.get("scope")
        != "saved_ocr_pdf_parser_only"
    ):

        raise ValueError(
            "Expected a Saved OCR Replay report"
        )

    pages = report["normalized_page_texts"]

    if (
        not isinstance(pages, list)
        or not all(
            isinstance(p, str)
            for p in pages
        )
    ):

        raise ValueError(
            "Invalid normalized pages"
        )

    if len(pages) != report["pdf_pages"]:

        raise ValueError(
            "Page count mismatch"
        )

    result = build_text_statement_report(
        report["questions"],

        pages,

        report["diagnostics"]["question_type"],
    )

    return {
        "scope": "saved_text_statement_analysis_only",

        "filename": report["filename"],

        "source_sha256": report["source_sha256"],

        "raw_ocr_sha256": report["raw_ocr_sha256"],

        "question_count": len(
            report["questions"]
        ),

        "text_statements": result,
    }


def main() -> None:

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "--report",
        required=True,
        type=Path,
    )

    parser.add_argument(
        "--out",
        required=True,
        type=Path,
    )

    args = parser.parse_args()

    with args.report.open(
        encoding="utf-8-sig"
    ) as file:

        source = json.load(file)

    result = analyse_report(source)

    result["input_report"] = args.report.name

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
                    "text_statements"
                ].items()

                if k != "decisions"
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()