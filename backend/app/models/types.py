"""Column types that behave identically on PostgreSQL and on SQLite (used by fast unit tests)."""

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB

JsonDict = JSON().with_variant(JSONB(), "postgresql")
