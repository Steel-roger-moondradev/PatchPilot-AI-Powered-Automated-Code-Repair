"""Celery worker task behavior without a live broker or database."""

from types import SimpleNamespace

import pytest

import app.workers.workflow_tasks as tasks


class FakeEngine:
    def dispose(self):
        pass


class FakePersistence:
    def __init__(self, *, claim=True, status="running", task_id="task-1"):
        self.engine = FakeEngine()
        self.claim_result = claim
        self.status = status
        self.task_id = task_id
        self.failed = []
        self.released = []

    def claim_run(self, workflow_id, task_id):
        return self.claim_result

    def get_run(self, workflow_id):
        return {"status": self.status, "celery_task_id": self.task_id}

    def mark_failed(self, workflow_id, reason):
        self.failed.append((workflow_id, reason))

    def release_for_retry(self, workflow_id):
        self.released.append(workflow_id)


def test_worker_executes_workflow_once(monkeypatch):
    store = FakePersistence()
    monkeypatch.setattr(tasks, "PersistenceService", lambda settings: store)
    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: SimpleNamespace(celery_task_max_retries=2),
    )

    async def fake_execute(workflow_id, owner, repo, issue_number):
        return {"workflow_id": workflow_id, "status": "patch_ready"}

    monkeypatch.setattr(tasks, "_execute", fake_execute)

    result = tasks.execute_workflow.run("wf-1", "octo", "repo", 42)

    assert result == {"workflow_id": "wf-1", "status": "patch_ready"}
    assert store.failed == []


def test_worker_marks_unexpected_exception_failed(monkeypatch):
    store = FakePersistence()
    monkeypatch.setattr(tasks, "PersistenceService", lambda settings: store)
    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: SimpleNamespace(celery_task_max_retries=2),
    )

    async def fail_execution(*args):
        raise RuntimeError("unexpected worker failure")

    monkeypatch.setattr(tasks, "_execute", fail_execution)

    with pytest.raises(RuntimeError, match="unexpected worker failure"):
        tasks.execute_workflow.run("wf-2", "octo", "repo", 42)

    assert store.failed == [("wf-2", "worker_execution_error")]


def test_duplicate_delivery_does_not_execute_graph(monkeypatch):
    store = FakePersistence(claim=False, status="patch_ready")
    monkeypatch.setattr(tasks, "PersistenceService", lambda settings: store)
    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: SimpleNamespace(celery_task_max_retries=2),
    )

    def unexpected_execution(*args):
        pytest.fail("a duplicate delivery must not execute the graph")

    monkeypatch.setattr(tasks, "_execute", unexpected_execution)

    result = tasks.execute_workflow.run("wf-3", "octo", "repo", 42)

    assert result["status"] == "already_claimed"
