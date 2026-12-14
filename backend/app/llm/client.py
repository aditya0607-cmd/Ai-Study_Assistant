"""The only module allowed to call the NVIDIA NIM API.

Features: shared rate limit (30 rpm, 3 concurrent), bounded retries with
exponential backoff and jitter, fallback model, SSE-safe think-block
stripping, JSON extraction + Pydantic validation, and usage logging.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import openai
from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

ModelAlias = Literal["main", "fast", "fallback"]


class LLMError(RuntimeError):
    """Base error for all LLM failures. Messages never contain the API key."""


class LLMNotConfiguredError(LLMError):
    """Raised when NVIDIA_API_KEY is missing."""


class LLMResponseError(LLMError):
    """Raised when the model reply cannot be used."""


class LLMJSONError(LLMResponseError):
    """Raised when JSON output is missing or fails validation twice."""


class LLMEmptyReplyError(LLMResponseError):
    """Raised when a model returns no visible content (for example, only reasoning)."""


@dataclass
class ChatResult:
    text: str
    model: str
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    finish_reason: str | None = None
    used_fallback: bool = False
    raw: Any = field(default=None, repr=False)


@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    model: str
    dimensions: int
    latency_ms: int
    total_tokens: int | None = None


class RateLimiter:
    """Sliding-window request limiter plus a hard concurrency cap."""

    def __init__(self, max_requests: int, window_seconds: float, max_concurrency: int):
        self.max_requests = max(1, max_requests)
        self.window_seconds = window_seconds
        self._events: deque[float] = deque()
        self._lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))

    async def acquire(self) -> None:
        await self._semaphore.acquire()
        try:
            while True:
                async with self._lock:
                    now = time.monotonic()
                    while self._events and now - self._events[0] >= self.window_seconds:
                        self._events.popleft()
                    if len(self._events) < self.max_requests:
                        self._events.append(now)
                        return
                    wait_for = self.window_seconds - (now - self._events[0])
                await asyncio.sleep(max(wait_for, 0.01))
        except BaseException:
            self._semaphore.release()
            raise

    def release(self) -> None:
        self._semaphore.release()

    async def __aenter__(self) -> RateLimiter:
        await self.acquire()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self.release()


_OPEN_TAG = re.compile(r"<(think|thinking|reasoning|analysis)\b[^>]*>", re.I)
_CLOSE_TAG = re.compile(r"</(think|thinking|reasoning|analysis)\s*>", re.I)
_OPEN_PREFIXES = ("<think", "<thinking", "<reasoning", "<analysis")
_CLOSE_PREFIXES = ("</think", "</thinking", "</reasoning", "</analysis")


def _partial_suffix(buffer: str, prefixes: Sequence[str]) -> str:
    lowered = buffer.lower()
    best = ""
    for prefix in prefixes:
        for size in range(1, len(prefix) + 1):
            candidate = prefix[:size]
            if len(candidate) > len(best) and lowered.endswith(candidate):
                best = buffer[-len(candidate) :]
    return best


class ThinkTagFilter:
    """Incrementally removes reasoning blocks, even when split across chunks."""

    def __init__(self) -> None:
        self._buffer = ""
        self._in_block = False

    def feed(self, chunk: str) -> str:
        if not chunk:
            return ""
        self._buffer += chunk
        emitted: list[str] = []
        while self._buffer:
            if self._in_block:
                match = _CLOSE_TAG.search(self._buffer)
                if match:
                    self._buffer = self._buffer[match.end() :]
                    self._in_block = False
                    continue
                self._buffer = _partial_suffix(self._buffer, _CLOSE_PREFIXES)
                break

            match = _OPEN_TAG.search(self._buffer)
            if match:
                emitted.append(self._buffer[: match.start()])
                self._buffer = self._buffer[match.end() :]
                self._in_block = True
                continue

            held = _partial_suffix(self._buffer, _OPEN_PREFIXES)
            if held:
                emitted.append(self._buffer[: len(self._buffer) - len(held)])
                self._buffer = held
            else:
                lowered = self._buffer.lower()
                positions = [
                    lowered.find(prefix)
                    for prefix in _OPEN_PREFIXES
                    if prefix in lowered
                ]
                if positions:
                    start = min(positions)
                    if ">" not in self._buffer[start:]:
                        # Unterminated opening tag: hold it until flush().
                        emitted.append(self._buffer[:start])
                        self._buffer = self._buffer[start:]
                        break
                emitted.append(self._buffer)
                self._buffer = ""
            break
        return "".join(emitted)

    def flush(self) -> str:
        if self._in_block:
            self._buffer = ""
            return ""
        text = self._buffer
        lowered = text.lower()
        for prefix in _OPEN_PREFIXES:
            index = lowered.find(prefix)
            if index >= 0:
                text = text[:index]
                break
        self._buffer = ""
        return text


def strip_think_blocks(text: str) -> str:
    """Remove complete or unterminated reasoning blocks from a full reply."""
    filtered = ThinkTagFilter()
    return (filtered.feed(text) + filtered.flush()).strip()


def extract_json(text: str) -> Any:
    """Pull the first JSON object/array out of a model reply."""
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (cleaned.find("{"), cleaned.find("[")) if i >= 0]
    if not starts:
        raise LLMJSONError("The model did not return JSON.")
    start = min(starts)
    end_char = "}" if cleaned[start] == "{" else "]"
    end = cleaned.rfind(end_char)
    if end <= start:
        raise LLMJSONError("The model returned incomplete JSON.")
    try:
        return json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMJSONError(f"The model returned invalid JSON: {exc.msg}.") from exc


@dataclass
class CallRecord:
    model: str
    kind: str
    status: str
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    error_message: str | None = None
    used_fallback: bool = False
    attempt: int = 1


class CallLogger:
    """Best-effort writer for the llm_calls table."""

    def __init__(self, session_factory: Callable[[], Any] | None = None) -> None:
        self._session_factory = session_factory

    async def __call__(self, record: CallRecord) -> None:
        if self._session_factory is None:
            return
        from app.models.entities import LLMCall

        try:
            async with self._session_factory() as session:
                session.add(
                    LLMCall(
                        model=record.model,
                        kind=record.kind,
                        status=record.status,
                        latency_ms=record.latency_ms,
                        prompt_tokens=record.prompt_tokens,
                        completion_tokens=record.completion_tokens,
                        error_message=(record.error_message or None),
                        used_fallback=record.used_fallback,
                        attempt=record.attempt,
                    )
                )
                await session.commit()
        except Exception:  # Logging must never break a study request.
            logger.warning("Could not write llm_calls row", exc_info=True)


_RETRYABLE = (
    openai.RateLimitError,
    openai.APITimeoutError,
    openai.APIConnectionError,
    openai.InternalServerError,
)


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, _RETRYABLE):
        return True
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code >= 500 or exc.status_code == 429
    return isinstance(exc, (asyncio.TimeoutError, TimeoutError))


def _is_fatal(exc: Exception) -> bool:
    """Client-side problems where retrying or falling back is pointless."""
    if isinstance(exc, openai.AuthenticationError):
        return True
    if isinstance(exc, openai.PermissionDeniedError):
        return True
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code in {400, 401, 402, 403}
    return False


def _safe_message(exc: Exception) -> str:
    text = str(exc).replace("\n", " ").strip()
    return (text or exc.__class__.__name__)[:400]


def _visible_text(response: Any) -> str:
    """Return the user-visible reply, excluding reasoning-only content."""
    choice = response.choices[0] if response.choices else None
    text = (choice.message.content if choice and choice.message else "") or ""
    return strip_think_blocks(text)


async def _close_stream(stream_obj: Any) -> None:
    """Best-effort close for an abandoned streaming response."""
    close = getattr(stream_obj, "close", None)
    if close is None:
        return
    try:
        await close()
    except Exception:  # noqa: BLE001 - cleanup must not mask the real error
        logger.debug("Could not close the LLM stream", exc_info=True)


class LLMClient:
    def __init__(
        self,
        settings: Settings | None = None,
        client: AsyncOpenAI | None = None,
        call_logger: CallLogger | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client
        self._logger = call_logger or CallLogger()
        self.limiter = RateLimiter(
            max_requests=self.settings.llm_max_requests_per_minute,
            window_seconds=60.0,
            max_concurrency=self.settings.llm_max_concurrency,
        )

    @property
    def client(self) -> AsyncOpenAI:
        if self._client is None:
            if not self.settings.key_configured:
                raise LLMNotConfiguredError(
                    "NVIDIA_API_KEY is not configured. Add it to backend/.env."
                )
            self._client = AsyncOpenAI(
                api_key=self.settings.nvidia_api_key,
                base_url=self.settings.nvidia_base_url,
                timeout=self.settings.llm_request_timeout_seconds,
                max_retries=0,
            )
        return self._client

    def model_for(self, alias: ModelAlias | str) -> str:
        if alias == "main":
            return self.settings.llm_model_main
        if alias == "fast":
            return self.settings.llm_model_fast
        if alias == "fallback":
            return self.settings.llm_model_fallback
        return alias

    def _backoff(self, attempt: int) -> float:
        base = min(self.settings.llm_retry_base_seconds * (2 ** (attempt - 1)), 20.0)
        return base + random.uniform(0, base * 0.4)

    async def _candidates(self, primary: str) -> list[str]:
        fallback = self.settings.llm_model_fallback
        return [primary] if primary == fallback else [primary, fallback]

    async def _call(
        self,
        operation: Callable[[str], Any],
        *,
        primary: str,
        kind: str,
        log_success: bool = True,
    ) -> tuple[Any, str, bool, int]:
        """Run an operation with retries, then the fallback model."""
        last_error: Exception | None = None
        for model_index, model in enumerate(await self._candidates(primary)):
            used_fallback = model_index > 0
            for attempt in range(1, self.settings.llm_max_attempts + 1):
                started = time.perf_counter()
                try:
                    async with self.limiter:
                        result = await operation(model)
                    latency = int((time.perf_counter() - started) * 1000)
                    if log_success:
                        await self._record(
                            model=model,
                            kind=kind,
                            status="success",
                            latency_ms=latency,
                            used_fallback=used_fallback,
                            attempt=attempt,
                            result=result,
                        )
                    return result, model, used_fallback, latency
                except Exception as exc:  # noqa: BLE001 - classified below
                    latency = int((time.perf_counter() - started) * 1000)
                    last_error = exc
                    retryable = _is_retryable(exc)
                    fatal = _is_fatal(exc)
                    await self._record(
                        model=model,
                        kind=kind,
                        status="error",
                        latency_ms=latency,
                        error_message=_safe_message(exc),
                        used_fallback=used_fallback,
                        attempt=attempt,
                    )
                    if fatal:
                        raise LLMError(_safe_message(exc)) from exc
                    if not retryable:
                        break  # Move straight to the fallback model.
                    if attempt < self.settings.llm_max_attempts:
                        delay = self._backoff(attempt)
                        logger.warning(
                            "LLM %s attempt %s/%s failed on %s: %s. Retrying in %.1fs.",
                            kind,
                            attempt,
                            self.settings.llm_max_attempts,
                            model,
                            _safe_message(exc),
                            delay,
                        )
                        await asyncio.sleep(delay)
        raise LLMError(
            f"The model call failed after retries: {_safe_message(last_error)}"
            if last_error
            else "The model call failed."
        ) from last_error

    async def _record(
        self,
        *,
        model: str,
        kind: str,
        status: str,
        latency_ms: int,
        used_fallback: bool,
        attempt: int,
        error_message: str | None = None,
        result: Any = None,
    ) -> None:
        usage = getattr(result, "usage", None)
        await self._logger(
            CallRecord(
                model=model,
                kind=kind,
                status=status,
                latency_ms=latency_ms,
                prompt_tokens=getattr(usage, "prompt_tokens", None),
                completion_tokens=getattr(usage, "completion_tokens", None),
                error_message=error_message,
                used_fallback=used_fallback,
                attempt=attempt,
            )
        )

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: ModelAlias | str = "main",
        temperature: float = 0.3,
        max_tokens: int | None = None,
        kind: str = "chat",
        json_mode: bool = False,
        extra_body: dict[str, Any] | None = None,
    ) -> ChatResult:
        resolved = self.model_for(model)

        async def operation(model_id: str) -> Any:
            response = await self.client.chat.completions.create(
                model=model_id,
                messages=messages,  # type: ignore[arg-type]
                temperature=temperature,
                max_tokens=max_tokens,
                extra_body=extra_body,
            )
            if not _visible_text(response):
                # A reasoning-only reply (all tokens spent thinking) is useless
                # here. Skip retries and move straight to the fallback model.
                raise LLMEmptyReplyError("The model returned an empty reply.")
            return response

        response, used_model, used_fallback, latency = await self._call(
            operation, primary=resolved, kind=kind
        )
        choice = response.choices[0] if response.choices else None
        text = _visible_text(response)
        if not text:
            raise LLMResponseError("The model returned an empty reply.")
        return ChatResult(
            text=text,
            model=used_model,
            latency_ms=latency,
            prompt_tokens=getattr(response.usage, "prompt_tokens", None),
            completion_tokens=getattr(response.usage, "completion_tokens", None),
            finish_reason=getattr(choice, "finish_reason", None),
            used_fallback=used_fallback,
            raw=response,
        )

    async def stream(
        self,
        messages: list[dict[str, str]],
        *,
        model: ModelAlias | str = "main",
        temperature: float = 0.3,
        max_tokens: int | None = None,
        kind: str = "chat",
    ) -> AsyncIterator[str]:
        """Yield cleaned text deltas. reasoning_content is never exposed."""
        resolved = self.model_for(model)
        started = time.perf_counter()
        usage: dict[str, int | None] = {"prompt": None, "completion": None}

        async def operation(model_id: str) -> Any:
            return await self.client.chat.completions.create(
                model=model_id,
                messages=messages,  # type: ignore[arg-type]
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )

        async def consume(stream_obj: Any, deadline: float | None) -> AsyncIterator[str]:
            """Yield visible text; ``deadline`` limits the wait for the first."""
            filter_ = ThinkTagFilter()
            iterator = stream_obj.__aiter__()
            while True:
                try:
                    if deadline is None:
                        event = await iterator.__anext__()
                    else:
                        remaining = deadline - time.perf_counter()
                        if remaining <= 0:
                            raise asyncio.TimeoutError
                        event = await asyncio.wait_for(
                            iterator.__anext__(), timeout=remaining
                        )
                except StopAsyncIteration:
                    break
                event_usage = getattr(event, "usage", None)
                if event_usage:
                    usage["prompt"] = getattr(event_usage, "prompt_tokens", None)
                    usage["completion"] = getattr(
                        event_usage, "completion_tokens", None
                    )
                choices = getattr(event, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                piece = getattr(delta, "content", None) if delta else None
                if not piece:
                    continue
                cleaned = filter_.feed(piece)
                if cleaned:
                    deadline = None
                    yield cleaned
            tail = filter_.flush()
            if tail:
                yield tail

        async def log(
            status: str,
            used_model: str,
            used_fallback: bool,
            error_message: str | None = None,
        ) -> None:
            await self._logger(
                CallRecord(
                    model=used_model,
                    kind=kind,
                    status=status,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    prompt_tokens=usage["prompt"],
                    completion_tokens=usage["completion"],
                    error_message=error_message,
                    used_fallback=used_fallback,
                )
            )

        fallback = self.settings.llm_model_fallback
        candidates = [resolved] if resolved == fallback else [resolved, fallback]
        last_error: Exception | None = None

        for index, candidate in enumerate(candidates):
            used_fallback = index > 0
            attempt_started = time.perf_counter()
            usage["prompt"] = usage["completion"] = None
            stream_obj, used_model, opened_with_fallback, _ = await self._call(
                operation, primary=candidate, kind=kind, log_success=False
            )
            used_fallback = used_fallback or opened_with_fallback
            produced = False
            deadline = (
                attempt_started
                + self.settings.llm_stream_first_token_timeout_seconds
            )
            try:
                async for delta in consume(stream_obj, deadline):
                    produced = True
                    yield delta
            except asyncio.TimeoutError:
                if produced:
                    await log(
                        "error", used_model, used_fallback, "The stream timed out."
                    )
                    raise
                last_error = LLMError(
                    "The model did not start replying in time."
                )
            except Exception as exc:  # noqa: BLE001 - logged then re-raised
                await log(
                    "error", used_model, used_fallback, _safe_message(exc)
                )
                raise
            finally:
                if not produced:
                    await _close_stream(stream_obj)

            if produced:
                await log("success", used_model, used_fallback)
                return

            if last_error is None:
                last_error = LLMResponseError("The model returned an empty reply.")
            await log(
                "error", used_model, used_fallback, _safe_message(last_error)
            )
            if index + 1 < len(candidates):
                logger.warning(
                    "LLM %s stream on %s produced no visible text after %.1fs; "
                    "trying %s.",
                    kind,
                    used_model,
                    time.perf_counter() - attempt_started,
                    candidates[index + 1],
                )

        raise last_error or LLMError("The model call failed.")

    async def json(
        self,
        messages: list[dict[str, str]],
        schema: type[BaseModel],
        *,
        model: ModelAlias | str = "main",
        temperature: float = 0.2,
        max_tokens: int | None = None,
        kind: str = "json",
    ) -> BaseModel:
        """Ask for JSON, validate, and retry once with the validation error."""
        attempt_messages = list(messages)
        last_error = "unknown validation error"
        for round_ in range(2):
            result = await self.chat(
                attempt_messages,
                model=model,
                temperature=temperature if round_ == 0 else 0.0,
                max_tokens=max_tokens,
                kind=kind,
            )
            try:
                payload = extract_json(result.text)
                return schema.model_validate(payload)
            except (LLMJSONError, ValidationError) as exc:
                last_error = str(exc)[:600]
                if round_ == 0:
                    attempt_messages = [
                        *messages,
                        {"role": "assistant", "content": result.text[:4000]},
                        {
                            "role": "user",
                            "content": (
                                "That reply did not match the required JSON "
                                f"schema. Error: {last_error}\n"
                                "Return corrected JSON only. No prose, no code "
                                "fences."
                            ),
                        },
                    ]
        raise LLMJSONError(
            f"The model did not return valid JSON after two attempts: {last_error}"
        )

    async def embed(
        self,
        texts: Sequence[str],
        *,
        input_type: Literal["passage", "query"] = "passage",
        kind: str = "embedding",
    ) -> EmbeddingResult:
        if not texts:
            return EmbeddingResult([], self.settings.embed_model, 0, 0)
        vectors: list[list[float]] = []
        dimensions = 0
        total_tokens = 0
        started = time.perf_counter()

        for batch in self._batch(texts):
            async def operation(model_id: str, batch: list[str] = batch) -> Any:
                return await self.client.embeddings.create(
                    model=model_id,
                    input=batch,
                    extra_body={"input_type": input_type},
                )

            response, _model, _fallback, _latency = await self._call(
                operation, primary=self.settings.embed_model, kind=kind
            )
            ordered = sorted(response.data, key=lambda item: item.index)
            for item in ordered:
                vector = [float(value) for value in item.embedding]
                dimensions = len(vector)
                vectors.append(vector)
            usage = getattr(response, "usage", None)
            total_tokens += int(getattr(usage, "total_tokens", 0) or 0)

        return EmbeddingResult(
            vectors=vectors,
            model=self.settings.embed_model,
            dimensions=dimensions,
            latency_ms=int((time.perf_counter() - started) * 1000),
            total_tokens=total_tokens or None,
        )

    def _batch(self, texts: Sequence[str]) -> list[list[str]]:
        max_items = max(1, self.settings.embed_batch_max_items)
        budget = max(1, self.settings.embed_batch_token_budget)
        batches: list[list[str]] = []
        current: list[str] = []
        tokens = 0
        for text in texts:
            estimate = max(1, len(text) // 4)
            if current and (
                len(current) >= max_items or tokens + estimate > budget
            ):
                batches.append(current)
                current, tokens = [], 0
            current.append(text)
            tokens += estimate
        if current:
            batches.append(current)
        return batches


_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    """Process-wide client, sharing the rate limiter and DB call log."""
    global _client
    if _client is None:
        from app.db import SessionLocal

        _client = LLMClient(call_logger=CallLogger(SessionLocal))
    return _client


def reset_llm_client() -> None:
    """Test helper."""
    global _client
    _client = None
