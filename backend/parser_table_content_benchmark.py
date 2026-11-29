"""Replay formula/content baselines and inspect table structure offline."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .parser_formula_content_benchmark import (
    analyse_report as replay_formula,
)

from .engine.parser_table_content import (
    build_table_content_report,
)

FORMULA_META = {
    "input_report",
    "input_baseline",
    "input_unified_report",
    "input_content_sha256",
}


def analyse_report(
    baseline,
    unified,
    content,
    formula,
):
    replay = replay_formula(
        baseline,
        unified,
        content,
    )

    if replay != {
        k: v
        for k, v in formula.items()
        if k not in FORMULA_META
    }:
        raise ValueError(
            "21.6B replay mismatch"
        )

    table = build_table_content_report(
        content["fields"],

        unified["unified_statements"],

        baseline["normalized_page_texts"],
    )

    return {
        **{
            k: v
            for k, v in replay.items()
            if k not in {
                "scope",
                "formula_report",
            }
        },

        "scope": (
            "saved_table_content_analysis_only"
        ),

        "formula_replay_identical": True,

        "top_level_formula_candidates": replay[
            "formula_report"
        ][
            "total_candidates"
        ],

        "table_report": table,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
    )

    for name in (
        "baseline",
        "unified-report",
        "content-report",
        "report",
        "out",
    ):
        parser.add_argument(
            "--" + name,

            required=True,

            type=Path,
        )

    args = parser.parse_args()

    baseline, unified, content, formula = [
        json.loads(
            p.read_text(
                encoding="utf-8-sig",
            )
        )

        for p in (
            args.baseline,
            args.unified_report,
            args.content_report,
            args.report,
        )
    ]

    content_sha = hashlib.sha256(
        args.content_report.read_bytes()
    ).hexdigest()

    if not (
        formula["input_report"]
        == args.content_report.name

        and formula["input_baseline"]
        == content["input_report"]
        == unified["input_report"]
        == args.baseline.name

        and formula["input_unified_report"]
        == content["input_unified_report"]
        == args.unified_report.name

        and formula["input_content_sha256"]
        == content_sha
    ):
        raise ValueError(
            "Report chain mismatch"
        )

    result = analyse_report(
        baseline,

        unified,

        content,

        formula,
    )

    result.update(
        input_report=args.report.name,

        input_content_report=args.content_report.name,

        input_baseline=args.baseline.name,

        input_unified_report=args.unified_report.name,

        input_formula_sha256=hashlib.sha256(
            args.report.read_bytes()
        ).hexdigest(),

        input_content_sha256=content_sha,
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

    table = result["table_report"]

    print(
        json.dumps(
            {
                k: v

                for k, v in table.items()

                if k not in {
                    "tables",
                    "cell_formula_report",
                }
            },

            indent=2,
        )
    )

    print(
        json.dumps(
            {
                k: v

                for k, v in table[
                    "cell_formula_report"
                ].items()

                if k != "decisions"
            },

            indent=2,
        )
    )

    print("Content and formula replay: PASS")


if __name__ == "__main__":
    main()