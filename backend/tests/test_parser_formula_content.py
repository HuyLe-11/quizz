import copy
import hashlib
import json
import unittest

from backend.engine.parser_content_blocks import (
    tokenize_content,
)

from backend.engine.parser_formula_content import (
    analyse_formula,
    build_formula_report,
)

from backend.parser_content_block_benchmark import (
    analyse_report as content_report,
)

from backend.parser_formula_content_benchmark import (
    analyse_report,
)


class FormulaContentTests(unittest.TestCase):

    def test_modes(self):

        for source, mode in [
            ("$x$", "inline"),
            ("$$x\ny$$", "display"),
            (r"\(x\)", "inline"),
            (r"\[x\]", "display"),
        ]:

            with self.subTest(source=source):

                r = analyse_formula(source)

                self.assertEqual(
                    (r["mode"], r["status"]),

                    (mode, "checks_passed"),
                )

    def test_missing_delimiter(self):

        r = analyse_formula(
            "$ ^{2-}.",

            tokenizer_issues=[
                "unclosed_formula_delimiter"
            ],
        )

        self.assertEqual(
            r["status"],
            "invalid",
        )

        self.assertIsNone(
            r["expression"]
        )

        self.assertIn(
            "unclosed_formula_delimiter",

            r["errors"],
        )

    def test_empty(self):

        self.assertIn(
            "empty_formula",

            analyse_formula("$ $")["errors"],
        )

    def test_braces(self):

        for source, issue in [
            (
                r"$\frac{1}{2$",
                "unclosed_brace",
            ),
            (
                "$x}$",
                "unexpected_closing_brace",
            ),
        ]:

            self.assertIn(
                issue,

                analyse_formula(source)["errors"],
            )

    def test_escaped_braces_and_dollar(self):

        self.assertEqual(
            analyse_formula(
                r"$\{x\}\text{\$}$"
            )["status"],

            "checks_passed",
        )

        self.assertEqual(
            analyse_formula(
                r"$x\$"
            )["status"],

            "invalid",
        )

    def test_nested_math(self):

        self.assertIn(
            "nested_math_delimiter",

            analyse_formula(
                "$$x$y$$"
            )["errors"],
        )

    def test_required_arguments(self):

        self.assertIn(
            "missing_command_argument:frac",

            analyse_formula(
                r"$\frac{1}$"
            )["errors"],
        )

        self.assertEqual(
            analyse_formula(
                r"$\frac{1}{\sqrt[3]{x}}$"
            )["status"],

            "checks_passed",
        )

    def test_unbraced_arguments(self):

        self.assertEqual(
            analyse_formula(
                r"$\frac12$"
            )["status"],

            "uncertain",
        )

    def test_optional_argument(self):

        self.assertEqual(
            analyse_formula(
                r"$\sqrt[3{x}$"
            )["status"],

            "uncertain",
        )

    def test_environments(self):

        self.assertEqual(
            analyse_formula(
                r"$\begin{cases}x\\y\end{cases}$"
            )["status"],

            "checks_passed",
        )

        self.assertIn(
            "environment_mismatch",

            analyse_formula(
                r"$\begin{array}{l}x\end{cases}$"
            )["errors"],
        )

        self.assertIn(
            "unclosed_environment",

            analyse_formula(
                r"$\begin{cases}x$"
            )["errors"],
        )

    def test_sized_delimiters(self):

        for source in (
            r"$\left(0;1\right]$",
            r"$\left\{x\right.$",
        ):

            self.assertEqual(
                analyse_formula(source)["status"],

                "checks_passed",
            )

        self.assertIn(
            "unclosed_left_delimiter",

            analyse_formula(
                r"$\left(x$"
            )["errors"],
        )

        self.assertIn(
            "unmatched_right",

            analyse_formula(
                r"$x\right)$"
            )["errors"],
        )

    def test_scripts(self):

        self.assertEqual(
            analyse_formula(
                "$x^2_3$"
            )["status"],

            "checks_passed",
        )

        self.assertIn(
            "missing_script_argument",

            analyse_formula(
                "$x^$"
            )["errors"],
        )

        self.assertIn(
            "repeated_script_operator",

            analyse_formula(
                "$x^2_3^4$"
            )["errors"],
        )

        self.assertEqual(
            analyse_formula(
                "$^{226}_{88}$",

                following="Ra",
            )["status"],

            "uncertain",
        )

    def test_unknown_command_and_comment(self):

        self.assertIn(
            "unverified_command:foo",

            analyse_formula(
                r"$\foo{x}$"
            )["warnings"],
        )

        self.assertIn(
            "latex_comment_requires_review",

            analyse_formula(
                "$$x%comment\ny$$"
            )["warnings"],
        )

    def test_word_fragment(self):

        r = analyse_formula(
            r"$ \underset{\cdot}{e} $",

            "nhi ",

            "t nóng",
        )

        self.assertIn(
            "possible_word_fragment",

            r["warnings"],
        )

        self.assertEqual(
            r["status"],

            "uncertain",
        )

    def test_no_semantic_claim(self):

        self.assertEqual(
            analyse_formula(
                r"$\angle\pi$"
            )["status"],

            "checks_passed",
        )

    def test_atomic_blocks_and_no_mutation(self):

        source = (
            "A $x$ "
            "<table><tr><td>$y$</td></tr></table> "
            "`$z$`\n$w"
        )

        fields = [{
            "owner_id": "q:1",

            "scope": "question_content",

            "blocks": tokenize_content(
                source,

                "q:1",
            ),
        }]

        before = copy.deepcopy(fields)

        r = build_formula_report(fields)

        self.assertEqual(
            r["total_candidates"],

            2,
        )

        self.assertEqual(
            r["statuses"],

            {
                "checks_passed": 1,

                "invalid": 1,
            },
        )

        self.assertEqual(
            fields,

            before,
        )

        self.assertEqual(
            json.loads(json.dumps(r)),

            r,
        )

    def test_replay_contract(self):

        raw = ["A $x$"]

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

            questions=[{
                "composite_id": "q",

                "question_content": [{
                    "type": "latex",

                    "value": raw[0],
                }],
            }],

            diagnostics={
                "question_type": {
                    "decisions": [{
                        "composite_id": "q",

                        "question_type": "single_choice",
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

                "total_true_false_questions": 0,

                "total_statements": 0,

                "decisions": [],
            },
        )

        content = content_report(
            baseline,

            unified,
        )

        before = copy.deepcopy(
            (baseline, unified, content)
        )

        r = analyse_report(
            baseline,

            unified,

            content,
        )

        self.assertEqual(
            r["formula_report"]["total_candidates"],

            1,
        )

        self.assertTrue(
            r["content_replay_identical"]
        )

        self.assertEqual(
            (baseline, unified, content),

            before,
        )

        content["fields"][0]["blocks"][0][
            "source_text"
        ] = "Changed"

        with self.assertRaises(ValueError):

            analyse_report(
                baseline,

                unified,

                content,
            )


if __name__ == "__main__":

    unittest.main()