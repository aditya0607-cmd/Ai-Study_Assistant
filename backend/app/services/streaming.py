"""Server-Sent Events helpers shared by streaming routers."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any


def sse_event(data: str | dict[str, Any] | list[Any], event: str | None = None) -> str:
    payload = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    lines = []
    if event:
        lines.append(f"event: {event}")
    for line in payload.split("\n"):
        lines.append(f"data: {line}")
    return "\n".join(lines) + "\n\n"


async def sse_deltas(
    deltas: AsyncIterator[str],
    *,
    done_event: str = "done",
) -> AsyncIterator[str]:
    """Wrap text deltas in SSE frames, ending with a done event."""
    try:
        async for delta in deltas:
            yield sse_event({"text": delta}, event="delta")
        yield sse_event({}, event=done_event)
    except Exception as exc:  # noqa: BLE001 - delivered to the client as text
        yield sse_event({"detail": str(exc) or "Streaming failed."}, event="error")


SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}
