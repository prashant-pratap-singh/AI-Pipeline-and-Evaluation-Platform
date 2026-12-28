from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        hide_parameters=True,  # bound values include document text; keep them out of errors
        connect_args={
            "connect_timeout": get_settings().db_connect_timeout_s
        },  # readiness probes must not hang
    )


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session(
    sessions: Annotated[sessionmaker[Session], Depends(get_sessionmaker)],
) -> Iterator[Session]:
    """FastAPI dependency: one session per request, rolled back on error."""
    with sessions() as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise
