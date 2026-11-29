"""Conservative recovery of damaged inline A-D option markers."""
from __future__ import annotations

import re


_EXPLICIT = re.compile(
    r"(?<!\S)([A-D])[.):,][ \t]*"
)

# Balanced, single-line inline regions only.
# Do not rewrite their content.
_PROTECTED = re.compile(
    r"(?<![\\`])(?P<ticks>`+)(?!`)[^\n]*?(?<!`)(?P=ticks)(?!`)"
    r"|(?<![\\$])\$\$(?!\$)(?:\\.|[^\\\n])*?(?<!\\)\$\$(?!\$)"
    r"|(?<![\\$])\$(?!\$)(?:\\.|[^$\\\n])*\$(?!\$)"
    r"|(?<!\\)\\\(.*?\\\)|(?<!\\)\\\[.*?\\\]"
)


def outside_inline_matches(
    pattern,
    line,
    start=0,
    end=None,
):
    """Return matches outside balanced inline regions.

    All matches retain their original string coordinates.
    """

    matches = list(
        pattern.finditer(
            line,
            start,
            len(line) if end is None else end,
        )
    )

    if not matches or not any(
        c in line
        for c in ("$", "`", "\\")
    ):
        return matches

    spans = iter(
        match.span()
        for match in _PROTECTED.finditer(line)
    )

    span = next(spans, None)

    result = []

    for match in matches:

        while (
            span is not None
            and span[1] <= match.start()
        ):
            span = next(spans, None)

        if (
            span is None
            or match.end() <= span[0]
        ):
            result.append(match)

    return result


def recover_four_options(
    line: str,
) -> tuple[str, list[dict[str, str]]] | None:
    """Require explicit A and D and at least three explicit markers.

    Recover at most one missing interior marker,
    only if unambiguous.

    Do not change option content or infer correct answers.
    """

    if "\n" in line or "\r" in line:
        return None

    markers = outside_inline_matches(
        _EXPLICIT,
        line,
    )

    labels = [
        match.group(1)
        for match in markers
    ]

    if labels not in (
        list("ABCD"),
        list("ACD"),
        list("ABD"),
    ):
        return None

    if sum(
        line[match.start() + 1] == ","
        for match in markers
    ) > 1:
        return None

    if len(markers) == 3:

        if any(
            line[match.start() + 1] == ","
            for match in markers
        ):
            return None

        missing = (
            "B"
            if labels == list("ACD")
            else "C"
        )

        index = ord(missing) - ord("A")

        left = markers[index - 1].end()
        right = markers[index].start()

        bare = re.compile(
            r"(?<!\S)" + missing + r"[ \t]+"
        )

        candidates = outside_inline_matches(
            bare,
            line,
            left,
            right,
        )

        if len(candidates) != 1:
            return None

        markers.insert(
            index,
            candidates[0],
        )

    choices = []

    for index, marker in enumerate(markers):

        end = (
            markers[index + 1].start()
            if index < 3
            else len(line)
        )

        value = line[
            marker.end():end
        ].strip()

        if not value:
            return None

        choices.append({
            "label": "ABCD"[index],
            "text": value,
        })

    # Preserve the existing conservative restriction
    # for missing interior markers.
    if len(labels) == 3 and not all(
        r"\underline" in choice["text"]
        for choice in choices
    ):
        return None

    return (
        line[:markers[0].start()].strip(),
        choices,
    )
