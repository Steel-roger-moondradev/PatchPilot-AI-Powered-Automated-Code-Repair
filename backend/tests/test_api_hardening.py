"""Offline tests for the asynchronous workflow API lifecycle."""

from unittest.mock import Mock

from fastapi.testclient import TestClient

from app.api.workflows import get_persistence_service, get_pull_request_service
from app.config import Settings, get_settings
from app.main import app
from app.services.persistence import PersistenceService
from app.schemas.workflow import WorkflowStatus
from app.schemas.patch import FileChange, PatchProposal
from app.tools.patch_validator import proposal_hash
from app.services.pull_requests import PullRequestResult, PullRequestService
from app.workers.workflow_tasks import execute_workflow


def configured_client(database_url):
    settings = Settings(database_url=database_url)

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_persistence_service] = lambda: PersistenceService(
        settings
    )


def test_create_poll_and_idempotent_replay(postgres_test_db, monkeypatch):
    configured_client(postgres_test_db)

    mock_apply_async = Mock()
    monkeypatch.setattr(
        execute_workflow,
        "apply_async",
        mock_apply_async,
    )

    try:
        with TestClient(app) as client:
            payload = {
                "issue_url": "https://github.com/octo/repo/issues/42",
                "idempotency_key": "request-1",
            }

            first = client.post(
                "/api/v1/workflows",
                json=payload,
                headers={"X-Request-ID": "req-1"},
            )

            second = client.post(
                "/api/v1/workflows",
                json=payload,
            )

            workflow_id = first.json()["workflow_id"]

            polled = client.get(f"/api/v1/workflows/{workflow_id}")

            listed = client.get("/api/v1/workflows?page=1&page_size=10")

    finally:
        app.dependency_overrides.clear()

    assert first.status_code == 202
    assert first.headers["X-Request-ID"] == "req-1"
    assert first.json()["status"] == "queued"
    assert first.json()["celery_task_id"] is not None

    assert second.status_code == 202
    assert second.json()["workflow_id"] == workflow_id
    assert second.json()["errors"] == ["idempotent_replay"]

    assert mock_apply_async.call_count == 1

    polled_data = polled.json()
    assert polled.status_code == 200
    assert polled_data["workflow_id"] == workflow_id
    assert polled_data["status"] == "queued"

    assert listed.status_code == 200
    assert listed.json()["total"] == 1


def test_unknown_workflow_and_invalid_pagination_are_safe_errors(
    postgres_test_db,
):
    configured_client(postgres_test_db)

    try:
        with TestClient(app) as client:
            unknown = client.get("/api/v1/workflows/does-not-exist")

            invalid_page = client.get("/api/v1/workflows?page=0")

    finally:
        app.dependency_overrides.clear()

    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "unknown workflow ID"}

    assert invalid_page.status_code == 422
    assert "page must be positive" in invalid_page.json()["detail"]


def test_oversized_request_is_rejected_before_route_execution():
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/workflows",
            content="x" * 70000,
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 413
    assert response.json() == {"detail": "request body too large"}


class EndToEndFakeWriter:
    """Fake only the external GitHub write; keep API and PostgreSQL real."""

    def __init__(self):
        self.calls = []

    def publish(self, **kwargs):
        self.calls.append(kwargs)
        return PullRequestResult(
            branch=kwargs["branch"],
            number=42,
            url="https://github.com/octo/repo/pull/42",
        )


def test_issue_request_to_human_approved_pr_flow(
    postgres_test_db, tmp_path, monkeypatch
):
    """Exercise API enqueue, persisted evidence, approval and PR publication."""
    repository_root = tmp_path / "repositories"
    repository = repository_root / "octo" / "repo"
    repository.mkdir(parents=True)
    (repository / "main.py").write_text("value = 1\n", encoding="utf-8")

    settings = Settings(
        database_url=postgres_test_db,
        repository_root=str(repository_root),
    )
    store = PersistenceService(settings)
    writer = EndToEndFakeWriter()
    publication = PullRequestService(store, writer, settings=settings)

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_persistence_service] = lambda: store
    app.dependency_overrides[get_pull_request_service] = lambda: publication
    mock_apply_async = Mock()
    monkeypatch.setattr(execute_workflow, "apply_async", mock_apply_async)

    try:
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/workflows",
                json={
                    "issue_url": "https://github.com/octo/repo/issues/42",
                    "idempotency_key": "e2e-issue-42",
                },
            )
            assert created.status_code == 202
            workflow_id = created.json()["workflow_id"]
            assert mock_apply_async.call_count == 1

            # Simulate the completed worker's durable artifacts. Agent and
            # sandbox execution are independently covered by their own tests.
            proposal = PatchProposal(
                summary="Fix value",
                assumptions=[],
                risks=[],
                tests_to_add=[],
                changes=[
                    FileChange(
                        path="main.py",
                        operation="modify",
                        rationale="Update the value",
                        original_content="value = 1\n",
                        updated_content="value = 2\n",
                    )
                ],
            )
            patch_hash = proposal_hash(proposal)
            store.update_status(workflow_id, WorkflowStatus.RUNNING)
            store.update_status(
                workflow_id, WorkflowStatus.PATCH_READY, patch_hash=patch_hash
            )
            store.save_artifact(
                workflow_id, "proposal", proposal.model_dump(), patch_hash=patch_hash
            )
            store.save_artifact(
                workflow_id,
                "validation",
                {"valid": True, "patch_hash": patch_hash},
                patch_hash=patch_hash,
            )
            store.save_artifact(
                workflow_id,
                "diff",
                {"patch_hash": patch_hash, "diff_text": "reviewable diff"},
                patch_hash=patch_hash,
            )
            store.save_artifact(
                workflow_id,
                "sandbox_result",
                {"status": "passed", "exit_code": 0},
                patch_hash=patch_hash,
            )
            store.save_artifact(
                workflow_id,
                "review",
                {"verdict": "approved", "summary": "safe"},
                patch_hash=patch_hash,
            )

            approved = client.post(
                f"/api/v1/workflows/{workflow_id}/approve",
                json={
                    "workflow_id": workflow_id,
                    "expected_patch_hash": patch_hash,
                },
            )
            polled = client.get(f"/api/v1/workflows/{workflow_id}")

    finally:
        app.dependency_overrides.clear()

    assert approved.status_code == 200
    assert approved.json()["url"] == "https://github.com/octo/repo/pull/42"
    assert len(writer.calls) == 1
    assert polled.json()["status"] == "pr_created"
    assert polled.json()["human_decision"]["decision"] == "approved"
