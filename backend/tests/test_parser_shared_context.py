import unittest

from backend.engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)

from backend.engine.parser_shared_context import (
    question_range,
    locate_contexts,
)


FENCE = chr(96) * 3


def q(number, prefix="Câu "):
    return (
        f"{prefix}{number}. Chọn giá trị.\n"
        "A. Một\n"
        "B. Hai"
    )


def parse(*pages):
    return parse_text_questions(
        normalize_option_layout(list(pages)),
        "scope",
    )


def text(blocks):
    return "\n".join(
        b["value"]
        for b in blocks
    )


class SharedContextTests(unittest.TestCase):

    def test_range_variants(self):
        for heading in (
            "Dựa vào bảng sau để trả lời các câu 4–6:",
            "Dữ kiện dùng chung cho câu 4 đến 6:",
            "Read the following text and answer questions 4-6.",
            "**Questions 4 to 6:**",
            "Sử dụng dữ kiện sau cho câu 4-6:",
        ):
            with self.subTest(heading=heading):
                self.assertEqual(
                    question_range(heading),
                    (4, 6),
                )

        for heading in (
            "Câu 4. Xét câu 4-6:",
            "A. Questions 4-6:",
            "Questions 6-4:",
            "Questions 0-6:",
            "Questions 4-4:",
            "Questions 4-6 are difficult.",
        ):
            with self.subTest(heading=heading):
                self.assertIsNone(
                    question_range(heading)
                )

    def test_between_questions(self):
        header = (
            "Dựa vào bảng sau để trả lời các câu 4–5:"
        )

        body = (
            "| A | B |\n"
            "| --- | --- |\n"
            "| 1 | 2 |"
        )

        page = "\n".join([
            q(1),
            header,
            body,
            q(4),
            q(5),
            q(6),
        ])

        qs = parse(page)

        self.assertEqual(
            [x["question_id"] for x in qs],
            [1, 4, 5, 6],
        )

        self.assertEqual(
            [x["shared_passage"] for x in qs],
            ["", body, body, ""],
        )

        self.assertEqual(
            [x["section_instruction"] for x in qs],
            ["", header, header, ""],
        )

        self.assertEqual(
            text(
                qs[0]["mcp_options"][-1]["content"]
            ),
            "Hai",
        )

    def test_cross_page_context_and_questions(self):
        qs = parse(
            "Dữ kiện chung cho câu 1 đến 2:\n"
            "Dòng đầu.",

            "Trang 2/3\n"
            "Dòng tiếp.\n" + q(1),

            q(2) + "\n" + q(3),
        )

        self.assertEqual(
            [x["page_number"] for x in qs],
            [2, 3, 3],
        )

        self.assertEqual(
            [x["shared_passage"] for x in qs],
            ["Dòng đầu.\nDòng tiếp."] * 2 + [""],
        )

    def test_adjacent_contexts(self):
        qs = parse(
            "\n".join([
                "Questions 1-2:",
                "Dữ kiện thứ nhất.",
                q(1),
                q(2),
                "Questions 3-4:",
                "Dữ kiện thứ hai.",
                q(3),
                q(4),
                q(5),
            ])
        )

        self.assertEqual(
            [x["shared_passage"] for x in qs],
            ["Dữ kiện thứ nhất."] * 2
            + ["Dữ kiện thứ hai."] * 2
            + [""],
        )

    def test_never_resume_after_range_exit(self):
        qs = parse(
            "\n".join([
                "Questions 1-3:",
                "Dữ kiện.",
                q(1),
                q(5),
                q(2),
            ])
        )

        self.assertEqual(
            [x["question_id"] for x in qs],
            [1, 5, 2],
        )

        self.assertEqual(
            [x["shared_passage"] for x in qs],
            ["Dữ kiện.", "", ""],
        )

    def test_number_reset_stops_scope(self):
        qs = parse(
            "\n".join([
                "Questions 1-3:",
                "Dữ kiện.",
                q(1),
                q(2),
                q(1),
            ])
        )

        self.assertEqual(
            [x["shared_passage"] for x in qs],
            ["Dữ kiện.", "Dữ kiện.", ""],
        )

    def test_section_reset(self):
        qs = parse(
            "\n".join([
                "PHẦN I. Trắc nghiệm",
                "Questions 1-3:",
                "Dữ kiện.",
                q(1),
                "PHẦN II. Trắc nghiệm",
                q(1),
                q(2),
            ])
        )

        self.assertEqual(
            [x["shared_passage"] for x in qs],
            ["Dữ kiện.", "", ""],
        )

        self.assertEqual(
            qs[0]["section_instruction"],
            "PHẦN I. Trắc nghiệm\nQuestions 1-3:",
        )

        self.assertEqual(
            qs[1]["section_instruction"],
            "PHẦN II. Trắc nghiệm",
        )

    def test_legacy_directive_ends_scope(self):
        qs = parse(
            "\n".join([
                "Questions 1-3:",
                "Dữ kiện.",
                q(1),
                "Read the following passage.",
                "Other passage.",
                q(2),
                q(3),
            ])
        )

        self.assertEqual(
            [x["shared_passage"] for x in qs],
            [
                "Dữ kiện.",
                "Other passage.",
                "Other passage.",
            ],
        )

    def test_code_and_option_like_data_preserved(self):
        body = "\n".join([
            "A. Dữ kiện A B. Dữ kiện B",
            FENCE + "python",
            "if True:",
            "    print('Câu 1.')",
            "HẾT",
            "Questions 5-6:",
            FENCE,
        ])

        page = "\n".join([
            "Questions 1-2:",
            body,
            q(1),
            q(2),
        ])

        normalized = normalize_option_layout(
            [page]
        )

        self.assertEqual(
            normalized,
            [page],
        )

        self.assertEqual(
            normalize_option_layout(normalized),
            normalized,
        )

        self.assertEqual(
            [
                x["shared_passage"]
                for x in parse(page)
            ],
            [body, body],
        )

    def test_numbered_first_with_evidence(self):
        page = "\n".join([
            "Questions 1-2:",
            "1. Dữ kiện đầu",
            "2. Dữ kiện sau",
            q(1, ""),
            q(2, ""),
        ])

        qs = parse(page)

        self.assertEqual(
            [x["question_id"] for x in qs],
            [1, 2],
        )

        self.assertEqual(
            qs[0]["shared_passage"],
            "1. Dữ kiện đầu\n2. Dữ kiện sau",
        )

        self.assertTrue(
            qs[0]["requires_source_image"]
        )

    def test_unconfirmed_scope_not_removed_by_locator(self):
        for page in (
            "Questions 1-2:\n"
            "Dữ kiện chưa đủ.",

            "Questions 1-2:\n"
            "Dữ kiện.\n" + q(3),

            "Questions 1-2:\n"
            "Dữ kiện.\n"
            "PHẦN II. Trắc nghiệm\n" + q(1),
        ):
            plan = locate_contexts(
                [page],
                lambda line: line.startswith("PHẦN"),
            )

            self.assertEqual(
                plan.headings,
                {},
            )

            self.assertEqual(
                plan.protected,
                frozenset(),
            )

    def test_answer_key_and_no_answers(self):
        qs = parse(
            "\n".join([
                "Questions 1-2:",
                "Dữ kiện.",
                q(1),
                q(2),
                "Đáp án mã đề [178]",
                "1 A",
                "2 B",
            ])
        )

        self.assertEqual(
            [x["question_id"] for x in qs],
            [1, 2],
        )

        self.assertTrue(
            all(
                not o["is_correct"]
                for x in qs
                for o in x["mcp_options"]
            )
        )

        self.assertTrue(
            all(
                not x["fill_in_answers"]
                for x in qs
            )
        )

        self.assertEqual(
            text(
                qs[-1]["mcp_options"][-1]["content"]
            ),
            "Hai",
        )


if __name__ == "__main__":
    unittest.main()