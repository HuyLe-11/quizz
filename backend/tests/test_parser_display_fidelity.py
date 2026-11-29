import copy
import unittest
from unittest.mock import patch

from backend.engine.parser_display_fidelity import (
    formula_review,
    optional_corrections,
)

from backend.engine.parser_production_model import (
    KEY,
    attach_presentations,
    apply_presentation,
    presentation_index,
)

from backend.tests.test_parser_production_model import (
    sample,
)


class DisplayFidelityTests(unittest.TestCase):

    def test_ambiguous_angle_is_review_only(self):
        self.assertIn(
            'ambiguous_angle_pi_notation',
            formula_review([
                r'$\frac{\angle \pi}{3}$'
            ]),
        )

        self.assertNotIn(
            'ambiguous_angle_pi_notation',
            formula_review([
                r'$\angle ABC$'
            ]),
        )

    def test_malformed(self):
        self.assertIn(
            'unresolved_formula_delimiter',
            formula_review([
                'Text $ ^{2-}.'
            ]),
        )

    def test_code_protected(self):
        self.assertEqual(
            formula_review([
                '```python\nvalue = "$x"\n```'
            ]),
            [],
        )

    def test_opt_in_disabled(self):
        with patch.dict(
            'os.environ',
            {'QUIZPDF_ENABLE_NATIVE_PREVIEWS': '0'},
        ):
            self.assertIsNone(
                optional_corrections(
                    b'',
                    [],
                    {},
                    [],
                )
            )

    def test_projection_keeps_original_and_review(self):
        data = sample()

        stem = (
            r'Example heading $\frac{\angle \pi}{3}$'
        )

        data['questions'][0][
            'question_content'
        ][0]['value'] = stem

        q = attach_presentations(
            b'',
            data,
        )[0]

        q['id'] = 'q1'

        self.assertTrue(
            q['requires_source_image']
        )

        self.assertEqual(
            q['question_content'][-1]['value'],
            stem,
        )

        self.assertIn(
            'ambiguous_angle_pi_notation',
            q[KEY]['issues'],
        )

        item = apply_presentation(
            {'question': stem},
            q,
            {
                'extra': {
                    KEY: presentation_index([q])
                }
            },
        )

        self.assertTrue(
            item['formula_review']
        )

    def test_stale_correction_not_used(self):
        q = attach_presentations(
            b'',
            sample(),
        )[0]

        q['id'] = 'q1'

        q[KEY]['response_mode'] = 'legacy'

        q[KEY]['corrected_question_content'] = [
            {
                'type': 'text',
                'value': 'Corrected',
            }
        ]

        exam = {
            'extra': {
                KEY: presentation_index([q])
            }
        }

        before = copy.deepcopy(q)

        self.assertEqual(
            apply_presentation(
                {'question': 'Original'},
                q,
                exam,
            )['question'],
            'Corrected',
        )

        self.assertEqual(before, q)

        q['question_content'][0]['value'] += (
            ' changed'
        )

        self.assertEqual(
            apply_presentation(
                {'question': 'Original'},
                q,
                exam,
            )['question'],
            'Original',
        )


if __name__ == '__main__':
    unittest.main()