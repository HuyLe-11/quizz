"""Expand explicit shared-context heading variants for the legacy locator."""

from __future__ import annotations

import re
from typing import Callable


_VI = re.compile(
    r"^\s*(?:#{1,6}\s+)?"
    r"(?P<prefix>(?:Sử\s*dụng|Dùng|Dựa\s*vào|Đọc|Quan\s*sát|Xét)\s+"
    r"(?:các\s+)?"
    r"(?:thông tin|dữ kiện|dữ liệu|đoạn văn|bảng(?: số liệu)?|"
    r"hình(?: vẽ)?|sơ đồ|biểu đồ)\s+"
    r"(?:cho\s+)?(?:sau(?:\s+đây)?|dưới\s+đây)\s+"
    r"(?:(?:và|để)\s+)?(?:trả lời\s+|cho\s+)"
    r"(?:các\s+)?câu\s+)"
    r"(?:số\s+)?(?P<first>[0-9]{1,4})\s*"
    r"(?P<separator>[-–—−]|đến|tới|và)\s*"
    r"(?:câu\s+(?:số\s+)?)?(?P<last>[0-9]{1,4})"
    r"\s*[:：]\s*(?P<body>.*)$",
    re.I,
)

_EN = re.compile(
    r"^\s*(?:#{1,6}\s+)?"
    r"(?P<prefix>(?:Use|Read|Refer to|Study|Based on)\s+"
    r"(?:the\s+)?(?:following\s+"
    r"(?:information|data|passage|text|table|figure|chart|diagram)|"
    r"(?:information|data|passage|text|table|figure|chart|diagram)"
    r"\s+(?:provided\s+)?below)\s+"
    r"(?:(?:to|and)\s+)?(?:answer\s+|for\s+)questions?\s+)"
    r"(?:nos?\.?\s+)?(?P<first>[0-9]{1,4})\s*"
    r"(?P<separator>[-–—−]|to|through|and)\s*"
    r"(?:questions?\s+)?(?P<last>[0-9]{1,4})"
    r"\s*[:：]\s*(?P<body>.*)$",
    re.I,
)


def expand_context_heading(
    line: str,
    recognizes_range: Callable[[str], bool],
) -> list[str]:
    """Return a recognized heading and optional body; otherwise keep the line.

    Only contiguous ranges are represented. An explicit conjunction is
    converted only for two consecutive numbers. Body text is never repaired.
    """

    if re.fullmatch(
        r"\s*[-–—−]{3,}\s*THE END\s*[-–—−]{3,}\s*",
        line,
        re.I,
    ):
        return ["HẾT"]

    # Reuse the existing reading-section locator for explicit reading
    # instructions about other document formats.
    # Preserve the document format name.

    directive = re.match(
        r"^(\s*(?:#{1,6}\s+)?Read\s+the\s+(?:following\s+)?)("
        r"flyer|leaflet|notice|advertisement|brochure)\b"
        r"(?=.{0,160}\bmark\s+the\s+letter\b)",
        line,
        re.I,
    )

    if directive:

        return [
            line[:directive.start(2)]
            + "text ("
            + directive[2]
            + ")"
            + line[directive.end(2):]
        ]

    match = _VI.fullmatch(line)

    vietnamese = match is not None

    if match is None:
        match = _EN.fullmatch(line)

    if match is None:
        return [line]

    first = int(match["first"])
    last = int(match["last"])

    separator = match["separator"].casefold()

    if first < 1 or last <= first:
        return [line]

    if (
        separator in {"và", "and"}
        and last != first + 1
    ):
        return [line]

    body = match["body"]

    original = line[:match.start("body")].rstrip()

    span = f"{first}-{last}"

    if vietnamese:

        alternatives = (
            f"Sử dụng thông tin sau cho câu {span}:",
            f"Sử dụng thông tin sau để trả lời các câu {span}:",
            f"Sử dụng thông tin sau để trả lời câu {span}:",
            f"Dựa vào dữ kiện sau để trả lời câu {span}:",
        )

    else:

        alternatives = (
            f"Use the following information to answer questions {span}:",
            f"Use the following information for questions {span}:",
            f"Read the following passage and answer questions {span}:",
        )

    # Prefer the original wording, then the original directive with a
    # normalized range, before falling back to an equivalent directive.

    for candidate in (
        original,
        f"{match['prefix']}{span}:",
        *alternatives,
    ):

        if recognizes_range(candidate):

            if not body and candidate == original:
                return [line]

            return (
                [candidate, body]
                if body
                else [candidate]
            )

    # Do not modify the line if the installed locator cannot consume it.

    return [line]