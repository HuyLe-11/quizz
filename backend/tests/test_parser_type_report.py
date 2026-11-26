import copy
import json
import unittest

from backend.engine.parser_type_report import (
    build_question_type_report,
)


def q(
    number=1,
    section=1,
    index=1,
    instruction="Choose one answer.",
    kind="mcp",
    labels="AB",
):
    return {
        "question_id": number,

        "question_index": index,

        "section_index": section,

        "source_question_number": number,

        "composite_id": (
            f"exam_S{section:02d}_Q{number:02d}"
        ),

        "section_instruction": instruction,

        "type": kind,

        "multiple_choice": False,

        "question_content": [
            {
                "type": "text",
                "value": "Original",
            }
        ],

        "mcp_options": [
            {
                "label": label,
                "content": [
                    {
                        "type": "text",
                        "value": "Value",
                    }
                ],
            }
            for label in labels
        ],

        "match_pairs": [],
    }


class QuestionTypeReportTests(unittest.TestCase):

    def test_empty(self):

        r = build_question_type_report([])

        self.assertEqual(r, {
            "schema_version": 1,
            "total_questions": 0,
            "question_types": {},
            "confidence": {},
            "issues": {},
            "requires_review": 0,
            "decisions": [],
        })

    def test_repeated_source_numbers(self):

        questions = [
            q(),

            q(
                section=2,
                index=2,
                instruction="Choose true or false.",
                kind="fill_in",
                labels="",
            ),
        ]

        r = build_question_type_report(questions)

        self.assertEqual(
            r["question_types"],
            {
                "single_choice": 1,
                "true_false": 1,
            },
        )

        self.assertEqual(
            r["requires_review"],
            1,
        )

        self.assertEqual(
            [
                x["source_question_number"]
                for x in r["decisions"]
            ],
            [1, 1],
        )

        self.assertEqual(
            [
                x["question_index"]
                for x in r["decisions"]
            ],
            [1, 2],
        )

        self.assertEqual(
            [
                x["composite_id"]
                for x in r["decisions"]
            ],
            [
                x["composite_id"]
                for x in questions
            ],
        )

        self.assertEqual(
            r["decisions"][1]["legacy_type"],
            "fill_in",
        )

    def test_no_mutation(self):

        questions = [
            q(),

            q(
                section=2,
                index=2,
                instruction="Choose true or false.",
            ),
        ]

        before = copy.deepcopy(questions)

        report = build_question_type_report(
            questions
        )

        self.assertEqual(
            report,
            build_question_type_report(questions),
        )

        self.assertEqual(
            questions,
            before,
        )

        report["decisions"][0]["issues"].append(
            "test"
        )

        self.assertEqual(
            questions,
            before,
        )

    def test_json_round_trip(self):

        r = build_question_type_report([q()])

        self.assertEqual(
            json.loads(json.dumps(r)),
            r,
        )

    def test_issue_aggregation(self):

        questions = [
            q(labels="AC"),
            q(index=2, labels=""),
            q(index=3, labels="AC"),
            q(index=4),
        ]

        r = build_question_type_report(questions)

        self.assertEqual(
            r["issues"],
            {
                "incomplete_choice_structure": 2,
                "missing_choice_structure": 1,
            },
        )

        self.assertEqual(
            r["requires_review"],
            3,
        )

        self.assertEqual(
            r["total_questions"],
            4,
        )

        self.assertEqual(
            r["confidence"],
            {"high": 4},
        )

    def test_legacy_review_is_independent(self):

        question = q()

        question.update(
            parse_fallback=True,
            requires_source_image=True,
        )

        r = build_question_type_report(
            [question]
        )

        self.assertFalse(
            r["decisions"][0]["requires_review"]
        )

        self.assertTrue(
            question["parse_fallback"]
        )

        self.assertTrue(
            question["requires_source_image"]
        )

    def test_legacy_metadata_fallback(self):

        question = q()

        for field in (
            "question_index",
            "section_index",
            "source_question_number",
        ):
            del question[field]

        r = build_question_type_report(
            [question]
        )

        self.assertEqual(
            r["decisions"][0]["question_index"],
            1,
        )

        self.assertEqual(
            r["decisions"][0]["section_index"],
            0,
        )

        self.assertEqual(
            r["decisions"][0]["source_question_number"],
            1,
        )

    def test_unknown_count(self):

        r = build_question_type_report([
            q(
                instruction=(
                    "Choose one answer. "
                    "Select all that apply."
                )
            )
        ])

        self.assertEqual(
            r["question_types"],
            {"unknown": 1},
        )

        self.assertEqual(
            r["requires_review"],
            1,
        )

        self.assertEqual(
            r["issues"],
            {"conflicting_instructions": 1},
        )


if __name__ == "__main__":
    unittest.main()