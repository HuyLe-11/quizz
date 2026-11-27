import copy
import unittest
from unittest.mock import Mock, patch

import pymupdf

from backend.engine.parser_inline_media import (
    KEY,
    _calibrate,
    _fingerprint,
    build_inline_media,
    project_media,
)

from backend.network.cloud_api import (
    _cloud_exam_response,
)

from backend.cloud_repository import (
    CloudRepositoryError,
)


def sample():
    q = {
        'id': 'q1',
        'type': 'fill_in',
        'multiple_choice': False,
        'question_id': 1,
        'question_content': [
            {
                'type': 'text',
                'value': 'Original',
            }
        ],
        'mcp_options': [],
        'match_pairs': [],
        'fill_in_answers': [],
        'explanation_content': [],
    }

    entry = {
        'fingerprint': _fingerprint(q),
        'override_stem': True,
        'question': 'Projected',
        'assets': {
            'imgs/a.jpg': {
                'image_path':
                    'user-a/assets/exam-a/question-media-1.png'
            }
        },
        'options': [
            {'label': k, 'content': k}
            for k in 'ABCD'
        ],
    }

    return q, {
        'id': 'exam-a',
        'name': 'Example',
        'extra': {
            KEY: {
                'q1': entry
            }
        },
        'questions': [q],
    }


class InlineMediaTests(unittest.TestCase):

    def test_no_media_no_pdf_read(self):
        self.assertEqual(
            build_inline_media(
                b'',
                ['No images'],
                [],
                'e',
            ),
            ({}, {}),
        )

    def test_calibration_requires_two_landmarks(self):
        with pymupdf.open() as doc:
            p = doc.new_page(
                width=300,
                height=400,
            )

            g = [
                pymupdf.Rect(50, 50, 100, 100),
                pymupdf.Rect(150, 150, 200, 200),
            ]

            a = {
                'a': (
                    1,
                    'image',
                    [100, 100, 200, 200],
                    '',
                )
            }

            self.assertIsNone(
                _calibrate([p], a, {1: g})
            )

            a['b'] = (
                1,
                'image',
                [300, 300, 400, 400],
                '',
            )

            self.assertAlmostEqual(
                _calibrate([p], a, {1: g}),
                2,
            )

            p.set_rotation(90)

            self.assertIsNone(
                _calibrate([p], a, {1: g})
            )

    def test_projection_does_not_change_legacy_or_infer_answer(self):
        q, exam = sample()

        before = copy.deepcopy(exam)

        item = {
            'response_mode': 'review',
            'question': 'Original',
        }

        refs = project_media(
            item,
            q,
            exam,
        )

        self.assertEqual(
            item['response_mode'],
            'image_choice',
        )

        self.assertEqual(
            item['option_answer'],
            [],
        )

        self.assertEqual(
            len(item['options']),
            4,
        )

        self.assertEqual(len(refs), 1)
        self.assertEqual(exam, before)

    def test_stale_projection(self):
        q, exam = sample()

        q['question_content'][0]['value'] += ' changed'

        item = {
            'response_mode': 'review',
            'question': 'Original',
        }

        self.assertEqual(
            project_media(item, q, exam),
            {},
        )

        self.assertEqual(
            item['response_mode'],
            'review',
        )

    def test_cross_owner_path_rejected(self):
        q, exam = sample()

        exam['extra'][KEY]['q1']['assets'][
            'imgs/a.jpg'
        ]['image_path'] = (
            'other/assets/exam-a/question-media-1.png'
        )

        with self.assertRaises(CloudRepositoryError):
            _cloud_exam_response(
                Mock(user_id='user-a'),
                exam,
            )

    def test_signed_mapping(self):
        q, exam = sample()

        path = exam['extra'][KEY]['q1'][
            'assets'
        ]['imgs/a.jpg']['image_path']

        with patch(
            'backend.network.cloud_api._signed_image_urls',
            return_value={
                path: 'https://example.test/signed'
            },
        ) as sign:

            result = _cloud_exam_response(
                Mock(user_id='user-a'),
                exam,
            )

        sign.assert_called_once()

        self.assertEqual(
            result['questions'][0]['inline_images'],
            {
                'imgs/a.jpg': 'https://example.test/signed'
            },
        )


if __name__ == '__main__':
    unittest.main()