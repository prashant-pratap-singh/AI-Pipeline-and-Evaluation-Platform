from typing import BinaryIO

from app.ingestion.extraction.base import (
    ExtractedText,
    ExtractionLimits,
    ProcessingError,
    text_too_long,
)


def extract_plain_text(source: BinaryIO, limits: ExtractionLimits) -> ExtractedText:
    try:
        text = source.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        # Fail instead of using errors="replace", which would silently lose data.
        raise ProcessingError("invalid_encoding", "The text file is not valid UTF-8") from exc
    if len(text) > limits.max_chars:
        raise text_too_long(limits)
    return ExtractedText(text)
