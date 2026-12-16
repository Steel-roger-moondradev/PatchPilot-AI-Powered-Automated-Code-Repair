# PatchPilot Deployment Runbook

## 1. Deployment overview

This document describes the current local deployment architecture and the recommended approach for an initial hosted deployment.

PatchPilot currently uses Docker Compose for its application services:

- **FastAPI:** HTTP API, workflow creation, status, results and approval endpoints.
- **Celery worker:** Executes asynchronous PatchPilot workflows.
- **Redis:** Celery broker and result backend.
- **PostgreSQL:** Persistent workflow state, artifacts and audit events. In the current local setup, PostgreSQL runs separately from the Compose project.
- **Docker sandbox:** The worker accesses the host Docker daemon through a mounted Docker socket to execute isolated repository tests.

The current local Compose project does not use a nested `sandbox-docker` service.

The current deployment is a local development/MVP setup. It is not a verified production deployment.

## 2. Current local architecture

The local application architecture is:

```mermaid
flowchart TD
    Browser[React Dashboard] --> API[FastAPI API]
    API --> DB[(External PostgreSQL)]
    API --> Redis[(Redis)]
    Redis --> Worker[Celery Worker]
    Worker --> Graph[LangGraph Workflow]
    Graph --> DB
    Worker --> Docker[Host Docker Daemon]
    Docker --> Sandbox[Disposable Sandbox Container]
    Graph --> GitHub[GitHub API]
    Graph --> Groq[Groq API]
```

### Compose services

| Service | Responsibility |
|---|---|
| `api` | FastAPI application |
| `worker` | Celery asynchronous workflow execution |
| `redis` | Celery broker and result backend |

PostgreSQL is provisioned and managed separately from this Compose project.

The worker uses the mounted host Docker socket to create and execute sandbox containers.

The current local configuration does not include a separate nested Docker daemon.

## 3. Recommended hosted topology

For an initial hosted deployment, use a dedicated Linux VM with Docker Engine and the Docker Compose plugin.

Recommended architecture:

- **Public ingress:** TLS reverse proxy such as Caddy or Nginx.
- **Application services:** FastAPI, Celery worker and Redis.
- **Database:** PostgreSQL on a private network or a managed PostgreSQL service.
- **Sandbox:** Docker execution through the worker's Docker daemon connection.
- **Frontend:** Static React/Vite build hosted separately or served through the reverse proxy.
- **Storage:** Durable PostgreSQL storage and persistent application data.

Do not expose PostgreSQL, Redis, the Celery worker or the Docker daemon to the public internet.

### Security consideration

Mounting `/var/run/docker.sock` gives the worker substantial control over the Docker host.

Use a dedicated VM without unrelated workloads. Restrict access to the VM and protect its Docker daemon.

This is an MVP isolation boundary, not a hardened multi-tenant execution environment.

For untrusted public repositories at scale, move sandbox execution to a dedicated isolated runner or remote execution service with a narrower interface.

## 4. Prerequisites

Required infrastructure:

- Linux VM with Docker Engine.
- Docker Compose plugin.
- Git.
- PostgreSQL instance accessible to the API and worker.
- Redis service.
- GitHub token with the required repository permissions.
- Groq API key and configured model.
- Domain and TLS reverse proxy for public access, if exposing the application.

The worker also requires:

- Access to the Docker daemon.
- Valid repository and workspace directories.
- Access to PostgreSQL and Redis.
- Sufficient disk, memory and CPU resources for sandbox execution.

## 5. Environment configuration

Create an environment file:

```bash
cp .env.example .env
```

Configure the values required by the application:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection URL |
| `GITHUB_TOKEN` | GitHub integration credential |
| `GROQ_API_KEY` | Groq provider credential |
| `GROQ_MODEL` | Configured LLM model |
| `REDIS_URL` | Redis connection URL |
| `CORS_ALLOWED_ORIGINS` | Allowed frontend origins |

Also configure repository, workspace and retrieval-storage paths according to the existing application settings.

### Database connection

The PostgreSQL URL must be reachable from both the API and worker containers.

For the current Windows Docker Desktop development environment, the application uses a host-reachable database address and a published PostgreSQL port.

For a Linux deployment, configure an address reachable from the Linux containers. This may be a private database hostname, managed PostgreSQL endpoint or explicitly configured host gateway.

Do not copy the Windows-specific database address into a Linux deployment without validating connectivity.

### Redis connection

When Redis is running in the same Compose network, use the Compose service name and internal port.

Example:

```text
redis://redis:6379/0
```

### Workspace paths

The current local configuration contains Windows/Docker Desktop-specific workspace path settings.

Before deploying on Linux:

1. Replace Windows-specific paths with valid Linux paths.
2. Confirm that the API and worker use the intended workspace directories.
3. Confirm that the Docker socket is mounted correctly.
4. Verify that the Docker daemon can access the worker-created workspace.
5. Execute a controlled sandbox test.

Do not assume that a valid path inside the worker container is automatically a valid host path for a Docker bind mount.

### Credential security

Keep credentials in a protected environment file or secret manager.

- Never commit `.env`.
- Do not print credentials in logs.
- Use the minimum required GitHub permissions.
- Rotate credentials if they have been exposed.
- Restrict access to deployment secrets.

## 6. Database provisioning

Provision PostgreSQL separately from the current application Compose project.

For local development, the PostgreSQL container is managed independently.

Verify its availability:

```powershell
docker exec patchpilot-test-db pg_isready -U patchpilot -d patchpilot_test
```

Verify the host-published port:

```powershell
Test-NetConnection localhost -Port 5433
```

These commands are specific to the current local Windows development setup.

For Linux deployment, use the appropriate PostgreSQL hostname, private address or managed database endpoint.

### Database migrations

Check the current migration:

```bash
docker compose exec api python -m alembic current
```

Apply migrations when required:

```bash
docker compose exec api python -m alembic upgrade head
```

Before running migrations against an existing deployment, take a database backup and verify the intended database URL.

The current Compose project does not automatically provision the external PostgreSQL instance.

## 7. Deployment procedure

### Step 1. Prepare the host

Install and verify:

- Docker Engine.
- Docker Compose plugin.
- Git.
- Required persistent storage directories.

Clone the repository and move into the project directory.

### Step 2. Configure environment

Create `.env` from `.env.example` and configure the application settings.

Verify that:

- PostgreSQL is running.
- The database URL is reachable from the containers.
- Redis is configured correctly.
- GitHub credentials are configured.
- Groq credentials and model are configured where needed.
- Repository and workspace paths are valid.
- The worker can access the Docker daemon.

### Step 3. Validate Compose configuration

```bash
docker compose config
```

Review the resolved configuration before starting services.

Do not share the resolved output publicly if it contains secrets.

### Step 4. Start application services

```bash
docker compose up --build -d
```

Inspect service status:

```bash
docker compose ps
```

The current Compose project starts FastAPI, the Celery worker and Redis.

PostgreSQL must be provisioned and started separately.

### Step 5. Inspect logs

```bash
docker compose logs --tail=100 api
docker compose logs --tail=100 worker
docker compose logs --tail=100 redis
```

For continuous logs:

```bash
docker compose logs -f api worker redis
```

Confirm that:

- FastAPI starts successfully.
- The API can connect to PostgreSQL.
- The worker connects to Redis.
- The Celery task is registered.
- The worker reaches its ready state.
- Docker sandbox execution is available.

## 8. Application verification

A successful API health check alone does not prove that the database, worker and sandbox are operational.

### API health

```bash
curl http://localhost:8000/health
```

### API documentation

```text
http://localhost:8000/docs
```

### Workflow history

```bash
curl "http://localhost:8000/api/v1/workflows?page=1&page_size=12"
```

### PostgreSQL migrations

```bash
docker compose exec api python -m alembic current
```

### Celery worker

```bash
docker compose logs --tail=100 worker
```

Verify that the worker is connected to Redis and ready to receive tasks.

### Docker sandbox

Verify Docker daemon availability from the worker environment and execute a controlled sandbox test.

The sandbox must execute repository tests without network access and must not fall back to host execution if Docker is unavailable.

## 9. End-to-end workflow verification

After verifying the application services, execute a controlled Python repository workflow.

1. Submit a supported GitHub issue.
2. Confirm that the API creates the workflow.
3. Confirm that the Celery worker receives the task.
4. Inspect the issue analysis.
5. Inspect repository retrieval and selected files.
6. Inspect the generated patch proposal.
7. Verify patch validation and deterministic diff generation.
8. Confirm that sandbox tests execute.
9. Inspect AI reviewer output.
10. Open the dashboard and inspect the workflow evidence.
11. Approve the exact validated patch hash.
12. Confirm that GitHub branch and pull request publication succeeds.

Verify the actual GitHub pull request URL.

A workflow reaching an internal state such as `approved` or `patch_ready` does not, by itself, prove that a human approval was completed or that a GitHub pull request was created.

## 10. Sandbox trust boundary

The Celery worker invokes Docker to execute repository tests in a disposable sandbox container.

The sandbox is configured with restrictions including:

- No network access.
- Read-only root filesystem.
- Non-root execution.
- Dropped Linux capabilities.
- No-new-privileges.
- Resource limits.
- Restricted workspace access.

The fixed test command is:

```bash
python -m pytest -q
```

The worker must not execute untrusted repository tests directly on the host if Docker is unavailable.

An unavailable Docker daemon must produce an infrastructure failure.

### Docker socket risk

The mounted Docker socket gives the worker significant control over the Docker host.

This means the sandbox container restrictions do not eliminate the trust implications of giving the worker Docker daemon access.

For a public multi-user service, use a dedicated isolated execution host, remote sandbox runner or another execution architecture with a narrower privilege boundary.

Do not treat the current MVP sandbox as a security certification.

## 11. Frontend deployment

Build the React/Vite frontend:

```bash
cd frontend
npm ci
npm run build
```

The build output is generated in:

```text
frontend/dist/
```

The frontend can be:

- Served through a reverse proxy.
- Hosted on a static hosting service.
- Served by an appropriate static web server.

For separately hosted frontend deployment:

1. Configure the frontend API base URL.
2. Configure backend CORS origins.
3. Ensure the frontend uses HTTPS.
4. Verify API access from the deployed frontend.
5. Confirm that workflow history and details load.

Do not assume that the local Vite proxy configuration automatically works in production.

## 12. Hosting constraints

The current worker requires:

- PostgreSQL access.
- Redis access.
- Repository and workspace storage.
- Docker daemon access.
- Permission to execute the configured sandbox workflow.

A split API/worker deployment is possible only if the worker can access the required services and data.

Do not deploy the current worker to a serverless environment that cannot provide Docker execution and workspace access.

The current MVP does not implement a hardened distributed repository-storage or multi-tenant sandbox architecture.

## 13. Monitoring and operational checks

Monitor:

- API availability.
- Celery worker readiness.
- Redis availability.
- PostgreSQL connectivity.
- Database disk usage.
- Workspace disk usage.
- Docker daemon availability.
- Sandbox execution failures.
- Task failures and retries.
- API and worker logs.
- Host CPU and memory usage.

Use the existing application metrics and observability configuration where available.

Do not report LLM token usage, per-stage provider latency or other metrics unless they are actually persisted and measured.

## 14. Backup and recovery

Before production use:

1. Configure automated PostgreSQL backups.
2. Store backups outside the application host.
3. Test database restoration.
4. Protect environment files and credentials.
5. Preserve required persistent application data.
6. Document how to restart the API and worker.
7. Document how to recover from failed deployments.
8. Verify that the worker can resume or safely fail pending tasks.

Redis task state is not a substitute for durable workflow state in PostgreSQL.

Do not remove persistent database or Redis volumes during routine application restarts.

For local development, use:

```bash
docker compose down
```

Avoid:

```bash
docker compose down -v
```

unless you intentionally want to remove Compose-managed persistent volumes.

The separately managed PostgreSQL container and its data must be handled independently.

## 15. Production readiness checklist

Before describing a hosted deployment as production-ready, verify:

- [ ] TLS and reverse proxy configuration.
- [ ] Firewall and private network restrictions.
- [ ] PostgreSQL backups.
- [ ] Tested database restoration.
- [ ] Persistent application data.
- [ ] Protected environment variables and provider credentials.
- [ ] API health monitoring.
- [ ] Celery worker monitoring.
- [ ] Redis availability and task failure handling.
- [ ] Docker sandbox execution.
- [ ] Restricted Docker daemon access.
- [ ] Disk, CPU and memory monitoring.
- [ ] Log retention.
- [ ] Controlled end-to-end GitHub pull request.
- [ ] Recovery procedure for failed deployments.
- [ ] Verified hosted frontend and API connectivity.

## 16. Deployment status

This document describes the current local deployment architecture and the recommended hosted deployment procedure.

The local Docker Compose application services have been tested. PostgreSQL connectivity and API workflow-history access have also been verified in the current development environment.

This does not establish a production deployment.

No external production host, public domain, TLS certificate, production backup, tested production restoration or live hosted deployment is claimed.

