# TCI AI backend

Standalone FastAPI backend for the TCI on-premises AI project.

## Run with Docker Compose

Start Docker Desktop. Create `.env` from `.env.example` and fill in `POSTGRES_PASSWORD` and `TCI_S3_SECRET_KEY` with distinct values generated using `openssl rand -hex 32`. Use hexadecimal secrets so the PostgreSQL password can be embedded safely in the connection URL.

```sh
cp -n .env.example .env
# Set the three values in .env before starting.
docker compose up --build -d
docker compose ps -a
curl -i http://127.0.0.1:8000/api/v1/health/ready
```

[Swagger UI](http://127.0.0.1:8000/docs) is available in development. Compose starts PostgreSQL, applies Alembic migrations, and then starts the API. `docker compose down` stops the stack and preserves named volumes. `docker compose logs api migrate` shows startup diagnostics.

| Service | Default local address |
| --- | --- |
| FastAPI | 127.0.0.1:8000 |
| PostgreSQL | 127.0.0.1:5433 |
| Redis | 127.0.0.1:6379 |
| S3-compatible object store | 127.0.0.1:8333 |

PostgreSQL uses database and user `tci`. The local object store uses access key `tci-local`, the configured S3 secret, and bucket `tci-documents`. This is a loopback-only development configuration.

## Backend structure

Controllers call services, and services own transactions. Repositories receive the
request's SQLAlchemy async session. Use `BaseRepository` for standard CRUD and
`PageParams` / `Page[T]` for paginated responses. Apply authorization and
visibility filters in feature-specific queries before pagination.

The app factory registers middleware and exception handlers. Use
`app.core.logging.get_logger(__name__)` for JSON application logs.
HTTP access logs and error responses share the server-generated request ID.

The audit model and migration are included. Use `append_audit_event` inside
the service transaction that owns an auditable change. No business endpoint
writes audit events yet. Production database privileges must enforce append-only
access independently of the repository.

Compose runs Alembic and then starts the API. For local development only,
`DB_AUTO_CREATE_TABLES=true` enables ORM table creation in the FastAPI
lifespan. Use Alembic for schema changes and existing database upgrades.

Redis and S3 are provisioned for later integrations. Authentication,
ingestion, retrieval and model calls are pending.

## Run tests

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

## Identity APIs

After building the API and applying migrations, provision a local account
interactively. The CLI prompts for the password and confirmation.

```sh
docker compose up --build -d
docker compose exec api python -m app.create_user developer@example.com
```

In Swagger, call `POST /api/v1/auth/login` with the account email and password.
Use the returned access token in Swagger's **Authorize** dialog, then call
`GET /api/v1/auth/me`. `POST /api/v1/auth/logout` revokes that session.
Session tokens expire after eight hours, and only token digests are persisted.
The API records account provisioning, login outcomes and successful logout in
`audit_events`. Add deployment-level login rate limits and HTTPS before
exposing local authentication outside the loopback development environment.

## Department administration

After rebuilding and migrating, create a separate administrator account:

```sh
docker compose up --build -d
docker compose exec api python -m app.create_user admin@example.com --admin
```

Sign in as that account and authorize Swagger with its token. Existing accounts
remain regular users. Use `POST /api/v1/admin/departments` with a body such as
`{"name":"Operations","slug":"operations"}`. The admin APIs also list
departments with pagination, rename a department, and assign a department to a
user. Set `department_id` to null to clear an assignment. Each successful
mutation writes an audit event in the same transaction.

## Knowledge bases

Use an administrator token to create a base with
`POST /api/v1/admin/knowledge-bases`:

```json
{"name":"Operations SOPs","slug":"operations-sops","description":"Internal procedures","department_id":null}
```

Set `department_id` explicitly to a department UUID to restrict access, or to
`null` to share the base with all authenticated users. The browse endpoints
filter active bases by department. Administrators can list archived records
through `GET /api/v1/admin/knowledge-bases`, edit active bases with
`PUT /api/v1/admin/knowledge-bases/{id}`, and archive them with
`POST /api/v1/admin/knowledge-bases/{id}/archive`.

## Document upload

Rebuild the stack with `docker compose up --build -d` to apply the document
migration. In Swagger, authorize with an administrator token and send one
`file` to `POST /api/v1/admin/knowledge-bases/{knowledge_base_id}/documents`.
Use an active knowledge base. The API accepts PDF, UTF-8 TXT and UTF-8 Markdown
up to 10 MiB. PDF validation checks the file signature at upload time.

Use `GET /api/v1/knowledge-bases/{knowledge_base_id}/documents` to list stored
documents with pagination. It enforces the knowledge base visibility rules and
returns metadata without revealing internal storage keys. A successful upload
stores the original in the private object store and records an audit event.
Malware scanning is pending.
Interrupted uploads can leave a pending record for later reconciliation.

For multiple files, use
`POST /api/v1/admin/knowledge-bases/{knowledge_base_id}/documents/batch`
with repeated multipart `files` fields. One request supports 1–5 files in one
knowledge base, up to 10 MiB per file and 25 MiB of files total. A batch over
the aggregate limit is rejected before any file is stored. A valid batch
returns HTTP 200 and a result for each file, in input order. Retry only failed
items. Uploads continue to use the authenticated API and private object storage.

### Download documents

Use `POST /api/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/download-url`
with an authorized session. The response contains a URL valid for 60 seconds.
URL issuance is audited. The client downloads the attachment directly from
SeaweedFS using the URL. Keep signed query strings out of proxy logs.

Compose uses a browser-facing loopback address by default. When deploying,
set `TCI_S3_DOWNLOAD_ENDPOINT` to the HTTPS storage origin reachable by the
user's browser. The configured origin must preserve the signed host and path.

New uploads use `departments/{department_id}/knowledge-bases/{id}/documents/{id}`
or `shared/knowledge-bases/{id}/documents/{id}`. Download looks up the stored
key in PostgreSQL, so existing objects retain their paths. Changing a
knowledge base's department changes access for future URL requests immediately.
Previously issued URLs remain usable until they expire.

## Ingestion jobs

Rebuild with `docker compose up --build -d` to apply the ingestion migration.
An administrator can queue a stored document with
`POST /api/v1/admin/knowledge-bases/{knowledge_base_id}/documents/{document_id}/ingestion`.
A new job returns 202. Repeating the request returns the existing job with 200.
An authorized user can read the job state with
`GET /api/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/ingestion`.
Jobs are persisted in PostgreSQL. Compose starts a worker that claims jobs,
verifies the original object checksum, and saves overlapping text chunks.
Extraction supports UTF-8 TXT, Markdown and PDFs with a text layer.
The PDF worker uses Poppler with a 200-page limit and a 30-second timeout.
The worker runs English Tesseract OCR on pages with an empty text layer,
including blank-text pages in mixed PDFs. OCR is limited to 20 pages and a
120-second stage deadline. If the entire PDF remains unreadable, the status
reports `pdf_no_extractable_text`. Search and answer citations retain original
PDF page numbers. The `extracted` status means
chunks exist in PostgreSQL. With an embedding provider configured, the worker
indexes the chunks and then marks the job `ready`.

Watch jobs with `docker compose logs -f worker`. The worker uses PostgreSQL
leases to resume expired claims and retries temporary object storage failures
up to three attempts.

### Enable vector indexing

Set the following values in `.env` before rebuilding the worker:

- `TCI_EMBEDDING_BASE_URL` is the approved OpenAI-compatible API base URL,
  including its version path if applicable. The worker appends `/embeddings`.
  For a provider running on your Mac, the container can use an address such
  as `http://host.docker.internal:8081/v1` if the provider is reachable there.
- `TCI_EMBEDDING_MODEL` is the model ID accepted by that endpoint.
- `TCI_EMBEDDING_DIMENSIONS` is the vector size returned by the model.
- `TCI_EMBEDDING_API_KEY` is optional for endpoints that require bearer authentication.

Stop the old worker before upgrading an existing stack with
`docker compose stop worker`, then run `docker compose up --build -d worker`.
Restart the API with the updated code. Migration 0013 enables pgvector and
requeues eligible extracted chunks from the previous index. Indexing is disabled when the provider is unset.
Use only approved local inference endpoints for TCI data. The configuration
does not provide a cloud fallback. Keep the model, endpoint and dimensions
fixed for this milestone. Changing them requires re-indexing existing documents.

### Semantic search

After a document reaches `ready`, authorize Swagger and call
`POST /api/v1/knowledge-bases/{knowledge_base_id}/search` with:

```json
{"query":"What is the leave approval process?","limit":5}
```

The API and worker use the same embedding configuration. Search returns ranked
excerpts with document IDs, filenames, zero-based chunk ordinals and similarity
scores. PostgreSQL filters candidates by knowledge base before exact cosine ranking. The API rechecks access
and accepts only stored documents whose ingestion jobs are `ready` before
reading text from PostgreSQL. Semantic search does not generate an AI answer.

### Answers with citations

Set `TCI_CHAT_BASE_URL` to the approved OpenAI-compatible API base URL,
`TCI_CHAT_MODEL` to its chat model ID, and `TCI_CHAT_API_KEY` only if the endpoint
requires authentication. The API appends `/chat/completions`. Use an approved
local provider for TCI data. There is no default provider or cloud fallback.

Rebuild with `docker compose up --build -d`. After a document reaches
`ready`, authorize Swagger and call
`POST /api/v1/knowledge-bases/{knowledge_base_id}/answer` with:

```json
{"question":"When should I submit a leave request?","source_limit":5}
```

The API returns one answer with document and chunk citations, or
`insufficient_evidence` when no sources are retrieved or usable citations
are missing. It validates citation IDs against the retrieved excerpts and
rechecks access before sending the response. Citation ID checks do not
verify whether every model claim is supported by the cited text.

### Saved conversations

Rebuild the stack to apply the conversation migration. In Swagger, create or
list conversations at `/api/v1/knowledge-bases/{id}/conversations`. The create
body contains a `title`. Add a turn by posting a `question` to
`/api/v1/knowledge-bases/{id}/conversations/{conversation_id}/messages`, or use
GET on that route to read paginated history. Conversations belong to the
signed-in user and are accessible only while knowledge base access remains.

The last three questions, clipped to 400 characters each, help disambiguate
follow-ups. The search query stays within 1,000 characters and evidence is
retrieved anew. Historical answers are not included in the model prompt.
The chat provider enforces a configurable context budget. Set
`TCI_CHAT_CONTEXT_WINDOW` to the actual serving limit and
`TCI_CHAT_MAX_OUTPUT_TOKENS` to the desired output cap. The defaults are 8,192
and 700, respectively, with another 256 tokens reserved for overhead. The
API removes the oldest prior questions first, then the lowest-ranked
excerpts. If no source fits, the request returns insufficient evidence.

The default counter estimates prompt size using UTF-8 bytes. For a compatible
vLLM server, set `TCI_CHAT_USE_VLLM_TOKENIZER=true` and use a chat URL ending
in `/v1` to count the formatted messages with that server's tokenizer.
The API builds a rolling summary on demand from up to six older user questions,
deduplicates repeated topics, and caps the summary at 600 characters. It drops
the summary before trimming recent questions or retrieved excerpts when a
prompt exceeds the budget. The summary contains question excerpts only.
The full conversation remains available through message history.

The PDF migration requeues stored PDFs in active bases that previously failed
with `unsupported_extraction_format`.

The OCR migration requeues previously failed scanned PDFs in active bases.
Previously indexed mixed PDFs are not reprocessed automatically.

### Malware screening for uploads

For local ClamAV, set the following in `.env` and run
`docker compose --profile malware-scan up --build -d`:

```dotenv
TCI_CLAMAV_HOST=clamav
TCI_UPLOAD_SCAN_REQUIRED=true
```

ClamAV stays on the Compose network. Its signature database must initialize
before uploads can pass. Check `docker compose logs clamav` for startup status.
When a scanner is configured, single and batch uploads require a clean verdict
before writing to storage. Production mode requires a scanner. An unavailable
scanner blocks uploads with a 503 response (or a per-file failure in a batch).
Blocked malware uploads are audited without logging file contents or the
signature name. Existing objects are not retroactively scanned by this change.

### Local performance monitoring

From the backend directory, rebuild the worker and start the optional stack:

```bash
docker compose up --build -d worker
docker compose --profile observability up -d prometheus grafana
```

For Uvicorn on your Mac, set `METRICS_ENABLED=true` in `.env.local` and restart the API.
Prometheus scrapes the Mac API at `host.docker.internal:8000` and the Docker
worker at `worker:9101`. If you run the API in Compose, set
`TCI_METRICS_ENABLED=true` in `.env` and change the API scrape target in
`observability/prometheus.yml` to `api:8000`. Restart Prometheus after changing
the scrape target. Keep the API metrics endpoint internal on shared deployments.

Open Grafana at http://127.0.0.1:3001 and find **TCI AI Performance**.
The local default login is `admin` with the configured
`TCI_GRAFANA_ADMIN_PASSWORD` (defaults to `admin` for local use).
Check http://127.0.0.1:9090/targets if panels show no data. Send a chat question
and run an ingestion job, then wait for at least two scrape intervals.
The dashboard includes API traffic, p95 latency, 5xx rates, model latency and
outcomes, provider token usage, and extraction/indexing times and outcomes.

### Langfuse traces

Start a separate [self-hosted Langfuse instance](https://langfuse.com/self-hosting/deployment/docker-compose)
and create a project and API keys. For Uvicorn on the Mac, add these to `.env.local`:

```dotenv
LANGFUSE_BASE_URL=http://127.0.0.1:3000
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
```

For the Docker worker and Docker API, use the corresponding `TCI_LANGFUSE_*`
variables in Compose `.env`. With Langfuse on the same Mac listening on port 3000,
use `TCI_LANGFUSE_BASE_URL=http://host.docker.internal:3000`. Restart Uvicorn and
recreate the worker after adding keys. The integration runs without Langfuse
when credentials are unset.

Langfuse records chat and embedding latency, model ID, outcome, request ID and
token usage when returned by the provider. It can infer costs for catalog models
when pricing is configured. It does not receive prompts, responses, excerpts,
credentials, or original filenames from this integration.
