import copy
import hashlib
import json
import unittest
from unittest.mock import patch

import pymupdf

from backend.engine.parser_native_evidence import (
    build_native_evidence,
    _bbox,
    _char_issues,
)

from backend.parser_native_evidence_benchmark import (
    analyse_report,
)


def sample(
    text="Example 123",
    rotation=0,
    crop=False,
):
    with pymupdf.open() as doc:
        page = doc.new_page(
            width=300,
            height=400,
        )

        if text:
            page.insert_text(
                (60, 90),
                text,
            )

        else:
            page.draw_rect(
                pymupdf.Rect(
                    40, 40, 80, 80
                )
            )

        if crop:
            page.set_cropbox(
                pymupdf.Rect(
                    20, 30, 280, 370
                )
            )

        page.set_rotation(rotation)

        return doc.tobytes()


def fixture():
    pdf = sample()

    raw = ["Example 123"]

    meta = {
        "filename": "example.pdf",

        "source_sha256": hashlib.sha256(
            pdf
        ).hexdigest(),

        "raw_ocr_sha256": hashlib.sha256(
            json.dumps(
                raw,

                ensure_ascii=False,

                separators=(",", ":"),
            ).encode()
        ).hexdigest(),
    }

    baseline = dict(
        meta,

        scope="saved_ocr_pdf_parser_only",

        pdf_pages=1,

        raw_page_texts=raw,

        normalized_page_texts=list(raw),

        questions=[{}],
    )

    rich = dict(
        meta,

        scope="saved_rich_content_analysis_only",

        total_questions=1,

        total_blocks=1,

        total_cell_blocks=0,

        total_fields=1,

        round_trip_verified_fields=1,

        rich_report={
            "total_input_blocks": 1,
        },

        content_replay_identical=True,

        formula_replay_identical=True,

        table_replay_identical=True,

        media_replay_identical=True,
    )

    return pdf, baseline, rich


class NativeEvidenceTests(unittest.TestCase):

    def test_basic_text(self):
        r = build_native_evidence(
            sample()
        )

        p = r["pages"][0]

        self.assertEqual(
            p["status"],

            "native_text_present",
        )

        self.assertEqual(
            p["lines"][0]["text"],

            "Example 123",
        )

        self.assertEqual(
            r["counts"]["codepoints"],

            11,
        )

    def test_offsets_and_identity(self):
        r = build_native_evidence(
            sample()
        )

        ids = set()

        for p in r["pages"]:
            for line in p["lines"]:
                cursor = 0

                for span in line["spans"]:
                    self.assertEqual(
                        span["start_offset"],

                        cursor,
                    )

                    for c in span["chars"]:
                        self.assertNotIn(
                            c["char_id"],

                            ids,
                        )

                        ids.add(c["char_id"])

                        self.assertEqual(
                            c["start_offset"],

                            cursor,
                        )

                        self.assertEqual(
                            line["text"][
                                cursor:c["end_offset"]
                            ],

                            c["text"],
                        )

                        cursor = c["end_offset"]

                    self.assertEqual(
                        span["end_offset"],

                        cursor,
                    )

                self.assertEqual(
                    cursor,

                    len(line["text"]),
                )

    def test_multiple_spans(self):
        with pymupdf.open() as doc:
            p = doc.new_page()

            p.insert_text(
                (50, 80),

                "ABC",

                fontname="helv",
            )

            p.insert_text(
                (75, 80),

                "DEF",

                fontname="hebo",
            )

            pdf = doc.tobytes()

        r = build_native_evidence(pdf)

        spans = [
            s

            for l in r["pages"][0]["lines"]

            for s in l["spans"]
        ]

        self.assertGreaterEqual(
            len({
                s["font"]
                for s in spans
            }),

            2,
        )

        self.assertTrue(
            all(
                s["size"] > 0
                for s in spans
            )
        )

    def test_no_native_text(self):
        r = build_native_evidence(
            sample("")
        )

        self.assertEqual(
            r["page_statuses"],

            {"no_native_text": 1},
        )

        self.assertEqual(
            r["pages"][0]["lines"],

            [],
        )

    def test_rotated_crop(self):
        p = build_native_evidence(
            sample(
                rotation=90,
                crop=True,
            )
        )["pages"][0]

        self.assertEqual(
            p["rotation"],

            90,
        )

        self.assertEqual(
            p["rotated_rect"],

            [0, 0, 340, 260],
        )

        self.assertEqual(
            p["unrotated_rect"],

            [0, 0, 260, 340],
        )

        box = pymupdf.Rect(
            p["lines"][0]["bbox"]
        )

        roundtrip = (
            box

            * pymupdf.Matrix(
                p["rotation_matrix"]
            )

            * pymupdf.Matrix(
                p["derotation_matrix"]
            )
        )

        for a, b in zip(box, roundtrip):
            self.assertAlmostEqual(
                a,
                b,
                places=4,
            )

    def test_character_warnings(self):
        self.assertEqual(
            _char_issues(
                "\ufffd\ue000\x01"
            ),

            [
                "private_use_character",

                "replacement_character",

                "unexpected_control_character",
            ],
        )

        self.assertEqual(
            _char_issues("H₂O\t"),

            [],
        )

    def test_invalid_geometry(self):
        for value in (
            [0, 0, float("nan"), 1],

            [2, 0, 1, 1],

            [0, 0],
        ):
            with self.assertRaises(ValueError):
                _bbox(value)

    def test_deterministic_json(self):
        pdf = sample()

        r = build_native_evidence(pdf)

        self.assertEqual(
            r,

            build_native_evidence(pdf),
        )

        self.assertEqual(
            r,

            json.loads(
                json.dumps(
                    r,

                    allow_nan=False,
                )
            ),
        )

    def test_no_ocr_call(self):
        with patch.object(
            pymupdf.Page,

            "get_textpage_ocr",

            side_effect=AssertionError(
                "OCR prohibited"
            ),
        ):
            build_native_evidence(
                sample()
            )

    def test_report_no_mutation(self):
        args = fixture()

        original = copy.deepcopy(args)

        r = analyse_report(*args)

        self.assertEqual(
            args,

            original,
        )

        self.assertEqual(
            r["corrections_applied"],

            0,
        )

        self.assertFalse(
            r["prior_engine_replay_performed"]
        )

    def test_pdf_hash_mismatch(self):
        pdf, b, r = fixture()

        with self.assertRaisesRegex(
            ValueError,

            "PDF checksum",
        ):
            analyse_report(
                pdf + b" ",

                b,

                r,
            )

    def test_raw_hash_mismatch(self):
        pdf, b, r = fixture()

        b["raw_page_texts"][0] += "x"

        with self.assertRaisesRegex(
            ValueError,

            "Raw OCR checksum",
        ):
            analyse_report(
                pdf,

                b,

                r,
            )

    def test_page_count_mismatch(self):
        pdf, b, r = fixture()

        b["pdf_pages"] = 2

        with self.assertRaisesRegex(
            ValueError,

            "Saved page count",
        ):
            analyse_report(
                pdf,

                b,

                r,
            )

    def test_prior_regression_failed(self):
        pdf, b, r = fixture()

        r["media_replay_identical"] = False

        with self.assertRaisesRegex(
            ValueError,

            "Prior regression",
        ):
            analyse_report(
                pdf,

                b,

                r,
            )

    def test_coverage_mismatch(self):
        pdf, b, r = fixture()

        r["rich_report"][
            "total_input_blocks"
        ] = 2

        with self.assertRaisesRegex(
            ValueError,

            "Prior coverage",
        ):
            analyse_report(
                pdf,

                b,

                r,
            )


if __name__ == "__main__":
    unittest.main()