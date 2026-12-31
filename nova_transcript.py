"""Transcript window stitching for readable rolling speech recognition."""
from __future__ import annotations

import re

_LINE = re.compile(r"^\[([\d.]+)s.*?([\d.]+)s\] (.*)$")
_SENTENCE_END = re.compile(r"""[.!?]["'”’)]*$""")
_WORD = re.compile(r"\w+", re.UNICODE)


def remove_window_overlap(previous: str, current: str, max_words: int = 12) -> str:
    """Remove a matching word boundary from two overlapping ASR windows."""
    old = list(_WORD.finditer(previous))
    new = list(_WORD.finditer(current))
    for size in range(min(len(old), len(new), max_words), 0, -1):
        if size == 1 and len(new[0].group()) < 4:
            continue
        if [m.group().casefold() for m in old[-size:]] == [m.group().casefold() for m in new[:size]]:
            return current[new[size - 1].end():].lstrip(" ,.!?;:—–-")
    return current


def append_transcript_window(
    transcript: list[str], text: str, start_seconds: float, end_seconds: float
) -> tuple[str, bool]:
    """Append a recognized window, joining it to the previous unfinished sentence."""
    line = f"[{start_seconds:05.1f}s–{end_seconds:05.1f}s] {text.strip()}"
    if transcript:
        match = _LINE.match(transcript[-1])
        if match and not _SENTENCE_END.search(match.group(3).rstrip()):
            line = (
                f"[{float(match.group(1)):05.1f}s–{end_seconds:05.1f}s] "
                f"{match.group(3).rstrip()} {text.strip()}"
            )
            transcript[-1] = line
            return line, True
    transcript.append(line)
    return line, False


def last_window_text(line: str) -> str:
    match = _LINE.match(line)
    return match.group(3) if match else ""
