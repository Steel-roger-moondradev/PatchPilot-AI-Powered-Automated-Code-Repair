# PatchPilot

**A bounded, reviewable AI software-repair workflow for Python repositories.**

PatchPilot converts a GitHub issue into a typed patch proposal, validates the proposal against repository content and safety rules, generates a deterministic diff, executes tests inside a disposable Docker sandbox, requests an AI review, and requires explicit human approval before publishing a GitHub pull request.

This repository contains a Python-only MVP. It is not a general-purpose autonomous coding agent and does not claim production-grade isolation or verified hosted deployment.

## 1. Supported workflow and scope

The current supported workflow is intentionally bounded:

1. Accept a GitHub issue URL.
2. Retrieve issue and repository metadata.
3. Analyze the issue and extract structured requirements.
4. Retrieve relevant repository files using hybrid retrieval.
5. Generate a typed patch proposal.
6. Validate proposed changes against repository content and safety rules.
7. Generate a deterministic diff.
8. Execute repository tests in a disposable Docker sandbox.
9. Request an AI review of the available evidence.
10. Present the proposal for human approval or rejection.
11. Publish a GitHub branch and pull request only after approval of the exact validated patch hash.

### Current support boundaries

- Python source changes (`.py`) within configured patch limits.
- Repositories cloned under the configured repository root, normally `data/repositories/<owner>/<repo>`.
- Bounded repository retrieval.
- Typed issue analysis and patch proposals.
- Deterministic patch validation and diff generation.
- Fixed offline sandbox test command: `python -m pytest -q`.
- Explicit human approval before publication.

The validator rejects unsafe paths, traversal, symlinks, duplicate paths, protected tests and protected project configuration.

The MVP does not reliably support non-Python changes, dependency installation, migrations, network-dependent tests, arbitrary project setup, frontend builds or large refactors. Unsupported changes should fail closed rather than bypass validation.

## 2. Architecture

```mermaid
flowchart TD
    GH[GitHub Issue] --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    API --> R[Redis Broker]
    R --> CW[Celery Worker]
    CW --> LG[LangGraph Workflow]

    LG --> IA[Issue Analysis]
    IA --> RR[Hybrid Repository Retrieval]
    RR --> PP[Typed Patch Proposal]
    PP --> PV[Patch Validation]
    PV --> DF[Deterministic Diff]
    DF --> SB[Docker Sandbox]
    SB --> AR[AI Evidence Review]
    AR --> HR{Human Decision}

    HR -->|Reject| DB
    HR -->|Approve Exact Patch Hash| GHPR[GitHub Branch and PR]

    LG --> DB
    CW --> DB
    DB --> UI[React Dashboard and Workflow History]
```

### Workflow state

The LangGraph workflow passes structured execution data through the typed
`PatchPilotState` state model. This state carries the workflow context between
analysis, retrieval, patch generation, validation, sandbox execution, review
and human-decision stages.

### Runtime services

| Component | Responsibility |
|---|---|
| React + Vite | Workflow launch, status, timeline, evidence, diff, review and history |
| FastAPI | HTTP API, validation, persistence and task dispatch |
| PostgreSQL | Durable workflow records, artifacts, audit events and decisions |
| Redis | Celery broker and result backend |
| Celery worker | Executes asynchronous workflows outside the API request lifecycle |
| LangGraph | Defines workflow nodes and transitions |
| Hybrid retrieval | Combines BM25 keyword retrieval and semantic retrieval |
| Docker sandbox | Executes repository tests in a constrained container |
| GitHub API | Reads issue/repository metadata and publishes approved pull requests |
| Groq adapter | Provides LLM-backed analysis, patch proposals and review |

### Local Docker Compose architecture

The current local Compose project starts:

- FastAPI API service.
- Celery worker.
- Redis.

PostgreSQL runs separately from the Compose project. The API and worker connect to the externally running PostgreSQL instance through the configured database URL.

The Celery worker accesses the host Docker daemon through the mounted Docker socket to execute sandbox containers.

There is no nested `sandbox-docker` service in the current local configuration.

## 3. Technology stack

### Backend

- Python 3.12 container runtime.
- FastAPI.
- Pydantic.
- LangGraph.
- Celery.
- Redis.
- PostgreSQL.
- SQLAlchemy.
- Alembic.
- HTTPX.
- Groq API integration.

### Retrieval

- BM25 keyword retrieval.
- Sentence Transformers.
- ChromaDB.
- CPU-only PyTorch.
- Hybrid lexical and semantic ranking.

The currently configured hybrid retrieval weights are 0.4 lexical and 0.6 semantic.

### Frontend

- React.
- TypeScript.
- Vite.
- CSS.

### Infrastructure and testing

- Docker and Docker Compose.
- Docker-based sandbox execution.
- Pytest.
- PostgreSQL and Redis integration testing.
- GitHub Actions.
- Ruff and Mypy.

## 4. Prerequisites

- Docker Desktop with Linux containers, or Linux Docker Engine and Docker Compose plugin.
- Git.
- Node.js 20 or newer for local frontend development.
- A PostgreSQL instance accessible from the API and worker containers.
- GitHub token with the minimum required repository permissions.
- Groq API key and configured model for live LLM-backed execution.

The worker requires access to a Docker daemon for sandbox execution.

**Security consideration:** Mounting the Docker socket gives the worker substantial control over the Docker host. Use a trusted development machine or dedicated host. This is an MVP isolation boundary, not a hardened multi-tenant execution environment.

## 5. Environment configuration

Create your local environment file:

```powershell
if (!(Test-Path .env)) {
    Copy-Item .env.example .env
}
```

If `.env` already exists, preserve it and merge any missing required settings from `.env.example`.

Configure the values required by your existing application and Compose configuration:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection URL reachable by the containers |
| `GITHUB_TOKEN` | GitHub integration credential |
| `GROQ_API_KEY` | Groq provider credential |
| `GROQ_MODEL` | Configured Groq model |
| `REDIS_URL` | Redis connection URL |
| `CORS_ALLOWED_ORIGINS` | Allowed frontend browser origins |

Your Compose configuration may supply or override service-specific connection values.

For the current Windows Docker Desktop setup, the API and worker use a host-reachable PostgreSQL address. For example, the database connection may use `host.docker.internal` and the published PostgreSQL port `5433`.

Redis should be reachable through the Compose service name and internal port, normally:

```text
redis://redis:6379/0
```

Use the actual settings expected by your `.env.example` and Compose configuration.

Never commit `.env`, GitHub tokens, database passwords or provider credentials.

## 6. Start the backend services

Ensure the external PostgreSQL container is running and accepting connections before starting the application.

From the repository root:

```powershell
docker compose config
docker compose up --build -d
docker compose ps
```

Inspect application logs:

```powershell
docker compose logs -f api worker redis
```

The current Compose project starts FastAPI, Celery and Redis. PostgreSQL must be provisioned and started separately.

### Verify PostgreSQL

For the current local PostgreSQL container:

```powershell
docker exec patchpilot-test-db pg_isready -U patchpilot -d patchpilot_test
```

Expected result:

```text
/var/run/postgresql:5432 - accepting connections
```

The container name, database and user above refer to the current local development setup. Use your configured values if they differ.

### Verify the API

```powershell
Invoke-RestMethod http://localhost:8000/health
```

Open the interactive API documentation:

```text
http://localhost:8000/docs
```

Verify the workflow-history endpoint:

```powershell
Invoke-RestMethod "http://localhost:8000/api/v1/workflows?page=1&page_size=12"
```

A successful health check alone does not prove database connectivity or complete workflow execution.

## 7. Start the frontend

With the backend running, open a separate PowerShell terminal:

```powershell
cd frontend
npm ci
npm run dev
```

Open:

```text
http://localhost:5173
```

The Vite development server proxies `/api` and `/health` to the local API when configured in the frontend.

### Production frontend build

```powershell
npm ci
npm run build
```

The production build is generated in the frontend `dist` directory.

For separately hosted frontend deployment, configure the API base URL and backend CORS origins for the actual hosting environment.

## 8. Database and migrations

PostgreSQL stores durable workflow state, artifacts, audit events and human decisions.

The current local PostgreSQL instance is external to the Compose project.

Inspect the current migration:

```powershell
docker compose exec api python -m alembic current
```

Apply migrations when required:

```powershell
docker compose exec api python -m alembic upgrade head
```

For local host execution, use a host-reachable PostgreSQL connection string and configure:

```powershell
$env:PYTHONPATH = "backend"
```

Do not use the Compose hostname `postgres` from a process running directly on the Windows host.

Back up the PostgreSQL database before destructive migration or reset operations.

## 9. Celery and Redis

Redis acts as the Celery broker and result backend.

The worker executes workflows asynchronously outside the API request lifecycle.

The worker command is:

```bash
celery -A app.celery_app:celery_app worker --loglevel=INFO --concurrency=2
```

Inspect worker logs:

```powershell
docker compose logs -f worker
```

PostgreSQL workflow records and audit events are the durable source of truth. Celery task state is supplemental execution information.

## 10. Repository retrieval

PatchPilot uses bounded repository retrieval to identify relevant source files.

The retrieval system combines:

- BM25 lexical retrieval.
- Semantic embedding retrieval.
- Weighted hybrid ranking.
- Repository and file provenance.

The current hybrid weights are:

| Retrieval strategy | Lexical weight | Semantic weight |
|---|---:|---:|
| Keyword | 1.0 | 0.0 |
| Semantic | 0.0 | 1.0 |
| Hybrid | 0.4 | 0.6 |

The retrieval benchmark and its limitations are documented in `docs/evaluation.md`.

Per-file relevance scores should only be displayed when the backend actually supplies them. Do not interpret missing scores as zero or fabricate retrieval measurements.

## 11. Patch validation and sandbox execution

The patch validator checks proposed operations against trusted repository content.

Validation includes:

- Allowed file paths.
- Path traversal protection.
- Symlink rejection.
- Duplicate path rejection.
- Protected-file restrictions.
- Patch size and operation limits.
- Original-content verification.

The application generates a deterministic diff from trusted local content rather than trusting a model-generated diff.

### Sandbox execution

The Celery worker creates a disposable workspace and asks Docker to execute the fixed test command:

```bash
python -m pytest -q
```

The sandbox is configured with restrictions including:

- No network access.
- Read-only root filesystem.
- Non-root execution.
- Dropped Linux capabilities.
- No-new-privileges.
- Resource limits.
- Restricted workspace access.

The worker must not fall back to running untrusted repository tests directly on the host when Docker is unavailable. An unavailable Docker daemon should result in an infrastructure failure.

The Docker socket mount remains a significant host-level privilege. This is not a hardened multi-tenant sandbox.

## 12. AI review and human approval

The AI reviewer evaluates the available patch and test evidence.

AI review does not replace human approval.

The publication flow requires:

1. A validated patch proposal.
2. Successful completion of required validation and sandbox checks.
3. AI review evidence.
4. An explicit human approval decision.
5. Approval bound to the exact validated patch hash.

If the patch changes after approval, the previous approval must not authorize publication of the modified patch.

A GitHub branch and pull request are published only after the required approval checks succeed.

### Hash-bound approval

The approval request includes the `patch_hash` of the exact validated patch.
Before publication, PatchPilot verifies that the approved patch hash still
matches the current validated proposal. If the patch has changed, publication
is rejected and a new approval is required.

## 13. API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/workflows` | Create and enqueue a workflow |
| GET | `/api/v1/workflows?page=1&page_size=20` | List recent workflow runs |
| GET | `/api/v1/workflows/{workflow_id}` | Retrieve workflow status and details |
| GET | `/api/v1/workflows/{workflow_id}/proposal` | Retrieve the persisted patch proposal |
| GET | `/api/v1/workflows/{workflow_id}/results` | Retrieve diff, sandbox, review and publication artifacts |
| POST | `/api/v1/workflows/{workflow_id}/approve` | Approve and publish the exact validated patch hash |
| POST | `/api/v1/workflows/{workflow_id}/reject` | Reject the proposal |
| GET | `/health` | API liveness check |

Interactive request and response schemas are available at:

```text
http://localhost:8000/docs
```

### Example workflow creation

PowerShell example:

```powershell
$body = @{
    issue_url = "https://github.com/owner/repo/issues/42"
    idempotency_key = "demo-issue-42"
} | ConvertTo-Json

Invoke-RestMethod -Method Post `
    -Uri "http://localhost:8000/api/v1/workflows" `
    -ContentType "application/json" `
    -Body $body
```

Replace the example repository and issue with a supported repository and issue.

## 14. Testing and continuous integration

PatchPilot uses unit tests and integration tests to validate application behavior.

### Local backend tests

Install the project and development dependencies using the Python version supported by the local development environment:

```powershell
python -m pip install -r requirements.txt
python -m pip install -r requirements-dev.txt
```

Configure the backend import path:

```powershell
$env:PYTHONPATH = "backend"
```

Run the backend tests:

```powershell
python -m pytest backend/tests -v
```

Run Ruff:

```powershell
ruff check backend/app backend/evaluation backend/tests
```

Run Mypy using the project's configured command and scope.

### Integration test requirements

| Test type | Requirement |
|---|---|
| PostgreSQL integration | `TEST_DATABASE_URL` |
| Redis/Celery integration | `TEST_REDIS_URL` |
| Docker integration | `RUN_DOCKER_INTEGRATION=1` and the sandbox image |
| External provider integration | Controlled GitHub and Groq credentials |

The real Docker integration tests require access to a Docker daemon and the locally built `patchpilot-sandbox:latest` image.

### GitHub Actions

The workflow is configured in:

```text
.github/workflows/ci.yml
```

The pipeline includes:

- Backend test job.
- PostgreSQL service.
- Redis service.
- CPU-only PyTorch installation.
- Alembic migrations.
- Sandbox image build.
- Pytest.
- Ruff.
- Mypy.
- Frontend dependency installation and production build.
- Test report artifact upload.

CI uses controlled test environments and fakes for external GitHub and Groq APIs where configured. Passing CI does not prove live provider behavior or production reliability.

See `docs/evaluation.md` for the detailed evaluation methodology.

## 15. Evaluation and benchmarking

PatchPilot includes a manually labelled retrieval dataset:

```text
backend/evaluation/retrieval_dataset.json
```

The dataset currently contains 23 issue queries with expected relevant repository files.

Run the retrieval benchmark after cloning the required repositories under the configured repository root:

```powershell
$env:PYTHONPATH = "backend"
python -m evaluation.benchmark
```

The benchmark compares keyword, semantic and hybrid retrieval using:

- Precision@5.
- Recall@5.
- Reciprocal rank.
- Mean Reciprocal Rank.
- Retrieval latency.

The previously recorded benchmark results and their measurement limitations are documented in `docs/evaluation.md`.

Do not treat the historical benchmark as a fresh measurement or a universal relevance guarantee.

## 16. Deployment guidance

The recommended initial hosted topology is a dedicated Linux VM running Docker Engine and Docker Compose.

A hosted setup should include:

- TLS reverse proxy.
- FastAPI API service.
- Celery worker.
- Redis.
- PostgreSQL on a private network or managed database service.
- Docker sandbox execution.
- Persistent application storage.
- Protected credentials.

The current local setup uses an external PostgreSQL instance and the host Docker socket. Linux deployment requires valid Linux workspace paths and a database connection reachable from the application containers.

Do not expose PostgreSQL, Redis or the Docker daemon to the public internet.

The current worker should not be deployed to a serverless environment that cannot provide Docker execution and the required workspace access.

See `docs/deployment.md` for the full deployment runbook.

No production deployment is claimed by this repository.

## 17. Screenshots and demo

The screenshot documentation is located at:

```text
docs/screenshots/README.md
```

Recommended screenshots:

- `docs/screenshots/dashboard.png` — workflow launch, status and history.
- `docs/screenshots/evidence.png` — retrieval, validation, sandbox and AI review.
- `docs/screenshots/pull-request.png` — actual GitHub pull request from a controlled run.

The demo-video location is documented in:

```text
docs/demo-video-link.md
```

Add only genuine application screenshots and an actual recorded demo URL.

Do not use mock screenshots or an unexecuted pull request as evidence of a live integration.

## 18. Known limitations

- Python-only patch scope.
- Fixed offline pytest execution contract.
- No automatic dependency installation.
- No network access inside the sandbox.
- Docker socket access gives the worker significant host privileges.
- Current workspace and worker architecture is not a hardened multi-tenant execution environment.
- Detailed LLM token usage and per-stage provider latency are not persisted as workflow metrics.
- Per-file keyword and semantic relevance scores are not currently included in persisted retrieval artifacts.
- Live GitHub and Groq behavior requires controlled external integration tests.
- Retrieval labels are manually curated and are not universal relevance ground truth.
- Hosted deployment, production reliability and security certification are not claimed.

## 19. Engineering decisions

Important engineering boundaries in PatchPilot:

1. API requests enqueue asynchronous work rather than executing the entire workflow synchronously.
2. Celery workers execute the LangGraph workflow.
3. PostgreSQL persists workflow state and evidence.
4. Redis transports asynchronous tasks.
5. Retrieval is bounded and provenance-aware.
6. Patch validation uses trusted repository content.
7. Diffs are generated deterministically.
8. Repository tests run in a disposable Docker container.
9. AI review provides additional evidence but does not replace human approval.
10. GitHub publication requires approval bound to the exact validated patch hash.

## 20. Resume and interview positioning

Suggested project description:

> Built PatchPilot, a bounded AI software-repair workflow using FastAPI, LangGraph, Celery, Redis and PostgreSQL; implemented hybrid repository retrieval, typed patch validation, deterministic diffs, Docker-based test execution, AI review and hash-bound human approval before GitHub pull request publication.

Add quantified claims only after recording repeatable measurements with the numerator, denominator, environment and command used.

