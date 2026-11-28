"""Restore verified OCR boundaries from searchable source PDFs."""

from __future__ import annotations

import logging
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

try:
    import pymupdf
except ImportError:
    import fitz as pymupdf


logger = logging.getLogger("quizpdf.parser_recovery")

HEADING = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*"
    r"(?:Question|Câu|Cau|Q)\s*(\d{1,4})"
    r"\s*[.:)\-]\s*(.+?)\s*(?:\*\*|__)?\s*$",
    re.I,
)

BARE_HEADING = re.compile(
    r"\b(?:Question|Câu|Cau|Q)\s*(\d{1,4})\s*[.:)\-]",
    re.I,
)

CHOICE = re.compile(
    r"^\s*[A-H][.):]\s+",
    re.I,
)

SECTION = re.compile(
    r"^\s*(?:Mark the letter|Read the following|"
    r"Choose the|Đọc đoạn|Chọn đáp án)",
    re.I,
)

_ANCHOR = re.compile(
    r"^\s*(?:Câu|Cau|Question|Q)\s*(\d{1,4})"
    r"(?:\s*\[(\d+)\])?\s*[.:)]\s*(.*)$",
    re.I,
)

_LABEL = re.compile(
    r"^\s*([a-h])\)\s*(\S.*)$"
)

_PART = re.compile(
    r"^\s*(?:PHẦN|PHAN|PART|SECTION)\s+"
    r"(?:[IVXLCDM]+|\d+)\b",
    re.I,
)

_EXPECTED = re.compile(
    r"(?<!\w)a\)\s*,\s*b\)\s*,\s*c\)\s*,\s*d\)"
)

_END_MARK = re.compile(
    r"^\s*[-–—−*\s]*(?:HẾT|THE END|END OF EXAM)"
    r"[-–—−*\s]*$",
    re.I,
)


@dataclass(frozen=True)
class RecoveredHeading:
    page_number: int
    question_number: int
    heading: str
    matched_next_line: str

    def as_dict(self) -> dict:
        return {
            "page_number": self.page_number,
            "question_number": self.question_number,
            "heading": self.heading,
            "matched_next_line": self.matched_next_line,
            "source": "pdf_text_layer",
        }


def _normalized(text: str) -> str:
    text = unicodedata.normalize(
        "NFKC", text
    ).casefold()

    return " ".join(re.findall(r"\w+", text))


def _is_anchor_candidate(line: str) -> bool:
    normalized = _normalized(line)

    return (
        len(normalized) >= 17
        and len(normalized.split()) >= 4
        and HEADING.match(line) is None
        and CHOICE.match(line) is None
        and SECTION.match(line) is None
        and "tailieudieuky" not in normalized
    )


def _anchor_matches(source: str, ocr: str) -> bool:
    left = _normalized(source)
    right = _normalized(ocr)

    if not left or not right:
        return False

    if left == right:
        return True

    shorter, longer = sorted(
        (left, right),
        key=len,
    )

    if (
        len(shorter) >= 20
        and shorter in longer
        and len(shorter) / len(longer) > 0.65
    ):
        return True

    return SequenceMatcher(
        None,
        left,
        right,
        autojunk=False,
    ).ratio() >= 0.87


def _source_headings(
    lines: list[str],
) -> dict[int, tuple[int, str]]:
    found = {}
    duplicates = set()

    for index, line in enumerate(lines):
        match = HEADING.match(line)

        if not match:
            continue

        number = int(match.group(1))

        if number in found:
            duplicates.add(number)
        else:
            found[number] = (
                index,
                line.strip(),
            )

    return {
        number: data
        for number, data in found.items()
        if number not in duplicates
    }


def _alignment_key(value):
    value = unicodedata.normalize(
        "NFKD",
        value.casefold().replace("đ", "d"),
    )

    return "".join(
        c for c in value if c.isalnum()
    )


def _prefix_match(a, b):
    a = _alignment_key(a)
    b = _alignment_key(b)

    n = min(len(a), len(b))

    return (
        n >= 20
        and SequenceMatcher(
            None,
            a[:n],
            b[:n],
            autojunk=False,
        ).ratio() >= 0.90
    )


def _restore_end(source, lines):
    """Restore an omitted exam terminator using exact trailing evidence."""

    ends = [
        i
        for i, line in enumerate(source)
        if _END_MARK.fullmatch(line)
    ]

    if (
        len(ends) != 1
        or any(_END_MARK.fullmatch(line) for line in lines)
    ):
        return

    tail = [
        s.strip()
        for s in source[ends[0] + 1:]
        if s.strip() and not s.strip().isdigit()
    ]

    used = [
        i
        for i, s in enumerate(lines)
        if s.strip()
    ]

    if (
        not tail
        or len(tail) > 4
        or len(used) < len(tail)
    ):
        return

    locations = used[-len(tail):]

    if all(
        _normalized(lines[i]) == _normalized(t)
        for i, t in zip(locations, tail)
    ):
        lines.insert(locations[0], "HẾT")


def _repair_statements(document, pages):
    """Repair statement boundaries only when all labels match the PDF."""

    from .parser_question_type import RULES, _fold

    from .parser_inline_media import (
        _images,
        _calibrate,
        _rect,
        _iou,
    )

    output = list(pages)

    active = False

    media_scale = None
    graphics = None
    attempted_scale = False

    for pn, page in enumerate(document):
        if pn >= len(pages):
            break

        if page.rotation:
            active = False
            continue

        lines = pages[pn].splitlines()

        source = page.get_text(
            "text",
            sort=True,
        ).splitlines()

        if pn == len(pages) - 1:
            _restore_end(source, lines)

        anchors = [
            (i, m)
            for i, line in enumerate(source)
            if (m := _ANCHOR.match(line))
        ]

        boundaries = [
            i
            for i, line in enumerate(lines)
            if (
                _ANCHOR.match(line)
                or _PART.match(line)
                or _END_MARK.fullmatch(line)
            )
        ]

        edits = []

        for j, lo in enumerate(boundaries):
            if _PART.match(lines[lo]):
                active = bool(
                    _EXPECTED.search(lines[lo])
                    and RULES["true_false"].search(
                        _fold(lines[lo])
                    )
                )
                continue

            m = _ANCHOR.match(lines[lo])

            if not active or not m:
                continue

            hi = (
                boundaries[j + 1]
                if j + 1 < len(boundaries)
                else len(lines)
            )

            region = lines[lo + 1:hi]

            if any(
                re.search(r"```|~~~", s)
                for s in region
            ):
                continue

            native = [
                (i, n)
                for i, n in anchors
                if (
                    n.group(1, 2) == m.group(1, 2)
                    and _prefix_match(n[3], m[3])
                )
            ]

            if len(native) != 1:
                continue

            start = native[0][0]

            stop = next(
                (
                    i
                    for i in range(start + 1, len(source))
                    if (
                        _ANCHOR.match(source[i])
                        or _PART.match(source[i])
                        or _END_MARK.fullmatch(source[i])
                    )
                ),
                len(source),
            )

            labels = [
                (i, n)
                for i in range(start + 1, stop)
                if (n := _LABEL.match(source[i]))
            ]

            if [n[1] for _, n in labels] != list("abcd"):
                continue

            found = []

            for _, n in labels:
                candidates = []

                for i, s in enumerate(region):
                    mark = _LABEL.match(s)

                    if mark:
                        if (
                            mark[1] == n[1]
                            and _prefix_match(n[2], mark[2])
                        ):
                            candidates.append(i)

                    elif (
                        s.strip()
                        and not re.search(r"[<>|`]", s)
                        and _prefix_match(n[2], s)
                    ):
                        candidates.append(i)

                if len(candidates) != 1:
                    break

                found.append(candidates[0])

            if (
                len(found) != 4
                or found != sorted(set(found))
            ):
                continue

            observed = [
                (i, n[1])
                for i, s in enumerate(region)
                if (n := _LABEL.match(s))
            ]

            if (
                any(
                    i != found[ord(label) - ord("a")]
                    for i, label in observed
                    if label in "abcd"
                )
                or any(
                    label not in "abcd"
                    for _, label in observed
                )
            ):
                continue

            prefix = region[:found[0]]

            body = []
            moved = []
            valid = True

            for k, i in enumerate(found):
                end = (
                    found[k + 1]
                    if k < 3
                    else len(region)
                )

                part = region[i:end]

                mark = _LABEL.match(part[0])

                part[0] = (
                    f"{'abcd'[k]}) "
                    + (mark[2] if mark else part[0].strip())
                )

                for s in part:
                    if not s.strip():
                        continue

                    if re.search(r"<[^>]+>", s):
                        images = list(_images(s))

                        if (
                            len(images) != 1
                            or images[0][3].strip() != s.strip()
                        ):
                            valid = False
                            break

                        if not attempted_scale:
                            attempted_scale = True

                            occurrences = {}
                            counts = Counter()

                            for p, text in enumerate(pages, 1):
                                for path, kind, box, markup in _images(text):
                                    occurrences[path] = (
                                        p,
                                        kind,
                                        box,
                                        markup,
                                    )
                                    counts[path] += 1

                            occurrences = {
                                path: item
                                for path, item in occurrences.items()
                                if counts[path] == 1
                            }

                            graphics = {
                                p.number + 1: (
                                    list(p.cluster_drawings())
                                    + [
                                        pymupdf.Rect(img["bbox"])
                                        for img in p.get_image_info()
                                        if min(
                                            img["width"],
                                            img["height"],
                                        ) >= 10
                                    ]
                                )
                                for p in document
                            }

                            media_scale = _calibrate(
                                list(document),
                                occurrences,
                                graphics,
                            )

                        if media_scale is None:
                            valid = False
                            break

                        rect = _rect(
                            images[0][2],
                            media_scale,
                        )

                        first_text = source[
                            labels[0][0]
                        ].strip()

                        boxes = page.search_for(first_text)

                        head_boxes = page.search_for(
                            source[start].strip()
                        )

                        stem = " ".join(
                            source[start:labels[0][0]]
                        )

                        if (
                            len(boxes) != 1
                            or len(head_boxes) != 1
                            or not re.search(
                                r"\b(?:hình|sơ đồ|biểu đồ|figure|"
                                r"diagram|graph|chart)\b",
                                stem,
                                re.I,
                            )
                            or not (
                                head_boxes[0].y0
                                <= rect.y0
                                < boxes[0].y0 - 5
                            )
                            or (rect & boxes[0]).get_area() > 0
                            or not any(
                                _iou(rect, g) >= 0.70
                                for g in graphics[pn + 1]
                            )
                        ):
                            valid = False
                            break

                        moved.append(s)

                    else:
                        body.append(s.strip())

                if not valid:
                    break

                native_lo = labels[k][0]

                native_hi = (
                    labels[k + 1][0]
                    if k < 3
                    else stop
                )

                source_body = " ".join([
                    labels[k][1][2],
                    *[
                        t.strip()
                        for t in source[native_lo + 1:native_hi]
                        if t.strip()
                        and not t.strip().isdigit()
                    ],
                ])

                ocr_body = " ".join([
                    part[0][3:],
                    *[
                        t.strip()
                        for t in part[1:]
                        if t.strip() and "<" not in t
                    ],
                ])

                similarity = SequenceMatcher(
                    None,
                    _alignment_key(source_body),
                    _alignment_key(ocr_body),
                    autojunk=False,
                ).ratio()

                if similarity < 0.85:
                    valid = False
                    break

            if valid:
                replacement = prefix + moved + body

                if replacement != region:
                    edits.append((
                        lo + 1,
                        hi,
                        replacement,
                    ))

        for lo, hi, region in reversed(edits):
            lines[lo:hi] = region

        if edits:
            logger.info(
                "parser=statement_alignment page=%d repaired=%d",
                pn + 1,
                len(edits),
            )

        output[pn] = "\n".join(lines)

    return output


def recover_pdf_headings(
    pdf_contents: bytes,
    page_texts: list[str],
) -> tuple[list[str], list[RecoveredHeading]]:
    """Augment OCR only when source boundaries can be verified."""

    result = list(page_texts)

    recovered: list[RecoveredHeading] = []

    if not pdf_contents.startswith(b"%PDF-"):
        return result, recovered

    try:
        document = pymupdf.open(
            stream=pdf_contents,
            filetype="pdf",
        )

    except (RuntimeError, ValueError, TypeError) as exc:
        logger.warning(
            "parser=pdf_recovery status=skipped reason=%s",
            type(exc).__name__,
        )
        return result, recovered

    with document:
        for page_index, original_text in enumerate(page_texts):
            if (
                page_index >= len(document)
                or not original_text.strip()
            ):
                continue

            source_lines = document[page_index].get_text(
                "text",
                sort=True,
            ).splitlines()

            source = _source_headings(source_lines)

            if not source:
                continue

            output_lines = original_text.splitlines()

            present = {
                int(match.group(1))
                for line in output_lines
                if (match := HEADING.match(line))
            }

            if not present & source.keys():
                continue

            for number, (
                source_index,
                heading_text,
            ) in sorted(source.items()):

                if number in present:
                    continue

                if any(
                    int(match.group(1)) == number
                    for line in output_lines
                    if (match := BARE_HEADING.search(line))
                ):
                    continue

                first_anchor = None

                for candidate in source_lines[source_index + 1:]:
                    if (
                        HEADING.match(candidate)
                        or SECTION.match(candidate)
                    ):
                        break

                    if _is_anchor_candidate(candidate):
                        first_anchor = candidate.strip()
                        break

                if first_anchor is None:
                    continue

                locations = [
                    index
                    for index, line in enumerate(output_lines)
                    if _anchor_matches(first_anchor, line)
                ]

                if len(locations) != 1:
                    continue

                anchor_index = locations[0]

                before = [
                    index
                    for index, line in enumerate(
                        output_lines[:anchor_index]
                    )
                    if (match := HEADING.match(line))
                    and int(match.group(1)) < number
                ]

                after = [
                    index
                    for index, line in enumerate(
                        output_lines[anchor_index:],
                        start=anchor_index,
                    )
                    if (match := HEADING.match(line))
                    and int(match.group(1)) > number
                ]

                if not before and not after:
                    continue

                nearest_before = max(
                    before,
                    default=-1,
                )

                nearest_after = min(
                    after,
                    default=len(output_lines),
                )

                if not (
                    nearest_before
                    < anchor_index
                    < nearest_after
                ):
                    continue

                output_lines.insert(
                    anchor_index,
                    heading_text,
                )

                present.add(number)

                recovered.append(
                    RecoveredHeading(
                        page_number=page_index + 1,
                        question_number=number,
                        heading=heading_text,
                        matched_next_line=first_anchor,
                    )
                )

            result[page_index] = "\n".join(output_lines)

        result = _repair_statements(
            document,
            result,
        )

    if recovered:
        logger.info(
            "parser=pdf_recovery status=completed "
            "recovered=%d numbers=%s",
            len(recovered),
            [item.question_number for item in recovered],
        )

    return result, recovered