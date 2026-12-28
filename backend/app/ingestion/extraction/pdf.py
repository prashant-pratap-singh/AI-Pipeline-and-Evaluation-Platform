from typing import BinaryIO

from pypdf import PdfReader
from pypdf.errors import DependencyError

from app.ingestion.extraction.base import (
    ExtractedText,
    ExtractionLimits,
    ProcessingError,
    text_too_long,
)


def extract_pdf(source: BinaryIO, limits: ExtractionLimits) -> ExtractedText:
    try:
        return _extract(source, limits)
    except ProcessingError:
        raise
    except DependencyError as exc:
        # AES decryption needs the optional `cryptography` package, which is not installed.
        raise ProcessingError("encrypted_document", "The PDF uses unsupported encryption") from exc
    except Exception as exc:
        # pypdf raises many unrelated exception types on corrupt input (KeyError, RecursionError,
        # ...). Translate them at this boundary; the cause is chained and logged by the service.
        raise ProcessingError("malformed_document", "The PDF could not be parsed") from exc


def _extract(source: BinaryIO, limits: ExtractionLimits) -> ExtractedText:
    reader = PdfReader(source, strict=False)
    # Many PDFs are "encrypted" with an empty user password; those are readable by anyone.
    if reader.is_encrypted and not reader.decrypt(""):
        raise ProcessingError("encrypted_document", "The PDF is password protected")

    page_count = len(reader.pages)
    if page_count > limits.max_pdf_pages:
        raise ProcessingError(
            "document_too_large", f"The PDF has more than {limits.max_pdf_pages} pages"
        )

    pages: list[str] = []
    total = 0
    for page in reader.pages:
        text = page.extract_text()
        total += len(text)
        if total > limits.max_chars:
            raise text_too_long(limits)
        pages.append(text)

    return ExtractedText(
        "\n\n".join(pages),
        {
            "page_count": page_count,
            # Usually scanned images: no OCR is performed, so report rather than hide them.
            "pages_without_text": sum(not text.strip() for text in pages),
        },
    )
