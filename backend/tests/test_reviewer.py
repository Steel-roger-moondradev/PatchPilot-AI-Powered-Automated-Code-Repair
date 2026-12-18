"""Offline tests for evidence-based review and bounded repair behavior."""

import pytest

from app.agents.reviewer import reviewer_node
from app.agents.issue_workflow import initial_state
from app.schemas.analysis import IssueAnalysis
from app.schemas.github import IssueData
from app.schemas.patch import DiffResult, PatchValidationResult
from app.schemas.review import ReviewerResult
from app.schemas.sandbox import SandboxResult
from app.schemas.workflow import WorkflowStatus
from app.services.llm import LLMResponse


def review_state(status=WorkflowStatus.PATCH_READY, sandbox_status="passed"):
    state = initial_state(owner="octo", repo="repo", issue_number=1, workflow_id="wf")
    state.update(
        {
            "status": status,
            "issue": IssueData(
                owner="octo",
                repo="repo",
                issue_number=1,
                title="Fix",
                body="Make it work",
                state="open",
                html_url="https://github.com/octo/repo/issues/1",
                labels=[],
                comments=[],
            ),
            "analysis": IssueAnalysis(
                summary="Fix",
                problem_type="bug",
                expected_behavior="Works",
                acceptance_criteria=["Works"],
                constraints=[],
                keywords=["work"],
                confidence=0.9,
                needs_clarification=False,
            ),
            "validation": PatchValidationResult(valid=True, patch_hash="hash"),
            "diff": DiffResult(
                patch_hash="hash",
                diff_text="diff",
                changed_files=["main.py"],
                additions=1,
                deletions=1,
            ),
            "sandbox_result": SandboxResult(
                status=sandbox_status,
                exit_code=0 if sandbox_status == "passed" else 1,
                stdout="1 passed" if sandbox_status == "passed" else "",
                stderr="",
                duration_ms=1,
                timed_out=sandbox_status == "timed_out",
                test_summary="1 passed",
                error=None if sandbox_status == "passed" else "failed",
            ),
        }
    )
    return state


class FakeLLM:
    def __init__(self, payload):
        self.payload = payload
        self.kwargs = None

    async def complete(self, **kwargs):
        self.kwargs = kwargs
        return LLMResponse(text=self.payload, usage={})


def payload(verdict: str) -> str:
    return (
        '{"verdict":"' + verdict + '","correctness_concerns":[],"security_concerns":[],'
        '"maintainability_notes":[],"test_coverage_notes":[],"evidence":["exit code 0"],'
        '"summary":"reviewed"}'
    )


@pytest.mark.asyncio
async def test_passing_sandbox_can_be_approved() -> None:
    result = await reviewer_node(
        review_state(),
        FakeLLM(payload("approved")),
    )

    assert result["review"] == ReviewerResult.model_validate_json(payload("approved"))
    assert result["status"] == WorkflowStatus.APPROVED


@pytest.mark.asyncio
async def test_failed_sandbox_cannot_be_reviewed_as_approved() -> None:
    result = await reviewer_node(
        review_state(sandbox_status="failed"),
        FakeLLM(payload("approved")),
    )

    assert result["status"] == WorkflowStatus.FAILED
    assert "invalid_review_input" in result["errors"][0]


@pytest.mark.asyncio
async def test_invalid_reviewer_output_fails_closed() -> None:
    result = await reviewer_node(
        review_state(),
        FakeLLM('{"verdict":"approved"}'),
    )

    assert result["status"] == WorkflowStatus.FAILED
    assert "review" not in result


@pytest.mark.asyncio
async def test_legacy_reviewer_output_is_normalized() -> None:
    legacy = '{"verdict":"approved","concerns":[],"notes":["looks good"]}'

    result = await reviewer_node(review_state(), FakeLLM(legacy))

    assert result["review"].verdict == "approved"
    assert result["review"].maintainability_notes == ["looks good"]
    assert result["review"].summary == "looks good"


@pytest.mark.asyncio
async def test_human_review_and_rejection_are_terminal_statuses() -> None:
    human = await reviewer_node(review_state(), FakeLLM(payload("needs_human_review")))
    rejected = await reviewer_node(review_state(), FakeLLM(payload("rejected")))

    assert human["status"] == WorkflowStatus.NEEDS_HUMAN_REVIEW
    assert rejected["status"] == WorkflowStatus.REJECTED


@pytest.mark.asyncio
async def test_needs_changes_returns_to_patch_ready() -> None:
    result = await reviewer_node(
        review_state(),
        FakeLLM(payload("needs_changes")),
    )

    assert result["status"] == WorkflowStatus.PATCH_READY
    assert result["review"].verdict == "needs_changes"


@pytest.mark.asyncio
async def test_invalid_legacy_reviewer_output_fails_closed() -> None:
    legacy = '{"verdict":"approved","concerns":"none","notes":[]}'

    result = await reviewer_node(review_state(), FakeLLM(legacy))

    assert result["status"] == WorkflowStatus.FAILED
    assert "review" not in result


@pytest.mark.asyncio
async def test_reviewer_receives_validation_and_previous_review_history():
    llm = FakeLLM(payload("needs_human_review"))
    state = review_state()
    state["review_history"] = [
        {"attempt": 1, "verdict": "needs_changes", "summary": "first attempt"}
    ]
    await reviewer_node(state, llm)
    prompt = llm.kwargs["user_prompt"]
    assert "deterministic_validation" in prompt
    assert "previous_review_history" in prompt
    assert "first attempt" in prompt


@pytest.mark.asyncio
async def test_reviewer_fails_closed_when_validation_and_diff_hashes_differ():
    state = review_state()
    state["validation"] = PatchValidationResult(valid=True, patch_hash="different")
    result = await reviewer_node(state, FakeLLM(payload("approved")))
    assert result["status"] == WorkflowStatus.FAILED
    assert "patch_hash_mismatch" in result["errors"][0]



def test_reviewer_confidence_and_recommendations_are_bounded():
    review = ReviewerResult(
        verdict="needs_human_review",
        correctness_concerns=[],
        security_concerns=[],
        maintainability_notes=[],
        test_coverage_notes=[],
        evidence=["No integration test evidence"],
        summary="Evidence is incomplete.",
        confidence=0.62,
        risks=["The integration boundary is not exercised."],
        recommendations=["Add a focused regression test."],
    )
    assert review.confidence == 0.62
    assert review.risks == ["The integration boundary is not exercised."]
    assert review.recommendations == ["Add a focused regression test."]


def test_legacy_review_schema_keeps_confidence_explicitly_unavailable():
    review = ReviewerResult.model_validate_json(payload("approved"))
    assert review.confidence is None
    assert review.recommendations == []
