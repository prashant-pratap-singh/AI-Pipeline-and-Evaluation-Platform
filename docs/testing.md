# Running tests

| Suite | Database | What it shows |
| --- | --- | --- |
| Unit, service and API tests | None or in-memory SQLite | Application logic. **Not** PostgreSQL compatibility |
| `tests/integration` (marked `postgres`) | Real PostgreSQL | Migrations, constraints, cascades, concurrency, end-to-end ingestion |

From `backend/`, with `pip install -e ".[dev]"`:

```bash
python -m pytest                      # PostgreSQL tests are skipped without TEST_DATABASE_URL
python -m ruff check . && python -m ruff format --check . && python -m mypy app
```

## With PostgreSQL

The tests create and drop their own temporary databases, so the user needs permission to do that.
Use a throwaway server:

```bash
docker run -d --name aipep-test-pg -e POSTGRES_PASSWORD=local-test-only -p 127.0.0.1:55432:5432 pgvector/pgvector:pg16
export TEST_DATABASE_URL=postgresql+psycopg://postgres:local-test-only@127.0.0.1:55432/postgres
python -m pytest
docker rm -f -v aipep-test-pg
```

If the variable is set but the server cannot be reached, the tests fail; they do not skip.

## Windows Application Control

This policy can block compiled Python extensions:

- SQLAlchemy: pinned below 2.1, and the tests set `DISABLE_SQLALCHEMY_CEXT_RUNTIME=1`. Set it yourself
  when running `uvicorn` or `alembic` directly.
- `psycopg`: if its DLL is blocked, nothing can reach PostgreSQL from Windows. The API will not run
  there and `test_readiness_503_when_database_down` fails. Do not work around the policy; run the
  tests in Linux instead. In PowerShell, from `backend/`, with the server above running:

```powershell
docker run --rm -v "${PWD}:/srv" -w /srv --add-host host.docker.internal:host-gateway `
  -e TEST_DATABASE_URL=postgresql+psycopg://postgres:local-test-only@host.docker.internal:55432/postgres `
  python:3.12-slim sh -c 'pip install -q -e .[dev] && python -m pytest'
```
