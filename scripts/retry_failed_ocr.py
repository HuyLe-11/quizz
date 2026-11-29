"""Offline maintenance: release exactly one terminal failed OCR job."""

from __future__ import annotations

import argparse
import re
import sqlite3
import time

from contextlib import closing
from pathlib import Path


DEFAULT = (
    Path(__file__).resolve().parents[1]
    / "backend/data/storage/ocr-journal/jobs.sqlite3"
)


def release_failed(path, scope, job_id, *, apply=False):
    if not re.fullmatch(r"[0-9a-f]{64}", scope):
        raise ValueError("Invalid scope")

    if not re.fullmatch(
        r"[A-Za-z0-9_-]{1,128}",
        job_id,
    ):
        raise ValueError("Invalid job ID")

    mode = "rw" if apply else "ro"

    uri = (
        Path(path).resolve().as_uri()
        + f"?mode={mode}"
    )

    with closing(
        sqlite3.connect(
            uri,
            uri=True,
            timeout=10,
        )
    ) as conn:

        conn.row_factory = sqlite3.Row

        conn.execute(
            "PRAGMA foreign_keys=ON"
        )

        with conn:
            conn.execute(
                "BEGIN IMMEDIATE" if apply else "BEGIN"
            )

            rows = conn.execute(
                """
                SELECT *
                FROM ocr_jobs
                WHERE scope = ?
                  AND job_id = ?
                """,
                (scope, job_id),
            ).fetchall()

            if (
                len(rows) != 1
                or rows[0]["state"] != "failed"
            ):
                raise ValueError(
                    "Expected exactly one terminal failed job"
                )

            row = rows[0]
            key = row["batch_key"]

            for table in (
                "ocr_results",
                "ocr_submission_issues",
            ):
                exists = conn.execute(
                    """
                    SELECT 1 FROM sqlite_master
                    WHERE type = ?
                      AND name = ?
                    """,
                    ("table", table),
                ).fetchone()

                if exists and conn.execute(
                    f"""
                    SELECT 1 FROM {table}
                    WHERE scope = ?
                      AND batch_key = ?
                    """,
                    (scope, key),
                ).fetchone():
                    raise ValueError(
                        "Result or submission issue exists; "
                        "refusing release"
                    )

            if not apply:
                return "eligible (no changes)"

            conn.execute("""
                CREATE TABLE IF NOT EXISTS
                ocr_failed_retry_history (
                    scope TEXT NOT NULL,
                    batch_key TEXT NOT NULL,
                    claim_id TEXT NOT NULL,
                    job_id TEXT NOT NULL,
                    failed_at REAL NOT NULL,
                    released_at REAL NOT NULL,
                    PRIMARY KEY (
                        scope,
                        batch_key,
                        claim_id
                    )
                )
            """)

            conn.execute(
                """
                INSERT INTO ocr_failed_retry_history
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    scope,
                    key,
                    row["claim_id"],
                    job_id,
                    row["updated_at"],
                    time.time(),
                ),
            )

            cursor = conn.execute(
                """
                DELETE FROM ocr_jobs
                WHERE scope = ?
                  AND batch_key = ?
                  AND claim_id = ?
                  AND job_id = ?
                  AND state = ?
                """,
                (
                    scope,
                    key,
                    row["claim_id"],
                    job_id,
                    "failed",
                ),
            )

            if cursor.rowcount != 1:
                raise RuntimeError(
                    "Job state changed"
                )

            return (
                "released; next upload "
                "can create a new claim"
            )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument("scope")
    parser.add_argument("job_id")

    parser.add_argument(
        "--journal",
        type=Path,
        default=DEFAULT,
    )

    parser.add_argument(
        "--apply",
        action="store_true",
    )

    args = parser.parse_args()

    print(
        release_failed(
            args.journal,
            args.scope,
            args.job_id,
            apply=args.apply,
        )
    )


if __name__ == "__main__":
    main()
