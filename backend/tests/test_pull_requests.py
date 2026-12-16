"""Offline tests for exact-hash approval and PR publication."""

import base64

import httpx
import json
import pytest

from app.config import Settings
from app.schemas.workflow import WorkflowStatus
from app.schemas.patch import PatchProposal
from app.tools.patch_validator import proposal_hash
from app.services.persistence import PersistenceError, PersistenceService
from app.services.pull_requests import (
    ApprovalRequest,
    PullRequestResult,
    PullRequestService,
    _safe_github_detail,
    _validated_changes,
    _decode_github_file_content,
)


class FakeWriter:
    def __init__(self):
        self.calls = []

    def publish(self, **kwargs):
        self.calls.append(kwargs)
        assert kwargs["branch"] != kwargs["base_branch"]
        assert all(item["path"].endswith(".py") for item in kwargs["changes"])

        return PullRequestResult(
            branch=kwargs["branch"],
            number=7,
            url="https://github.com/octo/repo/pull/7",
        )


def create_test_settings(tmp_path):
    """Create an isolated repository for publication revalidation."""

    repository_root = tmp_path / "repositories"
    repository_path = repository_root / "octo" / "repo"

    repository_path.mkdir(parents=True, exist_ok=True)

    (repository_path / "main.py").write_text(
        "old\n",
        encoding="utf-8",
    )

    return Settings(
        database_url="postgresql+psycopg://test:test@localhost/test",
        repository_root=str(repository_root),
    )


def setup_store(database_url, workflow_id="wf-1"):
    store = PersistenceService(Settings(database_url=database_url))

    store.create_run(workflow_id, "octo", "repo", 42)
    store.update_status(workflow_id, WorkflowStatus.RUNNING)

    proposal = {
        "summary": "Fix",
        "assumptions": [],
        "risks": [],
        "tests_to_add": [],
        "changes": [
            {
                "path": "main.py",
                "operation": "modify",
                "rationale": "Fix the behavior",
                "original_content": "old\n",
                "updated_content": "new_value = 1\n",
            }
        ],
    }

    patch = proposal_hash(PatchProposal.model_validate(proposal))

    store.update_status(
        workflow_id,
        WorkflowStatus.PATCH_READY,
        patch_hash=patch,
    )

    store.save_artifact(workflow_id, "proposal", proposal, patch_hash=patch)

    store.save_artifact(
        workflow_id,
        "validation",
        {"valid": True, "patch_hash": patch},
        patch_hash=patch,
    )

    store.save_artifact(
        workflow_id,
        "diff",
        {"patch_hash": patch, "diff_text": "diff"},
        patch_hash=patch,
    )

    store.save_artifact(
        workflow_id,
        "sandbox_result",
        {"status": "passed", "exit_code": 0, "test_summary": "passed"},
        patch_hash=patch,
    )

    store.save_artifact(
        workflow_id,
        "review",
        {"verdict": "approved", "summary": "safe"},
        patch_hash=patch,
    )

    return store


def test_exact_hash_approval_publishes_and_is_idempotent(postgres_test_db, tmp_path):
    store = setup_store(postgres_test_db, workflow_id="wf-2")
    writer = FakeWriter()
    settings = create_test_settings(tmp_path)

    service = PullRequestService(
        store,
        writer,
        settings=settings,
    )

    approval = ApprovalRequest(
        workflow_id="wf-2",
        expected_patch_hash=store.get_run("wf-2")["patch_hash"],
    )

    first = service.approve_and_publish(approval)
    second = service.approve_and_publish(approval)

    assert first == second
    assert len(writer.calls) == 1
    assert store.get_run("wf-2")["status"] == "pr_created"

    decision = store.get_run("wf-2")["human_decision"]

    assert decision["decision"] == "approved"
    assert decision["patch_hash"] == approval.expected_patch_hash


@pytest.mark.parametrize(
    "approval_hash, message",
    [
        ("b" * 64, "stale"),
        ("", "String should have at least 64 characters"),
    ],
)
def test_missing_or_stale_approval_is_rejected(
    postgres_test_db, tmp_path, approval_hash, message
):
    store = setup_store(postgres_test_db)
    writer = FakeWriter()
    settings = create_test_settings(tmp_path)

    service = PullRequestService(
        store,
        writer,
        settings=settings,
    )

    if approval_hash:
        with pytest.raises(PersistenceError, match="stale"):
            service.approve_and_publish(
                ApprovalRequest(
                    workflow_id="wf-1",
                    expected_patch_hash=approval_hash,
                )
            )
    else:
        with pytest.raises(ValueError, match=message):
            ApprovalRequest(
                workflow_id="wf-1",
                expected_patch_hash=approval_hash,
            )


def test_failed_sandbox_and_test_path_cannot_publish(postgres_test_db, tmp_path):
    settings = create_test_settings(tmp_path)

    # A failed sandbox must prevent publication.
    store = setup_store(postgres_test_db)

    store.save_artifact(
        "wf-1",
        "sandbox_result",
        {"status": "failed", "exit_code": 1},
        patch_hash=store.get_run("wf-1")["patch_hash"],
    )

    with pytest.raises(PersistenceError, match="sandbox"):
        PullRequestService(
            store,
            FakeWriter(),
            settings=settings,
        ).approve_and_publish(
            ApprovalRequest(
                workflow_id="wf-1",
                expected_patch_hash=store.get_run("wf-1")["patch_hash"],
            )
        )

    # A protected test path must be rejected.
    store = setup_store(postgres_test_db, workflow_id="wf-2")

    unsafe_proposal = {
        "summary": "Unsafe change",
        "assumptions": [],
        "risks": [],
        "tests_to_add": [],
        "changes": [
            {
                "path": "tests/test_main.py",
                "operation": "create",
                "rationale": "Attempt to modify a protected test path",
                "original_content": None,
                "updated_content": "value = 1\n",
            }
        ],
    }

    unsafe_hash = proposal_hash(PatchProposal.model_validate(unsafe_proposal))

    store.update_status(
        "wf-2",
        WorkflowStatus.PATCH_READY,
        patch_hash=unsafe_hash,
    )

    store.save_artifact(
        "wf-2",
        "proposal",
        unsafe_proposal,
        patch_hash=unsafe_hash,
    )

    store.save_artifact(
        "wf-2",
        "validation",
        {"valid": True, "patch_hash": unsafe_hash},
        patch_hash=unsafe_hash,
    )

    store.save_artifact(
        "wf-2",
        "diff",
        {"patch_hash": unsafe_hash, "diff_text": "diff"},
        patch_hash=unsafe_hash,
    )

    store.save_artifact(
        "wf-2",
        "sandbox_result",
        {"status": "passed"},
        patch_hash=unsafe_hash,
    )

    store.save_artifact(
        "wf-2",
        "review",
        {"verdict": "approved"},
        patch_hash=unsafe_hash,
    )

    with pytest.raises(PersistenceError, match="path"):
        PullRequestService(
            store,
            FakeWriter(),
            settings=settings,
        ).approve_and_publish(
            ApprovalRequest(
                workflow_id="wf-2",
                expected_patch_hash=unsafe_hash,
            )
        )


def test_github_forbidden_detail_is_safe_and_preserved():
    response = httpx.Response(
        403,
        json={"message": "Resource not accessible by personal access token"},
    )

    assert (
        _safe_github_detail(response)
        == "Resource not accessible by personal access token"
    )


def test_publication_changes_preserve_operation_and_source_evidence():
    changes = _validated_changes(
        {
            "changes": [
                {
                    "path": "src/main.py",
                    "operation": "modify",
                    "original_content": "old\n",
                    "updated_content": "new_value = 1\n",
                }
            ]
        }
    )

    assert changes[0]["operation"] == "modify"
    assert changes[0]["original_content"] == "old\n"


def test_publication_rejects_case_variant_protected_paths():
    with pytest.raises(PersistenceError, match="invalid publication path"):
        _validated_changes(
            {
                "changes": [
                    {
                        "path": "Tests/test_main.py",
                        "operation": "create",
                        "original_content": None,
                        "updated_content": "value = 1\n",
                    }
                ]
            }
        )


def test_github_file_content_is_decoded_and_newlines_normalized():
    encoded = base64.b64encode(b"value = 1\r\n").decode("ascii")

    assert (
        _decode_github_file_content(
            {"content": encoded},
            "src/main.py",
        )
        == "value = 1\n"
    )


def test_human_can_approve_ai_uncertain_review(postgres_test_db, tmp_path):
    store = setup_store(postgres_test_db, workflow_id="wf-human")
    patch_hash = store.get_run("wf-human")["patch_hash"]

    store.save_artifact(
        "wf-human",
        "review",
        {
            "verdict": "needs_human_review",
            "summary": "AI reviewer is uncertain",
        },
        patch_hash=patch_hash,
    )

    store.update_status(
        "wf-human",
        WorkflowStatus.NEEDS_HUMAN_REVIEW,
    )

    writer = FakeWriter()

    service = PullRequestService(
        store,
        writer,
        settings=create_test_settings(tmp_path),
    )

    result = service.approve_and_publish(
        ApprovalRequest(
            workflow_id="wf-human",
            expected_patch_hash=patch_hash,
            comment="Reviewed diff and tests",
        )
    )

    assert result.number == 7
    assert len(writer.calls) == 1

    decision = store.get_run("wf-human")["human_decision"]

    assert decision["decision"] == "approved"
    assert decision["comment"] == "Reviewed diff and tests"


def test_human_rejection_is_persisted_without_publication(postgres_test_db, tmp_path):
    store = setup_store(postgres_test_db, workflow_id="wf-reject")
    patch_hash = store.get_run("wf-reject")["patch_hash"]

    store.save_artifact(
        "wf-reject",
        "review",
        {
            "verdict": "needs_human_review",
            "summary": "Needs human judgment",
        },
        patch_hash=patch_hash,
    )

    store.update_status(
        "wf-reject",
        WorkflowStatus.NEEDS_HUMAN_REVIEW,
    )

    writer = FakeWriter()

    service = PullRequestService(
        store,
        writer,
        settings=create_test_settings(tmp_path),
    )

    decision = service.reject(
        ApprovalRequest(
            workflow_id="wf-reject",
            expected_patch_hash=patch_hash,
            comment="Does not meet expected behavior",
        )
    )

    assert decision["decision"] == "rejected"
    assert store.get_run("wf-reject")["status"] == "rejected"
    assert writer.calls == []


def test_failed_deterministic_validation_cannot_be_approved(postgres_test_db, tmp_path):
    store = setup_store(postgres_test_db, workflow_id="wf-invalid")
    patch_hash = store.get_run("wf-invalid")["patch_hash"]

    store.save_artifact(
        "wf-invalid",
        "validation",
        {
            "valid": False,
            "patch_hash": patch_hash,
            "errors": ["source mismatch"],
        },
        patch_hash=patch_hash,
    )

    service = PullRequestService(
        store,
        FakeWriter(),
        settings=create_test_settings(tmp_path),
    )

    with pytest.raises(PersistenceError, match="validation"):
        service.approve_and_publish(
            ApprovalRequest(
                workflow_id="wf-invalid",
                expected_patch_hash=patch_hash,
            )
        )

    assert store.get_run("wf-invalid")["human_decision"] is None


def test_github_writer_uses_default_branch_and_creates_commit_and_pr():
    from app.services.pull_requests import GitHubPullRequestWriter

    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if request.method == "GET" and path == "/repos/octo/repo":
            return httpx.Response(200, json={"default_branch": "develop"})
        if request.method == "GET" and path.endswith("/git/ref/heads/develop"):
            return httpx.Response(200, json={"object": {"sha": "base-sha"}})
        if request.method == "GET" and path.endswith(
            "/git/ref/heads/patchpilot/wf-commit"
        ):
            return httpx.Response(404, json={"message": "Not Found"})
        if request.method == "POST" and path.endswith("/git/refs"):
            return httpx.Response(201, json={"ref": "refs/heads/patchpilot/wf-commit"})
        if request.method == "GET" and path.endswith("/contents/src/new.py"):
            return httpx.Response(404, json={"message": "Not Found"})
        if request.method == "GET" and path.endswith("/contents/src/existing.py"):
            encoded = base64.b64encode(b"old\n").decode("ascii")
            return httpx.Response(200, json={"content": encoded, "sha": "blob-sha"})
        if request.method == "PUT" and "/contents/" in path:
            return httpx.Response(200, json={"commit": {"sha": "commit-sha"}})
        if request.method == "GET" and "/compare/" in path:
            return httpx.Response(200, json={"status": "ahead", "behind_by": 0})
        if request.method == "GET" and path.endswith("/pulls"):
            return httpx.Response(200, json=[])
        if request.method == "POST" and path.endswith("/pulls"):
            payload = json.loads(request.content)
            assert payload["base"] == "develop"
            assert "Original issue:" in payload["body"]
            assert "Human approval" in payload["body"]
            return httpx.Response(
                201,
                json={
                    "number": 13,
                    "html_url": "https://github.com/octo/repo/pull/13",
                },
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    ) as client:
        writer = GitHubPullRequestWriter(Settings(), client)
        result = writer.publish(
            owner="octo",
            repo="repo",
            base_branch=None,
            branch="patchpilot/wf-commit",
            changes=[
                {
                    "path": "src/new.py",
                    "operation": "create",
                    "original_content": None,
                    "content": "created = True\n",
                },
                {
                    "path": "src/existing.py",
                    "operation": "modify",
                    "original_content": "old\n",
                    "content": "new = True\n",
                },
            ],
            title="Fix issue behavior",
            commit_message="fix: correct issue behavior",
            body="Original issue: https://github.com/octo/repo/issues/42\nHuman approval",
        )

    assert result.number == 13
    assert result.base_branch == "develop"
    assert result.url.endswith("/pull/13")
    puts = [request for request in requests if request.method == "PUT"]
    assert len(puts) == 2
    assert all(
        json.loads(request.content)["message"].startswith("fix: correct issue behavior")
        for request in puts
    )
    assert any(
        request.method == "POST" and request.url.path.endswith("/pulls")
        for request in requests
    )


def test_github_writer_returns_existing_pr_on_retry_without_duplicate_create():
    from app.services.pull_requests import GitHubPullRequestWriter

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/repos/octo/repo":
            return httpx.Response(200, json={"default_branch": "trunk"})
        if request.method == "GET" and path.endswith("/git/ref/heads/trunk"):
            return httpx.Response(200, json={"object": {"sha": "base-sha"}})
        if request.method == "GET" and path.endswith(
            "/git/ref/heads/patchpilot/wf-retry"
        ):
            return httpx.Response(200, json={"object": {"sha": "branch-sha"}})
        if request.method == "GET" and "/compare/" in path:
            return httpx.Response(200, json={"status": "ahead", "behind_by": 0})
        if request.method == "GET" and path.endswith("/contents/src/main.py"):
            encoded = base64.b64encode(b"new\n").decode("ascii")
            return httpx.Response(200, json={"content": encoded, "sha": "blob"})
        if request.method == "GET" and path.endswith("/pulls"):
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 21,
                        "html_url": "https://github.com/octo/repo/pull/21",
                        "head": {"ref": "patchpilot/wf-retry"},
                        "base": {"ref": "trunk"},
                    }
                ],
            )
        if request.method == "POST" and path.endswith("/pulls"):
            pytest.fail("retry must not create a duplicate pull request")
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    ) as client:
        result = GitHubPullRequestWriter(Settings(), client).publish(
            owner="octo",
            repo="repo",
            base_branch=None,
            branch="patchpilot/wf-retry",
            changes=[
                {
                    "path": "src/main.py",
                    "operation": "modify",
                    "original_content": "old\n",
                    "content": "new\n",
                }
            ],
            title="Fix",
            body="details",
        )

    assert result.number == 21
    assert result.base_branch == "trunk"


def test_github_writer_rejects_branch_behind_changed_base():
    from app.services.pull_requests import GitHubPullRequestWriter

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/repos/octo/repo":
            return httpx.Response(200, json={"default_branch": "develop"})
        if request.method == "GET" and path.endswith("/git/ref/heads/develop"):
            return httpx.Response(200, json={"object": {"sha": "new-base"}})
        if request.method == "GET" and path.endswith(
            "/git/ref/heads/patchpilot/wf-stale"
        ):
            return httpx.Response(200, json={"object": {"sha": "old-branch"}})
        if request.method == "GET" and "/compare/" in path:
            return httpx.Response(200, json={"status": "diverged", "behind_by": 2})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with httpx.Client(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(handler),
    ) as client:
        writer = GitHubPullRequestWriter(Settings(), client)
        with pytest.raises(Exception, match="base branch changed"):
            writer.publish(
                owner="octo",
                repo="repo",
                base_branch=None,
                branch="patchpilot/wf-stale",
                changes=[
                    {
                        "path": "src/main.py",
                        "operation": "modify",
                        "original_content": "old\n",
                        "content": "new\n",
                    }
                ],
                title="Fix",
                body="details",
            )
