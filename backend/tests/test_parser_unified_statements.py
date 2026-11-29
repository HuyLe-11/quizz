import copy
import hashlib
import json
import unittest

import pymupdf

from backend.engine.parser_unified_statements import (
    build_unified_statement_report,
)

from backend.engine.parser_table_statements import (
    build_table_statement_report,
)

from backend.engine.parser_statement_recovery import (
    build_recovery_report,
    read_native_lines,
)

from backend.parser_unified_statement_benchmark import (
    analyse_report,
    _compare_recovery,
)


STEM = (
    "Consider the following independent propositions."
)

BODIES = [
    "The sky appears blue during daytime.",

    "Water freezes at low temperatures.",

    "Plants require light for photosynthesis.",

    "The moon reflects sunlight from its surface.",
]


def fixture(partial=False, table=False):

    identity = "exam_S01_Q01"

    labels = list("abcd")

    q = {
        "composite_id": identity,

        "question_index": 1,

        "section_index": 1,

        "question_id": 1,

        "source_question_number": 1,

        "page_number": 1,

        "type": "fill_in",

        "question_content": [
            {
                "type": "text",
                "value": STEM,
            }
        ],
    }

    types = {
        "total_questions": 1,

        "question_types": {
            "true_false": 1,
        },

        "decisions": [
            {
                "composite_id": identity,

                "question_type": "true_false",

                "question_index": 1,

                "section_index": 1,

                "source_question_number": 1,

                "legacy_type": "fill_in",
            }
        ],
    }

    source = [
        "Question 1. " + STEM
    ] + [
        (
            label + ") "

            if label != "d" or not partial

            else ""
        ) + body

        for label, body in zip(
            labels,
            BODIES,
        )
    ]

    def span(a, b):

        return {
            "start": {
                "page": 1,
                "line": a,
            },

            "end": {
                "page": 1,
                "line": b,
            },

            "source_text": "\n".join(
                source[a - 1:b]
            ),
        }

    candidates = [
        {
            "label": label,

            "content": (
                None

                if partial and label == "c"

                else BODIES[i]
            ),

            "source": span(
                i + 2,

                5

                if partial and label == "c"

                else i + 2,
            ),

            "correct_answer": None,

            "boundary_status": (
                "unverified_boundary"

                if partial and label == "c"

                else "bounded_by_question_end"

                if label == "d"

                else "bounded_by_next_label"
            ),
        }

        for i, label in enumerate(
            labels[:3]
            if partial
            else labels
        )
    ]

    if table:

        html = (
            "<table>"
            "<tr>"
            "<td>Statement</td>"
            "<td>True</td>"
            "<td>False</td>"
            "</tr>"

            + "".join(
                f"<tr><td>{l}) {b}</td>"
                "<td></td><td></td></tr>"

                for l, b in zip(labels, BODIES)
            )

            + "</table>"
        )

        source = [
            source[0],
            html,
        ]

        q["question_content"][0]["value"] += (
            "\n" + html
        )

        candidates = []

    row = {
        "composite_id": identity,

        "expected_labels": labels,

        "observed_labels": [
            c["label"]
            for c in candidates
        ],

        "missing_labels": (
            ["d"]
            if partial
            else []
        ),

        "prefix": None,

        "candidates": candidates,

        "status": (
            "deferred_table"

            if table

            else "partial"

            if partial

            else "bounded"
        ),
    }

    text = {
        "decisions": [row],

        "total_true_false_questions": 1,

        "statuses": {
            row["status"]: 1,
        },

        "observed_labels": len(candidates),

        "bounded_statements": sum(
            c["content"] is not None
            for c in candidates
        ),

        "unverified_candidates": sum(
            c["content"] is None
            for c in candidates
        ),
    }

    pages = [
        "\n".join(source)
    ]

    with pymupdf.open() as doc:

        page = doc.new_page()

        for i, line in enumerate(
            ["Question 1. " + STEM]

            + [
                l + ") " + b

                for l, b in zip(
                    labels,
                    BODIES,
                )
            ]
        ):

            page.insert_text(
                (
                    50,
                    50 + 20 * i,
                ),
                line,
            )

        pdf = doc.tobytes()

    native = read_native_lines(pdf)

    tables = build_table_statement_report(
        [q],

        pages,

        text,
    )

    recovery = build_recovery_report(
        [q],

        pages,

        text,

        native,
    )

    return (
        (
            [q],
            types,
            text,
            tables,
            recovery,
        ),

        pages,

        pdf,
    )


class UnifiedStatementTests(unittest.TestCase):

    def test_bounded_text(self):

        args, _, _ = fixture()

        r = build_unified_statement_report(
            *args
        )

        self.assertEqual(
            r["statuses"],
            {"complete": 1},
        )

        self.assertEqual(
            r["total_statements"],
            4,
        )

        self.assertEqual(
            r["decisions"][0][
                "statements"
            ][0][
                "provenance"
            ]["method"],

            "observed_text",
        )

    def test_recovery_deduplicates(self):

        args, _, _ = fixture(
            partial=True
        )

        r = build_unified_statement_report(
            *args
        )

        self.assertEqual(
            r["total_statements"],
            4,
        )

        self.assertEqual(
            r["recovered_labels"],
            1,
        )

        s = r["decisions"][0]["statements"]

        self.assertEqual(
            [
                x["content"][0]["value"]
                for x in s
            ],

            BODIES,
        )

        self.assertEqual(
            len({
                x["statement_id"]
                for x in s
            }),

            4,
        )

        self.assertTrue(
            all(
                x["correct_answer"] is None
                for x in s
            )
        )

    def test_table(self):

        args, _, _ = fixture(
            table=True
        )

        r = build_unified_statement_report(
            *args
        )

        self.assertEqual(
            r["total_statements"],
            4,
        )

        self.assertEqual(
            r["decisions"][0][
                "statements"
            ][0][
                "provenance"
            ]["method"],

            "observed_table",
        )

    def test_unresolved_recovery(self):

        args, pages, _ = fixture(
            partial=True
        )

        q, types, text, table, _ = args

        r = build_unified_statement_report(
            q,

            types,

            text,

            table,

            build_recovery_report(
                q,
                pages,
                text,
                [],
            ),
        )

        self.assertEqual(
            r["statuses"],
            {"partial": 1},
        )

        self.assertEqual(
            r["total_statements"],
            2,
        )

        self.assertEqual(
            r["decisions"][0]["missing_labels"],

            ["c", "d"],
        )

        self.assertTrue(
            r["decisions"][0][
                "requires_statement_review"
            ]
        )

    def test_non_true_false(self):

        args, _, _ = fixture()

        q, types, text, table, recovery = args

        types["decisions"][0]["question_type"] = (
            "single_choice"
        )

        text["decisions"] = []

        self.assertEqual(
            build_unified_statement_report(
                *args
            )["total_statements"],

            0,
        )

    def test_conflicting_recovery(self):

        args, _, _ = fixture(
            partial=True
        )

        item = args[4][
            "decisions"
        ][0][
            "statements"
        ][0]

        item["content"] += " changed"

        item["source"]["source_text"] += (
            " changed"
        )

        with self.assertRaises(ValueError):

            build_unified_statement_report(
                *args
            )

    def test_duplicate_recovery_label(self):

        args, _, _ = fixture(
            partial=True
        )

        args[4]["decisions"][0][
            "statements"
        ][1]["label"] = "a"

        with self.assertRaises(ValueError):

            build_unified_statement_report(
                *args
            )

    def test_known_answer_rejected(self):

        args, _, _ = fixture()

        args[2]["decisions"][0][
            "candidates"
        ][0]["correct_answer"] = False

        with self.assertRaises(ValueError):

            build_unified_statement_report(
                *args
            )

    def test_missing_semantic_identity(self):

        args, _, _ = fixture()

        args[1]["decisions"] = []

        with self.assertRaises(ValueError):

            build_unified_statement_report(
                *args
            )

    def test_wrong_table_cell_offset(self):

        args, _, _ = fixture(
            table=True
        )

        args[3]["decisions"][0][
            "tables"
        ][0][
            "statements"
        ][0][
            "source_cell"
        ]["start_offset"] += 1

        with self.assertRaises(ValueError):

            build_unified_statement_report(
                *args
            )

    def test_no_mutation(self):

        args, _, _ = fixture(
            partial=True
        )

        before = copy.deepcopy(args)

        r = build_unified_statement_report(
            *args
        )

        self.assertEqual(
            args,
            before,
        )

        self.assertEqual(
            r,

            json.loads(
                json.dumps(r)
            ),
        )

        r["decisions"][0][
            "statements"
        ][0][
            "provenance"
        ][
            "source"
        ][
            "start"
        ]["page"] = 999

        self.assertEqual(
            args,
            before,
        )

    def test_bbox_tolerance(self):

        args, _, _ = fixture(
            partial=True
        )

        current = args[4]

        saved = copy.deepcopy(current)

        saved["decisions"][0][
            "statements"
        ][0][
            "native_evidence"
        ]["bbox"][1] += 2.5

        self.assertEqual(
            _compare_recovery(
                saved,
                current,
            ),

            2.5,
        )

        saved["decisions"][0][
            "statements"
        ][0][
            "native_evidence"
        ]["bbox"][1] += 1

        with self.assertRaises(ValueError):

            _compare_recovery(
                saved,
                current,
            )

    def test_full_saved_regression(self):

        args, pages, pdf = fixture(
            partial=True
        )

        q, types, text, table, recovery = args

        meta = {
            "filename": "exam.pdf",

            "source_sha256": hashlib.sha256(
                pdf
            ).hexdigest(),

            "raw_ocr_sha256": hashlib.sha256(
                json.dumps(
                    pages,

                    ensure_ascii=False,

                    separators=(",", ":"),
                ).encode()
            ).hexdigest(),
        }

        previous = dict(
            meta,

            scope="saved_ocr_pdf_parser_only",

            questions=q,

            raw_page_texts=pages,

            normalized_page_texts=pages,

            pdf_pages=1,

            summary={},

            diagnostics={},

            network_attempts=[],
        )

        baseline = dict(
            previous,

            diagnostics={
                "question_type": types,
            },
        )

        combined = dict(
            meta,

            scope="saved_combined_statement_analysis_only",

            question_count=1,

            text_statements=text,

            table_statements=table,

            combined_bounded_statements=2,
        )

        recovered = dict(
            combined,

            scope="saved_statement_boundary_recovery_only",

            boundary_recovery=recovery,

            previous_bounded_statements=2,

            combined_bounded_statements=4,
        )

        r = analyse_report(
            pdf,

            previous,

            baseline,

            combined,

            recovered,
        )

        self.assertEqual(
            r["unified_statements"]["total_statements"],

            4,
        )

        self.assertEqual(
            r["regression"]["text_source_spans_verified"],

            3,
        )

        with self.assertRaises(ValueError):

            analyse_report(
                pdf + b"changed",

                previous,

                baseline,

                combined,

                recovered,
            )

        bad = copy.deepcopy(recovered)

        bad["text_statements"]["candidates"] = []

        with self.assertRaises(ValueError):

            analyse_report(
                pdf,

                previous,

                baseline,

                combined,

                bad,
            )


if __name__ == "__main__":

    unittest.main()