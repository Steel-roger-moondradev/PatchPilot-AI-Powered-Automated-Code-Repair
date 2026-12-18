"""One Celery task executes one complete PatchPilot LangGraph workflow."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from app.agents.issue_workflow import build_issue_workflow, initial_state
from app.config import get_settings
from app.schemas.workflow import WorkflowStatus
from app.services.github import GitHubClient
from app.services.llm import GroqLLMAdapter
from app.services.persistence import PersistenceService
from app.services.observability import log_stage
from app.services.sandbox import SandboxService
from app.tools.registry import build_repository_tool_registry
from app.celery_app import celery_app


def _persist_final(
    workflow_id: str, result: dict[str, Any], persistence: PersistenceService
) -> None:
    final_status = WorkflowStatus(result["status"])
    patch_hash = (
        result.get("validation").patch_hash if result.get("validation") else None
    )
    current = persistence.get_run(workflow_id)["status"]

    if (
        final_status == WorkflowStatus.NEEDS_HUMAN_REVIEW
        and current == WorkflowStatus.RUNNING.value
    ):
        persistence.update_status(
            workflow_id,
            WorkflowStatus.NEEDS_HUMAN_REVIEW,
            patch_hash=patch_hash,
            stage="human_review_required",
        )
        current = WorkflowStatus.NEEDS_HUMAN_REVIEW.value

    elif (
        final_status
        in {
            WorkflowStatus.PATCH_READY,
            WorkflowStatus.APPROVED,
            WorkflowStatus.REJECTED,
        }
        and current == WorkflowStatus.RUNNING.value
    ):
        persistence.update_status(
            workflow_id,
            WorkflowStatus.PATCH_READY,
            patch_hash=patch_hash,
            stage="patch_ready",
        )
        current = WorkflowStatus.PATCH_READY.value

    if final_status.value != current:
        persistence.update_status(
            workflow_id,
            final_status,
            patch_hash=patch_hash,
            stage="workflow_complete",
        )


class RecoverableWorkflowError(ConnectionError):
    """An upstream failure that is safe to retry at whole-workflow granularity."""


async def _execute(
    workflow_id: str, owner: str, repo: str, issue_number: int
) -> dict[str, Any]:
    settings = get_settings()
    persistence = PersistenceService(settings)
    github = GitHubClient(settings)

    try:
        graph = build_issue_workflow(
            github,
            llm=GroqLLMAdapter(settings),
            tool_registry=build_repository_tool_registry(settings),
            settings=settings,
            sandbox_service=SandboxService(settings),
        )

        state = initial_state(
            owner=owner,
            repo=repo,
            issue_number=issue_number,
            workflow_id=workflow_id,
        )

        result = dict(state)
        stage_started = time.perf_counter()

        async for node_updates in graph.astream(state, stream_mode="updates"):
            for node_name, update in node_updates.items():
                if not isinstance(update, dict):
                    continue

                result.update(update)
                persistence.touch_run(workflow_id)

                # Record whether the individual node succeeded or failed.
                node_status = update.get("status")
                node_status_value = getattr(node_status, "value", node_status)

                stage_failed = node_status_value == WorkflowStatus.FAILED.value
                stage_duration_ms = int((time.perf_counter() - stage_started) * 1000)
                log_stage(
                    workflow_id=workflow_id,
                    node=node_name,
                    status="failed" if stage_failed else "completed",
                    duration_ms=stage_duration_ms,
                )
                stage_started = time.perf_counter()

                stage_metadata: dict[str, Any] = {
                    "stage": node_name,
                    "status": (
                        node_status_value
                        if node_status_value is not None
                        else "completed"
                    ),
                    "duration_ms": stage_duration_ms,
                }
                if stage_failed:
                    stage_errors = update.get("errors") or []
                    if isinstance(stage_errors, str):
                        stage_errors = [stage_errors]
                    if isinstance(stage_errors, list):
                        stage_metadata["errors"] = [
                            str(error)[:1000] for error in stage_errors[:10]
                        ]
                    for error_key in ("error", "reason", "error_category"):
                        error_value = update.get(error_key)
                        if error_value:
                            stage_metadata[error_key] = str(error_value)[:1000]

                # A no-op proposal is a distinct outcome, not a clarification
                # failure. Persist its explanation in the existing audit table
                # so the API and dashboard can distinguish it after execution.
                no_op_reason = update.get("no_op_reason")
                no_op_message = update.get("no_op_message")
                if no_op_reason:
                    stage_metadata["no_op_reason"] = str(no_op_reason)[:200]
                if no_op_message:
                    stage_metadata["no_op_message"] = str(no_op_message)[:1000]

                persistence.append_audit_event(
                    workflow_id,
                    "stage_failed" if stage_failed else "stage_completed",
                    stage_metadata,
                )

                usage = update.get("llm_usage")
                if isinstance(usage, dict) and usage:
                    safe_usage = {
                        key: value
                        for key, value in usage.items()
                        if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
                        and isinstance(value, int)
                        and value >= 0
                    }
                    if safe_usage:
                        persistence.append_audit_event(
                            workflow_id, "llm_token_usage", safe_usage
                        )

                sandbox_result = update.get("sandbox_result")
                if sandbox_result is not None:
                    log_stage(
                        workflow_id=workflow_id,
                        node="sandbox",
                        status=str(getattr(sandbox_result, "status", "unknown")),
                        duration_ms=getattr(
                            sandbox_result, "execution_duration_ms", None
                        ),
                    )

                for artifact_type in (
                    "issue",
                    "analysis",
                    "relevant_files",
                    "proposal",
                    "validation",
                    "diff",
                    "sandbox_result",
                    "review",
                ):
                    artifact = update.get(artifact_type)

                    if artifact is not None:
                        persistence.save_artifact(
                            workflow_id,
                            artifact_type,
                            artifact,
                        )

                # Keep the durable status RUNNING until the complete graph ends.
                # PATCH_READY can be emitted before sandbox/reviewer nodes finish.

        # Persist final patch-bound evidence using the canonical patch hash.
        final_validation = result.get("validation")
        final_patch_hash = final_validation.patch_hash if final_validation else None

        if final_patch_hash:
            for artifact_type in (
                "proposal",
                "validation",
                "diff",
                "sandbox_result",
                "review",
            ):
                artifact = result.get(artifact_type)

                if artifact is not None:
                    persistence.save_artifact(
                        workflow_id,
                        artifact_type,
                        artifact,
                        patch_hash=final_patch_hash,
                    )

        errors = result.get("errors") or []

        # Preserve actual workflow errors in the existing audit-event table.
        # This is done before retry handling so failure details are not lost.
        if result.get("status") == WorkflowStatus.FAILED and errors:
            persistence.append_audit_event(
                workflow_id,
                "workflow_failed",
                {
                    "errors": [str(error)[:1000] for error in errors[:10]],
                    "stage": "workflow_execution",
                },
            )

        retryable_prefixes = (
            "upstream_timeout:",
            "upstream_unavailable:",
            "upstream_server_error:",
            "rate_limited:",
            "sandbox infrastructure unavailable:",
        )

        if result.get("status") == WorkflowStatus.FAILED and any(
            str(error).startswith(retryable_prefixes) for error in errors
        ):
            raise RecoverableWorkflowError("recoverable upstream workflow failure")

        _persist_final(workflow_id, result, persistence)

        return {
            "workflow_id": workflow_id,
            "status": result["status"].value,
        }

    finally:
        await github.aclose()
        persistence.engine.dispose()


@celery_app.task(
    bind=True,
    name="patchpilot.execute_workflow",
    max_retries=20,
    acks_late=True,
    reject_on_worker_lost=True,
)
def execute_workflow(
    self,
    workflow_id: str,
    owner: str,
    repo: str,
    issue_number: int,
):
    settings = get_settings()
    persistence = PersistenceService(settings)
    worker_started = time.perf_counter()
    worker_status = "failed"

    try:
        if not persistence.claim_run(workflow_id, self.request.id):
            current = persistence.get_run(workflow_id)

            if (
                current["status"] == WorkflowStatus.RUNNING.value
                and current.get("celery_task_id") == self.request.id
            ):
                # A late-ack redelivery may arrive while the previous worker's
                # lease is still valid. Requeue rather than acknowledging it.
                raise self.retry(countdown=90)

            worker_status = "already_claimed"
            return {
                "workflow_id": workflow_id,
                "status": "already_claimed",
            }

        try:
            result = asyncio.run(_execute(workflow_id, owner, repo, issue_number))
            worker_status = str(result.get("status", "completed"))
            return result

        except (TimeoutError, ConnectionError, OSError) as exc:
            if self.request.retries < settings.celery_task_max_retries:
                persistence.release_for_retry(workflow_id)
                log_stage(
                    workflow_id=workflow_id,
                    node="worker",
                    status="retrying",
                    duration_ms=int((time.perf_counter() - worker_started) * 1000),
                    error_category=type(exc).__name__,
                    retry_count=self.request.retries + 1,
                )

                raise self.retry(
                    exc=exc,
                    countdown=min(
                        2 ** (self.request.retries + 1),
                        30,
                    ),
                )

            persistence.mark_failed(
                workflow_id,
                "recoverable_error_exhausted",
            )
            raise

        except Exception as exc:
            # Persist the exception class, not the raw exception text or traceback.
            # This gives the dashboard a useful category without leaking secrets.
            persistence.mark_failed(
                workflow_id,
                "worker_execution_error",
            )
            raise

    finally:
        log_stage(
            workflow_id=workflow_id,
            node="worker",
            status=worker_status,
            duration_ms=int((time.perf_counter() - worker_started) * 1000),
            retry_count=getattr(self.request, "retries", 0),
        )
        persistence.engine.dispose()
