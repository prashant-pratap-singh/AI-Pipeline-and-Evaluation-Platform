"""Extractor registry: supporting a new type means adding one function and one entry here."""

from typing import BinaryIO

from app.ingestion.extraction.base import (
    ExtractedText,
    ExtractionLimits,
    Extractor,
    ProcessingError,
)
from app.ingestion.extraction.docx import extract_docx
from app.ingestion.extraction.pdf import extract_pdf
from app.ingestion.extraction.plain import extract_plain_text
from app.ingestion.validation import MIME_DOCX, MIME_PDF, MIME_TEXT

EXTRACTORS: dict[str, Extractor] = {
    MIME_TEXT: extract_plain_text,
    MIME_PDF: extract_pdf,
    MIME_DOCX: extract_docx,
}


def extract_text(mime_type: str, source: BinaryIO, limits: ExtractionLimits) -> ExtractedText:
    extractor = EXTRACTORS.get(mime_type)
    if extractor is None:
        raise ProcessingError("unsupported_type", "No extractor is available for this type")
    return extractor(source, limits)


__all__ = ["ExtractedText", "ExtractionLimits", "ProcessingError", "extract_text"]
