"""Recovery must use observed labels, not invented choices."""

import unittest

from backend.engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)


INSTRUCTION = (
    "PHẦN I. Mỗi câu hỏi thí sinh "
    "chỉ chọn một phương án."
)

PEERS = "\n".join(
    f"Câu {i}. Nội dung câu hỏi?\n"
    "A. Một.\n"
    "B. Hai.\n"
    "C. Ba.\n"
    "D. Bốn."
    for i in range(2, 5)
)


def run(
    body,
    instruction=INSTRUCTION,
    peers=PEERS,
):
    page = (
        f"{instruction}\n"
        "Câu 1. Nội dung câu hỏi?\n"
        f"{body}\n"
        f"{peers}"
    )

    repairs = []

    questions = parse_text_questions(
        normalize_option_layout([page]),
        "test",
        option_repairs=repairs,
    )

    return questions[0], repairs


class MissingSeparatorTests(unittest.TestCase):

    def test_one_missing_separator(self):
        for body in (
            "A một. B. Hai. C. Ba. D. Bốn.",
            "A. Một. B. Hai. C ba. D. Bốn.",
            "A. Một.\nB. Hai.\nC ba.\nD. Bốn.",
        ):
            with self.subTest(body=body):
                q, repairs = run(body)

                self.assertEqual(
                    [
                        o["label"]
                        for o in q["mcp_options"]
                    ],
                    list("ABCD"),
                )

                self.assertEqual(
                    [
                        o["content"][0]["value"].lower()
                        for o in q["mcp_options"]
                    ],
                    [
                        "một.",
                        "hai.",
                        "ba.",
                        "bốn.",
                    ],
                )

                self.assertEqual(
                    q["question_content"][0]["value"],
                    "Nội dung câu hỏi?",
                )

                self.assertFalse(
                    q["parse_fallback"]
                )

                self.assertFalse(
                    any(
                        o["is_correct"]
                        for o in q["mcp_options"]
                    )
                )

                self.assertEqual(
                    repairs[0]["reason"],
                    "observed_missing_label_separator",
                )

    def test_no_invented_label(self):
        _, repairs = run(
            "A. Một. B. Hai. ba. D. Bốn."
        )

        self.assertEqual(repairs, [])

    def test_multiple_weak_labels(self):
        _, repairs = run(
            "A một. B. Hai. C ba. D. Bốn."
        )

        self.assertEqual(repairs, [])

    def test_variable_inside_option(self):
        _, repairs = run(
            "A. Một. "
            "B. Điểm C nằm trên đường thẳng. "
            "D. Bốn."
        )

        self.assertEqual(repairs, [])

    def test_duplicate_candidate(self):
        _, repairs = run(
            "A một. B. Hai. C. Ba. "
            "C khác. D. Bốn."
        )

        self.assertEqual(repairs, [])

    def test_protected_formula(self):
        _, repairs = run(
            "A một. B. $x=1$. C. Ba. D. Bốn."
        )

        self.assertEqual(repairs, [])

    def test_insufficient_peers(self):
        _, repairs = run(
            "A một. B. Hai. C. Ba. D. Bốn.",
            peers="",
        )

        self.assertEqual(repairs, [])

    def test_no_choice_instruction(self):
        _, repairs = run(
            "A một. B. Hai. C. Ba. D. Bốn.",
            instruction="PHẦN I.",
        )

        self.assertEqual(repairs, [])


if __name__ == "__main__":
    unittest.main()