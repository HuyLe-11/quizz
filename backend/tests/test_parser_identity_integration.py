import copy
import unittest

from backend.engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
    identity_summary,
)

from backend.engine.parser_question_identity import (
    plan_question_identities,
)


FENCE = chr(96) * 3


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
    return parse_text_questions(
        normalize_option_layout(list(pages)),
        "identity",
    )


class QuestionIdentityIntegrationTests(unittest.TestCase):

    def test_unsectioned_document(self):
        questions = parse(
            mcq(1),
            mcq(2),
        )

        self.assertEqual(
            [q["composite_id"] for q in questions],
            [
                "identity_Q01",
                "identity_Q02",
            ],
        )

        self.assertEqual(
            [q["section_index"] for q in questions],
            [0, 0],
        )

        self.assertEqual(
            [q["question_index"] for q in questions],
            [1, 2],
        )

    def test_section_number_reset(self):
        questions = parse(
            "PHẦN I. Chọn một phương án.\n"
            + mcq(1)
            + "\n"
            + mcq(2)
            + "\nPHẦN II. Chọn một phương án.\n"
            + mcq(1)
            + "\n"
            + mcq(2)
        )

        self.assertEqual(
            [q["question_id"] for q in questions],
            [1, 2, 1, 2],
        )

        self.assertEqual(
            [
                q["source_question_number"]
                for q in questions
            ],
            [1, 2, 1, 2],
        )

        self.assertEqual(
            [q["section_index"] for q in questions],
            [1, 1, 2, 2],
        )

        self.assertEqual(
            [q["question_index"] for q in questions],
            [1, 2, 3, 4],
        )

        self.assertEqual(
            [q["composite_id"] for q in questions],
            [
                "identity_S01_Q01",
                "identity_S01_Q02",
                "identity_S02_Q01",
                "identity_S02_Q02",
            ],
        )

    def test_context_groups_share_section(self):
        questions = parse(
            "PHẦN I. Thí sinh trả lời từ câu 1 đến câu 4.\n"
            "Sử dụng thông tin sau cho câu 1 và câu 2: "
            "Dữ kiện nhóm ALPHA.\n"
            + short_question(1)
            + "\n"
            + short_question(2)
            + "\nSử dụng thông tin sau cho câu 3 và câu 4: "
            "Dữ kiện nhóm BETA.\n"
            + short_question(3)
            + "\n"
            + short_question(4)
        )

        self.assertEqual(
            len(questions),
            4,
        )

        self.assertEqual(
            [q["section_index"] for q in questions],
            [1, 1, 1, 1],
        )

        self.assertEqual(
            [q["composite_id"] for q in questions],
            [
                "identity_S01_Q01",
                "identity_S01_Q02",
                "identity_S01_Q03",
                "identity_S01_Q04",
            ],
        )

        for question in questions[:2]:
            self.assertIn(
                "ALPHA",
                question["shared_passage"],
            )

        for question in questions[2:]:
            self.assertIn(
                "BETA",
                question["shared_passage"],
            )

    def test_section_continues_across_pages(self):
        questions = parse(
            "PHẦN I. Chọn một phương án.\n"
            + mcq(1),

            mcq(2)
            + "\nPHẦN II. Chọn một phương án.\n"
            + mcq(1),
        )

        self.assertEqual(
            [q["section_index"] for q in questions],
            [1, 1, 2],
        )

        self.assertEqual(
            [q["page_number"] for q in questions],
            [1, 2, 2],
        )

    def test_duplicate_number_in_same_section(self):
        questions = parse(
            "PHẦN I. Chọn một phương án.\n"
            + mcq(1)
            + "\n"
            + mcq(1)
        )

        self.assertEqual(
            [q["composite_id"] for q in questions],
            [
                "identity_S01_Q01",
                "identity_S01_Q01_N02",
            ],
        )

        self.assertEqual(
            [
                q["source_number_occurrence"]
                for q in questions
            ],
            [1, 2],
        )

    def test_questions_before_numbered_section(self):
        questions = parse(
            mcq(1)
            + "\nPHẦN I. Chọn một phương án.\n"
            + mcq(1)
        )

        self.assertEqual(
            [q["section_index"] for q in questions],
            [0, 1],
        )

        self.assertEqual(
            [q["composite_id"] for q in questions],
            [
                "identity_Q01",
                "identity_S01_Q01",
            ],
        )

    def test_section_heading_inside_code(self):
        questions = parse(
            "PHẦN I. Chọn một phương án.\n"
            "Câu 1. Xét nội dung sau.\n"
            + FENCE
            + "\nPHẦN II. Không phải tiêu đề thật.\n"
            + FENCE
            + "\nA. Một\nB. Hai\n"
            + mcq(2)
        )

        self.assertEqual(
            len(questions),
            2,
        )

        self.assertEqual(
            [q["section_index"] for q in questions],
            [1, 1],
        )

    def test_zero_source_number(self):
        questions = parse(mcq(0))

        self.assertEqual(
            len(questions),
            1,
        )

        self.assertEqual(
            questions[0]["question_id"],
            0,
        )

        self.assertEqual(
            questions[0]["source_question_number"],
            0,
        )

        self.assertEqual(
            questions[0]["composite_id"],
            "identity_Q00",
        )

    def test_zero_number_requires_explicit_permission(self):
        questions = [{
            "question_id": 0,
            "composite_id": "identity_Q00",
        }]

        with self.assertRaises(ValueError):
            plan_question_identities(
                questions,
                [0],
            )

        result = plan_question_identities(
            questions,
            [0],
            allow_zero_source_number=True,
        )

        self.assertEqual(
            result[0]["composite_id"],
            "identity_Q00",
        )

    def test_identity_summary(self):
        questions = parse(
            "PHẦN I. Chọn một phương án.\n"
            + mcq(1)
            + "\n"
            + mcq(2)
            + "\nPHẦN II. Chọn một phương án.\n"
            + mcq(1)
        )

        self.assertEqual(
            identity_summary(questions),
            {
                "unique_composite_ids": 3,
                "duplicate_composite_ids": [],
                "section_counts": {
                    1: 2,
                    2: 1,
                },
            },
        )

    def test_upload_adapter_compatibility(self):
        from backend.network.main import (
            _assign_unique_question_ids,
        )

        questions = parse(
            "PHẦN I. Chọn một phương án.\n"
            + mcq(1)
            + "\n"
            + mcq(2)
            + "\nPHẦN II. Chọn một phương án.\n"
            + mcq(1)
        )

        original = copy.deepcopy(questions)

        _assign_unique_question_ids(questions)

        self.assertEqual(
            [q["question_id"] for q in questions],
            [1, 2, 3],
        )

        self.assertEqual(
            [
                q["source_question_number"]
                for q in questions
            ],
            [1, 2, 1],
        )

        self.assertEqual(
            [q["question_index"] for q in questions],
            [1, 2, 3],
        )

        self.assertEqual(
            [q["section_index"] for q in questions],
            [1, 1, 2],
        )

        self.assertEqual(
            len({
                q["composite_id"]
                for q in questions
            }),
            3,
        )

        for before, after in zip(
            original,
            questions,
        ):
            for key in (
                "question_content",
                "mcp_options",
                "page_number",
                "shared_passage",
                "section_instruction",
                "legacy_composite_id",
            ):
                self.assertEqual(
                    before[key],
                    after[key],
                )


if __name__ == "__main__":
    unittest.main()