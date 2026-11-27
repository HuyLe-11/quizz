"""Replay saved content engines and analyse rich text offline."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .parser_media_content_benchmark import (
    analyse_report as replay_media,
    _read,
    _source,
)

from .engine.parser_rich_content import (
    build_rich_content_report,
)


MEDIA_META = {
    "input_report",
    "input_table_sha256",
    "input_baseline",
    "input_unified_report",
    "input_content_report",
    "input_formula_report",
    "input_content_sha256",
    "input_formula_sha256",
}


def analyse_report(
    baseline,
    unified,
    content,
    formula,
    table,
    media,
):
    replay = replay_media(
        baseline,
        unified,
        content,
        formula,
        table,
    )

    saved = {
        key: value

        for key, value in media.items()

        if key not in MEDIA_META
    }

    if replay != saved:
        raise ValueError(
            "21.6D replay mismatch"
        )

    rich = build_rich_content_report(
        content["fields"],

        table["table_report"]["tables"],
    )

    expected_blocks = (
        replay["total_blocks"]
        + replay["total_cell_blocks"]
    )

    if (
        rich["total_input_blocks"]
        != expected_blocks
    ):
        raise ValueError(
            "Rich content coverage mismatch"
        )

    return {
        **{
            key: value

            for key, value in replay.items()

            if key not in {
                "scope",
                "media_report",
            }
        },

        "scope": (
            "saved_rich_content_analysis_only"
        ),

        "media_replay_identical": True,

        "total_media_assets": replay[
            "media_report"
        ][
            "total_assets"
        ],

        "total_media_references": replay[
            "media_report"
        ][
            "total_references"
        ],

        "rich_report": rich,
    }


def load_report_chain(root, media_path):
    media, media_sha = _read(
        media_path
    )

    table, table_sha = _read(
        _source(
            root,
            "21.6C",
            media["input_report"],
        )
    )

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
        media["input_table_sha256"]
        == table_sha

        and media["input_content_sha256"]
        == table["input_content_sha256"]
        == formula["input_content_sha256"]
        == content_sha

        and media["input_formula_sha256"]
        == table["input_formula_sha256"]
        == formula_sha

        and media["input_content_report"]
        == table["input_content_report"]
        == formula["input_report"]

        and media["input_formula_report"]
        == table["input_report"]

        and media["input_baseline"]
        == table["input_baseline"]
        == formula["input_baseline"]
        == content["input_report"]
        == unified["input_report"]

        and media["input_unified_report"]
        == table["input_unified_report"]
        == formula["input_unified_report"]
        == content["input_unified_report"]
    ):
        raise ValueError(
            "Report chain mismatch"
        )

    metadata = {
        "input_report": media_path.name,

        "input_media_sha256": media_sha,

        "input_table_report": media[
            "input_report"
        ],

        "input_table_sha256": table_sha,

        "input_baseline": media[
            "input_baseline"
        ],

        "input_unified_report": media[
            "input_unified_report"
        ],

        "input_content_report": media[
            "input_content_report"
        ],

        "input_formula_report": media[
            "input_formula_report"
        ],

        "input_content_sha256": content_sha,

        "input_formula_sha256": formula_sha,
    }

    return (
        (
            baseline,
            unified,
            content,
            formula,
            table,
            media,
        ),

        metadata,
    )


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

    inputs, metadata = load_report_chain(
        args.benchmark_root,

        args.report,
    )

    result = analyse_report(*inputs)

    result.update(metadata)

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

    summary = {
        key: value

        for key, value in result[
            "rich_report"
        ].items()

        if key not in {
            "text_decisions",
            "markup_decisions",
            "code_decisions",
        }
    }

    print(
        json.dumps(
            summary,

            ensure_ascii=False,

            indent=2,
        )
    )

    print(
        "Content, formula, table "
        "and media replay: PASS"
    )


if __name__ == "__main__":
    main()