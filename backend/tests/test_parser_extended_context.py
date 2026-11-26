import re
import unittest

from backend.engine.parser_context_heading import (
    expand_context_heading,
)


FENCE = chr(96) * 3

TABLE = (
    "<table>"
    "<tr><td>A</td><td>B</td></tr>"
    "<tr><td>10</td><td>20</td></tr>"
    "</table>"
)


def known_range(line):
    return bool(
        re.fullmatch(
            r"(?:Sử dụng thông tin sau cho câu|"
            r"Use the following information to answer questions)"
            r" [1-9][0-9]*-[1-9][0-9]*:",
            line,
        )
    )


def text_of(blocks):
    return "\n".join(
        block["value"]
        for block in blocks
    )


def mcq(number):
    return (
        f"Câu {number}. Chọn giá trị phù hợp.\n"
        "A. Một\n"
        "B. Hai\n"
        "C. Ba\n"
        "D. Bốn"
    )


def short_question(number):
    return (
        f"Câu {number}. Tính giá trị yêu cầu."
    )


def parse(*pages):
    from backend.engine.parser_pipeline import (
        normalize_option_layout,
        parse_text_questions,
    )

    return parse_text_questions(
        normalize_option_layout(
            list(pages)
        ),
        "context",
    )


class HeadingRecognitionTests(unittest.TestCase):

    def test_coordinated_inline(self):
        line = (
            "Sử dụng các thông tin sau cho câu 1 "
            "và câu 2: Dữ kiện: 27 vòng."
        )

        self.assertEqual(
            expand_context_heading(
                line,
                known_range,
            ),
            [
                "Sử dụng thông tin sau cho câu 1-2:",
                "Dữ kiện: 27 vòng.",
            ],
        )

    def test_numbered_range(self):
        line = (
            "Sử dụng thông tin cho dưới đây "
            "để trả lời các câu số 16–17:"
        )

        self.assertEqual(
            expand_context_heading(
                line,
                known_range,
            ),
            [
                "Sử dụng thông tin sau cho câu 16-17:",
            ],
        )

    def test_verbal_range(self):
        line = (
            "Dựa vào dữ kiện sau để trả lời "
            "câu 3 đến câu 5: Nội dung."
        )

        self.assertEqual(
            expand_context_heading(
                line,
                known_range,
            ),
            [
                "Sử dụng thông tin sau cho câu 3-5:",
                "Nội dung.",
            ],
        )

    def test_english(self):
        line = (
            "Use the following information "
            "to answer questions 3 and 4: "
            "A table follows."
        )

        self.assertEqual(
            expand_context_heading(
                line,
                known_range,
            ),
            [
                "Use the following information "
                "to answer questions 3-4:",
                "A table follows.",
            ],
        )

    def test_nonconsecutive_conjunction(self):
        line = (
            "Sử dụng thông tin sau cho câu 1 "
            "và câu 3: Dữ kiện."
        )

        self.assertEqual(
            expand_context_heading(
                line,
                known_range,
            ),
            [line],
        )

    def test_invalid_ranges(self):
        for span in (
            "3-1",
            "2-2",
            "0-1",
        ):
            with self.subTest(span=span):
                line = (
                    f"Sử dụng thông tin sau "
                    f"cho câu {span}: Dữ kiện."
                )

                self.assertEqual(
                    expand_context_heading(
                        line,
                        known_range,
                    ),
                    [line],
                )

    def test_not_directive(self):
        line = (
            "Câu 1. So sánh câu 2 "
            "và câu 3: nội dung."
        )

        self.assertEqual(
            expand_context_heading(
                line,
                known_range,
            ),
            [line],
        )

    def test_no_compatible_heading(self):
        line = (
            "Sử dụng thông tin sau cho câu 1 "
            "và câu 2: Dữ kiện."
        )

        self.assertEqual(
            expand_context_heading(
                line,
                lambda _: False,
            ),
            [line],
        )

    def test_existing_heading_unchanged(self):
        line = (
            "Sử dụng thông tin sau cho câu 1-2:"
        )

        self.assertEqual(
            expand_context_heading(
                line,
                known_range,
            ),
            [line],
        )

    def test_body_unchanged(self):
        body = (
            "<table><tr><td>"
            "$ x^2 $"
            "</td></tr></table>"
        )

        line = (
            "Sử dụng thông tin sau cho câu 1 "
            "và câu 2: "
            + body
        )

        self.assertEqual(
            expand_context_heading(
                line,
                known_range,
            )[1],
            body,
        )


class ExtendedContextIntegrationTests(unittest.TestCase):

    def test_three_sequential_short_answer_groups(self):
        page = "\n\n".join([
            "PHẦN III. Thí sinh trả lời từ câu 1 đến câu 6.",

            "Sử dụng các thông tin sau cho câu 1 "
            "và câu 2: Dữ kiện nhóm ALPHA.",

            short_question(1),
            short_question(2),

            "Sử dụng các thông tin sau cho câu 3 "
            "và câu 4: Dữ kiện nhóm BETA.",

            short_question(3),
            short_question(4),

            "Sử dụng các thông tin sau cho câu 5 "
            "và câu 6: Dữ kiện nhóm GAMMA.",

            short_question(5),
            short_question(6),
        ])

        questions = parse(page)

        self.assertEqual(
            [
                q["question_id"]
                for q in questions
            ],
            list(range(1, 7)),
        )

        for index, question in enumerate(questions):
            expected = (
                "ALPHA",
                "BETA",
                "GAMMA",
            )[index // 2]

            self.assertIn(
                expected,
                question["shared_passage"],
            )

            self.assertEqual(
                question["type"],
                "fill_in",
            )

            stem = text_of(
                question["question_content"]
            )

            for name in (
                "ALPHA",
                "BETA",
                "GAMMA",
            ):
                self.assertNotIn(name, stem)

                if name != expected:
                    self.assertNotIn(
                        name,
                        question["shared_passage"],
                    )

    def test_context_does_not_leak_into_previous_option(self):
        questions = parse(
            mcq(15),

            "Sử dụng thông tin cho dưới đây để trả lời "
            "các câu số 16-17:\n"
            "Dữ kiện chung UNIQUE_CONTEXT.\n"
            + mcq(16)
            + "\n"
            + mcq(17)
            + "\n"
            + mcq(18),
        )

        self.assertEqual(
            [
                q["question_id"]
                for q in questions
            ],
            [15, 16, 17, 18],
        )

        self.assertEqual(
            text_of(
                questions[0]["mcp_options"][-1]["content"]
            ),
            "Bốn",
        )

        self.assertFalse(
            questions[0]["shared_passage"]
        )

        self.assertIn(
            "UNIQUE_CONTEXT",
            questions[1]["shared_passage"],
        )

        self.assertEqual(
            questions[1]["shared_passage"],
            questions[2]["shared_passage"],
        )

        self.assertFalse(
            questions[3]["shared_passage"]
        )

    def test_shared_table_across_pages(self):
        questions = parse(
            "Sử dụng thông tin sau cho câu 1 "
            "và câu 2: "
            + TABLE,

            mcq(1)
            + "\n"
            + mcq(2),
        )

        self.assertEqual(
            len(questions),
            2,
        )

        for question in questions:
            self.assertIn(
                TABLE,
                question["shared_passage"],
            )

            self.assertEqual(
                question["page_number"],
                2,
            )

            self.assertEqual(
                len(question["mcp_options"]),
                4,
            )

            self.assertNotIn(
                "QUIZPDFTABLETOKEN",
                question["shared_passage"],
            )

    def test_context_does_not_cross_section_reset(self):
        questions = parse(
            "PHẦN I. Chọn một phương án.\n"
            "Sử dụng thông tin sau cho câu 1 "
            "và câu 2: Dữ kiện nhóm ALPHA.\n"
            + mcq(1)
            + "\n"
            + mcq(2)
            + "\nPHẦN II. Chọn một phương án.\n"
            + mcq(1)
            + "\n"
            + mcq(2),
        )

        self.assertEqual(
            len(questions),
            4,
        )

        for question in questions[:2]:
            self.assertIn(
                "ALPHA",
                question["shared_passage"],
            )

        for question in questions[2:]:
            self.assertFalse(
                question["shared_passage"]
            )

    def test_context_inside_code_is_not_expanded(self):
        from backend.engine.parser_markup import (
            prepare_markup,
        )

        line = (
            "Sử dụng thông tin sau cho câu 1 "
            "và câu 2: Dữ kiện."
        )

        page = (
            FENCE
            + "\n"
            + line
            + "\n"
            + FENCE
        )

        plan = prepare_markup(
            [page],
            lambda _: False,
        )

        self.assertEqual(
            plan.pages,
            [page],
        )


if __name__ == "__main__":
    unittest.main()