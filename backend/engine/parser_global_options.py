"""Conservative question-level recovery of observed choice boundaries."""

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

UNSAFE = re.compile(
    r"[\r\n$`<>|\\]|(?:\*\*|__|~~)"
)

_BOUNDARY = re.compile(
    r"(?<!\S)([A-H])([.):])?[ \t]+"
)

_PROTECTED = re.compile(
    r"[$`<>|\\]|~~~|\*\*|__|~~|!\["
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
    """Preserve the existing repeated-label recovery."""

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
            for a, b in zip(labels, labels[1:])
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

        source = _space(f"{label}. {value}")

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
            result.append((label, value))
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

        left = value[:marker.start()].rstrip()
        right = value[marker.end():].strip()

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
        for index, (label, value) in enumerate(result)
    ]


def _recover_missing_separator(
    q,
    expected,
    pages,
):
    """Recover one missing separator in a complete A-D run.

    Never invent missing labels or missing option text.
    """

    if (
        expected != 4
        or q.get("type") not in {"mcp", "fill_in"}
        or not q.get("parse_fallback")
        or q.get("requires_source_image")
        or q.get("parser_warning")
        or q.get("shared_passage")
        or q.get("multiple_choice")
        or any(
            q.get(k)
            for k in (
                "match_pairs",
                "fill_in_answers",
                "explanation_content",
            )
        )
    ):
        return None

    options = q.get("mcp_options", [])
    labels = _labels(q)

    if (
        len(labels) >= expected
        or labels != sorted(set(labels))
        or any(
            label not in "ABCD"
            for label in labels
        )
        or any(
            o.get("is_correct") is not False
            for o in options
        )
    ):
        return None

    def plain(blocks):
        if (
            len(blocks) != 1
            or set(blocks[0]) != {"type", "value"}
            or blocks[0]["type"] != "text"
            or not isinstance(
                blocks[0]["value"],
                str,
            )
            or _PROTECTED.search(
                blocks[0]["value"]
            )
        ):
            return None

        return blocks[0]["value"].strip()

    stem = plain(
        q.get("question_content", [])
    )

    if not stem:
        return None

    # Reassemble the current parser fields and verify
    # that no content or metadata would be discarded.

    parts = [stem]

    for option in options:
        if set(option) != {
            "label",
            "content",
            "is_correct",
            "order_index",
        }:
            return None

        value = plain(option["content"])

        if not value:
            return None

        parts.append(
            f"{option['label']}. {value}"
        )

    page = q.get("page_number")

    if (
        type(page) is not int
        or not 1 <= page <= len(pages)
    ):
        return None

    lines = pages[page - 1].splitlines()

    headings = [
        (i, m)
        for i, line in enumerate(lines)
        if (m := QUESTION.match(line))
    ]

    number = q.get(
        "source_question_number",
        q.get("question_id"),
    )

    starts = [
        (i, m)
        for i, m in headings
        if int(m[1]) == number
    ]

    if len(starts) != 1:
        return None

    start, heading = starts[0]

    end = next(
        (
            i
            for i, _ in headings
            if i > start
        ),
        len(lines),
    )

    first = lines[start][
        heading.end():
    ].lstrip(" .:)\t")

    source = "\n".join([
        first,
        *lines[start + 1:end],
    ]).strip()

    if _PROTECTED.search(source):
        return None

    # Require the existing question and options to
    # account for the entire observed source region.

    def canonical(text):
        return _space(
            re.sub(
                r"(?<!\S)([A-H])[.):][ \t]+",
                r"\1. ",
                text,
            )
        )

    if canonical(source) != canonical(
        "\n".join(parts)
    ):
        return None

    markers = []

    for m in _BOUNDARY.finditer(source):
        line_start = (
            source.rfind(
                "\n",
                0,
                m.start(),
            ) + 1
        )

        anchored = not source[
            line_start:m.start()
        ].strip()

        previous = source[
            :m.start()
        ].rstrip()

        after = source[m.end():]

        if m[2]:
            # Explicit labels in ambiguous positions
            # are not accepted as new boundaries.

            if (
                not anchored
                and not previous.endswith(
                    (".", "!", "?")
                )
            ):
                return None

        elif not (
            (
                anchored
                or previous.endswith(
                    (".", "!", "?")
                )
            )
            and after
            and after[0].islower()
        ):
            continue

        markers.append(
            (m, anchored)
        )

    # Require exactly four observed labels in order.
    # Only one label may have lost its separator.

    if (
        [m[1] for m, _ in markers] != list("ABCD")
        or not markers[0][1]
        or sum(
            not m[2]
            for m, _ in markers
        ) != 1
    ):
        return None

    new_stem = source[
        :markers[0][0].start()
    ].strip()

    if not new_stem:
        return None

    values = []

    for i, (m, _) in enumerate(markers):
        stop = (
            markers[i + 1][0].start()
            if i + 1 < len(markers)
            else len(source)
        )

        value = source[
            m.end():stop
        ].strip()

        if (
            not value
            or "\n" in value
            or not value.endswith(
                (".", "!", "?")
            )
            or not any(
                c.isalpha()
                for c in value
            )
        ):
            return None

        values.append(
            _space(value)
        )

    if not _space(stem).startswith(
        _space(new_stem)
    ):
        return None

    return new_stem, [
        {
            "label": label,
            "content": [
                {
                    "type": "text",
                    "value": value,
                },
            ],
            "is_correct": False,
            "order_index": i,
        }
        for i, (label, value) in enumerate(
            zip("ABCD", values)
        )
    ]


def recover_global_option_boundaries(
    questions: list[dict],
    pages: list[str],
) -> list[dict]:
    """Recover high-evidence choice boundaries."""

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

                        reason = (
                            "observed_repeated_label_boundaries"
                        )

                        if new is None:
                            recovered = (
                                _recover_missing_separator(
                                    q,
                                    expected,
                                    pages,
                                )
                            )

                            if recovered is None:
                                continue

                            stem, new = recovered

                            q["question_content"] = [
                                {
                                    "type": "text",
                                    "value": stem,
                                },
                            ]

                            q["type"] = "mcp"
                            q["parse_fallback"] = False

                            reason = (
                                "observed_missing_label_separator"
                            )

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
                            "reason": reason,
                        })

        start = end

    return repairs