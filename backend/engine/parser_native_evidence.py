"""Read-only native PDF text evidence, never OCR or correction."""
from __future__ import annotations

import hashlib
import math
import unicodedata
from collections import Counter

import pymupdf


def _geometry(values, length):
    result = [float(v) for v in values]

    if (
        len(result) != length
        or not all(map(math.isfinite, result))
    ):
        raise ValueError("Invalid native geometry")

    return result


def _bbox(values):
    box = _geometry(values, 4)

    if box[0] > box[2] or box[1] > box[3]:
        raise ValueError("Inverted native bbox")

    return box


def _char_issues(text):
    issues = set()

    for c in text:
        category = unicodedata.category(c)

        if c == "\ufffd":
            issues.add("replacement_character")

        if category == "Co":
            issues.add("private_use_character")

        if category == "Cs":
            issues.add("surrogate_character")

        if category == "Cc" and c not in "\n\r\t":
            issues.add("unexpected_control_character")

    return sorted(issues)


def build_native_evidence(pdf_bytes):
    digest = hashlib.sha256(pdf_bytes).hexdigest()

    flags = (
        pymupdf.TEXTFLAGS_RAWDICT
        & ~pymupdf.TEXT_PRESERVE_IMAGES
        & ~pymupdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE
    )

    pages = []
    totals = Counter()
    all_issues = Counter()

    with pymupdf.open(
        stream=pdf_bytes,
        filetype="pdf",
    ) as doc:

        if doc.needs_pass:
            raise ValueError(
                "Password-protected PDF is unsupported"
            )

        for page in doc:
            number = page.number + 1

            prefix = f"P{number:04d}"

            raw = page.get_text(
                "rawdict",
                flags=flags,
                sort=False,
            )

            lines = []
            counts = Counter()
            issues = Counter()

            for bi, block in enumerate(
                raw["blocks"], 1
            ):
                if block["type"] != 0:
                    continue

                counts["text_blocks"] += 1

                for li, line in enumerate(
                    block["lines"], 1
                ):
                    lid = (
                        f"{prefix}:B{bi:04d}:L{li:04d}"
                    )

                    spans = []
                    cursor = 0

                    for si, span in enumerate(
                        line["spans"], 1
                    ):
                        sid = f"{lid}:S{si:04d}"

                        chars = []
                        start = cursor

                        for ci, char in enumerate(
                            span["chars"], 1
                        ):
                            text = char["c"]

                            if (
                                not isinstance(text, str)
                                or not text
                            ):
                                raise ValueError(
                                    "Invalid native character"
                                )

                            warnings = _char_issues(
                                text
                            )

                            box = _bbox(char["bbox"])

                            if (
                                not text.isspace()
                                and (
                                    box[0] == box[2]
                                    or box[1] == box[3]
                                )
                            ):
                                warnings.append(
                                    "degenerate_character_bbox"
                                )

                            chars.append({
                                "char_id": (
                                    f"{sid}:C{ci:04d}"
                                ),

                                "text": text,

                                "start_offset": cursor,

                                "end_offset": (
                                    cursor + len(text)
                                ),

                                "bbox": box,

                                "origin": _geometry(
                                    char["origin"], 2
                                ),

                                "synthetic": char.get(
                                    "synthetic"
                                ),

                                "issues": warnings,
                            })

                            cursor += len(text)

                            counts[
                                "character_records"
                            ] += 1

                            counts[
                                "codepoints"
                            ] += len(text)

                            counts[
                                "non_whitespace_codepoints"
                            ] += sum(
                                not c.isspace()
                                for c in text
                            )

                            counts[
                                "synthetic_records"
                            ] += (
                                char.get("synthetic")
                                is True
                            )

                            issues.update(warnings)

                        if span.get("alpha") == 0:
                            issues["zero_alpha_span"] += 1

                        spans.append({
                            "span_id": sid,

                            "text": "".join(
                                c["text"]
                                for c in chars
                            ),

                            "start_offset": start,

                            "end_offset": cursor,

                            "bbox": _bbox(
                                span["bbox"]
                            ),

                            "origin": _geometry(
                                span["origin"], 2
                            ),

                            "font": span["font"],

                            "size": _geometry(
                                [span["size"]], 1
                            )[0],

                            "flags": span["flags"],

                            "color": span.get("color"),

                            "alpha": span.get("alpha"),

                            "char_flags": span.get(
                                "char_flags"
                            ),

                            "bidi": span.get("bidi"),

                            "chars": chars,
                        })

                        counts["spans"] += 1

                    lines.append({
                        "line_id": lid,

                        "block_index": bi,

                        "bbox": _bbox(line["bbox"]),

                        "direction": _geometry(
                            line["dir"], 2
                        ),

                        "writing_mode": line["wmode"],

                        "text": "".join(
                            s["text"]
                            for s in spans
                        ),

                        "spans": spans,
                    })

                    counts["lines"] += 1

            status = (
                "no_native_text"

                if not counts[
                    "non_whitespace_codepoints"
                ]

                else "requires_review"

                if issues

                else "native_text_present"
            )

            pages.append({
                "page": number,

                "status": status,

                "rotation": page.rotation,

                "mediabox": _bbox(
                    page.mediabox
                ),

                "cropbox": _bbox(
                    page.cropbox
                ),

                "rotated_rect": _bbox(
                    page.rect
                ),

                "unrotated_rect": _bbox(
                    page.rect
                    * page.derotation_matrix
                ),

                "rotation_matrix": _geometry(
                    page.rotation_matrix, 6
                ),

                "derotation_matrix": _geometry(
                    page.derotation_matrix, 6
                ),

                "counts": dict(counts),

                "issues": dict(issues),

                "lines": lines,
            })

            totals.update(counts)

            all_issues.update(issues)

    return {
        "schema_version": 1,

        "source_sha256": digest,

        "extractor": "pymupdf_rawdict",

        "pymupdf_version": (
            pymupdf.VersionBind
        ),

        "unicode_database_version": (
            unicodedata.unidata_version
        ),

        "extraction_flags": flags,

        "coordinate_space": (
            "pymupdf_unrotated_page_points"
        ),

        "ordering": (
            "rawdict_unsorted_extraction_order"
        ),

        "offset_unit": (
            "python_unicode_codepoints_relative_to_line"
        ),

        "total_pages": len(pages),

        "page_statuses": dict(
            Counter(
                p["status"]
                for p in pages
            )
        ),

        "counts": dict(totals),

        "issues": dict(all_issues),

        "pages": pages,
    }