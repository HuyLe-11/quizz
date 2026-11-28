"""Offline regressions for source-aligned OCR statement boundaries."""

import unittest

import pymupdf

from backend.engine.parser_recovery import recover_pdf_headings
from backend.engine.parser_pipeline import parse_pdf_questions
from backend.engine.parser_production_model import attach_presentations


SECTION = "Part II. For a), b), c), d) mark true or false."

STEM = (
    "Question 1 [123456]: Consider these "
    "four independent statements."
)

STATEMENTS = [
    "The first experiment contains enough independent evidence.",
    "The second observation is recorded for comparison.",
    "The third result depends on the measured quantity.",
    "The fourth observation is repeated for verification.",
]

LABELED = [
    f"{label}) {s}"
    for label, s in zip("abcd", STATEMENTS)
]


def pdf_for(lines):
    with pymupdf.open() as doc:
        page = doc.new_page(
            width=600,
            height=800,
        )

        for i, text in enumerate(lines):
            page.insert_text(
                (40, 50 + i * 30),
                text,
                fontsize=10,
            )

        return doc.tobytes()


class OCRStatementAlignmentTests(unittest.TestCase):

    def test_two_missing_labels(self):
        pdf = pdf_for([
            SECTION,
            STEM,
            *LABELED,
        ])

        ocr = "\n\n".join([
            SECTION,
            STEM,
            *STATEMENTS[:2],
            *LABELED[2:],
        ])

        data = parse_pdf_questions(
            pdf,
            [ocr],
            "test",
            embed_context=False,
        )

        q = attach_presentations(
            pdf,
            data,
        )[0]

        p = q["question_presentation_v1"]

        self.assertEqual(
            p["response_mode"],
            "true_false",
        )

        self.assertEqual(
            [
                s["label"]
                for s in p["statements"]
            ],
            list("abcd"),
        )

        self.assertEqual(
            [
                s["content"][0]["value"]
                for s in p["statements"]
            ],
            STATEMENTS,
        )

        self.assertTrue(
            all(
                s["correct_answer"] is None
                for s in p["statements"]
            )
        )

    def test_ambiguous_match_is_not_repaired(self):
        pdf = pdf_for([
            SECTION,
            STEM,
            *LABELED,
        ])

        ocr = "\n".join([
            SECTION,
            STEM,
            STATEMENTS[0],
            STATEMENTS[0],
            STATEMENTS[1],
            *LABELED[2:],
        ])

        normalized, _ = recover_pdf_headings(
            pdf,
            [ocr],
        )

        self.assertEqual(
            normalized,
            [ocr],
        )

    def test_wrong_source_identity_is_not_repaired(self):
        pdf = pdf_for([
            SECTION,
            STEM,
            *LABELED,
        ])

        ocr = "\n".join([
            SECTION,
            STEM.replace("123456", "999999"),
            *STATEMENTS[:2],
            *LABELED[2:],
        ])

        normalized, _ = recover_pdf_headings(
            pdf,
            [ocr],
        )

        self.assertEqual(
            normalized,
            [ocr],
        )

    def test_stem_table_does_not_block_true_false(self):
        table = (
            "<table><tr><td>Value</td>"
            "<td>12</td></tr></table>"
        )

        pdf = pdf_for([
            SECTION,
            STEM,
            "Value 12",
            *LABELED,
        ])

        ocr = "\n".join([
            SECTION,
            STEM,
            table,
            *LABELED,
        ])

        data = parse_pdf_questions(
            pdf,
            [ocr],
            "test",
            embed_context=False,
        )

        p = attach_presentations(
            pdf,
            data,
        )[0]["question_presentation_v1"]

        self.assertEqual(
            p["response_mode"],
            "true_false",
        )

        self.assertIn(
            table,
            "\n".join(
                b["value"]
                for b in p["question_content"]
            ),
        )

        self.assertEqual(
            len(p["statements"]),
            4,
        )

    def test_end_marker_restored_only_with_matching_tail(self):
        lines = [
            "Question 1: Example?",
            "A. One B. Two C. Three D. Four",
            "--- THE END ---",
            "- Do not use materials.",
        ]

        pdf = pdf_for(lines)

        ocr = "\n".join(
            lines[:2] + lines[3:]
        )

        normalized, _ = recover_pdf_headings(
            pdf,
            [ocr],
        )

        self.assertIn(
            "\nHẾT\n",
            normalized[0],
        )

        different = ocr.replace(
            "Do not use materials.",
            "Other content.",
        )

        normalized, _ = recover_pdf_headings(
            pdf,
            [different],
        )

        self.assertEqual(
            normalized,
            [different],
        )


if __name__ == "__main__":
    unittest.main()