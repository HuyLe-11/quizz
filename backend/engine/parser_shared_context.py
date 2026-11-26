"""Locate shared context before question parsing without guessing answers."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .quiz_parser import (
    CODE_FENCE,
    QUESTION_START,
    NUMBERED_START,
    SECTION_START,
    EXAM_END,
    PAGE_NOISE,
    _clean_line,
    _normalize_heading,
    _is_answer_key_heading,
    _inline_options,
    _match_option,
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

_VI_OBJECT = (
    r"(?:BANG(?: SO LIEU| DU LIEU)?|DU KIEN|THONG TIN|"
    r"DOAN VAN|DOAN TRICH|VAN BAN|HINH(?: VE| ANH)?|"
    r"BIEU DO|DO THI|SO DO|TINH HUONG|DOAN MA|"
    r"DOAN CHUONG TRINH|TAI LIEU|NOI DUNG)"
)

_EN_OBJECT = (
    r"(?:TABLE|DATA|INFORMATION|PASSAGE|TEXT|EXTRACT|"
    r"FIGURE|IMAGE|DIAGRAM|CHART|GRAPH|SCENARIO|CODE(?: SNIPPET)?)"
)

_IMPLICIT_VI = re.compile(
    r"(?:DUA VAO|CAN CU VAO|SU DUNG|DOC|QUAN SAT|XET) "
    + _VI_OBJECT
    + r"(?P<following> SAU(?: DAY)?)?"
    r"(?P<answer> (?:VA|DE) TRA LOI "
    r"(?:CAC )?CAU HOI(?: SAU(?: DAY)?)?)?[.:]?"
)

_IMPLICIT_EN = re.compile(
    r"(?:USE|READ|REFER TO|CONSIDER|BASED ON) THE "
    r"(?P<following>FOLLOWING )?"
    + _EN_OBJECT
    + r"(?P<answer> (?:AND|TO) ANSWER "
    r"(?:THE )?(?:FOLLOWING )?QUESTIONS?)?[.:]?"
)

_REFERENCE = re.compile(
    r"^(?:(?:DUA VAO|CAN CU VAO|THEO|SU DUNG) "
    + _VI_OBJECT
    + r" (?:O )?TREN"
    r"|(?:BASED ON|ACCORDING TO|USING|REFER TO) THE "
    + _EN_OBJECT
    + r" ABOVE)(?:\b|$)"
)


Position = tuple[int, int]


@dataclass(frozen=True)
class ScopedContext:
    start: int
    end: int | None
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

    return (
        (first, last)
        if 0 < first < last
        else None
    )


def implicit_context_heading(line: str) -> bool:
    """Match standalone directives, preserving legacy reading behavior."""

    normalized = _normalize_heading(line)

    match = (
        _IMPLICIT_VI.fullmatch(normalized)
        or _IMPLICIT_EN.fullmatch(normalized)
    )

    if not match:
        return False

    if not (
        match.group("following")
        or match.group("answer")
    ):
        return False

    # Existing unbounded reading directives
    # remain compatible.
    if (
        SECTION_START.match(_clean_line(line))
        and not match.group("answer")
    ):
        return False

    return True


def locate_contexts(
    pages: list[str],
    is_section: Callable[[str], bool],
) -> ContextPlan:
    """Protect only blocks followed by an observed first question."""

    headings: dict[Position, ScopedContext] = {}
    protected: set[Position] = set()

    pending: tuple[
        Position,
        int | None,
        int | None,
        str,
    ] | None = None

    body: list[str] = []
    positions: list[Position] = []

    in_code = False
    active_question = False

    labels: list[str] = []

    def observe(
        line: str,
        header: re.Match | None,
    ) -> None:
        nonlocal active_question, labels

        if header is not None:
            active_question = True
            labels = []

            _, inline = _inline_options(
                header.group(2)
            )

        elif active_question and len(labels) <= 8:
            _, inline = _inline_options(
                line,
                chr(ord("A") + len(labels)),
            )

            if not inline:
                choice = _match_option(line)

                if choice and choice[1]:
                    labels.append(choice[0])

        else:
            return

        labels.extend(
            c["label"]
            for c in inline
            if c["text"]
        )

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

            complete = (
                len(labels) >= 2
                and labels
                == list("ABCDEFGH"[:len(labels)])
            )

            implicit_candidate = (
                implicit_context_heading(line)
                and (
                    pending is not None
                    or not active_question
                    or complete
                )
            )

            if bounds is not None or implicit_candidate:
                first, last = (
                    bounds
                    if bounds is not None
                    else (None, None)
                )

                pending = (
                    pos,
                    first,
                    last,
                    raw.strip(),
                )

                body = []
                positions = [pos]

                continue

            section_boundary = is_section(line)

            if section_boundary or (
                pending is not None
                and pending[1] is None
                and SECTION_START.match(line)
            ):
                pending = None
                body = []
                positions = []

                if section_boundary:
                    active_question = False
                    labels = []

                continue

            explicit = QUESTION_START.match(line)

            numbered = (
                NUMBERED_START.match(line)
                if not explicit
                else None
            )

            if pending is None:
                observe(
                    line,
                    explicit or numbered,
                )

                continue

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
                number = int(header.group(1))

                passage = "\n".join(
                    body
                ).strip("\n")

                if (
                    number > 0
                    and (
                        first is None
                        or number == first
                    )
                    and passage.strip()
                ):
                    origin, _, end, instruction = pending

                    headings[origin] = ScopedContext(
                        number,
                        end,
                        instruction,
                        passage,
                        bool(numbered),
                    )

                    protected.update(positions)

                observe(line, header)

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


def _mark_review(
    question: dict,
    warning: str,
) -> None:
    question["parse_fallback"] = True
    question["requires_source_image"] = True

    existing = question.get(
        "parser_warning"
    ) or ""

    if warning not in existing:
        question["parser_warning"] = " ".join(
            part
            for part in (
                existing,
                warning,
            )
            if part
        )


def _references_context(question: dict) -> bool:
    blocks = question.get(
        "question_content"
    ) or []

    if not blocks:
        return False

    first = str(
        blocks[0].get("value", "")
    ).splitlines()

    return bool(
        first
        and _REFERENCE.match(
            _normalize_heading(first[0])
        )
    )


def attach_context(
    questions: list[dict],
    context: ScopedContext,
) -> None:
    """Attach within a declared range, or a conservative implicit run."""

    previous = context.start - 1

    implicit = context.end is None

    for question in questions:
        number = question["question_id"]

        first = previous == context.start - 1

        if (
            number < context.start
            or (
                context.end is not None
                and number > context.end
            )
            or number <= previous
            or question.get("section_instruction")
            or question.get("shared_passage")
        ):
            break

        if implicit and (
            number != previous + 1
            or (
                not first
                and not _references_context(question)
            )
        ):
            break

        question["section_instruction"] = (
            context.instruction
        )

        question["shared_passage"] = (
            context.passage
        )

        if implicit:
            _mark_review(
                question,
                "Phạm vi dữ kiện chung không ghi rõ; "
                "cần đối chiếu PDF gốc.",
            )

        elif context.numbered_start and first:
            _mark_review(
                question,
                "Ranh giới dữ kiện chung chưa chắc chắn; "
                "cần đối chiếu PDF gốc.",
            )

        previous = number