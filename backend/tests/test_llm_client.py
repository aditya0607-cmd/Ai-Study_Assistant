from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest

from app.config import Settings
from app.llm import client as client_module
from app.llm.client import (
    ChatResult,
    LLMClient,
    LLMError,
    LLMJSONError,
    ThinkTagFilter,
    extract_json,
    strip_think_blocks,
)


def make_settings(**overrides: Any) -> Settings:
    base = {
        "nvidia_api_key": "test-key",
        "llm_model_main": "main-model",
        "llm_model_fast": "fast-model",
        "llm_model_fallback": "fallback-model",
        "llm_max_attempts": 3,
        "llm_retry_base_seconds": 0.0,
        "llm_max_requests_per_minute": 1000,
        "llm_max_concurrency": 8,
    }
    base.update(overrides)
    return Settings(**base)


def completion(text: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=text),
                finish_reason="stop",
            )
        ],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
    )


class FakeCompletions:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any):
        self.calls.append(kwargs)
        result = self.handler(kwargs)
        if asyncio.iscoroutine(result):
            return await result
        return result


class FakeOpenAI:
    def __init__(self, handler=completion("OK"), embed_handler=None) -> None:
        self.chat = SimpleNamespace(completions=FakeCompletions(handler))
        self.embeddings = SimpleNamespace(create=self._embed)
        self._embed_handler = embed_handler or self._default_embed
        self.embed_calls: list[dict[str, Any]] = []

    async def _embed(self, **kwargs: Any):
        self.embed_calls.append(kwargs)
        return self._embed_handler(kwargs)

    @staticmethod
    def _default_embed(kwargs: dict[str, Any]) -> SimpleNamespace:
        return SimpleNamespace(
            data=[
                SimpleNamespace(index=i, embedding=[float(i), 1.0])
                for i in range(len(kwargs["input"]))
            ],
            usage=SimpleNamespace(total_tokens=7),
        )


def status_error(status: int, message: str = "boom") -> openai.APIStatusError:
    request = httpx.Request("POST", "https://example.test/v1/chat/completions")
    response = httpx.Response(status, request=request)
    return openai.APIStatusError(message, response=response, body=None)


def test_think_filter_handles_split_tags() -> None:
    filter_ = ThinkTagFilter()
    pieces = ["<thi", "nk>secret</thi", "nk>Hello", " wor", "ld"]
    output = "".join(filter_.feed(piece) for piece in pieces) + filter_.flush()
    assert output == "Hello world"


def test_think_filter_keeps_plain_text_and_drops_unterminated() -> None:
    assert strip_think_blocks("Answer <thinking>hidden</thinking> here") == "Answer  here"
    assert strip_think_blocks("Only answer") == "Only answer"
    assert strip_think_blocks("Answer <think never closed") == "Answer"


def test_extract_json_accepts_fences_and_prose() -> None:
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Here you go: {"a": [1, 2]} done') == {"a": [1, 2]}
    with pytest.raises(LLMJSONError):
        extract_json("no json here")


@pytest.mark.asyncio
async def test_chat_retries_rate_limit_then_succeeds() -> None:
    calls = {"count": 0}

    def handler(_kwargs: dict[str, Any]):
        calls["count"] += 1
        if calls["count"] == 1:
            raise status_error(429, "rate limited")
        return completion("Recovered")

    records: list[Any] = []

    async def logger(record: Any) -> None:
        records.append(record)

    api = FakeOpenAI(handler)
    client = LLMClient(make_settings(), client=api, call_logger=logger)
    result = await client.chat([{"role": "user", "content": "hi"}])

    assert result.text == "Recovered"
    assert calls["count"] == 2
    assert [record.status for record in records] == ["error", "success"]
    assert records[-1].prompt_tokens == 10


@pytest.mark.asyncio
async def test_chat_falls_back_on_end_of_life() -> None:
    def handler(kwargs: dict[str, Any]):
        if kwargs["model"] == "main-model":
            raise status_error(410, "end of life")
        return completion("From fallback")

    api = FakeOpenAI(handler)
    client = LLMClient(make_settings(), client=api, call_logger=None)
    result = await client.chat([{"role": "user", "content": "hi"}], model="main")

    assert result.text == "From fallback"
    assert result.used_fallback is True
    assert result.model == "fallback-model"
    assert [call["model"] for call in api.chat.completions.calls] == [
        "main-model",
        "fallback-model",
    ]


@pytest.mark.asyncio
async def test_chat_does_not_retry_auth_errors() -> None:
    def handler(_kwargs: dict[str, Any]):
        raise status_error(401, "bad key")

    api = FakeOpenAI(handler)
    client = LLMClient(make_settings(), client=api, call_logger=None)
    with pytest.raises(LLMError):
        await client.chat([{"role": "user", "content": "hi"}])
    assert len(api.chat.completions.calls) == 1  # Fatal: no retry, no fallback


@pytest.mark.asyncio
async def test_empty_reply_falls_back_immediately() -> None:
    def handler(kwargs: dict[str, Any]):
        if kwargs["model"] == "fast-model":
            return completion("")
        return completion("From fallback")

    api = FakeOpenAI(handler)
    client = LLMClient(make_settings(), client=api, call_logger=None)
    result = await client.chat([{"role": "user", "content": "hi"}], model="fast")

    assert result.text == "From fallback"
    assert result.used_fallback is True
    assert [call["model"] for call in api.chat.completions.calls] == [
        "fast-model",
        "fallback-model",
    ]


class PointAnswer(client_module.BaseModel):
    answer: str
    score: int


@pytest.mark.asyncio
async def test_json_retries_once_with_validation_feedback() -> None:
    replies = [
        completion('{"answer": "yes"}'),
        completion('{"answer": "yes", "score": 3}'),
    ]

    def handler(_kwargs: dict[str, Any]):
        return replies.pop(0)

    api = FakeOpenAI(handler)
    client = LLMClient(make_settings(), client=api, call_logger=None)
    parsed = await client.json(
        [{"role": "user", "content": "grade"}], PointAnswer, kind="grade"
    )

    assert parsed.answer == "yes"
    assert parsed.score == 3
    assert len(api.chat.completions.calls) == 2
    correction = api.chat.completions.calls[1]["messages"][-1]["content"]
    assert "score" in correction


@pytest.mark.asyncio
async def test_embeddings_use_input_type_and_batches() -> None:
    api = FakeOpenAI()
    client = LLMClient(
        make_settings(embed_batch_max_items=2, embed_batch_token_budget=10_000),
        client=api,
        call_logger=None,
    )
    result = await client.embed(["a", "b", "c"], input_type="query")

    assert len(api.embed_calls) == 2
    assert api.embed_calls[0]["extra_body"] == {"input_type": "query"}
    assert api.embed_calls[0]["input"] == ["a", "b"]
    assert result.vectors == [[0.0, 1.0], [1.0, 1.0], [0.0, 1.0]]
    assert result.dimensions == 2


@pytest.mark.asyncio
async def test_stream_ignores_reasoning_content() -> None:
    class FakeStream:
        def __aiter__(self):
            self._events = iter(
                [
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    content=None, reasoning_content="secret"
                                )
                            )
                        ]
                    ),
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    content="<think>hidden</think>Hello", reasoning_content=None
                                )
                            )
                        ]
                    ),
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(content=" world", reasoning_content=None)
                            )
                        ]
                    ),
                ]
            )
            return self

        async def __anext__(self):
            try:
                return next(self._events)
            except StopIteration:
                raise StopAsyncIteration

    def handler(_kwargs: dict[str, Any]):
        return FakeStream()

    api = FakeOpenAI(handler)
    client = LLMClient(make_settings(), client=api, call_logger=None)
    chunks = [chunk async for chunk in client.stream([{"role": "user", "content": "hi"}])]
    assert "".join(chunks) == "Hello world"
    assert "secret" not in "".join(chunks)


def delta_event(*, content: str | None = None, reasoning: str | None = None):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(
                    content=content, reasoning_content=reasoning
                )
            )
        ]
    )


class FakeAsyncStream:
    def __init__(self, events: list[Any]) -> None:
        self._events = list(events)
        self.closed = False

    def __aiter__(self):
        return self._iterate()

    async def _iterate(self):
        for event in self._events:
            yield event

    async def close(self) -> None:
        self.closed = True


class HangingStream:
    def __init__(self) -> None:
        self.closed = False

    def __aiter__(self):
        return self

    async def __anext__(self):
        await asyncio.sleep(10)
        raise StopAsyncIteration

    async def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_stream_falls_back_when_primary_only_reasons() -> None:
    def handler(kwargs: dict[str, Any]):
        if kwargs["model"] == "main-model":
            return FakeAsyncStream([delta_event(reasoning="thinking hard")])
        return FakeAsyncStream([delta_event(content="From fallback")])

    api = FakeOpenAI(handler)
    client = LLMClient(make_settings(), client=api, call_logger=None)
    chunks = [
        chunk async for chunk in client.stream([{"role": "user", "content": "hi"}])
    ]

    assert "".join(chunks) == "From fallback"
    assert [call["model"] for call in api.chat.completions.calls] == [
        "main-model",
        "fallback-model",
    ]


@pytest.mark.asyncio
async def test_stream_falls_back_when_first_token_times_out() -> None:
    primary = HangingStream()

    def handler(kwargs: dict[str, Any]):
        if kwargs["model"] == "main-model":
            return primary
        return FakeAsyncStream([delta_event(content="Fallback after timeout")])

    api = FakeOpenAI(handler)
    client = LLMClient(
        make_settings(llm_stream_first_token_timeout_seconds=0.05),
        client=api,
        call_logger=None,
    )
    chunks = [
        chunk async for chunk in client.stream([{"role": "user", "content": "hi"}])
    ]

    assert "".join(chunks) == "Fallback after timeout"
    assert primary.closed is True


def test_chat_result_defaults_are_safe() -> None:
    result = ChatResult(text="x", model="m", latency_ms=1)
    assert result.used_fallback is False
