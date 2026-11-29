import unittest

from backend.engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)

from backend.engine.quiz_parser import (
    _join_split_question_headings,
    parse_questions_by_pages,
)


FENCE = chr(96) * 3


def parse(*pages):
    return parse_text_questions(
        normalize_option_layout(list(pages)),
        "boundary",
    )


def text(blocks):
    return "\n".join(
        block["value"]
        for block in blocks
    )


def choices(q):
    return [
        (
            o["label"],
            text(o["content"]),
        )
        for o in q["mcp_options"]
    ]


class QuestionBoundaryTests(unittest.TestCase):

    def test_number_gap_with_options(self):
        page = (
            "1. Chọn giá trị.\n"
            "A. Một\n"
            "B. Hai\n"
            "3. Chọn giá trị khác.\n"
            "A. Ba\n"
            "B. Bốn"
        )

        for qs in (
            parse(page),
            parse_questions_by_pages([page], "direct"),
        ):
            self.assertEqual(
                [q["question_id"] for q in qs],
                [1, 3],
            )

            self.assertEqual(
                choices(qs[0]),
                [("A", "Một"), ("B", "Hai")],
            )

            self.assertEqual(
                choices(qs[1]),
                [("A", "Ba"), ("B", "Bốn")],
            )

            self.assertTrue(
                qs[1]["requires_source_image"]
            )

    def test_gap_inline_choices(self):
        qs = parse(
            "1. Chọn giá trị. A. Một B. Hai\n"
            "4. Chọn giá trị khác. A. Ba B. Bốn"
        )

        self.assertEqual(
            [q["question_id"] for q in qs],
            [1, 4],
        )

        self.assertEqual(
            choices(qs[1]),
            [("A", "Ba"), ("B", "Bốn")],
        )

    def test_numbered_list_in_explicit_stem(self):
        qs = parse(
            "Câu 1. Xét các dữ kiện:\n\n"
            "1. Giá trị đầu\n"
            "2. Giá trị thứ hai\n"
            "A. Một\n"
            "B. Hai"
        )

        self.assertEqual(len(qs), 1)

        self.assertEqual(
            text(qs[0]["question_content"]),
            "Xét các dữ kiện:\n"
            "1. Giá trị đầu\n"
            "2. Giá trị thứ hai",
        )

        self.assertTrue(
            qs[0]["requires_source_image"]
        )

    def test_numbered_list_in_last_option(self):
        qs = parse(
            "Câu 1. Chọn mô tả.\n"
            "A. Một\n"
            "B. Gồm các bước:\n"
            "2. Bước tiếp theo\n"
            "3. Bước cuối"
        )

        self.assertEqual(len(qs), 1)

        self.assertEqual(
            choices(qs[0])[-1],
            (
                "B",
                "Gồm các bước:\n"
                "2. Bước tiếp theo\n"
                "3. Bước cuối",
            ),
        )

        self.assertTrue(
            qs[0]["requires_source_image"]
        )

    def test_mixed_header_styles(self):
        qs = parse(
            "Câu 1. Chọn giá trị.\n"
            "A. Một\n"
            "B. Hai\n"
            "2. Chọn giá trị khác.\n"
            "A. Ba\n"
            "B. Bốn"
        )

        self.assertEqual(
            [q["question_id"] for q in qs],
            [1, 2],
        )

        self.assertEqual(
            choices(qs[1]),
            [("A", "Ba"), ("B", "Bốn")],
        )

        self.assertTrue(
            qs[1]["requires_source_image"]
        )

    def test_numbered_short_answers_with_blank(self):
        qs = parse(
            "1. Điền vào chỗ trống: ____\n\n"
            "2. Điền vào chỗ trống: ____"
        )

        self.assertEqual(
            [q["question_id"] for q in qs],
            [1, 2],
        )

        self.assertTrue(
            all(q["type"] == "fill_in" for q in qs)
        )

        self.assertTrue(
            qs[1]["requires_source_image"]
        )

    def test_split_prefix_number_before_key(self):
        qs = parse(
            "Câu\n"
            "5.\n"
            "Chọn đáp án đúng.\n"
            "A. Một\n"
            "B. Hai\n"
            "Đáp án\n"
            "5 A"
        )

        self.assertEqual(
            [q["question_id"] for q in qs],
            [5],
        )

        self.assertEqual(
            text(qs[0]["question_content"]),
            "Chọn đáp án đúng.",
        )

        self.assertEqual(
            choices(qs[0]),
            [("A", "Một"), ("B", "Hai")],
        )

    def test_split_prefix_with_inline_stem(self):
        qs = parse(
            "Question\n"
            "7. Select a value.\n"
            "A. One\n"
            "B. Two"
        )

        self.assertEqual(
            [q["question_id"] for q in qs],
            [7],
        )

        self.assertEqual(
            text(qs[0]["question_content"]),
            "Select a value.",
        )

    def test_explicit_header_on_previous_page(self):
        qs = parse(
            "Câu 1.",

            "Chọn đáp án đúng.\n"
            "A. Một\n"
            "B. Hai\n"
            "Câu 2. Điền vào chỗ trống: ____",
        )

        self.assertEqual(
            [q["page_number"] for q in qs],
            [1, 2],
        )

        self.assertEqual(
            text(qs[0]["question_content"]),
            "Chọn đáp án đúng.",
        )

        self.assertEqual(
            choices(qs[0]),
            [("A", "Một"), ("B", "Hai")],
        )

    def test_join_does_not_cross_pages_or_decimal(self):
        pages = [
            "Câu",
            "2. Chọn giá trị.",
            "Question\n3.14 là giá trị",
        ]

        self.assertEqual(
            _join_split_question_headings(pages),
            pages,
        )

    def test_fenced_content_is_not_boundary(self):
        page = (
            "Câu 1. Xét mã:\n"
            + FENCE
            + "text\n"
            "Câu\n"
            "2.\n"
            "HẾT\n"
            + FENCE
            + "\n"
            "A. Một\n"
            "B. Hai\n"
            "Câu 2. Điền: ____"
        )

        self.assertEqual(
            _join_split_question_headings([page]),
            [page],
        )

        qs = parse(page)

        self.assertEqual(
            [q["question_id"] for q in qs],
            [1, 2],
        )

        self.assertIn(
            "Câu\n2.\nHẾT",
            text(qs[0]["question_content"]),
        )

        self.assertEqual(
            choices(qs[0]),
            [("A", "Một"), ("B", "Hai")],
        )

    def test_explicit_gap_and_no_inferred_answers(self):
        qs = parse(
            "Câu 1. Chọn giá trị.\n"
            "A. Một\n"
            "B. Hai\n"
            "Câu 5. Chọn giá trị khác.\n"
            "A. Ba\n"
            "B. Bốn"
        )

        self.assertEqual(
            [q["question_id"] for q in qs],
            [1, 5],
        )

        self.assertTrue(
            all(
                not o["is_correct"]
                for q in qs
                for o in q["mcp_options"]
            )
        )

        self.assertTrue(
            all(
                not q["fill_in_answers"]
                for q in qs
            )
        )


if __name__ == "__main__":
    unittest.main()