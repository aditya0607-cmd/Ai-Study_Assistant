import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.llm.client import LLMClient
from app.llm.prompts import VIVA_GRADE_SYSTEM, untrusted_block
from app.services.viva import VivaGrade

MESSAGES = [
    {"role": "system", "content": VIVA_GRADE_SYSTEM},
    {
        "role": "user",
        "content": (
            "Question: Which pigment do green plants and algae primarily use to "
            "capture light energy for photosynthesis?\n"
            "Expected answer: Chlorophyll\n"
            "Rubric: Names chlorophyll.\n"
            "Difficulty: easy\n\n"
            + untrusted_block(
                "student answer",
                "Photosynthesis uses chlorophyll in chloroplasts to capture light "
                "and turn it into chemical energy.",
            )
        ),
    },
]


async def main() -> None:
    client = LLMClient()
    for model in ("fast", "fallback", "fallback"):
        started = time.perf_counter()
        try:
            result = await client.chat(
                MESSAGES, model=model, temperature=0.1, max_tokens=700, kind="bench:grade"
            )
        except Exception as exc:
            print(model, "chat failed:", type(exc).__name__, str(exc)[:120])
            continue
        elapsed = time.perf_counter() - started
        print(
            model,
            f"{elapsed:.1f}s",
            "chars:", len(result.text),
            "finish:", result.finish_reason,
            "tokens:", result.completion_tokens,
        )
        print("  ", result.text[:160].replace("\n", " "))
        try:
            grade = await client.json(
                MESSAGES,
                VivaGrade,
                model=model,
                temperature=0.1,
                max_tokens=700,
                kind="bench:grade",
            )
            print("   json ok:", grade.rating, grade.next_difficulty)
        except Exception as exc:
            print("   json failed:", type(exc).__name__, str(exc)[:200])


asyncio.run(main())
