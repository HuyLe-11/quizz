"""Conservative markup preparation for structural parsing, not rendering."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .quiz_parser import (
    QUESTION_START,
    NUMBERED_START,
    SECTION_START,
    _is_answer_key_heading,
    _block,
)

from .parser_context_heading import (
    expand_context_heading,
)

from .parser_shared_context import question_range
from .parser_question_type import RULES, _fold


_WRAPPER = re.compile(
    r"\s*<(div|p|h[1-6])(?:\s+[^<>]*)?>"
    r"\s*(.*?)\s*</\1\s*>\s*",
    re.I,
)

_TABLE_START = re.compile(
    r"^\s*<table(?=\s|>)",
    re.I,
)

_TABLE_TAG = re.compile(
    r"</?table(?=\s|>)"
    r"(?:[^<>\"']|\"[^\"]*\"|'[^']*')*>",
    re.I,
)

_END = re.compile(
    r"[-–—\s]*HẾT[-–—\s]*",
    re.I,
)

_FENCE = re.compile(
    r"^\s*(`{3,}|~{3,})(.*)$"
)

_STATEMENT = re.compile(
    r"^\s*\(([a-d])\)\s+(\S.*)$"
)

_COUNT = re.compile(
    r"^\s*(?:Số\s+(?:phát biểu|mệnh đề|nhận định)\s+"
    r"(?:đúng|đứng|sai)\s+là|How many (?:of the )?"
    r"(?:statements|assertions) (?:are )?(?:correct|true|false))"
    r"\s*[?:.]?\s*$",
    re.I,
)

_NUMERIC = re.compile(
    r"(?<!\S)([A-D])(?:[.):]\s*|\s+)"
    r"(\d+[.]?)(?=\s|$)"
)

_CLASS = re.compile(
    r"^\s*(?:(?:public|protected|private|abstract|"
    r"final|static)\s+)*class\s+\w+[^{}]*\{\s*$"
)

_CODE_CUE = re.compile(
    r"\b(?:code|program|chương trình|đoạn mã)\b",
    re.I,
)

_OPTION = re.compile(
    r"^\s*([a-hA-H])[.):]\s+\S"
)

_SECTION_TAIL = re.compile(
    r"(?:"
    r"(?:trong moi y [a-h]\)(?:\s*,\s*[a-h]\)){1,7}"
    r"(?: o moi cau)?\s*,?\s*)?"
    r"(?:thi sinh\s+)?(?:chon|danh dau|xac dinh)?\s*"
    r"(?:la\s+)?dung\s*(?:hoac|hay|/|,|va)\s*sai"
    r"|(?:(?:mark|select|choose|indicate)\s+)?"
    r"(?:each statement as\s+)?true\s*(?:or|/|and)\s*false"
    r"|(?:sai|false)"
    r"|(?:phuong an|dap an|lua chon|answer|option|response)"
    r"|(?:tuong\s+)?ung theo huong dan cua phieu tra loi"
    r")[.!]?"
)

_LOWER_ITEM = re.compile(
    r"^([a-h])\.[ \t]+"
)

_UPPER_ITEM = re.compile(
    r"^([A-H])\.[ \t]+"
)


def _next_nonblank(lines, index):
    while index < len(lines) and not lines[index].strip():
        index += 1

    return index


def _count_question(lines, start):
    """Return statements and numeric options only for a full pattern."""

    previous = start - 1

    while previous >= 0 and not lines[previous].strip():
        previous -= 1

    if previous < 0 or not (
        QUESTION_START.match(lines[previous])
        or NUMBERED_START.match(lines[previous])
    ):
        return None

    cursor = start
    statements = []

    for label in "abcd":
        cursor = _next_nonblank(lines, cursor)

        if cursor == len(lines):
            return None

        match = _STATEMENT.fullmatch(lines[cursor])

        if not match or match[1] != label:
            return None

        statements.append(lines[cursor])
        cursor += 1

    cursor = _next_nonblank(lines, cursor)

    if (
        cursor == len(lines)
        or not _COUNT.fullmatch(lines[cursor])
    ):
        return None

    statements.append(lines[cursor])

    cursor = _next_nonblank(lines, cursor + 1)

    options = []

    while cursor < len(lines) and len(options) < 4:
        line = lines[cursor].strip()

        matches = list(_NUMERIC.finditer(line))

        if not matches or (
            " ".join(m[0] for m in matches).split()
            != line.split()
        ):
            return None

        options.extend(
            (m[1], m[2])
            for m in matches
        )

        cursor = _next_nonblank(lines, cursor + 1)

    if [
        label for label, _ in options
    ] != list("ABCD"):
        return None

    if cursor < len(lines) and not (
        QUESTION_START.match(lines[cursor])
        or NUMBERED_START.match(lines[cursor])
        or _end_heading(lines[cursor])
    ):
        return None

    return (
        cursor,
        "\n".join(statements),
        [
            f"{label}. {value}"
            for label, value in options
        ],
    )


def _code_question(lines, start):
    """Protect multiline class bodies without changing source characters."""

    if not _CLASS.fullmatch(lines[start]):
        return None

    previous = start - 1

    while previous >= 0 and not lines[previous].strip():
        previous -= 1

    if previous < 0 or not (
        _CODE_CUE.search(lines[previous])
        and (
            QUESTION_START.match(lines[previous])
            or NUMBERED_START.match(lines[previous])
        )
    ):
        return None

    cursor = start + 1

    while cursor < len(lines) and cursor - start <= 100:
        line = lines[cursor]

        if _OPTION.match(line):
            break

        if (
            QUESTION_START.match(line)
            or NUMBERED_START.match(line)
            or _FENCE.match(line)
        ):
            return None

        cursor += 1

    if (
        cursor == len(lines)
        or not _OPTION.match(lines[cursor])
    ):
        return None

    labels = []
    end = cursor

    while end < len(lines):
        match = _OPTION.match(lines[end])

        if not match:
            break

        labels.append(match[1].upper())

        end = _next_nonblank(lines, end + 1)

    if (
        len(labels) < 2
        or labels != list("ABCDEFGH"[:len(labels)])
    ):
        return None

    code = "\n".join(lines[start:cursor]).rstrip()

    if "}" not in code or "```" in code:
        return None

    return cursor, "```\n" + code + "\n```"


def _end_heading(line: str) -> bool:
    candidate = re.sub(
        r"^\s*#{1,6}\s+",
        "",
        line,
    )

    candidate = (
        candidate.strip()
        .strip("*_ ")
        .strip()
    )

    return bool(
        _END.fullmatch(candidate)
    )


def _structural_line(
    line: str,
    is_section: Callable[[str], bool],
) -> str:
    match = _WRAPPER.fullmatch(line)

    if match:
        inner = match.group(2).strip()

        if not re.search(
            r"<[^>]*>",
            inner,
        ) and (
            QUESTION_START.match(inner)
            or is_section(inner)
            or _is_answer_key_heading(inner)
            or _end_heading(inner)
        ):
            line = inner

    return (
        "HẾT"
        if _end_heading(line)
        else line
    )


def _section_tail_end(
    lines,
    start,
    heading,
    is_section,
):
    """Return the last line of a verified, same-page instruction."""

    original = _fold(
        heading.strip("#*_ ")
    )

    existing = {
        kind
        for kind, rule in RULES.items()
        if rule.search(original)
    }

    parts = []

    for i in range(
        start + 1,
        min(len(lines), start + 4),
    ):
        line = lines[i].strip()

        if (
            not line
            or QUESTION_START.match(line)
            or is_section(line)
            or _FENCE.match(line)
            or _is_answer_key_heading(line)
            or _end_heading(line)
            or re.search(r"[<>|`$]", line)
        ):
            break

        parts.append(line)

        tail = _fold(
            " ".join(parts)
        )

        if len(tail) > 240:
            break

        if not _SECTION_TAIL.fullmatch(tail):
            continue

        combined = original + " " + tail

        recognized = {
            kind
            for kind, rule in RULES.items()
            if rule.search(combined)
        }

        if recognized - existing:
            return i

        if (
            re.search(
                r"(?:\bmot|\bone|\ba single)$",
                original,
            )
            and re.fullmatch(
                r"(?:phuong an|dap an|lua chon|"
                r"answer|option|response)[.!]?",
                tail,
            )
        ) or (
            "short_answer" in existing
            and re.fullmatch(
                r"(?:tuong\s+)?ung theo huong dan "
                r"cua phieu tra loi[.!]?",
                tail,
            )
        ):
            return i

    return start


def _protect_question_items(
    lines,
    start,
    tokens,
    prefix,
    is_section,
):
    """Disambiguate lowercase lists and uppercase choices."""

    header = QUESTION_START.match(lines[start])

    if not header:
        return

    end = start + 1

    while end < len(lines):
        line = lines[end]

        if (
            QUESTION_START.match(line)
            or is_section(line)
            or SECTION_START.match(line)
            or _is_answer_key_heading(line)
            or _end_heading(line)
        ):
            break

        if (
            _FENCE.match(line)
            or _TABLE_START.match(line)
            or re.search(
                r"</?table\b|^\s*\|",
                line,
                re.I,
            )
        ):
            return

        end += 1

    tail = header.group(2).strip()

    upper = [
        (i, m[1])
        for i in range(start + 1, end)
        if (
            m := _UPPER_ITEM.match(
                lines[i].strip()
            )
        )
    ]

    # Restore an option on the question heading line
    # when the remaining options are independently anchored.

    if (
        _UPPER_ITEM.match(tail)
        and tail.startswith("A.")
        and [v for _, v in upper] == list("BCD")
    ):
        lines[start:start + 1] = [
            lines[start][:header.start(2)].rstrip(),
            tail,
        ]

        return

    if [v for _, v in upper] != list("ABCD"):
        return

    first = upper[0][0]
    items = []

    if m := _LOWER_ITEM.match(tail):
        items.append(
            (
                start,
                header.start(2) + m.start(),
                m[1],
            )
        )

    for i in range(start + 1, first):
        if m := _LOWER_ITEM.match(lines[i].lstrip()):
            items.append(
                (
                    i,
                    len(lines[i]) - len(lines[i].lstrip()),
                    m[1],
                )
            )

    labels = [
        v
        for _, _, v in items
    ]

    if (
        len(labels) < 2
        or labels != list("abcdefgh"[:len(labels)])
    ):
        return

    for i, offset, label in items:
        token = f"{prefix}{len(tokens)}Z"

        tokens[token] = label + "."

        lines[i] = (
            lines[i][:offset]
            + token
            + lines[i][offset + 2:]
        )


def _table_end(
    lines: list[str],
    start: int,
) -> int | None:
    depth = 0

    for index in range(start, len(lines)):
        line = lines[index]

        if index > start and _FENCE.match(line):
            return None

        for match in _TABLE_TAG.finditer(line):
            if match.group().startswith("</"):
                depth -= 1

                if depth == 0:
                    return (
                        index
                        if not line[match.end():].strip()
                        else None
                    )

                if depth < 0:
                    return None

            else:
                depth += 1

    return None


@dataclass(frozen=True)
class MarkupPlan:
    pages: list[str]
    tables: dict[str, str]

    def restore(self, text: str) -> str:
        if not self.tables:
            return text

        pattern = re.compile(
            "|".join(
                map(re.escape, self.tables)
            )
        )

        return pattern.sub(
            lambda m: self.tables[m.group()],
            text,
        )

    def restore_questions(
        self,
        questions: list[dict],
    ) -> list[dict]:
        def visit(value):
            if isinstance(value, str):
                return self.restore(value)

            if isinstance(value, list):
                return [
                    visit(item)
                    for item in value
                ]

            if isinstance(value, dict):
                result = {
                    key: visit(item)
                    for key, item in value.items()
                }

                if (
                    value.get("type") in {"text", "latex"}
                    and isinstance(
                        value.get("value"),
                        str,
                    )
                ):
                    if result["value"] != value["value"]:
                        blocks = _block(
                            result["value"]
                        )

                        if blocks:
                            result["type"] = blocks[0]["type"]

                return result

            return value

        return visit(questions)


def prepare_markup(
    pages: list[str],
    is_section: Callable[[str], bool],
    *,
    stop_at_end: bool = False,
) -> MarkupPlan:
    """Protect markup and preserve physical page boundaries."""

    prefix = "QUIZPDFTABLETOKEN"

    while any(
        prefix in page
        for page in pages
    ):
        prefix += "X"

    output: list[str] = []
    tables: dict[str, str] = {}

    fence: tuple[str, int] | None = None

    ended = False

    for page in pages:
        if ended:
            output.append("")
            continue

        lines = page.splitlines()
        result: list[str] = []

        index = 0

        while index < len(lines):
            line = lines[index]

            marker = _FENCE.match(line)

            if fence is not None:
                if (
                    marker
                    and marker[1][0] == fence[0]
                    and len(marker[1]) >= fence[1]
                    and not marker[2].strip()
                ):
                    fence = None

            elif marker:
                fence = (
                    marker[1][0],
                    len(marker[1]),
                )

            else:
                count = (
                    _count_question(lines, index)
                    if _STATEMENT.match(line)
                    else None
                )

                code = (
                    _code_question(lines, index)
                    if _CLASS.match(line)
                    else None
                )

                if count is not None or code is not None:
                    token = f"{prefix}{len(tables)}Z"

                    if count is not None:
                        index, tables[token], options = count

                        result.extend(
                            [token, *options]
                        )

                    else:
                        index, tables[token] = code

                        result.append(token)

                    continue

                if _TABLE_START.match(line):
                    end = _table_end(
                        lines,
                        index,
                    )

                    if end is not None:
                        token = (
                            f"{prefix}{len(tables)}Z"
                        )

                        tables[token] = "\n".join(
                            lines[index:end + 1]
                        )

                        result.append(token)

                        index = end + 1

                        continue

                _protect_question_items(
                    lines,
                    index,
                    tables,
                    prefix,
                    is_section,
                )

                line = _structural_line(
                    lines[index],
                    is_section,
                )

                if is_section(line):
                    end = _section_tail_end(
                        lines,
                        index,
                        line,
                        is_section,
                    )

                    if end > index:
                        line = " ".join(
                            [
                                line.strip(),
                                *[
                                    v.strip()
                                    for v in lines[index + 1:end + 1]
                                ],
                            ]
                        )

                        index = end

                expanded = expand_context_heading(
                    line,
                    lambda heading: bool(
                        question_range(heading)
                    ),
                )

                line = expanded[0]

                if len(expanded) > 1:
                    lines[index + 1:index + 1] = (
                        expanded[1:]
                    )

                if stop_at_end and line == "HẾT":
                    ended = True
                    break

            result.append(line)

            index += 1

        output.append(
            "\n".join(result)
        )

    return MarkupPlan(
        output,
        tables,
    )