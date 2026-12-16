# Phase 11 implementation notes

## Scope

This phase adds lightweight testing, evaluation documentation and observability.
It does not implement Phase 8 intelligent test selection or impact analysis.
The sandbox continues to run its existing fixed pytest command.

## Changes

- Added workflow-stage duration logs with `workflow_id` correlation.
- Added worker duration, retry count and failure-category logs.
- Recorded available Groq prompt/completion/total token counters as bounded
  workflow audit metadata. Prompt and response content are not recorded.
- Logged sandbox status and execution duration from workflow updates.
- Added a small `success_rate` metric helper with input validation.
- Added a mocked API-to-human-approval-to-PR publication integration test.
- Added opt-in Redis/Celery and real Docker sandbox integration smoke tests.
- Added Ruff and scoped Mypy configuration.
- Added GitHub Actions with PostgreSQL and Redis services, migration setup,
  sandbox image build, tests and static checks.

## Test execution modes

Default unit tests continue to use fakes for external services. PostgreSQL
integration tests require `TEST_DATABASE_URL`. Redis/Celery integration
requires `TEST_REDIS_URL`. Real Docker integration requires
`RUN_DOCKER_INTEGRATION=1` and the `patchpilot-sandbox:latest` image.

The CI workflow provisions the required services and enables both integration
smoke tests. GitHub/Groq live calls are not performed in CI.

## Verification boundary

The following checks have been executed successfully:

- Full backend test suite: **212 passed, 2 skipped, 0 failed**.
- Deployment security tests: **3 passed**.
- Retrieval tests: **32 passed**.
- Evaluation tests: **7 passed**.
- Ruff: all configured selected files passed.
- Mypy: no issues found in 2 configured source files.
- Docker isolation: the API has no Docker socket mount. Compose now routes sandbox container creation through a dedicated nested Docker daemon on the private service network; that daemon runs privileged and is not a hardened multi-tenant boundary.
- Retrieval benchmark: evaluated 23 manually labelled issues across 8 repositories using keyword, semantic and hybrid retrieval.

The retrieval benchmark reported:

| Strategy | Precision@5 | Recall@5 | MRR |
|---|---:|---:|---:|
| Keyword | 0.3304 | 0.7203 | 0.7717 |
| Semantic | 0.2957 | 0.6384 | 0.5884 |
| Hybrid | 0.3478 | 0.7362 | 0.7283 |

These are measurements on the current manually labelled benchmark, not production reliability claims.

GitHub Actions execution has not yet been verified. Live GitHub and Groq execution is also not established by mocked tests. Production reliability and real-world repair success rates are not claimed.

## Python runtime compatibility

Local development and CI target Python 3.14. The existing API and sandbox
Docker images remain on Python 3.12 to avoid changing the previously
implemented container runtime. The pinned PyTorch and development-tool
versions support the local Python 3.14 environment. Requirements select
PyTorch 2.7.1 in the Python 3.12 containers and PyTorch 2.10.0 in Python
3.14 local development and CI.
