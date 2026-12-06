"""Tests for the OpenRouter client, using httpx's mock transport (no network)."""

from collections.abc import Callable
import json

import httpx
import pytest

from codemap.openrouter_client import MAX_ATTEMPTS, OpenRouterClient, OpenRouterError

MESSAGES = [{"role": "user", "content": "hi"}]
Handler = Callable[[httpx.Request], httpx.Response]


def _ok(content: object = "# A\n1 B\n") -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def _client(
    handler: Handler, sleeps: list[float], key: str | None = "test-key"
) -> OpenRouterClient:
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenRouterClient(key, "some/model", http=http, sleep=sleeps.append)


def test_reply_text_is_returned_and_request_carries_key_title_and_model() -> None:
    """The request has the bearer key, the X-Title header and the chosen model."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok()

    assert _client(handler, []).complete(MESSAGES) == "# A\n1 B\n"
    assert seen[0].headers["Authorization"] == "Bearer test-key"
    assert seen[0].headers["X-Title"] == "codemap"
    assert json.loads(seen[0].content) == {"model": "some/model", "messages": MESSAGES}


def test_rate_limit_and_network_errors_are_retried_with_backoff() -> None:
    """429 and a dropped connection are retried after 2 s and then 4 s."""
    replies: list[httpx.Response | None] = [httpx.Response(429), None, _ok("done")]

    def handler(request: httpx.Request) -> httpx.Response:
        reply = replies.pop(0)
        if reply is None:
            message = "dropped"
            raise httpx.ConnectError(message, request=request)
        return reply

    sleeps: list[float] = []

    assert _client(handler, sleeps).complete(MESSAGES) == "done"
    assert sleeps == [2.0, 4.0]


def test_server_errors_give_up_after_the_last_attempt() -> None:
    """5xx on every attempt ends with a clear error naming the last problem."""
    sleeps: list[float] = []

    with pytest.raises(OpenRouterError, match=f"after {MAX_ATTEMPTS} attempts; last: HTTP 503"):
        _client(lambda _: httpx.Response(503), sleeps).complete(MESSAGES)
    assert sleeps == [2.0, 4.0, 8.0, 16.0]


def test_client_error_is_not_retried() -> None:
    """A 4xx other than 429 fails at once."""
    sleeps: list[float] = []

    with pytest.raises(OpenRouterError, match="refused the request: HTTP 401"):
        _client(lambda _: httpx.Response(401, text="bad key"), sleeps).complete(MESSAGES)
    assert sleeps == []


def test_missing_key_fails_before_any_request() -> None:
    """Without OPENROUTER_API_KEY the user is told why, and nothing is sent."""

    def handler(_: httpx.Request) -> httpx.Response:
        raise AssertionError

    with pytest.raises(OpenRouterError, match="OPENROUTER_API_KEY is not set"):
        _client(handler, [], key=None).complete(MESSAGES)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"choices": []}),
        _ok(None),
    ],
)
def test_reply_without_text_is_an_error(response: httpx.Response) -> None:
    """A body that is not JSON, has no choices, or has null content is reported."""
    with pytest.raises(OpenRouterError, match="replied without message text"):
        _client(lambda _: response, []).complete(MESSAGES)


def test_timeout_is_retried() -> None:
    """A read timeout is a network error like any other and gets the same backoff."""
    replies: list[httpx.Response | None] = [None, _ok("after timeout")]

    def handler(request: httpx.Request) -> httpx.Response:
        reply = replies.pop(0)
        if reply is None:
            message = "slow"
            raise httpx.ReadTimeout(message, request=request)
        return reply

    sleeps: list[float] = []

    assert _client(handler, sleeps).complete(MESSAGES) == "after timeout"
    assert sleeps == [2.0]
