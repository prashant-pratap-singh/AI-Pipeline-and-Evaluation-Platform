# Document ingestion

Uploads become ordered text chunks in PostgreSQL. Embeddings and retrieval are not built yet.

## Flow

```
POST /api/v1/documents
  body-size limit (before the multipart parser)
  -> copy to a temp file, hash (SHA-256), enforce the file limit
  -> confirm the type from the file's bytes
  -> look up the hash: identical content returns the existing document
  -> save the file, then insert the row             status: pending
  -> claim it with a conditional UPDATE             status: processing
  -> extract -> normalize -> chunk                  (no transaction open)
  -> insert chunks and finish in one transaction    status: completed
     or record the reason                           status: failed
```

| Package | Responsibility |
| --- | --- |
| `app/api/v1/documents.py` | HTTP only |
| `app/ingestion/service.py` | Order of steps, transactions, failure handling |
| `app/ingestion/validation.py` | Filename, size and type checks |
| `app/ingestion/extraction/` | One function per file type, plus a registry |
| `app/ingestion/normalization.py`, `chunking.py` | Pure functions |
| `app/storage/` | `Storage` interface and the local filesystem implementation |
| `app/repositories/documents.py` | Queries and conditional status changes |

Processing is synchronous today. `IngestionService.process(document_id)` needs only an ID, so a
background worker can call it later without changing the steps above.

## API

All endpoints are under `/api/v1/documents`. They need an `X-API-Key` header if `AIPEP_API_KEY` is
set. Interactive docs are at `http://localhost:8000/docs`.

| Method and path | Result |
| --- | --- |
| `POST /` | `201` new, `200` identical content already existed |
| `GET /?limit=&offset=&status=` | Page of documents, newest first (`limit` up to 100) |
| `GET /{id}` | Document and extraction metadata |
| `GET /{id}/status` | Status, error and chunk count |
| `GET /{id}/chunks?limit=&offset=` | Page of chunks in order |
| `DELETE /{id}` | `204`; removes the row, its chunks and the file |

```bash
curl -F "file=@notes.txt" -F "display_name=My notes" http://localhost:8000/api/v1/documents
curl "http://localhost:8000/api/v1/documents?status=completed&limit=10"
curl http://localhost:8000/api/v1/documents/<id>/chunks
curl -X DELETE http://localhost:8000/api/v1/documents/<id>
```

```json
{
  "document": {
    "id": "0b0f…", "original_filename": "notes.txt", "display_name": "My notes",
    "mime_type": "text/plain", "size_bytes": 1840, "content_hash": "9f86…",
    "status": "completed", "error": null, "chunk_count": 3,
    "metadata": {"char_count": 1838, "chunking": {"chunk_size": 1000, "chunk_overlap": 200}},
    "created_at": "…", "updated_at": "…"
  },
  "duplicate": false
}
```

Errors use the standard envelope:

| Status | Code | Cause |
| --- | --- | --- |
| 404 | `document_not_found` | Unknown ID |
| 413 | `payload_too_large` | Over `AIPEP_MAX_UPLOAD_BYTES` |
| 415 | `unsupported_media_type` | Extension not supported, or content does not match it |
| 422 | `validation_error` | Missing or empty file, bad parameter |
| 422 | `document_processing_failed` | Accepted, but could not be processed |
| 503 | `storage_unavailable`, `database_unavailable` | Dependency failure |

After `document_processing_failed` the document is kept as `failed`. `details` holds its
`document_id` and a `reason`: `malformed_document`, `encrypted_document`, `empty_document`,
`document_too_large` or `invalid_encoding`. Uploading the same file again retries it.

## Supported files

| Type | Notes |
| --- | --- |
| TXT | UTF-8 only, with or without a BOM |
| PDF | Text layer only, no OCR. `metadata.pages_without_text` counts pages that gave no text |
| DOCX | Body, tables, text boxes, footnotes and endnotes. Skipped headers and footers are listed in `metadata.parts_not_extracted` |

Normalization applies Unicode NFC, unifies line breaks, removes control and invisible characters,
expands PDF ligatures and collapses spaces, keeping blank lines between paragraphs. Leading
indentation is lost. The stored original is never changed.

## Chunking

`AIPEP_CHUNK_SIZE` (default 1000) and `AIPEP_CHUNK_OVERLAP` (default 200) are in **characters**.
A chunk ends at the last paragraph break that fits, else a sentence, line or word break, else a hard
cut. Breaks in the first half of the window are ignored to avoid tiny chunks. Overlap is a maximum,
because it starts on a whole word.

`token_estimate` is characters / 4, not a tokenizer count. It is reasonable for English prose and too
low for code and many non-Latin scripts. Changing the settings affects new documents only; each
document records the settings it was chunked with.

## Database

- `documents`: unique `content_hash` and `storage_key`, a check on `status`, and a check that a failed
  document has an `error_code`. Indexed on `(created_at, id)` and `status`.
- `document_chunks`: unique `(document_id, chunk_index)`, foreign key with `ON DELETE CASCADE`.

Embeddings will go in a separate `chunk_embeddings` table keyed by chunk and model, so different
models can be compared. That migration will create the `vector` extension; this one does not need it.

Run from `backend/`, using `AIPEP_DATABASE_URL`:

```bash
alembic upgrade head
alembic downgrade -1
alembic revision --autogenerate --rev-id 0002 -m "describe the change"   # then review it
```

`docker compose up` applies migrations when the backend starts. In production, run them as a
separate step before starting new instances.

## Security

- Filenames are sanitized for display only. Storage keys are random and are never returned.
- The client's `Content-Type` is ignored.
- PDF pages, extracted characters and decompressed DOCX size are limited. DOCX files with a DTD are
  refused, which blocks entity-expansion attacks.
- Logs contain IDs, sizes and error types, never document text or filenames.
- Document text is untrusted: treat it as data when it is later placed in a prompt.

## Known limitations

- Processing blocks the request. There is no time limit on parsing, only the size limits above.
- If the process dies mid-way, the document stays `processing`. Delete it and upload it again.
- If the file cannot be removed after its row is deleted, `orphaned_file` is logged for manual cleanup.
- There are no workspaces: duplicates are detected across all documents.
- AES-encrypted PDFs are rejected, even when they open without a password.
- Request bodies are read, up to the size limit, before the API key is checked.
