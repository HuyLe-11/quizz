"""Replay saved PaddleOCR text through the current PDF parser, offline."""
from __future__ import annotations

import argparse
import hashlib
import json
import socket
import time
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import pymupdf


SCOPES = {
    "cached_ocr_pdf_parser_only",
    "saved_ocr_pdf_parser_only",
}


def replay(pdf_path: Path, report_path: Path) -> dict:
    started = time.perf_counter()

    source = json.loads(
        report_path.read_text(encoding="utf-8-sig")
    )

    if (
        not isinstance(source, dict)
        or not isinstance(source.get("scope"), str)
        or source["scope"] not in SCOPES
    ):
        raise ValueError(
            "Unsupported source report scope."
        )

    pdf = pdf_path.read_bytes()

    digest = hashlib.sha256(pdf).hexdigest()

    if digest != source.get("source_sha256"):
        raise ValueError(
            "PDF SHA-256 does not match source report."
        )

    filename = source.get("filename")
    model = source.get("model")

    if not isinstance(filename, str) or not filename.strip():
        raise ValueError("Missing original filename.")

    if not isinstance(model, str) or not model.strip():
        raise ValueError("Missing original OCR model.")

    pages = source.get("raw_page_texts")

    if not isinstance(pages, list) or not all(
        isinstance(p, str) for p in pages
    ):
        raise ValueError("Invalid raw_page_texts.")

    with pymupdf.open(
        stream=pdf,
        filetype="pdf",
    ) as document:
        count = document.page_count

        native_chars = [
            len(page.get_text())
            for page in document
        ]

    if (
        not count
        or len(pages) != count
        or source.get("pdf_pages") != count
    ):
        raise ValueError(
            "PDF and OCR page counts do not match."
        )

    summary = source.get("summary")

    expected = (
        summary.get("expected_questions")
        if isinstance(summary, dict)
        else None
    )

    if type(expected) is not int or expected < 1:
        raise ValueError(
            "Invalid expected_questions in source report."
        )

    raw_hash = hashlib.sha256(
        json.dumps(
            pages,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    if (
        "raw_ocr_sha256" in source
        and source["raw_ocr_sha256"] != raw_hash
    ):
        raise ValueError(
            "Saved OCR checksum does not match."
        )

    load_seconds = round(
        time.perf_counter() - started,
        4,
    )

    network_attempts = []

    def deny(*args, **kwargs):
        network_attempts.append(
            "blocked network operation"
        )

        raise RuntimeError(
            "Network access is forbidden during "
            "saved OCR replay."
        )

    with (
        patch.object(socket.socket, "connect", deny),
        patch.object(socket.socket, "connect_ex", deny),
        patch.object(socket, "getaddrinfo", deny),
        patch.object(socket.socket, "sendto", deny),
    ):
        from backend.engine.parser_pipeline import (
            parse_pdf_questions,
        )

        parsed = parse_pdf_questions(
            pdf,
            list(pages),
            Path(filename).stem,
            embed_context=False,
        )

    if network_attempts:
        raise RuntimeError(
            "Parser attempted network access."
        )

    if parsed["raw_page_texts"] != pages:
        raise ValueError(
            "Parser did not preserve raw OCR input."
        )

    questions = parsed["questions"]

    numbers = Counter(
        q["question_id"]
        for q in questions
    )

    diagnostics = parsed["diagnostics"]

    review = diagnostics["review_summary"]

    return {
        "scope": "saved_ocr_pdf_parser_only",
        "filename": filename,
        "source_sha256": digest,
        "model": model,
        "pdf_pages": count,
        "native_text_chars_by_page": native_chars,
        "raw_ocr_sha256": raw_hash,
        "input_report": report_path.name,
        "cache_hits": [],
        "network_attempts": network_attempts,
        "summary": {
            **review,
            "expected_questions": expected,
            "actual_questions": len(questions),
            "count_matches": len(questions) == expected,
            "question_types": dict(
                Counter(
                    q["type"]
                    for q in questions
                )
            ),
            "option_counts": dict(
                Counter(
                    str(len(q.get("mcp_options", [])))
                    for q in questions
                )
            ),
            "duplicate_source_numbers": sorted(
                n
                for n, c in numbers.items()
                if c > 1
            ),
            "questions_with_context": sum(
                bool(q.get("shared_passage"))
                for q in questions
            ),
            "answers_present": sum(
                bool(
                    q.get("fill_in_answers")
                    or any(
                        o.get("is_correct")
                        for o in q.get("mcp_options", [])
                    )
                )
                for q in questions
            ),
        },
        "timings": {
            "saved_ocr_load_seconds": load_seconds,
            **parsed["timings"],
        },
        "baseline_comparison": {
            "questions_identical": (
                questions == source.get("questions")
            ),
            "normalized_pages_identical": (
                parsed["page_texts"]
                == source.get("normalized_page_texts")
            ),
            "previous_actual_questions": (
                summary.get("actual_questions")
            ),
        },
        "raw_page_texts": pages,
        "normalized_page_texts": parsed["page_texts"],
        "questions": questions,
        "diagnostics": diagnostics,
    }


def main() -> int:
    cli = argparse.ArgumentParser(
        description=__doc__
    )

    cli.add_argument(
        "--pdf",
        required=True,
        type=Path,
    )

    cli.add_argument(
        "--report",
        required=True,
        type=Path,
    )

    cli.add_argument(
        "--out",
        required=True,
        type=Path,
    )

    args = cli.parse_args()

    try:
        if args.out.exists():
            raise FileExistsError(
                "Output already exists; choose a new path."
            )

        report = replay(
            args.pdf,
            args.report,
        )

        with args.out.open(
            "x",
            encoding="utf-8",
        ) as handle:
            json.dump(
                report,
                handle,
                ensure_ascii=False,
                indent=2,
            )

        print(
            json.dumps(
                report["summary"],
                ensure_ascii=True,
                indent=2,
            )
        )

        print(
            json.dumps(
                report["baseline_comparison"],
                indent=2,
            )
        )

        return 0

    except (
        OSError,
        ValueError,
        RuntimeError,
    ) as exc:
        print(
            json.dumps(
                {
                    "status": "replay_failed",
                    "reason": str(exc),
                },
                ensure_ascii=True,
            )
        )

        return 2


if __name__ == "__main__":
    raise SystemExit(main())