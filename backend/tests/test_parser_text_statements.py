import copy
import json
import unittest

from backend.engine.parser_text_statements import (
    build_text_statement_report,
)

from backend.parser_statement_benchmark import (
    analyse_report,
)


def fixture(
    text,
    instruction="Choose true or false: a), b), c), d).",
    stem="Stem.",
    kind="true_false",
    page=1,
):

    questions = [{
        "composite_id": "exam_S01_Q01",

        "question_index": 1,

        "question_id": 1,

        "page_number": page,

        "section_instruction": instruction,

        "question_content": [
            {
                "type": "text",
                "value": stem,
            },
        ],

        "type": "mcp",

        "mcp_options": [],
    }]

    pages = (
        [text]
        if isinstance(text, str)
        else text
    )

    types = {
        "decisions": [
            {
                "composite_id": "exam_S01_Q01",
                "question_type": kind,
            },
        ],
    }

    return questions, pages, types


def row(*args, **kwargs):

    return build_text_statement_report(
        *fixture(*args, **kwargs)
    )["decisions"][0]


COMPLETE = (
    "Câu 1. Stem.\n"
    "a) First.\n"
    "b) Second.\n"
    "c) Third.\n"
    "d) Fourth."
)


class TextStatementTests(unittest.TestCase):

    def test_complete(self):

        r = row(COMPLETE)

        self.assertEqual(
            r["status"],
            "bounded",
        )

        self.assertEqual(
            [
                c["content"]
                for c in r["candidates"]
            ],
            [
                "First.",
                "Second.",
                "Third.",
                "Fourth.",
            ],
        )

        self.assertTrue(
            all(
                c["correct_answer"] is None
                for c in r["candidates"]
            )
        )

    def test_missing_outer_labels(self):

        r = row(
            "Câu 1. Stem.\n"
            "Unlabelled first.\n\n"
            "b) Second.\n\n"
            "c) Third.\n\n"
            "Unlabelled last."
        )

        self.assertEqual(
            r["missing_labels"],
            ["a", "d"],
        )

        self.assertEqual(
            r["prefix"]["source_text"],
            "Unlabelled first.",
        )

        self.assertEqual(
            r["prefix_status"],
            "unverified_before_first_label",
        )

        self.assertEqual(
            r["candidates"][0]["content"],
            "Second.",
        )

        self.assertIsNone(
            r["candidates"][1]["content"]
        )

        self.assertIn(
            "Unlabelled last.",

            r["candidates"][1]["source"][
                "source_text"
            ],
        )

    def test_missing_interior_label(self):

        r = row(
            "Câu 1. Stem.\n"
            "a) First.\n"
            "c) Third.\n"
            "d) Fourth."
        )

        self.assertIsNone(
            r["candidates"][0]["content"]
        )

        self.assertEqual(
            r["candidates"][1]["content"],
            "Third.",
        )

    def test_cross_page(self):

        r = row([
            "Câu 1. Stem.\n"
            "a) First.\n"
            "b) Second.",

            "c) Third.\n"
            "d) Fourth.\n"
            "Câu 2. Next.\n"
            "a) Other.",
        ])

        self.assertEqual(
            r["status"],
            "bounded",
        )

        self.assertEqual(
            r["candidates"][2]["source"]["start"],

            {
                "page": 2,
                "line": 1,
            },
        )

        self.assertEqual(
            r["candidates"][-1]["content"],
            "Fourth.",
        )

    def test_no_expected_count(self):

        r = row(
            COMPLETE,
            instruction="Choose true or false.",
        )

        self.assertEqual(
            r["expected_labels"],
            [],
        )

        self.assertEqual(
            r["status"],
            "partial",
        )

        self.assertIsNone(
            r["candidates"][-1]["content"]
        )

    def test_two_labels_not_four(self):

        r = row(
            "Câu 1. Stem.\n"
            "a) First.\n"
            "b) Second.",

            instruction=(
                "Choose true or false: a), b)."
            ),
        )

        self.assertEqual(
            r["status"],
            "bounded",
        )

        self.assertEqual(
            r["expected_labels"],
            ["a", "b"],
        )

    def test_duplicate_labels(self):

        r = row(
            COMPLETE.replace(
                "c) Third.",
                "b) Again.",
            )
        )

        self.assertEqual(
            r["status"],
            "ambiguous_label_sequence",
        )

        self.assertEqual(
            r["candidates"],
            [],
        )

    def test_table_deferred(self):

        r = row(
            COMPLETE
            + "\n<table><tr><td>"
            "Data</td></tr></table>"
        )

        self.assertEqual(
            r["status"],
            "deferred_table",
        )

        self.assertEqual(
            r["candidates"],
            [],
        )

    def test_fence_and_display_math(self):

        fence = chr(96) * 3

        for protected in (
            fence,
            "$$",
            r"\[",
        ):

            with self.subTest(
                protected=protected
            ):

                r = row(
                    COMPLETE
                    + "\n"
                    + protected
                    + "\nCâu 2. Fake.\n"
                    "a) Fake."
                )

                self.assertEqual(
                    r["status"],
                    "deferred_protected_content",
                )

    def test_anchor_in_code(self):

        fence = chr(96) * 3

        self.assertEqual(
            row(
                fence
                + "\n"
                + COMPLETE
                + "\n"
                + fence
            )["status"],

            "source_unresolved",
        )

    def test_id_prefix(self):

        r = row(
            COMPLETE.replace(
                "Câu 1.",
                "Câu 1 [123]:",
            ),

            stem="[123]: Stem.",
        )

        self.assertEqual(
            r["status"],
            "bounded",
        )

    def test_anchor_mismatch_and_duplicate(self):

        self.assertEqual(
            row(
                COMPLETE,
                stem="Other.",
            )["status"],

            "source_unresolved",
        )

        self.assertEqual(
            row(
                COMPLETE
                + "\n"
                + COMPLETE
            )["status"],

            "source_unresolved",
        )

    def test_unverified_paragraph_and_inline_marker(self):

        for text in (
            "First.\n\nExtra.",
            "First. b) Inline.",
        ):

            r = row(
                COMPLETE.replace(
                    "First.",
                    text,
                )
            )

            self.assertIsNone(
                r["candidates"][0]["content"]
            )

    def test_section_boundary(self):

        r = row(
            COMPLETE
            + "\nPHẦN II. Other."
            "\na) Not ours."
        )

        self.assertEqual(
            r["candidates"][-1]["content"],
            "Fourth.",
        )

    def test_no_mutation_and_non_target(self):

        args = fixture(
            COMPLETE,
            kind="single_choice",
        )

        before = copy.deepcopy(args)

        r = build_text_statement_report(*args)

        self.assertEqual(
            r["total_true_false_questions"],
            0,
        )

        self.assertEqual(
            args,
            before,
        )

        args = fixture(COMPLETE)

        before = copy.deepcopy(args)

        r = build_text_statement_report(*args)

        self.assertEqual(
            args,
            before,
        )

        self.assertEqual(
            json.loads(json.dumps(r)),
            r,
        )

    def test_identity_mismatch(self):

        q, pages, types = fixture(COMPLETE)

        types["decisions"][0]["composite_id"] = (
            "wrong"
        )

        with self.assertRaises(ValueError):

            build_text_statement_report(
                q,
                pages,
                types,
            )

    def test_saved_report(self):

        q, pages, types = fixture(COMPLETE)

        report = {
            "scope": "saved_ocr_pdf_parser_only",

            "filename": "exam.pdf",

            "source_sha256": "example",

            "raw_ocr_sha256": "example",

            "pdf_pages": 1,

            "questions": q,

            "normalized_page_texts": pages,

            "diagnostics": {
                "question_type": types,
            },
        }

        before = copy.deepcopy(report)

        self.assertEqual(
            analyse_report(report)[
                "text_statements"
            ]["bounded_statements"],

            4,
        )

        self.assertEqual(
            report,
            before,
        )

        report["pdf_pages"] = 2

        with self.assertRaises(ValueError):

            analyse_report(report)


if __name__ == "__main__":
    unittest.main()