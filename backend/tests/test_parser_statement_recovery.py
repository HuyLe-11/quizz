import copy
import hashlib
import json
import unittest

import pymupdf

from backend.engine.parser_statement_recovery import (
    build_recovery_report,
    read_native_lines,
)

from backend.parser_statement_recovery_benchmark import (
    analyse_report,
)


STEM = (
    'Consider the following independent propositions.'
)

BODIES = [
    'The sky appears blue during daytime.',

    'Water freezes at low temperatures.',

    'Plants require light for photosynthesis.',

    'The moon reflects sunlight from its surface.',
]


def fixture(missing_first=False):

    labels = list('abcd')

    source = [
        'Question 1. ' + STEM
    ] + [
        (
            (label + ') ')

            if label != 'd'

            and not (
                label == 'a'
                and missing_first
            )

            else ''
        ) + body

        for label, body in zip(labels, BODIES)
    ]

    def span(a, b):

        return {
            'start': {
                'page': 1,

                'line': a,
            },

            'end': {
                'page': 1,

                'line': b,
            },

            'source_text': '\n'.join(
                source[a - 1:b]
            ),
        }

    observed = list(
        'bc' if missing_first else 'abc'
    )

    row = {
        'composite_id': 'exam_Q01',

        'status': 'partial',

        'expected_labels': labels,

        'observed_labels': observed,

        'missing_labels': (
            ['a', 'd']

            if missing_first

            else ['d']
        ),

        'prefix': (
            span(2, 2)

            if missing_first

            else None
        ),

        'candidates': [
            {
                'label': label,

                'source': span(
                    labels.index(label) + 2,

                    5

                    if label == 'c'

                    else labels.index(label) + 2,
                ),

                'content': (
                    None

                    if label == 'c'

                    else BODIES[
                        labels.index(label)
                    ]
                ),

                'correct_answer': None,
            }

            for label in observed
        ],
    }

    questions = [{
        'composite_id': 'exam_Q01',

        'question_id': 1,

        'page_number': 1,

        'question_content': [
            {'value': STEM}
        ],
    }]

    native = [
        {
            'page': 1,

            'bbox': [
                10,

                10 + i * 15,

                350,

                20 + i * 15,
            ],

            'text': text,
        }

        for i, text in enumerate(
            ['Question 1. ' + STEM]

            + [
                l + ') ' + b

                for l, b in zip(labels, BODIES)
            ]
        )
    ]

    return (
        questions,

        ['\n'.join(source)],

        {
            'decisions': [row],

            'bounded_statements': (
                len(observed) - 1
            ),
        },

        native,
    )


class StatementRecoveryTests(unittest.TestCase):

    def test_missing_last(self):

        r = build_recovery_report(
            *fixture()
        )

        self.assertEqual(
            (
                r['added_bounded_statements'],

                r['recovered_labels'],
            ),

            (2, 1),
        )

        self.assertEqual(
            [
                s['content']

                for s in r[
                    'decisions'
                ][0][
                    'statements'
                ]
            ],

            BODIES,
        )

    def test_missing_both(self):

        r = build_recovery_report(
            *fixture(True)
        )

        self.assertEqual(
            (
                r['added_bounded_statements'],

                r['recovered_labels'],
            ),

            (3, 2),
        )

        self.assertTrue(
            all(
                s['correct_answer'] is None

                for s in r[
                    'decisions'
                ][0][
                    'statements'
                ]
            )
        )

    def test_no_native(self):

        q, p, t, _ = fixture()

        self.assertEqual(
            build_recovery_report(
                q,
                p,
                t,
                [],
            )['added_bounded_statements'],

            0,
        )

    def test_duplicate_native_anchor(self):

        q, p, t, n = fixture()

        self.assertEqual(
            build_recovery_report(
                q,
                p,
                t,
                n + n,
            )['recovered_questions'],

            0,
        )

    def test_wrong_native_page(self):

        q, p, t, n = fixture()

        n[-1]['page'] = 2

        self.assertEqual(
            build_recovery_report(
                q,
                p,
                t,
                n,
            )['recovered_questions'],

            0,
        )

    def test_wrong_native_text(self):

        q, p, t, n = fixture()

        n[-1]['text'] = (
            'd) Totally unrelated information.'
        )

        self.assertEqual(
            build_recovery_report(
                q,
                p,
                t,
                n,
            )['recovered_questions'],

            0,
        )

    def test_competing_native_text(self):

        q, p, t, n = fixture()

        n[-2]['text'] = (
            'c) ' + BODIES[-1]
        )

        self.assertEqual(
            build_recovery_report(
                q,
                p,
                t,
                n,
            )['recovered_questions'],

            0,
        )

    def test_tampered_span(self):

        q, p, t, n = fixture()

        t['decisions'][0][
            'candidates'
        ][-1][
            'source'
        ][
            'source_text'
        ] = 'forged'

        with self.assertRaises(ValueError):

            build_recovery_report(
                q,
                p,
                t,
                n,
            )

    def test_ambiguous_tail(self):

        q, p, t, n = fixture()

        p[0] += '\nExtra.'

        s = t['decisions'][0][
            'candidates'
        ][-1][
            'source'
        ]

        s['end']['line'] = 6

        s['source_text'] += '\nExtra.'

        self.assertEqual(
            build_recovery_report(
                q,
                p,
                t,
                n,
            )['recovered_questions'],

            0,
        )

    def test_cross_page(self):

        q, p, t, n = fixture()

        first, last = p[0].rsplit(
            '\n',
            1,
        )

        s = t['decisions'][0][
            'candidates'
        ][-1][
            'source'
        ]

        s['end'] = {
            'page': 2,

            'line': 1,
        }

        n[-1]['page'] = 2

        r = build_recovery_report(
            q,

            [first, last],

            t,

            n,
        )

        self.assertEqual(
            r['recovered_questions'],

            1,
        )

        self.assertEqual(
            r['decisions'][0][
                'statements'
            ][-1][
                'source'
            ][
                'start'
            ][
                'page'
            ],

            2,
        )

    def test_no_mutation_and_skip(self):

        args = fixture()

        before = copy.deepcopy(args)

        r = build_recovery_report(*args)

        self.assertEqual(
            args,

            before,
        )

        self.assertEqual(
            json.loads(json.dumps(r)),

            r,
        )

        args[2]['decisions'][0][
            'status'
        ] = 'deferred_table'

        self.assertEqual(
            build_recovery_report(
                *args
            )['decisions'],

            [],
        )

    def test_cli_data_contract(self):

        q, p, t, n = fixture()

        with pymupdf.open() as doc:

            page = doc.new_page()

            for i, line in enumerate(n):

                page.insert_text(
                    (
                        50,

                        50 + 20 * i,
                    ),

                    line['text'],
                )

            pdf = doc.tobytes()

        meta = {
            'filename': 'exam.pdf',

            'source_sha256': hashlib.sha256(
                pdf
            ).hexdigest(),

            'raw_ocr_sha256': hashlib.sha256(
                json.dumps(
                    p,

                    ensure_ascii=False,

                    separators=(',', ':'),
                ).encode()
            ).hexdigest(),
        }

        b = dict(
            meta,

            scope='saved_ocr_pdf_parser_only',

            questions=q,

            raw_page_texts=p,

            normalized_page_texts=p,

            pdf_pages=1,

            diagnostics={
                'question_type': {
                    'decisions': [{
                        'composite_id': 'exam_Q01',

                        'question_type': 'true_false',
                    }],
                },
            },
        )

        c = dict(
            meta,

            scope='saved_combined_statement_analysis_only',

            question_count=1,

            text_statements=t,

            table_statements={
                'decisions': [],

                'bounded_statements': 0,
            },

            combined_bounded_statements=2,
        )

        self.assertEqual(
            len(read_native_lines(pdf)),

            5,
        )

        r = analyse_report(
            pdf,
            b,
            c,
        )

        self.assertEqual(
            r['combined_bounded_statements'],

            4,
        )

        self.assertEqual(
            r['text_statements'],

            t,
        )

        with self.assertRaises(ValueError):

            analyse_report(
                pdf + b'changed',

                b,

                c,
            )

        c['combined_bounded_statements'] = 9

        with self.assertRaises(ValueError):

            analyse_report(
                pdf,

                b,

                c,
            )


if __name__ == '__main__':

    unittest.main()