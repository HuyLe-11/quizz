"""Review formatting-sensitive questions independently of subject."""
from __future__ import annotations

import re
import unicodedata

import pymupdf

from .pdf_layout import pdf_lines
from .quiz_parser import QUESTION_START, _is_answer_key_heading
from .parser_context_heading import expand_context_heading
from .parser_shared_context import question_range


_HEADING = re.compile(
    r"^[ \t]*#{1,6}[ \t]+"
    r"(?=(?:QUESTION|PART|SECTION|PHẦN|PHAN|PHÀN)\s+"
    r"(?:[IVXLCDM]+|\d+)(?:[. :)–—-]|$))",
    re.I,
)

_UNDERLINE = re.compile(
    r"\bunderlined\b|\bgạch\s+(?:chân|dưới)\b",
    re.I,
)

_FORMAT_REFERENCE = re.compile(
    r"\bunderlined\b|\bgạch\s+(?:chân|dưới)\b|"
    r"\bin\s+(?:bold|italics)\b|\bin\s+(?:đậm|nghiêng)\b",
    re.I,
)

_TEXT_UNDERLINE = re.compile(
    r"\bunderlined\s+(?:part|word|phrase|letter|text|passage)s?\b|"
    r"\b(?:phần|từ|cụm\s+từ|chữ|đoạn)\s+"
    r"(?:được\s+)?gạch\s+(?:chân|dưới)\b",
    re.I,
)

_WORD = re.compile(
    r"([^\W\d_]*)([ \t]*)"
    r"\$[ \t]*\\underline\{([^\W\d_]+)\}"
    r"[ \t]*\$([ \t]*)([^\W\d_]*)"
)

_LOW_LINE = "\u0332"

_END = re.compile(
    r"^[-–—−*\s]*(?:HẾT|THE END|END)[-–—−*\s]*$",
    re.I,
)


def _underlined_word(content: object) -> str | None:

    if not isinstance(content, list) or len(content) != 1:
        return None

    block = content[0]

    if (
        not isinstance(block, dict)
        or block.get("type") not in {"text", "latex"}
    ):
        return None

    value = block.get("value")

    if not isinstance(value, str):
        return None

    match = _WORD.fullmatch(
        unicodedata.normalize("NFC", value.strip())
    )

    if not match:
        return None

    prefix, left_gap, middle, right_gap, suffix = match.groups()

    if (
        not (prefix or suffix)
        or not all(
            part.isalpha()
            for part in (prefix, middle, suffix)
            if part
        )
        or max(len(prefix), len(middle), len(suffix)) < 2
    ):
        return None

    if len(prefix) == 1 and len(suffix) >= 2 and not right_gap:
        left_gap = ""

    if len(suffix) == 1 and len(prefix) >= 2 and not left_gap:
        right_gap = ""

    return prefix + left_gap + "".join(
        char + _LOW_LINE for char in middle
    ) + right_gap + suffix


def _context(question: dict) -> str:

    blocks = question.get("question_content") or []

    instruction = question.get("section_instruction") or ""

    return "\n".join([
        instruction if isinstance(instruction, str) else "",
        *[
            block["value"]
            for block in blocks
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("value"), str)
        ],
    ])


def _bad_glyph(text):
    return any(
        c == "\ufffd"
        or unicodedata.category(c) in {"Co", "Cs"}
        for c in text
    )


def _warn(question, message):

    # Preserve the previously inferred response type when
    # the new warning concerns source formatting only.
    if (
        question.get("type") == "fill_in"
        and not question.get("requires_source_image")
    ):
        question["source_format_review_only"] = True

    question["requires_source_image"] = True
    question["parse_fallback"] = True

    if not question.get("parser_warning"):
        question["parser_warning"] = message


def _source_risks(page):
    """Detect visual evidence without reconstructing its content."""

    if page.rotation:
        return []

    risks = []

    drawings = page.get_drawings()

    # Detect two-dimensional drawings and table grids.
    # Isolated thin underlines are not treated as diagrams.
    for rect in page.cluster_drawings(drawings=drawings):

        if rect.width < 8 or rect.height < 5:
            continue

        members = [
            drawing
            for drawing in drawings
            if rect.contains(drawing["rect"])
        ]

        # Ignore isolated empty rectangular answer fields.
        if len(members) == 1:

            drawing = members[0]
            items = drawing.get("items", [])

            if (
                len(items) == 1
                and items[0][0] == "re"
                and drawing.get("type") == "s"
                and not page.get_text(
                    "text",
                    clip=rect,
                ).strip()
            ):
                continue

        risks.append((rect, "visual"))

    # Detect meaningful embedded raster images.
    for image in page.get_image_info():

        rect = pymupdf.Rect(image["bbox"])

        if (
            min(image["width"], image["height"]) >= 10
            and rect.width >= 8
            and rect.height >= 5
        ):
            risks.append((rect, "visual"))

    flags = (
        pymupdf.TEXTFLAGS_DICT
        & ~pymupdf.TEXT_PRESERVE_IMAGES
        & ~pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE
    )

    spans = [
        span
        for block in page.get_text(
            "dict",
            flags=flags,
        )["blocks"]
        if block["type"] == 0
        for line in block["lines"]
        for span in line["spans"]
        if span["text"].strip()
    ]

    # Superscripts and undecoded glyphs can carry
    # information that plain text does not preserve.
    for span in spans:

        if (
            span["flags"] & pymupdf.TEXT_FONT_SUPERSCRIPT
            or _bad_glyph(span["text"])
        ):
            risks.append(
                (
                    pymupdf.Rect(span["bbox"]),
                    "formula",
                )
            )

    # Distinguish a possible fraction bar from an ordinary
    # underline by requiring mathematical content on both sides.
    for drawing in drawings:

        rect = drawing["rect"]

        if (
            not 3 <= rect.width <= page.rect.width * 0.5
            or rect.height > 2
        ):
            continue

        y = (rect.y0 + rect.y1) / 2

        above = False
        below = False

        for span in spans:

            box = pymupdf.Rect(span["bbox"])

            if (
                box.x0 < rect.x0 - 2
                or box.x1 > rect.x1 + 2
            ):
                continue

            value = span["text"].strip()

            if not (
                re.fullmatch(
                    r"[A-Za-zα-ωΑ-Ω]",
                    value,
                )
                or re.search(
                    r"[0-9=+−×÷π]",
                    value,
                )
            ):
                continue

            delta = span["origin"][1] - y

            above |= -12 <= delta <= -3
            below |= 3 <= delta <= 15

        if above and below:

            risks.append(
                (
                    pymupdf.Rect(
                        rect.x0,
                        y - 1,
                        rect.x1,
                        y + 1,
                    ),
                    "formula",
                )
            )

    return risks


def _review_native_regions(document, questions):
    """Use verified question order without rewriting question content."""

    previous = None

    for index, page in enumerate(document, 1):

        local = [
            q
            for q in questions
            if q.get("page_number") == index
        ]

        if not local:
            previous = None
            continue

        if not page.get_text().strip() or page.rotation:
            previous = None
            continue

        risks = _source_risks(page)

        if not risks:
            previous = local[-1]
            continue

        lines = pdf_lines(page)

        # Exclude answer keys and material after the exam.
        cutoff = min(
            (
                line["bbox"][1]
                for line in lines
                if _END.fullmatch(line["text"].strip())
                or _is_answer_key_heading(line["text"])
            ),
            default=page.rect.height,
        )

        headings = [
            (
                int(match[1]),
                line["bbox"][1],
            )
            for line in lines
            if line["bbox"][1] < cutoff
            and (
                match := QUESTION_START.match(
                    line["text"]
                )
            )
        ]

        numbers = [
            q.get(
                "source_question_number",
                q.get("question_id"),
            )
            for q in local
        ]

        exact = (
            [number for number, _ in headings] == numbers
            and all(
                a[1] < b[1]
                for a, b in zip(
                    headings,
                    headings[1:],
                )
            )
        )

        groups = []

        if exact:

            for i, q in enumerate(local):

                passage = q.get("shared_passage")

                if (
                    not passage
                    or (
                        i
                        and local[i - 1].get("shared_passage")
                        == passage
                    )
                ):
                    continue

                lo = headings[i - 1][1] if i else 0
                hi = headings[i][1]

                for line in lines:

                    y = line["bbox"][1]

                    if not lo <= y < hi:
                        continue

                    expanded = expand_context_heading(
                        line["text"],
                        lambda text: bool(
                            question_range(text)
                        ),
                    )

                    span = question_range(expanded[0])

                    if not span or span[0] != numbers[i]:
                        continue

                    members = [
                        member
                        for member in questions
                        if member.get("section_index")
                        == q.get("section_index")
                        and member.get("shared_passage")
                        == passage
                        and span[0]
                        <= member.get(
                            "source_question_number",
                            -1,
                        )
                        <= span[1]
                    ]

                    if [
                        member["source_question_number"]
                        for member in members
                    ] == list(
                        range(span[0], span[1] + 1)
                    ):
                        groups.append(
                            (y, hi, members)
                        )

                    break

        # These are review regions, not exact image ownership.
        # Use page-level review when the headings cannot be aligned.
        for box, kind in risks:

            if (
                box.y0 >= cutoff
                or box.y1 <= page.rect.height * 0.05
                or box.y0 >= page.rect.height * 0.94
            ):
                continue

            if not exact:

                targets = local

            else:

                shared = [
                    q
                    for lo, hi, members in groups
                    if lo <= box.y0 < hi
                    for q in members
                ]

                if shared:

                    targets = shared

                else:

                    targets = [
                        q
                        for i, q in enumerate(local)
                        if box.y1 > headings[i][1]
                        and box.y0 < (
                            headings[i + 1][1]
                            if i + 1 < len(headings)
                            else cutoff
                        )
                    ]

                    # A visual before the first heading may
                    # belong to a preceding cross-page question.
                    if (
                        previous is not None
                        and box.y1 <= headings[0][1]
                        and box.y0 >= page.rect.height * 0.10
                    ):
                        targets.append(previous)

            for q in targets:

                _warn(
                    q,
                    (
                        "PDF gốc có hình, bảng hoặc công thức "
                        "cần đối chiếu."
                        if kind == "visual"
                        else "PDF gốc có ký hiệu hoặc cấu trúc "
                        "công thức cần đối chiếu."
                    ),
                )

        previous = local[-1]


def review_document_format(
    pdf_contents: bytes,
    questions: list[dict],
) -> None:

    # Normalize known section headings.
    for question in questions:

        instruction = question.get("section_instruction")

        if isinstance(instruction, str):

            question["section_instruction"] = _HEADING.sub(
                "",
                instruction,
                count=1,
            )

    # Detect undecoded glyphs in the parsed content itself.
    for question in questions:

        blocks = list(
            question.get("question_content") or []
        )

        for option in question.get("mcp_options") or []:

            blocks.extend(
                option.get("content") or []
            )

        if (
            any(
                _bad_glyph(
                    str(block.get("value", ""))
                )
                for block in blocks
                if isinstance(block, dict)
            )
            or _bad_glyph(
                question.get("shared_passage") or ""
            )
        ):
            _warn(
                question,
                "Có ký hiệu chưa được giải mã; "
                "cần đối chiếu PDF gốc.",
            )

    try:

        with pymupdf.open(
            stream=pdf_contents,
            filetype="pdf",
        ) as document:

            scanned = {
                index
                for index, page in enumerate(document, 1)
                if not page.get_text().strip()
            }

            _review_native_regions(
                document,
                questions,
            )

    except (
        RuntimeError,
        ValueError,
        TypeError,
        AttributeError,
    ):
        return

    # Preserve the existing scan-format review behavior.
    for question in questions:

        if question.get("page_number") not in scanned:
            continue

        context = _context(question)

        if not _FORMAT_REFERENCE.search(context):
            continue

        if (
            _UNDERLINE.search(context)
            and _TEXT_UNDERLINE.search(context)
        ):

            for option in question.get("mcp_options") or []:

                if not isinstance(option, dict):
                    continue

                word = _underlined_word(
                    option.get("content")
                )

                if word is not None:

                    option["content"] = [
                        {
                            "type": "text",
                            "value": word,
                        }
                    ]

        question["requires_source_image"] = True

        question["parse_fallback"] = True

        if not question.get("parser_warning"):

            question["parser_warning"] = (
                "Câu hỏi phụ thuộc định dạng văn bản trên ảnh scan; "
                "cần đối chiếu PDF gốc."
            )