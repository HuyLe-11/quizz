"""Align saved native evidence to question headings without native replay or OCR."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .parser_native_evidence_benchmark import (
    _read,
    _sha,
    _require,
    load_saved_chain,
)

from .engine.parser_question_scope import (
    build_question_scope_report,
)


def analyse_report(
    pdf_bytes,
    baseline,
    rich,
    saved,
):
    _require(
        saved['scope']
        == 'saved_native_evidence_inventory_only',

        'Wrong native report scope',
    )

    for k in (
        'filename',
        'source_sha256',
        'raw_ocr_sha256',
    ):
        _require(
            saved[k]
            == baseline[k]
            == rich[k],

            'Source identity mismatch: ' + k,
        )

    _require(
        _sha(pdf_bytes)
        == saved['source_sha256'],

        'PDF checksum mismatch',
    )

    raw = baseline['raw_page_texts']

    _require(
        _sha(
            json.dumps(
                raw,
                ensure_ascii=False,
                separators=(',', ':'),
            ).encode('utf-8')
        ) == saved['raw_ocr_sha256'],

        'Raw OCR checksum mismatch',
    )

    native = saved['native_report']

    _require(
        native['source_sha256']
        == saved['source_sha256'],

        'Native identity mismatch',
    )

    _require(
        native['coordinate_space']
        == 'pymupdf_unrotated_page_points',

        'Unexpected native coordinate space',
    )

    _require(
        len(raw)
        == len(
            baseline['normalized_page_texts']
        )
        == baseline['pdf_pages']
        == native['total_pages']
        == len(native['pages']),

        'Page count mismatch',
    )

    _require(
        saved['total_questions']
        == rich['total_questions']
        == len(baseline['questions']),

        'Question count mismatch',
    )

    _require(
        saved['total_content_blocks']
        == rich['rich_report'][
            'total_input_blocks'
        ],

        'Content count mismatch',
    )

    _require(
        saved['corrections_applied'] == 0,

        'Unexpected prior corrections',
    )

    _require(
        all(
            rich[k] is True

            for k in (
                'content_replay_identical',
                'formula_replay_identical',
                'table_replay_identical',
                'media_replay_identical',
            )
        ),

        'Prior regression flag failed',
    )

    report = build_question_scope_report(
        baseline['questions'],
        native,
    )

    return {
        'scope': (
            'saved_question_scope_alignment_only'
        ),

        'schema_version': 1,

        'filename': saved['filename'],

        'source_sha256': saved[
            'source_sha256'
        ],

        'raw_ocr_sha256': saved[
            'raw_ocr_sha256'
        ],

        'total_questions': saved[
            'total_questions'
        ],

        'total_content_blocks': saved[
            'total_content_blocks'
        ],

        'native_extractor_version': native[
            'pymupdf_version'
        ],

        'native_extraction_flags': native[
            'extraction_flags'
        ],

        'native_replay_performed': False,

        'prior_engine_replay_performed': False,

        'corrections_applied': 0,

        'question_scope_report': report,
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
    )

    for name in (
        'benchmark-root',
        'pdf',
        'report',
        'out',
    ):
        parser.add_argument(
            '--' + name,
            type=Path,
            required=True,
        )

    args = parser.parse_args()

    saved, digest = _read(
        args.report
    )

    rich_name = saved[
        'input_manifest'
    ]['rich']['filename']

    _require(
        isinstance(rich_name, str)

        and rich_name.endswith('.json')

        and not any(
            c in rich_name
            for c in '/\\:'
        ),

        'Invalid rich report filename',
    )

    baseline, rich, manifest = (
        load_saved_chain(
            args.benchmark_root,

            args.benchmark_root
            / '21.6E'
            / rich_name,
        )
    )

    _require(
        saved['input_manifest']
        == manifest,

        'Native input manifest mismatch',
    )

    _require(
        args.pdf.name
        == saved['filename'],

        'PDF filename mismatch',
    )

    result = analyse_report(
        args.pdf.read_bytes(),
        baseline,
        rich,
        saved,
    )

    result.update(
        input_report=args.report.name,
        input_native_sha256=digest,
        input_manifest=manifest,
    )

    with args.out.open(
        'x',
        encoding='utf-8',
    ) as out:
        json.dump(
            result,
            out,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )

        out.write('\n')

    report = result[
        'question_scope_report'
    ]

    print(
        json.dumps(
            {
                k: v

                for k, v in report.items()

                if k not in {
                    'events',
                    'decisions',
                    'excluded_lines',
                    'unassigned_line_ids',
                }
            },

            indent=2,
        )
    )


if __name__ == '__main__':
    main()