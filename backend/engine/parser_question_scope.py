"""Conservative native question search bands; no ownership or correction."""
from __future__ import annotations

import re
import unicodedata as ud
from collections import Counter, defaultdict
from difflib import SequenceMatcher


QUESTION = re.compile(
    r'^\s*(?:câu|question)\s*(\d{1,4})\s*'
    r'(?:\[(\d+)\]\s*[:.]?|[.:)])\s*(.*)',
    re.I,
)

SECTION = re.compile(
    r'^\s*(?:phần|part|section)\s+'
    r'(?:[IVXLCDM]+|\d+)\s*[.:)]',
    re.I,
)

CONTEXT = re.compile(
    r'^\s*(?:sử\s*dụng|dựa\s*vào|use|read)'
    r'\b.*(?:câu|question)',
    re.I,
)

END = re.compile(
    r'^\s*[-–—−* ]*'
    r'(?:hết|end(?: of (?:exam|test))?)'
    r'\s*[-–—−* .]*$',
    re.I,
)

ANSWER = re.compile(
    r'^\s*(?:đáp\s*án|answer\s*key)'
    r'(?:\s|:|$)',
    re.I,
)

FOOTER = re.compile(
    r'^\s*(?:trang|page)\s*\d+'
    r'\s*(?:/|of)\s*\d+',
    re.I,
)

SOURCE_ID = re.compile(
    r'^\s*\[(\d+)\]\s*[:.]?\s*'
)


def key(text):
    return ''.join(
        c
        for c in ud.normalize(
            'NFC',
            text,
        ).casefold()
        if c.isalnum()
    )


def _heading_prefix(question):
    value = (
        question['question_content'][0]['value']
        if question['question_content']
        else ''
    )

    m = SOURCE_ID.match(value)

    identifier = m[1] if m else None

    value = value[m.end():] if m else value

    # Only the leading prose; never interpret LaTeX.
    value = re.split(
        r'\$|\\\(|\\\[|<|\n',
        value,
        maxsplit=1,
    )[0]

    return identifier, key(value)[:48]


def _evidence(line, page):
    return {
        'page': page,
        'line_id': line['line_id'],
        'text': line['text'],
        'bbox': line['bbox'][:],
    }


def build_question_scope_report(
    questions,
    native,
):
    pages = native['pages']

    if [
        p['page']
        for p in pages
    ] != list(range(1, len(pages) + 1)):
        raise ValueError(
            'Invalid native page order'
        )

    ids = [
        q['composite_id']
        for q in questions
    ]

    if len(set(ids)) != len(ids):
        raise ValueError(
            'Duplicate question identity'
        )

    line_ids = set()

    margin = defaultdict(set)

    for p in pages:
        top, bottom = (
            p['unrotated_rect'][1::2]
        )

        height = bottom - top

        for l in p['lines']:
            if l['line_id'] in line_ids:
                raise ValueError(
                    'Duplicate native line identity'
                )

            line_ids.add(l['line_id'])

            k = key(l['text'])

            if (
                len(k) >= 5

                and sum(
                    c.isalpha()
                    for c in k
                ) >= 5

                and (
                    l['bbox'][1] < top + .10 * height
                    or l['bbox'][1] > bottom - .10 * height
                )
            ):
                margin[k].add(p['page'])

    events = []
    excluded = []
    page_lines = {}
    unsafe_pages = set()

    section = 0
    stopped = False

    for p in pages:
        pn = p['page']

        top, bottom = (
            p['unrotated_rect'][1::2]
        )

        width = (
            p['unrotated_rect'][2]
            - p['unrotated_rect'][0]
        )

        height = bottom - top

        lines = sorted(
            p['lines'],
            key=lambda l: (
                l['bbox'][1],
                l['bbox'][0],
                l['line_id'],
            ),
        )

        page_lines[pn] = []

        headings = []

        for l in lines:
            text = l['text'].strip()

            y = l['bbox'][1]

            q = QUESTION.match(text)

            kind = None

            if not stopped:
                if SECTION.match(text):
                    kind = 'section'

                elif END.fullmatch(text):
                    kind = 'end'

                elif ANSWER.match(text):
                    kind = 'answer_key'

                elif CONTEXT.match(text):
                    kind = 'shared_context'

                elif q:
                    kind = 'question'

            if kind:
                if kind == 'section':
                    section += 1

                event = {
                    'kind': kind,
                    'section_index': section,
                    **_evidence(l, pn),
                }

                if kind == 'question':
                    event.update(
                        number=int(q[1]),
                        source_id=q[2],
                        prefix=key(q[3])[:48],
                    )

                    headings.append(l)

                events.append(event)

                if kind in {
                    'end',
                    'answer_key',
                }:
                    stopped = True

            reason = None

            if not text:
                reason = 'blank'

            elif FOOTER.match(text):
                reason = 'explicit_footer'

            elif (
                text.isdecimal()
                and y > bottom - .06 * height
            ):
                reason = 'numeric_footer_candidate'

            elif kind and kind != 'question':
                reason = 'structural_boundary'

            elif (
                not kind

                and len(
                    margin[key(text)]
                ) >= 2

                and (
                    y < top + .10 * height
                    or y > bottom - .10 * height
                )
            ):
                reason = 'repeated_margin_candidate'

            elif stopped and kind is None:
                reason = 'after_document_end'

            if reason:
                excluded.append({
                    'reason': reason,
                    **_evidence(l, pn),
                })

            else:
                page_lines[pn].append(l)

        # Supports horizontal single-column headings only.
        if any(
            l['writing_mode'] != 0

            or abs(
                l['direction'][0] - 1
            ) > .01

            or abs(
                l['direction'][1]
            ) > .01

            for l in headings
        ):
            unsafe_pages.add(pn)

        if (
            headings

            and max(
                l['bbox'][0]
                for l in headings
            ) - min(
                l['bbox'][0]
                for l in headings
            ) > max(24, .08 * width)
        ):
            unsafe_pages.add(pn)

        if any(
            a['bbox'][1] + 1
            >= b['bbox'][1]

            for a, b in zip(
                headings,
                headings[1:],
            )
        ):
            unsafe_pages.add(pn)

    matches = []

    for q in questions:
        source_id, prefix = (
            _heading_prefix(q)
        )

        candidates = []

        for i, e in enumerate(events):
            if (
                e['kind'],
                e['page'],
                e['section_index'],
                e.get('number'),
            ) != (
                'question',
                q['page_number'],
                q['section_index'],
                q['source_question_number'],
            ):
                continue

            n = min(
                len(prefix),
                len(e['prefix']),
            )

            score = (
                SequenceMatcher(
                    None,
                    prefix[:n],
                    e['prefix'][:n],
                    autojunk=False,
                ).ratio()

                if n
                else 0.0
            )

            valid = (
                source_id == e['source_id']
                and n >= 6
                and score >= .80
            )

            candidates.append({
                'event_index': i,
                'prefix_length': n,
                'score': round(score, 6),
                'eligible': valid,
            })

        anchor = (
            candidates[0]['event_index']

            if (
                len(candidates) == 1
                and candidates[0]['eligible']
            )

            else None
        )

        matches.append(
            (anchor, candidates)
        )

    counts = Counter(
        i
        for i, _ in matches
        if i is not None
    )

    decisions = []

    for qi, (
        q,
        (anchor, candidates),
    ) in enumerate(
        zip(questions, matches)
    ):
        row = {
            'composite_id': q['composite_id'],
            'question_index': q['question_index'],
            'source_page': q['page_number'],
            'candidates': candidates,
            'anchor_event_index': anchor,
            'boundary_event_index': None,
            'regions': [],
            'status': 'unresolved',
            'issues': [],
            'ownership_verified': False,
        }

        if anchor is None:
            row['issues'].append(
                'ambiguous_heading'

                if len(candidates) > 1

                else 'heading_not_verified'
            )

        elif counts[anchor] != 1:
            row['issues'].append(
                'anchor_reused'
            )

        elif any(
            a is not None

            and (
                a >= anchor

                if j < qi

                else a <= anchor
            )

            for j, (a, _) in enumerate(matches)

            if j != qi
        ):
            row['issues'].append(
                'nonmonotonic_anchors'
            )

        elif anchor + 1 >= len(events):
            row['issues'].append(
                'no_explicit_end_boundary'
            )

        else:
            start = events[anchor]
            end = events[anchor + 1]

            row['boundary_event_index'] = (
                anchor + 1
            )

            if (
                end['kind'] == 'question'

                and (
                    qi + 1 >= len(matches)

                    or matches[qi + 1][0]
                    != anchor + 1
                )
            ):
                row['issues'].append(
                    'unverified_next_heading'
                )

            elif (
                qi + 1 < len(matches)

                and matches[qi + 1][0] is None
            ):
                row['issues'].append(
                    'unverified_next_question'
                )

            elif any(
                p in unsafe_pages

                for p in range(
                    start['page'],
                    end['page'] + 1,
                )
            ):
                row['issues'].append(
                    'unsupported_heading_layout'
                )

            else:
                for pn in range(
                    start['page'],
                    end['page'] + 1,
                ):
                    p = pages[pn - 1]

                    lo = (
                        start['bbox'][1]

                        if pn == start['page']

                        else p['unrotated_rect'][1]
                    )

                    hi = (
                        end['bbox'][1]

                        if pn == end['page']

                        else p['unrotated_rect'][3]
                    )

                    if hi <= lo:
                        continue

                    # Retain full line IDs, not rewritten text.
                    selected = [
                        l

                        for l in page_lines[pn]

                        if (
                            lo <= l['bbox'][1] < hi

                            and l['bbox'][3] <= hi
                        )
                    ]

                    crossing = [
                        l['line_id']

                        for l in page_lines[pn]

                        if (
                            l['bbox'][1]
                            < lo
                            < l['bbox'][3]

                            or l['bbox'][1]
                            < hi
                            < l['bbox'][3]
                        )
                    ]

                    if selected or crossing:
                        row['regions'].append({
                            'page': pn,

                            'y_range': [lo, hi],

                            'candidate_line_ids': [
                                l['line_id']
                                for l in selected
                            ],

                            'boundary_overlap_line_ids': (
                                crossing
                            ),
                        })

                if not any(
                    r['candidate_line_ids']

                    for r in row['regions']
                ):
                    row['issues'].append(
                        'empty_scope'
                    )

                else:
                    row['status'] = (
                        'bounded_candidate'
                    )

        decisions.append(row)

    interior = {
        i

        for r in decisions

        for p in r['regions']

        for i in p['candidate_line_ids']
    }

    overlap = {
        i

        for r in decisions

        for p in r['regions']

        for i in p[
            'boundary_overlap_line_ids'
        ]
    }

    removed = {
        l['line_id']
        for l in excluded
    }

    unassigned = sorted(
        line_ids
        - interior
        - overlap
        - removed
    )

    return {
        'schema_version': 1,

        'total_questions': len(questions),

        'statuses': dict(
            Counter(
                r['status']
                for r in decisions
            )
        ),

        'heading_count': sum(
            e['kind'] == 'question'
            for e in events
        ),

        'boundary_types': dict(
            Counter(
                e['kind']
                for e in events
            )
        ),

        'cross_page_candidates': sum(
            sum(
                bool(p['candidate_line_ids'])

                for p in r['regions']
            ) > 1

            for r in decisions
        ),

        'unsafe_heading_pages': sorted(
            unsafe_pages
        ),

        'interior_line_count': len(interior),

        'overlap_line_count': len(overlap),

        'unassigned_line_ids': unassigned,

        'excluded_lines': excluded,

        'events': events,

        'decisions': decisions,
    }