"""Replay 21.6A-C and analyse saved media references without OCR or I/O to assets."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .parser_table_content_benchmark import (
    analyse_report as replay_table,
)

from .engine.parser_media_content import (
    build_media_report,
)

TABLE_META = {
    "input_report",
    "input_content_report",
    "input_baseline",
    "input_unified_report",
    "input_formula_sha256",
    "input_content_sha256",
}


def analyse_report(
    baseline,
    unified,
    content,
    formula,
    table,
):
    replay = replay_table(
        baseline,
        unified,
        content,
        formula,
    )

    if replay != {
        k: v
        for k, v in table.items()
        if k not in TABLE_META
    }:
        raise ValueError(
            "21.6C replay mismatch"
        )

    media = build_media_report(
        baseline["source_sha256"],

        baseline["raw_page_texts"],

        baseline["normalized_page_texts"],

        content["fields"],

        replay["table_report"]["tables"],
    )

    return {
        **{
            k: v
            for k, v in replay.items()
            if k not in {
                "scope",
                "table_report",
            }
        },

        "scope": (
            "saved_media_content_analysis_only"
        ),

        "table_replay_identical": True,

        "total_cell_blocks": replay[
            "table_report"
        ][
            "total_cell_blocks"
        ],

        "media_report": media,
    }


def _read(path):
    data = path.read_bytes()

    return (
        json.loads(
            data.decode("utf-8-sig")
        ),

        hashlib.sha256(data).hexdigest(),
    )


def _source(root, folder, name):
    if (
        not isinstance(name, str)

        or not name.endswith(".json")

        or any(
            c in name
            for c in ("/", "\\", ":")
        )
    ):
        raise ValueError(
            "Invalid report filename"
        )

    return root / folder / name


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    for name in (
        "benchmark-root",
        "report",
        "out",
    ):
        parser.add_argument(
            "--" + name,
            required=True,
            type=Path,
        )

    args = parser.parse_args()

    table, table_sha = _read(
        args.report
    )

    root = args.benchmark_root

    baseline, _ = _read(
        _source(
            root,
            "21.5D.5",
            table["input_baseline"],
        )
    )

    unified, _ = _read(
        _source(
            root,
            "21.5D.7",
            table["input_unified_report"],
        )
    )

    content, content_sha = _read(
        _source(
            root,
            "21.6A",
            table["input_content_report"],
        )
    )

    formula, formula_sha = _read(
        _source(
            root,
            "21.6B",
            table["input_report"],
        )
    )

    if not (
        table["input_formula_sha256"]
        == formula_sha

        and table["input_content_sha256"]
        == formula["input_content_sha256"]
        == content_sha

        and table["input_content_report"]
        == formula["input_report"]

        and table["input_baseline"]
        == formula["input_baseline"]
        == content["input_report"]
        == unified["input_report"]

        and table["input_unified_report"]
        == formula["input_unified_report"]
        == content["input_unified_report"]
    ):
        raise ValueError(
            "Report chain mismatch"
        )

    result = analyse_report(
        baseline,
        unified,
        content,
        formula,
        table,
    )

    result.update(
        input_report=args.report.name,

        input_table_sha256=table_sha,

        input_baseline=table["input_baseline"],

        input_unified_report=table[
            "input_unified_report"
        ],

        input_content_report=table[
            "input_content_report"
        ],

        input_formula_report=table[
            "input_report"
        ],

        input_content_sha256=content_sha,

        input_formula_sha256=formula_sha,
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
                    "media_report"
                ].items()
                if k not in {
                    "assets",
                    "references",
                }
            },
            indent=2,
        )
    )

    print(
        "Content, formula and table replay: PASS"
    )


if __name__ == "__main__":
    main()