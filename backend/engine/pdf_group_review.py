"""Render verified shared-context question groups for source review only."""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import pymupdf

from .parser_context_heading import expand_context_heading
from .parser_shared_context import question_range
from .pdf_layout import (
    ORDINAL_RE,
    QUESTION_RE,
    locate_in_lines,
    pdf_lines,
    question_segments,
)
from .pdf_render_policy import plan_crop_render
from .pdf_tools import (
    RedMarkConfig,
    _join_images,
    _render_segment,
)
from .pdf_tools import crop_question_pdf as _crop_question_pdf
from .quiz_parser import SECTION_START, _is_answer_key_heading


_SECTION = re.compile(
    r"^\s*(?:PHẦN|PHAN|PART|SECTION)\s+"
    r"(?:[IVXLCDM]+|\d+)\b",
    re.I,
)

_END = re.compile(
    r"^[-–—−*\s]*(?:HẾT|THE END|END)[-–—−*\s]*$",
    re.I,
)

_READ = re.compile(
    r"^Read the (?:following )?"
    r"(?:passage|text|flyer|leaflet)\b",
    re.I,
)

_READ_RANGE = re.compile(
    r"\b(?:questions|blanks)\s+from\s+"
    r"(\d{1,4})\s+to\s+(\d{1,4})[.:]?\s*$",
    re.I,
)

_MAX_PAGES = 3


def _reading_range(lines, position):
    text = lines[position]["text"].strip()

    if not _READ.match(text):
        return None

    for following in lines[position:position + 3]:

        if following is not lines[position]:

            value = following["text"].strip()

            if (
                QUESTION_RE.match(value)
                or SECTION_START.match(value)
                or _READ.match(value)
            ):
                break

            text += " " + value

        match = _READ_RANGE.search(text)

        if match and "mark the letter" in text.casefold():

            first, last = map(int, match.groups())

            if 0 < first < last:
                return first, last

    return None


def _events(page, index):

    if page.rotation:
        return None

    lines = pdf_lines(page)

    if not lines:
        return None

    events = []
    usable = []

    for position, line in enumerate(lines):

        text = line["text"].strip()
        y = line["bbox"][1]

        if (
            _END.fullmatch(text)
            or _is_answer_key_heading(text)
        ):
            events.append(
                (index, y, "boundary", None)
            )
            break

        if not ORDINAL_RE.match(text):
            usable.append(line)

        expanded = expand_context_heading(
            text,
            lambda t: bool(question_range(t)),
        )

        span = (
            question_range(expanded[0])
            or _reading_range(lines, position)
        )

        if span:

            events.append(
                (index, y, "group", span)
            )

        elif match := QUESTION_RE.match(text):

            events.append(
                (index, y, "question", int(match[1]))
            )

        elif (
            _SECTION.match(text)
            or SECTION_START.match(text)
            or _READ.match(text)
        ):

            events.append(
                (index, y, "boundary", None)
            )

    return usable, events


def shared_review_segments(
    document,
    number,
    first_page,
    padding,
):
    """Require an explicit range and complete ordered native headings.

    Show a verified group as a whole because its diagram may span
    multiple member questions vertically.

    Never apply group boundaries to answer-mark geometry.
    """

    if not 0 <= first_page < len(document):
        return None

    lo = max(
        0,
        first_page - _MAX_PAGES + 1,
    )

    hi = min(
        len(document),
        first_page + _MAX_PAGES,
    )

    by_page = {}
    events = []

    for index in range(lo, hi):

        data = _events(
            document[index],
            index,
        )

        if data is None:

            events.append(
                (index, 0.0, "boundary", None)
            )

            continue

        lines, local = data

        by_page[index] = lines
        events.extend(local)

    candidates = []

    for pos, (
        start_page,
        start_y,
        kind,
        span,
    ) in enumerate(events):

        if kind != "group" or start_page > first_page:
            continue

        first, last = span

        if (
            not first <= number <= last
            or last - first >= 12
        ):
            continue

        count = last - first + 1

        members = events[
            pos + 1:pos + 1 + count
        ]

        if (
            len(members) != count
            or any(
                e[2] != "question"
                for e in members
            )
        ):
            continue

        if [
            e[3] for e in members
        ] != list(range(first, last + 1)):
            continue

        if any(
            a[:2] >= b[:2]
            for a, b in zip(
                [events[pos], *members],
                members,
            )
        ):
            continue

        target = members[number - first]

        if target[0] != first_page:
            continue

        end_page = members[-1][0]

        if end_page - start_page >= _MAX_PAGES:
            continue

        # Require unique single-column question headings.

        locations = []

        for index, y, _, n in members:

            page = document[index]

            loc = locate_in_lines(
                page,
                n,
                by_page[index],
                "pymupdf",
            )

            if (
                not loc
                or loc["column_x"] != (
                    0.0,
                    page.rect.width,
                )
                or abs(
                    loc["question_start_y"] - y
                ) > 0.1
            ):
                break

            locations.append(loc)

        if len(locations) != count:
            continue

        after = pos + 1 + count

        following = (
            events[after]
            if after < len(events)
            else None
        )

        segments = []

        # Reuse established continuation logic
        # for the final member of the group.

        tail, _ = question_segments(
            document,
            last,
            end_page,
            padding,
        )

        tail_end = document[end_page].rect.y1

        if following and following[0] == end_page:

            tail_end = min(
                tail_end,
                following[1],
            )

        for index in range(
            start_page,
            end_page + 1,
        ):

            rect = document[index].rect

            top = (
                max(rect.y0, start_y - 1)
                if index == start_page
                else rect.y0
            )

            bottom = (
                tail_end
                if index == end_page
                else rect.y1
            )

            if (
                bottom <= top
                or index not in by_page
            ):
                break

            segments.append(
                (
                    index,
                    (
                        rect.x0,
                        top,
                        rect.x1,
                        bottom,
                    ),
                )
            )

        if len(segments) != end_page - start_page + 1:
            continue

        if not following or following[0] != end_page:

            for index, clip in tail[1:]:

                if (
                    index - start_page >= _MAX_PAGES
                    or index not in by_page
                ):
                    break

                bottom = clip[3]

                if following and index == following[0]:

                    bottom = min(
                        bottom,
                        following[1],
                    )

                if bottom > clip[1]:

                    segments.append(
                        (
                            index,
                            (*clip[:3], bottom),
                        )
                    )

                if following and index >= following[0]:
                    break

        candidates.append(segments)

    return (
        candidates[0]
        if len(candidates) == 1
        else None
    )


def crop_question_pdf(
    pdf_path,
    question_number,
    page_number,
    output_path,
    ocr_pages=None,
    config=None,
    *,
    review_group=False,
):
    """Use the original crop unless a native group is verified."""

    config = (
        config
        or RedMarkConfig.from_environment()
    )

    if review_group:

        first_page = (page_number or 1) - 1

        with pymupdf.open(pdf_path) as document:

            segments = shared_review_segments(
                document,
                question_number,
                first_page,
                config.crop_padding_points,
            )

            if segments:

                plan = plan_crop_render(
                    document,
                    segments,
                    config.dpi,
                )

                image = _join_images([
                    _render_segment(
                        document[index],
                        clip,
                        plan.dpi,
                    )
                    for index, clip in segments
                ])

                success, encoded = cv2.imencode(
                    ".png",
                    image,
                )

                if not success:
                    raise OSError(
                        "Could not encode source review image"
                    )

                path = Path(output_path)

                path.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                path.write_bytes(
                    encoded.tobytes()
                )

                return {
                    "image_path": str(path),
                    "page_number": first_page + 1,
                    "crop_coordinates": [
                        {
                            "page_number": index + 1,
                            "bbox": [
                                round(value, 2)
                                for value in clip
                            ],
                        }
                        for index, clip in segments
                    ],
                    "crop_status": "success",
                    "source": "pymupdf_shared_group",
                }

    return _crop_question_pdf(
        pdf_path,
        question_number,
        page_number,
        output_path,
        ocr_pages=ocr_pages,
        config=config,
        review_group=review_group,
    )