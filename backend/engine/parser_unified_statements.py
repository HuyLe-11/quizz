"""Resolve statement evidence into one read-only, document-local model."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import re

LABELS = "abcdefgh"

MARKER = re.compile(
    r"^[ \t]*([a-h])\)[ \t]*(\S[\s\S]*)$"
)


def _require(condition, message):

    if not condition:
        raise ValueError(message)


def _index(rows):

    result = {}

    for row in rows:

        identity = row["composite_id"]

        _require(
            isinstance(identity, str)
            and identity
            and identity not in result,
            "Invalid or duplicate question identity",
        )

        result[identity] = row

    return result


def _statement(identity, item, method, provenance):

    label = item["label"]
    content = item["content"]

    _require(
        isinstance(label, str)
        and len(label) == 1
        and label in LABELS,
        "Invalid statement label",
    )

    _require(
        isinstance(content, str)
        and bool(content.strip()),
        "Empty statement",
    )

    _require(
        item["correct_answer"] is None,
        "Unexpected known answer",
    )

    return {
        "statement_id": f"{identity}_ST_{label}",

        "label": label,

        "order_index": LABELS.index(label),

        "content": [
            {
                "type": "text",
                "value": content,
            }
        ],

        "correct_answer": None,

        "provenance": {
            "method": method,
            **deepcopy(provenance),
        },
    }


def _check_labels(items, expected):

    labels = [
        s["label"]
        for s in items
    ]

    _require(
        labels == sorted(set(labels)),
        "Duplicate or unordered statement labels",
    )

    _require(
        not expected
        or set(labels) <= set(expected),
        "Unexpected statement label",
    )

    return labels


def _text_statements(identity, row):

    result = []

    for c in row["candidates"]:

        _require(
            c["correct_answer"] is None,
            "Unexpected known candidate answer",
        )

        if c["content"] is None:

            _require(
                c["boundary_status"]
                == "unverified_boundary",
                "Invalid candidate status",
            )

            continue

        _require(
            c["boundary_status"] in {
                "bounded_by_next_label",
                "bounded_by_question_end",
            },
            "Unbounded candidate has content",
        )

        m = MARKER.fullmatch(
            c["source"]["source_text"]
        )

        _require(
            m
            and m[1] == c["label"]
            and m[2] == c["content"],
            "Text content mismatch",
        )

        result.append(
            _statement(
                identity,
                c,
                "observed_text",
                {
                    "label_recovered": False,

                    "source": c["source"],

                    "boundary_status": c[
                        "boundary_status"
                    ],
                },
            )
        )

    return result


def _resolve_recovery(
    identity,
    row,
    recovery,
    observed,
    expected,
):

    previous = {
        s["label"]: s
        for s in observed
    }

    _require(
        recovery["previous_bounded"] == len(previous),
        "Recovery baseline count mismatch",
    )

    if recovery["status"] == "unresolved":

        _require(
            not recovery["statements"]
            and recovery["added_bounded"] == 0,
            "Unresolved recovery contains statements",
        )

        return observed, False

    _require(
        recovery["status"] == "recovered",
        "Unknown recovery status",
    )

    items = recovery["statements"]

    _require(
        bool(expected)
        and [
            s["label"]
            for s in items
        ] == expected,
        "Incomplete recovery",
    )

    _require(
        recovery["added_bounded"]
        == len(items) - len(previous),
        "Recovery added count mismatch",
    )

    result = []

    for s in items:

        label = s["label"]

        recovered = (
            label not in row["observed_labels"]
        )

        _require(
            s["label_recovered"] is recovered,
            "Recovered label flag mismatch",
        )

        _require(
            s["order_index"] == LABELS.index(label),
            "Recovery order mismatch",
        )

        raw = s["source"]["source_text"]

        marker = MARKER.fullmatch(raw)

        _require(
            (
                recovered
                and not marker
                and raw.strip() == s["content"]
            )
            or (
                not recovered
                and marker
                and marker[1] == label
                and marker[2] == s["content"]
            ),
            "Recovery content mismatch",
        )

        if label in previous:

            old = previous[label]

            _require(
                old["content"][0]["value"]
                == s["content"]
                and old["provenance"]["source"]
                == s["source"],
                "Recovery conflicts with bounded text",
            )

        _require(
            s["native_evidence"]["page"]
            == s["source"]["start"]["page"]
            and 0.85 <= s["alignment_score"] <= 1,
            "Invalid native evidence",
        )

        result.append(
            _statement(
                identity,
                s,
                "native_boundary_recovery",
                {
                    "label_recovered": recovered,

                    "source": s["source"],

                    "native_evidence": s[
                        "native_evidence"
                    ],

                    "alignment_score": s[
                        "alignment_score"
                    ],
                },
            )
        )

    return result, True


def _resolve_table(identity, row, expected):

    preserved = [
        deepcopy(t)
        for t in row["tables"]
        if t["role"] == "non_statement_table"
    ]

    candidates = [
        t
        for t in row["tables"]
        if t["role"] != "non_statement_table"
    ]

    if row["status"] != "bounded":

        _require(
            not any(
                t["statements"]
                for t in row["tables"]
            ),
            "Unresolved table has statements",
        )

        return [], preserved, False

    _require(
        len(candidates) == 1
        and candidates[0]["role"] == "statement_table"
        and not candidates[0]["issues"],
        "Competing or invalid statement tables",
    )

    t = candidates[0]

    _require(
        not any(
            x["statements"]
            for x in preserved
        ),
        "Data table has statements",
    )

    _require(
        bool(expected)
        and [
            s["label"]
            for s in t["statements"]
        ] == expected,
        "Incomplete statement table",
    )

    result = []

    for s in t["statements"]:

        cell = s["source_cell"]

        lo = cell["start_offset"]
        hi = cell["end_offset"]

        raw = cell["source_html"]

        marker = MARKER.fullmatch(
            raw.lstrip()
        )

        _require(
            0 <= lo < hi <= len(t["source_html"])
            and t["source_html"][lo:hi] == raw
            and marker
            and marker[1] == s["label"]
            and marker[2].rstrip() == s["content"],
            "Table cell mismatch",
        )

        _require(
            s["order_index"] == LABELS.index(s["label"]),
            "Table order mismatch",
        )

        result.append(
            _statement(
                identity,
                s,
                "observed_table",
                {
                    "label_recovered": False,

                    "table_source": t["source"],

                    "source_cell": cell,
                },
            )
        )

    return result, preserved, True


def build_unified_statement_report(
    questions,
    type_report,
    text_report,
    table_report,
    recovery_report,
):
    """Input evidence must first be verified against the original OCR/PDF."""

    qmap = _index(questions)

    types = _index(
        type_report["decisions"]
    )

    _require(
        list(types) == list(qmap),
        "Semantic decision identity/order mismatch",
    )

    tf_ids = [
        key

        for key, d in types.items()

        if d["question_type"] == "true_false"
    ]

    text = _index(
        text_report["decisions"]
    )

    table = _index(
        table_report["decisions"]
    )

    recovery = _index(
        recovery_report["decisions"]
    )

    _require(
        list(text) == tf_ids,
        "Text decision identity/order mismatch",
    )

    _require(
        list(table) == [
            k

            for k in tf_ids

            if text[k]["status"] == "deferred_table"
        ],
        "Table decision scope mismatch",
    )

    _require(
        list(recovery) == [
            k

            for k in tf_ids

            if text[k]["status"] == "partial"
        ],
        "Recovery decision scope mismatch",
    )

    rows = []

    for key in tf_ids:

        row = text[key]

        expected = row["expected_labels"]

        _require(
            expected == list(LABELS[:len(expected)]),
            "Invalid expected labels",
        )

        if row["candidates"]:

            _require(
                [
                    c["label"]
                    for c in row["candidates"]
                ] == row["observed_labels"],
                "Observed label sequence mismatch",
            )

        statements = _text_statements(
            key,
            row,
        )

        _check_labels(
            statements,
            expected,
        )

        complete = (
            row["status"] == "bounded"
        )

        preserved = []

        if key in recovery:

            statements, complete = _resolve_recovery(
                key,
                row,
                recovery[key],
                statements,
                expected,
            )

        elif key in table:

            _require(
                not statements
                and table[key]["expected_labels"] == expected,
                "Conflicting table and text evidence",
            )

            statements, preserved, complete = _resolve_table(
                key,
                table[key],
                expected,
            )

        elif row["status"] != "bounded":

            _require(
                not statements,
                "Unexpected statements for unresolved text",
            )

        labels = _check_labels(
            statements,
            expected,
        )

        if complete:

            _require(
                bool(expected)
                and labels == expected,
                "Incomplete bounded question",
            )

        status = (
            "complete"

            if complete

            else "partial"

            if statements

            else "unresolved"
        )

        rows.append({
            "composite_id": key,

            "question_index": qmap[key].get(
                "question_index"
            ),

            "question_type": "true_false",

            "statement_status": status,

            "expected_labels": list(expected),

            "missing_labels": [
                x

                for x in expected

                if x not in labels
            ],

            "requires_statement_review": not complete,

            "statements": statements,

            "preserved_non_statement_tables": preserved,

            "unresolved_text_evidence": (
                None
                if complete
                else deepcopy(row)
            ),

            "unresolved_table_evidence": (
                deepcopy(table[key])
                if not complete and key in table
                else None
            ),
        })

    all_statements = [
        s

        for r in rows

        for s in r["statements"]
    ]

    _require(
        len({
            s["statement_id"]
            for s in all_statements
        }) == len(all_statements),
        "Duplicate statement identity",
    )

    return {
        "schema_version": 1,

        "total_questions": len(questions),

        "total_true_false_questions": len(rows),

        "statuses": dict(
            Counter(
                r["statement_status"]
                for r in rows
            )
        ),

        "total_statements": len(all_statements),

        "recovered_labels": sum(
            s["provenance"]["label_recovered"]
            for s in all_statements
        ),

        "decisions": rows,
    }