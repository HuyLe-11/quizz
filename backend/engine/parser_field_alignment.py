"""Read-only field/character alignment candidates; never correct OCR."""
from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict

from .parser_question_scope import QUESTION

LABEL = re.compile(r'(?<!\S)([A-H][.)]|[a-h]\))\s*')
GROUP = re.compile(r'câu\s*(?:số\s*)?(\d+)\s*(?:[-–—]|và|đến)\s*(?:câu\s*)?(\d+)\s*:', re.I)
SOURCE_ID = re.compile(r'^\s*\[\d+\]\s*[:.]?\s*')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def compact(text):
    return ''.join(c for c in text if not c.isspace())


def expected_fields(questions, unified):
    result = {}

    def add(owner, scope, value, q, label=None):
        require(owner not in result, 'Duplicate expected field')
        result[owner] = (scope, value, q, label)

    for q in questions:
        qid = q['composite_id']
        for scope in ('question_content', 'explanation_content'):
            for i, b in enumerate(q[scope], 1):
                add(f'{qid}:{scope}:{i}', scope, b['value'], q)

        for i, opt in enumerate(q['mcp_options'], 1):
            for j, b in enumerate(opt['content'], 1):
                add(f'{qid}:option:{i}:{j}', 'option_content',
                    b['value'], q, opt['label'])

        for scope in ('section_instruction', 'shared_passage'):
            if q.get(scope):
                add(f'{qid}:{scope}', scope, q[scope], q)

    by_id = {q['composite_id']: q for q in questions}

    for decision in unified['decisions']:
        q = by_id[decision['composite_id']]
        for st in decision['statements']:
            for i, b in enumerate(st['content'], 1):
                add(f"{st['statement_id']}:{i}", 'statement_content',
                    b['value'], q, st['label'])

    return result


def _clean_line(line):
    return (
        line['writing_mode'] == 0
        and abs(line['direction'][0] - 1) < .01
        and abs(line['direction'][1]) < .01
    )


def _continuation(a, b):
    return (
        a['line_id'].rsplit(':', 1)[0]
        == b['line_id'].rsplit(':', 1)[0]

        and int(b['line_id'].rsplit('L', 1)[1])
        == int(a['line_id'].rsplit('L', 1)[1]) + 1

        and -1 <= b['bbox'][1] - a['bbox'][3] <= 20

        and abs(b['bbox'][0] - a['bbox'][0]) <= 32

        and _clean_line(b)
    )


def _windows(lines, role, anchor_id=None, label=None):
    """Each window is a list of (native line, start, end) slices."""

    for i, line in enumerate(lines):
        if not _clean_line(line):
            continue

        text = line['text']
        marks = list(LABEL.finditer(text))
        starts = []

        if (
            role == 'question_content'
            and line['line_id'] == anchor_id
        ):
            m = QUESTION.match(text)
            if m:
                starts.append((m.start(3), len(text)))

        elif role in ('option_content', 'statement_content'):
            starts.extend(
                (
                    m.end(),
                    marks[j + 1].start()
                    if j + 1 < len(marks)
                    else len(text)
                )
                for j, m in enumerate(marks)
                if m[1][0] == label
            )

        elif role in ('section_instruction', 'shared_passage'):
            lo = (
                text.find(':') + 1
                if role == 'shared_passage'
                and line['line_id'] == anchor_id
                else 0
            )
            starts.append((lo, len(text)))

        for lo, hi in starts:
            # A following label on the heading line is a stop boundary.
            if role == 'question_content':
                hi = min(
                    [hi]
                    + [m.start() for m in marks if m.start() >= lo]
                )

            parts = [(line, lo, hi)]
            prev = line

            if hi == len(text):
                for nxt in lines[i + 1:i + 8]:
                    if (
                        not _continuation(prev, nxt)
                        or QUESTION.match(nxt['text'])
                        or LABEL.search(nxt['text'])
                    ):
                        break

                    parts.append((nxt, 0, len(nxt['text'])))
                    prev = nxt

            for end in range(1, len(parts) + 1):
                yield parts[:end]


def _matches(fragment, windows, anchored=False, complete=False):
    needle = compact(fragment)

    if not needle:
        return []

    found = {}

    for parts in windows:
        index = [
            (line, j)
            for line, lo, hi in parts
            for j in range(lo, hi)
            if not line['text'][j].isspace()
        ]

        text = ''.join(line['text'][j] for line, j in index)
        pos = text.find(needle)

        while pos >= 0:
            if (
                (not anchored or pos == 0)
                and (not complete or text == needle)
            ):
                chunks = []

                for line, j in index[pos:pos + len(needle)]:
                    if chunks and chunks[-1][0] is line:
                        chunks[-1][2] = j + 1
                    else:
                        chunks.append([line, j, j + 1])

                evidence = []

                for line, lo, hi in chunks:
                    chars = [
                        c
                        for s in line['spans']
                        for c in s['chars']
                        if c['start_offset'] < hi
                        and c['end_offset'] > lo
                    ]

                    if (
                        not chars

                        or chars[0]['start_offset'] != lo

                        or chars[-1]['end_offset'] != hi

                        or any(c['issues'] for c in chars)

                        or any(
                            s.get('alpha') == 0
                            and s['start_offset'] < hi
                            and s['end_offset'] > lo
                            for s in line['spans']
                        )

                        or ''.join(c['text'] for c in chars)
                        != line['text'][lo:hi]
                    ):
                        break

                    evidence.append({
                        'line_id': line['line_id'],
                        'start_offset': lo,
                        'end_offset': hi,
                        'text': line['text'][lo:hi],
                        'char_ids': [
                            c['char_id']
                            for c in chars
                        ],
                    })

                else:
                    key = tuple(
                        (
                            e['line_id'],
                            e['start_offset'],
                            e['end_offset'],
                        )
                        for e in evidence
                    )
                    found[key] = evidence

            pos = text.find(needle, pos + 1)

    return list(found.values())


def _context_events(q, events, questions):
    section = q['section_index']
    number = q['source_question_number']

    for i, event in enumerate(events[:-1]):
        if (
            event['section_index'] != section
            or event['kind'] != 'shared_context'
        ):
            continue

        m = GROUP.search(event['text'])

        if not m or events[i + 1]['kind'] != 'question':
            continue

        a, b = map(int, m.groups())

        # Only explicit consecutive ranges or pairs.
        if 'và' in m[0].lower() and b != a + 1:
            continue

        if (
            not a <= number <= b
            or events[i + 1]['number'] != a
        ):
            continue

        members = [
            x for x in questions
            if x['section_index'] == section
            and a <= x['source_question_number'] <= b
        ]

        if (
            len(members) == b - a + 1

            and len({
                x['source_question_number']
                for x in members
            }) == len(members)

            and q['shared_passage']

            and all(
                x['shared_passage'] == q['shared_passage']
                for x in members
            )
        ):
            yield i


def build_field_alignment(questions, unified, fields, native, scope):
    expected = expected_fields(questions, unified)

    decisions = {
        d['composite_id']: d
        for d in scope['decisions']
    }

    require(
        len(decisions) == len(questions) == len(scope['decisions']),
        'Scope count mismatch',
    )

    require(
        set(decisions) == {q['composite_id'] for q in questions},
        'Scope identity mismatch',
    )

    require(
        len(fields) == len(expected)
        and {f['owner_id'] for f in fields} == set(expected),
        'Field identity mismatch',
    )

    lines = {
        l['line_id']: l
        for p in native['pages']
        for l in p['lines']
    }

    require(
        len(lines) == sum(len(p['lines']) for p in native['pages']),
        'Duplicate native line',
    )

    events = scope['events']
    unassigned = set(scope['unassigned_line_ids'])

    rows, registry, used_blocks = [], {}, set()

    for field in fields:
        owner = field['owner_id']
        role, source, q, label = expected[owner]
        blocks = field['blocks']

        require(
            role == field['scope']
            and field['source_length'] == len(source)
            and field['source_sha256'] == sha(source),
            'Field source mismatch: ' + owner,
        )

        cursor = 0

        for b in blocks:
            lo, hi = b['start_offset'], b['end_offset']

            require(
                lo == cursor
                and hi > lo
                and source[lo:hi] == b['source_text']
                and b['block_id'] not in used_blocks,
                'Invalid block: ' + owner,
            )

            used_blocks.add(b['block_id'])
            cursor = hi

        require(
            cursor == len(source),
            'Incomplete source partition',
        )

        d = decisions[q['composite_id']]
        windows, context_id = [], None

        if d['status'] == 'bounded_candidate':
            anchor = events[d['anchor_event_index']]

            if role in (
                'question_content',
                'option_content',
                'statement_content',
            ):
                local = [
                    lines[i]
                    for r in d['regions']
                    for i in r['candidate_line_ids']
                ]

                windows = list(
                    _windows(
                        local,
                        role,
                        anchor['line_id'],
                        label,
                    )
                )

            elif role in ('section_instruction', 'shared_passage'):
                candidates = (
                    [
                        i
                        for i, e in enumerate(
                            events[:d['anchor_event_index']]
                        )
                        if e['kind'] == 'section'
                        and e['section_index'] == q['section_index']
                    ]

                    if role == 'section_instruction'

                    else list(
                        _context_events(q, events, questions)
                    )
                )

                candidates = [
                    i for i in candidates
                    if i < d['anchor_event_index']
                ]

                if len(candidates) == 1:
                    i = candidates[0]
                    a, b = events[i:i + 2]

                    # Defer cross-page and complex context layouts.
                    if a['page'] == b['page']:
                        context_id = a['line_id']

                        local = [lines[context_id]] + sorted(
                            (
                                lines[k]
                                for k in unassigned
                                if k.startswith(f"P{a['page']:04d}:")
                                and a['bbox'][3]
                                <= lines[k]['bbox'][1]
                                < b['bbox'][1]
                                and lines[k]['bbox'][3]
                                <= b['bbox'][1]
                            ),
                            key=lambda l: (
                                l['bbox'][1],
                                l['bbox'][0],
                                l['line_id'],
                            ),
                        )

                        windows = list(
                            _windows(local, role, context_id)
                        )

        row = {
            'owner_id': owner,
            'scope': role,
            'question_id': q['composite_id'],
            'label': label,
            'source_sha256': sha(source),
            'source_block_ids': [
                b['block_id'] for b in blocks
            ],
            'context_line_id': context_id,
            'status': 'unresolved',
            'anchors': [],
            'issues': [],
            'ownership_verified': False,
            'correction_applied': False,
        }

        for block in blocks:
            if block['type'] != 'text':
                continue

            text = block['source_text']
            start = block['start_offset']
            lo, hi = 0, len(text)

            if role == 'question_content' and start == 0:
                m = SOURCE_ID.match(text)
                if m:
                    lo = m.end()

            if role == 'section_instruction':
                if start != 0:
                    continue

                m = re.match(r'^\s*#+\s*', text)

                if m:
                    lo = m.end()

                hi = (
                    text.find('\n', lo)
                    if '\n' in text[lo:]
                    else len(text)
                )

            fragment = text[lo:hi]

            whole = (
                len(blocks) == 1
                and lo == 0
                and hi == len(text)
            )

            anchored = (
                role in (
                    'question_content',
                    'option_content',
                    'statement_content',
                )
                and (whole or start == 0)
            )

            if len(compact(fragment)) < (
                1 if whole and anchored else 8
            ):
                continue

            complete = (
                whole
                and anchored
                and len(compact(fragment)) < 8
            )

            found = _matches(
                fragment,
                windows,
                anchored,
                complete,
            )

            pieces = [(lo, hi, found)]

            if not found and len(compact(fragment)) >= 48:
                offsets = [
                    i for i in range(lo, hi)
                    if not text[i].isspace()
                ]

                left, right = offsets[23] + 1, offsets[-24]

                pieces = [
                    (
                        lo,
                        left,
                        _matches(
                            text[lo:left],
                            windows,
                            anchored,
                        ),
                    ),
                    (
                        right,
                        hi,
                        _matches(text[right:hi], windows),
                    ),
                ]

            for a, z, found in pieces:
                if len(found) != 1:
                    if len(found) > 1:
                        row['issues'].append(
                            'competing_native_matches'
                        )
                    continue

                ev = found[0]

                identity = sha(str([
                    (
                        e['line_id'],
                        e['start_offset'],
                        e['end_offset'],
                    )
                    for e in ev
                ]))

                registry[identity] = ev

                row['anchors'].append({
                    'block_id': block['block_id'],
                    'start_offset': start + a,
                    'end_offset': start + z,
                    'source_text': text[a:z],
                    'evidence_id': identity,
                })

        if row['anchors']:
            a = row['anchors']

            row['status'] = (
                'exact_text_candidate'
                if len(a) == 1
                and a[0]['start_offset'] == 0
                and a[0]['end_offset'] == len(source)
                else 'partial_text_candidate'
            )

        elif not windows:
            row['issues'].append('no_role_window')

        else:
            row['issues'].append('no_unique_text_anchor')

        rows.append(row)

    # Character reuse is allowed only across identical explicit contexts.
    claims = defaultdict(list)

    for i, r in enumerate(rows):
        for a in r['anchors']:
            for e in registry[a['evidence_id']]:
                for cid in e['char_ids']:
                    claims[cid].append(
                        (i, a['evidence_id'], a['source_text'])
                    )

    conflicts = set()

    for claims_here in claims.values():
        if len(claims_here) < 2:
            continue

        ids = [i for i, _, _ in claims_here]

        group = {
            (
                rows[i]['scope'],
                rows[i]['context_line_id'],
                eid,
                fragment,
            )
            for i, eid, fragment in claims_here
        }

        if (
            len(set(ids)) != len(ids)
            or len(group) != 1
            or next(iter(group))[1] is None
        ):
            conflicts.update(ids)

    for i in conflicts:
        rows[i]['status'] = 'conflicting_candidate'
        rows[i]['issues'].append(
            'overlapping_native_character_claim'
        )

    gaps = []

    for row in rows:
        if (
            row['status'] != 'partial_text_candidate'
            or row['context_line_id'] is not None
        ):
            continue

        source = expected[row['owner_id']][1]

        for a, b in zip(row['anchors'], row['anchors'][1:]):
            left = registry[a['evidence_id']][-1]
            right = registry[b['evidence_id']][0]

            lo, hi = a['end_offset'], b['start_offset']
            x, y = left['end_offset'], right['start_offset']

            if (
                left['line_id'] != right['line_id']

                or not 0 < hi - lo <= 100

                or not 0 <= y - x <= 50

                or min(
                    len(compact(a['source_text'])),
                    len(compact(b['source_text'])),
                ) < 8
            ):
                continue

            line = lines[left['line_id']]

            original = source[lo:hi]
            native_text = line['text'][x:y]

            if compact(original) == compact(native_text):
                continue

            chars = [
                c
                for s in line['spans']
                for c in s['chars']
                if c['start_offset'] < y
                and c['end_offset'] > x
            ]

            if (
                any(c['issues'] for c in chars)

                or any(c['char_id'] in claims for c in chars)

                or ''.join(c['text'] for c in chars) != native_text
            ):
                continue

            gaps.append({
                'owner_id': row['owner_id'],
                'source_start': lo,
                'source_end': hi,
                'source_text': original,
                'native_line_id': line['line_id'],
                'native_start': x,
                'native_end': y,
                'native_text': native_text,
                'native_char_ids': [
                    c['char_id'] for c in chars
                ],
                'left_evidence_id': a['evidence_id'],
                'right_evidence_id': b['evidence_id'],
                'status': 'review_only',
                'applied': False,
            })

    return {
        'schema_version': 1,
        'total_fields': len(rows),
        'total_source_blocks': len(used_blocks),
        'statuses': dict(
            Counter(r['status'] for r in rows)
        ),
        'scope_counts': dict(
            Counter(r['scope'] for r in rows)
        ),
        'total_unique_evidence': len(registry),
        'evidence': registry,
        'decisions': rows,
        'gap_candidates': gaps,
    }