"""Lossless lexical segmentation of a single source string (not a renderer)."""
from __future__ import annotations

import re

TAG = re.compile(
    r"</?[A-Za-z][\w:-]*(?=[\s/>])"
    r"(?:[^<>\"']|\"[^\"]*\"|'[^']*')*>"
)

TABLE_TAG = re.compile(
    r"</?table(?=[\s/>])",
    re.I,
)

IMAGE_DIV = re.compile(
    r"<div\b[^>]*>\s*"
    r"<img\b(?:[^<>\"']|\"[^\"]*\"|'[^']*')*>"
    r"\s*</div\s*>",
    re.I,
)

MD_IMAGE = re.compile(
    r"!\[[^\]\n]*\]\([^()\n]+\)"
)

FENCE = re.compile(
    r"[ \t]{0,3}(`{3,}|~{3,})[^\n]*"
)

PIPE_ROW = re.compile(
    r"[ \t]*\|[^\n]*\|[ \t]*\r?(?=\n|$)"
)

SPECIAL = re.compile(
    r"[<$`\\!~]|^[ \t]{0,3}(?=[`~|])",
    re.M,
)


def _escaped(s, i):

    n = 0

    while i > 0 and s[i - 1] == "\\":
        n += 1
        i -= 1

    return n % 2 == 1


def _table_end(s, i):

    depth = 0

    for m in TAG.finditer(s, i):

        if not TABLE_TAG.match(m[0]):
            continue

        depth += (
            -1 if m[0].startswith("</") else 1
        )

        if depth == 0:
            return m.end(), []

    return len(s), ["unclosed_html_table"]


def _formula(
    s,
    i,
    opening,
    closing,
    multiline,
):

    start = i + len(opening)

    stop = (
        len(s)
        if multiline
        else s.find("\n", start)
    )

    if stop == -1:
        stop = len(s)

    j = start

    while True:

        j = s.find(closing, j, stop)

        if j == -1:

            return (
                stop,
                "unknown",
                ["unclosed_formula_delimiter"],
            )

        if not _escaped(s, j):

            if (
                closing == "$"
                and s.startswith("$$", j)
            ):

                return (
                    j,
                    "unknown",
                    ["ambiguous_formula_delimiter"],
                )

            if not s[start:j].strip():

                return (
                    j + len(closing),
                    "unknown",
                    ["empty_formula"],
                )

            return (
                j + len(closing),
                "formula",
                [],
            )

        j += len(closing)


def _token(s, i):

    line_start = (
        i == 0
        or s[i - 1] == "\n"
    )

    if line_start:

        f = FENCE.match(s, i)

        if f:

            marker = f[1]

            close = re.compile(
                r"^[ \t]{0,3}"
                + re.escape(marker[0])
                + "{"
                + str(len(marker))
                + r",}[ \t]*\r?(?=\n|$)",
                re.M,
            )

            m = close.search(
                s,
                f.end(),
            )

            return (
                (m.end(), "code", [])
                if m
                else (
                    len(s),
                    "code",
                    ["unclosed_code_fence"],
                )
            )

        m = PIPE_ROW.match(s, i)

        if m:

            end = m.end()

            while (
                end < len(s)
                and s[end] == "\n"
            ):

                nxt = PIPE_ROW.match(
                    s,
                    end + 1,
                )

                if not nxt:
                    break

                end = nxt.end()

            return (
                end,
                "table",
                ["markdown_table_candidate"],
            )

    if _escaped(s, i):
        return None

    if s[i] == "<":

        m = IMAGE_DIV.match(s, i)

        if m:
            return m.end(), "image", []

        m = TAG.match(s, i)

        if m:

            if (
                TABLE_TAG.match(m[0])
                and not m[0].startswith("</")
            ):

                end, issues = _table_end(s, i)

                return end, "table", issues

            if re.match(
                r"<img(?=[\s/>])",
                m[0],
                re.I,
            ):

                return m.end(), "image", []

            return m.end(), "markup", []

        if re.match(
            r"<(?:table|img)(?=[\s/>])",
            s[i:],
            re.I,
        ):

            return (
                len(s),
                "unknown",
                ["malformed_html_opening"],
            )

    if s.startswith("![", i):

        m = MD_IMAGE.match(s, i)

        if m:
            return m.end(), "image", []

        return (
            i + 2,
            "unknown",
            ["unresolved_markdown_image"],
        )

    if s[i] == "`":

        run = re.match(
            r"`+",
            s[i:],
        )[0]

        close = re.compile(
            r"(?<!`)"
            + re.escape(run)
            + r"(?!`)"
        )

        m = close.search(
            s,
            i + len(run),
        )

        if m:
            return m.end(), "code", []

        return (
            i + len(run),
            "unknown",
            ["unclosed_inline_code"],
        )

    for opening, closing, multi in (
        ("$$", "$$", True),
        (r"\[", r"\]", True),
        (r"\(", r"\)", False),
        ("$", "$", False),
    ):

        if s.startswith(opening, i):

            return _formula(
                s,
                i,
                opening,
                closing,
                multi,
            )

    return None


def tokenize_content(
    source: str,
    owner_id: str,
) -> list[dict]:

    if (
        not isinstance(source, str)
        or not isinstance(owner_id, str)
        or not owner_id
    ):

        raise ValueError(
            "Invalid source or owner identity"
        )

    result = []

    def emit(start, end, kind, issues):

        if end > start:

            result.append({
                "block_id": (
                    f"{owner_id}:B{len(result) + 1:03d}"
                ),

                "type": kind,

                "source_text": source[start:end],

                "start_offset": start,

                "end_offset": end,

                "issues": issues,
            })

    cursor = search = 0

    while search < len(source):

        m = SPECIAL.search(
            source,
            search,
        )

        if not m:
            break

        i = m.start()

        token = _token(
            source,
            i,
        )

        if token is None:

            search = i + 1
            continue

        end, kind, issues = token

        if end <= i:

            raise ValueError(
                "Tokenizer failed to advance"
            )

        emit(
            cursor,
            i,
            "text",
            [],
        )

        emit(
            i,
            end,
            kind,
            issues,
        )

        cursor = search = end

    emit(
        cursor,
        len(source),
        "text",
        [],
    )

    validate_blocks(
        source,
        result,
    )

    return result


def validate_blocks(source, blocks):

    cursor = 0

    seen = set()

    for block in blocks:

        lo = block["start_offset"]
        hi = block["end_offset"]

        identity = block["block_id"]

        if (
            lo != cursor

            or not lo < hi <= len(source)

            or block["source_text"] != source[lo:hi]

            or identity in seen
        ):

            raise ValueError(
                "Invalid content block partition"
            )

        seen.add(identity)

        cursor = hi

    if cursor != len(source):

        raise ValueError(
            "Incomplete content block partition"
        )