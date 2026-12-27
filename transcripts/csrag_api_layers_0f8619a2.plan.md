---
name: CSRAG API layers
overview: Wire the existing Docling + Chonkie ingest path and CSRAG LangGraph query path into FastAPI router, controller, and service layers, with app-level dependency injection and Docker Compose updates so the API, Postgres, and Qdrant can start together.
todos:
  - id: compose-config
    content: Update Docker Compose, settings, .env.example, python-multipart, and upload volume so api, Postgres, and Qdrant can start with secrets and PDF storage.
    status: completed
  - id: http-schemas
    content: Add DocumentResponse, QueryRequest, QueryResponse, and QuerySource schemas for the public API contract.
    status: completed
  - id: app-container
    content: "Build the app container in lifespan: DB, repos, parser, chunker, gateways, compiled CSRAG graph, and services; expose FastAPI Depends helpers."
    status: completed
  - id: ingestion-service
    content: "Implement IngestionService: accept PDF, persist metadata, background Docling parse + Chonkie chunk + Qdrant upsert, and status transitions."
    status: completed
  - id: query-service
    content: Implement QueryService around invoke_csrag_graph and map GraphState to QueryResponse, including document_id on retrieved sources.
    status: completed
  - id: controllers-routers
    content: Add document and query controllers and routers, register them on create_app, and map domain errors to HTTP status codes.
    status: in_progress
  - id: readme-verify
    content: Document compose/local run steps and verify health, ingest polling, duplicate/404/400 cases, and a CSRAG query against the running stack.
    status: pending
isProject: false
---

# CSRAG ingest and query API layers

## Current state

The RAG, parsing, and persistence pieces already exist. The HTTP app only exposes `GET /health`.

- Ingest building blocks: [`app/parsing/pdf_parser.py`](app/parsing/pdf_parser.py) (Docling), [`app/parsing/section_chunker.py`](app/parsing/section_chunker.py) (Chonkie), [`app/repositories/document_repository.py`](app/repositories/document_repository.py) (Postgres), [`app/repositories/vector_repository.py`](app/repositories/vector_repository.py) (Qdrant).
- Query building blocks: [`compile_csrag_graph`](app/rag/csrag_graph.py) and [`invoke_csrag_graph`](app/rag/csrag_graph.py).
- App factory: [`app/main.py`](app/main.py) stores `settings` and runs Alembic on startup. No DB pool, repos, or compiled graph.
- Compose already defines `postgres`, `qdrant`, and `api`, but the `api` container does not receive `OPENAI_API_KEY`, `TAVILY_API_KEY`, or `CSRAG_*` vars, and there is no upload volume.

Chosen API behavior:
- `POST /documents` accepts a PDF, returns **202** with the document record, and processes ingest in the background.
- `GET /documents` and `GET /documents/{id}` support status polling (`uploaded` → `processing` → `ready` / `failed`).
- `POST /query` returns `answer`, `abstained`, `support`, `verdict`, and retrieved sources.

## Target request flow

```mermaid
flowchart TD
  clientNode["Client"] --> routerNode["Router"]
  routerNode --> controllerNode["Controller"]
  controllerNode --> serviceNode["Service"]
  serviceNode --> ingestSvc["IngestionService"]
  serviceNode --> querySvc["QueryService"]
  ingestSvc --> parserNode["PdfParser"]
  ingestSvc --> chunkerNode["SectionChunker"]
  ingestSvc --> docsRepo["DocumentRepository"]
  ingestSvc --> vectorsRepo["VectorRepository"]
  querySvc --> csragInvoke["invoke_csrag_graph"]
  csragInvoke --> vectorsRepo
```

Layer rules:
- **Router**: path, method, status code, `UploadFile` / JSON parsing, `Depends`.
- **Controller**: map HTTP input to service calls, map domain errors to HTTP errors, map domain objects to response schemas.
- **Service**: ingest pipeline and CSRAG invoke. No FastAPI types.

## Sequence

### 1. Runtime config and Docker so the stack can actually start

Update [`docker-compose.yml`](docker-compose.yml):
- Add `env_file: .env` on `api` so OpenAI, Tavily, and `CSRAG_*` settings reach the container.
- Keep compose `environment` overrides for `DATABASE_URL` (`@postgres:5432`) and `QDRANT_URL` (`http://qdrant:6333`).
- Add a persistent upload volume, e.g. `uploads_data:/data/uploads`, and set `CSRAG_UPLOAD_DIR=/data/uploads`.
- Add a Qdrant healthcheck and make `api` wait on `qdrant: condition: service_healthy`.
- Keep Postgres health gating as it is.

Update app config:
- Add `upload_dir` to [`app/config/settings.py`](app/config/settings.py) (`CSRAG_UPLOAD_DIR`, default `./data/uploads`).
- Add the same key to [`.env.example`](.env.example).
- Add `python-multipart` to [`pyproject.toml`](pyproject.toml); FastAPI file uploads need it.
- Ignore local upload files in [`.gitignore`](.gitignore).

[`Dockerfile`](Dockerfile) already starts `uvicorn app.main:app`. No CMD change unless the upload dir must be created in the image; the service can `mkdir` on startup.

### 2. HTTP schemas (API contract)

Add request/response models under `app/schemas/`:
- `DocumentResponse`: `id`, `filename`, `byte_size`, `status`, `chunk_count`, `error_message`, `created_at`, `updated_at`. Omit `storage_path`.
- `DocumentListResponse`: `{ "documents": [...] }`.
- `QueryRequest`: `{ "query": "..." }` with a non-empty string.
- `QuerySource`: mapped from [`RetrievedChunk`](app/schemas/retrieval.py) (`content`, `source`, `section_title`, `document_id`, `origin`).
- `QueryResponse`: `query`, `answer`, `abstained`, `support`, `verdict`, `sources`.

Keep domain [`Document`](app/schemas/document.py) and [`GraphState`](app/rag/state.py) internal.

### 3. App container and lifespan wiring

Add `app/container.py` (or `app/api/deps.py` plus a container) that builds process-wide dependencies once:

1. `open_database(settings.database_url)`
2. `DocumentRepository(db.sessions)`
3. `VectorRepository.from_settings(settings)`
4. `PdfParser.from_settings(settings)`
5. `SectionChunker.from_settings(settings)`
6. `DecisionGateway.from_settings(settings)` and `GenerationGateway.from_settings(settings)`
7. `TavilyWebSearch.from_settings(settings)` only when `tavily_api_key` is set; otherwise `None`
8. `CragNodes(retriever=vector_repo, descisions=decision_gateway, web_search=...)`
9. `SragNodes(decisions=..., generation=...)`
10. `compile_csrag_graph(crag_nodes, srag_nodes)`
11. `IngestionService` and `QueryService`

Extend [`create_app`](app/main.py):
- Lifespan: migrate, create upload dir, build container, store on `app.state.container`, yield, then `database.close()`.
- Allow injecting a prebuilt container for tests.
- Register document and query routers next to health.
- Add `Depends` helpers that read services/controllers from `request.app.state.container`.

`VectorRepository.from_settings` talks to Qdrant and OpenAI during construction (`_ensure_collection`). That belongs in lifespan, after Compose has started Qdrant.

Blocking work (`PdfParser.parse`, Chonkie chunking, Qdrant upsert, `graph.invoke`) must run in `asyncio.to_thread` so Uvicorn stays responsive.

### 4. Service layer

**[`app/services/ingestion.py`](app/services/ingestion.py)** — `IngestionService`

Accept path (`accept_upload`):
1. Reject empty / non-PDF uploads using existing parser limits.
2. Write bytes to `{upload_dir}/{uuid}.pdf`.
3. `PdfParser.validate(path)`.
4. SHA-256 the file.
5. `DocumentRepository.create(...)`. On `DuplicateDocumentError`, delete the new file and re-raise.
6. Return the `uploaded` document immediately.

Process path (`process_document`), scheduled after the 202:
1. Load document; set `processing`.
2. `PdfParser.parse(storage_path)`.
3. If `sections` is empty, fall back to one section from `raw_text`.
4. `SectionChunker.chunk_sections(sections, source)`.
5. `VectorRepository.upsert(document_id, chunks)`.
6. Set `ready` and `chunk_count`.
7. On any failure, set `failed` and `error_message`. Leave the stored PDF in place for diagnosis.

Also expose `list_documents()` and `get_document(id)` (`None` / `DocumentNotFoundError` as the repository already does).

**[`app/services/query.py`](app/services/query.py)** — `QueryService`
- Call `invoke_csrag_graph(graph, query)` off the event loop.
- Map `GraphState` to `QueryResponse`.
- `sources` come from `state.documents`.

Small retrieval fix required for useful sources: [`CragNodes._from_document`](app/rag/crag_nodes.py) currently drops `document_id` even though upsert stores it in metadata. Copy `document_id` into `RetrievedChunk`.

### 5. Controller layer

**`app/api/controllers/documents.py`**
- `ingest(file)` → accept upload, return `DocumentResponse`.
- `list_documents()` / `get_document(id)`.
- Translate `DuplicateDocumentError` → 409, `DocumentNotFoundError` → 404, PDF `ValueError` / `FileNotFoundError` → 400.

**`app/api/controllers/query.py`**
- `query(QueryRequest)` → `QueryResponse`.
- Empty query is already rejected by the schema (422).

Controllers stay free of SQL, Qdrant, Docling, and LangGraph details.

### 6. Router layer

**`app/api/routers/documents.py`**
- `POST /documents` multipart field `file`, status **202**.
- After accept, `BackgroundTasks.add_task` to run `process_document`.
- `GET /documents`
- `GET /documents/{document_id}`

**`app/api/routers/query.py`**
- `POST /query` JSON body, status **200**.

Keep [`app/api/routers/health.py`](app/api/routers/health.py) as `GET /health`.

BackgroundTasks is in-process: a container restart can leave a document in `uploaded` or `processing`. That is acceptable for this first HTTP cut; polling will show the stuck status.

### 7. Run path and README

Document the local sequence in [`README.md`](README.md):
1. `cp .env.example .env` and set real `OPENAI_API_KEY` (and Tavily if web expand is needed).
2. `docker compose up --build`
3. `POST /documents` with a PDF, poll `GET /documents/{id}` until `ready`, then `POST /query`.

Local hybrid option: `docker compose up postgres qdrant` and `uv run uvicorn app.main:app --reload`, using localhost URLs from `.env`.

## Verification

- Start Compose and confirm `postgres`, `qdrant`, and `api` become healthy / serving.
- `GET /health` returns `{"status":"ok"}`.
- Upload a sample PDF, poll until `ready` with `chunk_count > 0`.
- Query a question that should hit the ingested document and confirm the response includes `answer` and `sources`.
- Duplicate upload returns 409; unknown document id returns 404; invalid file returns 400.

Live OpenAI / Tavily calls are required for a full ingest+query check. If keys are missing, stop at container startup / health and report that.