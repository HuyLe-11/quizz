import copy
import unittest

from backend.engine.parser_correction_resolver import (
    build_correction_report,
)

from backend.engine.parser_field_alignment import (
    build_field_alignment,
)

from backend.tests.test_parser_field_alignment import (
    fixture,
    question,
    page,
    line,
)


def sample(old, new, parts=None):
    l = line(1, 'Câu 1. ' + new, 20)
    s = l['spans'][0]

    s.update(
        flags=4,
        span_id=l['line_id'] + ':S0001',
    )

    for i, c in enumerate(s['chars']):
        c.update(
            origin=[50 + i, 28],
            synthetic=False,
        )

    args = fixture(
        [question(stem=old)],
        [
            page(
                1,
                l,
                line(2, 'HẾT', 80),
            )
        ],
        {'S0Q1:question_content:1': parts}
        if parts
        else None,
    )

    a = build_field_alignment(*args)

    return args[2], args[3], a


def tone():
    old = (
        'Gieo ba con súc sắc. Xác suất đế số chấm '
        'xuất hiện trên ba con súc sắc như nhau là?'
    )

    return sample(
        old,
        old.replace('đế', 'để'),
    )


def artifact():
    parts = [
        (
            'text',
            'Trong hệ đơn vị SI, đơn vị của nhi ',
        ),
        (
            'formula',
            r'$ \underset{\cdot}{e} $',
        ),
        (
            'text',
            't nóng chảy riêng là',
        ),
    ]

    return sample(
        ''.join(v for _, v in parts),
        'Trong hệ đơn vị SI, đơn vị của nhiệt nóng chảy riêng là',
        parts,
    )


class CorrectionResolverTests(unittest.TestCase):

    def test_tone(self):
        r = build_correction_report(*tone())
        p = r['decisions'][0]['proposal']

        self.assertEqual(
            (p['original_text'], p['replacement']),
            ('ế', 'ể'),
        )

        self.assertIn(
            'để số chấm',
            p['preview_text'],
        )

    def test_artifact(self):
        r = build_correction_report(*artifact())

        self.assertIn(
            'nhiệt nóng chảy',
            r['decisions'][0]['proposal']['preview_text'],
        )

        self.assertNotIn(
            '$',
            r['decisions'][0]['proposal']['preview_text'],
        )

    def test_formula_preserved(self):
        parts = [
            (
                'text',
                'This is a sufficiently long text ',
            ),
            ('formula', '$m$'),
            (
                'text',
                ' for a sufficiently long ending',
            ),
        ]

        r = build_correction_report(
            *sample(
                ''.join(v for _, v in parts),
                'This is a sufficiently long text m '
                'for a sufficiently long ending',
                parts,
            )
        )

        self.assertEqual(
            r['total_gap_candidates'],
            1,
        )

        self.assertEqual(
            r['preview_corrected_fields'],
            0,
        )

    def test_numeric_change_preserved(self):
        old = (
            'This is a sufficiently long prefix 10 '
            'and a sufficiently long suffix.'
        )

        r = build_correction_report(
            *sample(
                old,
                old.replace('10', '20'),
            )
        )

        self.assertEqual(
            r['total_gap_candidates'],
            1,
        )

        self.assertEqual(
            r['preview_corrected_fields'],
            0,
        )

    def test_synthetic(self):
        f, n, a = tone()

        for c in n['pages'][0]['lines'][0]['spans'][0]['chars']:
            c['synthetic'] = True

        self.assertEqual(
            build_correction_report(f, n, a)['preview_corrected_fields'],
            0,
        )

    def test_invisible(self):
        f, n, a = tone()

        n['pages'][0]['lines'][0]['spans'][0]['alpha'] = 0

        self.assertEqual(
            build_correction_report(f, n, a)['preview_corrected_fields'],
            0,
        )

    def test_superscript(self):
        f, n, a = tone()

        n['pages'][0]['lines'][0]['spans'][0]['flags'] |= 1

        self.assertEqual(
            build_correction_report(f, n, a)['preview_corrected_fields'],
            0,
        )

    def test_competing(self):
        f, n, a = tone()

        a['decisions'][0]['issues'].append(
            'competing_native_matches'
        )

        self.assertEqual(
            build_correction_report(f, n, a)['preview_corrected_fields'],
            0,
        )

    def test_multiple_gaps(self):
        f, n, a = tone()

        a['gap_candidates'] *= 2

        self.assertEqual(
            build_correction_report(f, n, a)['preview_corrected_fields'],
            0,
        )

    def test_immutable_and_deterministic(self):
        args = artifact()
        before = copy.deepcopy(args)

        r = build_correction_report(*args)

        self.assertEqual(args, before)

        self.assertEqual(
            r,
            build_correction_report(*args),
        )

        self.assertEqual(
            r['corrections_applied_to_production'],
            0,
        )

    def test_hash_mismatch(self):
        f, n, a = tone()

        f[0]['source_sha256'] = 'bad'

        with self.assertRaises(ValueError):
            build_correction_report(f, n, a)


if __name__ == '__main__':
    unittest.main()