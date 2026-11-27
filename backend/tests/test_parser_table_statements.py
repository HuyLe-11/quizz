import copy
import hashlib
import json
import unittest

from backend.engine.parser_table_statements import (
    build_table_statement_report,
)

from backend.parser_table_statement_benchmark import (
    analyse_report,
)


def table(
    labels="abcd",
    header=("Phát biểu", "Đúng", "Sai"),
    body=None,
):

    def row(cells):

        return (
            "<tr>"

            + "".join(
                f"<td>{c}</td>"
                for c in cells
            )

            + "</tr>"
        )

    rows = (
        body

        if body is not None

        else [
            (
                f"{label}) Value {label}.",
                "",
                "",
            )

            for label in labels
        ]
    )

    return (
        "<table>"

        + row(header)

        + "".join(
            row(r)
            for r in rows
        )

        + "</table>"
    )


def fixture(
    html,
    pages=None,
    status="deferred_table",
    expected="abcd",
):

    questions = [{
        "composite_id": "exam_S02_Q01",

        "question_index": 1,

        "page_number": 1,

        "question_content": [{
            "type": "text",

            "value": "Stem.\n" + html,
        }],
    }]

    text = {
        "decisions": [{
            "composite_id": "exam_S02_Q01",

            "status": status,

            "expected_labels": list(expected),
        }],

        "bounded_statements": 0,
    }

    return (
        questions,

        ["Stem.\n" + html]
        if pages is None else pages,

        text,
    )


def result(html, **kwargs):

    return build_table_statement_report(
        *fixture(html, **kwargs)
    )


class TableStatementTests(unittest.TestCase):

    def test_complete(self):

        r = result(table())

        self.assertEqual(
            r["statuses"],
            {"bounded": 1},
        )

        statements = r[
            "decisions"
        ][0][
            "tables"
        ][0][
            "statements"
        ]

        self.assertEqual(
            [
                s["label"]
                for s in statements
            ],

            list("abcd"),
        )

        self.assertTrue(
            all(
                s["correct_answer"] is None

                for s in statements
            )
        )

        self.assertEqual(
            [
                s["order_index"]
                for s in statements
            ],

            list(range(4)),
        )

    def test_data_and_statement(self):

        data = table(
            header=("Test", "1", "2"),

            body=[
                ("Volume", "10", "20"),
            ],
        )

        r = result(
            data + "\n" + table()
        )

        self.assertEqual(
            r["preserved_non_statement_tables"],
            1,
        )

        self.assertEqual(
            r["bounded_statements"],
            4,
        )

        self.assertEqual(
            r["decisions"][0][
                "tables"
            ][0]["source_html"],

            data,
        )

    def test_english_reversed_columns(self):

        self.assertEqual(
            result(
                table(
                    header=(
                        "Statements",
                        "False",
                        "True",
                    )
                )
            )["bounded_statements"],

            4,
        )

    def test_two_statements(self):

        self.assertEqual(
            result(
                table("ab"),
                expected="ab",
            )["bounded_statements"],

            2,
        )

    def test_missing_duplicate_and_unexpected_labels(self):

        for labels in (
            "acd",
            "abbc",
            "abcde",
        ):

            with self.subTest(labels=labels):

                self.assertEqual(
                    result(
                        table(labels)
                    )["bounded_statements"],

                    0,
                )

    def test_no_expected_labels(self):

        self.assertEqual(
            result(
                table(),
                expected="",
            )["bounded_statements"],

            0,
        )

    def test_marked_cells(self):

        self.assertEqual(
            result(
                table(
                    "ab",

                    body=[
                        ("a) Yes", "X", ""),
                        ("b) No", "", ""),
                    ],
                ),

                expected="ab",

            )["bounded_statements"],

            0,
        )

    def test_ambiguous_header(self):

        r = result(
            table(
                header=(
                    "Data",
                    "True",
                    "False",
                )
            )
        )

        self.assertEqual(
            r["bounded_statements"],
            0,
        )

        self.assertEqual(
            r["decisions"][0][
                "tables"
            ][0]["issues"],

            ["ambiguous_header"],
        )

    def test_malformed_nested_merged_and_markup(self):

        for html in (
            table().replace(
                "</td>",
                "",
                1,
            ),

            table().replace(
                "Value a.",
                "<table></table>",
            ),

            table().replace(
                "<td>",
                '<td colspan="2">',
                1,
            ),

            table().replace(
                "Value a.",
                "<b>Value a.</b>",
            ),
        ):

            with self.subTest(html=html):

                self.assertEqual(
                    result(html)[
                        "bounded_statements"
                    ],

                    0,
                )

    def test_source_mismatch_and_duplicate(self):

        for pages in (
            ["Other"],

            [
                table()
                + "\n"
                + table()
            ],
        ):

            self.assertEqual(
                result(
                    table(),
                    pages=pages,
                )["bounded_statements"],

                0,
            )

    def test_competing_tables(self):

        self.assertEqual(
            result(
                table()

                + "\n"

                + table().replace(
                    "Value",
                    "Other",
                )
            )["bounded_statements"],

            0,
        )

    def test_provenance_formula_entities(self):

        html = table().replace(
            "Value a.",

            r"$ x^2 $ &amp; y",
        )

        r = result(html)

        t = r["decisions"][0][
            "tables"
        ][0]

        p = "Stem.\n" + html

        s = t["source"]

        self.assertEqual(
            p[
                s["start_offset"]:
                s["end_offset"]
            ],

            html,
        )

        cell = t["statements"][0][
            "source_cell"
        ]

        self.assertEqual(
            html[
                cell["start_offset"]:
                cell["end_offset"]
            ],

            cell["source_html"],
        )

        self.assertEqual(
            t["statements"][0]["content"],

            r"$ x^2 $ &amp; y",
        )

    def test_skip_non_deferred_and_code(self):

        self.assertEqual(
            result(
                table(),
                status="partial",
            )["total_deferred_questions"],

            0,
        )

        self.assertEqual(
            result(
                "```html\n"
                + table()
                + "\n```"
            )["bounded_statements"],

            0,
        )

    def test_no_mutation(self):

        args = fixture(table())

        before = copy.deepcopy(args)

        r = build_table_statement_report(
            *args
        )

        self.assertEqual(
            args,
            before,
        )

        self.assertEqual(
            json.loads(json.dumps(r)),

            r,
        )

    def test_identity_mismatch(self):

        q, pages, text = fixture(table())

        text["decisions"][0][
            "composite_id"
        ] = "wrong"

        with self.assertRaises(ValueError):

            build_table_statement_report(
                q,
                pages,
                text,
            )

    def test_saved_report(self):

        q, pages, text = fixture(table())

        raw_hash = hashlib.sha256(
            json.dumps(
                pages,

                ensure_ascii=False,

                separators=(",", ":"),
            ).encode()
        ).hexdigest()

        metadata = {
            "filename": "exam.pdf",

            "source_sha256": "example",

            "raw_ocr_sha256": raw_hash,
        }

        report = dict(
            metadata,

            scope="saved_ocr_pdf_parser_only",

            pdf_pages=1,

            questions=q,

            normalized_page_texts=pages,

            raw_page_texts=pages,

            diagnostics={
                "question_type": {
                    "decisions": [{
                        "composite_id": (
                            "exam_S02_Q01"
                        ),

                        "question_type": (
                            "true_false"
                        ),
                    }],
                },
            },
        )

        old = dict(
            metadata,

            scope=(
                "saved_text_statement_analysis_only"
            ),

            question_count=1,

            text_statements=text,
        )

        before = copy.deepcopy((
            report,
            old,
        ))

        r = analyse_report(
            report,
            old,
        )

        self.assertEqual(
            r["combined_bounded_statements"],
            4,
        )

        self.assertEqual(
            r["text_statements"],
            text,
        )

        self.assertEqual(
            (report, old),
            before,
        )

        report["raw_page_texts"] = [
            "changed"
        ]

        with self.assertRaises(ValueError):

            analyse_report(
                report,
                old,
            )


if __name__ == "__main__":

    unittest.main()