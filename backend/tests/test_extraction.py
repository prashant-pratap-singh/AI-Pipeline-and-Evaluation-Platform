import io

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.errors import DependencyError

from app.ingestion.extraction import ExtractionLimits, ProcessingError, extract_text
from app.ingestion.validation import MIME_DOCX, MIME_PDF, MIME_TEXT
from tests.factories import W, make_docx, make_pdf


def run(mime, data, **limits):
    return extract_text(mime, io.BytesIO(data), ExtractionLimits(**limits))


def code_of(mime, data, **limits):
    with pytest.raises(ProcessingError) as err:
        run(mime, data, **limits)
    return err.value.code


def encrypt(data, password):
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    writer.encrypt(password, owner_password="owner", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_plain_text():
    assert run(MIME_TEXT, b"\xef\xbb\xbfcaf\xc3\xa9").text == "café"
    assert code_of(MIME_TEXT, b"\xff") == "invalid_encoding"
    assert code_of(MIME_TEXT, b"12345", max_chars=4) == "document_too_large"


def test_pdf_pages_in_order_and_textless_pages_reported():
    result = run(MIME_PDF, make_pdf(["First page", "", "Third page"]))
    assert result.text.index("First page") < result.text.index("Third page")
    assert result.metadata == {"page_count": 3, "pages_without_text": 1}


def test_pdf_limits():
    data = make_pdf(["one", "two"])
    assert code_of(MIME_PDF, data, max_pdf_pages=1) == "document_too_large"
    assert code_of(MIME_PDF, data, max_chars=4) == "document_too_large"


def test_pdf_encryption():
    data = make_pdf(["Secret text"])
    assert code_of(MIME_PDF, encrypt(data, "pw")) == "encrypted_document"
    assert "Secret text" in run(MIME_PDF, encrypt(data, "")).text  # owner password only


def test_pdf_with_unsupported_encryption_is_not_called_malformed(monkeypatch):
    def needs_crypto(*_, **__):
        raise DependencyError("cryptography is required")

    monkeypatch.setattr("app.ingestion.extraction.pdf.PdfReader", needs_crypto)
    assert code_of(MIME_PDF, make_pdf(["x"])) == "encrypted_document"


@pytest.mark.parametrize("data", [b"%PDF-1.4 garbage", make_pdf(["hello"])[:60]])
def test_malformed_pdf(data):
    assert code_of(MIME_PDF, data) == "malformed_document"


def test_docx_paragraphs_tabs_breaks_and_tables():
    body = (
        '<w:p><w:pPr><w:tabs><w:tab w:val="left"/></w:tabs></w:pPr>'
        "<w:r><w:t>A</w:t><w:tab/><w:t>B</w:t><w:br/><w:t>C</w:t></w:r></w:p>"
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>cell &amp; more</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        "<w:p><w:r><w:delText>deleted</w:delText><w:instrText>PAGE</w:instrText></w:r></w:p>"
    )
    assert run(MIME_DOCX, make_docx(body=body)).text.strip() == "A\tB\nC\n\ncell & more"


def test_docx_alternate_content_not_duplicated():
    body = (
        "<w:p><w:r><mc:AlternateContent>"
        "<mc:Choice><w:p><w:r><w:t>Box</w:t></w:r></w:p></mc:Choice>"
        "<mc:Fallback><w:p><w:r><w:t>Box</w:t></w:r></w:p></mc:Fallback>"
        "</mc:AlternateContent></w:r></w:p>"
    )
    assert run(MIME_DOCX, make_docx(body=body)).text.count("Box") == 1


def test_docx_footnotes_included_and_headers_reported():
    note = f'<w:x xmlns:w="{W}"><w:p><w:r><w:t>A note</w:t></w:r></w:p></w:x>'
    data = make_docx(["Main"], extra={"word/footnotes.xml": note, "word/header1.xml": note})
    result = run(MIME_DOCX, data)
    assert result.text.split() == ["Main", "A", "note"]
    assert result.metadata == {"parts_not_extracted": ["word/header1.xml"]}


def test_docx_entity_expansion_refused():
    prolog = '<!DOCTYPE d [<!ENTITY a "boom">]>'
    data = make_docx(body="<w:p><w:r><w:t>&a;</w:t></w:r></w:p>", prolog=prolog)
    assert code_of(MIME_DOCX, data) == "malformed_document"


def test_docx_zip_bomb_stopped():
    data = make_docx(body="<w:p>" + " " * 5_000_000 + "</w:p>")
    assert len(data) < 20_000
    assert code_of(MIME_DOCX, data, max_docx_xml_bytes=1_000_000) == "document_too_large"


def test_docx_text_limit():
    assert code_of(MIME_DOCX, make_docx(["hello"]), max_chars=3) == "document_too_large"


def test_malformed_docx():
    assert code_of(MIME_DOCX, b"not a zip") == "malformed_document"
    assert code_of(MIME_DOCX, make_docx(body="<w:p>")) == "malformed_document"


def test_corrupt_compressed_data():
    data = bytearray(make_docx(["hello world " * 200]))
    start = data.index(b"word/document.xml") + len(b"word/document.xml")
    data[start : start + 40] = b"\xff" * 40
    assert code_of(MIME_DOCX, bytes(data)) == "malformed_document"


def test_unknown_type():
    assert code_of("image/png", b"") == "unsupported_type"
