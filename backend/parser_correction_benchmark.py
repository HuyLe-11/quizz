"""Replay saved scope/alignment and produce non-mutating correction previews."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .parser_native_evidence_benchmark import (
    _read,
    _require,
    load_saved_chain,
)

from .parser_field_alignment_benchmark import (
    analyse_report as replay_alignment,
    safe_path,
)

from .engine.parser_correction_resolver import (
    build_correction_report,
)


def analyse_report(
    pdf,
    baseline,
    rich,
    unified,
    content,
    native,
    scope,
    alignment,
):
    replay = replay_alignment(
        pdf,
        baseline,
        rich,
        unified,
        content,
        native,
        scope,
    )

    saved = {
        k: v for k, v in alignment.items()
        if k not in {
            'input_report',
            'input_scope_sha256',
            'input_native_report',
            'input_native_sha256',
            'input_manifest',
        }
    }

    _require(
        replay == saved,
        'Field alignment replay mismatch',
    )

    report = build_correction_report(
        content['fields'],
        native['native_report'],
        replay['field_alignment_report'],
    )

    _require(
        report['total_fields'] == content['total_fields']
        and report['total_source_blocks'] == content['total_blocks'],
        'Source coverage mismatch',
    )

    return {
        'scope': 'saved_correction_preview_only',
        'schema_version': 1,
        'filename': baseline['filename'],
        'source_sha256': baseline['source_sha256'],
        'raw_ocr_sha256': baseline['raw_ocr_sha256'],
        'total_questions': len(baseline['questions']),
        'field_alignment_replay_identical': True,
        'corrections_applied': 0,
        'correction_report': report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)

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

    alignment, digest = _read(a.report)

    root = a.benchmark_root
    manifest = alignment['input_manifest']

    baseline, rich, verified = load_saved_chain(
        root,
        safe_path(
            root,
            '21.6E',
            manifest['rich']['filename'],
        ),
    )

    _require(
        verified == manifest,
        'Manifest mismatch',
    )

    def load(folder, name, expected):
        report, checksum = _read(
            safe_path(root, folder, name)
        )

        _require(
            checksum == expected,
            'Checksum mismatch: ' + name,
        )

        return report

    scope = load(
        '21.6F.2A',
        alignment['input_report'],
        alignment['input_scope_sha256'],
    )

    native = load(
        '21.6F.1',
        alignment['input_native_report'],
        alignment['input_native_sha256'],
    )

    _require(
        scope['input_report']
        == alignment['input_native_report']
        and scope['input_native_sha256']
        == alignment['input_native_sha256']
        and scope['input_manifest']
        == native['input_manifest']
        == manifest,
        'Native chain mismatch',
    )

    unified = load(
        '21.5D.7',
        manifest['unified']['filename'],
        manifest['unified']['sha256'],
    )

    content = load(
        '21.6A',
        manifest['content']['filename'],
        manifest['content']['sha256'],
    )

    _require(
        a.pdf.name == alignment['filename'],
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
        alignment,
    )

    result.update(
        input_report=a.report.name,
        input_alignment_sha256=digest,
        input_scope_report=alignment['input_report'],
        input_scope_sha256=alignment['input_scope_sha256'],
        input_native_report=alignment['input_native_report'],
        input_native_sha256=alignment['input_native_sha256'],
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

    print(json.dumps(
        {
            k: v
            for k, v in result['correction_report'].items()
            if k != 'decisions'
        },
        indent=2,
    ))


if __name__ == '__main__':
    main()