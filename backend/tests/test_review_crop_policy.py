import copy
import unittest

from backend.engine.review_crop_policy import (
    can_defer_review_crop,
    defer_review_crops,
)


class TestReviewCropPolicy(unittest.TestCase):
    def setUp(self):
        self.exam = {
            "id": "exam-1",
            "extra": {
                "inline_media_v1": {},
            },
        }

        self.path = "exam-1/question-q1.png"

        self.question = {
            "id": "q1",
            "type": "mcp",
            "question_id": 1,
            "page_number": 1,
            "question_content": [
                {
                    "type": "text",
                    "value": "Choose the correct answer.",
                },
            ],
            "mcp_options": [
                {
                    "label": label,
                    "content": [
                        {
                            "type": "text",
                            "value": f"Answer {label}",
                        },
                    ],
                }
                for label in "ABCD"
            ],
            "asset": {
                "image_path": self.path,
                "crop_status": "success",
                "page_number": 1,
            },
        }

        self.projected = {
            "type": "mcp",
            "response_mode": "legacy",
            "question": "Choose the correct answer.",
            "options": [
                {
                    "label": label,
                    "content": f"Answer {label}",
                }
                for label in "ABCD"
            ],
        }

        self.images = {
            self.path: b"source-image",
        }

    def check_policy(self, **kwargs):
        return can_defer_review_crop(
            self.question,
            self.projected,
            {},
            self.images,
            **kwargs,
        )

    def test_complete_question_can_defer(self):
        self.assertTrue(self.check_policy())

    def test_parse_fallback_must_keep_crop(self):
        self.question["parse_fallback"] = True

        self.assertFalse(self.check_policy())

    def test_explicit_source_requirement_must_keep_crop(self):
        self.question["requires_source_image"] = True

        self.assertFalse(self.check_policy())

    def test_formula_review_must_keep_crop(self):
        self.projected["formula_review"] = [
            {"reason": "formula_needs_review"}
        ]

        self.assertFalse(self.check_policy())

    def test_review_mode_must_keep_crop(self):
        self.projected["response_mode"] = "review"

        self.assertFalse(self.check_policy())

    def test_true_false_kept_conservatively(self):
        self.projected["response_mode"] = "true_false"

        self.assertFalse(self.check_policy())

    def test_missing_option_must_keep_crop(self):
        self.projected["options"][1]["content"] = ""

        self.assertFalse(self.check_policy())

    def test_invalid_labels_must_keep_crop(self):
        self.projected["options"][2]["label"] = "B"

        self.assertFalse(self.check_policy())

    def test_format_dependent_question_must_keep_crop(self):
        self.projected["question"] = (
            "Choose the word with the underlined part."
        )

        self.assertFalse(self.check_policy())

    def test_shared_passage_kept_conservatively(self):
        self.question["shared_passage"] = "Read the passage."

        self.assertFalse(self.check_policy())

    def test_missing_inline_image_must_keep_crop(self):
        self.projected["question"] += '<img src="graph.png">'

        self.assertFalse(self.check_policy())

    def test_verified_inline_media_can_defer(self):
        markup = '<img src="graph.png">'

        self.question["requires_source_image"] = True
        self.question["question_content"][0]["value"] += markup
        self.projected["question"] += markup

        inline_path = "exam-1/question-media-graph.png"

        self.images[inline_path] = b"graph"

        self.assertTrue(
            can_defer_review_crop(
                self.question,
                self.projected,
                {"graph.png": inline_path},
                self.images,
                auto_media_only=True,
            )
        )

    def test_defer_does_not_change_question_content(self):
        before = copy.deepcopy(self.question)

        result = defer_review_crops(
            self.exam,
            [self.question],
            self.images,
            lambda question, exam: (
                self.projected,
                {},
            ),
        )

        self.assertEqual(result["deferred"], 1)
        self.assertEqual(result["images_after"], 0)

        self.assertEqual(
            self.question["asset"]["crop_status"],
            "not_created",
        )

        self.assertIsNone(
            self.question["asset"]["image_path"]
        )

        for key, value in before.items():
            if key != "asset":
                self.assertEqual(self.question[key], value)

    def test_inline_asset_is_never_removed(self):
        self.exam["extra"]["inline_media_v1"] = {
            "q1": {
                "assets": {
                    "graph.png": {
                        "image_path": self.path,
                    },
                },
            },
        }

        result = defer_review_crops(
            self.exam,
            [self.question],
            self.images,
            lambda question, exam: (
                self.projected,
                {},
            ),
        )

        self.assertEqual(result["deferred"], 0)
        self.assertIn(self.path, self.images)

    def test_projection_error_keeps_crop(self):
        def broken_projection(question, exam):
            raise ValueError("Invalid projection")

        result = defer_review_crops(
            self.exam,
            [self.question],
            self.images,
            broken_projection,
        )

        self.assertEqual(result["deferred"], 0)
        self.assertIn(self.path, self.images)


if __name__ == "__main__":
    unittest.main()
