import unittest

from backend.engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)

from backend.engine.quiz_parser import (
    _strip_answer_key_pages,
    parse_questions_by_pages,
)

from backend.parser_foundation_benchmark import run


def parse(*pages):
    return parse_text_questions(
        normalize_option_layout(list(pages)),
        "boundary",
    )


def content(blocks):
    return "\n".join(
        block["value"]
        for block in blocks
    )


class DocumentBoundaryTests(unittest.TestCase):

    def test_foundation(self):
        report = run()

        self.assertEqual(
            report["failed"],
            0,
            report["cases"],
        )

    def test_key_variants(self):
        stem = (
            "Câu 1. Chọn một giá trị.\n"
            "A. 2\n"
            "B. 3"
        )

        for heading in (
            "Đáp án mã đề [178]",
            "## ĐÁP ÁN MÃ ĐỀ: 205",
            "<div>Đáp án mã đề (A-01)</div>",
            "Answer key exam code B2",
            "Bảng đáp án",
            "Đáp án chính thức",
        ):
            with self.subTest(heading=heading):

                questions = parse(
                    stem
                    + "\n"
                    + heading
                    + "\n<table>1 B</table>"
                )

                self.assertEqual(
                    len(questions),
                    1,
                )

                self.assertEqual(
                    content(
                        questions[0]["mcp_options"][-1]["content"]
                    ),
                    "3",
                )

                self.assertTrue(
                    all(
                        not o["is_correct"]
                        for o in questions[0]["mcp_options"]
                    )
                )

    def test_numbered_same_page_key(self):
        pages = [
            "1. Chọn giá trị.\n"
            "A. 1\n"
            "B. 2\n"
            "Đáp án\n"
            "1 B"
        ]

        for questions in (
            parse(*pages),
            parse_questions_by_pages(pages, "direct"),
        ):
            self.assertEqual(
                len(questions),
                1,
            )

            self.assertEqual(
                questions[0]["question_id"],
                1,
            )

            self.assertEqual(
                content(
                    questions[0]["mcp_options"][-1]["content"]
                ),
                "2",
            )

    def test_cross_page_options_before_key(self):
        questions = parse(
            "Câu 1. Chọn giá trị.\n"
            "A. 1\n"
            "B. 2",

            "Trang 2/2\n"
            "C. 3\n"
            "D. 4\n"
            "Đáp án mã đề 123\n"
            "1 A",
        )

        self.assertEqual(
            len(questions),
            1,
        )

        self.assertEqual(
            questions[0]["page_number"],
            1,
        )

        self.assertEqual(
            [
                content(o["content"])
                for o in questions[0]["mcp_options"]
            ],
            ["1", "2", "3", "4"],
        )

    def test_separate_key_page_with_metadata(self):
        stem = (
            "Câu 1. Chọn giá trị.\n"
            "A. 1\n"
            "B. 2"
        )

        pages = [
            stem,
            "SỞ GIÁO DỤC\n"
            "Đáp án mã đề [12]\n"
            "1 A",
            "Câu 2. Lời giải",
        ]

        self.assertEqual(
            _strip_answer_key_pages(pages),
            [stem],
        )

        self.assertEqual(
            len(parse(*pages)),
            1,
        )

    def test_key_phrase_in_option_preserved(self):
        q = parse(
            "Câu 1. Chọn mô tả đúng.\n"
            "A. Đáp án mã đề [178]\n"
            "B. Không có đáp án"
        )[0]

        self.assertEqual(
            content(q["mcp_options"][0]["content"]),
            "Đáp án mã đề [178]",
        )

        self.assertEqual(
            content(q["mcp_options"][1]["content"]),
            "Không có đáp án",
        )

    def test_key_inside_code_fence(self):
        stem = (
            "Câu 1. Nội dung mẫu:\n"
            "```text\n"
            "Đáp án mã đề [178]\n"
            "```"
        )

        q = parse(
            stem + "\nA. Một\nB. Hai"
        )[0]

        self.assertIn(
            "Đáp án mã đề [178]",
            content(q["question_content"]),
        )

        self.assertEqual(
            len(q["mcp_options"]),
            2,
        )

    def test_markdown_table_alignment(self):
        table = (
            "| Năm | Giá trị |\n"
            "| :--- | ---: |\n"
            "| 2020 | 15 |"
        )

        q = parse(
            "Câu 1. Dựa vào bảng:\n"
            + table
            + "\nA. Tăng\nB. Giảm"
        )[0]

        self.assertEqual(
            content(q["question_content"]),
            "Dựa vào bảng:\n" + table,
        )

    def test_option_rows_separator_not_appended(self):
        q = parse(
            "Câu 1. Chọn giá trị.\n"
            "| A | Một |\n"
            "| --- | --- |\n"
            "| B | Hai |"
        )[0]

        self.assertEqual(
            [
                content(o["content"])
                for o in q["mcp_options"]
            ],
            ["Một", "Hai"],
        )

    def test_orphan_separator_not_appended(self):
        q = parse(
            "Câu 1. Chọn giá trị.\n"
            "A. Một\n"
            "| --- | --- |\n"
            "B. Hai"
        )[0]

        self.assertEqual(
            content(q["mcp_options"][0]["content"]),
            "Một",
        )

    def test_html_content_table_preserved(self):
        table = (
            "<table><tr>"
            "<td>2020</td><td>15</td>"
            "</tr></table>"
        )

        q = parse(
            "Câu 1. Dựa vào bảng:\n"
            + table
            + "\nA. Tăng\nB. Giảm"
        )[0]

        self.assertIn(
            table,
            content(q["question_content"]),
        )


if __name__ == "__main__":
    unittest.main()
