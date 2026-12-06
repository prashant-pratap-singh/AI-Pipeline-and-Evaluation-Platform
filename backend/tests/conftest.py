import os

# Some Windows hosts block SQLAlchemy's compiled extensions via Application Control;
# the pure-Python implementation is functionally identical. No effect on Linux/Docker.
os.environ.setdefault("DISABLE_SQLALCHEMY_CEXT_RUNTIME", "1")
os.environ.setdefault("AIPEP_ENVIRONMENT", "test")
os.environ.setdefault("AIPEP_LOG_JSON", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_engine, get_sessionmaker  # noqa: E402


def _reset() -> None:
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_sessionmaker.cache_clear()


@pytest.fixture
def make_client(monkeypatch: pytest.MonkeyPatch):
    """Build an app after applying env overrides (settings are cached, so clear first)."""

    def _make(**env: str) -> TestClient:
        for key, value in env.items():
            monkeypatch.setenv(f"AIPEP_{key.upper()}", value)
        _reset()
        from app.main import create_app

        return TestClient(create_app(), raise_server_exceptions=False)

    yield _make
    _reset()
