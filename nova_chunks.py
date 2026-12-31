"""Bounded, ordered transcript chunks for meeting summarization."""


def transcript_chunks(text: str, limit: int = 8000) -> list[str]:
    if limit < 1:
        raise ValueError("limit must be positive")
    chunks = []
    remaining = text.strip()
    while len(remaining) > limit:
        split = remaining.rfind("\n", 0, limit + 1)
        if split < limit // 2:
            split = remaining.rfind(" ", 0, limit + 1)
        if split < limit // 2:
            split = limit
        chunks.append(remaining[:split].strip())
        remaining = remaining[split:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks
