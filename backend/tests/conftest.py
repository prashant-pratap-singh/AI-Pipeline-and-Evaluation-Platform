import os

# Some Windows hosts block SQLAlchemy's compiled extensions via Application Control;
# the pure-Python implementation is functionally identical. No effect on Linux/Docker.
os.environ.setdefault("DISABLE_SQLALCHEMY_CEXT_RUNTIME", "1")
os.environ.setdefault("AIPEP_ENVIRONMENT", "test")
os.environ.setdefault("AIPEP_LOG_JSON", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_engine, get_sessionmaker  # noqa: E402
from app.storage import LocalStorage  # noqa: E402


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


@pytest.fixture
def sqlite_sessions():
    """In-memory database for fast logic tests. Not evidence of PostgreSQL behaviour."""
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    event.listen(engine, "connect", lambda conn, _: conn.execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path / "root")


@pytest.fixture
def stored_files(tmp_path):
    return lambda: [p for p in (tmp_path / "root").rglob("*") if p.is_file()]
