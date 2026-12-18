<div align="center">

<img src="https://img.shields.io/badge/PatchPilot-AI%20Repair%20Workflow-6366f1?style=for-the-badge&logo=github&logoColor=white" alt="PatchPilot" />

# 🛩️ PatchPilot

### Bounded, evidence-grounded AI software repair for Python repositories

**GitHub issue → typed proposal → validated diff → sandboxed tests → human approval → pull request**

<br/>

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?style=flat-square&logo=langchain&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?style=flat-square&logo=redis&logoColor=white)
![Celery](https://img.shields.io/badge/Celery-37814A?style=flat-square&logo=celery&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white)
![React](https://img.shields.io/badge/React-61DAFB?style=flat-square&logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white)
![Pytest](https://img.shields.io/badge/Pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white)

<br/>

> ### 🧠 The model **proposes**. &nbsp;⚙️ Deterministic code **validates**. &nbsp;🐳 Docker **tests**. &nbsp;🧑‍💻 A human **authorizes**.

</div>

---

> [!NOTE]
> **Project status: portfolio / engineering MVP, not production-grade autonomous code repair.**
> PatchPilot targets bounded Python `.py` source changes and is deliberately conservative. Unsupported or ambiguous work should stop or be escalated, never bypass the safety checks.

## 📚 Contents

[Why PatchPilot](#-why-patchpilot) · [Features](#-features) · [Architecture](#-architecture) · [Workflow](#-end-to-end-workflow) · [Agents](#-agents-and-deterministic-components) · [Safety](#-how-source-code-safety-works) · [Data model](#-persistence) · [Stack](#-technology-stack) · [Setup](#-local-setup) · [API](#-api-surface) · [Testing](#-testing-and-evaluation) · [Limitations](#-known-limitations) · [Security](#-security-model) · [Roadmap](#-roadmap)

---

## 🎯 Why PatchPilot

Most "AI coding agents" give a model a shell and hope. PatchPilot takes the opposite position: **the LLM is an untrusted proposal generator inside a pipeline of deterministic gates.**

| Typical autonomous agent | PatchPilot |
|---|---|
| Model writes directly into the checkout | Model returns a typed `PatchProposal`; the checkout is never modified |
| Model supplies the diff | Diff is generated locally with `difflib` from trusted source |
| Model-run shell commands | One fixed `pytest` invocation in a locked-down container |
| "Model says it's fixed" = done | Failed, missing or ambiguous evidence **fails closed** |
| Auto-publish | Human approval bound to the **exact SHA-256 patch hash** |

### Design principles

1. 🎯 **Bounded scope**: a small, explicit set of Python source changes.
2. 🔎 **Evidence before generation**: retrieve source with provenance before prompting.
3. 📐 **Typed contracts**: Pydantic validates every model response.
4. 🛡️ **Deterministic enforcement**: security checks are plain code, never another LLM.
5. 🗑️ **Disposable execution**: candidates are tested in a temporary copy.
6. 🧑‍⚖️ **Human control**: publication needs an approval tied to the patch hash.
7. 🚫 **Fail closed**: stale source, bad paths, failed tests or infra errors never become "success".

## ✨ Features

- 🧾 **Issue Analyst** converts untrusted issue text into a structured `IssueAnalysis`, with clarification gating
- 🌳 **AST repository intelligence** extracts classes, functions, methods, imports and calls without executing code
- 🔍 **Hybrid retrieval** combines BM25 + Sentence Transformers + Chroma (0.4 lexical / 0.6 semantic)
- 🩹 **Patch Generator** returns full-file replacements in a validated schema
- 🧱 **Deterministic validator** covers paths, symlinks, protected files, source match, size, syntax and hash
- 📄 **Trusted diff generation** uses local `difflib` and sorted output
- 🐳 **Restricted Docker sandbox** runs offline with dropped capabilities, resource limits and a read-only mount
- 🕵️ **AI Reviewer** is evidence-based and cannot approve a failed or missing sandbox run
- ✅ **Human approval gate** is persisted in PostgreSQL and hash-bound
- 🔀 **GitHub PR publisher** uses the real default branch, a per-workflow branch and duplicate-PR checks
- ⚡ **Async execution** via Celery + Redis, with idempotency keys and full audit trail

---

## 🏗️ Architecture

### System overview

```mermaid
flowchart TB
    subgraph CLIENT["🖥️ Client"]
        UI["React + TypeScript + Vite<br/>Dashboard"]
    end

    subgraph APP["⚙️ Application Layer"]
        API["FastAPI<br/>validation · idempotency · approval"]
        REDIS[("Redis<br/>Celery broker")]
        WORKER["Celery Worker<br/>one task per workflow"]
        LG["LangGraph<br/>PatchPilotState"]
    end

    subgraph AGENTS["🧠 LLM Roles (Groq)"]
        IA["Issue Analyst"]
        PG["Patch Generator"]
        RV["AI Reviewer"]
    end

    subgraph DETERMINISTIC["🧱 Deterministic Components"]
        RET["Repository tools<br/>AST · BM25 · embeddings"]
        VAL["Patch Validator"]
        DIFF["Diff Generator"]
        PUB["GitHub Publisher"]
    end

    subgraph EXEC["🐳 Isolated Execution"]
        SB["Disposable workspace<br/>+ restricted Docker container<br/>pytest"]
    end

    subgraph STORE["🗄️ Durable State"]
        PG_DB[("PostgreSQL<br/>runs · artifacts · audit · decisions")]
        CHROMA[("Chroma<br/>vector index")]
    end

    EXT["🐙 GitHub<br/>Issues · Repos · PRs"]

    UI -->|"submit issue URL"| API
    API -->|"create run"| PG_DB
    API -->|"enqueue"| REDIS
    REDIS --> WORKER --> LG
    LG --> IA --> RET --> PG --> VAL --> DIFF --> SB --> RV
    RET <--> CHROMA
    LG -. "artifacts · status · audit" .-> PG_DB
    LG <-->|"fetch issue / clone"| EXT
    RV -->|"await decision"| UI
    UI -->|"approve exact patch hash"| API
    API --> PUB -->|"branch + PR"| EXT
    API --> PG_DB
    UI -. "poll status & evidence" .-> API

    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#3b0764
    classDef det fill:#dcfce7,stroke:#16a34a,color:#052e16
    classDef store fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef exec fill:#fef3c7,stroke:#d97706,color:#451a03
    class IA,PG,RV llm
    class RET,VAL,DIFF,PUB det
    class PG_DB,CHROMA,REDIS store
    class SB exec
```

> 🟣 LLM-driven &nbsp;·&nbsp; 🟢 Deterministic code &nbsp;·&nbsp; 🔵 State &nbsp;·&nbsp; 🟠 Sandbox

### Trust boundaries

```mermaid
flowchart LR
    subgraph T1["🔵 PatchPilot application environment (trusted)"]
        direction TB
        API2["FastAPI"]
        W2["Celery worker"]
        DB2[("PostgreSQL")]
        CK["Repository checkout<br/><i>never modified</i>"]
        V2["Path · content · hash validation"]
        D2["Local diff generation"]
    end

    subgraph T2["🟡 Disposable candidate workspace"]
        direction TB
        COPY["Temporary repo copy<br/>no .git · no .env · no venvs"]
        APPLY["Apply validated proposal"]
        GT["Generated tests (sandbox-only)"]
    end

    subgraph T3["🔴 Restricted Docker container"]
        direction TB
        PY["python -m pytest -v -p no:cacheprovider"]
    end

    API2 --> DB2
    W2 --> CK --> V2 --> D2 --> COPY --> APPLY --> GT --> PY
    PY -->|"structured SandboxResult"| W2
```

> [!WARNING]
> These diagrams show *intended data flow*, not a claim of a hardened security boundary. In the current Compose setup the **worker mounts the host Docker socket**, which grants substantial control over the Docker host. See [Security model](#-security-model).

### Components at a glance

| Component | Responsibility |
|---|---|
| **React + TypeScript + Vite** | Submission, status, history, evidence, diff and approval UI |
| **FastAPI** | Endpoints, request validation, persistence, task dispatch |
| **PostgreSQL** | Durable workflow records, artifacts, audit events, human decisions |
| **Redis** | Celery broker and result backend |
| **Celery worker** | Runs long workflows outside the HTTP request |
| **LangGraph** | Orchestrates nodes and state transitions |
| **Groq adapter** | LLM calls for analysis, patching and review |
| **Python `ast`** | Static symbols, imports, calls and line ranges |
| **BM25 + Sentence Transformers + Chroma** | Lexical + semantic retrieval |
| **Patch validator / diff generator** | Enforce invariants; build the authoritative diff |
| **Docker sandbox** | Offline, constrained pytest execution |
| **GitHub services** | Fetch issues/repos; publish approved branches and PRs |

---

## 🔄 End-to-end workflow

```mermaid
flowchart TD
    A([📥 POST issue URL]) --> B[Create durable workflow record]
    B --> C[Enqueue Celery task]
    C --> D[Fetch GitHub issue]
    D --> E["🧠 Issue Analyst"]
    E --> F{Needs clarification<br/>or unsupported type?}
    F -->|yes| H[/"🟡 Needs human review"/]
    F -->|no| I[Prepare repository]
    I --> J[Index + AST analysis]
    J --> K[Hybrid retrieval]
    K --> L["🧠 Patch Generator"]
    L --> M{Proposal produced?}
    M -->|"none / no-op"| H
    M -->|yes| N["🧱 Deterministic validation"]
    N --> O{Valid?}
    O -->|no| X[/"🔴 Failed"/]
    O -->|yes| P[Generate local diff]
    P --> Q[Copy repo to temp workspace]
    Q --> R[Apply candidate to the copy]
    R --> S["🐳 Docker pytest sandbox"]
    S --> T{Passed?}
    T -->|no| X
    T -->|yes| U["🧠 AI Reviewer"]
    U --> V{Verdict}
    V -->|"needs_changes (within retry limit)"| L
    V -->|"needs_human_review"| H
    V -->|rejected| Y[/"⛔ Rejected"/]
    V -->|approved| Z["🧑‍💻 Await explicit human decision"]
    Z --> AA{Approve exact<br/>patch hash?}
    AA -->|no| Y
    AA -->|yes| AB["🔀 Create branch + PR"]
    AB --> AC[/"✅ Persist publication result"/]

    style E fill:#ede9fe,stroke:#7c3aed
    style L fill:#ede9fe,stroke:#7c3aed
    style U fill:#ede9fe,stroke:#7c3aed
    style N fill:#dcfce7,stroke:#16a34a
    style S fill:#fef3c7,stroke:#d97706
    style AB fill:#dbeafe,stroke:#2563eb
```

### A request, step by step

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant API as FastAPI
    participant DB as PostgreSQL
    participant R as Redis
    participant W as Celery Worker
    participant LLM as Groq LLM
    participant SB as Docker Sandbox
    participant GH as GitHub

    U->>API: POST /workflows (issue_url, idempotency_key)
    API->>DB: create workflow_run (idempotent)
    API->>R: enqueue task
    API-->>U: workflow_id (immediately)
    R->>W: deliver task
    W->>GH: fetch issue + repository
    W->>LLM: analyze issue → IssueAnalysis
    W->>W: AST index + hybrid retrieval
    W->>LLM: propose → PatchProposal
    W->>W: validate → diff → patch_hash
    W->>SB: apply to temp copy, run pytest
    SB-->>W: SandboxResult
    W->>LLM: review evidence → ReviewerResult
    W->>DB: persist artifacts, audit, status
    U->>API: poll workflow / view evidence
    U->>API: approve (expected patch_hash)
    API->>API: recheck proposal + source
    API->>GH: create branch + pull request
    API->>DB: persist decision + PR result
```

### Workflow state

`PatchPilotState` carries the issue, analysis, repository tree, retrieval results, relevant files, proposal, validation result, diff, sandbox result, review, repair-attempt count, errors, token usage and status between LangGraph nodes. The worker streams node updates, records audit events and persists artifacts. **PostgreSQL is the source of truth**; Redis/Celery state is supplemental.

---

## 🤖 Agents and deterministic components

PatchPilot has **three LLM-driven roles**. Everything else is ordinary, testable code.

| # | Component | Type | File |
|---|---|---|---|
| 1 | **Issue Analyst** | 🧠 LLM | `backend/app/agents/issue_analyst.py` |
| 2 | Repository prep, AST, retrieval | ⚙️ Deterministic | `issue_workflow.py`, `ast_analyzer.py`, `retrieval.py` |
| 3 | **Patch Generator** | 🧠 LLM | `backend/app/agents/patch_node.py` |
| 4 | Patch Validator | ⚙️ Deterministic | `backend/app/tools/patch_validator.py` |
| 5 | Diff Generator | ⚙️ Deterministic | `backend/app/tools/diff_generator.py` |
| 6 | Docker Sandbox | ⚙️ Deterministic | `backend/app/services/sandbox.py` |
| 7 | **AI Reviewer** | 🧠 LLM | `backend/app/agents/reviewer.py` |
| 8 | Human approval + Publisher | ⚙️ + 🧑 | `services/pull_requests.py`, `api/workflows.py` |

<details>
<summary><b>🧾 1 · Issue Analyst</b>: untrusted issue → structured <code>IssueAnalysis</code></summary>

<br/>

**Input:** title, body, labels, comments. **Output:** `IssueAnalysis` (`schemas/analysis.py`).

| Field | Meaning |
|---|---|
| `summary` | Concise problem or requested change |
| `problem_type` | `bug` · `feature` · `refactoring` · `documentation` |
| `current_behavior` | What happens now, or `null` if not established |
| `expected_behavior` | Desired behavior |
| `root_cause_hypothesis` | A hypothesis, **not** a verified cause |
| `acceptance_criteria` | Criteria directly supported by the issue |
| `constraints` | Explicit technical/compatibility limits |
| `keywords` | Search terms, APIs, error messages |
| `relevant_file_paths` | Paths explicitly named in the issue |
| `relevant_symbols` | Functions/classes/variables explicitly named |
| `potential_test_scenarios` | Suggested tests from expected behavior |
| `confidence` | Interpretation confidence, 0–1 |
| `needs_clarification` | Essential info missing or contradictory |
| `clarification_questions` | Questions to resolve ambiguity |

If clarification is needed, **patch generation is blocked**. Documentation issues route to human review.

</details>

<details>
<summary><b>🌳 2 · AST analysis and hybrid retrieval</b>: no LLM involved</summary>

<br/>

**AST** (`ast_analyzer.py`): uses Python's built-in `ast`, never imports or executes target modules. Extracts classes, functions, methods, imports and statically recognizable calls with qualified names and line ranges.

**Retrieval** (`repository_explorer.py`, `retrieval.py`, `tools/repository_tools.py`):

```mermaid
flowchart LR
    Q["IssueAnalysis<br/>keywords · symbols · paths"] --> BM["BM25<br/>lexical"]
    Q --> EMB["all-MiniLM-L6-v2<br/>embeddings"]
    EMB --> CH[("Chroma<br/>cosine")]
    BM --> FUSE{{"Hybrid fusion<br/>0.4 lexical + 0.6 semantic"}}
    CH --> FUSE
    FUSE --> DEP["Import-graph<br/>context expansion"]
    DEP --> BUD["Budgeted context<br/>path · lines · commit · hash"]
```

Chunks preserve file path, line range, repository identity, commit hash and content hash. Retrieval is bounded by file and context limits, and it ranks likely evidence without proving completeness.

</details>

<details>
<summary><b>🩹 3 · Patch Generator</b>: full-file replacements, never diffs</summary>

<br/>

**Input:** issue analysis, retrieved source (full file content), code chunks, AST symbols/imports/calls, local dependency paths, existing tests as regression evidence.

**Output:** `PatchProposal` (`schemas/patch.py`) with `summary`, `assumptions`, `risks`, `tests_to_add`, `generated_tests`, and `changes[]`. Each `FileChange` has `path`, `operation` (`create` | `modify`), `rationale`, `original_content`, `updated_content`.

- For `modify`, the model returns the **complete replacement file**.
- The model's `original_content` is **discarded** and replaced by trusted retrieved source.
- Empty proposals are a **no-op candidate → human review**, not proof the issue is fixed.

</details>

<details>
<summary><b>🧱 4–5 · Validator and Diff Generator</b>: ordinary Python code</summary>

<br/>

**Validator checks:** canonical repo-relative paths · `.py` only · traversal/absolute/drive paths · symlinks and boundary escapes · duplicates · protected dirs/names · test-file allowlist · create-vs-modify semantics · exact original-content match · UTF-8 · file-count and byte limits · `ast.parse()` syntax · optional expected SHA-256.

A valid proposal gets a canonical SHA-256 **`patch_hash`** that binds diff, approval and publication.

**Diff generator:** revalidates, then builds a unified diff with `difflib` from trusted original + proposed content, sorted by path. *The model never supplies the authoritative diff.*

</details>

<details>
<summary><b>🐳 6 · Docker Sandbox</b></summary>

<br/>

1. Create a unique temp workspace
2. Copy repo, excluding `.git`, `.env`, secrets/config, virtualenvs, caches
3. Revalidate the proposal against the copy
4. Apply it to the **copy**, not the original checkout
5. Validate generated test source, then write it to a unique temp dir
6. Run a fixed `python -m pytest -v -p no:cacheprovider`
7. Capture bounded stdout/stderr, exit status, duration
8. Classify: test failure · timeout · rejected patch · infrastructure error
9. Attempt workspace and container cleanup

</details>

<details>
<summary><b>🕵️ 7 · AI Reviewer</b></summary>

<br/>

Reviews issue + acceptance criteria, diff, source context, validation, sandbox output and prior attempts, and returns `ReviewerResult` (verdict, concerns, evidence, summary, confidence, risks, recommendations).

| Verdict | Effect |
|---|---|
| `approved` | Eligible for human approval (**does not publish**) |
| `needs_changes` | Retry the patch generator (bounded) |
| `needs_human_review` | Escalate to a person |
| `rejected` | Stop |

The reviewer **cannot modify files or write patches**, and **cannot approve** a missing or failed sandbox run.

</details>

<details>
<summary><b>🔀 8 · Human approval and GitHub publisher</b></summary>

<br/>

- User sees analysis, changes, diff, validation, sandbox and reviewer evidence
- Approval carries the **expected patch hash**
- Publisher rechecks current proposal and source, and resolves the repo's **actual default branch**
- Uses a workflow-specific branch and checks for an existing PR on retry
- Decision and publication result are persisted

</details>

### 🔒 Prompts

The three system prompts (`SYSTEM_PROMPT`, `PATCH_SYSTEM_PROMPT`, `REVIEWER_SYSTEM_PROMPT`) live in their agent files and all treat issue text, source and test output as **untrusted evidence**. **Prompts are not a security boundary.** Strict schemas, path/content validation, fixed sandbox commands, hash checks and human approval carry the actual enforcement.

---

## 🛡️ How source-code safety works

```mermaid
flowchart LR
    P["Model proposal<br/>(untrusted)"] --> S1["1 · Bounded reads"]
    S1 --> S2["2 · Path checks"]
    S2 --> S3["3 · Original source<br/>exact match"]
    S3 --> S4["4 · Size · UTF-8 · syntax"]
    S4 --> S5["5 · SHA-256<br/>patch hash"]
    S5 --> S6["6 · Disposable<br/>workspace"]
    S6 --> S7["7 · Locked-down<br/>container"]
    S7 --> S8["8 · Human approval<br/>of exact hash"]
    style P fill:#fee2e2,stroke:#dc2626
    style S8 fill:#dcfce7,stroke:#16a34a
```

### Sandbox container controls

| Control | Setting |
|---|---|
| Network | `--network none` |
| CPU | 1.0 |
| Memory / swap | 512 MB |
| PIDs | 128 |
| Root filesystem | read-only |
| User | non-root `10001:10001` |
| Privileges | `no-new-privileges`, **all capabilities dropped** |
| Scratch space | bounded `/tmp` tmpfs |
| Source mount | read-only at `/workspace` |
| Entrypoint | fixed pytest invocation |

### Test-file policy

Existing tests are **read-only regression evidence**, which prevents a model from "passing" by weakening the oracle that judges it.

- The patch prompt forbids modifying retrieved tests.
- `validate_patch()` default-denies test paths unless in `allowed_test_paths` (analyst-identified ∩ retrieved).
- Generated tests are validated, written **only** to a temp dir in the sandbox workspace, run, and **not published**.

> [!IMPORTANT]
> The code does *not* implement an unconditional "tests can never change" rule. It is default-deny with a narrow allowlist, and the prompt conflicts with that allowlist. Resolving this is on the [roadmap](#-roadmap).

---

## 🗄️ Persistence

```mermaid
erDiagram
    WORKFLOW_RUNS ||--o{ WORKFLOW_ARTIFACTS : stores
    WORKFLOW_RUNS ||--o{ AUDIT_EVENTS : records
    WORKFLOW_RUNS ||--o| HUMAN_REVIEW_DECISIONS : receives

    WORKFLOW_RUNS {
      string id PK
      string owner
      string repo
      int issue_number
      string status
      datetime created_at
      datetime updated_at
      string patch_hash
      string celery_task_id UK
      string idempotency_key UK
    }
    WORKFLOW_ARTIFACTS {
      int id PK
      string workflow_id
      string artifact_type
      text payload
      string patch_hash
      datetime created_at
    }
    AUDIT_EVENTS {
      int id PK
      string workflow_id
      string event_type
      text metadata_json
      datetime created_at
    }
    HUMAN_REVIEW_DECISIONS {
      string workflow_id PK
      string decision
      string patch_hash
      text comment
      datetime decided_at
    }
```

| Table | Purpose |
|---|---|
| `workflow_runs` | Identity, repo/issue, status, patch hash, Celery task ID, idempotency key |
| `workflow_artifacts` | Issue, analysis, retrieval, proposal, validation, diff, sandbox, review |
| `audit_events` | Stage events, safe metadata, task events, token usage |
| `human_review_decisions` | Approve/reject bound to workflow + patch hash |
| `alembic_version` | Migration tracking |

---

## 🧰 Technology stack

| Layer | Technologies |
|---|---|
| **Language** | Python (Docker image: 3.12) |
| **API** | FastAPI · Uvicorn · Pydantic |
| **Orchestration** | LangGraph |
| **LLM** | Groq API adapter |
| **Persistence** | PostgreSQL · SQLAlchemy · Alembic |
| **Background jobs** | Celery · Redis |
| **Code analysis** | Python `ast` · import-based dependency mapping |
| **Retrieval** | BM25 · Sentence Transformers (`all-MiniLM-L6-v2`) · ChromaDB · cosine similarity |
| **Integrity** | Pydantic contracts · SHA-256 · `difflib` |
| **Sandbox** | Docker CLI · pytest |
| **Frontend** | React · TypeScript · Vite |
| **Quality** | Pytest · Ruff · Mypy · GitHub Actions |

## 📁 Repository layout

```text
patchpilot/
├── backend/
│   ├── app/
│   │   ├── agents/        # issue_analyst, issue_workflow, repository_explorer,
│   │   │                  # ast_analyzer, retrieval, patch_node, reviewer, state
│   │   ├── api/           # FastAPI routes
│   │   ├── db/            # SQLAlchemy models
│   │   ├── schemas/       # Pydantic contracts
│   │   ├── services/      # github, llm, persistence, sandbox, pull_requests
│   │   ├── tools/         # patch_validator, diff_generator
│   │   └── workers/       # Celery tasks
│   ├── sandbox/Dockerfile
│   ├── evaluation/        # retrieval benchmark
│   └── tests/
├── frontend/src/
├── alembic/
├── docs/
├── data/                  # local runtime data: never commit repos or secrets
├── docker-compose.yml
├── Dockerfile
└── requirements.txt
```

---

## 🚀 Local setup

### Prerequisites

Git · Docker (Desktop or Engine) with Compose · Node.js · a reachable PostgreSQL · GitHub token (issue read + PR write) · Groq API key and model

### 1 · Configure

```bash
git clone <your-repository-url>
cd patchpilot
```

Create a local `.env` with the settings from `backend/app/config.py` and `docker-compose.yml`:

`DATABASE_URL` · `TEST_DATABASE_URL` · `GITHUB_TOKEN` · `GROQ_API_KEY` · `GROQ_MODEL` · `REDIS_URL` · `CORS_ALLOWED_ORIGINS` · `SANDBOX_HOST_WORKSPACE_ROOT`

> [!CAUTION]
> Never commit `.env` or resolved Compose output containing credentials. The Compose file currently contains a machine-specific Windows workspace path, so replace it for your own host.

### 2 · Start backend services

Compose starts **Redis, FastAPI and the Celery worker**. PostgreSQL is provisioned separately.

```bash
docker compose config
docker compose up --build -d
docker compose ps
docker compose logs -f api worker redis
curl http://localhost:8000/health        # API docs: http://localhost:8000/docs
```

### 3 · Migrate the database

```bash
docker compose exec api python -m alembic current
docker compose exec api python -m alembic upgrade head
```

### 4 · Start the frontend

```bash
cd frontend
npm ci
npm run dev        # typically http://localhost:5173
```

### 5 · Verify the worker

```bash
docker compose logs --tail=100 worker
```

The worker must reach Redis, invoke Docker, and resolve `SANDBOX_HOST_WORKSPACE_ROOT` to the host-side path the Docker daemon expects.

---

## 🔌 API surface

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/api/v1/workflows` | Create and enqueue a workflow |
| `GET` | `/api/v1/workflows` | List history (paginated) |
| `GET` | `/api/v1/workflows/{id}` | Status and details |
| `GET` | `/api/v1/workflows/{id}/proposal` | Persisted proposal |
| `GET` | `/api/v1/workflows/{id}/results` | Result artifacts |
| `POST` | `/api/v1/workflows/{id}/approve` | Approve exact patch hash and publish |
| `POST` | `/api/v1/workflows/{id}/reject` | Reject proposal |
| `GET` | `/health` | Liveness |

```json
{
  "issue_url": "https://github.com/owner/repository/issues/42",
  "idempotency_key": "demo-issue-42"
}
```

---

## 🧪 Testing and evaluation

```bash
# Linux / macOS
PYTHONPATH=backend python -m pytest backend/tests -v

# PowerShell
$env:PYTHONPATH = "backend"; python -m pytest backend/tests -v

ruff check backend/app backend/evaluation backend/tests
```

| Test category | Requires |
|---|---|
| PostgreSQL | `TEST_DATABASE_URL` |
| Redis / Celery | `TEST_REDIS_URL` |
| Docker sandbox | Docker daemon, sandbox image, `RUN_DOCKER_INTEGRATION=1` |
| Live GitHub / Groq | Controlled credentials |

Unit tests use fakes for external services; a mocked publisher test does **not** prove a live PR works.

### 📊 Retrieval benchmark

Dataset: `backend/evaluation/retrieval_dataset.json` (**23** manually labelled queries).

```bash
PYTHONPATH=backend python -m evaluation.benchmark
```

Historical run recorded in `docs/evaluation.md`:

| Metric | Keyword (BM25) | Semantic | **Hybrid** |
|---|---:|---:|---:|
| Precision@5 | 33.04% | 29.57% | **34.78%** |
| Recall@5 | 72.03% | 63.84% | **73.62%** |
| MRR | **0.7717** | 0.5884 | 0.7283 |

> [!NOTE]
> These are small-sample, dataset-specific measurements, not a fresh run and not a general guarantee. Hybrid leads on Precision@5 and Recall@5, while keyword leads on MRR.

### ⚙️ CI

`.github/workflows/ci.yml` runs backend checks (PostgreSQL/Redis services, CPU-only PyTorch, migrations, sandbox image build, pytest, Ruff, Mypy) and a frontend production build. CI passing ≠ production reliability or security certification.

---

## ⚠️ Known limitations

<details open>
<summary><b>What PatchPilot is not</b></summary>

<br/>

| # | Limitation | Why |
|---|---|---|
| 1 | **Python `.py` only** | AST, full-file contract, syntax checks and sandbox are Python-specific |
| 2 | **Small, bounded changes** | File, chunk, context and patch limits; large refactors fail or escalate |
| 3 | **Incomplete dependency impact** | Static imports only; dynamic imports, reflection and monkey-patching are missed |
| 4 | **Fixed pytest contract** | No per-repo dependency install, services, migrations or custom commands |
| 5 | **No network in tests** | `--network none`; network-dependent tests can't run |
| 6 | **Restricted test edits** | Existing tests are read-only evidence by default |
| 7 | **Not every issue is solvable** | Best for small, localizable, well-specified bugs with an offline pytest suite |
| 8 | **LLM output isn't guaranteed** | Malformed JSON, partial files, wrong hypotheses, rate limits |
| 9 | **Small retrieval benchmark** | 23 queries doesn't generalize |
| 10 | **Docker socket = host privilege** | Child-container limits don't reduce the worker's host-level access |
| 11 | **Not production-certified** | Needs auth, TLS, secrets management, backups, monitoring, isolated runners |
| 12 | **Live integrations verified separately** | Mocks don't prove real GitHub/Groq behavior |
| 13 | **Partial observability** | Token usage recorded when returned; no full cost or per-file score analytics |

A correct patch can still be *untestable* in the sandbox, and that outcome is **not** evidence the patch is correct.

</details>

## 🔐 Security model

| Threat | Control |
|---|---|
| Prompt injection (issue/source/test output) | Untrusted-evidence prompts + strict schemas + deterministic gates |
| Invented paths | Retrieved-source allowlist + repo-relative validation |
| Path traversal / symlink escape | Canonical path checks, symlink component checks, root containment |
| Stale source | Exact original-content comparison |
| `create` on existing / `modify` on missing | `TARGET_EXISTS` / `TARGET_MISSING` |
| Duplicate changes | Duplicate-path rejection |
| Oversized proposals | File-count, per-file and total byte limits |
| Invalid Python | `ast.parse()` |
| Patch mutation after review | Canonical SHA-256 hash checks |
| Source checkout modified | Candidate applied only in a disposable copy |
| Sandbox network / escalation | `--network none`, non-root, dropped caps, `no-new-privileges`, read-only root |
| Resource exhaustion | CPU / memory / PID / timeout / output bounds |
| Approving a failed run | Reviewer cannot approve without a passed sandbox |
| Accidental publication | Human approval bound to exact patch hash |
| Duplicate submissions / PRs | Persisted idempotency key, existing branch/PR checks |

**Not guaranteed:** immunity to prompt injection, semantic correctness from parsing, absence of regressions from passing tests, or formal safety from a container. For public or multi-tenant use, move untrusted execution to a **dedicated isolated runner/VM** behind a narrow API instead of giving the app worker Docker-host control.

---

## ⚖️ Engineering trade-offs

| Decision | Why | Cost |
|---|---|---|
| Python-only MVP | One validation + test path is easier to reason about | No other languages |
| Full-file replacement | Avoids applying ambiguous partial diffs | More tokens; large files may not fit |
| Pydantic contracts | Reject malformed output early | Valid schema ≠ correct code |
| BM25 + semantic | Exact terms + meaning | Still misses relevant files |
| Celery + Redis | Long workflows leave the HTTP request | Broker/worker ops and recovery logic |
| Deterministic validator | Testable, repeatable security checks | Only enforces implemented rules |
| Disposable workspace | Checkout is never patched directly | Docker host access remains a risk |
| Fixed pytest command | Predictable execution | Can't run project-specific setup |
| Human approval | Separates model confidence from authorization | Needs a person |
| Hash-bound publication | Approval can't silently cover a changed patch | Remote base can still move, so it's rechecked |

## 🗺️ Roadmap

- [ ] Resolve the test-edit policy contradiction; define test-only issue behavior
- [ ] Add a maintained `.env.example` with placeholders only
- [ ] Replace the worker's Docker-socket privilege with a dedicated sandbox runner
- [ ] Add repo-specific dependency/setup manifests via a safe allowlist
- [ ] Add language adapters only with parsing, validation and sandbox support
- [ ] Grow the retrieval benchmark across more repos and issue types
- [ ] Add authentication, authorization, rate limiting and secret management
- [ ] Verify live GitHub/Groq flows and publish reproducible, measured results

## 🤝 Contributing

- Keep existing architecture and contracts unless a change is justified
- Treat repository and issue text as **untrusted**
- Never let model output bypass deterministic validation
- Test both success paths **and** fail-closed behavior
- Don't claim a feature is complete based only on a prompt or documentation
- Keep secrets, local repos, embedding caches and workspaces out of version control

## 📄 License

Add the license that applies to this repository before distributing it. No license is inferred by this README.

---

<div align="center">

**🧠 Propose · ⚙️ Validate · 🐳 Test · 🧑‍💻 Authorize**

<sub>Built as a bounded, auditable approach to AI-assisted code repair.</sub>

</div>
