"""Conservative markup preparation for structural parsing, not rendering."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .quiz_parser import (
    QUESTION_START,
    _is_answer_key_heading,
    _block,
)

from .parser_context_heading import (
    expand_context_heading,
)

from .parser_shared_context import question_range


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
    """Protect markup and normalize explicit context headings.

    Keep code fences opaque and preserve physical page indices.
    """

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

                line = _structural_line(
                    line,
                    is_section,
                )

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