"""Offline image ownership regression using native PDF geometry."""

import unittest

import pymupdf

from backend.engine.parser_inline_media import (
    build_inline_media,
    project_media,
)

from backend.engine.parser_pipeline import (
    parse_pdf_questions,
)

from backend.engine.parser_production_model import (
    attach_presentations,
)


def image(box):
    coordinates = "_".join(
        str(v * 2)
        for v in box
    )

    return (
        '<div style="text-align: center;">'
        '<img src="imgs/img_in_image_box_'
        + coordinates
        + '.jpg" /></div>'
    )


def figure(page, box):
    r = pymupdf.Rect(box)

    page.draw_rect(r)
    page.draw_line(r.tl, r.br)


def run(doc, raw):
    pdf = doc.tobytes()

    parsed = parse_pdf_questions(
        pdf,
        [raw],
        "test",
        embed_context=False,
    )

    qs = attach_presentations(
        pdf,
        parsed,
    )

    for i, q in enumerate(qs):
        q["id"] = str(i)

    entries, crops = build_inline_media(
        pdf,
        [raw],
        qs,
        "exam",
    )

    return qs, entries, crops


class InlineMediaOwnershipTests(unittest.TestCase):

    def test_stem_image_after_last_choice(self):
        with pymupdf.open() as doc:
            p = doc.new_page(
                width=400,
                height=500,
            )

            first = (250, 75, 350, 135)
            second = (250, 270, 350, 330)

            for y, text in [
                (65, "Question 1. Refer to the figure."),
                (120, "A. One"),
                (140, "B. Two"),
                (160, "C. Three"),
                (180, "D. Four"),
                (255, "Question 2. Refer to the figure."),
                (350, "A. One"),
                (370, "B. Two"),
                (390, "C. Three"),
                (410, "D. Four"),
                (450, "Answer key"),
            ]:
                p.insert_text(
                    (40, y),
                    text,
                    fontsize=10,
                )

            figure(p, first)
            figure(p, second)

            raw = (
                "Question 1. Refer to the figure.\n"
                "A. One\n"
                "B. Two\n"
                "C. Three\n"
                "D. Four\n"
                + image(first)
                + "\nQuestion 2. Refer to the figure.\n"
                + image(second)
                + "\nA. One\n"
                "B. Two\n"
                "C. Three\n"
                "D. Four"
            )

            qs, entries, crops = run(doc, raw)

        e = entries["0"]

        self.assertIn(
            image(first),
            e["question"],
        )

        self.assertEqual(
            e["option_overrides"][-1]["content"],
            "Four",
        )

        self.assertEqual(
            len(crops),
            2,
        )

        # The original parsed data stays unchanged.
        self.assertIn(
            image(first),
            qs[0]["mcp_options"][-1]["content"][0]["value"],
        )

    def test_image_choices_keep_unassigned_legend(self):
        with pymupdf.open() as doc:
            p = doc.new_page(
                width=500,
                height=400,
            )

            p.insert_text(
                (30, 45),
                "Part I. Choose one answer.",
                fontsize=11,
            )

            p.insert_text(
                (30, 75),
                "Question 1. Which diagram is correct?",
                fontsize=11,
            )

            p.insert_text(
                (30, 105),
                "Legend:",
                fontsize=11,
            )

            boxes = [
                (
                    50 + i * 110,
                    160,
                    100 + i * 110,
                    210,
                )
                for i in range(4)
            ]

            legend = (180, 90, 230, 130)

            figure(p, legend)

            for label, box in zip("ABCD", boxes):
                p.insert_text(
                    (box[0] - 18, 203),
                    label + ".",
                    fontsize=11,
                )

                figure(p, box)

            p.insert_text(
                (30, 260),
                "Question 2. Another example?",
                fontsize=11,
            )

            for i, label in enumerate("ABCD"):
                p.insert_text(
                    (40, 280 + i * 20),
                    label + ". Value",
                    fontsize=10,
                )

            raw = (
                "Part I. Choose one answer.\n"
                "Question 1. Which diagram is correct?\n"
                "Legend:\n"
                + image(legend)
            )

            for label, box in zip("ABCD", boxes):
                raw += (
                    "\n"
                    + image(box)
                    + '\n<div style="text-align: center;">'
                    + label
                    + ".</div>"
                )

            raw += (
                "\nQuestion 2. Another example?\n"
                "A. Value\n"
                "B. Value\n"
                "C. Value\n"
                "D. Value"
            )

            qs, entries, crops = run(doc, raw)

        e = entries["0"]

        self.assertIn(
            image(legend),
            e["question"],
        )

        self.assertEqual(
            [
                o["content"]
                for o in e["options"]
            ],
            [
                image(b)
                for b in boxes
            ],
        )

        item = {
            "response_mode": "review",
        }

        refs = project_media(
            item,
            qs[0],
            {
                "extra": {
                    "inline_media_v1": entries,
                },
            },
        )

        self.assertEqual(
            item["response_mode"],
            "image_choice",
        )

        self.assertEqual(
            item["option_answer"],
            [],
        )

        self.assertEqual(
            len(refs),
            5,
        )


if __name__ == "__main__":
    unittest.main()