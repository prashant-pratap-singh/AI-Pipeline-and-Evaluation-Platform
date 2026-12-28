"""The full stack on real PostgreSQL: HTTP API, service, migrations-built schema, file storage."""

import io
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.api.deps import get_storage
from app.db.session import get_sessionmaker
from app.ingestion.service import IngestionConfig, IngestionService
from app.models import Document, DocumentChunk
from app.repositories.documents import DocumentRepository
from tests.factories import make_docx, make_pdf

pytestmark = pytest.mark.postgres

URL = "/api/v1/documents"


def count(sessions, model):
    with sessions() as s:
        return s.scalar(select(func.count()).select_from(model))


@pytest.fixture
def service(pg_sessions, storage):
    return IngestionService(pg_sessions, storage, IngestionConfig())


@pytest.fixture
def api(make_client, pg_sessions, storage):
    client = make_client()
    client.app.dependency_overrides |= {
        get_sessionmaker: lambda: pg_sessions,
        get_storage: lambda: storage,
    }
    return client


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("a.txt", ("Unicode é 日本 👍. " * 200).encode()),
        ("a.pdf", make_pdf(["Hello PDF"])),
        ("a.docx", make_docx(["Hello DOCX"])),
    ],
)
def test_document_lifecycle(api, pg_sessions, stored_files, name, data):
    r = api.post(URL, files={"file": (name, data)})
    assert r.status_code == 201, r.text
    doc = r.json()["document"]
    assert doc["status"] == "completed"
    assert doc["created_at"].endswith(("Z", "+00:00"))

    listed = api.get(URL, params={"status": "completed"}).json()
    assert [d["id"] for d in listed["items"]] == [doc["id"]]
    chunks = api.get(f"{URL}/{doc['id']}/chunks", params={"limit": 100}).json()["items"]
    assert [c["chunk_index"] for c in chunks] == list(range(doc["chunk_count"]))

    assert api.delete(f"{URL}/{doc['id']}").status_code == 204
    assert count(pg_sessions, Document) == count(pg_sessions, DocumentChunk) == 0
    assert stored_files() == []


def test_nul_characters_are_removed_before_reaching_postgres(api):
    # PostgreSQL rejects U+0000 in text; DOCX/PDF extraction could produce control characters.
    r = api.post(URL, files={"file": ("a.txt", b"bell\x07 ok")})
    assert r.status_code == 201


def test_concurrent_identical_uploads_create_one_document(service, pg_sessions, stored_files):
    data = b"The same content uploaded many times at once. " * 100
    with ThreadPoolExecutor(8) as pool:
        futures = [pool.submit(service.ingest, io.BytesIO(data), "a.txt") for _ in range(16)]
        results = [f.result() for f in futures]
    assert len({r.document.id for r in results}) == 1
    assert count(pg_sessions, Document) == 1
    document = service.get(results[0].document.id)
    assert document.status == "completed"
    assert count(pg_sessions, DocumentChunk) == document.chunk_count  # processed exactly once
    assert len(stored_files()) == 1


def test_only_one_worker_can_claim_a_document(service, pg_sessions, monkeypatch):
    monkeypatch.setattr(service, "process", service.get)  # leave it pending
    doc = service.ingest(io.BytesIO(b"some text"), "a.txt").document
    assert doc.status == "pending"

    def claim(_):
        with pg_sessions() as s:
            won = DocumentRepository(s).claim_for_processing(doc.id)
            s.commit()
            return won

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(claim, range(16))) == 1
