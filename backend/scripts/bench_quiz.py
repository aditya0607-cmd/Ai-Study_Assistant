import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.llm.client import LLMClient
from app.llm.prompts import QUIZ_SYSTEM, untrusted_block
from app.schemas.quiz import QuizDraftPayload

MATERIAL = """Photosynthesis is the process by which green plants, algae, and some
bacteria convert light energy into chemical energy. It takes place mainly in the
chloroplasts, using the green pigment chlorophyll.
Light-dependent reactions happen in the thylakoid membranes. Photosystem II
splits water, releasing oxygen, and the electron transport chain pumps protons
into the lumen. ATP synthase uses the proton gradient to make ATP, and NADP+ is
reduced to NADPH.
The Calvin cycle happens in the stroma. RuBisCO fixes carbon dioxide onto
ribulose-1,5-bisphosphate. ATP and NADPH reduce 3-phosphoglycerate to
glyceraldehyde-3-phosphate, which builds glucose, and the cycle regenerates.
Light intensity, carbon dioxide concentration, and temperature limit the rate.
Photoinhibition can damage photosystem II at very high light intensities.
"""


async def main() -> None:
    client = LLMClient()
    messages = [
        {"role": "system", "content": QUIZ_SYSTEM},
        {"role": "system", "content": untrusted_block("study material", MATERIAL)},
        {
            "role": "user",
            "content": (
                "Create 5 questions.\nAllowed types: multiple choice.\n"
                "Difficulty: easy.\nTopic focus: the most important ideas.\n"
                "Mix the allowed types where sensible."
            ),
        },
    ]
    for model in ("fast", "fallback"):
        started = time.perf_counter()
        try:
            payload = await client.json(
                messages,
                QuizDraftPayload,
                model=model,
                temperature=0.5,
                max_tokens=4000,
                kind="bench:quiz",
            )
            elapsed = time.perf_counter() - started
            print(model, "ok", f"{elapsed:.1f}s", len(payload.questions), "questions")
            for question in payload.questions[:2]:
                print(" -", question.prompt[:90])
        except Exception as exc:
            elapsed = time.perf_counter() - started
            print(model, "FAILED", f"{elapsed:.1f}s", type(exc).__name__, str(exc)[:200])


asyncio.run(main())
