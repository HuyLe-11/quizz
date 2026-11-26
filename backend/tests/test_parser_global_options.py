import copy
import unittest

from backend.engine.parser_global_options import (
    recover_global_option_boundaries,
)


INSTRUCTION = (
    "PHẦN I. Mỗi câu hỏi thí sinh "
    "chỉ chọn một phương án."
)


def option(label, value, index=0):
    return {
        "label": label,
        "content": [
            {
                "type": "text",
                "value": value,
            },
        ],
        "is_correct": False,
        "order_index": index,
    }


def question(
    number,
    opts,
    instruction=INSTRUCTION,
):
    return {
        "question_id": number,
        "page_number": 1,
        "type": "mcp",
        "section_instruction": instruction,
        "mcp_options": [
            option(label, value, index)
            for index, (
                label,
                value,
            ) in enumerate(opts)
        ],
        "parse_fallback": False,
        "requires_source_image": False,
        "parser_warning": None,
    }


def fixture(count=4):
    target = question(
        1,
        [
            (
                "A",
                "Bạn A. B. Bạn B.",
            ),
            (
                "C",
                "Bạn C. D. Bạn D."
                if count == 4
                else "Bạn C.",
            ),
        ],
    )

    target["parse_fallback"] = True

    peers = [
        question(
            number,
            [
                (
                    label,
                    "Value " + label,
                )
                for label in "ABCDEFGH"[:count]
            ],
        )
        for number in range(2, 5)
    ]

    questions = [
        target,
        *peers,
    ]

    pages = [
        "\n".join(
            f"Câu {q['question_id']}. Choose.\n"
            + "\n".join(
                o["label"]
                + ". "
                + o["content"][0]["value"]
                for o in q["mcp_options"]
            )
            for q in questions
        ),
    ]

    return questions, pages


class GlobalOptionBoundaryTests(unittest.TestCase):

    def assert_unchanged(self, questions, pages):

        original = copy.deepcopy(questions)

        self.assertEqual(
            recover_global_option_boundaries(
                questions,
                pages,
            ),
            [],
        )

        self.assertEqual(
            questions,
            original,
        )

    def test_four_choices(self):

        questions, pages = fixture()

        original = copy.deepcopy(questions)

        repairs = recover_global_option_boundaries(
            questions,
            pages,
        )

        self.assertEqual(
            [
                o["label"]
                for o in questions[0]["mcp_options"]
            ],
            list("ABCD"),
        )

        self.assertEqual(
            [
                o["content"][0]["value"]
                for o in questions[0]["mcp_options"]
            ],
            [
                "Bạn A.",
                "Bạn B.",
                "Bạn C.",
                "Bạn D.",
            ],
        )

        self.assertEqual(
            questions[1:],
            original[1:],
        )

        self.assertTrue(
            questions[0]["parse_fallback"]
        )

        self.assertEqual(
            len(repairs),
            1,
        )

        self.assertEqual(
            recover_global_option_boundaries(
                questions,
                pages,
            ),
            [],
        )

    def test_three_choices(self):

        questions, pages = fixture(3)

        repairs = recover_global_option_boundaries(
            questions,
            pages,
        )

        self.assertEqual(
            len(repairs),
            1,
        )

        self.assertEqual(
            len(
                questions[0]["mcp_options"]
            ),
            3,
        )

    def test_conflicting_peer_counts(self):

        questions, pages = fixture()

        questions[1]["mcp_options"].pop()

        self.assert_unchanged(
            questions,
            pages,
        )

    def test_insufficient_peers(self):

        questions, pages = fixture()

        self.assert_unchanged(
            questions[:-1],
            pages,
        )

    def test_no_choice_instruction(self):

        questions, pages = fixture()

        for q in questions:
            q["section_instruction"] = "PHẦN I."

        self.assert_unchanged(
            questions,
            pages,
        )

    def test_true_false_excluded(self):

        questions, pages = fixture()

        for q in questions:
            q["section_instruction"] = (
                INSTRUCTION
                + " Chọn đúng hoặc sai."
            )

        self.assert_unchanged(
            questions,
            pages,
        )

    def test_source_mismatch(self):

        questions, pages = fixture()

        self.assert_unchanged(
            questions,
            [
                pages[0].replace(
                    "Bạn A.",
                    "Other A.",
                ),
            ],
        )

    def test_ambiguous_marker(self):

        questions, pages = fixture()

        value = (
            "Bạn A. B. Bạn B. B. Khác"
        )

        questions[0]["mcp_options"][0][
            "content"
        ][0]["value"] = value

        self.assert_unchanged(
            questions,
            [
                pages[0].replace(
                    "Bạn A. B. Bạn B.",
                    value,
                ),
            ],
        )

    def test_no_repeated_label_evidence(self):

        questions, pages = fixture()

        value = (
            "Một câu. B. Nội dung"
        )

        questions[0]["mcp_options"][0][
            "content"
        ][0]["value"] = value

        self.assert_unchanged(
            questions,
            [
                pages[0].replace(
                    "Bạn A. B. Bạn B.",
                    value,
                ),
            ],
        )

    def test_protected_content(self):

        for value in (
            "$ Bạn A. B. Bạn B. $",
            "`Bạn A. B. Bạn B.`",
            "<b>Bạn A. B. Bạn B.</b>",
        ):
            with self.subTest(value=value):

                questions, pages = fixture()

                questions[0]["mcp_options"][0][
                    "content"
                ][0]["value"] = value

                self.assert_unchanged(
                    questions,
                    [
                        pages[0].replace(
                            "Bạn A. B. Bạn B.",
                            value,
                        ),
                    ],
                )

    def test_fenced_source(self):

        questions, pages = fixture()

        fence = chr(96) * 3

        self.assert_unchanged(
            questions,
            [
                pages[0].replace(
                    "A. Bạn A.",
                    fence + "\nA. Bạn A.",
                    1,
                ),
            ],
        )

    def test_existing_answer_preserved(self):

        questions, pages = fixture()

        questions[0]["mcp_options"][0][
            "is_correct"
        ] = True

        self.assert_unchanged(
            questions,
            pages,
        )

    def test_no_interior_gap(self):

        questions, pages = fixture()

        questions[0]["mcp_options"][1][
            "label"
        ] = "B"

        self.assert_unchanged(
            questions,
            pages,
        )

    def test_ambiguous_question_identity(self):

        questions, pages = fixture()

        self.assert_unchanged(
            questions,
            [
                pages[0]
                + "\nCâu 1. Repeated.",
            ],
        )

    def test_unknown_option_metadata_preserved(self):

        questions, pages = fixture()

        questions[0]["mcp_options"][0][
            "metadata"
        ] = "keep"

        self.assert_unchanged(
            questions,
            pages,
        )


class GlobalOptionIntegrationTests(unittest.TestCase):

    def test_pipeline_recovers_repeated_markers(self):

        from backend.engine.parser_pipeline import (
            normalize_option_layout,
            parse_text_questions,
        )

        _, pages = fixture()

        page = (
            INSTRUCTION
            + "\n\n"
            + pages[0].replace(
                ". Choose.",
                ". Chọn phương án phù hợp nhất.",
            )
        )

        normalized = normalize_option_layout(
            [page]
        )

        repairs = []

        questions = parse_text_questions(
            normalized,
            "global_options",
            option_repairs=repairs,
        )

        self.assertEqual(
            [
                q["question_id"]
                for q in questions
            ],
            [1, 2, 3, 4],
        )

        self.assertEqual(
            [
                o["label"]
                for o in questions[0]["mcp_options"]
            ],
            list("ABCD"),
        )

        self.assertEqual(
            [
                o["content"][0]["value"]
                for o in questions[0]["mcp_options"]
            ],
            [
                "Bạn A.",
                "Bạn B.",
                "Bạn C.",
                "Bạn D.",
            ],
        )

        self.assertEqual(
            len(repairs),
            1,
        )

        self.assertFalse(
            any(
                o["is_correct"]
                for q in questions
                for o in q["mcp_options"]
            )
        )


if __name__ == "__main__":
    unittest.main()