"""Service logic on in-memory SQLite. PostgreSQL behaviour is covered in tests/integration."""

import io
import logging
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.errors import ConflictError, PayloadTooLargeError, UnsupportedMediaTypeError
from app.ingestion.chunking import ChunkingConfig
from app.ingestion.service import (
    DocumentNotFoundError,
    DocumentProcessingError,
    IngestionConfig,
    IngestionService,
    StorageUnavailableError,
)
from app.models import Document, DocumentChunk
from app.repositories.documents import DocumentRepository
from app.storage import StorageError
from tests.factories import make_docx, make_pdf

TEXT = "\n\n".join(f"Paragraph number {i} talks about something." for i in range(20))


@pytest.fixture
def service(sqlite_sessions, storage):
    config = IngestionConfig(max_upload_bytes=100_000, chunking=ChunkingConfig(200, 40))
    return IngestionService(sqlite_sessions, storage, config)


def ingest(service, data=TEXT, name="notes.txt", **kwargs):
    data = data.encode() if isinstance(data, str) else data
    return service.ingest(io.BytesIO(data), name, **kwargs)


def count(sessions, model):
    with sessions() as s:
        return s.scalar(select(func.count()).select_from(model))


def only_document(sessions):
    with sessions() as s:
        return s.scalars(select(Document)).one()


def db_down(*_, **__):
    raise OperationalError("stmt", {}, Exception("connection lost"))


def test_success_persists_ordered_chunks_and_metadata(service, sqlite_sessions, stored_files):
    result = ingest(service, name="../x/notes.txt", display_name="My notes")
    doc = result.document
    assert not result.duplicate
    assert (doc.status, doc.original_filename, doc.display_name) == (
        "completed",
        "notes.txt",
        "My notes",
    )
    assert doc.meta["char_count"] == len(TEXT)
    assert doc.meta["chunking"] == {"chunk_size": 200, "chunk_overlap": 40}
    with sqlite_sessions() as s:
        chunks = DocumentRepository(s).list_chunks(doc.id, limit=100, offset=0)
    assert [c.chunk_index for c in chunks] == list(range(doc.chunk_count))
    assert len(chunks) > 1
    for c in chunks:
        assert c.text == TEXT[c.meta["char_start"] : c.meta["char_end"]]
    (stored,) = stored_files()
    assert stored.read_bytes() == TEXT.encode()  # original kept unchanged
    assert "notes" not in str(stored)


@pytest.mark.parametrize(
    ("name", "data"), [("a.pdf", make_pdf(["Hello PDF"])), ("a.docx", make_docx(["Hello DOCX"]))]
)
def test_other_formats(service, sqlite_sessions, name, data):
    doc = ingest(service, data, name).document
    with sqlite_sessions() as s:
        (chunk,) = DocumentRepository(s).list_chunks(doc.id, limit=10, offset=0)
    assert chunk.text.startswith("Hello")


def test_duplicate_content_returns_existing(service, sqlite_sessions, stored_files):
    first = ingest(service).document
    again = ingest(service, name="other.txt")
    assert again.duplicate
    assert again.document.id == first.id
    assert count(sqlite_sessions, Document) == 1
    assert len(stored_files()) == 1


def test_losing_a_concurrent_upload_race_returns_winner(
    service, sqlite_sessions, stored_files, monkeypatch
):
    winner = ingest(service).document
    real, calls = service._find_by_hash, []

    def not_yet_visible(sha256):
        calls.append(sha256)
        return None if len(calls) == 1 else real(sha256)

    monkeypatch.setattr(service, "_find_by_hash", not_yet_visible)
    result = ingest(service)
    assert (result.document.id, result.duplicate) == (winner.id, True)
    assert len(stored_files()) == 1  # the loser's file was removed


@pytest.mark.parametrize(
    ("name", "data", "error"),
    [
        ("a.exe", b"x", UnsupportedMediaTypeError),
        ("a.txt", b"x" * 100_001, PayloadTooLargeError),
    ],
)
def test_rejected_uploads_leave_nothing(service, sqlite_sessions, stored_files, name, data, error):
    with pytest.raises(error):
        ingest(service, data, name)
    assert count(sqlite_sessions, Document) == 0
    assert stored_files() == []


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("a.pdf", b"%PDF-1.4 broken", "malformed_document"),
        ("scan.pdf", make_pdf([""]), "empty_document"),
        ("a.txt", b" \n\t ", "empty_document"),
    ],
)
def test_unprocessable_content_is_recorded(service, sqlite_sessions, name, data, code):
    with pytest.raises(DocumentProcessingError) as err:
        ingest(service, data, name)
    doc = only_document(sqlite_sessions)
    assert (doc.status, doc.error_code) == ("failed", code)
    assert err.value.details == {"document_id": str(doc.id), "reason": code}
    assert count(sqlite_sessions, DocumentChunk) == 0


def test_storage_write_failure_creates_no_document(service, sqlite_sessions, storage, monkeypatch):
    def full(*_):
        raise StorageError("disk full")

    monkeypatch.setattr(storage, "save", full)
    with pytest.raises(StorageUnavailableError):
        ingest(service)
    assert count(sqlite_sessions, Document) == 0


def test_corrupted_write_is_detected(service, sqlite_sessions, storage, stored_files, monkeypatch):
    real = storage.save
    monkeypatch.setattr(storage, "save", lambda key, _: real(key, io.BytesIO(b"wrong")))
    with pytest.raises(StorageUnavailableError):
        ingest(service)
    assert count(sqlite_sessions, Document) == 0
    assert stored_files() == []


def test_insert_failure_removes_file(service, stored_files, monkeypatch):
    monkeypatch.setattr(DocumentRepository, "add", db_down)
    with pytest.raises(OperationalError):
        ingest(service)
    assert stored_files() == []


def test_cleanup_failure_does_not_hide_original_error(service, storage, monkeypatch, caplog):
    def locked(_):
        raise StorageError("file locked")

    monkeypatch.setattr(DocumentRepository, "add", db_down)
    monkeypatch.setattr(storage, "delete", locked)
    with caplog.at_level(logging.ERROR), pytest.raises(OperationalError):
        ingest(service)
    assert "orphaned_file" in caplog.messages


def test_chunk_persistence_failure_rolls_back_and_marks_failed(
    service, sqlite_sessions, monkeypatch
):
    real = DocumentRepository.complete

    def duplicate_index(self, document_id, chunks, meta):
        chunks[-1].chunk_index = 0
        return real(self, document_id, chunks, meta)

    monkeypatch.setattr(DocumentRepository, "complete", duplicate_index)
    with pytest.raises(IntegrityError):
        ingest(service)
    doc = only_document(sqlite_sessions)
    assert (doc.status, doc.error_code, doc.chunk_count) == ("failed", "internal_error", 0)
    assert count(sqlite_sessions, DocumentChunk) == 0


def test_failure_to_record_failure_keeps_original_error(service, monkeypatch, caplog):
    monkeypatch.setattr(DocumentRepository, "fail", db_down)
    with pytest.raises(DocumentProcessingError):
        ingest(service, b"%PDF-1.4 broken", "a.pdf")
    assert "processing_failure_not_recorded" in caplog.messages


def test_reupload_retries_failed_document_and_restores_file(
    service, sqlite_sessions, stored_files, monkeypatch
):
    with monkeypatch.context() as m:
        m.setattr(DocumentRepository, "complete", db_down)
        with pytest.raises(OperationalError):
            ingest(service)
    failed = only_document(sqlite_sessions)
    assert failed.status == "failed"
    stored_files()[0].unlink()

    result = ingest(service)
    assert (result.document.id, result.document.status) == (failed.id, "completed")
    assert result.document.error_code is None
    assert len(stored_files()) == 1


def test_missing_stored_file_is_reported(service, sqlite_sessions, storage, monkeypatch):
    def lose_file(self, document):
        self._session.add(document)
        self._session.flush()
        storage.delete(document.storage_key)

    monkeypatch.setattr(DocumentRepository, "add", lose_file)
    with pytest.raises(StorageUnavailableError):
        ingest(service)
    assert only_document(sqlite_sessions).error_code == "storage_error"


def test_status_transitions(service, sqlite_sessions, monkeypatch):
    seen = []
    real = service._extract_and_chunk

    def spy(document, log):
        seen.append(only_document(sqlite_sessions).status)
        return real(document, log)

    monkeypatch.setattr(service, "_extract_and_chunk", spy)
    doc = ingest(service).document
    assert seen == ["processing"]
    assert doc.status == "completed"
    # A completed document cannot be claimed, failed or completed again.
    with sqlite_sessions() as s:
        repo = DocumentRepository(s)
        assert not repo.claim_for_processing(doc.id)
        assert not repo.fail(doc.id, "x", "x")
        assert not repo.complete(doc.id, [], {})
    assert service.process(doc.id).status == "completed"
    assert len(seen) == 1


def test_document_deleted_during_processing(service, sqlite_sessions, monkeypatch):
    real = service._extract_and_chunk

    def delete_midway(document, log):
        result = real(document, log)
        service.delete(document.id)
        return result

    monkeypatch.setattr(service, "_extract_and_chunk", delete_midway)
    with pytest.raises(ConflictError):
        ingest(service)
    assert count(sqlite_sessions, Document) == count(sqlite_sessions, DocumentChunk) == 0


def test_delete_removes_row_chunks_and_file(service, sqlite_sessions, stored_files):
    doc = ingest(service).document
    service.delete(doc.id)
    assert count(sqlite_sessions, Document) == count(sqlite_sessions, DocumentChunk) == 0
    assert stored_files() == []
    with pytest.raises(DocumentNotFoundError):
        service.delete(doc.id)


def test_delete_unknown_document(service):
    with pytest.raises(DocumentNotFoundError):
        service.delete(uuid.uuid4())


def test_logs_events_without_contents(service, caplog):
    with caplog.at_level(logging.INFO):
        ingest(service, "TOPSECRET contents", "private-name.txt")
    assert caplog.messages == [
        "upload_started",
        "upload_completed",
        "extraction_started",
        "extraction_completed",
        "chunking_started",
        "chunking_completed",
        "processing_completed",
    ]
    logged = " ".join(str(r.__dict__) for r in caplog.records)
    assert "TOPSECRET" not in logged
    assert "private-name" not in logged
