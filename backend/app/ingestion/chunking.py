"""Deterministic, boundary-aware text chunking.

Sizes are measured in characters. A real tokenizer would tie chunks to one model's vocabulary and
add a heavy dependency, so token counts are only estimated (about 4 characters per token, which
fits English prose and underestimates code and many non-Latin scripts).
"""

import math
import re
from dataclasses import dataclass

CHARS_PER_TOKEN = 4

# Preferred places to end a chunk, best first. Each match's end is a candidate cut.
_BOUNDARIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("paragraph", re.compile(r"\n\n")),
    ("sentence", re.compile(r"[.!?][\"')\]\u201d\u2019]*\s|[\u3002\uff01\uff1f]")),
    ("line", re.compile(r"\n")),
    ("word", re.compile(r"\s")),
)
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class ChunkingConfig:
    chunk_size: int = 1000
    chunk_overlap: int = 200

    def __post_init__(self) -> None:
        if self.chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if not 0 <= self.chunk_overlap < self.chunk_size:
            raise ValueError("chunk_overlap must be at least 0 and less than chunk_size")


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    # Offsets into the normalized text: text == source[char_start:char_end].
    char_start: int
    char_end: int
    boundary: str  # why the chunk ended here

    @property
    def token_estimate(self) -> int:
        return math.ceil(len(self.text) / CHARS_PER_TOKEN)


def chunk_text(text: str, config: ChunkingConfig) -> list[Chunk]:
    """Split `text` into ordered chunks of at most `chunk_size` characters.

    Every non-whitespace character lands in at least one chunk. `chunk_overlap` is a maximum:
    the repeated part starts at a word boundary, so it can be shorter.
    """
    chunks: list[Chunk] = []
    covered = 0  # end offset of the last chunk
    start = _skip_whitespace(text, 0)
    while start < len(text):
        end, boundary = _find_end(text, start, config)
        piece = text[start:end].rstrip()
        # With a large overlap a slice can fall entirely inside the previous chunk; skip it.
        if start + len(piece) > covered:
            covered = start + len(piece)
            chunks.append(Chunk(len(chunks), piece, start, covered, boundary))
        if end == len(text):
            break
        start = _skip_whitespace(text, _next_start(text, end, config.chunk_overlap))
    return chunks


def _skip_whitespace(text: str, position: int) -> int:
    match = _WHITESPACE.match(text, position)
    return match.end() if match else position


def _find_end(text: str, start: int, config: ChunkingConfig) -> tuple[int, str]:
    limit = start + config.chunk_size
    if limit >= len(text):
        return len(text), "end"
    # Cutting after start + overlap guarantees progress; the half-size floor avoids tiny chunks.
    floor = start + max(config.chunk_overlap + 1, config.chunk_size // 2)
    for name, pattern in _BOUNDARIES:
        cuts = [match.end() for match in pattern.finditer(text, start, limit)]
        if cuts and cuts[-1] >= floor:
            return cuts[-1], name
    return limit, "hard"


def _next_start(text: str, end: int, overlap: int) -> int:
    start = end - overlap
    if overlap == 0 or text[start - 1].isspace():
        return start
    # Move forward to the next word so the overlap does not begin mid-word.
    match = _WHITESPACE.search(text, start, end)
    return match.end() if match else start
