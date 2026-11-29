"""Regression tests for adaptive learning grading eligibility."""

import unittest

from backend.tests.test_learning_context import (
    attempt,
    exam,
    question,
    sample,
)


class LearningContextGradingTests(
    unittest.TestCase
):

    def make_history(
        self,
        *,
        selected_options=None,
    ):
        if selected_options is None:
            answer = None

        else:
            answer = {
                "selected_options":
                    selected_options,
            }

        return attempt(
            (
                1,
                "mcp",
                False,
                answer,
            )
        )

    def test_ungraded_incorrect_answer_is_excluded(
        self,
    ):
        record = exam(
            question(1)
        )

        history = self.make_history(
            selected_options=["B"],
        )

        history["question_results"][0][
            "is_graded"
        ] = False

        self.assertEqual(
            sample(record, history),
            [],
        )

    def test_ungraded_blank_is_excluded(
        self,
    ):
        record = exam(
            question(1)
        )

        history = self.make_history()

        history["question_results"][0][
            "is_graded"
        ] = False

        self.assertEqual(
            sample(record, history),
            [],
        )

    def test_explicitly_graded_answer_is_retained(
        self,
    ):
        record = exam(
            question(1)
        )

        history = self.make_history(
            selected_options=["B"],
        )

        history["question_results"][0][
            "is_graded"
        ] = True

        items = sample(
            record,
            history,
        )

        self.assertEqual(
            len(items),
            1,
        )

        self.assertEqual(
            items[0]["observations"][0][
                "outcome"
            ],
            "incorrect",
        )

    def test_legacy_attempt_without_grading_flag(
        self,
    ):
        record = exam(
            question(1)
        )

        history = self.make_history(
            selected_options=["B"],
        )

        self.assertNotIn(
            "is_graded",
            history["question_results"][0],
        )

        items = sample(
            record,
            history,
        )

        self.assertEqual(
            len(items),
            1,
        )

        self.assertEqual(
            items[0]["observations"][0][
                "outcome"
            ],
            "incorrect",
        )

    def test_malformed_grading_flags_are_excluded(
        self,
    ):
        record = exam(
            question(1)
        )

        for invalid_flag in (
            None,
            0,
            1,
            "true",
            "false",
        ):
            with self.subTest(
                grading_flag=invalid_flag
            ):
                history = self.make_history(
                    selected_options=["B"],
                )

                history["question_results"][0][
                    "is_graded"
                ] = invalid_flag

                self.assertEqual(
                    sample(record, history),
                    [],
                )

    def test_grouped_statements_are_not_treated_as_blank(
        self,
    ):
        record = exam(
            question(1)
        )

        history = attempt(
            (
                1,
                "mcp",
                False,
                {
                    "statement_values": {
                        "a": True,
                        "b": False,
                    },
                },
            )
        )

        history["question_results"][0][
            "is_graded"
        ] = True

        self.assertEqual(
            sample(record, history),
            [],
        )

    def test_recent_ungraded_attempt_preserves_older_evidence(
        self,
    ):
        record = exam(
            question(1)
        )

        recent = self.make_history(
            selected_options=["B"],
        )

        recent["question_results"][0][
            "is_graded"
        ] = False

        older = attempt(
            (
                1,
                "mcp",
                True,
                {
                    "selected_options": ["A"],
                },
            ),
            completed_at=100,
        )

        older["question_results"][0][
            "is_graded"
        ] = True

        items = sample(
            record,
            recent,
            older,
        )

        self.assertEqual(
            len(items),
            1,
        )

        self.assertEqual(
            items[0]["observations"],
            [
                {
                    "selected_answer": ["A"],
                    "outcome": "correct",
                    "completed_at_ms": 100,
                }
            ],
        )


if __name__ == "__main__":
    unittest.main()