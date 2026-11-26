import unittest

from backend.engine.ocr_option_recovery import (
    recover_four_options,
)

from backend.engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)

from backend.engine.quiz_parser import (
    parse_questions_by_pages,
)

from backend.engine.parser_structure_review import (
    review_question_structure,
)


def text(blocks):

    return "\n".join(
        b["value"]
        for b in blocks
    )


def options(q):

    return [
        (
            o["label"],
            text(o["content"]),
        )
        for o in q["mcp_options"]
    ]


def parse(page):

    return parse_text_questions(
        normalize_option_layout([page]),
        "inline",
    )


class InlineStructureTests(unittest.TestCase):

    def assert_question(
        self,
        q,
        prompt,
        choices,
    ):

        self.assertEqual(
            text(q["question_content"]),
            prompt,
        )

        self.assertEqual(
            options(q),
            choices,
        )

        self.assertTrue(
            all(
                not o["is_correct"]
                for o in q["mcp_options"]
            )
        )

    def test_balanced_inline_math(self):

        for formula in (
            "$A. x B. y$",
            "$$A. x B. y$$",
            r"\(A. x B. y\)",
            r"\[A. x B. y\]",
        ):

            with self.subTest(formula=formula):

                prompt = (
                    "Xét biểu thức " + formula + "."
                )

                page = (
                    "Câu 1. " + prompt
                    + "\nA. 1\nB. 2"
                )

                for qs in (
                    parse(page),
                    parse_questions_by_pages(
                        [page],
                        "direct",
                    ),
                ):

                    self.assert_question(
                        qs[0],
                        prompt,
                        [
                            ("A", "1"),
                            ("B", "2"),
                        ],
                    )

    def test_inline_code(self):

        for code in (
            "`A. x B. y`",
            "`` A. `x` B. y ``",
        ):

            prompt = "Xét mã " + code + "."

            page = (
                "Câu 1. " + prompt
                + "\nA. 1\nB. 2"
            )

            with self.subTest(code=code):

                self.assert_question(
                    parse(page)[0],
                    prompt,
                    [
                        ("A", "1"),
                        ("B", "2"),
                    ],
                )

    def test_protected_markers_in_real_inline_choices(self):

        page = (
            "Câu 1. Chọn biểu thức.\n"
            "A. $A. x B. y$ B. `A. x B. y`"
        )

        self.assert_question(
            parse(page)[0],
            "Chọn biểu thức.",
            [
                ("A", "$A. x B. y$"),
                ("B", "`A. x B. y`"),
            ],
        )

    def test_header_competing_run(self):

        prompt = (
            "Nội dung A. thứ nhất B. thứ hai."
        )

        for choices in (
            "A. 1\nB. 2",
            "A. 1 B. 2",
            "Ａ．1 Ｂ．2",
        ):

            page = (
                "Câu 1. " + prompt
                + "\n" + choices
            )

            with self.subTest(choices=choices):

                q = parse(page)[0]

                self.assert_question(
                    q,
                    prompt,
                    [
                        ("A", "1"),
                        ("B", "2"),
                    ],
                )

                self.assertTrue(
                    q["parse_fallback"]
                )

                self.assertTrue(
                    q["requires_source_image"]
                )

                self.assertIn(
                    "phân tách",
                    q["parser_warning"],
                )

                self.assertEqual(
                    review_question_structure([q])[
                        "review_summary"
                    ]["needs_review"],
                    1,
                )

    def test_empty_reference_marker_in_prompt(self):

        prompt = (
            "Cho hai điểm A. B. nằm trên đường thẳng."
        )

        q = parse(
            "Câu 1. " + prompt
            + "\nA. 1\nB. 2"
        )[0]

        self.assert_question(
            q,
            prompt,
            [
                ("A", "1"),
                ("B", "2"),
            ],
        )

    def test_body_competing_run(self):

        prompt = (
            "Xét dữ kiện:\n"
            "Nội dung A. thứ nhất B. thứ hai."
        )

        q = parse(
            "Câu 1. " + prompt
            + "\nA. 1\nB. 2"
        )[0]

        self.assert_question(
            q,
            prompt,
            [
                ("A", "1"),
                ("B", "2"),
            ],
        )

        self.assertTrue(
            q["requires_source_image"]
        )

    def test_next_question_is_not_evidence(self):

        page = (
            "Câu 1. Chọn giá trị. A. Một B. Hai\n"
            "Câu 2. Chọn giá trị.\n"
            "A. 1\nB. 2"
        )

        qs = parse(page)

        self.assertEqual(
            len(qs),
            2,
        )

        self.assert_question(
            qs[0],
            "Chọn giá trị.",
            [
                ("A", "Một"),
                ("B", "Hai"),
            ],
        )

        self.assertIsNone(
            qs[0]["parser_warning"]
        )

    def test_fenced_block_not_competing_evidence(self):

        page = (
            "Câu 1. Chọn giá trị. A. Một B. Hai\n"
            "```text\n"
            "A. 1\n"
            "B. 2\n"
            "```"
        )

        q = parse(page)[0]

        self.assertEqual(
            text(q["question_content"]),
            "Chọn giá trị.",
        )

        self.assertEqual(
            [
                o["label"]
                for o in q["mcp_options"]
            ],
            ["A", "B"],
        )

        self.assertIsNone(
            q["parser_warning"]
        )

    def test_no_invented_labels_in_protected_text(self):

        prompt = (
            "Trả lời ngắn: `A. x B. y`"
        )

        q = parse(
            "Câu 1. " + prompt
        )[0]

        self.assert_question(
            q,
            prompt,
            [],
        )

        self.assertEqual(
            q["type"],
            "fill_in",
        )

    def test_legacy_recovery_respects_multi_backticks(self):

        row = (
            "A. `` A. x B. y `` "
            "B. 2 C. 3 D. 4"
        )

        recovered = recover_four_options(row)

        self.assertIsNotNone(recovered)

        self.assertEqual(
            [
                c["text"]
                for c in recovered[1]
            ],
            [
                "`` A. x B. y ``",
                "2",
                "3",
                "4",
            ],
        )

    def test_legacy_missing_marker_repair_kept(self):

        row = (
            r"A. $\underline{x}$ "
            r"B $\underline{y}$ "
            r"C. $\underline{z}$ "
            r"D. $\underline{t}$"
        )

        result = recover_four_options(row)

        self.assertIsNotNone(result)

        self.assertEqual(
            [
                c["label"]
                for c in result[1]
            ],
            list("ABCD"),
        )

    def test_normalization_idempotence(self):

        page = (
            "Câu 1. Nội dung A. thứ nhất B. thứ hai.\n"
            "A. $A. x B. y$ B. 2"
        )

        normalized = normalize_option_layout(
            [page]
        )

        self.assertEqual(
            normalize_option_layout(normalized),
            normalized,
        )

        self.assert_question(
            parse(page)[0],
            "Nội dung A. thứ nhất B. thứ hai.",
            [
                ("A", "$A. x B. y$"),
                ("B", "2"),
            ],
        )


if __name__ == "__main__":
    unittest.main()