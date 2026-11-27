"""Replay question scopes and align saved fields to native character evidence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .parser_native_evidence_benchmark import (
    _read,
    _require,
    load_saved_chain,
)

from .parser_question_scope_benchmark import (
    analyse_report as replay_scope,
)

from .engine.parser_field_alignment import (
    build_field_alignment,
)


def analyse_report(
    pdf,
    baseline,
    rich,
    unified,
    content,
    native,
    scope,
):
    replay = replay_scope(
        pdf,
        baseline,
        rich,
        native,
    )

    saved = {
        k: v
        for k, v in scope.items()
        if k not in {
            'input_report',
            'input_native_sha256',
            'input_manifest',
        }
    }

    _require(
        replay == saved,
        'Question scope replay mismatch',
    )

    for report in (unified, content):
        for key in (
            'filename',
            'source_sha256',
            'raw_ocr_sha256',
        ):
            _require(
                report[key] == baseline[key],
                'Source identity mismatch: ' + key,
            )

    result = build_field_alignment(
        baseline['questions'],
        unified['unified_statements'],
        content['fields'],
        native['native_report'],
        scope['question_scope_report'],
    )

    _require(
        result['total_fields']
        == content['total_fields']
        == rich['total_fields'],
        'Field count mismatch',
    )

    _require(
        result['total_source_blocks']
        == content['total_blocks']
        == rich['total_blocks'],
        'Block count mismatch',
    )

    return {
        'scope': 'saved_field_character_alignment_only',
        'schema_version': 1,
        'filename': baseline['filename'],
        'source_sha256': baseline['source_sha256'],
        'raw_ocr_sha256': baseline['raw_ocr_sha256'],
        'total_questions': len(baseline['questions']),
        'native_extractor_version': native[
            'native_report'
        ][
            'pymupdf_version'
        ],
        'question_scope_replay_identical': True,
        'corrections_applied': 0,
        'field_alignment_report': result,
    }


def safe_path(root, folder, name):
    _require(
        isinstance(name, str)
        and name.endswith('.json')
        and not any(c in name for c in '/\\:'),
        'Invalid report name',
    )

    return root / folder / name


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

    a = parser.parse_args()

    scope, scope_sha = _read(a.report)

    manifest = scope['input_manifest']

    baseline, rich, verified = load_saved_chain(
        a.benchmark_root,
        safe_path(
            a.benchmark_root,
            '21.6E',
            manifest['rich']['filename'],
        ),
    )

    _require(
        manifest == verified,
        'Scope manifest mismatch',
    )

    native, native_sha = _read(
        safe_path(
            a.benchmark_root,
            '21.6F.1',
            scope['input_report'],
        )
    )

    _require(
        native_sha == scope['input_native_sha256']
        and native['input_manifest'] == manifest,
        'Native manifest mismatch',
    )

    def load(key, folder):
        report, digest = _read(
            safe_path(
                a.benchmark_root,
                folder,
                manifest[key]['filename'],
            )
        )

        _require(
            digest == manifest[key]['sha256'],
            'Source checksum mismatch: ' + key,
        )

        return report

    unified = load('unified', '21.5D.7')
    content = load('content', '21.6A')

    _require(
        a.pdf.name == scope['filename'],
        'PDF filename mismatch',
    )

    result = analyse_report(
        a.pdf.read_bytes(),
        baseline,
        rich,
        unified,
        content,
        native,
        scope,
    )

    result.update(
        input_report=a.report.name,
        input_scope_sha256=scope_sha,
        input_native_report=scope['input_report'],
        input_native_sha256=native_sha,
        input_manifest=manifest,
    )

    with a.out.open('x', encoding='utf-8') as out:
        json.dump(
            result,
            out,
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )

        out.write('\n')

    r = result['field_alignment_report']

    print(
        json.dumps(
            {
                k: v
                for k, v in r.items()
                if k not in {
                    'evidence',
                    'decisions',
                    'gap_candidates',
                }
            },
            indent=2,
        )
    )

    print(
        'Gap candidates:',
        len(r['gap_candidates']),
    )


if __name__ == '__main__':
    main()