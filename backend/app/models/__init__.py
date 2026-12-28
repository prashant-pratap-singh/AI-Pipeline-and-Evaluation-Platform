"""Import every model here so Base.metadata is complete for Alembic autogenerate."""

from app.models.document import Document, DocumentChunk, DocumentStatus

__all__ = ["Document", "DocumentChunk", "DocumentStatus"]
