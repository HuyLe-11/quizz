"""Optimize OCR-only PDF copies without modifying source documents."""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

import pymupdf

logger = logging.getLogger("quizpdf")

POLICY = "image_rewrite_240dpi_q92_v1"
FAST_SCAN_POLICY = "scan_long_edge_1800_jpeg55_v1"
NORMALIZED_SCAN_POLICY = "scan_normalized_900pt_1800px_jpeg55_v2"

CLEAN_SCAN_POLICY = "scan_remove_red_circle_v1"

THRESHOLD = 1024 * 1024
FAST_THRESHOLD = 128 * 1024
SCAN_LONG_EDGE_PIXELS = 1800
SCAN_LONG_EDGE_POINTS = 900


def enabled():
    return os.getenv(
        "PADDLEOCR_OPTIMIZE_TRANSPORT", "0"
    ) == "1"


def _fast_enabled():
    return os.getenv(
        "PADDLEOCR_FAST_SCAN_TRANSPORT", "0"
    ) == "1"


def _normalize_enabled():
    return os.getenv(
        "PADDLEOCR_NORMALIZE_SCAN_PAGE_SIZE", "0"
    ) == "1"


def _page_signature(page):
    return (
        tuple(page.rect),
        tuple(page.mediabox),
        tuple(page.cropbox),
        page.rotation,
        page.get_text("text", sort=False),
    )


def _signature(doc):
    return [
        _page_signature(page)
        for page in doc
    ]


def _scan_long_edge(page):
    if (
        page.rotation != 0
        or page.rect != page.mediabox
        or page.cropbox != page.mediabox
        or page.get_text("text").strip()
        or page.rect.is_empty
    ):
        return None

    for image in page.get_image_info():
        area = (
            pymupdf.Rect(image["bbox"]) & page.rect
        ).get_area()

        if area >= 0.90 * page.rect.get_area():
            return min(
                SCAN_LONG_EDGE_PIXELS,
                max(image["width"], image["height"]),
            )

    return None


def _strip_red_scan_circles(doc):
    """Remove only unfilled red circle annotations on scan pages."""

    removed = 0

    for page in doc:
        if (
            page.first_annot is None
            or _scan_long_edge(page) is None
        ):
            continue

        xrefs = []

        for annot in page.annots() or ():
            colors = annot.colors or {}
            stroke = colors.get("stroke") or []

            if (
                annot.type[0] == pymupdf.PDF_ANNOT_CIRCLE
                and len(stroke) == 3
                and stroke[0] >= 0.8
                and stroke[1] <= 0.2
                and stroke[2] <= 0.2
                and not colors.get("fill")
            ):
                xrefs.append(annot.xref)

        for xref in xrefs:
            page.delete_annot(
                page.load_annot(xref)
            )
            removed += 1

    return removed


def _compress_scan_pages(doc, normalize_size):
    edges = [
        _scan_long_edge(page)
        for page in doc
    ]

    if not any(
        edge is not None
        for edge in edges
    ):
        return None

    expected = _signature(doc)
    normalized_pages = set()

    with pymupdf.open() as result:
        for page, edge in zip(doc, edges):

            if edge is None:
                result.insert_pdf(
                    doc,
                    from_page=page.number,
                    to_page=page.number,
                )
                continue

            long_edge = max(
                page.rect.width,
                page.rect.height,
            )

            scale = edge / long_edge

            pix = page.get_pixmap(
                matrix=pymupdf.Matrix(scale, scale),
                colorspace=pymupdf.csRGB,
                alpha=False,
                annots=True,
            )

            page_scale = 1.0

            if (
                normalize_size
                and long_edge > SCAN_LONG_EDGE_POINTS
            ):
                page_scale = (
                    SCAN_LONG_EDGE_POINTS / long_edge
                )

            width = page.rect.width * page_scale
            height = page.rect.height * page_scale

            target = result.new_page(
                width=width,
                height=height,
            )

            target.insert_image(
                target.rect,
                stream=pix.tobytes(
                    "jpeg",
                    jpg_quality=55,
                ),
                keep_proportion=False,
            )

            if page_scale != 1.0:
                normalized_pages.add(page.number)

                bounds = (
                    0.0,
                    0.0,
                    width,
                    height,
                )

                expected[page.number] = (
                    bounds,
                    bounds,
                    bounds,
                    0,
                    "",
                )

                logger.info(
                    "paddleocr:scan_page_normalized "
                    "page=%d before=%.2fx%.2f "
                    "after=%.2fx%.2f pixels=%dx%d",
                    page.number + 1,
                    page.rect.width,
                    page.rect.height,
                    width,
                    height,
                    pix.width,
                    pix.height,
                )

        data = result.tobytes(
            garbage=4,
            deflate=True,
            no_new_id=True,
        )

    return data, expected, normalized_pages


def _matches_signature(
    document,
    expected,
    normalized_pages,
):
    actual = _signature(document)

    if len(actual) != len(expected):
        return False

    for index, (current, target) in enumerate(
        zip(actual, expected)
    ):
        if index not in normalized_pages:
            if current != target:
                return False

            continue

        if current[3:] != target[3:]:
            return False

        for box, expected_box in zip(
            current[:3],
            target[:3],
        ):
            if any(
                abs(a - b) > 0.02
                for a, b in zip(
                    box,
                    expected_box,
                )
            ):
                return False

    return True


def prepare_transport(
    source: Path,
    output: Path,
    max_bytes: int,
):
    """Create an OCR-only optimized copy when beneficial."""

    if max_bytes < 1:
        raise ValueError(
            "Invalid OCR upload limit"
        )

    fast = _fast_enabled()

    normalize_size = (
        fast and _normalize_enabled()
    )

    threshold = (
        FAST_THRESHOLD
        if fast
        else THRESHOLD
    )

    if not enabled():
        return source, None

    if source.resolve() == output.resolve():
        raise ValueError(
            "Transport output must differ from source"
        )

    policy = POLICY
    normalized_pages = set()
    removed = 0

    try:
        with pymupdf.open(source) as doc:
            if doc.needs_pass or not len(doc):
                return source, None

            expected = _signature(doc)

            # Work on the in-memory document only.
            # Never save changes back to source.

            removed = _strip_red_scan_circles(doc)

            clean = None

            if removed:
                clean = doc.tobytes(
                    garbage=4,
                    deflate=True,
                    no_new_id=True,
                )

            needs_normalization = (
                clean is not None
                and normalize_size
                and any(
                    _scan_long_edge(page) is not None
                    and max(
                        page.rect.width,
                        page.rect.height,
                    ) > SCAN_LONG_EDGE_POINTS
                    for page in doc
                )
            )

            # Prefer a lossless clean copy for small
            # marked scans. Avoid unnecessary JPEG
            # recompression of low-resolution text.

            if (
                clean is not None
                and len(clean) <= max_bytes
                and not needs_normalization
            ):
                data = clean
                policy = CLEAN_SCAN_POLICY

            else:
                if (
                    clean is None
                    and not normalize_size
                    and source.stat().st_size
                    <= min(threshold, max_bytes)
                ):
                    return source, None

                optimized = (
                    _compress_scan_pages(
                        doc,
                        normalize_size,
                    )
                    if fast
                    else None
                )

                if optimized is not None:
                    (
                        data,
                        expected,
                        normalized_pages,
                    ) = optimized

                    policy = (
                        NORMALIZED_SCAN_POLICY
                        if normalized_pages
                        else FAST_SCAN_POLICY
                    )

                    if removed:
                        policy += "_red_circle_free_v1"

                elif clean is not None:
                    data = clean
                    policy = CLEAN_SCAN_POLICY

                else:
                    if (
                        source.stat().st_size
                        <= min(threshold, max_bytes)
                    ):
                        return source, None

                    if not hasattr(
                        doc,
                        "rewrite_images",
                    ):
                        return source, None

                    doc.rewrite_images(
                        dpi_threshold=300,
                        dpi_target=240,
                        quality=92,
                        bitonal=False,
                    )

                    data = doc.tobytes(
                        garbage=4,
                        deflate=True,
                        no_new_id=True,
                    )

        # Removing red marks is a fidelity improvement,
        # even when the clean copy is not smaller.

        if (
            not removed
            and len(data) >= source.stat().st_size
        ):
            return source, None

        with pymupdf.open(
            stream=data,
            filetype="pdf",
        ) as checked:
            if not _matches_signature(
                checked,
                expected,
                normalized_pages,
            ):
                logger.warning(
                    "paddleocr:transport "
                    "status=signature_mismatch"
                )

                if removed:
                    raise RuntimeError(
                        "Clean scan signature mismatch"
                    )

                return source, None

    except (
        ValueError,
        RuntimeError,
        TypeError,
        AttributeError,
        pymupdf.FileDataError,
    ):
        if removed:
            raise

        logger.warning(
            "paddleocr:transport "
            "status=optimization_unavailable"
        )

        return source, None

    with output.open("xb") as file:
        file.write(data)

    if removed:
        logger.info(
            "paddleocr:scan_marks status=removed "
            "count=%d",
            removed,
        )

    logger.info(
        "paddleocr:transport status=optimized "
        "policy=%s before=%d after=%d "
        "normalized_pages=%d",
        policy,
        source.stat().st_size,
        len(data),
        len(normalized_pages),
    )

    return output, {
        "policy": policy,
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def validate_transport_batches(
    batches,
    max_bytes,
):
    """Reject oversized OCR batches before submission."""

    if not enabled():
        return

    for batch in batches:
        if batch.path.stat().st_size > max_bytes:
            raise ValueError(
                f"OCR batch exceeds configured size limit: "
                f"page {batch.start_page + 1}. "
                "Optimize the source PDF or adjust the upload limit."
            )