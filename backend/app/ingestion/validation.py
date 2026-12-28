"""Upload validation. Client-supplied filenames and content types are never trusted.

The declared Content-Type is ignored: the type is decided by an extension allowlist and must
be confirmed by the file's actual bytes.
"""

import codecs
import hashlib
import re
import unicodedata
import zipfile
from pathlib import PurePosixPath
from typing import BinaryIO

from app.core.errors import (
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    ValidationFailedError,
)

MIME_TEXT = "text/plain"
MIME_PDF = "application/pdf"
MIME_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

EXTENSION_TO_MIME = {".txt": MIME_TEXT, ".pdf": MIME_PDF, ".docx": MIME_DOCX}

_BLOCK = 64 * 1024
_MAX_NAME = 255
_UNSAFE = re.compile(r'[<>:"|?*%]')


def sanitize_filename(raw: str) -> str:
    """Reduce a client filename to a safe display label. It is never used as a path."""
    name = unicodedata.normalize("NFC", raw).replace("\\", "/").rsplit("/", 1)[-1]
    # Category C* covers control characters, bidi overrides (extension spoofing) and surrogates.
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C")
    name = " ".join(_UNSAFE.sub("_", name).split()).lstrip(". ")
    if not name:
        return "unnamed"
    if len(name) > _MAX_NAME:
        suffix = PurePosixPath(name).suffix[:16]
        name = name[: _MAX_NAME - len(suffix)] + suffix
    return name


def copy_with_limit(source: BinaryIO, target: BinaryIO, max_bytes: int) -> tuple[int, str]:
    """Copy, hashing as we go, and stop as soon as the limit is exceeded. Returns (size, sha256)."""
    digest, size = hashlib.sha256(), 0
    while block := source.read(_BLOCK):
        size += len(block)
        if size > max_bytes:
            raise PayloadTooLargeError(
                "File exceeds the maximum upload size", details={"max_bytes": max_bytes}
            )
        digest.update(block)
        target.write(block)
    if size == 0:
        raise ValidationFailedError("The uploaded file is empty")
    return size, digest.hexdigest()


def detect_mime_type(filename: str, content: BinaryIO) -> str:
    """Return the verified MIME type, or raise if the type is unsupported or content disagrees."""
    extension = PurePosixPath(filename).suffix.lower()
    mime = EXTENSION_TO_MIME.get(extension)
    if mime is None:
        raise UnsupportedMediaTypeError(
            "Unsupported file type", details={"supported": sorted(EXTENSION_TO_MIME)}
        )
    checks = {MIME_TEXT: _is_utf8_text, MIME_PDF: _is_pdf, MIME_DOCX: _is_docx}
    content.seek(0)
    matches = checks[mime](content)
    content.seek(0)
    if not matches:
        hint = " (text files must be UTF-8)" if mime == MIME_TEXT else ""
        raise UnsupportedMediaTypeError(f"File content does not match its {extension} type{hint}")
    return mime


def _is_pdf(content: BinaryIO) -> bool:
    return b"%PDF-" in content.read(1024)


def _is_docx(content: BinaryIO) -> bool:
    try:
        with zipfile.ZipFile(content) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return False
    return {"[Content_Types].xml", "word/document.xml"} <= names


def _is_utf8_text(content: BinaryIO) -> bool:
    decoder = codecs.getincrementaldecoder("utf-8")()
    first = True
    try:
        while block := content.read(_BLOCK):
            if first and block.startswith((b"%PDF-", b"PK\x03\x04")):
                return False
            first = False
            if b"\x00" in block:
                return False
            decoder.decode(block)
        decoder.decode(b"", final=True)
    except UnicodeDecodeError:
        return False
    return True
