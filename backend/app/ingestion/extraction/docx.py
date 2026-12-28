"""DOCX text extraction using only the standard library.

python-docx was not used because it depends on lxml's compiled extension and builds the whole
document in memory. Streaming the XML lets us bound the work and refuse DTDs (entity attacks).
"""

import re
import zipfile
import zlib
from typing import BinaryIO
from xml.etree.ElementTree import ParseError, XMLParser  # noqa: S405 (DTDs are refused below)

from app.ingestion.extraction.base import (
    ExtractedText,
    ExtractionLimits,
    ProcessingError,
    text_too_long,
)

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_NOTES = ("word/footnotes.xml", "word/endnotes.xml")
_HEADER_FOOTER = re.compile(r"word/(header|footer)\d*\.xml")
_BLOCK = 64 * 1024
_PARSE_FAILURES = (
    zipfile.BadZipFile,
    zlib.error,
    ParseError,
    LookupError,  # missing part or unknown XML encoding
    ValueError,  # unsupported multi-byte XML encoding
    EOFError,
    RuntimeError,  # encrypted member or unsupported compression method
    OSError,
)


class _TextCollector:
    """XMLParser target that keeps visible run text and paragraph boundaries."""

    def __init__(self, limits: ExtractionLimits) -> None:
        self._limits = limits
        self._parts: list[str] = []
        self._chars = 0
        self._runs = 0
        self._in_text = False
        self._fallback = 0

    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        # Valid DOCX files never contain a DTD. Refusing it blocks entity-expansion attacks.
        raise ProcessingError("malformed_document", "The DOCX contains a forbidden DTD")

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        if tag == _FALLBACK:
            self._fallback += 1  # legacy duplicate of content already read from mc:Choice
        elif tag == _W + "r":
            self._runs += 1
        elif tag == _W + "t":
            self._in_text = True
        elif self._runs and tag == _W + "tab":  # outside a run this is a tab-stop definition
            self._add("\t")
        elif self._runs and tag in (_W + "br", _W + "cr"):
            self._add("\n")

    def end(self, tag: str) -> None:
        if tag == _FALLBACK:
            self._fallback -= 1
        elif tag == _W + "r":
            self._runs -= 1
        elif tag == _W + "t":
            self._in_text = False
        elif tag == _W + "p":
            self._add("\n\n")

    def data(self, data: str) -> None:
        if self._in_text:
            self._add(data)

    def close(self) -> str:
        return "".join(self._parts)

    def _add(self, text: str) -> None:
        if self._fallback:
            return
        self._chars += len(text)
        if self._chars > self._limits.max_chars:
            raise text_too_long(self._limits)
        self._parts.append(text)


def _read_part(archive: zipfile.ZipFile, name: str, limits: ExtractionLimits) -> str:
    collector = _TextCollector(limits)
    parser = XMLParser(target=collector)  # noqa: S314 (collector refuses DTDs)
    size = 0
    with archive.open(name) as part:
        while block := part.read(_BLOCK):
            size += len(block)  # counts real decompressed bytes, not the header's claim
            if size > limits.max_docx_xml_bytes:
                raise ProcessingError("document_too_large", "The DOCX expands to too much data")
            parser.feed(block)
    parser.close()
    return collector.close()


def extract_docx(source: BinaryIO, limits: ExtractionLimits) -> ExtractedText:
    try:
        with zipfile.ZipFile(source) as archive:
            names = archive.namelist()
            parts = ["word/document.xml", *(n for n in _NOTES if n in names)]
            text = "\n\n".join(_read_part(archive, name, limits) for name in parts)
    except _PARSE_FAILURES as exc:
        raise ProcessingError("malformed_document", "The DOCX could not be parsed") from exc

    skipped = sorted(n for n in names if _HEADER_FOOTER.fullmatch(n))
    return ExtractedText(text, {"parts_not_extracted": skipped} if skipped else {})
