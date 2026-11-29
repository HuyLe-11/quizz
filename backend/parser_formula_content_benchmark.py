"""Replay 21.6A and inspect formula candidates without changing source data."""
from __future__ import annotations

import argparse
import hashlib
import json

from pathlib import Path

from .parser_content_block_benchmark import (
    analyse_report as replay_content,
)

from .engine.parser_formula_content import (
    build_formula_report,
)


def analyse_report(
    baseline,
    unified,
    content,
):

    current = replay_content(
        baseline,
        unified,
    )

    saved = {
        k: v

        for k, v in content.items()

        if k not in {
            "input_report",
            "input_unified_report",
        }
    }

    if current != saved:

        raise ValueError(
            "21.6A replay mismatch"
        )

    formulas = build_formula_report(
        current["fields"]
    )

    return {
        "scope": (
            "saved_formula_content_analysis_only"
        ),

        "schema_version": 1,

        "filename": current["filename"],

        "source_sha256": current["source_sha256"],

        "raw_ocr_sha256": current["raw_ocr_sha256"],

        "total_questions": current["total_questions"],

        "total_statements": current["total_statements"],

        "total_fields": current["total_fields"],

        "total_blocks": current["total_blocks"],

        "round_trip_verified_fields": current[
            "round_trip_verified_fields"
        ],

        "content_replay_identical": True,

        "formula_report": formulas,
    }


def main():

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    for name in (
        "baseline",
        "unified-report",
        "report",
        "out",
    ):

        parser.add_argument(
            "--" + name,

            required=True,

            type=Path,
        )

    args = parser.parse_args()

    baseline, unified, content = [
        json.loads(
            p.read_text(
                encoding="utf-8-sig"
            )
        )

        for p in (
            args.baseline,

            args.unified_report,

            args.report,
        )
    ]

    if (
        content["input_report"] != args.baseline.name

        or unified["input_report"] != args.baseline.name

        or content["input_unified_report"]
        != args.unified_report.name
    ):

        raise ValueError(
            "Report filename chain mismatch"
        )

    result = analyse_report(
        baseline,

        unified,

        content,
    )

    result.update(
        input_report=args.report.name,

        input_baseline=args.baseline.name,

        input_unified_report=args.unified_report.name,

        input_content_sha256=hashlib.sha256(
            args.report.read_bytes()
        ).hexdigest(),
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
                    "formula_report"
                ].items()

                if k != "decisions"
            },

            indent=2,
        )
    )

    print("Content replay: PASS")


if __name__ == "__main__":

    main()