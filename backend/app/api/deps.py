import secrets
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError
from app.db.session import get_session, get_sessionmaker
from app.ingestion.chunking import ChunkingConfig
from app.ingestion.extraction import ExtractionLimits
from app.ingestion.service import IngestionConfig, IngestionService
from app.storage import LocalStorage, Storage

SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[Session, Depends(get_session)]


def get_storage(settings: SettingsDep) -> Storage:
    return LocalStorage(settings.storage_root)


def get_ingestion_service(
    settings: SettingsDep,
    sessions: Annotated[sessionmaker[Session], Depends(get_sessionmaker)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> IngestionService:
    return IngestionService(
        sessions,
        storage,
        IngestionConfig(
            max_upload_bytes=settings.max_upload_bytes,
            limits=ExtractionLimits(
                max_pdf_pages=settings.max_pdf_pages,
                max_chars=settings.max_extracted_chars,
                max_docx_xml_bytes=settings.max_docx_xml_bytes,
            ),
            chunking=ChunkingConfig(settings.chunk_size, settings.chunk_overlap),
        ),
    )


IngestionServiceDep = Annotated[IngestionService, Depends(get_ingestion_service)]


def require_api_key(
    settings: SettingsDep,
    x_api_key: Annotated[str | None, Header()] = None,
) -> None:
    """Enforce the shared API key when one is configured; no-op for local development."""
    if settings.api_key is None:
        return
    expected = settings.api_key.get_secret_value()
    if x_api_key is None or not secrets.compare_digest(x_api_key, expected):
        raise UnauthorizedError("Missing or invalid API key")
