import random

import pytest

from app.ingestion.chunking import ChunkingConfig, chunk_text

PROSE = "\n\n".join(
    " ".join(f"Paragraph {p} sentence {s} has some words." for s in range(p % 5 + 1))
    for p in range(40)
)


def chunks_of(text, size, overlap=0):
    return chunk_text(text, ChunkingConfig(size, overlap))


def assert_invariants(text, chunks, size, overlap):
    covered = [False] * len(text)
    for i, c in enumerate(chunks):
        assert c.index == i
        assert c.text == text[c.char_start : c.char_end]
        assert 0 < len(c.text) <= size
        covered[c.char_start : c.char_end] = [True] * len(c.text)
    for prev, cur in zip(chunks, chunks[1:], strict=False):
        assert prev.char_start < cur.char_start
        assert prev.char_end < cur.char_end
        assert prev.char_end - cur.char_start <= overlap
    lost = [ch for ch, seen in zip(text, covered, strict=True) if not seen and not ch.isspace()]
    assert lost == []


@pytest.mark.parametrize("text", ["", "   \n\n  "])
def test_empty_text_has_no_chunks(text):
    assert chunks_of(text, 10) == []


def test_text_smaller_than_one_chunk():
    (chunk,) = chunks_of("short", 100, 20)
    assert (chunk.text, chunk.char_start, chunk.char_end, chunk.boundary) == ("short", 0, 5, "end")


def test_text_exactly_one_chunk():
    assert [c.text for c in chunks_of("abcde", 5, 2)] == ["abcde"]


@pytest.mark.parametrize(
    ("text", "size", "first", "boundary"),
    [
        ("Alpha beta.\n\nGamma. Delta epsilon", 22, "Alpha beta.", "paragraph"),
        # A paragraph break in the first half would make a tiny chunk, so it is passed over.
        ("Hi.\n\nGamma one. Delta epsilon", 20, "Hi.\n\nGamma one.", "sentence"),
        ("Alpha beta gamma.\n\nDelta epsilon", 24, "Alpha beta gamma.", "paragraph"),
        ("One two. Three four", 14, "One two.", "sentence"),
        ("one two three\nfour five", 16, "one two three", "line"),
        ("one two three four", 10, "one two", "word"),
        ("abcdefghij", 4, "abcd", "hard"),
    ],
)
def test_prefers_natural_boundaries(text, size, first, boundary):
    chunk = chunks_of(text, size)[0]
    assert (chunk.text, chunk.boundary) == (first, boundary)


def test_overlap_repeats_whole_words():
    chunks = chunks_of("one two three four five six seven eight", 20, 10)
    for prev, cur in zip(chunks, chunks[1:], strict=False):
        assert cur.char_start < prev.char_end  # they really overlap
        assert prev.text.endswith(cur.text.split()[0]) or cur.text.split()[0] in prev.text.split()


def test_overlap_without_word_boundary_is_exact():
    assert [c.text for c in chunks_of("abcdefghij", 4, 2)] == ["abcd", "cdef", "efgh", "ghij"]


@pytest.mark.parametrize(("size", "overlap"), [(1, 0), (7, 6), (50, 0), (100, 99), (300, 60)])
def test_invariants_on_prose(size, overlap):
    assert_invariants(PROSE, chunks_of(PROSE, size, overlap), size, overlap)


def test_invariants_on_random_text():
    rng = random.Random(7)
    for _ in range(300):
        text = "".join(rng.choices("ab.!?  \n\n", k=rng.randrange(200)))
        size = rng.randrange(1, 40)
        overlap = rng.randrange(size)
        assert_invariants(text, chunks_of(text, size, overlap), size, overlap)


def test_deterministic():
    assert chunks_of(PROSE, 200, 40) == chunks_of(PROSE, 200, 40)


def test_token_estimate_rounds_up():
    assert chunks_of("abcde", 10)[0].token_estimate == 2


@pytest.mark.parametrize(("size", "overlap"), [(0, 0), (-1, 0), (10, 10), (10, -1)])
def test_invalid_config(size, overlap):
    with pytest.raises(ValueError, match="chunk_"):
        ChunkingConfig(size, overlap)
