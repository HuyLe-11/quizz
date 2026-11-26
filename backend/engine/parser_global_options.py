"""Conservative question-level recovery of observed inline choice boundaries."""
from __future__ import annotations

import re
from collections import Counter


LABELS = "ABCDEFGH"

CHOICE_INSTRUCTION = re.compile(
    r"\b(?:chọn\s+(?:một|1|nhiều)\s+"
    r"(?:phương án|đáp án|lựa chọn)|"
    r"(?:choose|select|pick|mark)\s+"
    r"(?:the\s+)?(?:one|a|all|correct|best)\b)",
    re.I,
)

NON_CHOICE = re.compile(
    r"đúng\s+(?:hoặc|hay)\s+sai|"
    r"true\s*(?:/|or|and)\s*false|"
    r"short answer|trả lời ngắn",
    re.I,
)

QUESTION = re.compile(
    r"^\s*(?:Câu|Cau|Question|Q)\s*"
    r"\.?\s*(\d{1,4})(?!\d)"
    r"(?=\s|[.:)\[]|$)",
    re.I,
)

MARKER = re.compile(
    r"(?<!\S)([A-H])\.[ \t]+"
)

# This pass handles plain single-line option text only.
UNSAFE = re.compile(
    r"[\r\n$`<>|\\]|(?:\*\*|__|~~)"
)


def _labels(q: dict) -> list[str]:
    return [
        o.get("label", "")
        for o in q.get("mcp_options", [])
    ]


def _plain(option: dict) -> str | None:
    blocks = option.get("content", [])

    if (
        set(option) != {
            "label",
            "content",
            "is_correct",
            "order_index",
        }
        or len(blocks) != 1
        or set(blocks[0]) != {"type", "value"}
        or blocks[0].get("type") != "text"
    ):
        return None

    value = blocks[0].get("value")

    if (
        not isinstance(value, str)
        or not value.strip()
        or UNSAFE.search(value)
    ):
        return None

    return value.strip()


def _complete_peer_count(q: dict) -> int | None:
    labels = _labels(q)

    if (
        q.get("type") == "mcp"
        and 2 <= len(labels) <= len(LABELS)
        and labels == list(LABELS[:len(labels)])
        and all(
            o.get("content")
            and any(
                str(b.get("value", "")).strip()
                for b in o["content"]
            )
            for o in q["mcp_options"]
        )
        and not q.get("parse_fallback")
        and not q.get("requires_source_image")
        and not q.get("parser_warning")
    ):
        return len(labels)

    return None


def _source_lines(
    q: dict,
    pages: list[str],
) -> list[str] | None:

    page = q.get("page_number")

    if (
        type(page) is not int
        or not 1 <= page <= len(pages)
    ):
        return None

    lines = pages[page - 1].splitlines()

    headings = [
        (i, int(m[1]))
        for i, line in enumerate(lines)
        if (m := QUESTION.match(line))
    ]

    starts = [
        i
        for i, number in headings
        if number == q.get("question_id")
    ]

    if len(starts) != 1:
        return None

    start = starts[0]

    end = next(
        (
            i
            for i, _ in headings
            if i > start
        ),
        len(lines),
    )

    region = lines[start + 1:end]

    if any(
        re.search(
            r"(?:`{3,}|~{3,}|</?table\b|"
            r"QUIZPDFTABLETOKEN|^\s*\|)",
            line,
            re.I,
        )
        for line in region
    ):
        return None

    return region


def _space(value: str) -> str:
    return " ".join(value.split())


def _recover(
    q: dict,
    expected: int,
    pages: list[str],
) -> list[dict] | None:

    options = q.get("mcp_options", [])

    labels = _labels(q)

    wanted = list(LABELS[:expected])

    if (
        q.get("type") != "mcp"
        or len(labels) < 2
        or len(labels) >= expected
        or labels[0] != "A"
        or labels != sorted(set(labels))
        or any(
            label not in wanted
            for label in labels
        )
        or not any(
            ord(b) - ord(a) > 1
            for a, b in zip(
                labels,
                labels[1:],
            )
        )
        or any(
            o.get("is_correct") is not False
            for o in options
        )
    ):
        return None

    lines = _source_lines(q, pages)

    if lines is None:
        return None

    result = []

    cursor = -1

    for index, option in enumerate(options):

        label = labels[index]

        value = _plain(option)

        if value is None:
            return None

        source = _space(
            f"{label}. {value}"
        )

        locations = [
            i
            for i, line in enumerate(lines)
            if _space(line) == source
        ]

        if (
            len(locations) != 1
            or locations[0] <= cursor
        ):
            return None

        cursor = locations[0]

        stop = (
            LABELS.index(labels[index + 1])
            if index + 1 < len(labels)
            else expected
        )

        missing = wanted[
            LABELS.index(label) + 1:stop
        ]

        if not missing:
            result.append(
                (label, value)
            )
            continue

        if len(missing) != 1:
            return None

        candidates = [
            m
            for m in MARKER.finditer(value)
            if m[1] == missing[0]
        ]

        if len(candidates) != 1:
            return None

        marker = candidates[0]

        left = value[
            :marker.start()
        ].rstrip()

        right = value[
            marker.end():
        ].strip()

        # Require strong repeated-label evidence.
        tail = re.search(
            r"(?<!\w)"
            + re.escape(label)
            + r"\.$",
            left,
        )

        if (
            not tail
            or not left[:tail.start()].strip()
            or not right
        ):
            return None

        if (
            any(
                m[1] != label
                for m in MARKER.finditer(left)
            )
            or any(
                m[1] != missing[0]
                for m in MARKER.finditer(right)
            )
        ):
            return None

        result.extend([
            (label, left),
            (missing[0], right),
        ])

    if [
        label
        for label, _ in result
    ] != wanted:
        return None

    return [
        {
            "label": label,
            "content": [
                {
                    "type": "text",
                    "value": value,
                },
            ],
            "is_correct": False,
            "order_index": index,
        }
        for index, (
            label,
            value,
        ) in enumerate(result)
    ]


def recover_global_option_boundaries(
    questions: list[dict],
    pages: list[str],
) -> list[dict]:
    """Recover high-evidence gaps while retaining existing review flags."""

    repairs = []

    start = 0

    while start < len(questions):

        instruction = (
            questions[start].get(
                "section_instruction"
            )
            or ""
        )

        end = start + 1

        while (
            end < len(questions)
            and (
                questions[end].get(
                    "section_instruction"
                )
                or ""
            ) == instruction
        ):
            end += 1

        cohort = questions[start:end]

        if (
            CHOICE_INSTRUCTION.search(instruction)
            and not NON_CHOICE.search(instruction)
        ):
            counts = Counter(
                n
                for q in cohort
                if (
                    n := _complete_peer_count(q)
                ) is not None
            )

            if len(counts) == 1:

                expected, support = next(
                    iter(counts.items())
                )

                if support >= 3:

                    for index, q in enumerate(
                        cohort,
                        start + 1,
                    ):
                        old = _labels(q)

                        new = _recover(
                            q,
                            expected,
                            pages,
                        )

                        if new is None:
                            continue

                        q["mcp_options"] = new

                        repairs.append({
                            "question_index": index,
                            "question_number": q.get(
                                "question_id"
                            ),
                            "page_number": q.get(
                                "page_number"
                            ),
                            "old_labels": old,
                            "new_labels": _labels(q),
                            "peer_count": support,
                            "reason": (
                                "observed_repeated_label_boundaries"
                            ),
                        })

        start = end

    return repairs