import copy
import unittest

from backend.engine.parser_question_scope import (
    build_question_scope_report,
)

from backend.parser_question_scope_benchmark import (
    analyse_report,
)

from backend.parser_native_evidence_benchmark import (
    analyse_report as native_report,
)

from backend.tests.test_parser_native_evidence import (
    fixture,
)


def line(
    identity,
    text,
    y,
    x=50,
    height=10,
):
    return {
        'line_id': identity,
        'text': text,
        'bbox': [
            x,
            y,
            x + 100,
            y + height,
        ],
        'direction': [1, 0],
        'writing_mode': 0,
    }


def page(number, *lines):
    return {
        'page': number,
        'unrotated_rect': [0, 0, 500, 800],
        'lines': list(lines),
    }


def question(
    number,
    text='Example heading',
    page_number=1,
    section=0,
    identity=None,
):
    return {
        'composite_id': (
            identity
            or f'S{section}Q{number}'
        ),

        'question_index': number,

        'page_number': page_number,

        'section_index': section,

        'source_question_number': number,

        'question_content': [
            {'value': text}
        ],
    }


def run(questions, *pages):
    return build_question_scope_report(
        questions,
        {'pages': list(pages)},
    )


class QuestionScopeTests(unittest.TestCase):

    def test_geometry_order(self):
        r = run(
            [question(1)],

            page(
                1,
                line('end', 'HẾT', 100),
                line('a', 'Câu 1. Example heading', 20),
                line('b', 'body', 40),
            ),
        )

        self.assertEqual(
            r['decisions'][0]['regions'][0][
                'candidate_line_ids'
            ],

            ['a', 'b'],
        )

    def test_repeated_number_sections(self):
        r = run(
            [
                question(1, section=1),
                question(1, section=2),
            ],

            page(
                1,
                line('s1', 'PHẦN I.', 10),
                line('a', 'Câu 1. Example heading', 30),
                line('s2', 'PHẦN II.', 60),
                line('b', 'Câu 1. Example heading', 80),
                line('end', 'HẾT', 120),
            ),
        )

        self.assertEqual(
            r['statuses'],

            {'bounded_candidate': 2},
        )

        self.assertEqual(
            r['decisions'][0]['regions'][0][
                'candidate_line_ids'
            ],

            ['a'],
        )

    def test_cross_page(self):
        r = run(
            [
                question(1),
                question(2, page_number=2),
            ],

            page(
                1,
                line('a', 'Câu 1. Example heading', 700),
                line('f', 'Trang 1/2', 760),
            ),

            page(
                2,
                line('b', 'continuation', 20),
                line('c', 'Câu 2. Example heading', 60),
                line('end', 'HẾT', 100),
            ),
        )

        self.assertEqual(
            r['cross_page_candidates'],
            1,
        )

        self.assertEqual(
            r['decisions'][0]['regions'][1][
                'candidate_line_ids'
            ],

            ['b'],
        )

    def test_context_boundary(self):
        r = run(
            [
                question(1),
                question(2),
            ],

            page(
                1,
                line('a', 'Câu 1. Example heading', 20),
                line(
                    'ctx',
                    'Sử dụng thông tin cho câu 2:',
                    40,
                ),
                line('body', 'Shared data', 60),
                line('b', 'Câu 2. Example heading', 80),
                line('end', 'HẾT', 100),
            ),
        )

        self.assertEqual(
            r['decisions'][0]['regions'][0][
                'candidate_line_ids'
            ],

            ['a'],
        )

        self.assertIn(
            'body',
            r['unassigned_line_ids'],
        )

    def test_answer_key(self):
        r = run(
            [question(1)],

            page(
                1,
                line('a', 'Câu 1. Example heading', 20),
                line('key', 'Đáp án', 60),
                line('b', 'Câu 1. Example heading', 80),
            ),
        )

        self.assertEqual(
            r['heading_count'],
            1,
        )

        self.assertEqual(
            r['decisions'][0]['regions'][0][
                'candidate_line_ids'
            ],

            ['a'],
        )

    def test_duplicate_heading(self):
        r = run(
            [question(1)],

            page(
                1,
                line('a', 'Câu 1. Example heading', 20),
                line('b', 'Câu 1. Different heading', 40),
                line('end', 'HẾT', 100),
            ),
        )

        self.assertEqual(
            r['decisions'][0]['issues'],

            ['ambiguous_heading'],
        )

    def test_no_text(self):
        self.assertEqual(
            run(
                [question(1)],
                page(1),
            )['statuses'],

            {'unresolved': 1},
        )

    def test_no_end(self):
        r = run(
            [question(1)],

            page(
                1,
                line('a', 'Câu 1. Example heading', 20),
            ),
        )

        self.assertEqual(
            r['decisions'][0]['issues'],

            ['no_explicit_end_boundary'],
        )

    def test_wrong_source_id(self):
        r = run(
            [
                question(
                    1,
                    '[123]: Example heading',
                )
            ],

            page(
                1,
                line(
                    'a',
                    'Câu 1 [124]: Example heading',
                    20,
                ),
                line('end', 'HẾT', 100),
            ),
        )

        self.assertEqual(
            r['statuses'],

            {'unresolved': 1},
        )

    def test_unverified_next(self):
        r = run(
            [
                question(1),
                question(2, 'Entirely different'),
            ],

            page(
                1,
                line('a', 'Câu 1. Example heading', 20),
                line('b', 'Câu 2. Example heading', 40),
                line('end', 'HẾT', 100),
            ),
        )

        self.assertEqual(
            r['statuses'],

            {'unresolved': 2},
        )

    def test_boundary_overlap(self):
        r = run(
            [
                question(1),
                question(2),
            ],

            page(
                1,
                line('a', 'Câu 1. Example heading', 20),
                line('math', 'x', 35, height=20),
                line('b', 'Câu 2. Example heading', 40),
                line('end', 'HẾT', 100),
            ),
        )

        for d in r['decisions']:
            self.assertIn(
                'math',

                d['regions'][0][
                    'boundary_overlap_line_ids'
                ],
            )

            self.assertNotIn(
                'math',

                d['regions'][0][
                    'candidate_line_ids'
                ],
            )

    def test_columns(self):
        r = run(
            [
                question(1),
                question(2),
            ],

            page(
                1,
                line('a', 'Câu 1. Example heading', 20),
                line(
                    'b',
                    'Câu 2. Example heading',
                    40,
                    x=300,
                ),
                line('end', 'HẾT', 100),
            ),
        )

        self.assertEqual(
            r['statuses'],

            {'unresolved': 2},
        )

    def test_repeated_margin(self):
        r = run(
            [
                question(1),
                question(2, page_number=2),
            ],

            page(
                1,
                line('h1', 'Header text', 10),
                line('a', 'Câu 1. Example heading', 100),
            ),

            page(
                2,
                line('h2', 'Header text', 10),
                line('b', 'Câu 2. Example heading', 100),
                line('end', 'HẾT', 140),
            ),
        )

        self.assertEqual(
            r['cross_page_candidates'],
            0,
        )

        self.assertEqual(
            sum(
                x['reason']
                == 'repeated_margin_candidate'

                for x in r['excluded_lines']
            ),

            2,
        )

    def test_no_mutation(self):
        q = [question(1)]

        p = page(
            1,
            line('a', 'Câu 1. Example heading', 20),
            line('end', 'HẾT', 100),
        )

        before = copy.deepcopy(
            (q, p)
        )

        self.assertEqual(
            run(q, p),
            run(q, p),
        )

        self.assertEqual(
            (q, p),
            before,
        )

        self.assertFalse(
            run(q, p)['decisions'][0][
                'ownership_verified'
            ]
        )

    def test_duplicate_ids(self):
        with self.assertRaises(ValueError):
            run(
                [
                    question(1),
                    question(1),
                ],

                page(1),
            )

        with self.assertRaises(ValueError):
            run(
                [question(1)],

                page(
                    1,
                    line('a', 'A', 20),
                    line('a', 'B', 40),
                ),
            )

    def test_saved_report_contract(self):
        pdf, b, r = fixture()

        saved = native_report(
            pdf,
            b,
            r,
        )

        b['questions'] = [
            question(1)
        ]

        before = copy.deepcopy(
            (b, r, saved)
        )

        result = analyse_report(
            pdf,
            b,
            r,
            saved,
        )

        self.assertFalse(
            result['native_replay_performed']
        )

        self.assertEqual(
            result['corrections_applied'],
            0,
        )

        self.assertEqual(
            (b, r, saved),
            before,
        )

    def test_pdf_checksum(self):
        pdf, b, r = fixture()

        saved = native_report(
            pdf,
            b,
            r,
        )

        with self.assertRaisesRegex(
            ValueError,
            'PDF checksum',
        ):
            analyse_report(
                pdf + b' ',
                b,
                r,
                saved,
            )

    def test_raw_checksum(self):
        pdf, b, r = fixture()

        saved = native_report(
            pdf,
            b,
            r,
        )

        b['raw_page_texts'][0] += 'x'

        with self.assertRaisesRegex(
            ValueError,
            'Raw OCR checksum',
        ):
            analyse_report(
                pdf,
                b,
                r,
                saved,
            )


if __name__ == '__main__':
    unittest.main()