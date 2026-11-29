"""Replay native-text boundary recovery from verified saved reports."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import pymupdf

from .engine.parser_statement_recovery import (
    build_recovery_report,
    read_native_lines,
)


def analyse_report(
    pdf,
    baseline,
    combined,
):

    if (
        baseline.get('scope')
        != 'saved_ocr_pdf_parser_only'

        or combined.get('scope')
        != 'saved_combined_statement_analysis_only'
    ):

        raise ValueError(
            'Unexpected report scope'
        )

    for key in (
        'filename',

        'source_sha256',

        'raw_ocr_sha256',
    ):

        if baseline[key] != combined[key]:

            raise ValueError(
                'Report identity mismatch: ' + key
            )

    if (
        hashlib.sha256(pdf).hexdigest()

        != baseline['source_sha256']
    ):

        raise ValueError(
            'PDF checksum mismatch'
        )

    raw = baseline['raw_page_texts']

    pages = baseline['normalized_page_texts']

    checksum = hashlib.sha256(
        json.dumps(
            raw,

            ensure_ascii=False,

            separators=(',', ':'),
        ).encode('utf-8')
    ).hexdigest()

    if checksum != baseline['raw_ocr_sha256']:

        raise ValueError(
            'Raw OCR checksum mismatch'
        )

    with pymupdf.open(
        stream=pdf,

        filetype='pdf',
    ) as doc:

        if (
            len(doc) != len(raw)

            or len(raw) != len(pages)

            or len(pages) != baseline['pdf_pages']
        ):

            raise ValueError(
                'Page count mismatch'
            )

    questions = baseline['questions']

    text = combined['text_statements']

    table = combined['table_statements']

    ids = [
        d['composite_id']

        for d in baseline[
            'diagnostics'
        ][
            'question_type'
        ][
            'decisions'
        ]

        if d['question_type'] == 'true_false'
    ]

    if (
        combined['question_count'] != len(questions)

        or ids != [
            d['composite_id']

            for d in text['decisions']
        ]

        or [
            d['composite_id']

            for d in text['decisions']

            if d['status'] == 'deferred_table'
        ] != [
            d['composite_id']

            for d in table['decisions']
        ]
    ):

        raise ValueError(
            'Statement identity mismatch'
        )

    text_count = sum(
        c['content'] is not None

        for d in text['decisions']

        for c in d['candidates']
    )

    table_count = sum(
        len(t['statements'])

        for d in table['decisions']

        for t in d['tables']
    )

    if (
        text_count != text['bounded_statements']

        or table_count != table['bounded_statements']

        or combined['combined_bounded_statements']
        != text_count + table_count
    ):

        raise ValueError(
            'Statement count mismatch'
        )

    native = (
        read_native_lines(pdf)

        if any(
            d['status'] == 'partial'

            for d in text['decisions']
        )

        else []
    )

    recovery = build_recovery_report(
        questions,

        pages,

        text,

        native,
    )

    return {
        'scope': (
            'saved_statement_boundary_recovery_only'
        ),

        'filename': baseline['filename'],

        'source_sha256': baseline['source_sha256'],

        'raw_ocr_sha256': checksum,

        'question_count': len(questions),

        'text_statements': text,

        'table_statements': table,

        'boundary_recovery': recovery,

        'previous_bounded_statements': (
            text_count + table_count
        ),

        'combined_bounded_statements': (
            text_count

            + table_count

            + recovery['added_bounded_statements']
        ),
    }


def main():

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    for name in (
        'pdf',

        'report',

        'combined-report',

        'out',
    ):

        parser.add_argument(
            '--' + name,

            required=True,

            type=Path,
        )

    args = parser.parse_args()

    baseline = json.loads(
        args.report.read_text(
            encoding='utf-8-sig'
        )
    )

    combined = json.loads(
        args.combined_report.read_text(
            encoding='utf-8-sig'
        )
    )

    if combined.get('input_report') != args.report.name:

        raise ValueError(
            'Baseline filename mismatch'
        )

    result = analyse_report(
        args.pdf.read_bytes(),

        baseline,

        combined,
    )

    result.update(
        input_report=args.report.name,

        input_combined_report=args.combined_report.name,
    )

    with args.out.open(
        'x',

        encoding='utf-8',
    ) as f:

        json.dump(
            result,

            f,

            ensure_ascii=False,

            indent=2,
        )

        f.write('\n')

    print(
        json.dumps(
            {
                k: v

                for k, v in result[
                    'boundary_recovery'
                ].items()

                if k != 'decisions'
            },

            indent=2,
        )
    )

    print(
        'Combined bounded statements:',

        result['combined_bounded_statements'],
    )


if __name__ == '__main__':

    main()