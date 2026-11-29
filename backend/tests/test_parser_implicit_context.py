import unittest

from backend.engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)

from backend.engine.parser_shared_context import (
    implicit_context_heading,
    locate_contexts,
)


FENCE = chr(96) * 3

HEADING = "Dựa vào bảng số liệu sau."

BODY = (
    "| Năm | Giá trị |\n"
    "| --- | --- |\n"
    "| 2020 | 15 |"
)


def q(
    number,
    stem="Chọn giá trị.",
    prefix="Câu ",
):
    return (
        f"{prefix}{number}. {stem}\n"
        "A. Một\n"
        "B. Hai"
    )


def parse(*pages):
    return parse_text_questions(
        normalize_option_layout(
            list(pages)
        ),
        "implicit",
    )


def text(blocks):
    return "\n".join(
        b["value"]
        for b in blocks
    )


class ImplicitContextTests(unittest.TestCase):

    def test_heading_variants(self):
        for heading in (
            HEADING,
            "Sử dụng thông tin sau đây.",
            "Đọc đoạn văn sau và trả lời các câu hỏi.",
            "Quan sát hình vẽ và trả lời câu hỏi.",
            "Use the following data to answer the questions.",
            "Consider the following code snippet:",
        ):
            with self.subTest(heading=heading):
                self.assertTrue(
                    implicit_context_heading(
                        heading
                    )
                )

        for heading in (
            "A. Dựa vào bảng số liệu sau.",
            "Câu 1. Sử dụng thông tin sau đây.",
            "Dựa vào bảng số liệu sau để trả lời câu 1-2:",
            "Dựa vào bảng số liệu",
            "Read the following passage.",
            "Đọc đoạn văn sau.",
            "Sử dụng dữ kiện sau để tính x.",
        ):
            with self.subTest(heading=heading):
                self.assertFalse(
                    implicit_context_heading(
                        heading
                    )
                )

    def test_first_question_only(self):
        qs = parse(
            "\n".join([
                q(1),
                HEADING,
                BODY,
                q(2),
                q(3),
            ])
        )

        self.assertEqual(
            [
                x["question_id"]
                for x in qs
            ],
            [1, 2, 3],
        )

        self.assertEqual(
            [
                x["shared_passage"]
                for x in qs
            ],
            ["", BODY, ""],
        )

        self.assertEqual(
            text(
                qs[0]["mcp_options"][-1]["content"]
            ),
            "Hai",
        )

        self.assertTrue(
            qs[1]["requires_source_image"]
        )

        self.assertIn(
            "không ghi rõ",
            qs[1]["parser_warning"],
        )

    def test_contiguous_reference_and_no_resume(self):
        qs = parse(
            "\n".join([
                HEADING,
                BODY,
                q(1),
                q(
                    2,
                    "Theo bảng trên, giá trị là gì?",
                ),
                q(3),
                q(
                    4,
                    "Dựa vào bảng trên, chọn giá trị.",
                ),
            ])
        )

        self.assertEqual(
            [
                x["shared_passage"]
                for x in qs
            ],
            [BODY, BODY, "", ""],
        )

        self.assertTrue(
            qs[1]["parse_fallback"]
        )

        self.assertIn(
            "không ghi rõ",
            qs[1]["parser_warning"],
        )

    def test_gap_and_reset_stop(self):
        for numbers in (
            (1, 3),
            (1, 1),
        ):
            qs = parse(
                "\n".join([
                    HEADING,
                    BODY,
                    q(numbers[0]),
                    q(
                        numbers[1],
                        "Theo bảng trên, chọn giá trị.",
                    ),
                ])
            )

            self.assertEqual(
                [
                    x["shared_passage"]
                    for x in qs
                ],
                [BODY, ""],
            )

    def test_section_and_new_context_stop(self):
        qs = parse(
            "\n".join([
                "PHẦN I. Trắc nghiệm",
                HEADING,
                BODY,
                q(1),
                "PHẦN II. Trắc nghiệm",
                q(
                    2,
                    "Theo bảng trên, chọn giá trị.",
                ),
                "Sử dụng thông tin sau đây.",
                "Thông tin mới.",
                q(3),
            ])
        )

        self.assertEqual(
            [
                x["shared_passage"]
                for x in qs
            ],
            [
                BODY,
                "",
                "Thông tin mới.",
            ],
        )

        self.assertEqual(
            qs[0]["section_instruction"],
            "PHẦN I. Trắc nghiệm\n" + HEADING,
        )

    def test_cross_page_and_reference(self):
        qs = parse(
            HEADING + "\nDòng đầu.",

            "Trang 2/3\n"
            "Dòng sau.\n" + q(1),

            q(
                2,
                "Based on the table above, select a value.",
            ),
        )

        self.assertEqual(
            [
                x["page_number"]
                for x in qs
            ],
            [2, 3],
        )

        self.assertEqual(
            [
                x["shared_passage"]
                for x in qs
            ],
            ["Dòng đầu.\nDòng sau."] * 2,
        )

    def test_protected_code_and_options(self):
        body = "\n".join([
            "A. Dữ kiện B. Dữ kiện",
            FENCE + "python",
            "if True:",
            "    print('HẾT')",
            FENCE,
        ])

        page = "\n".join([
            HEADING,
            body,
            q(1),
        ])

        self.assertEqual(
            normalize_option_layout([page]),
            [page],
        )

        self.assertEqual(
            normalize_option_layout(
                normalize_option_layout([page])
            ),
            [page],
        )

        self.assertEqual(
            parse(page)[0]["shared_passage"],
            body,
        )

    def test_numbered_first_requires_evidence(self):
        qs = parse(
            "\n".join([
                HEADING,
                "1. Dữ kiện một",
                "2. Dữ kiện hai",
                q(1, prefix=""),
            ])
        )

        self.assertEqual(
            [
                x["question_id"]
                for x in qs
            ],
            [1],
        )

        self.assertEqual(
            qs[0]["shared_passage"],
            "1. Dữ kiện một\n2. Dữ kiện hai",
        )

    def test_unconfirmed_or_in_question_not_removed(self):
        for page in (
            HEADING + "\nDữ kiện.",

            HEADING + "\n" + q(1),

            "Câu 1.\n"
            + HEADING
            + "\n"
            + BODY
            + "\n"
            + q(2),

            "Câu 1. Chọn giá trị.\n"
            "A. Một\n"
            + HEADING
            + "\n"
            + BODY
            + "\n"
            + q(2),

            HEADING
            + "\nDữ kiện.\n"
            "PHẦN II. Trắc nghiệm\n"
            + q(1),
        ):
            with self.subTest(page=page):
                plan = locate_contexts(
                    [page],
                    lambda line: line.startswith(
                        "PHẦN"
                    ),
                )

                self.assertEqual(
                    plan.headings,
                    {},
                )

                self.assertFalse(
                    plan.protected
                )

    def test_explicit_scope_unchanged(self):
        qs = parse(
            "\n".join([
                "Questions 1-3:",
                BODY,
                q(1),
                q(3),
                q(4),
            ])
        )

        self.assertEqual(
            [
                x["shared_passage"]
                for x in qs
            ],
            [BODY, BODY, ""],
        )

        self.assertNotIn(
            "không ghi rõ",
            qs[0]["parser_warning"] or "",
        )

    def test_legacy_directive_unchanged(self):
        qs = parse(
            "\n".join([
                "Read the following passage.",
                "Passage.",
                q(1),
                q(2),
            ])
        )

        self.assertEqual(
            [
                x["shared_passage"]
                for x in qs
            ],
            ["Passage."] * 2,
        )

    def test_answer_key_and_no_inferred_answers(self):
        qs = parse(
            "\n".join([
                HEADING,
                BODY,
                q(1),
                "Đáp án mã đề [178]",
                "1 B",
            ])
        )

        self.assertEqual(
            len(qs),
            1,
        )

        self.assertEqual(
            text(
                qs[0]["mcp_options"][-1]["content"]
            ),
            "Hai",
        )

        self.assertTrue(
            all(
                not o["is_correct"]
                for o in qs[0]["mcp_options"]
            )
        )

        self.assertFalse(
            qs[0]["fill_in_answers"]
        )


if __name__ == "__main__":
    unittest.main()