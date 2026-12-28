import hashlib
import io

import pytest

from app.core.errors import (
    PayloadTooLargeError,
    UnsupportedMediaTypeError,
    ValidationFailedError,
)
from app.ingestion.validation import (
    MIME_DOCX,
    MIME_PDF,
    MIME_TEXT,
    copy_with_limit,
    detect_mime_type,
    sanitize_filename,
)
from tests.factories import make_docx, make_pdf


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("report.pdf", "report.pdf"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\me\\notes.txt", "notes.txt"),
        ("a\x00b\r\n.txt", "ab.txt"),
        ("invoice\u202etxt.pdf", "invoicetxt.pdf"),  # right-to-left override spoofing
        ("..hidden.txt", "hidden.txt"),
        ('a<b>:"c|?*.txt', "a_b___c___.txt"),
        ("résumé 日本.docx", "résumé 日本.docx"),
        ("", "unnamed"),
        ("../", "unnamed"),
        ("...", "unnamed"),
    ],
)
def test_sanitize_filename(raw, expected):
    assert sanitize_filename(raw) == expected


def test_long_filename_is_truncated_but_keeps_extension():
    name = sanitize_filename("a" * 400 + ".pdf")
    assert len(name) == 255
    assert name.endswith(".pdf")


def test_copy_reports_size_and_hash():
    data = b"abc" * 50_000
    target = io.BytesIO()
    expected = (len(data), hashlib.sha256(data).hexdigest())
    assert copy_with_limit(io.BytesIO(data), target, len(data)) == expected
    assert target.getvalue() == data


def test_copy_stops_reading_once_over_limit():
    source = io.BytesIO(b"x" * 1_000_000)
    with pytest.raises(PayloadTooLargeError):
        copy_with_limit(source, io.BytesIO(), 10)
    assert source.tell() < 1_000_000


def test_empty_file_rejected():
    with pytest.raises(ValidationFailedError):
        copy_with_limit(io.BytesIO(b""), io.BytesIO(), 10)


@pytest.mark.parametrize(
    ("name", "data", "mime"),
    [
        ("a.txt", "héllo".encode(), MIME_TEXT),
        ("a.TXT", b"\xef\xbb\xbfwith bom", MIME_TEXT),
        # A multi-byte character straddling the 64 KiB read boundary must not be rejected.
        ("a.txt", b"x" * (64 * 1024 - 1) + "é".encode(), MIME_TEXT),
        ("a.pdf", make_pdf(["hi"]), MIME_PDF),
        ("a.docx", make_docx(["hi"]), MIME_DOCX),
    ],
)
def test_detects_supported_types_and_rewinds(name, data, mime):
    content = io.BytesIO(data)
    assert detect_mime_type(name, content) == mime
    assert content.tell() == 0


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("a.exe", b"MZ"),
        ("noextension", b"text"),
        ("a.pdf", b"plain text"),
        ("a.txt", make_pdf(["hi"])),
        ("a.txt", b"bin\x00ary"),
        ("a.txt", b"\xff\xfe latin"),
        ("a.txt", b"truncated \xc3"),
        ("a.docx", b"PK\x03\x04 broken zip"),
        ("a.docx", make_pdf(["hi"])),
    ],
)
def test_rejects_unsupported_or_mismatched_content(name, data):
    with pytest.raises(UnsupportedMediaTypeError):
        detect_mime_type(name, io.BytesIO(data))


def test_zip_that_is_not_docx_rejected():
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("xl/workbook.xml", "<x/>")
    with pytest.raises(UnsupportedMediaTypeError):
        detect_mime_type("a.docx", buffer)
