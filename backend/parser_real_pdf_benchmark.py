"""Offline replay of cached PaddleOCR results through the PDF parser."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import socket
import sqlite3
import tempfile

from collections import Counter
from contextlib import closing
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import pymupdf
import requests

from .engine import paddle_resilient as paddle
from .engine.ocr_job_journal import DEFAULT_PATH
from .engine.paddle_client import extract_page_texts
from .engine.parser_pipeline import parse_pdf_questions


class CacheUnavailable(RuntimeError):
    pass


def copy_journal(
    source: Path,
    target: Path,
) -> None:
    if not source.is_file():
        raise CacheUnavailable(
            "OCR journal not found."
        )

    with closing(
        sqlite3.connect(
            source.resolve().as_uri() + "?mode=ro",
            uri=True,
        )
    ) as original, closing(
        sqlite3.connect(target)
    ) as copy:

        original.backup(copy)


def replay(
    pdf: Path,
    owner: str,
    filename: str,
    model: str,
    journal_path: Path,
    expected_count: int,
) -> dict:

    if expected_count < 1:
        raise ValueError(
            "Expected question count must be positive."
        )

    contents = pdf.read_bytes()

    with pymupdf.open(
        stream=contents,
        filetype="pdf",
    ) as doc:

        page_count = len(doc)

        native_chars = [
            len(p.get_text().strip())
            for p in doc
        ]

    hits = []
    network_attempts = []

    def deny(*args, **kwargs):
        network_attempts.append("blocked")

        raise CacheUnavailable(
            "Network access is disabled."
        )

    def cached_batch(
        batch,
        *,
        model,
        journal=None,
        **kwargs,
    ):
        if journal is None:
            raise CacheUnavailable(
                "Missing owner-scoped journal."
            )

        key = journal.batch_key(
            batch.start_page,
            batch.page_count,
            model,
        )

        with closing(
            sqlite3.connect(journal.path)
        ) as conn:

            record = journal._read(conn, key)

        if (
            record is not None
            and record.state == "failed"
        ):
            raise paddle.client.PaddleOCRJobFailedError(
                "Cached failed job."
            )

        if (
            record is None
            or record.state != "completed"
        ):
            raise CacheUnavailable(
                f"No completed cache for page "
                f"{batch.start_page + 1}, {model}."
            )

        cached = journal.load_result(
            key,
            record.claim_id,
            record.job_id,
            page_count=batch.page_count,
        )

        if cached is None:
            raise CacheUnavailable(
                "Cached payload is missing or invalid."
            )

        pages, info = cached

        hits.append({
            "first_page": batch.start_page + 1,
            "page_count": batch.page_count,
            "model": model,
        })

        return record.job_id, pages, info

    with tempfile.TemporaryDirectory(
        prefix="quizpdf-replay-"
    ) as tmp:

        root = Path(tmp)

        source = root / "source.pdf"
        source.write_bytes(contents)

        journal = root / "jobs.sqlite3"

        copy_journal(
            journal_path,
            journal,
        )

        with patch.object(
            paddle,
            "_process_batch",
            side_effect=cached_batch,
        ), patch.object(
            paddle,
            "supplemental_candidates",
            return_value=[],
        ), patch.object(
            requests.sessions.Session,
            "request",
            side_effect=deny,
        ), patch.object(
            socket.socket,
            "connect",
            side_effect=deny,
        ), patch.object(
            socket.socket,
            "connect_ex",
            side_effect=deny,
        ):

            started = perf_counter()

            _, raw = paddle.recognize_pdf(
                str(source),
                model,
                user_id=owner,
                filename=filename,
                journal_path=journal,
            )

            cache_seconds = (
                perf_counter() - started
            )

            pages = extract_page_texts(raw)

            if len(pages) != page_count:
                raise CacheUnavailable(
                    "Cached PDF page count mismatch."
                )

            parsed = parse_pdf_questions(
                contents,
                pages,
                Path(filename).stem,
                embed_context=False,
            )

    if network_attempts:
        raise CacheUnavailable(
            "Unexpected network attempt in replay."
        )

    questions = parsed["questions"]

    numbers = Counter(
        q["question_id"]
        for q in questions
    )

    summary = {
        "expected_questions": expected_count,

        "actual_questions": len(questions),

        "count_matches": (
            len(questions) == expected_count
        ),

        "question_types": dict(
            Counter(
                q["type"]
                for q in questions
            )
        ),

        "option_counts": dict(
            Counter(
                len(q["mcp_options"])
                for q in questions
            )
        ),

        "duplicate_source_numbers": [
            n
            for n, count in numbers.items()
            if count > 1
        ],

        "questions_with_context": sum(
            bool(q.get("shared_passage"))
            for q in questions
        ),

        "answers_present": sum(
            bool(q.get("fill_in_answers"))
            or any(
                o.get("is_correct")
                for o in q["mcp_options"]
            )
            for q in questions
        ),

        **parsed["diagnostics"]["review_summary"],
    }

    return {
        "scope": "cached_ocr_pdf_parser_only",

        "filename": filename,

        "source_sha256": hashlib.sha256(
            contents
        ).hexdigest(),

        "model": model,

        "pdf_pages": page_count,

        "native_text_chars_by_page": native_chars,

        "cache_hits": hits,

        "network_attempts": network_attempts,

        "summary": summary,

        "timings": {
            "cache_replay_seconds": round(
                cache_seconds,
                4,
            ),

            **parsed["timings"],
        },

        "raw_page_texts": pages,

        "normalized_page_texts": parsed["page_texts"],

        "questions": questions,

        "diagnostics": parsed["diagnostics"],
    }


def main() -> int:

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "--pdf",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--owner",
        required=True,
    )

    parser.add_argument(
        "--filename",
        help="Original upload filename",
    )

    parser.add_argument(
        "--model",
        choices=[
            "PaddleOCR-VL-1.6",
            "PP-OCRv6",
        ],
        default="PaddleOCR-VL-1.6",
    )

    parser.add_argument(
        "--journal",
        type=Path,
        default=DEFAULT_PATH,
    )

    parser.add_argument(
        "--env-file",
        type=Path,
    )

    parser.add_argument(
        "--expected-count",
        type=int,
        required=True,
    )

    parser.add_argument(
        "--out",
        type=Path,
        required=True,
    )

    args = parser.parse_args()

    if args.out.exists():
        parser.error(
            "Output already exists; use a new file."
        )

    if args.env_file:
        from dotenv import load_dotenv

        if not args.env_file.is_file():
            parser.error(
                "Environment file does not exist."
            )

        load_dotenv(
            args.env_file,
            override=False,
        )

    if not os.getenv("PADDLEOCR_ACCESS_TOKEN"):
        parser.error(
            "Load the original OCR configuration first."
        )

    try:
        report = replay(
            args.pdf,
            args.owner,
            args.filename or args.pdf.name,
            args.model,
            args.journal,
            args.expected_count,
        )

    except CacheUnavailable as exc:
        print(
            json.dumps({
                "status": "cache_unavailable",
                "reason": str(exc),
            })
        )

        return 2

    with args.out.open(
        "x",
        encoding="utf-8",
    ) as stream:

        json.dump(
            report,
            stream,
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

    return 0


if __name__ == "__main__":
    raise SystemExit(main())