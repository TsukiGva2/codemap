"""Send chat messages to a model through OpenRouter and return the reply text."""

from collections.abc import Callable
import time
from typing import Protocol

import httpx

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "anthropic/claude-haiku-5.5"
REQUEST_TIMEOUT_SECONDS = 120.0
MAX_ATTEMPTS = 5
_FIRST_BACKOFF_SECONDS = 2.0
_RETRY_STATUS_FLOOR = 500
_TOO_MANY_REQUESTS = 429

ChatMessage = dict[str, str]


class OpenRouterError(RuntimeError):
    """The model could not be reached, refused the request, or replied in an unexpected shape."""


class ModelClient(Protocol):
    """Anything that answers a chat conversation with plain text."""

    def complete(self, messages: list[ChatMessage]) -> str:
        """Return the model's reply to ``messages``."""
        ...


class OpenRouterClient:
    """A ``ModelClient`` for OpenRouter's chat completions endpoint.

    The key is checked only when a call is made, so runs that need no model call work
    without one.
    """

    def __init__(
        self,
        api_key: str | None,
        model: str,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Keep the key, model and HTTP client; ``sleep`` is replaceable in tests."""
        self._api_key = api_key
        self._model = model
        self._http = http or httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS)
        self._sleep = sleep

    def complete(self, messages: list[ChatMessage]) -> str:
        """POST the conversation, retrying with backoff on 429, 5xx and network errors.

        Raises:
            OpenRouterError: no key, a non-retryable status, retries exhausted, or a reply
                without text.
        """
        if not self._api_key:
            msg = "OPENROUTER_API_KEY is not set; it is needed to group this file"
            raise OpenRouterError(msg)
        response = self._post_with_retries(messages)
        try:
            content: object = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as err:
            msg = f"OpenRouter replied without message text: {response.text[:200]}"
            raise OpenRouterError(msg) from err
        if not isinstance(content, str):
            msg = f"OpenRouter replied without message text: {response.text[:200]}"
            raise OpenRouterError(msg)
        return content

    def _post_with_retries(self, messages: list[ChatMessage]) -> httpx.Response:
        """Return the first successful response; back off 2, 4, 8, 16 s between attempts."""
        problem = ""
        for attempt in range(MAX_ATTEMPTS):
            if attempt:
                self._sleep(_FIRST_BACKOFF_SECONDS * 2 ** (attempt - 1))
            try:
                response = self._http.post(
                    OPENROUTER_URL,
                    headers={"Authorization": f"Bearer {self._api_key}", "X-Title": "codemap"},
                    json={"model": self._model, "messages": messages},
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
            except httpx.TransportError as err:
                problem = f"network error: {type(err).__name__}"
                continue
            status = response.status_code
            if status == _TOO_MANY_REQUESTS or status >= _RETRY_STATUS_FLOOR:
                problem = f"HTTP {status}"
                continue
            if response.is_error:
                msg = f"OpenRouter refused the request: HTTP {status}: {response.text[:200]}"
                raise OpenRouterError(msg)
            return response
        msg = f"OpenRouter failed after {MAX_ATTEMPTS} attempts; last: {problem}"
        raise OpenRouterError(msg)
