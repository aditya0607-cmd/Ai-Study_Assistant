"""Split extracted blocks into overlapping, locator-aware chunks."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from app.services.extraction import ExtractedBlock

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_STOPWORDS = {
    "about", "above", "after", "again", "against", "also", "because", "been",
    "before", "being", "between", "both", "could", "does", "doing", "down",
    "during", "each", "from", "further", "have", "having", "here", "into",
    "itself", "more", "most", "other", "over", "same", "should", "some",
    "such", "than", "that", "their", "them", "then", "there", "these", "they",
    "this", "those", "through", "under", "until", "very", "were", "what",
    "when", "where", "which", "while", "with", "would", "your", "yours",
}


@dataclass
class ChunkDraft:
    index: int
    text: str
    token_count: int
    locator: str
    page_start: int | None
    page_end: int | None


def estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / 4))


def chunk_blocks(
    blocks: list[ExtractedBlock],
    *,
    target_tokens: int = 800,
    overlap_tokens: int = 100,
) -> list[ChunkDraft]:
    target_chars = max(200, target_tokens * 4)
    overlap_chars = max(0, min(overlap_tokens * 4, target_chars // 2))
    drafts: list[ChunkDraft] = []
    for block in blocks:
        pieces = _split_text(block.text, target_chars, overlap_chars)
        for piece in pieces:
            text = piece.strip()
            if not text:
                continue
            drafts.append(
                ChunkDraft(
                    index=len(drafts),
                    text=text,
                    token_count=estimate_tokens(text),
                    locator=block.locator,
                    page_start=block.page_number,
                    page_end=block.page_number,
                )
            )
    return drafts


def _split_text(text: str, max_chars: int, overlap_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    windows: list[str] = []
    current = ""
    for paragraph in paragraphs:
        units = (
            [paragraph]
            if len(paragraph) <= max_chars
            else _sentence_windows(paragraph, max_chars, overlap_chars)
        )
        for unit in units:
            candidate = f"{current}\n\n{unit}".strip() if current else unit
            if len(candidate) <= max_chars:
                current = candidate
            else:
                if current:
                    windows.append(current)
                    current = _overlap_tail(current, overlap_chars)
                if len(unit) > max_chars:
                    windows.extend(_hard_windows(unit, max_chars, overlap_chars))
                    current = ""
                else:
                    current = f"{current}\n\n{unit}".strip() if current else unit
    if current:
        windows.append(current)
    return windows


def _sentence_windows(text: str, max_chars: int, overlap_chars: int) -> list[str]:
    sentences = [part for part in _SENTENCE_END.split(text) if part.strip()]
    return _pack(sentences, max_chars, overlap_chars)


def _pack(units: list[str], max_chars: int, overlap_chars: int) -> list[str]:
    windows: list[str] = []
    current = ""
    for unit in units:
        candidate = f"{current} {unit}".strip() if current else unit
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                windows.append(current)
                current = _overlap_tail(current, overlap_chars)
            if len(unit) > max_chars:
                windows.extend(_hard_windows(unit, max_chars, overlap_chars))
                current = ""
            else:
                current = f"{current} {unit}".strip() if current else unit
    if current:
        windows.append(current)
    return windows


def _hard_windows(text: str, max_chars: int, overlap_chars: int) -> list[str]:
    step = max(1, max_chars - overlap_chars)
    return [text[start : start + max_chars] for start in range(0, len(text), step)]


def _overlap_tail(text: str, overlap_chars: int) -> str:
    if overlap_chars <= 0:
        return ""
    tail = text[-overlap_chars:]
    space = tail.find(" ")
    return tail[space + 1 :] if space >= 0 else tail


def derive_topics(blocks: list[ExtractedBlock], limit: int = 6) -> list[str]:
    """Headings first, then frequent meaningful words as a fallback."""
    headings: list[str] = []
    for block in blocks:
        for line in block.text.splitlines():
            cleaned = line.strip().lstrip("#").strip()
            if not cleaned or len(cleaned) > 80:
                continue
            if line.strip().startswith("#") or (
                len(cleaned.split()) <= 8 and not cleaned.endswith(".")
            ):
                if cleaned not in headings:
                    headings.append(cleaned)
    if headings:
        return headings[:limit]

    words = re.findall(r"[A-Za-z][A-Za-z-]{4,}", " ".join(b.text for b in blocks))
    counts = Counter(word.lower() for word in words if word.lower() not in _STOPWORDS)
    return [word.title() for word, _count in counts.most_common(limit)]
