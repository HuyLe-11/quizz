import copy
import unittest
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch

from backend.engine.parser_production_model import (
    KEY, DOCUMENT_KEY, attach_presentations, presentation_index, apply_presentation,
    extract_document_context, document_context,
)
from backend.engine.parser_type_report import build_question_type_report


def sample():
    instruction = 'Phần II. Trong mỗi ý a), b), c), d) chọn đúng hoặc sai.'
    stem = 'Example heading text.'
    statements = ['First statement.', 'Second statement.', 'Third statement.', 'Fourth statement.']
    q = dict(composite_id='example_S01_Q01', question_id=1, question_index=1,
             page_number=1, section_index=1, source_question_number=1,
             type='mcp', multiple_choice=False, section_instruction=instruction,
             question_content=[{'type':'text','value':stem}], explanation_content=[],
             mcp_options=[{'label': label.upper(), 'content':[{'type':'text','value':value}],
                           'is_correct':False, 'order_index':i} for i,(label,value) in enumerate(zip('abcd',statements))],
             match_pairs=[], fill_in_answers=[], shared_passage='')
    pages = ['\n'.join([instruction, 'Câu 1. '+stem] + [f'{label}) {value}' for label,value in zip('abcd',statements)] + ['HẾT'])]
    return {'questions':[q], 'page_texts':pages,
            'diagnostics':{'question_type':build_question_type_report([q])}}


class ProductionModelTests(unittest.TestCase):
    def test_live_true_false_and_legacy(self):
        parsed = sample()
        original = copy.deepcopy(parsed['questions'][0])
        q = attach_presentations(b'', parsed)[0]
        self.assertEqual(q['mcp_options'], original['mcp_options'])
        self.assertEqual(q['question_content'][1:], original['question_content'])
        self.assertEqual(q['question_content'][0]['value'], original['section_instruction'])
        self.assertEqual(q[KEY]['response_mode'], 'true_false')
        self.assertEqual(len(q[KEY]['statements']), 4)
        self.assertTrue(all(s['correct_answer'] is None for s in q[KEY]['statements']))
        q['id'] = 'record-1'
        idx = presentation_index([q])
        item = apply_presentation({'question':'legacy','options':[1]}, q, {'extra':{KEY:idx}})
        self.assertEqual(item['response_mode'], 'true_false')
        self.assertEqual(item['options'], [])
        self.assertEqual(len(item['statements']), 4)
        self.assertEqual(q['mcp_options'], original['mcp_options'])

    def test_stale_projection_becomes_review(self):
        q = attach_presentations(b'', sample())[0]
        q['id'] = 'record-1'
        idx = presentation_index([q])
        q['question_content'][-1]['value'] += ' changed'
        item = apply_presentation({'question':'legacy'}, q, {'extra':{KEY:idx}})
        self.assertEqual(item['response_mode'], 'review')
        self.assertNotIn('statements', item)
        self.assertEqual(presentation_index([q])['record-1']['response_mode'], 'review')

    def test_uuid_changes_do_not_invalidate(self):
        q = attach_presentations(b'', sample())[0]
        q['id'] = 'new-id'
        q['composite_id'] += '__page1_5'
        q['question_id'] = 5
        q['mcp_options'][0]['id'] = 'new-option'
        idx = presentation_index([q])
        self.assertEqual(idx['new-id']['response_mode'], 'true_false')

    def test_legacy_exam_unchanged(self):
        item = {'question':'legacy'}
        self.assertEqual(apply_presentation(item, {'id':'old'}, {}), item)

    def test_defer_on_projection_error(self):
        with patch('backend.engine.parser_production_model.build_text_statement_report',
                   side_effect=ValueError('invalid evidence')):
            q = attach_presentations(b'', sample())[0]
        self.assertEqual(q[KEY]['response_mode'], 'review')
        self.assertEqual(len(q['mcp_options']), 4)

    def test_document_context_boundary(self):
        pages = ['Header\n+ Cho biết: x = 1.\n+ Không làm tròn kết quả.\n# PHÂN I.\n+ Cho biết: x = 2.']
        self.assertEqual(extract_document_context(pages), '+ Cho biết: x = 1.\n+ Không làm tròn kết quả.')

    def test_sqlite_round_trip(self):
        from backend import db
        from backend.network.main import get_exam
        parsed = sample()
        parsed['page_texts'][0] = '+ Cho biết: x = 1.\n' + parsed['page_texts'][0]
        q = attach_presentations(b'', parsed)[0]
        q['id'] = 'q1'
        q['created_at'] = datetime.now(timezone.utc).isoformat()
        for i, o in enumerate(q['mcp_options']):
            o['id'] = f'o{i}'
        exam = dict(id='e1', name='example', uploaded_at=q['created_at'],
                    extra={KEY:presentation_index([q]), DOCUMENT_KEY:document_context([q])})
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.multiple(db, DATABASE_PATH=root/'quiz.sqlite3', STORAGE_DIR=root/'storage',
                                ASSETS_DIR=root/'storage'/'assets', LEGACY_JSON_PATH=root/'absent.json'):
                db.initialize_database()
                db.insert_exam(exam, [q])
                data = get_exam('e1')['data']
                self.assertEqual(data['document_context'], '+ Cho biết: x = 1.')
                self.assertEqual(data['questions'][0]['response_mode'], 'true_false')
                self.assertEqual(len(data['questions'][0]['statements']), 4)
                self.assertEqual(len(db.get_exam_record('e1')['questions'][0]['mcp_options']), 4)

    def test_missing_figure_requests_crop(self):
        parsed = sample()
        parsed['questions'][0]['question_content'][0]['value'] = 'Cho hình bên, hãy nhận xét.'
        parsed['questions'][0]['parser_warning'] = None
        q = attach_presentations(b'', parsed)[0]
        self.assertTrue(q['requires_source_image'])
        self.assertTrue(q['parse_fallback'])
        self.assertTrue(q['parser_warning'])


if __name__ == '__main__':
    unittest.main()
