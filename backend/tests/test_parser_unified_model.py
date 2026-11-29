import copy
import unittest

from backend.engine.parser_field_alignment import expected_fields, sha

from backend.engine.parser_unified_model import (
    build_unified_model,
    _true_false_stem,
)

from backend.tests.test_parser_field_alignment import question


def fixture(qs, kinds, decisions=()):
    u = {'decisions': list(decisions)}

    t = {
        'decisions': [
            {
                'composite_id': q['composite_id'],
                'question_index': q['question_index'],
                'question_type': k,
                'issues': [],
            }
            for q, k in zip(qs, kinds)
        ]
    }

    fields = []

    for owner, (role, text, _, _) in expected_fields(qs, u).items():
        fields.append({
            'owner_id': owner,
            'scope': role,
            'source_sha256': sha(text),
            'source_length': len(text),

            'blocks': [{
                'block_id': owner + ':B001',
                'type': 'text',
                'start_offset': 0,
                'end_offset': len(text),
                'source_text': text,
            }] if text else [],
        })

    for q in qs:
        q.setdefault('match_pairs', [])

    return qs, t, u, fields, {'tables': []}


def tf_fixture():
    q = question(
        stem='Example heading\nFirst statement',

        options=[
            ('B', 'Second statement\nThird statement')
        ],
    )

    d = {
        'composite_id': q['composite_id'],
        'question_index': q['question_index'],
        'statement_status': 'complete',
        'missing_labels': [],
        'requires_statement_review': False,
        'expected_labels': ['a', 'b', 'c'],
        'statements': [],
    }

    for i, text in enumerate([
        'First statement',
        'Second statement',
        'Third statement',
    ]):
        label = 'abc'[i]

        d['statements'].append({
            'statement_id': q['composite_id'] + '_ST_' + label,
            'label': label,
            'content': [{'type': 'text', 'value': text}],
            'correct_answer': None,

            'provenance': {
                'method': (
                    'native_boundary_recovery'
                    if i != 1
                    else 'observed_text'
                ),

                'label_recovered': i != 1,
            },
        })

    return fixture([q], ['true_false'], [d])


class UnifiedModelTests(unittest.TestCase):

    def test_choice_immutable(self):
        args = fixture(
            [question(options=[('A', 'one'), ('B', 'two')])],
            ['single_choice'],
        )

        before = copy.deepcopy(args)
        r = build_unified_model(*args)

        self.assertEqual(args, before)

        self.assertEqual(
            r['response_modes'],
            {'single_choice': 1},
        )

        self.assertEqual(
            len(r['questions'][0]['presentation']['options']),
            2,
        )

        self.assertEqual(r, build_unified_model(*args))

    def test_true_false(self):
        r = build_unified_model(*tf_fixture())
        q = r['questions'][0]

        self.assertEqual(
            q['presentation']['question_content'][0]['value'],
            'Example heading',
        )

        self.assertEqual(q['presentation']['options'], [])
        self.assertEqual(len(q['mcp_options']), 1)
        self.assertEqual(r['total_statements'], 3)

        self.assertTrue(
            all(
                s['correct_answer'] is None
                for s in q['presentation']['statements']
            )
        )

    def test_incomplete_review(self):
        args = tf_fixture()

        args[2]['decisions'][0]['statement_status'] = 'partial'

        r = build_unified_model(*args)

        self.assertEqual(
            r['response_modes'],
            {'review': 1},
        )

        self.assertEqual(
            r['questions'][0]['presentation']['question_content'],
            args[0][0]['question_content'],
        )

    def test_wrong_legacy_option_review(self):
        q = question(
            stem='Example heading\nFirst statement',
            options=[('B', 'Unexpected text')],
        )

        d = tf_fixture()[2]['decisions']

        self.assertEqual(
            build_unified_model(
                *fixture([q], ['true_false'], d)
            )['response_modes'],

            {'review': 1},
        )

    def test_context(self):
        qs = [
            question(
                n,
                shared='Common data' if n != 3 else '',
            )
            for n in range(1, 5)
        ]

        r = build_unified_model(
            *fixture(qs, ['short_answer'] * 4)
        )

        self.assertEqual(
            sorted(
                len(c['question_ids'])
                for c in r['contexts'].values()
            ),
            [1, 2],
        )

    def test_bad_field(self):
        args = fixture(
            [question()],
            ['short_answer'],
        )

        args[3][0]['source_sha256'] = 'invalid'

        with self.assertRaises(ValueError):
            build_unified_model(*args)

    def test_choice_without_options(self):
        self.assertEqual(
            build_unified_model(
                *fixture([question()], ['single_choice'])
            )['response_modes'],

            {'review': 1},
        )

    def test_table_projection(self):
        data = '<table><tr><td>data</td></tr></table>'
        raw = '<table><tr><td>a) Statement</td></tr></table>'

        q = question(stem='Heading\n' + data + '\n' + raw)

        lo = raw.index('a) Statement')

        cell = {
            'cell_id': 'c',
            'source_html': 'a) Statement',
            'start_offset': lo,
            'end_offset': lo + len('a) Statement'),
        }

        loc = {
            'page': 1,
            'start_offset': 0,
            'end_offset': len(raw),
        }

        st = {
            'statement_id': 's',
            'label': 'a',
            'correct_answer': None,
            'content': [{'value': 'Statement'}],

            'provenance': {
                'method': 'observed_table',
                'source_cell': dict(cell),
                'table_source': loc,
            },
        }

        d = {
            'statement_status': 'complete',
            'missing_labels': [],
            'requires_statement_review': False,
            'expected_labels': ['a'],
            'statements': [st],
        }

        t = {
            'owner_id': q['composite_id'] + ':question_content:1',
            'source_text': raw,
            'status': 'complete',
            'issues': [],
            'cells': [cell],
            'source_location': loc,

            'statement_links': [{
                'statement_id': 's',
                'cell_id': 'c',
                'label': 'a',
            }],
        }

        self.assertEqual(
            _true_false_stem(q, d, [t])[0]['value'],
            'Heading\n' + data,
        )

        st['content'][0]['value'] = 'Wrong statement'

        self.assertIsNone(
            _true_false_stem(q, d, [t])
        )

    def test_preview_opt_in(self):
        args = fixture(
            [question(stem='Old text')],
            ['short_answer'],
        )

        owner = args[3][0]['owner_id']

        c = {
            'decisions': [{
                'owner_id': owner,
                'source_sha256': sha('Old text'),
                'status': 'preview_corrected',
                'applied_to_production': False,

                'proposal': {
                    'rule': 'single_prose_tone_change',
                    'start_offset': 0,
                    'end_offset': 3,
                    'original_text': 'Old',
                    'replacement': 'New',
                    'preview_text': 'New text',
                    'preview_sha256': sha('New text'),
                },
            }]
        }

        self.assertEqual(
            build_unified_model(*args, c)['applied_previews'],
            0,
        )

        r = build_unified_model(
            *args,
            c,
            apply_previews=True,
        )

        self.assertEqual(
            r['questions'][0]['question_content'][0]['value'],
            'Old text',
        )

        self.assertEqual(
            r['questions'][0]['presentation']['question_content'][0]['value'],
            'New text',
        )


if __name__ == '__main__':
    unittest.main()