"""Offline baseline for the common text parser; no PDF OCR or database."""
from __future__ import annotations

import argparse
import json

from collections import Counter
from time import perf_counter

from .engine.parser_pipeline import (
    normalize_option_layout,
    parse_text_questions,
)


def question(
    number,
    prompt,
    options=(),
    *,
    page=1,
    passage="",
    instruction="",
    kind=None,
):
    return {
        "number": number,
        "page": page,
        "type": kind or (
            "mcp" if options else "fill_in"
        ),
        "prompt": prompt,
        "options": [
            [chr(65 + i), text]
            for i, text in enumerate(options)
        ],
        "passage": passage,
        "instruction": instruction,
        "no_answers": True,
    }


def fixture(name, pages, expected):
    return name, pages, expected


CASES = (
    fixture(
        "math_inline_options",
        [
            "Câu 1. Tính $2^3$.\n"
            "A. 4 B. 6 C. 8 D. 16",
        ],
        [
            question(
                1,
                "Tính $2^3$.",
                ["4", "6", "8", "16"],
            )
        ],
    ),

    fixture(
        "physics_cross_page",
        [
            "Câu 1. Vật chuyển động đều.\n"
            "A. 2 m/s\n"
            "B. 4 m/s",

            "Trang 2/2\n"
            "C. 6 m/s\n"
            "D. 8 m/s\n"
            "Câu 2. Đơn vị lực là gì?\n"
            "A. N\n"
            "B. J",
        ],
        [
            question(
                1,
                "Vật chuyển động đều.",
                [
                    "2 m/s",
                    "4 m/s",
                    "6 m/s",
                    "8 m/s",
                ],
            ),
            question(
                2,
                "Đơn vị lực là gì?",
                ["N", "J"],
                page=2,
            ),
        ],
    ),

    fixture(
        "chemistry_unicode",
        [
            "Câu 1. Chất nào có công thức H₂SO₄?\n"
            "A. Axit sulfuric\n"
            "B. NaCl\n"
            "C. H₂O\n"
            "D. CO₂",
        ],
        [
            question(
                1,
                "Chất nào có công thức H₂SO₄?",
                [
                    "Axit sulfuric",
                    "NaCl",
                    "H₂O",
                    "CO₂",
                ],
            ),
        ],
    ),

    fixture(
        "biology_multiline_option",
        [
            "Câu 1. Chức năng của ti thể là gì?\n"
            "A. Tổng hợp ATP\n"
            "trong hô hấp tế bào.\n"
            "B. Lưu trữ thông tin di truyền",
        ],
        [
            question(
                1,
                "Chức năng của ti thể là gì?",
                [
                    "Tổng hợp ATP\n"
                    "trong hô hấp tế bào.",
                    "Lưu trữ thông tin di truyền",
                ],
            ),
        ],
    ),

    fixture(
        "history_plain_answer_key",
        [
            "Câu 1. Sự kiện nào diễn ra năm 1945?\n"
            "A. Sự kiện A\n"
            "B. Sự kiện B\n"
            "ĐÁP ÁN\n"
            "1 A",
        ],
        [
            question(
                1,
                "Sự kiện nào diễn ra năm 1945?",
                ["Sự kiện A", "Sự kiện B"],
            ),
        ],
    ),

    fixture(
        "geography_table",
        [
            "Câu 1. Dựa vào bảng số liệu sau:\n"
            "| Năm | Sản lượng |\n"
            "| --- | --- |\n"
            "| 2020 | 15 |\n"
            "| 2021 | 20 |\n"
            "A. Tăng\n"
            "B. Giảm",
        ],
        [
            question(
                1,
                "Dựa vào bảng số liệu sau:\n"
                "| Năm | Sản lượng |\n"
                "| --- | --- |\n"
                "| 2020 | 15 |\n"
                "| 2021 | 20 |",
                ["Tăng", "Giảm"],
            ),
        ],
    ),

    fixture(
        "english_shared_passage",
        [
            "Read the following passage.\n"
            "Plants need light.\n"
            "Question 1. What do plants need?\n"
            "A. Light\n"
            "B. Sand\n"
            "Question 2. What is the passage about?\n"
            "A. Plants\n"
            "B. Cars",
        ],
        [
            question(
                1,
                "What do plants need?",
                ["Light", "Sand"],
                passage="Plants need light.",
                instruction="Read the following passage.",
            ),
            question(
                2,
                "What is the passage about?",
                ["Plants", "Cars"],
                passage="Plants need light.",
                instruction="Read the following passage.",
            ),
        ],
    ),

    fixture(
        "literature_shared_passage",
        [
            "Đọc đoạn văn sau.\n"
            "Trời sáng. Cây xanh ven đường.\n"
            "Câu 1. Trả lời ngắn: "
            "Nêu hình ảnh trong đoạn văn.",
        ],
        [
            question(
                1,
                "Trả lời ngắn: "
                "Nêu hình ảnh trong đoạn văn.",
                passage="Trời sáng. Cây xanh ven đường.",
                instruction="Đọc đoạn văn sau.",
            ),
        ],
    ),

    fixture(
        "informatics_code_fence",
        [
            "Câu 1. Xác định kết quả đoạn mã:\n"
            "```python\n"
            "A = 2\n"
            "print(A)\n"
            "```\n"
            "A. 2\n"
            "B. 3",
        ],
        [
            question(
                1,
                "Xác định kết quả đoạn mã:\n"
                "```python\n"
                "A = 2\n"
                "print(A)\n"
                "```",
                ["2", "3"],
            ),
        ],
    ),

    fixture(
        "civics_html_answer_key",
        [
            "Câu 1. Hành vi nào phù hợp pháp luật?\n"
            "A. Hành vi A\n"
            "B. Hành vi B\n"
            "C. Hành vi C\n"
            "D. Hành vi D\n"
            '<div style="text-align: center;">'
            "Đáp Án Mã đề [178]</div>\n"
            "<table><tr><td>1</td><td>D</td>"
            "</tr></table>",
        ],
        [
            question(
                1,
                "Hành vi nào phù hợp pháp luật?",
                [
                    "Hành vi A",
                    "Hành vi B",
                    "Hành vi C",
                    "Hành vi D",
                ],
            ),
        ],
    ),

    fixture(
        "numbered_same_page_key",
        [
            "1. Chọn phát biểu đúng.\n"
            "A. Một\n"
            "B. Hai\n"
            "Đáp án\n"
            "1 A",
        ],
        [
            question(
                1,
                "Chọn phát biểu đúng.",
                ["Một", "Hai"],
            ),
        ],
    ),

    fixture(
        "section_number_reset",
        [
            "PHẦN I. Trắc nghiệm\n"
            "Câu 1. Chọn một phương án.\n"
            "A. Một\n"
            "B. Hai\n"
            "PHẦN II. Trả lời ngắn\n"
            "Câu 1. Điền vào chỗ trống: ____",
        ],
        [
            question(
                1,
                "Chọn một phương án.",
                ["Một", "Hai"],
                instruction="PHẦN I. Trắc nghiệm",
            ),
            question(
                1,
                "Điền vào chỗ trống: ____",
                instruction="PHẦN II. Trả lời ngắn",
            ),
        ],
    ),
)


def block_text(blocks):
    return "\n".join(
        b["value"]
        for b in blocks
    )


def project(q):
    return {
        "number": q["question_id"],
        "page": q["page_number"],
        "type": q["type"],
        "prompt": block_text(
            q["question_content"]
        ),
        "options": [
            [
                o["label"],
                block_text(o["content"]),
            ]
            for o in q["mcp_options"]
        ],
        "passage": q.get(
            "shared_passage",
            "",
        ),
        "instruction": q.get(
            "section_instruction",
            "",
        ),
        "no_answers": (
            all(
                o.get("is_correct") is False
                for o in q["mcp_options"]
            )
            and not q.get("fill_in_answers")
            and not q.get("explanation_content")
        ),
    }


def run():

    results = []
    counts = Counter()

    started = perf_counter()

    for name, pages, expected in CASES:

        errors = []

        try:

            actual = [
                project(q)
                for q in parse_text_questions(
                    normalize_option_layout(pages),
                    name,
                )
            ]

            if len(actual) != len(expected):

                errors.append({
                    "field": "question_count",
                    "expected": len(expected),
                    "actual": len(actual),
                })

            for i, (want, got) in enumerate(
                zip(expected, actual),
                1,
            ):

                for field, value in want.items():

                    if got[field] != value:

                        errors.append({
                            "position": i,
                            "field": field,
                            "expected": value,
                            "actual": got[field],
                        })

        except Exception as exc:

            errors.append({
                "field": "exception",
                "type": type(exc).__name__,
                "message": str(exc),
            })

        counts.update(
            e["field"]
            for e in errors
        )

        results.append({
            "case": name,
            "passed": not errors,
            "errors": errors,
        })

    return {
        "scope": "synthetic_text_parser_only",
        "total": len(results),
        "passed": sum(
            r["passed"]
            for r in results
        ),
        "failed": sum(
            not r["passed"]
            for r in results
        ),
        "error_fields": dict(counts),
        "elapsed_ms": round(
            (perf_counter() - started) * 1000,
            3,
        ),
        "cases": results,
    }


def main():

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "--strict",
        action="store_true",
    )

    args = parser.parse_args()

    report = run()

    print(
        json.dumps(
            report,
            ensure_ascii=True,
            indent=2,
        )
    )

    return int(
        args.strict
        and report["failed"] > 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
