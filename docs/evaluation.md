# PatchPilot Evaluation

## 1. Evaluation overview

PatchPilot uses automated tests and repeatable evaluation fixtures to assess workflow correctness, retrieval quality, patch validation and safe failure behavior.

The repeatable fixture corpus is located at:

`backend/tests/fixtures/evaluation/`

Each fixture contains:

- `issue.json`: Input issue information.
- Synthetic Python source files: Repository content used during evaluation.
- `expected.json`: Expected workflow outcome.

Fixtures contain no real repositories, credentials or private data.

The evaluation test measures:

- Fixture coverage.
- Expected terminal-state agreement.
- Patch-validation rejection rate.
- Proposal schema validity.
- Safe-failure count.
- End-to-end fixture execution time.

The full unit suite separately covers retrieval, sandbox behavior, repair success, reviewer decisions, approval gates, stale hashes, idempotency, URL validation, traversal, symlink handling, oversized requests, provider errors and malformed model output.

These measurements are local test results, not production reliability claims.

Live GitHub, Groq and Docker execution remains unverified unless explicitly run with controlled credentials and infrastructure.

## 2. Fixture evaluation metrics

The following definitions are used when reporting fixture evaluation results:

- **Fixture coverage** = fixtures executed / total available fixtures.
- **Terminal-state agreement** = fixtures matching their expected terminal state / fixtures executed.
- **Patch-validation rejection rate** = rejected proposals / proposals evaluated by the patch validator.
- **Proposal schema validity** = schema-valid proposals / proposals evaluated.
- **Safe-failure count** = number of fixtures that correctly fail closed for unsafe or unsupported conditions.
- **Execution time** = elapsed time for the complete fixture evaluation run.

Report the numerator and denominator alongside percentages.

Do not count unexecuted fixtures as successful. Distinguish failures caused by application behavior from infrastructure failures.

## 3. Phase 11 evaluation methodology

### 3.1 Retrieval benchmark

The retrieval benchmark dataset is:

`backend/evaluation/retrieval_dataset.json`

It currently contains 23 manually labelled issue queries. Each query identifies the expected relevant repository files.

Run the benchmark only after the required repositories have been cloned under the configured repository root:

```powershell
$env:PYTHONPATH = "backend"
python -m evaluation.benchmark
```

The benchmark builds an in-memory index for each repository and compares three retrieval strategies:

- **Keyword:** BM25-only retrieval (`lexical_weight=1.0`).
- **Semantic:** Embedding similarity retrieval.
- **Hybrid:** Weighted lexical/semantic retrieval (`0.4` lexical / `0.6` semantic).

For each issue, results are deduplicated to file paths before calculating the metrics.

#### Retrieval metrics

**Precision@5**

Relevant retrieved files in the top five divided by five.

\[
Precision@5 = \frac{\text{Relevant files in top 5}}{5}
\]

**Recall@5**

Relevant retrieved files in the top five divided by all labelled relevant files.

\[
Recall@5 =
\frac{\text{Relevant files in top 5}}
{\text{Total labelled relevant files}}
\]

**Reciprocal rank**

The reciprocal of the rank of the first relevant retrieved file. It is zero when no relevant file is retrieved.

\[
RR = \frac{1}{rank_{\text{first relevant}}}
\]

**Mean Reciprocal Rank (MRR)**

The mean reciprocal rank across all evaluated issue queries.

\[
MRR = \frac{1}{N}\sum_{i=1}^{N} RR_i
\]

The benchmark also records retrieval latency.

### 3.2 Previously recorded retrieval results

The following results were recorded during an earlier evaluation using 23 manually labelled issue queries.

| Metric | Keyword | Semantic | Hybrid |
|---|---:|---:|---:|
| Precision@5 | 33.04% | 29.57% | 34.78% |
| Recall@5 | 72.03% | 63.84% | 73.62% |
| MRR | 0.7717 | 0.5884 | 0.7283 |

Hybrid retrieval achieved the highest Precision@5 and Recall@5 in this evaluation.

Keyword retrieval achieved the highest MRR.

These results are specific to the dataset, repository snapshots and evaluation environment used. They should not be interpreted as universal relevance measurements or production performance guarantees.

### 3.3 Retrieval latency reporting

Compare retrieval strategies using the same:

- Evaluation dataset.
- Repository snapshots.
- Embedding model.
- Machine and hardware conditions.
- Measurement boundaries.

Where sufficient observations are available, report median and P95 retrieval latency alongside relevance metrics.

Keep indexing time separate from query-time retrieval latency. Do not compare measurements collected using different measurement boundaries or hardware conditions.

The manually labelled relevant-file lists are a small curated benchmark, not universal relevance ground truth.

## 4. Repair workflow quality rates

Use consistent numerator and denominator definitions when reporting workflow quality.

- **Patch validation pass rate** = valid proposals / proposals evaluated.
- **Sandbox pass rate** = sandbox runs with `passed` status / sandbox runs started.
- **Issue-to-PR success rate** = workflows with a successfully created PR / workflows that reached the PR-publication attempt.

Report the numerator and denominator beside each percentage.

Do not count skipped, unattempted or infrastructure-blocked runs as successful.

Keep unit test fakes separate from real Docker and GitHub measurements.

A GitHub PR success rate requires controlled runs with real GitHub credentials. It must not be inferred from mocked publication tests.

## 5. Test layers

PatchPilot uses separate test layers to validate application behavior and infrastructure integration.

### 5.1 Default automated tests

Default automated tests use fakes for external APIs and Docker where possible.

They cover application logic, validation, retrieval, workflow transitions, reviewer decisions, approval gates and failure handling.

### 5.2 PostgreSQL integration tests

PostgreSQL tests use:

`TEST_DATABASE_URL`

Tests require a dedicated test database.

### 5.3 Redis and Celery integration tests

Redis/Celery integration uses:

`TEST_REDIS_URL`

These tests require a real Redis broker.

### 5.4 Docker integration tests

Docker integration is opt-in through:

`RUN_DOCKER_INTEGRATION=1`

The tests require:

`patchpilot-sandbox:latest`

The Docker daemon must be accessible to the test process.

### 5.5 External provider tests

Live GitHub and Groq calls are not part of CI.

External integrations must be tested separately with controlled credentials and infrastructure.

## 6. Continuous integration

GitHub Actions runs the workflow defined in:

`.github/workflows/ci.yml`

The workflow contains two jobs.

### 6.1 Backend tests

The backend CI job runs on `ubuntu-latest` and provisions:

- PostgreSQL 16 service container.
- Redis 7 Alpine service container.

It configures:

- Python 3.14.
- CPU-only PyTorch installation.
- Application and development dependencies.
- PostgreSQL database connection.
- Redis broker and test connection.
- `RUN_DOCKER_INTEGRATION=1`.
- `PYTHONPATH=backend`.

The backend job performs the following steps:

1. Checks out the repository.
2. Sets up Python.
3. Installs CPU-only PyTorch.
4. Installs project and development dependencies.
5. Applies Alembic database migrations.
6. Builds `patchpilot-sandbox:latest` from `backend/sandbox/Dockerfile`.
7. Runs `python -m pytest backend/tests -v --junitxml=test-results.xml`.
8. Runs Ruff on the configured backend file list.
9. Runs Mypy.
10. Uploads the JUnit test report as a workflow artifact.

Docker integration is enabled in the CI environment. Successful execution still depends on the relevant integration tests and Docker operations completing successfully.

### 6.2 Frontend build

The frontend CI job runs on `ubuntu-latest`.

It performs:

1. Checks out the repository.
2. Sets up Node.js 22.
3. Installs frontend dependencies using `npm ci`.
4. Builds the React dashboard using `npm run build`.

This verifies that the frontend dependencies install and the production build completes.

### 6.3 CI limitations

CI validates the configured automated test suite and build pipeline.

It does not establish:

- Production reliability.
- Security certification.
- Live GitHub integration reliability.
- Live Groq provider behavior.
- Hosted deployment availability.
- Real-world repair success rates.

Passing CI should be treated as evidence that the configured automated checks passed, not proof of production readiness.

## 7. Reproducibility requirements

For meaningful comparisons between evaluation runs, record:

- Git commit or repository revision.
- Evaluation dataset version.
- Repository snapshots.
- Python version.
- Embedding model name and version.
- Retrieval strategy and weights.
- Machine and hardware configuration.
- Test command and environment variables.
- Number of executed fixtures and queries.
- Metric numerators and denominators.
- Retrieval latency measurement boundaries.

Do not combine measurements from different configurations without explicitly identifying the differences.

## 8. Reporting and interpretation

Evaluation results should distinguish between:

1. **Unit test results:** Application logic verified using controlled test inputs and fakes.
2. **Integration test results:** Interactions verified against actual PostgreSQL, Redis or Docker services.
3. **Retrieval benchmark results:** Relevance measurements against manually labelled repository files.
4. **Live integration results:** Controlled execution using real GitHub, Groq and deployment infrastructure.

A successful result in one category does not imply success in the others.

All reported percentages should include their numerator, denominator and evaluation conditions wherever applicable.

PatchPilot is an MVP. Evaluation results should demonstrate engineering correctness and measured behavior without implying production-grade autonomous repair capability.