"""Recover outer statement gaps using native PDF labels, without editing OCR."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

import pymupdf


QUESTION = re.compile(
    r'^\s*(?:Câu|Cau|Question|Q)\s*(\d{1,4})'
    r'\s*[.:)]\s*(.*)$',
    re.I,
)

LABEL = re.compile(
    r'^\s*([a-h])\)\s*(.*)$'
)

SECTION = re.compile(
    r'^(?:phan|part|section)\s+'
    r'(?:[ivxlcdm]+|\d+)\b'
)

FOOTER = re.compile(
    r'^\s*(?:Trang|Page)\s+\d+\s*/\s*\d+'
    r'(?:\s*[-–].*)?$',
    re.I,
)


def _fold(text):

    text = unicodedata.normalize(
        'NFKD',
        text.casefold().replace('đ', 'd'),
    )

    return ''.join(
        c for c in text
        if not unicodedata.combining(c)
    )


def _key(text):

    text = re.sub(
        r'\\beta\b',
        'β',
        text,
    )

    text = re.sub(
        r'\\[a-zA-Z]+',
        '',
        text,
    )

    return ''.join(
        c for c in _fold(text)
        if c.isalnum()
    )


def _boundary(text):

    folded = _fold(
        text.strip().lstrip('#*_ ')
    )

    return bool(
        QUESTION.match(text)

        or SECTION.match(folded)

        or re.match(
            r'^(?:het|answer key|dap an)\b',
            folded,
        )
    )


def read_native_lines(pdf):

    rows = []

    with pymupdf.open(
        stream=pdf,
        filetype='pdf',
    ) as doc:

        for p, page in enumerate(doc, 1):

            for block in page.get_text(
                'dict',
                sort=True,
            )['blocks']:

                for line in block.get(
                    'lines',
                    [],
                ):

                    text = ''.join(
                        s['text']
                        for s in line['spans']
                    )

                    if (
                        text.strip()
                        and not FOOTER.fullmatch(text)
                    ):

                        rows.append({
                            'page': p,

                            'text': text,

                            'bbox': list(
                                line['bbox']
                            ),
                        })

    return rows


def _native_scope(q, native, expected):

    number = q.get(
        'source_question_number',
        q.get('question_id'),
    )

    stem = _key(
        q['question_content'][0]['value']
    )

    anchors = []

    for i, line in enumerate(native):

        m = QUESTION.match(
            line['text']
        )

        if (
            not m
            or line['page'] != q['page_number']
            or int(m[1]) != number
        ):

            continue

        head = _key(m[2])

        length = min(
            32,
            len(head),
            len(stem),
        )

        if (
            length >= 16
            and head[:length] == stem[:length]
        ):

            anchors.append(i)

    if len(anchors) != 1:

        return None

    start = anchors[0]

    end = next(
        (
            i

            for i in range(
                start + 1,
                len(native),
            )

            if _boundary(
                native[i]['text']
            )
        ),

        len(native),
    )

    region = native[start + 1:end]

    markers = [
        (i, m)

        for i, line in enumerate(region)

        if (m := LABEL.match(line['text']))
    ]

    if [
        m[1]
        for _, m in markers
    ] != expected:

        return None

    out = {}

    for k, (i, m) in enumerate(markers):

        stop = (
            markers[k + 1][0]

            if k + 1 < len(markers)

            else len(region)
        )

        out[m[1]] = {
            'page': region[i]['page'],

            'bbox': region[i]['bbox'],

            'text': ' '.join([
                m[2],

                *(
                    x['text']

                    for x in region[i + 1:stop]
                ),
            ]),
        }

    return out


def _span(lines):

    return {
        'start': {
            'page': lines[0][0],

            'line': lines[0][1],
        },

        'end': {
            'page': lines[-1][0],

            'line': lines[-1][1],
        },

        'source_text': '\n'.join(
            x[2] for x in lines
        ),
    }


def _resolve(span, lines, positions):

    start = span['start']
    end = span['end']

    a = positions.get((
        start['page'],
        start['line'],
    ))

    b = positions.get((
        end['page'],
        end['line'],
    ))

    if (
        a is None

        or b is None

        or a > b

        or _span(lines[a:b + 1]) != span
    ):

        raise ValueError(
            'Source span mismatch'
        )

    return a, b + 1


def _match(content, label, page, native):

    key = _key(content)

    if (
        len(key) < 12

        or native[label]['page'] != page
    ):

        return None

    scores = {
        k: SequenceMatcher(
            None,

            key,

            _key(v['text']),

            autojunk=False,
        ).ratio()

        for k, v in native.items()
    }

    score = scores[label]

    other = max(
        (
            v

            for k, v in scores.items()

            if k != label
        ),

        default=0,
    )

    return (
        round(score, 4)

        if score >= .85
        and score - other >= .08

        else None
    )


def _recover(
    q,
    row,
    lines,
    positions,
    native,
):

    expected = row['expected_labels']

    observed = row['observed_labels']

    if (
        not expected

        or expected != list(
            'abcdefgh'[:len(expected)]
        )

        or len(observed) < 2
    ):

        return None

    if (
        not set(observed) <= set(expected)

        or observed != [
            c['label']

            for c in row['candidates']
        ]
    ):

        return None

    # Only one missing label on either outside edge.
    # No interior guesses.

    a = expected.index(
        observed[0]
    )

    b = expected.index(
        observed[-1]
    ) + 1

    if (
        a > 1

        or len(expected) - b != 1

        or observed != expected[a:b]

        or row['missing_labels'] != [
            x

            for x in expected

            if x not in observed
        ]
    ):

        return None

    n = _native_scope(
        q,
        native,
        expected,
    )

    if not n:

        return None

    # Verify the OCR question anchor and all candidate
    # spans form one region.

    number = q.get(
        'source_question_number',

        q.get('question_id'),
    )

    stem = q[
        'question_content'
    ][0][
        'value'
    ].splitlines()[0]

    anchors = [
        i

        for i, (p, _, t) in enumerate(lines)

        if p == q['page_number']

        and (m := QUESTION.match(t))

        and int(m[1]) == number

        and ' '.join(m[2].split())
        == ' '.join(stem.split())
    ]

    if len(anchors) != 1:

        return None

    start = anchors[0] + 1

    end = next(
        (
            i

            for i in range(start, len(lines))

            if _boundary(lines[i][2])
        ),

        len(lines),
    )

    cursor = start

    ranges = []

    spans = (
        [row['prefix']]
        if row['prefix']
        else []
    ) + [
        c['source']

        for c in row['candidates']
    ]

    for span in spans:

        lo, hi = _resolve(
            span,
            lines,
            positions,
        )

        if (
            lo < cursor

            or hi > end

            or any(
                t.strip()

                for _, _, t in lines[cursor:lo]
            )
        ):

            return None

        ranges.append((
            lo,
            hi,
        ))

        cursor = hi

    if any(
        t.strip()

        for _, _, t in lines[cursor:end]
    ):

        return None

    output = []

    def add(
        label,
        source,
        content,
        recovered,
    ):

        score = _match(
            content,

            label,

            source['start']['page'],

            n,
        )

        if score is None:

            return False

        output.append({
            'label': label,

            'content': content,

            'source': source,

            'correct_answer': None,

            'order_index': expected.index(
                label
            ),

            'label_recovered': recovered,

            'native_evidence': n[label],

            'alignment_score': score,
        })

        return True

    if a:

        if not row['prefix']:

            return None

        lo, hi = ranges[0]

        # A single final OCR paragraph line,
        # separated from earlier stem.

        if (
            hi - lo > 1

            and lines[hi - 2][2].strip()
        ):

            return None

        last = lines[hi - 1:hi]

        content = last[0][2].strip()

        if (
            '<' in content

            or LABEL.match(content)

            or not add(
                expected[0],

                _span(last),

                content,

                True,
            )
        ):

            return None

    for c in row['candidates'][:-1]:

        if (
            c['content'] is None

            or c['correct_answer'] is not None
        ):

            return None

        marker = LABEL.match(
            c['source']['source_text']
        )

        if (
            not marker

            or marker[1] != c['label']

            or marker[2] != c['content']
        ):

            return None

        if not add(
            c['label'],

            c['source'],

            c['content'],

            False,
        ):

            return None

    tail = row['candidates'][-1]

    if (
        tail['content'] is not None

        or tail['correct_answer'] is not None
    ):

        return None

    lo, hi = ranges[-1]

    nonblank = [
        x

        for x in lines[lo:hi]

        if x[2].strip()
    ]

    if len(nonblank) != 2:

        return None

    marker = LABEL.fullmatch(
        nonblank[0][2]
    )

    if (
        not marker

        or marker[1] != observed[-1]

        or '<' in nonblank[1][2]

        or LABEL.match(nonblank[1][2])
    ):

        return None

    if not add(
        observed[-1],

        _span(nonblank[:1]),

        marker[2],

        False,
    ):

        return None

    if not add(
        expected[-1],

        _span(nonblank[1:]),

        nonblank[1][2].strip(),

        True,
    ):

        return None

    return (
        output

        if [
            s['label']
            for s in output
        ] == expected

        else None
    )


def build_recovery_report(
    questions,
    pages,
    text_report,
    native,
):

    by_id = {
        q['composite_id']: q

        for q in questions
    }

    if len(by_id) != len(questions):

        raise ValueError(
            'Duplicate question identities'
        )

    lines = [
        (p, i, t)

        for p, page in enumerate(pages, 1)

        for i, t in enumerate(
            page.splitlines(),
            1,
        )
    ]

    positions = {
        (p, i): k

        for k, (p, i, _) in enumerate(lines)
    }

    rows = []

    seen = set()

    for row in text_report['decisions']:

        identity = row['composite_id']

        if (
            identity not in by_id

            or identity in seen
        ):

            raise ValueError(
                'Text report identity mismatch'
            )

        seen.add(identity)

        if row['status'] != 'partial':

            continue

        statements = _recover(
            by_id[identity],

            row,

            lines,

            positions,

            native,
        )

        previous = sum(
            c['content'] is not None

            for c in row['candidates']
        )

        rows.append({
            'composite_id': identity,

            'status': (
                'recovered'
                if statements
                else 'unresolved'
            ),

            'previous_bounded': previous,

            'statements': statements or [],

            'added_bounded': (
                len(statements) - previous

                if statements

                else 0
            ),
        })

    return {
        'schema_version': 1,

        'decisions': rows,

        'recovered_questions': sum(
            r['status'] == 'recovered'

            for r in rows
        ),

        'added_bounded_statements': sum(
            r['added_bounded']

            for r in rows
        ),

        'recovered_labels': sum(
            s['label_recovered']

            for r in rows

            for s in r['statements']
        ),
    }