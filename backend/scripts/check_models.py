#!/usr/bin/env python
"""Make one real call to every configured NVIDIA NIM model.

This intentionally uses the configured IDs, not guessed ones. If an endpoint has
been retired or is not callable, the script reports FAIL and exits non-zero so a
replacement can be chosen from build.nvidia.com's "Free Endpoint" models.

Run from backend/:  python scripts/check_models.py
"""

from __future__ import annotations

import asyncio
import sys
import time
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from openai import AsyncOpenAI  # noqa: E402

from app.config import get_settings  # noqa: E402


@dataclass
class CheckResult:
    kind: str
    label: str
    model: str
    ok: bool
    latency_ms: int
    detail: str


def _short_error(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    message = str(exc).replace("\n", " ").strip()
    if len(message) > 180:
        message = message[:177] + "..."
    prefix = f"HTTP {status}: " if status is not None else ""
    return f"{type(exc).__name__}: {prefix}{message}"


async def check_chat(
    client: AsyncOpenAI, label: str, model: str
) -> CheckResult:
    started = time.perf_counter()
    try:
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "user",
                    "content": "Reply with exactly the word OK and nothing else.",
                }
            ],
            max_tokens=256,
            temperature=0,
        )
        latency = int((time.perf_counter() - started) * 1000)
        choices = response.choices or []
        content = (choices[0].message.content or "").strip() if choices else ""
        if not choices:
            return CheckResult("chat", label, model, False, latency, "no choices returned")
        if not content:
            return CheckResult(
                "chat",
                label,
                model,
                False,
                latency,
                "callable but returned no final content (reasoning-only or empty)",
            )
        usage = getattr(response, "usage", None)
        tokens = getattr(usage, "total_tokens", None) if usage else None
        detail = f"reply={content[:40]!r}"
        if tokens is not None:
            detail += f", tokens={tokens}"
        return CheckResult("chat", label, model, True, latency, detail)
    except Exception as exc:  # noqa: BLE001 - report every provider failure
        latency = int((time.perf_counter() - started) * 1000)
        return CheckResult("chat", label, model, False, latency, _short_error(exc))


async def check_embedding(client: AsyncOpenAI, model: str) -> CheckResult:
    started = time.perf_counter()
    try:
        response = await client.embeddings.create(
            model=model,
            input=["The mitochondrion is the powerhouse of the cell."],
            extra_body={"input_type": "passage"},
        )
        latency = int((time.perf_counter() - started) * 1000)
        if not response.data:
            return CheckResult("embedding", "embed", model, False, latency, "no vectors")
        dimension = len(response.data[0].embedding)
        if dimension <= 0:
            return CheckResult(
                "embedding", "embed", model, False, latency, "empty vector"
            )
        return CheckResult(
            "embedding",
            "embed",
            model,
            True,
            latency,
            f"dimension={dimension}, input_type=passage",
        )
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - started) * 1000)
        return CheckResult("embedding", "embed", model, False, latency, _short_error(exc))


async def main() -> int:
    settings = get_settings()

    print(f"{settings.app_name} - NVIDIA NIM model check")
    print(f"base_url: {settings.nvidia_base_url}")
    if not settings.key_configured:
        print()
        print("FAIL: NVIDIA_API_KEY is empty.")
        print("Add it to backend/.env, then run this script again.")
        print("Do not paste the key into chat or commit it.")
        return 2

    print("key: configured (value not printed)")
    print()

    client = AsyncOpenAI(
        api_key=settings.nvidia_api_key,
        base_url=settings.nvidia_base_url,
        timeout=settings.llm_request_timeout_seconds,
        max_retries=0,
    )

    checks = await asyncio.gather(
        check_chat(client, "main", settings.llm_model_main),
        check_chat(client, "fast", settings.llm_model_fast),
        check_chat(client, "fallback", settings.llm_model_fallback),
        check_embedding(client, settings.embed_model),
    )
    await client.close()

    print(f"{'CHECK':<10} {'RESULT':<7} {'LATENCY':>8}  {'MODEL':<48} DETAIL")
    print("-" * 132)
    for result in checks:
        status = "PASS" if result.ok else "FAIL"
        print(
            f"{result.label:<10} {status:<7} {result.latency_ms:>6}ms  "
            f"{result.model:<48} {result.detail}"
        )

    failures = [result for result in checks if not result.ok]
    print()
    if failures:
        print(f"{len(failures)} of {len(checks)} checks failed.")
        print(
            "Do not guess a replacement. Verify a model marked 'Free Endpoint' "
            "on build.nvidia.com, make a real call, then update backend/.env."
        )
        return 1

    print(f"All {len(checks)} checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
