import copy
import json
import unittest

from backend.engine.parser_content_blocks import (
    tokenize_content,
)

from backend.engine.parser_rich_content import (
    analyse_unicode,
    analyse_markup,
    analyse_code,
    analyse_text_block,
    build_rich_content_report,
)

from backend.parser_rich_content_benchmark import (
    analyse_report,
)

from backend.parser_media_content_benchmark import (
    analyse_report as media_report,
)

from backend.parser_table_content_benchmark import (
    analyse_report as table_report,
)

from backend.tests.test_parser_table_content import (
    fixture,
)


def blocks(source, owner="q:1"):
    return tokenize_content(
        source,
        owner,
    )


def field(
    source,
    owner="q:1",
    scope="question_content",
):
    return {
        "owner_id": owner,

        "scope": scope,

        "blocks": blocks(
            source,
            owner,
        ),
    }


class RichContentTests(unittest.TestCase):

    def test_unicode_scripts(self):
        r = analyse_unicode(
            "H₂O m² NH₄⁺"
        )

        self.assertEqual(
            r["script_counts"],

            {
                "subscript": 2,
                "superscript": 2,
            },
        )

        self.assertTrue(
            r["nfc_equal"]
        )

        self.assertFalse(
            r["nfkc_equal"]
        )

    def test_combining_mark(self):
        r = analyse_unicode(
            "e\u0301"
        )

        self.assertFalse(
            r["nfc_equal"]
        )

        self.assertIn(
            "non_nfc_source",

            r["issues"],
        )

        self.assertEqual(
            r["features"][0]["offset"],
            1,
        )

    def test_replacement_and_control(self):
        r = analyse_unicode(
            "A\ufffd\x01B"
        )

        self.assertIn(
            "unicode_replacement_character",

            r["issues"],
        )

        self.assertIn(
            "unexpected_control_character",

            r["issues"],
        )

    def test_bidi_control(self):
        r = analyse_unicode(
            "abc\u202edef"
        )

        self.assertIn(
            "bidi_control_requires_review",

            r["issues"],
        )

    def test_normal_whitespace(self):
        r = analyse_unicode(
            "A\r\n\t B"
        )

        self.assertFalse(
            r["issues"]
        )

    def test_subscript_span(self):
        source = "V<sub>hc</sub>"

        r = analyse_markup(
            blocks(source)
        )

        span = r[
            "formatting_spans"
        ][0]

        self.assertEqual(
            span["format"],

            "subscript",
        )

        self.assertEqual(
            source[
                span["content_start_offset"]:
                span["content_end_offset"]
            ],

            "hc",
        )

    def test_nested_formatting(self):
        source = (
            "<b>Important "
            "<i>information</i>"
            "</b>"
        )

        r = analyse_markup(
            blocks(source)
        )

        self.assertEqual(
            [
                s["format"]

                for s in r[
                    "formatting_spans"
                ]
            ],

            ["bold", "italic"],
        )

        self.assertFalse(
            r["issues"]
        )

    def test_alignment(self):
        source = (
            '<div style="text-align: center;">'
            "A</div>"
        )

        r = analyse_markup(
            blocks(source)
        )

        self.assertEqual(
            r["formatting_spans"][0][
                "style_metadata"
            ],

            {"text_align": "center"},
        )

    def test_mismatched_tags(self):
        r = analyse_markup(
            blocks(
                "<b><i>X</b></i>"
            )
        )

        self.assertEqual(
            r["status"],

            "requires_review",
        )

        self.assertFalse(
            r["formatting_spans"]
        )

    def test_unclosed_and_unexpected_tags(self):
        for source, expected in (
            (
                "<b>X",
                "unclosed_markup_tag:b",
            ),

            (
                "X</b>",
                "unexpected_closing_tag:b",
            ),
        ):
            r = analyse_markup(
                blocks(source)
            )

            self.assertIn(
                expected,

                [
                    x["code"]
                    for x in r["issues"]
                ],
            )

    def test_line_break(self):
        r = analyse_markup(
            blocks(
                "A<br/>B"
            )
        )

        self.assertEqual(
            len(r["line_breaks"]),

            1,
        )

        self.assertFalse(
            r["issues"]
        )

    def test_markup_safety_signals(self):
        source = (
            '<b onclick="alert(1)">'
            "X</b>"
            "<script>X</script>"
        )

        r = analyse_markup(
            blocks(source)
        )

        codes = [
            item["code"]

            for item in r["issues"]
        ]

        self.assertIn(
            "event_handler_attribute",

            codes,
        )

        self.assertIn(
            "unsupported_markup_tag:script",

            codes,
        )

    def test_unverified_css(self):
        source = (
            '<div style="color:red;">'
            "A</div>"
        )

        r = analyse_markup(
            blocks(source)
        )

        self.assertIn(
            "unverified_style_property:color",

            [
                i["code"]

                for i in r["issues"]
            ],
        )

    def test_inline_code(self):
        source = "`x = 1`"

        r = analyse_code(source)

        self.assertEqual(
            r["kind"],

            "inline",
        )

        self.assertEqual(
            r["body"],

            "x = 1",
        )

    def test_python_fence(self):
        body = (
            "def square(x):\n"
            "    return x * x\n"
        )

        source = (
            "```python\n"
            + body
            + "```"
        )

        r = analyse_code(source)

        self.assertEqual(
            r["language_hint"],

            "python",
        )

        self.assertEqual(
            r["body"],

            body,
        )

        self.assertEqual(
            r["line_metadata"][
                "indentation"
            ],

            ["", "    "],
        )

    def test_other_code_languages(self):
        examples = {
            "java": (
                "int x = 1;\n"
            ),

            "cpp": (
                "int main() { return 0; }\n"
            ),

            "sql": (
                "SELECT * FROM quiz;\n"
            ),

            "text": (
                "FOR i = 1 TO n\n"
                "  PRINT i\n"
            ),
        }

        for language, body in examples.items():
            with self.subTest(
                language=language
            ):
                source = (
                    "~~~"
                    + language
                    + "\n"
                    + body
                    + "~~~"
                )

                r = analyse_code(
                    source
                )

                self.assertEqual(
                    r["language_hint"],

                    language,
                )

                self.assertEqual(
                    r["body"],

                    body,
                )

    def test_code_crlf_and_tabs(self):
        body = (
            "\tvalue = 1\r\n"
            "\tprint(value)\r\n"
        )

        source = (
            "```python\r\n"
            + body
            + "```"
        )

        r = analyse_code(source)

        self.assertEqual(
            r["body"],

            body,
        )

        self.assertTrue(
            r["line_metadata"][
                "contains_tabs"
            ]
        )

    def test_unclosed_code(self):
        source = "```python\nx = 1"

        r = analyse_code(source)

        self.assertIn(
            "unclosed_code_fence",

            r["issues"],
        )

        self.assertEqual(
            r["body"],

            "x = 1",
        )

    def test_undelimited_math_candidate(self):
        source = (
            r"NH_{3} \xrightarrow{x} B"
        )

        row = analyse_text_block(
            blocks(source)[0]
        )

        self.assertIn(
            "possible_undelimited_math",

            row["issues"],
        )

        self.assertEqual(
            len(row["math_candidates"]),

            2,
        )

        for c in row["math_candidates"]:
            self.assertEqual(
                source[
                    c["start_offset"]:
                    c["end_offset"]
                ],

                c["source_text"],
            )

    def test_protected_content(self):
        inputs = [
            field(
                "A $x$ "
                "`$y$ <b>z</b>`"
            )
        ]

        r = build_rich_content_report(
            inputs,

            [],
        )

        self.assertEqual(
            r["total_code_candidates"],

            1,
        )

        self.assertEqual(
            r["total_markup_blocks"],

            0,
        )

        self.assertEqual(
            r["undelimited_math_blocks"],

            0,
        )

    def test_table_cell_and_no_mutation(self):
        inputs = [
            field("H₂O")
        ]

        tables = [{
            "cells": [{
                "cell_id": "table:R001C001",

                "blocks": blocks(
                    "x<sup>2</sup>",

                    "table:R001C001",
                ),
            }],
        }]

        before = copy.deepcopy(
            (inputs, tables)
        )

        r = build_rich_content_report(
            inputs,

            tables,
        )

        self.assertEqual(
            r["total_formatting_spans"],

            1,
        )

        self.assertEqual(
            r["unicode_script_blocks"],

            1,
        )

        self.assertEqual(
            (inputs, tables),

            before,
        )

        self.assertEqual(
            json.loads(json.dumps(r)),

            r,
        )

    def test_duplicate_identity(self):
        f = field("A")

        with self.assertRaises(ValueError):
            build_rich_content_report(
                [f, f],

                [],
            )

    def test_replay_contract(self):
        args = fixture()

        table = table_report(
            *args
        )

        media = media_report(
            *args,

            table,
        )

        inputs = (
            *args,
            table,
            media,
        )

        before = copy.deepcopy(
            inputs
        )

        r = analyse_report(
            *inputs
        )

        self.assertTrue(
            r["media_replay_identical"]
        )

        self.assertEqual(
            r["rich_report"][
                "total_input_blocks"
            ],

            r["total_blocks"]
            + r["total_cell_blocks"],
        )

        self.assertEqual(
            inputs,

            before,
        )

        media["media_report"][
            "total_assets"
        ] += 1

        with self.assertRaisesRegex(
            ValueError,

            "21.6D replay mismatch",
        ):
            analyse_report(
                *inputs
            )


if __name__ == "__main__":
    unittest.main()