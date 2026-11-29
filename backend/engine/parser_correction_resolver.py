"""Conservative correction previews; immutable source and no OCR."""
from __future__ import annotations

import re
import unicodedata as ud
from collections import Counter

from .parser_field_alignment import compact, require, sha

TONES = set('\u0300\u0301\u0303\u0309\u0323')
ARTIFACT = re.compile(
    r'\$\s*\\underset\{\\cdot\}\{([aeiouy])\}\s*\$'
)


def _without_tone(c):
    return ''.join(
        x for x in ud.normalize('NFD', c)
        if x not in TONES
    )


def _same_prose_span(line, lo, hi):
    # Require the target plus neighbours to be ordinary visible prose.
    for s in line['spans']:
        if s['start_offset'] <= lo - 1 and hi + 1 <= s['end_offset']:
            chars = [
                c for c in s['chars']
                if c['start_offset'] < hi + 1
                and c['end_offset'] > lo - 1
            ]

            if (
                s.get('alpha') == 255
                and not s['flags'] & 1
                and len(chars) == hi - lo + 2
                and all(
                    not c['issues']
                    and c.get('synthetic') is False
                    for c in chars
                )
                and max(c['origin'][1] for c in chars)
                - min(c['origin'][1] for c in chars) <= .5
            ):
                return s['span_id']

    return None


def _proposal(source, blocks, row, gap, registry, lines):
    if (
        row['scope'] != 'question_content'
        or row['issues']
        or row['status'] != 'partial_text_candidate'
        or len(row['anchors']) != 2
    ):
        return None

    a, b = row['anchors']

    lo, hi = gap['source_start'], gap['source_end']
    x, y = gap['native_start'], gap['native_end']

    left = registry[a['evidence_id']]
    right = registry[b['evidence_id']]

    if (
        len(left) != 1
        or len(right) != 1
        or a['start_offset'] != 0
        or b['end_offset'] != len(source)
        or a['end_offset'] != lo
        or b['start_offset'] != hi
        or a['evidence_id'] != gap['left_evidence_id']
        or b['evidence_id'] != gap['right_evidence_id']
    ):
        return None

    l, r = left[0], right[0]

    if (
        l['line_id'] != r['line_id']
        or l['line_id'] != gap['native_line_id']
        or l['end_offset'] != x
        or r['start_offset'] != y
        or min(
            len(compact(a['source_text'])),
            len(compact(b['source_text'])),
        ) < 12
    ):
        return None

    line = lines[l['line_id']]

    old = source[lo:hi]
    new = line['text'][x:y]

    if (
        old != gap['source_text']
        or new != gap['native_text']
    ):
        return None

    kinds = [v['type'] for v in blocks]

    if kinds == ['text'] and len(old) == len(new):
        diffs = [
            i for i, (u, v) in enumerate(zip(old, new))
            if u != v
        ]

        if len(diffs) != 1:
            return None

        i = diffs[0]
        u, v = old[i], new[i]

        if (
            not u.isalpha()
            or not v.isalpha()
            or not v.islower()
            or _without_tone(u) != _without_tone(v)
            or not (set(ud.normalize('NFD', v)) & TONES)
            or lo + i == 0
            or not source[lo + i - 1].isalpha()
        ):
            return None

        lo, hi = lo + i, lo + i + 1
        x, y = x + i, x + i + 1

        replacement = v
        rule = 'single_prose_tone_change'

    elif kinds == ['text', 'formula', 'text']:
        m = ARTIFACT.fullmatch(old)

        if (
            not m
            or blocks[1]['start_offset'] != lo
            or blocks[1]['end_offset'] != hi
            or len(new) != 1
            or not new.islower()
            or not new.isalpha()
            or '\u0323' not in ud.normalize('NFD', new)
            or ud.normalize('NFD', new)[0] != m[1]
            or not re.search(r'[^\W\d_]{2,} $', source[:lo])
            or hi >= len(source)
            or not source[hi].isalpha()
            or x == 0
            or y >= len(line['text'])
            or not line['text'][x - 1].isalpha()
            or not line['text'][y].isalpha()
        ):
            return None

        lo -= 1

        replacement = new
        rule = 'embedded_dot_below_letter_artifact'

    else:
        return None

    span = _same_prose_span(line, x, y)

    preview = source[:lo] + replacement + source[hi:]

    if (
        not span
        or compact(preview)
        != compact(line['text'][l['start_offset']:r['end_offset']])
    ):
        return None

    return {
        'rule': rule,
        'start_offset': lo,
        'end_offset': hi,
        'original_text': source[lo:hi],
        'replacement': replacement,
        'native_line_id': line['line_id'],
        'native_span_id': span,
        'native_start': x,
        'native_end': y,
        'native_text': line['text'][x:y],
        'preview_text': preview,
        'preview_sha256': sha(preview),
    }


def build_correction_report(fields, native, alignment):
    by_owner = {
        r['owner_id']: r
        for r in alignment['decisions']
    }

    require(
        len(fields)
        == len(by_owner)
        == len(alignment['decisions']),
        'Field count mismatch',
    )

    require(
        {f['owner_id'] for f in fields} == set(by_owner),
        'Field identity mismatch',
    )

    lines = {
        l['line_id']: l
        for p in native['pages']
        for l in p['lines']
    }

    gaps = alignment['gap_candidates']

    counts = Counter(g['owner_id'] for g in gaps)

    field_map = {
        f['owner_id']: f
        for f in fields
    }

    registry = alignment['evidence']
    results = []

    for g in gaps:
        owner = g['owner_id']

        f, row = field_map[owner], by_owner[owner]

        source = ''.join(
            b['source_text'] for b in f['blocks']
        )

        require(
            sha(source)
            == f['source_sha256']
            == row['source_sha256'],
            'Source hash mismatch',
        )

        p = (
            _proposal(
                source,
                f['blocks'],
                row,
                g,
                registry,
                lines,
            )
            if counts[owner] == 1
            else None
        )

        results.append({
            'owner_id': owner,
            'source_sha256': f['source_sha256'],
            'source_block_ids': row['source_block_ids'][:],
            'gap': dict(g),
            'status': (
                'preview_corrected'
                if p
                else 'review_only'
            ),
            'proposal': p,
            'applied_to_production': False,
        })

    corrected = [
        r for r in results
        if r['proposal'] is not None
    ]

    return {
        'schema_version': 1,
        'total_fields': len(fields),
        'total_source_blocks': sum(
            len(f['blocks']) for f in fields
        ),
        'total_gap_candidates': len(gaps),
        'preview_corrected_fields': len(corrected),
        'unchanged_fields': len(fields) - len(corrected),
        'statuses': dict(
            Counter(r['status'] for r in results)
        ),
        'corrections_applied_to_production': 0,
        'decisions': results,
    }