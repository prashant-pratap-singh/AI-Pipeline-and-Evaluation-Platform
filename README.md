# AI Pipeline and Evaluation Platform

A platform to build, run, evaluate, monitor and compare AI/LLM (RAG) pipelines.

**Status: under development.** Working today: document upload, text extraction (TXT, PDF, DOCX),
chunking, storage and the API for them. Not built yet: embeddings, retrieval, generation, evaluation,
tracing and the dashboard beyond a status page.

## Run it

Requires Docker.

```bash
cp .env.example .env
docker compose up --build
```

- API and interactive docs: http://localhost:8000/docs
- Dashboard: http://localhost:3000

```bash
curl -F "file=@notes.txt" http://localhost:8000/api/v1/documents
```

## Stack

FastAPI, SQLAlchemy 2.0, Alembic and PostgreSQL (pgvector image) for the backend; Next.js,
TypeScript and Tailwind for the frontend. Redis is in the Compose file but not used yet.

Settings are `AIPEP_*` environment variables, listed in [.env.example](.env.example).

## Documentation

- [Document ingestion](docs/ingestion.md): architecture, API, schema, chunking, limitations
- [Running tests](docs/testing.md): including PostgreSQL tests and Windows notes
