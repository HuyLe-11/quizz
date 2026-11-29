"""OpenAI-compatible text generation, independent of Gemini embeddings."""
from __future__ import annotations

import os
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv

from .gemini_service import GeminiAPIError, GeminiConfigurationError


class TextGenerator(Protocol):
    def generate_text(self, prompt: str, *, system_instruction: str | None = None) -> str: ...


class LLMAPIError(GeminiAPIError):
    pass


class LLMConfigurationError(GeminiConfigurationError):
    pass


class LLMService:
    """Non-streaming chat completions client. No retries or model fallbacks."""

    def __init__(self, *, client: httpx.Client | None = None) -> None:
        load_dotenv(os.path.join(os.path.dirname(__file__), '..', '.env'), override=False)
        self._key = os.getenv('LLM_API_KEY', '').strip()
        self.base_url = os.getenv('LLM_BASE_URL', '').strip().rstrip('/')
        self.model = os.getenv('LLM_MODEL_NAME', '').strip()
        if not self._key or not self.base_url or not self.model:
            raise LLMConfigurationError('LLM_API_KEY, LLM_BASE_URL and LLM_MODEL_NAME are required.')
        try:
            parsed = urlsplit(self.base_url)
            valid_url = (parsed.scheme == 'https' and bool(parsed.hostname)
                         and parsed.username is None and parsed.password is None
                         and not parsed.query and not parsed.fragment)
        except ValueError:
            valid_url = False
        if not valid_url:
            raise LLMConfigurationError('LLM_BASE_URL must be an HTTPS API base URL.')
        free_flag = os.getenv('LLM_FREE_ONLY', '1').strip()
        if free_flag not in {'0', '1'}:
            raise LLMConfigurationError('LLM_FREE_ONLY must be 0 or 1.')
        self.free_only = free_flag == '1'
        if self.free_only and (
            self.base_url != 'https://openrouter.ai/api/v1'
            or not (self.model.endswith(':free') or self.model == 'openrouter/free')
        ):
            raise LLMConfigurationError('Free-only mode requires an OpenRouter free model.')
        self._owns_client = client is None
        self.client = client if client is not None else httpx.Client(timeout=90.0, follow_redirects=False)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> LLMService:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def generate_text(self, prompt: str, *, system_instruction: str | None = None) -> str:
        if not isinstance(prompt, str) or not prompt.strip():
            raise LLMConfigurationError('Prompt must be non-empty.')
        messages = []
        if system_instruction is not None:
            if not isinstance(system_instruction, str) or not system_instruction.strip():
                raise LLMConfigurationError('System instruction must be non-empty.')
            messages.append({'role': 'system', 'content': system_instruction})
        messages.append({'role': 'user', 'content': prompt})
        payload: dict[str, Any] = {'model': self.model, 'messages': messages, 'stream': False}
        if self.free_only:
            payload['provider'] = {'max_price': {'prompt': 0, 'completion': 0, 'request': 0}}
        try:
            response = self.client.post(
                f'{self.base_url}/chat/completions',
                headers={'Authorization': f'Bearer {self._key}', 'Content-Type': 'application/json'},
                json=payload, follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise LLMAPIError('LLM request timed out.') from None
        except httpx.RequestError:
            raise LLMAPIError('LLM network request failed.') from None
        if not response.is_success:
            raise LLMAPIError(f'LLM API returned HTTP {response.status_code}.', status_code=response.status_code)
        try:
            data = response.json()
        except ValueError:
            raise LLMAPIError('LLM returned invalid JSON.') from None
        if not isinstance(data, dict):
            raise LLMAPIError('LLM returned an invalid response.')
        if data.get('error') is not None:
            error = data['error']
            code = error.get('code') if isinstance(error, dict) else None
            status = code if type(code) is int and 400 <= code <= 599 else None
            raise LLMAPIError('LLM returned an error.', status_code=status)
        try:
            choice = data['choices'][0]
            finish = choice.get('finish_reason')
            content = choice['message']['content']
        except (KeyError, IndexError, TypeError, AttributeError):
            raise LLMAPIError('LLM response contained no generated text.') from None
        if finish not in (None, 'stop'):
            raise LLMAPIError('LLM response did not finish normally.')
        if not isinstance(content, str) or not content.strip():
            raise LLMAPIError('LLM response contained no generated text.')
        return content
