# Phase 9 — AI Review and Human Approval

## What changed

- Reviewer context now includes issue acceptance criteria, proposal risks, generated diff, relevant source files, deterministic validation, sandbox output, repair-attempt count, and up to five previous reviewer results.
- `running -> needs_human_review` is a valid workflow transition.
- Worker persistence writes final proposal, validation, diff, sandbox, and review artifacts with the same patch hash.
- Approval verifies the workflow hash, artifact-row hashes, canonical proposal hash, diff and validation hashes, successful deterministic validation, successful sandbox result, reviewer verdict, and fresh repository validation.
- AI `needs_human_review` is eligible for explicit human approval; `needs_changes` and `rejected` are not.
- Human approve/reject decisions are immutable PostgreSQL records bound to a patch hash and are also written to the audit log.
- Approval records the decision before attempting GitHub publication. A failed publication can be retried with the same approval; a different decision cannot overwrite it.
- Dashboard shows issue analysis/criteria, source context, changed files/diff, validation, sandbox output, reviewer concerns/evidence, and approve/reject actions.

## Database migration

Apply the new migration before running the API or tests:

```powershell
docker compose exec api alembic upgrade head
```

Migration: `c92d4e8a1f30_add_human_review_decisions.py`.

## Verification

```powershell
docker compose exec api pytest backend/tests/test_reviewer.py backend/tests/test_workflow.py -v
docker compose exec api pytest backend/tests/test_persistence.py backend/tests/test_pull_requests.py -v
```

Build the dashboard from `frontend` after dependencies are installed:

```powershell
cd frontend
npm ci
npm run build
```

## API decisions

- `POST /api/v1/workflows/{workflow_id}/approve` — persist human approval, then publish the PR.
- `POST /api/v1/workflows/{workflow_id}/reject` — persist human rejection and mark the workflow rejected; does not publish.
- `GET /api/v1/workflows/{workflow_id}` — includes `human_decision` when one exists.

Both decision requests require `workflow_id` and `expected_patch_hash`; optional `comment` is limited to 2,000 characters. One decision is allowed per workflow patch.
