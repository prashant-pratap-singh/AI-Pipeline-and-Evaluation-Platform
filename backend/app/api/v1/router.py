from fastapi import APIRouter, Depends

from app.api.deps import require_api_key
from app.api.v1 import documents

# All /api/v1 routes are protected by the optional API key.
api_router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_api_key)])
api_router.include_router(documents.router)


@api_router.get("/info", tags=["system"])
def info() -> dict[str, str]:
    from app.core.config import get_settings

    s = get_settings()
    return {"name": s.app_name, "environment": s.environment, "llm_provider": s.llm_provider}
