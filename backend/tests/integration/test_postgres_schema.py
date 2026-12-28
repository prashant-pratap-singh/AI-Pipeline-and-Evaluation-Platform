import hashlib
import uuid

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.db.base import Base
from app.models import Document, DocumentChunk
from tests.integration.conftest import alembic_config

pytestmark = pytest.mark.postgres


def make_document(**overrides) -> Document:
    token = uuid.uuid4().hex
    values = {
        "original_filename": "a.txt",
        "display_name": "a",
        "mime_type": "text/plain",
        "size_bytes": 3,
        "content_hash": hashlib.sha256(token.encode()).hexdigest(),
        "storage_key": f"documents/{token}",
    }
    return Document(**(values | overrides))


def make_chunk(index: int, **overrides) -> DocumentChunk:
    values = {"chunk_index": index, "text": f"c{index}", "char_count": 2, "token_estimate": 1}
    return DocumentChunk(**(values | overrides))


def test_migration_upgrade_downgrade_upgrade(pg_url):
    cfg = alembic_config(pg_url)
    engine = create_engine(pg_url)
    try:
        command.upgrade(cfg, "head")
        assert {"documents", "document_chunks"} <= set(inspect(engine).get_table_names())
        command.downgrade(cfg, "base")
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
        command.upgrade(cfg, "head")
        assert {"documents", "document_chunks"} <= set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_models_and_migrations_do_not_drift(pg_engine):
    with pg_engine.connect() as conn:
        diff = compare_metadata(
            MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata
        )
    assert diff == []


def test_metadata_is_jsonb_and_server_defaults_apply(pg_engine, pg_sessions):
    with pg_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO documents (id, original_filename, display_name, mime_type,"
                " size_bytes, content_hash, storage_key)"
                " VALUES (gen_random_uuid(), 'a', 'a', 'text/plain', 1, 'h', 'k')"
            )
        )
        row = conn.execute(
            text("SELECT status, chunk_count, pg_typeof(metadata)::text, created_at FROM documents")
        ).one()
    assert row[:3] == ("pending", 0, "jsonb")
    assert row.created_at.tzinfo is not None


@pytest.mark.parametrize("field", ["content_hash", "storage_key"])
def test_document_unique_constraints(pg_sessions, field):
    with pg_sessions() as s:
        s.add(make_document(**{field: "same"}))
        s.commit()
        s.add(make_document(**{field: "same"}))
        with pytest.raises(IntegrityError, match=f"uq_documents_{field}"):
            s.commit()


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"status": "bogus"}, "ck_documents_status_valid"),
        ({"status": "failed"}, "ck_documents_failed_has_error"),
        ({"size_bytes": -1}, "ck_documents_size_non_negative"),
    ],
)
def test_document_check_constraints(pg_sessions, overrides, constraint):
    with pg_sessions() as s:
        s.add(make_document(**overrides))
        with pytest.raises(IntegrityError, match=constraint):
            s.commit()


def test_chunk_requires_existing_document(pg_sessions):
    with pg_sessions() as s:
        s.add(make_chunk(0, document_id=uuid.uuid4()))
        with pytest.raises(IntegrityError, match="fk_document_chunks_document_id_documents"):
            s.commit()


def test_chunk_index_unique_per_document_only(pg_sessions):
    with pg_sessions() as s:
        first, second = make_document(), make_document()
        first.chunks = [make_chunk(0)]
        second.chunks = [make_chunk(0)]  # same index in another document is fine
        s.add_all([first, second])
        s.commit()
        s.add(make_chunk(0, document_id=first.id))
        with pytest.raises(IntegrityError, match="uq_document_chunks_document_id"):
            s.commit()


def test_deleting_document_cascades_in_database(pg_engine, pg_sessions):
    with pg_sessions() as s:
        doc, other = make_document(), make_document()
        doc.chunks = [make_chunk(i) for i in range(3)]
        other.chunks = [make_chunk(0)]
        s.add_all([doc, other])
        s.commit()
        doc_id = doc.id
    # Raw SQL: proves ON DELETE CASCADE itself, not the ORM's cascade.
    with pg_engine.begin() as conn:
        conn.execute(text("DELETE FROM documents WHERE id = :id"), {"id": doc_id})
    with pg_sessions() as s:
        assert s.scalar(select(func.count()).select_from(DocumentChunk)) == 1


def test_failed_transaction_persists_nothing(pg_sessions):
    with pg_sessions() as s:
        doc = make_document()
        doc.chunks = [make_chunk(0), make_chunk(0)]
        s.add(doc)
        with pytest.raises(IntegrityError):
            s.commit()
    with pg_sessions() as s:
        assert s.scalar(select(func.count()).select_from(Document)) == 0
