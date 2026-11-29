import copy
import unittest

from backend.engine.parser_question_identity import (
    plan_question_identities,
)


def q(n, prefix="exam"):
    return {
        "question_id": n,
        "composite_id": f"{prefix}_Q{n:02d}",
        "question_content": [
            {
                "type": "text",
                "value": "original",
            }
        ],
    }


class QuestionIdentityTests(unittest.TestCase):

    def test_unsectioned_legacy_ids(self):

        plan = plan_question_identities(
            [q(1), q(3)],
            [0, 0],
        )

        self.assertEqual(
            [p["composite_id"] for p in plan],
            [
                "exam_Q01",
                "exam_Q03",
            ],
        )

    def test_section_reset(self):

        plan = plan_question_identities(
            [q(1), q(2), q(1)],
            [1, 1, 2],
        )

        self.assertEqual(
            [p["composite_id"] for p in plan],
            [
                "exam_S01_Q01",
                "exam_S01_Q02",
                "exam_S02_Q01",
            ],
        )

        self.assertEqual(
            [p["question_index"] for p in plan],
            [1, 2, 3],
        )

        self.assertEqual(
            [p["source_question_number"] for p in plan],
            [1, 2, 1],
        )

    def test_repeated_number_same_section(self):

        plan = plan_question_identities(
            [q(1), q(1), q(1)],
            [2, 2, 2],
        )

        self.assertEqual(
            [p["composite_id"] for p in plan],
            [
                "exam_S02_Q01",
                "exam_S02_Q01_N02",
                "exam_S02_Q01_N03",
            ],
        )

        self.assertEqual(
            [
                p["source_number_occurrence"]
                for p in plan
            ],
            [1, 2, 3],
        )

    def test_repeated_without_section(self):

        plan = plan_question_identities(
            [q(1), q(1)],
            [0, 0],
        )

        self.assertEqual(
            plan[1]["composite_id"],
            "exam_Q01_N02",
        )

    def test_no_mutation_and_determinism(self):

        questions = [
            q(7),
            q(7),
        ]

        before = copy.deepcopy(
            questions
        )

        first = plan_question_identities(
            questions,
            [0, 3],
        )

        self.assertEqual(
            first,
            plan_question_identities(
                questions,
                [0, 3],
            ),
        )

        self.assertEqual(
            questions,
            before,
        )

    def test_empty(self):

        self.assertEqual(
            plan_question_identities([], []),
            [],
        )

    def test_count_mismatch(self):

        with self.assertRaises(ValueError):

            plan_question_identities(
                [q(1)],
                [],
            )

    def test_invalid_sections(self):

        for sections in (
            [2, 1],
            [-1, 1],
            [True, 2],
        ):

            with self.subTest(sections=sections):

                with self.assertRaises(ValueError):

                    plan_question_identities(
                        [q(1), q(2)],
                        sections,
                    )

    def test_invalid_numbers(self):

        for n in (
            0,
            -1,
            True,
            "1",
        ):

            with self.subTest(n=n):

                with self.assertRaises(ValueError):

                    plan_question_identities(
                        [
                            dict(
                                q(1),
                                question_id=n,
                            )
                        ],
                        [0],
                    )

    def test_wrong_legacy_id(self):

        with self.assertRaises(ValueError):

            plan_question_identities(
                [
                    dict(
                        q(1),
                        composite_id="bad",
                    )
                ],
                [0],
            )

    def test_mixed_documents(self):

        with self.assertRaises(ValueError):

            plan_question_identities(
                [
                    q(1),
                    q(2, "other"),
                ],
                [0, 0],
            )

    def test_large_numbers(self):

        plan = plan_question_identities(
            [q(1000)],
            [101],
        )

        self.assertEqual(
            plan[0]["composite_id"],
            "exam_S101_Q1000",
        )


if __name__ == "__main__":
    unittest.main()