import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.session import get_session

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
def liveness() -> dict[str, str]:
    """Process is up. Used as the container liveness probe."""
    return {"status": "ok"}


@router.get("/ready")
def readiness(
    response: Response, session: Annotated[Session, Depends(get_session)]
) -> dict[str, str]:
    """Dependencies are reachable. Returns 503 if the database is not."""
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.warning("readiness_database_unavailable", exc_info=True)
        response.status_code = 503
        return {"status": "unavailable", "database": "down"}
    return {"status": "ok", "database": "up"}
