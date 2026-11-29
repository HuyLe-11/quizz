"""Offline tests for the configurable generation provider."""
import json
import os
import unittest
from unittest.mock import Mock, patch

import httpx

from backend.rag.gemini_service import GeminiAPIError
from backend.rag.llm_service import LLMService, LLMAPIError, LLMConfigurationError
from backend.rag.question_generation import QuestionGenerationService
from backend.tests.test_question_generation import CHUNK, DOC_ID, output


FREE_CONFIG = {
    'LLM_API_KEY': 'mock-only-key',
    'LLM_BASE_URL': 'https://openrouter.ai/api/v1',
    'LLM_MODEL_NAME': 'nvidia/nemotron-3-ultra-550b-a55b:free',
    'LLM_FREE_ONLY': '1',
}


class LLMServiceTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, FREE_CONFIG, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def service(self, handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        self.addCleanup(client.close)
        return LLMService(client=client)

    def test_free_request_and_content(self):
        def handler(req):
            self.assertEqual(str(req.url), FREE_CONFIG['LLM_BASE_URL'] + '/chat/completions')
            self.assertEqual(req.headers['Authorization'], 'Bearer mock-only-key')
            body = json.loads(req.content)
            self.assertEqual(body['model'], FREE_CONFIG['LLM_MODEL_NAME'])
            self.assertEqual(body['messages'], [{'role': 'system', 'content': 'JSON only'}, {'role': 'user', 'content': 'test'}])
            self.assertEqual(body['provider']['max_price'], {'prompt': 0, 'completion': 0, 'request': 0})
            self.assertNotIn('models', body)
            return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': 'answer', 'reasoning': 'not returned'}}]})
        self.assertEqual(self.service(handler).generate_text('test', system_instruction='JSON only'), 'answer')

    def test_free_mode_rejects_paid_model_and_other_gateway(self):
        for changes in ({'LLM_MODEL_NAME': 'deepseek/deepseek-v4.1-flash-1017'}, {'LLM_BASE_URL': 'https://api.deepseek.com'}):
            with self.subTest(changes=changes), patch.dict(os.environ, changes):
                with self.assertRaises(LLMConfigurationError):
                    LLMService()

    def test_paid_mode_is_explicit_and_uses_standard_payload(self):
        def handler(req):
            self.assertEqual(str(req.url), 'https://api.deepseek.com/chat/completions')
            self.assertNotIn('provider', json.loads(req.content))
            return httpx.Response(200, json={'choices': [{'message': {'content': 'ok'}}]})
        with patch.dict(os.environ, {'LLM_FREE_ONLY': '0', 'LLM_BASE_URL': 'https://api.deepseek.com', 'LLM_MODEL_NAME': 'deepseek-flash'}):
            self.assertEqual(self.service(handler).generate_text('test'), 'ok')

    def test_rejects_missing_key_and_insecure_url(self):
        for changes in ({'LLM_API_KEY': ''}, {'LLM_BASE_URL': 'http://openrouter.ai/api/v1'}):
            with self.subTest(changes=changes), patch.dict(os.environ, changes):
                with self.assertRaises(LLMConfigurationError):
                    LLMService()

    def test_http_errors_preserve_status_without_secret_or_retry(self):
        for code in (302, 401, 402, 429, 503):
            with self.subTest(code=code):
                handler = Mock(return_value=httpx.Response(code, text='mock-only-key raw body'))
                with self.assertRaises(GeminiAPIError) as caught:
                    self.service(handler).generate_text('test')
                self.assertEqual(caught.exception.status_code, code)
                self.assertNotIn('mock-only-key', str(caught.exception))
                handler.assert_called_once()

    def test_timeout(self):
        handler = Mock(side_effect=httpx.ReadTimeout('mock-only-key'))
        with self.assertRaises(LLMAPIError) as caught:
            self.service(handler).generate_text('test')
        self.assertNotIn('mock-only-key', str(caught.exception))
        handler.assert_called_once()

    def test_malformed_truncated_or_empty_response(self):
        for data in ({}, {'choices': [{'finish_reason': 'length', 'message': {'content': 'partial'}}]}, {'choices': [{'message': {'content': ''}}]}, {'error': {'code': 429, 'message': 'mock-only-key'}}):
            with self.subTest(data=data), self.assertRaises(LLMAPIError):
                self.service(lambda _: httpx.Response(200, json=data)).generate_text('test')


class ProviderIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.repo = Mock()
        self.repo.get_syllabus_document.return_value = {'title': 'Biology'}
        self.repo.match_syllabus_chunks.return_value = [CHUNK]
        self.gemini = Mock()
        self.gemini.embed_text.return_value = [0.0] * 1536
        self.gemini.generate_text.return_value = output()

    def test_openrouter_generates_and_verifies_with_gemini_embedding(self):
        svc = QuestionGenerationService(self.gemini, verify_questions=True, shuffle_answers=False)
        with patch.dict(os.environ, {'QUIZPDF_LLM_PROVIDER': 'openrouter'}), patch('backend.rag.question_generation.LLMService') as factory:
            generator = factory.return_value.__enter__.return_value
            generator.generate_text.return_value = output()
            result = svc.generate(self.repo, document_id=DOC_ID, topic='respiration', question_count=1)
            self.assertEqual(result.status, 'generated')
            self.assertEqual(generator.generate_text.call_count, 2)
            factory.return_value.__exit__.assert_called_once()
        self.gemini.embed_text.assert_called_once_with('respiration', task_type='RETRIEVAL_QUERY', output_dimensionality=1536)
        self.gemini.generate_text.assert_not_called()

    def test_gemini_keeps_legacy_behavior(self):
        svc = QuestionGenerationService(self.gemini, verify_questions=False, shuffle_answers=False)
        with patch.dict(os.environ, {'QUIZPDF_LLM_PROVIDER': 'gemini'}), patch('backend.rag.question_generation.LLMService') as factory:
            self.assertEqual(svc.generate(self.repo, document_id=DOC_ID, topic='respiration', question_count=1).status, 'generated')
            factory.assert_not_called()
        self.gemini.generate_text.assert_called_once()

    def test_no_generation_for_missing_owner_or_context(self):
        svc = QuestionGenerationService(self.gemini, verify_questions=False, shuffle_answers=False)
        with patch.dict(os.environ, {'QUIZPDF_LLM_PROVIDER': 'openai_compatible'}), patch('backend.rag.question_generation.LLMService') as factory:
            self.repo.get_syllabus_document.return_value = None
            self.assertIsNone(svc.generate(self.repo, document_id=DOC_ID, topic='respiration'))
            self.gemini.embed_text.assert_not_called()
            self.repo.get_syllabus_document.return_value = {'title': 'Biology'}
            self.repo.match_syllabus_chunks.return_value = []
            self.assertEqual(svc.generate(self.repo, document_id=DOC_ID, topic='respiration').status, 'insufficient_context')
            factory.assert_not_called()

    def test_provider_error_never_falls_back_to_gemini(self):
        svc = QuestionGenerationService(self.gemini, verify_questions=False, shuffle_answers=False)
        with patch.dict(os.environ, {'QUIZPDF_LLM_PROVIDER': 'openrouter'}), patch('backend.rag.question_generation.LLMService') as factory:
            factory.return_value.__enter__.return_value.generate_text.side_effect = LLMAPIError('quota', status_code=429)
            with self.assertRaises(LLMAPIError):
                svc.generate(self.repo, document_id=DOC_ID, topic='respiration', question_count=1)
            factory.return_value.__exit__.assert_called_once()
        self.gemini.generate_text.assert_not_called()