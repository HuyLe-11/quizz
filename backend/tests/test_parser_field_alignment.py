import copy
import unittest

from backend.engine.parser_field_alignment import (
    build_field_alignment,
    expected_fields,
    sha,
)

from backend.engine.parser_question_scope import (
    build_question_scope_report,
)


def line(n, text, y, page=1, block=1, bad=False):
    identity = f'P{page:04d}:B{block:04d}:L{n:04d}'

    return {
        'line_id': identity,
        'text': text,
        'bbox': [50, y, 300, y + 10],
        'direction': [1, 0],
        'writing_mode': 0,
        'spans': [{
            'start_offset': 0,
            'end_offset': len(text),
            'alpha': 255,
            'chars': [{
                'char_id': f'{identity}:S0001:C{i + 1:04d}',
                'text': c,
                'start_offset': i,
                'end_offset': i + 1,
                'issues': ['private_use_character'] if bad else [],
            } for i, c in enumerate(text)],
        }],
    }


def page(n, *lines):
    return {
        'page': n,
        'unrotated_rect': [0, 0, 500, 800],
        'lines': list(lines),
    }


def question(
    n=1,
    stem='Example heading text',
    options=(),
    section=0,
    p=1,
    shared='',
    instruction='',
):
    return {
        'composite_id': f'S{section}Q{n}',
        'question_index': n,
        'page_number': p,
        'section_index': section,
        'source_question_number': n,
        'question_content': [{'value': stem}],
        'explanation_content': [],
        'mcp_options': [{
            'label': label,
            'content': [{'value': text}],
        } for label, text in options],
        'section_instruction': instruction,
        'shared_passage': shared,
    }


def fixture(qs, pages, split=None, unified=None):
    native = {'pages': pages}
    scope = build_question_scope_report(qs, native)
    unified = unified or {'decisions': []}
    fields = []

    for owner, (role, value, _, _) in expected_fields(
        qs, unified
    ).items():
        parts = (split or {}).get(owner, [('text', value)])
        blocks = []
        cursor = 0

        for i, (kind, text) in enumerate(parts, 1):
            blocks.append({
                'block_id': f'{owner}:B{i:03d}',
                'type': kind,
                'source_text': text,
                'start_offset': cursor,
                'end_offset': cursor + len(text),
            })
            cursor += len(text)

        fields.append({
            'owner_id': owner,
            'scope': role,
            'source_length': len(value),
            'source_sha256': sha(value),
            'blocks': blocks,
        })

    return qs, unified, fields, native, scope


class FieldAlignmentTests(unittest.TestCase):

    def test_inline_options(self):
        args = fixture(
            [question(options=[('A', '10'), ('B', '20')])],
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 20),
                    line(2, 'A. 10 B. 20', 40),
                    line(3, 'HẾT', 80),
                ),
            ],
        )

        r = build_field_alignment(*args)

        self.assertEqual(
            r['statuses'],
            {'exact_text_candidate': 3},
        )

        a, b = r['decisions'][1:]

        x = r['evidence'][a['anchors'][0]['evidence_id']][0]
        y = r['evidence'][b['anchors'][0]['evidence_id']][0]

        self.assertEqual(x['line_id'], y['line_id'])
        self.assertLess(x['end_offset'], y['start_offset'])
        self.assertEqual((x['text'], y['text']), ('10', '20'))

    def test_short_not_prefix(self):
        args = fixture(
            [question(options=[('A', '1')])],
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 20),
                    line(2, 'A. 10', 40),
                    line(3, 'HẾT', 80),
                ),
            ],
        )

        self.assertEqual(
            build_field_alignment(*args)['decisions'][1]['status'],
            'unresolved',
        )

    def test_competing_label(self):
        args = fixture(
            [question(options=[('A', 'value')])],
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 20),
                    line(2, 'A. value', 40),
                    line(3, 'A. value', 60),
                    line(4, 'HẾT', 80),
                ),
            ],
        )

        self.assertIn(
            'competing_native_matches',
            build_field_alignment(*args)['decisions'][1]['issues'],
        )

    def test_multiline(self):
        q = question(
            stem='Example heading text continues here'
        )

        args = fixture(
            [q],
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 20),
                    line(2, 'continues here', 35),
                    line(3, 'HẾT', 80),
                ),
            ],
        )

        r = build_field_alignment(*args)
        a = r['decisions'][0]['anchors'][0]

        self.assertEqual(
            len(r['evidence'][a['evidence_id']]),
            2,
        )

    def test_cross_page_option(self):
        qs = [
            question(options=[('A', 'value')]),
            question(2, p=2),
        ]

        args = fixture(
            qs,
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 700),
                ),
                page(
                    2,
                    line(1, 'A. value', 20, page=2),
                    line(2, 'Câu 2. Example heading text', 60, page=2),
                    line(3, 'HẾT', 100, page=2),
                ),
            ],
        )

        r = build_field_alignment(*args)
        a = r['decisions'][1]['anchors'][0]

        self.assertTrue(
            r['evidence'][a['evidence_id']][0]['line_id']
            .startswith('P0002')
        )

    def test_gap_candidate(self):
        parts = [
            ('text', 'Example heading '),
            ('formula', '$x$'),
            ('text', ' continues here'),
        ]

        q = question(
            stem=''.join(t for _, t in parts)
        )

        args = fixture(
            [q],
            [
                page(
                    1,
                    line(
                        1,
                        'Câu 1. Example heading y continues here',
                        20,
                    ),
                    line(2, 'HẾT', 80),
                ),
            ],
            {'S0Q1:question_content:1': parts},
        )

        r = build_field_alignment(*args)
        g = r['gap_candidates'][0]

        self.assertEqual(g['source_text'], '$x$')
        self.assertEqual(g['native_text'].strip(), 'y')
        self.assertFalse(g['applied'])

    def test_unicode_not_normalized(self):
        args = fixture(
            [question(options=[('A', 'H₂O')])],
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 20),
                    line(2, 'A. H2O', 40),
                    line(3, 'HẾT', 80),
                ),
            ],
        )

        self.assertEqual(
            build_field_alignment(*args)['decisions'][1]['status'],
            'unresolved',
        )

    def test_bad_native_char(self):
        args = fixture(
            [question(options=[('A', 'value')])],
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 20),
                    line(2, 'A. value', 40, bad=True),
                    line(3, 'HẾT', 80),
                ),
            ],
        )

        self.assertEqual(
            build_field_alignment(*args)['decisions'][1]['status'],
            'unresolved',
        )

    def test_shared_context_reuse(self):
        qs = [
            question(
                n,
                section=1,
                shared='Shared passage content',
            )
            for n in (1, 2)
        ]

        args = fixture(
            qs,
            [
                page(
                    1,
                    line(1, 'PHẦN I.', 10),
                    line(
                        2,
                        'Sử dụng thông tin cho câu 1 và câu 2: Shared passage content',
                        30,
                    ),
                    line(3, 'Câu 1. Example heading text', 60),
                    line(4, 'Câu 2. Example heading text', 90),
                    line(5, 'HẾT', 120),
                ),
            ],
        )

        r = build_field_alignment(*args)

        rows = [
            d for d in r['decisions']
            if d['scope'] == 'shared_passage'
        ]

        self.assertEqual(
            [x['status'] for x in rows],
            ['exact_text_candidate'] * 2,
        )

        self.assertEqual(
            rows[0]['anchors'],
            [{
                **rows[1]['anchors'][0],
                'block_id': rows[0]['anchors'][0]['block_id'],
            }],
        )

    def test_statement_label(self):
        q = question()

        u = {
            'decisions': [{
                'composite_id': 'S0Q1',
                'statements': [{
                    'statement_id': 'S0Q1_ST_a',
                    'label': 'a',
                    'content': [{'value': 'Statement text'}],
                }],
            }],
        }

        args = fixture(
            [q],
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 20),
                    line(2, 'a) Statement text', 40),
                    line(3, 'HẾT', 80),
                ),
            ],
            unified=u,
        )

        self.assertEqual(
            build_field_alignment(*args)['decisions'][-1]['status'],
            'exact_text_candidate',
        )

    def test_partition_and_immutability(self):
        args = fixture(
            [question()],
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 20),
                    line(2, 'HẾT', 80),
                ),
            ],
        )

        before = copy.deepcopy(args)
        r = build_field_alignment(*args)

        self.assertEqual(args, before)
        self.assertEqual(r, build_field_alignment(*args))
        self.assertFalse(
            r['decisions'][0]['ownership_verified']
        )

        args[2][0]['blocks'][0]['end_offset'] += 1

        with self.assertRaises(ValueError):
            build_field_alignment(*args)

    def test_formula_only_unresolved(self):
        q = question(options=[('A', '$x$')])

        args = fixture(
            [q],
            [
                page(
                    1,
                    line(1, 'Câu 1. Example heading text', 20),
                    line(2, 'A. x', 40),
                    line(3, 'HẾT', 80),
                ),
            ],
            {'S0Q1:option:1:1': [('formula', '$x$')]},
        )

        self.assertEqual(
            build_field_alignment(*args)['decisions'][1]['status'],
            'unresolved',
        )


if __name__ == '__main__':
    unittest.main()