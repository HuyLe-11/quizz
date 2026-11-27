import copy
import hashlib
import json
import random
import unittest

from backend.engine.parser_content_blocks import (
    tokenize_content,
    validate_blocks,
)

from backend.parser_content_block_benchmark import (
    analyse_report,
)


class ContentBlockTests(unittest.TestCase):

    def tokens(self, source):

        blocks = tokenize_content(
            source,
            "exam_Q01:stem:1",
        )

        self.assertEqual(
            "".join(
                b["source_text"]
                for b in blocks
            ),

            source,
        )

        validate_blocks(
            source,
            blocks,
        )

        self.assertEqual(
            blocks,

            tokenize_content(
                source,
                "exam_Q01:stem:1",
            ),
        )

        return blocks

    def kinds(self, source):

        return [
            b["type"]

            for b in self.tokens(source)
        ]

    def test_empty(self):

        self.assertEqual(
            self.tokens(""),
            [],
        )

    def test_unicode_and_whitespace(self):

        self.assertEqual(
            self.kinds(
                "  Tiếng Việt\r\nℓ π 😀\t "
            ),

            ["text"],
        )

    def test_inline_formula(self):

        self.assertEqual(
            self.kinds("A $x$ B $y$ C"),

            [
                "text",
                "formula",
                "text",
                "formula",
                "text",
            ],
        )

    def test_display_formula(self):

        self.assertEqual(
            self.kinds("$$ x\ny $$"),

            ["formula"],
        )

        self.assertEqual(
            self.kinds(r"\[x+y\]"),

            ["formula"],
        )

        self.assertEqual(
            self.kinds(r"\(x+y\)"),

            ["formula"],
        )

    def test_escaped_dollar(self):

        self.assertEqual(
            self.kinds(
                r"Price \$5; $x$"
            ),

            [
                "text",
                "formula",
            ],
        )

    def test_unclosed_formula(self):

        b = self.tokens(
            "A $x\nNext"
        )

        self.assertEqual(
            b[1]["issues"],

            ["unclosed_formula_delimiter"],
        )

        self.assertEqual(
            b[2]["source_text"],

            "\nNext",
        )

    def test_empty_formula(self):

        self.assertEqual(
            self.tokens("$ $")[0]["issues"],

            ["empty_formula"],
        )

    def test_html_table_atomic(self):

        self.assertEqual(
            self.kinds(
                "<table>"
                "<tr><td>$x$</td></tr>"
                "</table>"
            ),

            ["table"],
        )

    def test_nested_table_atomic(self):

        self.assertEqual(
            self.kinds(
                "<table><tr><td>"
                "<table></table>"
                "</td></tr></table>"
            ),

            ["table"],
        )

    def test_unclosed_table(self):

        self.assertEqual(
            self.tokens(
                "<table><td>$x$"
            )[0]["issues"],

            ["unclosed_html_table"],
        )

    def test_markdown_table_candidate(self):

        b = self.tokens(
            "| A | B |\n"
            "|---|---|\n"
            "| $x$ | 2 |"
        )

        self.assertEqual(
            len(b),
            1,
        )

        self.assertEqual(
            b[0]["issues"],

            ["markdown_table_candidate"],
        )

    def test_images(self):

        for s in (
            '<img src="a>b.png" />',

            '<div style="x">'
            '<img src="a.png" />'
            '</div>',

            '![](a.png)',
        ):

            with self.subTest(source=s):

                self.assertEqual(
                    self.kinds(s),

                    ["image"],
                )

    def test_markup(self):

        self.assertEqual(
            self.kinds(
                "H<sub>2</sub>O"
            ),

            [
                "text",
                "markup",
                "text",
                "markup",
                "text",
            ],
        )

    def test_fenced_code(self):

        self.assertEqual(
            self.kinds(
                "  ```py\n"
                "$x$ <img src='a'>\n"
                "```"
            ),

            ["code"],
        )

        self.assertEqual(
            self.kinds(
                "~~~\n`x`\n~~~"
            ),

            ["code"],
        )

    def test_inline_code(self):

        self.assertEqual(
            self.kinds(
                "A ``$x$ `y` `` B"
            ),

            [
                "text",
                "code",
                "text",
            ],
        )

    def test_unclosed_fence(self):

        self.assertEqual(
            self.tokens(
                "```py\n$x$"
            )[0]["issues"],

            ["unclosed_code_fence"],
        )

    def test_invalid_offsets(self):

        b = self.tokens("$x$")

        b[0]["start_offset"] = 1

        with self.assertRaises(ValueError):

            validate_blocks(
                "$x$",
                b,
            )

    def test_random_round_trip(self):

        rng = random.Random(216)

        parts = [
            "a",
            "$",
            "$$",
            "\\",
            "`",
            "\n",
            "<table>",
            "</table>",
            "![",
            "|",
            "😀",
            " ",
        ]

        for _ in range(500):

            self.tokens(
                "".join(
                    rng.choices(
                        parts,

                        k=rng.randrange(40),
                    )
                )
            )

    def test_saved_report(self):

        raw = ["Source"]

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

        q = {
            "composite_id": "exam_Q01",

            "question_content": [{
                "type": "latex",

                "value": "A $x$",
            }],

            "mcp_options": [],

            "section_instruction": (
                "Choose true or false."
            ),
        }

        baseline = dict(
            meta,

            scope="saved_ocr_pdf_parser_only",

            raw_page_texts=raw,

            questions=[q],

            diagnostics={
                "question_type": {
                    "decisions": [{
                        "composite_id": "exam_Q01",

                        "question_type": "true_false",
                    }],
                },
            },
        )

        unified = dict(
            meta,

            scope=(
                "saved_unified_statement_regression_only"
            ),

            unified_statements={
                "total_questions": 1,

                "total_true_false_questions": 1,

                "total_statements": 1,

                "decisions": [{
                    "composite_id": "exam_Q01",

                    "statements": [{
                        "statement_id": "exam_Q01_ST_a",

                        "label": "a",

                        "correct_answer": None,

                        "content": [{
                            "type": "text",

                            "value": "B $y$",
                        }],
                    }],
                }],
            },
        )

        before = copy.deepcopy(
            (baseline, unified)
        )

        r = analyse_report(
            baseline,
            unified,
        )

        self.assertEqual(
            r["total_fields"],
            3,
        )

        self.assertEqual(
            r["total_blocks"],
            5,
        )

        self.assertEqual(
            r["round_trip_verified_fields"],
            3,
        )

        self.assertEqual(
            (baseline, unified),

            before,
        )

        self.assertEqual(
            json.loads(json.dumps(r)),

            r,
        )

        baseline["raw_page_texts"] = [
            "Changed"
        ]

        with self.assertRaises(ValueError):

            analyse_report(
                baseline,
                unified,
            )


if __name__ == "__main__":

    unittest.main()