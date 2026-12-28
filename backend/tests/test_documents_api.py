import uuid

import pytest
from sqlalchemy.exc import OperationalError

from app.api.deps import get_storage
from app.db.session import get_sessionmaker
from app.repositories.documents import DocumentRepository
from tests.factories import make_docx, make_pdf

URL = "/api/v1/documents"
TEXT = " ".join(f"Sentence number {i} is here." for i in range(60)).encode()


@pytest.fixture
def make_api(make_client, sqlite_sessions, storage):
    def _make(**env):
        client = make_client(**env)
        client.app.dependency_overrides |= {
            get_sessionmaker: lambda: sqlite_sessions,
            get_storage: lambda: storage,
        }
        return client

    return _make


@pytest.fixture
def api(make_api):
    return make_api(max_upload_bytes="50000", chunk_size="300", chunk_overlap="50")


def upload(api, content=TEXT, name="notes.txt", content_type="text/plain", **kwargs):
    return api.post(URL, files={"file": (name, content, content_type)}, **kwargs)


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    error = response.json()["error"]
    assert set(error) == {"code", "message", "correlation_id", "details"}
    assert error["code"] == code
    assert error["correlation_id"] == response.headers["x-correlation-id"]
    return error


def test_upload_then_read_everything_back(api):
    r = upload(api, data={"display_name": "My notes"})
    assert r.status_code == 201
    doc = r.json()["document"]
    assert r.json()["duplicate"] is False
    assert (doc["status"], doc["display_name"], doc["error"]) == ("completed", "My notes", None)
    assert doc["chunk_count"] > 2
    assert "storage" not in r.text

    location = r.headers["location"]
    assert location == f"{URL}/{doc['id']}"
    assert api.get(location).json() == doc
    status = api.get(f"{location}/status").json()
    assert (status["status"], status["chunk_count"]) == ("completed", doc["chunk_count"])

    page = api.get(f"{location}/chunks", params={"limit": 2, "offset": 1}).json()
    assert page["total"] == doc["chunk_count"]
    assert [c["chunk_index"] for c in page["items"]] == [1, 2]
    assert all(c["text"].encode() in TEXT for c in page["items"])


@pytest.mark.parametrize(
    ("name", "data"), [("a.pdf", make_pdf(["Hi"])), ("a.docx", make_docx(["Hi"]))]
)
def test_type_comes_from_content_not_the_declared_header(api, name, data):
    r = upload(api, data, name, "text/html")
    assert r.status_code == 201
    assert r.json()["document"]["mime_type"].startswith("application/")


def test_duplicate_upload_returns_200_and_same_document(api):
    first, second = upload(api), upload(api, name="copy.txt")
    assert (second.status_code, second.json()["duplicate"]) == (200, True)
    assert second.json()["document"] == first.json()["document"]


@pytest.mark.parametrize(
    ("name", "data"), [("run.exe", b"MZ"), ("fake.pdf", b"just text"), ("x.txt", b"\x00\x01")]
)
def test_unsupported_files(api, name, data):
    assert_error(upload(api, data, name, "application/pdf"), 415, "unsupported_media_type")
    assert api.get(URL).json()["total"] == 0


@pytest.mark.parametrize("size", [50_001, 500_000])  # just over the file limit; over the body limit
def test_oversized_upload(api, size):
    assert_error(upload(api, b"x" * size), 413, "payload_too_large")


def test_oversized_chunked_body_without_content_length(api):
    def body():
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\n'
        for _ in range(50):
            yield b"x" * 10_000

    headers = {"Content-Type": "multipart/form-data; boundary=b"}
    r = api.post(URL, content=body(), headers=headers)
    assert "content-length" not in r.request.headers
    assert_error(r, 413, "payload_too_large")


def test_empty_file(api):
    assert_error(upload(api, b""), 422, "validation_error")


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"files": {"other": ("a.txt", b"x")}},
        {"data": {"file": "not a file"}},
        {"json": {"file": "x"}},
    ],
)
def test_missing_file_field(api, kwargs):
    assert_error(api.post(URL, **kwargs), 422, "validation_error")


def test_broken_multipart_body(api):
    headers = {"Content-Type": "multipart/form-data"}  # no boundary
    assert_error(api.post(URL, content=b"garbage", headers=headers), 400, "http_400")


def test_unprocessable_document_is_reported_and_inspectable(api):
    error = assert_error(
        upload(api, b"%PDF-1.4 broken", "a.pdf"), 422, "document_processing_failed"
    )
    assert error["details"]["reason"] == "malformed_document"
    doc_url = f"{URL}/{error['details']['document_id']}"
    status = api.get(f"{doc_url}/status").json()
    assert status["status"] == "failed"
    assert status["error"] == {
        "code": "malformed_document",
        "message": "The PDF could not be parsed",
    }
    assert api.get(f"{doc_url}/chunks").json()["items"] == []


def test_listing_paginates_newest_first_and_filters(api):
    ids = [upload(api, f"text {i}".encode()).json()["document"]["id"] for i in range(3)]
    upload(api, b"%PDF-1.4 broken", "a.pdf")
    page = api.get(URL, params={"status": "completed", "limit": 2}).json()
    assert (page["total"], page["limit"], page["offset"]) == (3, 2, 0)
    assert [d["id"] for d in page["items"]] == ids[:0:-1]
    rest = api.get(URL, params={"status": "completed", "limit": 2, "offset": 2}).json()
    assert [d["id"] for d in rest["items"]] == ids[:1]
    assert api.get(URL).json()["total"] == 4


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}, {"status": "x"}])
def test_invalid_listing_parameters(api, params):
    assert_error(api.get(URL, params=params), 422, "validation_error")


@pytest.mark.parametrize(
    ("method", "suffix"), [("GET", ""), ("GET", "/status"), ("GET", "/chunks"), ("DELETE", "")]
)
def test_missing_document(api, method, suffix):
    missing = api.request(method, f"{URL}/{uuid.uuid4()}{suffix}")
    assert_error(missing, 404, "document_not_found")
    assert_error(api.request(method, f"{URL}/not-a-uuid{suffix}"), 422, "validation_error")


def test_delete_then_reupload(api, stored_files):
    doc = upload(api).json()["document"]
    r = api.delete(f"{URL}/{doc['id']}")
    assert (r.status_code, r.content) == (204, b"")
    assert stored_files() == []
    assert_error(api.get(f"{URL}/{doc['id']}"), 404, "document_not_found")
    again = upload(api)
    assert again.status_code == 201
    assert again.json()["document"]["id"] != doc["id"]


def test_authentication(make_api, stored_files):
    api = make_api(api_key="s3cret")
    assert_error(upload(api), 401, "unauthorized")
    assert_error(api.get(URL), 401, "unauthorized")
    assert_error(api.delete(f"{URL}/{uuid.uuid4()}"), 401, "unauthorized")
    assert stored_files() == []
    assert upload(api, headers={"X-API-Key": "s3cret"}).status_code == 201


def test_correlation_id_reaches_error_body(api):
    r = api.get(f"{URL}/{uuid.uuid4()}", headers={"X-Correlation-ID": "trace-me"})
    assert assert_error(r, 404, "document_not_found")["correlation_id"] == "trace-me"


def test_database_outage_is_503_without_internals(api, monkeypatch):
    def down(*_, **__):
        raise OperationalError("SELECT secret_sql", {}, Exception("host 10.0.0.5 refused"))

    monkeypatch.setattr(DocumentRepository, "list", down)
    r = api.get(URL)
    assert_error(r, 503, "database_unavailable")
    assert "10.0.0.5" not in r.text
    assert "secret_sql" not in r.text


def test_unexpected_processing_error_is_500_without_internals(api, monkeypatch):
    def bug(*_):
        raise RuntimeError("C:/internal/path")

    monkeypatch.setattr("app.ingestion.service.extract_text", bug)
    r = upload(api)
    assert_error(r, 500, "internal_error")
    assert "internal/path" not in r.text
    assert api.get(URL).json()["items"][0]["status"] == "failed"
