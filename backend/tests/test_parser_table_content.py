import copy
import hashlib
import json
import unittest

from backend.engine.parser_table_content import (
    analyse_table,
    build_table_content_report,
)

from backend.parser_content_block_benchmark import (
    analyse_report as content_report,
)

from backend.parser_formula_content_benchmark import (
    analyse_report as formula_report,
)

from backend.parser_table_content_benchmark import (
    analyse_report,
)


def block(source, issues=()):
    return {
        "block_id": "q:question_content:1:B001",

        "type": "table",

        "source_text": source,

        "issues": list(issues),
    }


def wrap(rows):
    return "<table>" + rows + "</table>"


def fixture():
    source = wrap(
        "<tr>"
        "<td>Statement</td>"
        "<td>True</td>"
        "<td>False</td>"
        "</tr>"
        "<tr>"
        "<td>a) A $x$</td>"
        "<td></td>"
        "<td></td>"
        "</tr>"
    )

    raw = [source]

    meta = {
        "filename": "exam.pdf",

        "source_sha256": "example",

        "raw_ocr_sha256": hashlib.sha256(
            json.dumps(
                raw,

                ensure_ascii=False,

                separators=(",", ":"),
            ).encode()
        ).hexdigest(),
    }

    baseline = dict(
        meta,

        scope="saved_ocr_pdf_parser_only",

        raw_page_texts=raw,

        normalized_page_texts=raw,

        questions=[{
            "composite_id": "q",

            "question_content": [{
                "type": "text",

                "value": source,
            }],
        }],

        diagnostics={
            "question_type": {
                "decisions": [{
                    "composite_id": "q",

                    "question_type": "true_false",
                }],
            },
        },
    )

    lo = source.index("a) A $x$")

    unified = dict(
        meta,

        scope="saved_unified_statement_regression_only",

        unified_statements={
            "total_questions": 1,

            "total_true_false_questions": 1,

            "total_statements": 1,

            "decisions": [{
                "composite_id": "q",

                "preserved_non_statement_tables": [],

                "statements": [{
                    "statement_id": "q_ST_a",

                    "label": "a",

                    "correct_answer": None,

                    "content": [{
                        "type": "text",

                        "value": "A $x$",
                    }],

                    "provenance": {
                        "method": "observed_table",

                        "table_source": {
                            "page": 1,

                            "start_offset": 0,

                            "end_offset": len(source),
                        },

                        "source_cell": {
                            "start_offset": lo,

                            "end_offset": lo + 8,

                            "source_html": "a) A $x$",
                        },
                    },
                }],
            }],
        },
    )

    content = content_report(
        baseline,
        unified,
    )

    formula = formula_report(
        baseline,
        unified,
        content,
    )

    return baseline, unified, content, formula


class TableContentTests(unittest.TestCase):
    def test_simple(self):
        source = wrap(
            "<tr><th>A</th><td>B</td></tr>"
            "<tr><td>C</td><td>D</td></tr>"
        )

        t = analyse_table(
            block(source)
        )

        self.assertEqual(
            (
                t["status"],
                t["row_count"],
                t["column_count"],
            ),

            ("complete", 2, 2),
        )

        self.assertEqual(
            t["cells"][0]["tag"],
            "th",
        )

        self.assertEqual(
            t["source_text"],
            source,
        )

    def test_offsets_unicode_and_entities(self):
        source = (
            "<TABLE>\r\n"
            "<tr><td title='a>b'>"
            " Tiếng Việt &amp; 😀\n"
            "</td></tr></TABLE>"
        )

        t = analyse_table(
            block(source)
        )

        c = t["cells"][0]

        self.assertEqual(
            c["source_html"],

            " Tiếng Việt &amp; 😀\n",
        )

        self.assertEqual(
            source[
                c["start_offset"]:c["end_offset"]
            ],

            c["source_html"],
        )

        self.assertEqual(
            "".join(
                b["source_text"]

                for b in c["blocks"]
            ),

            c["source_html"],
        )

    def test_empty_cells(self):
        t = analyse_table(
            block(
                wrap(
                    "<tr>"
                    "<td></td>"
                    "<td> \n </td>"
                    "</tr>"
                )
            )
        )

        self.assertEqual(
            [
                c["is_empty"]
                for c in t["cells"]
            ],

            [True, True],
        )

        self.assertEqual(
            t["cells"][0]["blocks"],

            [],
        )

        self.assertEqual(
            t["cells"][1]["blocks"][0][
                "source_text"
            ],

            " \n ",
        )

    def test_merged_cells(self):
        t = analyse_table(
            block(
                wrap(
                    '<tr><td colspan="2">A</td>'
                    '<td>B</td></tr>'

                    '<tr><td rowspan="2">C</td>'
                    '<td>D</td><td>E</td></tr>'

                    '<tr><td>F</td><td>G</td></tr>'
                )
            )
        )

        self.assertEqual(
            t["status"],
            "complete",
        )

        self.assertEqual(
            len(t["cells"]),
            7,
        )

        g = t["grid"]

        self.assertEqual(
            g[0][0],
            g[0][1],
        )

        self.assertEqual(
            g[1][0],
            g[2][0],
        )

        self.assertEqual(
            len({
                x
                for row in g
                for x in row
            }),

            7,
        )

    def test_overlap(self):
        t = analyse_table(
            block(
                wrap(
                    '<tr><td>A</td>'
                    '<td rowspan="2">B</td></tr>'

                    '<tr><td colspan="2">C</td></tr>'
                )
            )
        )

        self.assertEqual(
            t["issues"],

            ["overlapping_cells"],
        )

        self.assertEqual(
            t["cells"],

            [],
        )

    def test_invalid_span(self):
        for attr in [
            'rowspan="0"',

            'colspan="999"',

            'colspan="x"',

            'colspan="2" colspan="3"',
        ]:
            t = analyse_table(
                block(
                    wrap(
                        f"<tr><td {attr}>A</td></tr>"
                    )
                )
            )

            self.assertEqual(
                t["issues"],

                ["unsupported_cell_span"],
            )

    def test_out_of_bounds(self):
        t = analyse_table(
            block(
                wrap(
                    '<tr><td rowspan="2">A</td></tr>'
                )
            )
        )

        self.assertEqual(
            t["issues"],

            ["cell_span_out_of_bounds"],
        )

    def test_group_boundaries(self):
        t = analyse_table(
            block(
                wrap(
                    "<thead>"
                    "<tr><th>A</th></tr>"
                    "</thead>"

                    "<tbody>"
                    "<tr><td>B</td></tr>"
                    "</tbody>"
                )
            )
        )

        self.assertEqual(
            t["status"],

            "complete",
        )

        t = analyse_table(
            block(
                wrap(
                    '<thead>'
                    '<tr><th rowspan="2">A</th></tr>'
                    '</thead>'

                    '<tbody>'
                    '<tr><td>B</td></tr>'
                    '</tbody>'
                )
            )
        )

        self.assertEqual(
            t["issues"],

            ["rowspan_crosses_row_group"],
        )

    def test_ragged(self):
        t = analyse_table(
            block(
                wrap(
                    "<tr><td>A</td><td>B</td></tr>"
                    "<tr><td>C</td></tr>"
                )
            )
        )

        self.assertEqual(
            t["status"],

            "partial",
        )

        self.assertIsNone(
            t["grid"][1][1]
        )

        self.assertEqual(
            len(t["cells"]),

            3,
        )

    def test_malformed_and_nested(self):
        for s in [
            "<table><tr><td>A</tr></table>",

            "<table><tr><td>A</td></tr>",

            wrap(
                "<tr><td><table></table></td></tr>"
            ),

            wrap(
                "<tr><td/></tr>"
            ),
        ]:
            t = analyse_table(
                block(s)
            )

            self.assertEqual(
                t["status"],

                "unresolved",
            )

            self.assertEqual(
                t["source_text"],

                s,
            )

    def test_markdown_and_tokenizer_issue(self):
        self.assertEqual(
            analyse_table(
                block("| A | B |")
            )["issues"],

            ["unsupported_table_format"],
        )

        self.assertEqual(
            analyse_table(
                block(
                    "<table>",

                    ["unclosed_html_table"],
                )
            )["issues"],

            ["unresolved_tokenizer_table"],
        )

    def test_cell_content(self):
        s = wrap(
            "<tr><td>"
            "A $x$ "
            "<img src='a.png'/> "
            "<b>B</b> "
            "`$y$`"
            "</td></tr>"
        )

        r = build_table_content_report(
            [{
                "owner_id": "q:question_content:1",

                "scope": "question_content",

                "blocks": [block(s)],
            }],

            {"decisions": []},

            [s],
        )

        self.assertEqual(
            r["cell_formula_report"][
                "total_candidates"
            ],

            1,
        )

        self.assertIn(
            "image",

            [
                b["type"]

                for b in r["tables"][0][
                    "cells"
                ][0]["blocks"]
            ],
        )

    def test_statement_link_and_replay(self):
        args = fixture()

        before = copy.deepcopy(args)

        t = analyse_report(
            *args
        )["table_report"]

        self.assertEqual(
            t["roles"],

            {"statement_table": 1},
        )

        self.assertEqual(
            t["linked_statements"],

            1,
        )

        self.assertEqual(
            t["empty_cells"],

            2,
        )

        self.assertEqual(
            t["cell_formula_report"][
                "total_candidates"
            ],

            1,
        )

        self.assertEqual(
            args,

            before,
        )

        self.assertEqual(
            json.loads(json.dumps(t)),

            t,
        )

    def test_source_cell_conflict(self):
        baseline, unified, content, _ = fixture()

        u = unified["unified_statements"]

        u["decisions"][0][
            "statements"
        ][0][
            "provenance"
        ][
            "source_cell"
        ]["start_offset"] += 1

        with self.assertRaises(ValueError):
            build_table_content_report(
                content["fields"],

                u,

                baseline["normalized_page_texts"],
            )

    def test_wrong_question_owner(self):
        baseline, unified, content, _ = fixture()

        u = unified["unified_statements"]

        u["decisions"][0]["composite_id"] = (
            "other"
        )

        with self.assertRaises(ValueError):
            build_table_content_report(
                content["fields"],

                u,

                baseline["normalized_page_texts"],
            )

    def test_preserved_table(self):
        s = wrap(
            "<tr><td>A</td></tr>"
        )

        u = {
            "decisions": [{
                "composite_id": "q",

                "statements": [],

                "preserved_non_statement_tables": [{
                    "source_html": s,

                    "source": {
                        "page": 1,

                        "start_offset": 0,

                        "end_offset": len(s),
                    },
                }],
            }],
        }

        r = build_table_content_report(
            [{
                "owner_id": "q:question_content:1",

                "scope": "question_content",

                "blocks": [block(s)],
            }],

            u,

            [s],
        )

        self.assertEqual(
            r["roles"],

            {"non_statement_table": 1},
        )

    def test_formula_regression(self):
        args = fixture()

        args[3]["formula_report"][
            "total_candidates"
        ] += 1

        with self.assertRaisesRegex(
            ValueError,

            "21.6B replay mismatch",
        ):
            analyse_report(*args)


if __name__ == "__main__":
    unittest.main()