"""Scan parser regressions without OCR or database writes."""

import unittest

import pymupdf

from backend.engine.parser_pipeline import parse_pdf_questions
from backend.engine.parser_production_model import (
    attach_presentations,
    KEY,
)


def parse(raw):
    with pymupdf.open() as doc:
        doc.new_page()
        pdf = doc.tobytes()

    parsed = parse_pdf_questions(
        pdf,
        [raw],
        "scan",
        embed_context=False,
    )

    return attach_presentations(pdf, parsed), parsed


HEADER = (
    "PHẦN I. Mỗi câu hỏi thí sinh "
    "chỉ chọn một phương án."
)

PEERS = "\n".join(
    f"Câu {i}. Chọn kết quả?\n"
    "A. Một.\n"
    "B. Hai.\n"
    "C. Ba.\n"
    "D. Bốn."
    for i in range(1, 4)
)

COUNT = (
    "Câu 1. Cho các phát biểu sau:\n"
    "(a) Phát biểu thứ nhất.\n"
    "(b) Phát biểu thứ hai.\n"
    "(c) Phát biểu thứ ba.\n"
    "(d) Phát biểu thứ tư.\n"
    "Số phát biểu đứng là\n"
    "A 3. B 1. C 4. D 2."
)


class ScanStructureRegressionTests(unittest.TestCase):

    def test_count_statements_are_stem(self):
        for labels in (
            "A 3. B 1. C 4. D 2.",
            "A. 3.\nB. 1.\nC. 4.\nD. 2.",
        ):
            with self.subTest(labels=labels):
                qs, parsed = parse(
                    HEADER + "\n" + COUNT.replace(
                        "A 3. B 1. C 4. D 2.",
                        labels,
                    )
                )

                q = qs[0]

                stem = "\n".join(
                    b["value"]
                    for b in q["question_content"]
                )

                for label in "abcd":
                    self.assertIn(
                        f"({label}) Phát biểu",
                        stem,
                    )

                self.assertIn(
                    "Số phát biểu đứng là",
                    stem,
                )

                self.assertEqual(
                    [
                        o["content"][0]["value"]
                        for o in q["mcp_options"]
                    ],
                    ["3.", "1.", "4.", "2."],
                )

                self.assertFalse(
                    any(
                        o["is_correct"]
                        for o in q["mcp_options"]
                    )
                )

                self.assertEqual(len(qs), 1)

    def test_incomplete_numeric_run_not_repaired(self):
        qs, _ = parse(
            HEADER + "\n" + COUNT.replace("D 2.", "")
        )

        self.assertNotEqual(
            [
                o["content"][0]["value"]
                for o in qs[0]["mcp_options"]
            ],
            ["3.", "1.", "4.", "2."],
        )

    def test_actual_merged_choice_blocks_play(self):
        qs, parsed = parse(
            HEADER + "\n"
            + PEERS
            + "\nCâu 4. Một câu hỏi?\n"
            "A. X. B. Y.\n"
            "Cơ Z. D. W."
        )

        q = qs[-1]

        self.assertEqual(
            [
                o["label"]
                for o in q["mcp_options"]
            ],
            ["A", "B"],
        )

        self.assertTrue(
            q["requires_source_image"]
        )

        self.assertEqual(
            q[KEY]["response_mode"],
            "review",
        )

        self.assertIn(
            "peer_choice_count",
            q[KEY]["issues"],
        )

        self.assertEqual(
            parsed["diagnostics"]
            ["review_items"][-1]["issue_codes"],
            ["peer_choice_count"],
        )

    def test_legitimate_three_choices_remain_playable(self):
        qs, _ = parse(
            HEADER + "\n"
            + PEERS
            + "\nCâu 4. Chọn kết quả?\n"
            "A. Một.\n"
            "B. Hai.\n"
            "C. Ba."
        )

        self.assertEqual(
            len(qs[-1]["mcp_options"]),
            3,
        )

        self.assertNotEqual(
            qs[-1].get(KEY, {}).get("response_mode"),
            "review",
        )

    def test_code_lines_and_three_options(self):
        code = (
            "public abstract class test {\n"
            "public static void temp(String[] args) {\n"
            "}\n"
            "}\n"
            "public class testcon extends test {\n"
            "@Override\n"
            "public void temp() {}\n"
            "}"
        )

        qs, _ = parse(
            "Câu 1. Điều gì xảy ra khi chạy đoạn code sau?\n"
            + code
            + "\na. Runtime Error\n"
            "b. Compile Error\n"
            "c. Bình thường"
        )

        stem = "\n".join(
            b["value"]
            for b in qs[0]["question_content"]
        )

        self.assertIn(
            "```\n" + code + "\n```",
            stem,
        )

        self.assertEqual(
            [
                o["label"]
                for o in qs[0]["mcp_options"]
            ],
            list("ABC"),
        )

    def test_true_false_keeps_statements(self):
        raw = (
            "Phần II. Trong mỗi ý a), b), c), d) "
            "chọn đúng hoặc sai.\n"
            "Câu 1. Xét các phát biểu:\n"
            "a) Một.\n"
            "b) Hai.\n"
            "c) Ba.\n"
            "d) Bốn."
        )

        qs, _ = parse(raw)

        self.assertEqual(
            qs[0][KEY]["response_mode"],
            "true_false",
        )

        self.assertEqual(
            len(qs[0][KEY]["statements"]),
            4,
        )


if __name__ == "__main__":
    unittest.main()