"""Coordinates ingestion: validate, store, extract, normalize, chunk, persist.

Transactions are short and never span file or parsing work:
  1. insert the document (pending)      2. claim it (processing)
  3. chunks + completed, atomically     or  3. failed + reason

`process` needs only a document ID, so a background worker can call it in a later phase.
"""

import logging
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, BinaryIO, cast

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.errors import AppError, ConflictError, NotFoundError
from app.ingestion.chunking import Chunk, ChunkingConfig, chunk_text
from app.ingestion.extraction import ExtractionLimits, ProcessingError, extract_text
from app.ingestion.normalization import normalize_text
from app.ingestion.validation import copy_with_limit, detect_mime_type, sanitize_filename
from app.models import Document, DocumentChunk, DocumentStatus
from app.repositories.documents import DocumentRepository
from app.storage import Storage, StorageError, StoredObjectNotFoundError

logger = logging.getLogger(__name__)

_SPOOL_IN_MEMORY = 1024 * 1024
_RETRYABLE = (DocumentStatus.PENDING, DocumentStatus.FAILED)


class DocumentNotFoundError(NotFoundError):
    code = "document_not_found"


class DocumentProcessingError(AppError):
    """The file was accepted, but its content could not be processed."""

    status_code = 422
    code = "document_processing_failed"


class StorageUnavailableError(AppError):
    status_code = 503
    code = "storage_unavailable"


@dataclass(frozen=True)
class IngestionConfig:
    max_upload_bytes: int = 10 * 1024 * 1024
    limits: ExtractionLimits = field(default_factory=ExtractionLimits)
    chunking: ChunkingConfig = field(default_factory=ChunkingConfig)


@dataclass(frozen=True)
class IngestionResult:
    document: Document
    duplicate: bool


class IngestionService:
    def __init__(
        self, sessions: Callable[[], Session], storage: Storage, config: IngestionConfig
    ) -> None:
        self._sessions = sessions
        self._storage = storage
        self._config = config

    def ingest(
        self, source: BinaryIO, filename: str, display_name: str | None = None
    ) -> IngestionResult:
        """Ingest a file. Identical content returns the existing document instead of a copy.

        Re-uploading content whose earlier processing failed retries that document.
        """
        logger.info("upload_started")
        name = sanitize_filename(filename)
        with tempfile.SpooledTemporaryFile(max_size=_SPOOL_IN_MEMORY) as spool:
            content = cast(BinaryIO, spool)
            size, sha256 = copy_with_limit(source, content, self._config.max_upload_bytes)
            mime_type = detect_mime_type(name, content)

            document = self._find_by_hash(sha256)
            duplicate = document is not None
            if document is None:
                document, duplicate = self._store_new(
                    content,
                    Document(
                        id=uuid.uuid4(),
                        original_filename=name,
                        display_name=sanitize_filename(display_name) if display_name else name,
                        mime_type=mime_type,
                        size_bytes=size,
                        content_hash=sha256,
                    ),
                )
            logger.info(
                "upload_completed",
                extra={
                    "document_id": document.id,
                    "size_bytes": size,
                    "mime_type": mime_type,
                    "duplicate": duplicate,
                },
            )
            if document.status not in _RETRYABLE:
                return IngestionResult(document, duplicate)
            if duplicate:
                self._restore_if_missing(document, content)
        return IngestionResult(self.process(document.id), duplicate)

    def process(self, document_id: uuid.UUID) -> Document:
        """Extract and chunk a stored document, recording the outcome on it."""
        started = time.perf_counter()
        with self._sessions() as session:
            claimed = DocumentRepository(session).claim_for_processing(document_id)
            session.commit()
        document = self.get(document_id)
        if not claimed:  # finished, or another request is already processing it
            return document

        log: dict[str, Any] = {"document_id": document_id}
        try:
            chunks, meta = self._extract_and_chunk(document, log)
            self._complete(document_id, chunks, meta)
        except ProcessingError as exc:
            self._mark_failed(document_id, exc.code, exc.message, exc.__cause__)
            raise DocumentProcessingError(
                exc.message, details={"document_id": str(document_id), "reason": exc.code}
            ) from exc
        except StorageError as exc:
            self._mark_failed(document_id, "storage_error", "The stored file is unreadable", exc)
            raise StorageUnavailableError("Document storage is unavailable") from exc
        except Exception as exc:
            self._mark_failed(document_id, "internal_error", "An unexpected error occurred", exc)
            raise
        logger.info(
            "processing_completed",
            extra=log
            | {
                "chunk_count": len(chunks),
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return self.get(document_id)

    def get(self, document_id: uuid.UUID) -> Document:
        with self._sessions() as session:
            document = DocumentRepository(session).get(document_id)
        if document is None:
            raise DocumentNotFoundError("Document not found")
        return document

    def delete(self, document_id: uuid.UUID) -> None:
        """Delete the row (chunks cascade), then the file.

        In this order a failure can only leave an unreferenced file, which is logged for cleanup,
        and never a document that points at nothing.
        """
        with self._sessions() as session:
            repository = DocumentRepository(session)
            document = repository.get(document_id)
            if document is None:
                raise DocumentNotFoundError("Document not found")
            repository.delete(document)
            session.commit()
        self._discard_file(document.storage_key)
        logger.info("document_deleted", extra={"document_id": document_id})

    def _find_by_hash(self, sha256: str) -> Document | None:
        with self._sessions() as session:
            return DocumentRepository(session).get_by_hash(sha256)

    def _store_new(self, content: BinaryIO, document: Document) -> tuple[Document, bool]:
        """Save file then row; the file is removed if the row cannot be created."""
        document.storage_key = f"documents/{document.id.hex[:2]}/{document.id.hex}"
        self._save_file(document, content)
        try:
            with self._sessions() as session:
                DocumentRepository(session).add(document)
                session.commit()
        except IntegrityError:
            self._discard_file(document.storage_key)
            # A concurrent upload of the same content may have won the unique constraint.
            winner = self._find_by_hash(document.content_hash)
            if winner is None:
                raise
            return winner, True
        except Exception:
            self._discard_file(document.storage_key)
            raise
        return document, False

    def _save_file(self, document: Document, content: BinaryIO) -> None:
        content.seek(0)
        try:
            stored = self._storage.save(document.storage_key, content)
        except StorageError as exc:
            logger.error("storage_save_failed", extra={"cause": repr(exc.__cause__ or exc)})
            raise StorageUnavailableError("The file could not be stored") from exc
        if stored.sha256 != document.content_hash:
            logger.error("storage_integrity_mismatch", extra={"document_id": document.id})
            self._discard_file(document.storage_key)
            raise StorageUnavailableError("The file could not be stored correctly")

    def _restore_if_missing(self, document: Document, content: BinaryIO) -> None:
        try:
            self._storage.open(document.storage_key).close()
        except StoredObjectNotFoundError:
            self._save_file(document, content)
        except StorageError as exc:
            raise StorageUnavailableError("Document storage is unavailable") from exc

    def _extract_and_chunk(
        self, document: Document, log: dict[str, Any]
    ) -> tuple[list[Chunk], dict[str, Any]]:
        logger.info("extraction_started", extra=log)
        with self._storage.open(document.storage_key) as source:
            extracted = extract_text(document.mime_type, source, self._config.limits)
        text = normalize_text(extracted.text)
        logger.info("extraction_completed", extra=log | {"char_count": len(text)})
        if not text:
            raise ProcessingError("empty_document", "The document contains no extractable text")

        logger.info("chunking_started", extra=log)
        config = self._config.chunking
        chunks = chunk_text(text, config)
        logger.info("chunking_completed", extra=log | {"chunk_count": len(chunks)})
        meta = extracted.metadata | {
            "char_count": len(text),
            # Recorded so results stay explainable after the defaults change.
            "chunking": {"chunk_size": config.chunk_size, "chunk_overlap": config.chunk_overlap},
        }
        return chunks, meta

    def _complete(self, document_id: uuid.UUID, chunks: list[Chunk], meta: dict[str, Any]) -> None:
        rows = [
            DocumentChunk(
                document_id=document_id,
                chunk_index=chunk.index,
                text=chunk.text,
                char_count=len(chunk.text),
                token_estimate=chunk.token_estimate,
                meta={
                    "char_start": chunk.char_start,
                    "char_end": chunk.char_end,
                    "boundary": chunk.boundary,
                },
            )
            for chunk in chunks
        ]
        with self._sessions() as session:
            if not DocumentRepository(session).complete(document_id, rows, meta):
                raise ConflictError("The document was deleted or changed while being processed")
            session.commit()

    def _mark_failed(
        self, document_id: uuid.UUID, code: str, message: str, cause: BaseException | None
    ) -> None:
        # Only the cause's type is logged: parser messages can quote document contents.
        logger.warning(
            "processing_failed",
            extra={
                "document_id": document_id,
                "error_code": code,
                "cause": type(cause).__name__ if cause else None,
            },
        )
        try:
            with self._sessions() as session:
                DocumentRepository(session).fail(document_id, code, message)
                session.commit()
        except SQLAlchemyError:
            # Must not replace the original failure, which the caller is about to raise.
            logger.exception("processing_failure_not_recorded", extra={"document_id": document_id})

    def _discard_file(self, key: str) -> None:
        try:
            self._storage.delete(key)
        except StorageError:
            logger.exception("orphaned_file", extra={"storage_key": key})
