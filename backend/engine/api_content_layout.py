"""Final API display normalization; no OCR or stored-data mutation."""

from __future__ import annotations

import re
import unicodedata


_READING = re.compile(
    r"^\s*(?:#{1,6}\s+)?(?:\*\*|__)?\s*Read\s+(?:the\s+)?"
    r"(?:following\s+)?(?:passage|text|flyer|leaflet|notice|"
    r"advertisement|brochure)\b",
    re.I,
)

_RANGE_END = re.compile(
    r"\b(?:questions|blanks|items)\s+(?:from\s+)?\d+\s*"
    r"(?:to|[-–—])\s*\d+\s*[.:]?(?:\*\*|__)?\s*$",
    re.I,
)

_BLOCK = re.compile(
    r"```|~~~|\$\$|\\\[|</?(?:table|pre|code|div|img)\b|!\[",
    re.I,
)

_HEADING = re.compile(
    r"^[ \t]*#{1,6}[ \t]+"
)

_SOURCE = re.compile(
    r"^\s*\((?:Adapted\s+from|Source\s*:|"
    r"Nguồn\s*:|Trích\s+từ).+\)\s*$",
    re.I,
)

_ITEM = re.compile(
    r"^(?:[-–—*•▪◦●]\s*)?"
    r"([A-Z][A-Za-z’'-]*(?: [A-Za-z’'-]+){0,2})"
    r":\s+(\S.*)$"
)

_BULLET = re.compile(
    r"^[-–—*•▪◦●]\s*"
)

_FOOTER = re.compile(
    r"(?im)^[ \t]*[-–—•]?[ \t]*"
    r"Thí sinh không được sử dụng tài liệu"
    r"[.;]?[ \t]*\n"
    r"(?:[ \t]*\n)*[ \t]*[-–—•]?[ \t]*"
    r"Giám thị không giải thích gì thêm"
    r"[.;]?[ \t]*(?=\n|$)"
)

_CREDIT = re.compile(
    r"^[ \t]*[-–—•]?[ \t]*Biên tập:[^\n]*(?:\n|$)",
    re.I,
)

_TABLE = re.compile(
    r"<table\b[^>]*>[\s\S]*?</table\s*>",
    re.I,
)

_CELL = re.compile(
    r"<t[dh]\b[^>]*>([\s\S]*?)</t[dh]\s*>",
    re.I,
)

_PAIR = re.compile(
    r"\s*(\d{1,4})[.):]\s*([A-H])\s*",
    re.I,
)


def _fold(text: str) -> str:
    return " ".join(
        "".join(
            c
            for c in unicodedata.normalize(
                "NFKD",
                text.upper().replace("Đ", "D"),
            )
            if not unicodedata.combining(c)
        ).split()
    )


def format_reading(text: str) -> str:
    """Promote observed logical line boundaries to paragraph breaks."""

    if not _READING.match(text) or _BLOCK.search(text):
        return text

    lines = text.splitlines()

    first = next(
        (
            i
            for i, s in enumerate(lines)
            if s.strip()
        ),
        None,
    )

    if (
        first is None
        or not _RANGE_END.search(lines[first])
    ):
        return text

    # Inline LaTeX is allowed.
    # Unbalanced or multiline formulas are not modified.

    if any(
        s.count("$") % 2
        or s.count(r"\(") != s.count(r"\)")
        for s in lines
    ):
        return text

    flyer = bool(
        re.search(
            r"\b(?:flyer|leaflet|notice|"
            r"advertisement|brochure)\b",
            lines[first],
            re.I,
        )
    )

    items = [
        _ITEM.fullmatch(s.strip())
        for s in lines
    ]

    labels = {
        m[1].casefold()
        for m in items
        if m
    }

    use_bullets = (
        flyer
        and len(labels) >= 2
        and any(
            m and _BULLET.match(s.strip())
            for m, s in zip(items, lines)
        )
    )

    result = []

    for i, line in enumerate(lines):
        current = line.strip()

        previous = (
            lines[i - 1].strip()
            if i else ""
        )

        item = (
            items[i]
            if use_bullets else None
        )

        sentence_boundary = (
            len(previous) >= 100
            and bool(
                re.search(
                    r'[.!?]["”\']?$',
                    previous,
                )
            )
            and bool(
                current
                and current[0].isupper()
            )
        )

        if previous and current and (
            i == first + 1
            or _HEADING.match(current)
            or _HEADING.match(previous)
            or _SOURCE.fullmatch(current)
            or _SOURCE.fullmatch(previous)
            or item
            or sentence_boundary
        ):
            result.append("")

        result.append(
            f"• {item[1]}: {item[2]}"
            if item
            else line
        )

    return "\n".join(result)


def trim_final_option(
    text: str,
    numbers: set[int],
) -> str:
    """Remove an administrative suffix only with explicit tail evidence."""

    if "```" in text or "~~~" in text:
        return text

    normalized = (
        text.replace("\r\n", "\n")
        .replace("\r", "\n")
    )

    match = _FOOTER.search(normalized)

    if not match:
        return text

    prefix = normalized[:match.start()].rstrip()

    open_tables = len(
        re.findall(
            r"<table\b",
            prefix,
            re.I,
        )
    )

    closed_tables = len(
        re.findall(
            r"</table\s*>",
            prefix,
            re.I,
        )
    )

    if not prefix or open_tables != closed_tables:
        return text

    tail = _CREDIT.sub(
        "",
        normalized[match.end():].strip(),
        count=1,
    ).strip()

    if not tail:
        return prefix

    if not _TABLE.fullmatch(tail):
        return text

    cells = _CELL.findall(tail)

    if not cells:
        return text

    header = _fold(
        re.sub(
            r"<[^>]+>",
            " ",
            cells[0],
        )
    )

    if not re.match(
        r"^(?:DAP AN(?: THAM KHAO)?|ANSWER KEY)"
        r"(?:\s|:|$)",
        header,
    ):
        return text

    pairs = [
        _PAIR.fullmatch(cell)
        for cell in cells[1:]
    ]

    if not pairs or not all(pairs):
        return text

    observed = [
        int(m[1])
        for m in pairs
        if m
    ]

    # Only accept a complete answer key with unique
    # question numbers matching the current exam.

    if (
        len(observed) != len(set(observed))
        or set(observed) != numbers
    ):
        return text

    return prefix


def normalize_exam_items(
    questions: list[dict],
) -> None:
    """Modify only the assembled response; retain IDs and answer metadata."""

    for q in questions:
        if isinstance(q.get("question"), str):
            q["question"] = format_reading(
                q["question"]
            )

    if not questions:
        return

    last = questions[-1]

    options = last.get("options")

    if (
        not isinstance(options, list)
        or not options
        or not isinstance(options[-1], dict)
    ):
        return

    option = options[-1]

    text = option.get("content")

    if not isinstance(text, str):
        return

    numbers = {
        q["question_id"]
        for q in questions
        if type(q.get("question_id")) is int
    }

    if len(numbers) != len(questions):
        return

    cleaned = trim_final_option(
        text,
        numbers,
    )

    if cleaned != text:
        last["options"] = [
            *options[:-1],
            {
                **option,
                "content": cleaned,
            },
        ]