"""Inventory native evidence using verified saved report identities; no engine replay."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .engine.parser_native_evidence import (
    build_native_evidence,
)


SOURCES = {
    "baseline": (
        "21.5D.5",
        "input_baseline",
        "saved_ocr_pdf_parser_only",
        None,
    ),

    "unified": (
        "21.5D.7",
        "input_unified_report",
        "saved_unified_statement_regression_only",
        None,
    ),

    "content": (
        "21.6A",
        "input_content_report",
        "saved_content_block_analysis_only",
        "input_content_sha256",
    ),

    "formula": (
        "21.6B",
        "input_formula_report",
        "saved_formula_content_analysis_only",
        "input_formula_sha256",
    ),

    "table": (
        "21.6C",
        "input_table_report",
        "saved_table_content_analysis_only",
        "input_table_sha256",
    ),

    "media": (
        "21.6D",
        "input_report",
        "saved_media_content_analysis_only",
        "input_media_sha256",
    ),
}


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _read(path):
    data = path.read_bytes()

    return (
        json.loads(
            data.decode("utf-8-sig")
        ),

        _sha(data),
    )


def load_saved_chain(root, rich_path):
    rich, rich_sha = _read(rich_path)

    _require(
        rich["scope"]
        == "saved_rich_content_analysis_only",

        "Wrong rich report scope",
    )

    reports = {}

    manifest = {
        "rich": {
            "filename": rich_path.name,
            "sha256": rich_sha,
        }
    }

    for key, (
        folder,
        field,
        scope,
        sha_field,
    ) in SOURCES.items():

        name = rich[field]

        _require(
            isinstance(name, str)

            and name.endswith(".json")

            and not any(
                c in name
                for c in "/\\:"
            ),

            "Invalid report filename",
        )

        report, digest = _read(
            root / folder / name
        )

        _require(
            report["scope"] == scope,

            "Wrong source scope: " + key,
        )

        if sha_field:
            _require(
                rich[sha_field] == digest,

                "Source checksum mismatch: "
                + key,
            )

        for identity in (
            "filename",
            "source_sha256",
            "raw_ocr_sha256",
        ):
            _require(
                report[identity] == rich[identity],

                "Source identity mismatch: "
                + key,
            )

        reports[key] = report

        manifest[key] = {
            "filename": name,
            "sha256": digest,
        }

    b, u, c, f, t, m = (
        reports[k]
        for k in SOURCES
    )

    names = {
        k: v["filename"]
        for k, v in manifest.items()
    }

    _require(
        u["input_report"]
        == c["input_report"]
        == names["baseline"]

        and c["input_unified_report"]
        == names["unified"],

        "Baseline link mismatch",
    )

    for report in (f, t, m):
        _require(
            report["input_baseline"]
            == names["baseline"]

            and report["input_unified_report"]
            == names["unified"]

            and report["input_content_sha256"]
            == manifest["content"]["sha256"],

            "Prior report link mismatch",
        )

    _require(
        f["input_report"]
        == t["input_content_report"]
        == m["input_content_report"]
        == names["content"]

        and t["input_report"]
        == m["input_formula_report"]
        == names["formula"]

        and m["input_report"]
        == names["table"],

        "Content chain mismatch",
    )

    _require(
        t["input_formula_sha256"]
        == m["input_formula_sha256"]
        == manifest["formula"]["sha256"]

        and m["input_table_sha256"]
        == manifest["table"]["sha256"],

        "Content checksum chain mismatch",
    )

    return b, rich, manifest


def analyse_report(pdf_bytes, baseline, rich):
    _require(
        baseline["scope"]
        == "saved_ocr_pdf_parser_only"

        and rich["scope"]
        == "saved_rich_content_analysis_only",

        "Wrong report scope",
    )

    for key in (
        "filename",
        "source_sha256",
        "raw_ocr_sha256",
    ):
        _require(
            baseline[key] == rich[key],

            "Report identity mismatch: " + key,
        )

    _require(
        _sha(pdf_bytes)
        == baseline["source_sha256"],

        "PDF checksum mismatch",
    )

    raw = baseline["raw_page_texts"]

    _require(
        _sha(
            json.dumps(
                raw,

                ensure_ascii=False,

                separators=(",", ":"),
            ).encode("utf-8")
        )
        == baseline["raw_ocr_sha256"],

        "Raw OCR checksum mismatch",
    )

    _require(
        len(raw)
        == len(baseline["normalized_page_texts"])
        == baseline["pdf_pages"],

        "Saved page count mismatch",
    )

    _require(
        len(baseline["questions"])
        == rich["total_questions"],

        "Question count mismatch",
    )

    _require(
        all(
            rich[k] is True

            for k in (
                "content_replay_identical",
                "formula_replay_identical",
                "table_replay_identical",
                "media_replay_identical",
            )
        ),

        "Prior regression flag failed",
    )

    _require(
        rich["rich_report"]["total_input_blocks"]
        == rich["total_blocks"]
        + rich["total_cell_blocks"]

        and rich["round_trip_verified_fields"]
        == rich["total_fields"],

        "Prior coverage mismatch",
    )

    native = build_native_evidence(
        pdf_bytes
    )

    _require(
        native["total_pages"] == len(raw),

        "Native page count mismatch",
    )

    return {
        "scope": (
            "saved_native_evidence_inventory_only"
        ),

        "schema_version": 1,

        "filename": baseline["filename"],

        "source_sha256": baseline[
            "source_sha256"
        ],

        "raw_ocr_sha256": baseline[
            "raw_ocr_sha256"
        ],

        "total_questions": rich[
            "total_questions"
        ],

        "total_content_blocks": rich[
            "rich_report"
        ][
            "total_input_blocks"
        ],

        "prior_engine_replay_performed": False,

        "corrections_applied": 0,

        "native_report": native,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
    )

    for name in (
        "benchmark-root",
        "pdf",
        "report",
        "out",
    ):
        parser.add_argument(
            "--" + name,

            type=Path,

            required=True,
        )

    args = parser.parse_args()

    baseline, rich, manifest = (
        load_saved_chain(
            args.benchmark_root,

            args.report,
        )
    )

    _require(
        args.pdf.name == baseline["filename"],

        "PDF filename mismatch",
    )

    result = analyse_report(
        args.pdf.read_bytes(),

        baseline,

        rich,
    )

    result["input_manifest"] = manifest

    with args.out.open(
        "x",

        encoding="utf-8",
    ) as out:

        json.dump(
            result,

            out,

            ensure_ascii=False,

            indent=2,

            allow_nan=False,
        )

        out.write("\n")

    print(
        json.dumps(
            {
                k: v

                for k, v in result[
                    "native_report"
                ].items()

                if k != "pages"
            },

            indent=2,
        )
    )

    print(
        "Saved chain and native inventory: "
        "PASS (no prior engine replay)"
    )


if __name__ == "__main__":
    main()