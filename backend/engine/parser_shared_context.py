"""Locate explicit, bounded shared-context blocks before question parsing."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .quiz_parser import (
    CODE_FENCE,
    QUESTION_START,
    NUMBERED_START,
    EXAM_END,
    PAGE_NOISE,
    _clean_line,
    _normalize_heading,
    _is_answer_key_heading,
    _inline_options,
    following_anchored_options,
)


_RANGE_HEADING = re.compile(
    r"(?:"
    r"(?:DUA VAO|CAN CU VAO|SU DUNG|DOC|QUAN SAT|XET|CHO)\b"
    r".{0,240}?(?:DE TRA LOI|TRA LOI|DUNG CHO|CHO)\s+(?:CAC\s+)?CAU"
    r"|(?:DU KIEN|THONG TIN|NOI DUNG|TAI LIEU)\s+"
    r"(?:DUNG\s+)?CHUNG\s+CHO\s+(?:CAC\s+)?CAU"
    r"|(?:TRA LOI\s+)?CAC\s+CAU"
    r"|(?:USE|READ|REFER TO|CONSIDER|BASED ON)\b"
    r".{0,240}?(?:TO ANSWER|ANSWER|FOR)\s+QUESTIONS?"
    r"|(?:FOR\s+)?QUESTIONS"
    r")\s+(?:(?:TU|FROM)\s+)?"
    r"(\d{1,4})\s*(?:[-–—]|\bDEN\b|\bTO\b)\s*"
    r"(\d{1,4})[.:]?"
)

Position = tuple[int, int]


@dataclass(frozen=True)
class ScopedContext:
    start: int
    end: int
    instruction: str
    passage: str
    numbered_start: bool


@dataclass(frozen=True)
class ContextPlan:
    headings: dict[Position, ScopedContext]
    protected: frozenset[Position]


def question_range(line: str) -> tuple[int, int] | None:
    """Accept only standalone, explicitly ranged directives."""

    match = _RANGE_HEADING.fullmatch(
        _normalize_heading(line)
    )

    if not match:
        return None

    first, last = map(int, match.groups())

    return (first, last) if 0 < first < last else None


def locate_contexts(
    pages: list[str],
    is_section: Callable[[str], bool],
) -> ContextPlan:
    """Protect only blocks followed by an observed first question.

    Page/line positions are local to the supplied page strings.
    Fenced data is opaque. Unconfirmed blocks are not removed
    or reassigned.
    """

    headings: dict[Position, ScopedContext] = {}
    protected: set[Position] = set()

    pending: tuple[Position, int, int, str] | None = None

    body: list[str] = []
    positions: list[Position] = []

    in_code = False

    for page_index, page in enumerate(pages):
        lines = page.splitlines()

        for line_index, raw in enumerate(lines):
            pos = (page_index, line_index)
            line = _clean_line(raw)

            if line.startswith(CODE_FENCE) or in_code:
                if line.startswith(CODE_FENCE):
                    in_code = not in_code

                if pending is not None:
                    body.append(raw)
                    positions.append(pos)

                continue

            if (
                EXAM_END.fullmatch(line)
                or _is_answer_key_heading(line)
            ):
                return ContextPlan(
                    headings,
                    frozenset(protected),
                )

            bounds = question_range(line)

            if bounds is not None:
                pending = (
                    pos,
                    *bounds,
                    raw.strip(),
                )

                body = []
                positions = [pos]

                continue

            if is_section(line):
                pending = None
                body = []
                positions = []

                continue

            if pending is None:
                continue

            explicit = QUESTION_START.match(line)

            numbered = (
                NUMBERED_START.match(line)
                if not explicit
                else None
            )

            first = pending[1]

            if numbered:
                stem, inline = _inline_options(
                    numbered.group(2)
                )

                evidence = bool(
                    stem
                    and len(inline) >= 2
                    and all(
                        choice["text"]
                        for choice in inline
                    )
                ) or following_anchored_options(
                    lines,
                    line_index,
                )

                if not evidence:
                    numbered = None

            header = explicit or numbered

            if header:
                # No silent attachment to a later
                # or unrelated question.
                passage = "\n".join(body).strip("\n")

                if (
                    int(header.group(1)) == first
                    and passage.strip()
                ):
                    origin, start, end, instruction = pending

                    headings[origin] = ScopedContext(
                        start,
                        end,
                        instruction,
                        passage,
                        bool(numbered),
                    )

                    protected.update(positions)

                pending = None
                body = []
                positions = []

                continue

            positions.append(pos)

            if not PAGE_NOISE.fullmatch(line):
                body.append(raw)

    return ContextPlan(
        headings,
        frozenset(protected),
    )


def attach_context(
    questions: list[dict],
    context: ScopedContext,
) -> None:
    """Apply only to one ascending run; never resume after leaving it."""

    previous = context.start - 1

    for question in questions:
        number = question["question_id"]

        if (
            not context.start <= number <= context.end
            or number <= previous
            or question.get("section_instruction")
            or question.get("shared_passage")
        ):
            break

        question["section_instruction"] = (
            context.instruction
        )

        question["shared_passage"] = context.passage

        if (
            context.numbered_start
            and previous == context.start - 1
        ):
            question["parse_fallback"] = True

            question["requires_source_image"] = True

            warning = (
                "Ranh giới dữ kiện chung chưa chắc chắn; "
                "cần đối chiếu PDF gốc."
            )

            question["parser_warning"] = " ".join(
                part
                for part in (
                    question.get("parser_warning"),
                    warning,
                )
                if part
            )

        previous = number