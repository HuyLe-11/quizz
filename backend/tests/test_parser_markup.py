import unittest

from backend.engine.parser_markup import prepare_markup

from backend.engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)


FENCE = chr(96) * 3

TABLE = (
    '<table border="1">'
    '<tr><td>Phát biểu</td><td>Đúng</td><td>Sai</td></tr>'
    '<tr><td>a) Một</td><td></td><td></td></tr>'
    '<tr><td>b) Hai</td><td></td><td></td></tr>'
    '<tr><td>c) Ba</td><td></td><td></td></tr>'
    '<tr><td>d) Bốn</td><td></td><td></td></tr>'
    '</table>'
)


def parse(*pages):
    return parse_text_questions(
        normalize_option_layout(
            list(pages)
        ),
        "markup",
    )


def content(blocks):
    return "\n".join(
        b["value"]
        for b in blocks
    )


def q(number):
    return (
        f"Câu {number}. Chọn giá trị phù hợp.\n"
        "A. Một\n"
        "B. Hai"
    )


class MarkupTests(unittest.TestCase):

    def test_wrapped_question_on_next_page(self):
        qs = parse(
            q(6),

            '<div style="text-align: center;">'
            'Câu 7 [308616]: Xét bảng sau.'
            '</div>\n'
            + TABLE
            + '\nA. X\nB. Y',
        )

        self.assertEqual(
            [x["question_id"] for x in qs],
            [6, 7],
        )

        self.assertEqual(
            [x["page_number"] for x in qs],
            [1, 2],
        )

        self.assertEqual(
            content(
                qs[0]["mcp_options"][-1]["content"]
            ),
            "Hai",
        )

        self.assertIn(
            TABLE,
            content(qs[1]["question_content"]),
        )

        self.assertEqual(
            [
                o["label"]
                for o in qs[1]["mcp_options"]
            ],
            ["A", "B"],
        )

    def test_markdown_end_is_global(self):
        for heading in (
            "## HẾT",
            "**HẾT**",
            "<h2>HẾT</h2>",
            "### --- HẾT ---",
        ):
            with self.subTest(heading=heading):
                qs = parse(
                    q(1)
                    + "\n"
                    + heading
                    + "\nPHẦN II. Trắc nghiệm\n"
                    + q(2),

                    q(3),
                )

                self.assertEqual(
                    [
                        x["question_id"]
                        for x in qs
                    ],
                    [1],
                )

                self.assertEqual(
                    content(
                        qs[0]["mcp_options"][-1]["content"]
                    ),
                    "Hai",
                )

    def test_table_statements_not_options(self):
        qs = parse(
            "Câu 1. Xét các phát biểu sau.\n"
            + TABLE
        )

        self.assertEqual(
            len(qs),
            1,
        )

        self.assertEqual(
            qs[0]["mcp_options"],
            [],
        )

        self.assertIn(
            TABLE,
            content(
                qs[0]["question_content"]
            ),
        )

        self.assertFalse(
            qs[0]["fill_in_answers"]
        )

    def test_table_inside_option(self):
        qs = parse(
            "Câu 1. Chọn bảng phù hợp.\n"
            "A.\n"
            + TABLE
            + "\nB. Không có bảng"
        )

        self.assertEqual(
            [
                o["label"]
                for o in qs[0]["mcp_options"]
            ],
            ["A", "B"],
        )

        self.assertIn(
            TABLE,
            content(
                qs[0]["mcp_options"][0]["content"]
            ),
        )

    def test_multiline_and_nested_table(self):
        table = (
            '<table>\n'
            '<tr><td><table><tr><td>Câu 99.\n'
            'HẾT</td></tr></table></td></tr>\n'
            '</table>'
        )

        qs = parse(
            "Câu 1. Xem bảng.\n"
            + table
            + "\nA. X\nB. Y\n"
            + q(2)
        )

        self.assertEqual(
            [
                x["question_id"]
                for x in qs
            ],
            [1, 2],
        )

        self.assertIn(
            table,
            content(
                qs[0]["question_content"]
            ),
        )

    def test_table_formula_and_exact_restore(self):
        table = (
            '<table><tr><td>$ x^2 $</td></tr></table>'
        )

        qs = parse(
            "Câu 1. Xét bảng.\n"
            + table
            + "\nA. X\nB. Y"
        )

        self.assertIn(
            table,
            content(
                qs[0]["question_content"]
            ),
        )

        self.assertEqual(
            qs[0]["question_content"][0]["type"],
            "latex",
        )

    def test_nonstructural_html_unchanged(self):
        pages = [
            '<div><img src="imgs/a.jpg" /></div>\n'
            '<p>Văn bản thường.</p>\n'
            '<div><strong>Câu 1.</strong></div>'
        ]

        self.assertEqual(
            prepare_markup(
                pages,
                lambda _: False,
            ).pages,
            pages,
        )

    def test_fenced_markup_not_interpreted(self):
        pages = [
            FENCE
            + 'html\n<table>\n'
            '<tr><td>## HẾT</td></tr>',

            '</table>\n'
            '<div>Câu 99.</div>\n'
            + FENCE
            + '\n'
            + q(1),
        ]

        plan = prepare_markup(
            pages,
            lambda _: False,
            stop_at_end=True,
        )

        self.assertEqual(
            plan.pages,
            pages,
        )

        self.assertEqual(
            plan.tables,
            {},
        )

    def test_incomplete_table_not_masked(self):
        pages = [
            '<table>\n'
            '<tr><td>A. X</td></tr>\n'
            + q(2)
        ]

        plan = prepare_markup(
            pages,
            lambda _: False,
        )

        self.assertEqual(
            plan.pages,
            pages,
        )

        self.assertEqual(
            plan.tables,
            {},
        )

    def test_normalization_idempotent(self):
        pages = [
            '<p>Câu 1. Xét bảng.</p>\n'
            + TABLE
            + '\nA. X B. Y\n## HẾT'
        ]

        normalized = normalize_option_layout(
            pages
        )

        self.assertIn(
            TABLE,
            normalized[0],
        )

        self.assertEqual(
            normalize_option_layout(normalized),
            normalized,
        )

        self.assertNotIn(
            'QUIZPDFTABLETOKEN',
            normalized[0],
        )

    def test_token_collision(self):
        pages = [
            'Câu 1. QUIZPDFTABLETOKEN0Z\n'
            + TABLE
            + '\nA. X\nB. Y'
        ]

        qs = parse(*pages)

        self.assertIn(
            'QUIZPDFTABLETOKEN0Z',
            content(
                qs[0]["question_content"]
            ),
        )

        self.assertIn(
            TABLE,
            content(
                qs[0]["question_content"]
            ),
        )

    def test_wrapped_section_and_answer_key(self):
        qs = parse(
            '<h2>PHẦN I. Trắc nghiệm</h2>\n'
            + q(1)
            + '\n<div>Đáp án</div>\n'
            '<table><tr><td>1 A</td></tr></table>'
        )

        self.assertEqual(
            len(qs),
            1,
        )

        self.assertEqual(
            qs[0]["section_instruction"],
            'PHẦN I. Trắc nghiệm',
        )

        self.assertEqual(
            content(
                qs[0]["mcp_options"][-1]["content"]
            ),
            'Hai',
        )

        self.assertFalse(
            any(
                o["is_correct"]
                for o in qs[0]["mcp_options"]
            )
        )


if __name__ == "__main__":
    unittest.main()