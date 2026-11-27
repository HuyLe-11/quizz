import copy
import unittest

from backend.engine.parser_content_blocks import (
    tokenize_content,
)

from backend.engine.parser_table_content import (
    analyse_table,
)

from backend.engine.parser_media_content import (
    parse_media,
    filename_geometry,
    build_media_report,
)

from backend.parser_media_content_benchmark import (
    analyse_report,
)

from backend.parser_table_content_benchmark import (
    analyse_report as table_report,
)

from backend.tests.test_parser_table_content import (
    fixture,
)

PATH = "imgs/img_in_image_box_1_2_30_40.jpg"

IMG = (
    f'<img src="{PATH}" '
    'alt="Image" width="20%" />'
)

DOC = "document-a"


def field(
    source=IMG,
    owner="q:1",
    scope="question_content",
):
    return {
        "owner_id": owner,

        "scope": scope,

        "blocks": tokenize_content(
            source,
            owner,
        ),
    }


def report(
    raw,
    normalized,
    fields,
    tables=(),
    document=DOC,
):
    return build_media_report(
        document,
        raw,
        normalized,
        fields,
        tables,
    )


class MediaContentTests(unittest.TestCase):

    def test_html_wrapper(self):
        p = parse_media(
            '<div style="text-align:center">'
            + IMG
            + "</div>"
        )

        self.assertTrue(p["matchable"])

        self.assertEqual(
            p["source_path"],
            PATH,
        )

        self.assertIn(
            ["width", "20%"],
            p["attributes"],
        )

    def test_markdown(self):
        p = parse_media(
            f"![figure]({PATH})"
        )

        self.assertEqual(
            p["format"],
            "markdown",
        )

        self.assertEqual(
            p["source_path"],
            PATH,
        )

        self.assertTrue(
            p["matchable"]
        )

    def test_unsafe_or_unsupported_paths(self):
        for path in (
            "../a.png",
            "/a.png",
            "https://x/a.png",
            "C:/a.png",
            "imgs/%2e%2e/a.png",
            "imgs//a.png",
            r"imgs\a.png",
        ):
            with self.subTest(path=path):
                self.assertFalse(
                    parse_media(
                        f'<img src="{path}">'
                    )["matchable"]
                )

    def test_ambiguous_markup(self):
        for source in (
            "<img>",
            '<img src="a" src="b">',
            IMG + IMG,
        ):
            self.assertFalse(
                parse_media(source)[
                    "matchable"
                ]
            )

    def test_geometry(self):
        for kind in (
            "image",
            "chart",
            "diagram",
        ):
            p = PATH.replace(
                "_image_",
                f"_{kind}_",
            )

            k, g, issues = (
                filename_geometry(p)
            )

            self.assertEqual(
                k,
                kind,
            )

            self.assertEqual(
                g["bbox"],
                [1, 2, 30, 40],
            )

            self.assertFalse(
                g["verified"]
            )

            self.assertEqual(
                g["coordinate_space"],
                "unverified",
            )

            self.assertFalse(issues)

    def test_bad_geometry(self):
        for p in (
            "a.png",
            "img_in_chart_box_30_2_1_40.jpg",
        ):
            _, g, issues = (
                filename_geometry(p)
            )

            self.assertIsNone(
                g["bbox"]
            )

            self.assertTrue(issues)

    def test_exact_source_and_offsets(self):
        s = (
            "Tiếng Việt 😀\n"
            + IMG
            + "\nend"
        )

        r = report(
            [s],
            [s],
            [field()],
        )

        a = r["assets"][0]

        o = a["raw_occurrences"][0]

        self.assertEqual(
            s[
                o["start_offset"]:
                o["end_offset"]
            ],
            IMG,
        )

        self.assertEqual(
            r["reference_statuses"],
            {"source_matched": 1},
        )

        self.assertEqual(
            r["references"][0]["asset_id"],
            a["asset_id"],
        )

        self.assertFalse(
            r["references"][0][
                "ownership_verified"
            ]
        )

    def test_shared_reference(self):
        r = report(
            [IMG],
            [IMG],
            [
                field(
                    owner="q1",
                    scope="shared_passage",
                ),

                field(
                    owner="q2",
                    scope="shared_passage",
                ),
            ],
        )

        self.assertEqual(
            (
                r["total_assets"],
                r["total_references"],
                r["shared_assets"],
            ),

            (1, 2, 1),
        )

        self.assertEqual(
            r["assets"][0]["reference_count"],
            2,
        )

    def test_same_path_different_pages(self):
        r = report(
            [IMG, IMG],
            [IMG, IMG],
            [field()],
        )

        self.assertEqual(
            r["total_assets"],
            2,
        )

        ref = r["references"][0]

        self.assertIsNone(
            ref["asset_id"]
        )

        self.assertEqual(
            ref["source_status"],
            "ambiguous_source_page",
        )

        self.assertEqual(
            len(ref["candidate_asset_ids"]),
            2,
        )

    def test_same_page_repeated_source(self):
        r = report(
            [IMG + IMG],
            [IMG + IMG],
            [field()],
        )

        self.assertEqual(
            r["total_assets"],
            1,
        )

        self.assertEqual(
            r["reference_statuses"],
            {"repeated_source_occurrence": 1},
        )

        self.assertTrue(
            r["references"][0][
                "requires_review"
            ]
        )

    def test_document_scope(self):
        a = report(
            [IMG],
            [IMG],
            [],
            document="a",
        )["assets"][0]

        b = report(
            [IMG],
            [IMG],
            [],
            document="b",
        )["assets"][0]

        self.assertNotEqual(
            a["asset_id"],
            b["asset_id"],
        )

    def test_source_layer_disagreement(self):
        for raw, norm, expected in (
            ([IMG], [""], "raw_only"),

            ([""], [IMG], "normalized_only"),

            ([""], [""], "source_not_found"),
        ):
            r = report(
                raw,
                norm,
                [field()],
            )

            self.assertEqual(
                r["reference_statuses"],
                {expected: 1},
            )

            self.assertTrue(
                r["references"][0][
                    "requires_review"
                ]
            )

    def test_unreferenced_asset(self):
        self.assertEqual(
            report(
                [IMG],
                [IMG],
                [],
            )["unreferenced_raw_assets"],

            1,
        )

    def test_table_cell(self):
        source = (
            "<table><tr><td>Hi "
            + IMG
            + "</td></tr></table>"
        )

        f = field(source)

        t = analyse_table(
            f["blocks"][0]
        )

        r = report(
            [source],
            [source],
            [f],
            [t],
        )

        self.assertEqual(
            r["reference_scopes"],
            {"table_cell": 1},
        )

        a = r["assets"][0][
            "raw_occurrences"
        ][0]

        self.assertEqual(
            source[
                a["start_offset"]:
                a["end_offset"]
            ],

            IMG,
        )

        self.assertEqual(
            r["references"][0]["table_id"],

            t["table_id"],
        )

    def test_code_protected_and_gap(self):
        source = (
            "```html\n"
            + IMG
            + "\n```\n<table>"
        )

        r = report(
            [source],
            [source],
            [],
        )

        self.assertEqual(
            r["total_assets"],
            0,
        )

        self.assertEqual(
            len(r["inventory_gaps"]),
            2,
        )

    def test_no_mutation_and_duplicate_reference(self):
        args = (
            [IMG],
            [IMG],
            [field()],
        )

        before = copy.deepcopy(args)

        self.assertEqual(
            report(*args),
            report(*args),
        )

        self.assertEqual(
            args,
            before,
        )

        with self.assertRaises(ValueError):
            report(
                [IMG],
                [IMG],
                [field(), field()],
            )

    def test_replay_contract(self):
        args = fixture()

        t = table_report(*args)

        before = copy.deepcopy(
            (args, t)
        )

        r = analyse_report(
            *args,
            t,
        )

        self.assertTrue(
            r["table_replay_identical"]
        )

        self.assertEqual(
            r["media_report"][
                "total_references"
            ],
            0,
        )

        self.assertEqual(
            (args, t),
            before,
        )

        t["table_report"][
            "total_cells"
        ] += 1

        with self.assertRaisesRegex(
            ValueError,
            "21.6C replay mismatch",
        ):
            analyse_report(
                *args,
                t,
            )


if __name__ == "__main__":
    unittest.main()