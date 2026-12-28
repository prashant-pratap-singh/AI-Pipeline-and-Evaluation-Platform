"""API contracts for documents. Storage keys and paths are deliberately not exposed."""

import uuid
from datetime import datetime
from typing import Any, Self

from pydantic import BaseModel

from app.models import Document, DocumentChunk, DocumentStatus


class ProcessingErrorOut(BaseModel):
    code: str
    message: str | None

    @classmethod
    def from_document(cls, document: Document) -> Self | None:
        if document.error_code is None:
            return None
        return cls(code=document.error_code, message=document.error_message)


class DocumentOut(BaseModel):
    id: uuid.UUID
    original_filename: str
    display_name: str
    mime_type: str
    size_bytes: int
    content_hash: str
    status: DocumentStatus
    error: ProcessingErrorOut | None
    chunk_count: int
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, document: Document) -> Self:
        return cls(
            id=document.id,
            original_filename=document.original_filename,
            display_name=document.display_name,
            mime_type=document.mime_type,
            size_bytes=document.size_bytes,
            content_hash=document.content_hash,
            status=DocumentStatus(document.status),
            error=ProcessingErrorOut.from_document(document),
            chunk_count=document.chunk_count,
            metadata=document.meta,
            created_at=document.created_at,
            updated_at=document.updated_at,
        )


class DocumentUploadOut(BaseModel):
    document: DocumentOut
    # True when identical content already existed; `document` is then the existing one.
    duplicate: bool


class DocumentStatusOut(BaseModel):
    id: uuid.UUID
    status: DocumentStatus
    error: ProcessingErrorOut | None
    chunk_count: int
    updated_at: datetime

    @classmethod
    def from_model(cls, document: Document) -> Self:
        return cls(
            id=document.id,
            status=DocumentStatus(document.status),
            error=ProcessingErrorOut.from_document(document),
            chunk_count=document.chunk_count,
            updated_at=document.updated_at,
        )


class DocumentChunkOut(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    chunk_index: int
    text: str
    char_count: int
    token_estimate: int
    metadata: dict[str, Any]
    created_at: datetime

    @classmethod
    def from_model(cls, chunk: DocumentChunk) -> Self:
        return cls(
            id=chunk.id,
            document_id=chunk.document_id,
            chunk_index=chunk.chunk_index,
            text=chunk.text,
            char_count=chunk.char_count,
            token_estimate=chunk.token_estimate,
            metadata=chunk.meta,
            created_at=chunk.created_at,
        )
