"""Opt-in transport-only PDF image optimization; never recognizes text."""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

import pymupdf

logger = logging.getLogger('quizpdf')

POLICY = 'image_rewrite_240dpi_q92_v1'
THRESHOLD = 1024 * 1024


def enabled():
    return os.getenv(
        'PADDLEOCR_OPTIMIZE_TRANSPORT', '0'
    ) == '1'


def _signature(doc):
    return [
        (
            tuple(p.rect),
            tuple(p.mediabox),
            tuple(p.cropbox),
            p.rotation,
            p.get_text('text', sort=False),
        )
        for p in doc
    ]


def prepare_transport(
    source: Path,
    output: Path,
    max_bytes: int,
):
    """Return (path, plan metadata); write only a smaller checked copy."""

    if max_bytes < 1:
        raise ValueError('Invalid OCR upload limit')

    if (
        not enabled()
        or source.stat().st_size <= min(THRESHOLD, max_bytes)
    ):
        return source, None

    if source.resolve() == output.resolve():
        raise ValueError(
            'Transport output must differ from source'
        )

    try:
        with pymupdf.open(source) as doc:
            if doc.needs_pass or not len(doc):
                return source, None

            if not hasattr(doc, 'rewrite_images'):
                return source, None

            before = _signature(doc)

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

        if len(data) >= source.stat().st_size:
            return source, None

        with pymupdf.open(
            stream=data,
            filetype='pdf',
        ) as checked:
            if _signature(checked) != before:
                logger.warning(
                    'paddleocr:transport status=signature_mismatch'
                )
                return source, None

    except (
        ValueError,
        RuntimeError,
        TypeError,
        AttributeError,
        pymupdf.FileDataError,
    ):
        logger.warning(
            'paddleocr:transport status=optimization_unavailable'
        )
        return source, None

    with output.open('xb') as f:
        f.write(data)

    logger.info(
        'paddleocr:transport status=optimized before=%d after=%d',
        source.stat().st_size,
        len(data),
    )

    return output, {
        'policy': POLICY,
        'sha256': hashlib.sha256(data).hexdigest(),
    }


def validate_transport_batches(
    batches,
    max_bytes,
):
    """Opt-in hard cap before any journal reservation or network request."""

    if not enabled():
        return

    for batch in batches:
        if batch.path.stat().st_size > max_bytes:
            raise ValueError(
                f'OCR batch exceeds configured size limit: '
                f'page {batch.start_page + 1}. '
                'Optimize the source PDF or adjust the upload limit.'
            )