import unittest

from backend.engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)

from backend.engine.parser_structure_review import (
    review_question_structure,
)


def parse(*pages):

    return parse_text_questions(
        normalize_option_layout(
            list(pages)
        ),
        "layout",
    )


def options(q):

    return [
        (
            o["label"],
            "\n".join(
                b["value"]
                for b in o["content"]
            ),
        )
        for o in q["mcp_options"]
    ]


class OptionLayoutTests(unittest.TestCase):

    def test_fullwidth_inline(self):

        q = parse(
            "Câu 1. Chọn giá trị.\n"
            "Ａ．Một Ｂ．Hai Ｃ．Ba Ｄ．Bốn"
        )[0]

        self.assertEqual(
            options(q),
            list(
                zip(
                    "ABCD",
                    ["Một", "Hai", "Ba", "Bốn"],
                )
            ),
        )

    def test_fullwidth_parentheses(self):

        q = parse(
            "Câu 1. Chọn giá trị.\n"
            "（Ａ）Một （Ｂ）Hai"
        )[0]

        self.assertEqual(
            options(q),
            [
                ("A", "Một"),
                ("B", "Hai"),
            ],
        )

    def test_comma_run(self):

        q = parse(
            "Câu 1. Chọn giá trị.\n"
            "A, Một\n"
            "B, Hai"
        )[0]

        self.assertEqual(
            options(q),
            [
                ("A", "Một"),
                ("B", "Hai"),
            ],
        )

    def test_mixed_runs(self):

        q = parse(
            "Câu 1. Chọn giá trị.\n"
            "A. Một B. Hai\n"
            "C， Ba\n"
            "D, Bốn"
        )[0]

        self.assertEqual(
            options(q),
            list(
                zip(
                    "ABCD",
                    ["Một", "Hai", "Ba", "Bốn"],
                )
            ),
        )

        self.assertTrue(
            all(
                not o["is_correct"]
                for o in q["mcp_options"]
            )
        )

    def test_wrapped_final_label(self):

        q = parse(
            "Câu 1. Chọn giá trị.\n"
            "A. Một B. Hai C.\n"
            "Ba\n"
            "D. Bốn"
        )[0]

        self.assertEqual(
            options(q),
            list(
                zip(
                    "ABCD",
                    ["Một", "Hai", "Ba", "Bốn"],
                )
            ),
        )

    def test_empty_label_review(self):

        q = parse(
            "Câu 1. Chọn giá trị.\n"
            "A. Một B. Hai C."
        )[0]

        self.assertEqual(
            options(q),
            [
                ("A", "Một"),
                ("B", "Hai"),
                ("C", ""),
            ],
        )

        review = review_question_structure(
            [q]
        )

        self.assertIn(
            "choice_content_empty",
            review["review_items"][0]["issue_codes"],
        )

        self.assertTrue(
            q["requires_source_image"]
        )

    def test_isolated_and_nonconsecutive_comma_unchanged(self):

        for s in (
            "A, dữ kiện",
            "A, Một\nC, Ba",
            "B, Hai\nC, Ba",
        ):

            page = (
                "Câu 1. Xét dữ kiện.\n" + s
            )

            with self.subTest(s=s):

                self.assertEqual(
                    normalize_option_layout(
                        [page]
                    ),
                    [page],
                )

    def test_metadata_and_code_unchanged(self):

        pages = [
            "A, tên\n"
            "B, lớp\n"
            "Câu 1. Đọc mã:\n"
            "```text\n"
            "Ａ．Một Ｂ．Hai",

            "A, x\n"
            "B, y\n"
            "```\n"
            "A. Một\n"
            "B. Hai",
        ]

        self.assertEqual(
            normalize_option_layout(
                pages
            ),
            pages,
        )

    def test_cross_page_wrapped_label(self):

        pages = [
            "Câu 1. Chọn giá trị.\n"
            "A. Một B. Hai C.",

            "Ba\n"
            "D. Bốn\n"
            "Câu 2. Điền vào chỗ trống: ____",
        ]

        qs = parse(*pages)

        self.assertEqual(
            [
                q["page_number"]
                for q in qs
            ],
            [1, 2],
        )

        self.assertEqual(
            options(qs[0]),
            list(
                zip(
                    "ABCD",
                    ["Một", "Hai", "Ba", "Bốn"],
                )
            ),
        )

    def test_idempotence_and_content(self):

        pages = [
            "Câu 1. Chọn giá trị.\n"
            "Ａ．H₂O Ｂ．$2^3$\n"
            "C, 5 m/s\n"
            "D, Na⁺"
        ]

        normalized = normalize_option_layout(
            pages
        )

        self.assertEqual(
            normalize_option_layout(
                normalized
            ),
            normalized,
        )

        self.assertEqual(
            options(
                parse(*pages)[0]
            ),
            list(
                zip(
                    "ABCD",
                    [
                        "H₂O",
                        "$2^3$",
                        "5 m/s",
                        "Na⁺",
                    ],
                )
            ),
        )

    def test_empty_internal_part_not_normalized(self):

        page = (
            "Câu 1. Chọn giá trị.\n"
            "A. Một B. C. Ba"
        )

        self.assertEqual(
            normalize_option_layout(
                [page]
            ),
            [page],
        )


if __name__ == "__main__":
    unittest.main()
