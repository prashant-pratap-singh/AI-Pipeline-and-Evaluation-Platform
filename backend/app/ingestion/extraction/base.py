from dataclasses import dataclass, field
from typing import Any, BinaryIO, Protocol


class ProcessingError(Exception):
    """A document could not be processed. `message` is safe to store and to show to clients."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ExtractionLimits:
    max_pdf_pages: int = 500
    max_chars: int = 5_000_000
    max_docx_xml_bytes: int = 50 * 1024 * 1024


@dataclass(frozen=True)
class ExtractedText:
    text: str
    # Facts about the extraction, including anything that could not be extracted.
    metadata: dict[str, Any] = field(default_factory=dict)


class Extractor(Protocol):
    def __call__(self, source: BinaryIO, limits: ExtractionLimits) -> ExtractedText: ...


def text_too_long(limits: ExtractionLimits) -> ProcessingError:
    return ProcessingError(
        "document_too_large", f"The document has more than {limits.max_chars} characters of text"
    )
