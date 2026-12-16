"""PostgreSQL tests for restart-safe workflow persistence."""

import pytest

from app.config import Settings
from app.schemas.workflow import WorkflowStatus
from app.services.persistence import PersistenceError, PersistenceService


def service(database_url):
    return PersistenceService(Settings(database_url=database_url))


def test_create_retrieve_and_recreate_service_preserves_history(postgres_test_db):
    first = service(postgres_test_db)
    first.create_run("wf-1", "octo", "repo", 42)
    first.update_status("wf-1", WorkflowStatus.RUNNING)
    first.save_artifact("wf-1", "proposal", {"summary": "safe", "api_key": "secret"})
    first.append_audit_event("wf-1", "test", {"stage": "sandbox"})

    second = service(postgres_test_db)
    result = second.get_run("wf-1")

    assert result["status"] == "running"
    assert result["artifacts"][0]["payload"]["summary"] == "safe"
    assert result["artifacts"][0]["payload"]["api_key"] == "[REDACTED]"
    assert result["audit_events"][0]["event_type"] == "workflow_created"


def test_artifacts_are_tied_to_patch_hash_and_unknown_workflow_fails(postgres_test_db):
    store = service(postgres_test_db)
    store.create_run("wf-1", "octo", "repo", 1)
    store.save_artifact("wf-1", "diff", {"diff_text": "bounded"}, patch_hash="abc")

    assert store.get_run("wf-1")["artifacts"][0]["patch_hash"] == "abc"
    with pytest.raises(PersistenceError, match="unknown workflow"):
        store.save_artifact("missing", "diff", {})


def test_illegal_transition_and_pagination_validation(postgres_test_db):
    store = service(postgres_test_db)
    store.create_run("wf-1", "octo", "repo", 1)
    store.update_status("wf-1", WorkflowStatus.RUNNING)
    with pytest.raises(PersistenceError):
        store.update_status("wf-1", WorkflowStatus.APPROVED)
    with pytest.raises(PersistenceError):
        store.list_runs(page=0)


def test_list_pagination(postgres_test_db):
    store = service(postgres_test_db)
    for index in range(3):
        store.create_run(f"wf-{index}", "octo", "repo", index + 1)

    result = store.list_runs(page=2, page_size=2)

    assert result["total"] == 3
    assert len(result["items"]) == 1


def test_celery_task_id_and_atomic_claim_are_persisted(postgres_test_db):
    store = service(postgres_test_db)
    store.create_run("wf-celery", "octo", "repo", 42)
    store.set_celery_task_id("wf-celery", "celery-task-1")

    assert store.get_run("wf-celery")["celery_task_id"] == "celery-task-1"
    assert store.claim_run("wf-celery") is True
    assert store.claim_run("wf-celery") is False
    assert store.get_run("wf-celery")["status"] == "running"


def test_failed_submission_can_be_marked_terminal(postgres_test_db):
    store = service(postgres_test_db)
    store.create_run("wf-submit-fail", "octo", "repo", 42)
    store.mark_failed("wf-submit-fail", "task_submission_failed")

    assert store.get_run("wf-submit-fail")["status"] == "failed"


def test_human_decision_is_immutable_and_bound_to_patch(postgres_test_db):
    store = service(postgres_test_db)
    store.create_run("wf-decision", "octo", "repo", 7)
    store.update_status("wf-decision", WorkflowStatus.RUNNING)
    store.update_status("wf-decision", WorkflowStatus.PATCH_READY, patch_hash="a" * 64)
    decision = store.record_human_decision(
        "wf-decision", "approved", "a" * 64, "looks good"
    )
    assert decision["decision"] == "approved"
    assert store.get_run("wf-decision")["human_decision"]["comment"] == "looks good"
    with pytest.raises(PersistenceError, match="different human decision"):
        store.record_human_decision("wf-decision", "rejected", "a" * 64)
    with pytest.raises(PersistenceError, match="stale"):
        store.record_human_decision("wf-decision", "approved", "b" * 64)
