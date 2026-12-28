"""Database access for documents. Callers own the transaction (commit/rollback)."""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk, DocumentStatus


class DocumentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, document: Document) -> None:
        self._session.add(document)

    def get(self, document_id: uuid.UUID) -> Document | None:
        return self._session.get(Document, document_id)

    def get_by_hash(self, content_hash: str) -> Document | None:
        return self._session.scalar(select(Document).where(Document.content_hash == content_hash))

    def list(
        self, *, limit: int, offset: int, status: DocumentStatus | None = None
    ) -> tuple[Sequence[Document], int]:
        query = select(Document)
        if status is not None:
            query = query.where(Document.status == status)
        total = self._session.scalar(select(func.count()).select_from(query.subquery())) or 0
        page = query.order_by(Document.created_at.desc(), Document.id.desc())
        return self._session.scalars(page.limit(limit).offset(offset)).all(), total

    def list_chunks(
        self, document_id: uuid.UUID, *, limit: int, offset: int
    ) -> Sequence[DocumentChunk]:
        return self._session.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index)
            .limit(limit)
            .offset(offset)
        ).all()

    def delete(self, document: Document) -> None:
        self._session.delete(document)

    # Status changes are conditional UPDATEs, so concurrent workers cannot both win a transition.

    def claim_for_processing(self, document_id: uuid.UUID) -> bool:
        return self._transition(
            document_id,
            (DocumentStatus.PENDING, DocumentStatus.FAILED),
            status=DocumentStatus.PROCESSING,
            error_code=None,
            error_message=None,
        )

    def complete(
        self, document_id: uuid.UUID, chunks: Sequence[DocumentChunk], meta: dict[str, Any]
    ) -> bool:
        """Store chunks and mark completed. Returns False if no longer in `processing`."""
        if not self._transition(
            document_id,
            (DocumentStatus.PROCESSING,),
            status=DocumentStatus.COMPLETED,
            chunk_count=len(chunks),
            meta=meta,
        ):
            return False
        self._session.add_all(chunks)
        return True

    def fail(self, document_id: uuid.UUID, code: str, message: str) -> bool:
        return self._transition(
            document_id,
            (DocumentStatus.PROCESSING,),
            status=DocumentStatus.FAILED,
            error_code=code,
            error_message=message,
        )

    def _transition(
        self, document_id: uuid.UUID, allowed_from: tuple[DocumentStatus, ...], **values: Any
    ) -> bool:
        result = self._session.execute(
            update(Document)
            .where(Document.id == document_id, Document.status.in_(allowed_from))
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        assert isinstance(result, CursorResult)
        return result.rowcount == 1
