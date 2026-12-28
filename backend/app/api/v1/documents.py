import uuid
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status

from app.api.deps import IngestionServiceDep, SessionDep
from app.ingestion.service import DocumentNotFoundError
from app.models import Document, DocumentStatus
from app.repositories.documents import DocumentRepository
from app.schemas.common import ErrorResponse, Page
from app.schemas.documents import (
    DocumentChunkOut,
    DocumentOut,
    DocumentStatusOut,
    DocumentUploadOut,
)

router = APIRouter(prefix="/documents", tags=["documents"])

Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


def _errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    return {code: {"model": ErrorResponse} for code in codes}


def _get_or_404(session: SessionDep, document_id: uuid.UUID) -> Document:
    document = DocumentRepository(session).get(document_id)
    if document is None:
        raise DocumentNotFoundError("Document not found")
    return document


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": DocumentUploadOut, "description": "Identical content already existed"},
        **_errors(413, 415, 422, 503),
    },
)
def upload_document(
    service: IngestionServiceDep,
    response: Response,
    file: Annotated[UploadFile, File(description="TXT (UTF-8), PDF or DOCX")],
    display_name: Annotated[str | None, Form(max_length=255)] = None,
) -> DocumentUploadOut:
    """Upload and process a document.

    Content that is accepted but cannot be processed returns 422 `document_processing_failed`;
    the document is kept with status `failed`, and its ID is in the error details.
    """
    result = service.ingest(file.file, file.filename or "", display_name)
    if result.duplicate:
        response.status_code = status.HTTP_200_OK
    response.headers["Location"] = f"/api/v1/documents/{result.document.id}"
    return DocumentUploadOut(
        document=DocumentOut.from_model(result.document), duplicate=result.duplicate
    )


@router.get("")
def list_documents(
    session: SessionDep,
    limit: Limit = 20,
    offset: Offset = 0,
    status: DocumentStatus | None = None,
) -> Page[DocumentOut]:
    """List documents, newest first."""
    documents, total = DocumentRepository(session).list(limit=limit, offset=offset, status=status)
    items = [DocumentOut.from_model(d) for d in documents]
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/{document_id}", responses=_errors(404))
def get_document(session: SessionDep, document_id: uuid.UUID) -> DocumentOut:
    return DocumentOut.from_model(_get_or_404(session, document_id))


@router.get("/{document_id}/status", responses=_errors(404))
def get_document_status(session: SessionDep, document_id: uuid.UUID) -> DocumentStatusOut:
    return DocumentStatusOut.from_model(_get_or_404(session, document_id))


@router.get("/{document_id}/chunks", responses=_errors(404))
def list_document_chunks(
    session: SessionDep, document_id: uuid.UUID, limit: Limit = 20, offset: Offset = 0
) -> Page[DocumentChunkOut]:
    """List a document's chunks in order. Empty until processing has completed."""
    document = _get_or_404(session, document_id)
    chunks = DocumentRepository(session).list_chunks(document_id, limit=limit, offset=offset)
    items = [DocumentChunkOut.from_model(c) for c in chunks]
    return Page(items=items, total=document.chunk_count, limit=limit, offset=offset)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT, responses=_errors(404))
def delete_document(service: IngestionServiceDep, document_id: uuid.UUID) -> None:
    """Delete a document, its chunks and its stored file."""
    service.delete(document_id)
