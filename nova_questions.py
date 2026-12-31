"""Conservative speech-question detection helpers for rolling transcripts."""

from __future__ import annotations

import re


_WORD = re.compile(r"[\w']+", re.UNICODE)
_START = re.compile(
    r"^(?:what|why|when|where|who|whom|whose|which|how|can|could|would|will|is|are|am|do|does|did|should|has|have|had)\b",
    re.IGNORECASE,
)
_INCOMPLETE_END = re.compile(
    r"\b(?:a|an|the|and|or|but|to|of|for|with|about|is|are|was|were|do|does|did|can|could|would|will|should|what|how|why|who|which|my|your|their|this|that)$",
    re.IGNORECASE,
)


def normalize_question(text: str) -> str:
    return " ".join(_WORD.findall(text.casefold()))


def is_complete_question(text: str) -> bool:
    """Reject short fragments; accept punctuation or a complete interrogative clause."""
    cleaned = " ".join(text.strip().split())
    words = _WORD.findall(cleaned)
    if len(words) < 3 or not _START.search(cleaned):
        return False
    if _INCOMPLETE_END.search(cleaned.rstrip(" .,!?:;\"'")):
        return False
    if cleaned.rstrip().endswith("?"):
        return True
    # Whisper sometimes omits punctuation; require a verb-like structure and
    # enough words so a fragment such as "What is" cannot trigger inference.
    return len(words) >= 4 and bool(re.search(r"\b(?:is|are|was|were|do|does|did|can|could|would|will|should|has|have|had)\b", cleaned, re.I))


def is_question_fragment(text: str) -> bool:
    """Return true for an unfinished interrogative tail that can join the next window."""
    cleaned = " ".join(text.strip().split())
    words = _WORD.findall(cleaned)
    return len(words) >= 2 and bool(_START.search(cleaned)) and bool(
        _INCOMPLETE_END.search(cleaned.rstrip(" .,!?:;\"'"))
    )


def is_duplicate_question(question: str, recent: list[str], threshold: float = 0.82) -> bool:
    """Catch exact and near repeated rolling-window questions without dependencies."""
    from difflib import SequenceMatcher

    normalized = normalize_question(question)
    if not normalized:
        return True
    for previous in recent:
        other = normalize_question(previous)
        if normalized == other or SequenceMatcher(None, normalized, other).ratio() >= threshold:
            return True
    return False

