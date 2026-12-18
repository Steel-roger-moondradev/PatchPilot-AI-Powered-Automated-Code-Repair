"""Workflow API routes."""

from uuid import uuid4
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.config import Settings, get_settings
from app.schemas.workflow import WorkflowRequest, WorkflowResponse, WorkflowStatus
from app.services.github import GitHubServiceError, parse_issue_url
from app.services.llm import GroqLLMAdapter
from app.services.persistence import PersistenceError, PersistenceService
from app.services.pull_requests import (
    ApprovalRequest,
    GitHubPullRequestWriter,
    PullRequestResult,
    PullRequestService,
)
from app.tools.registry import ToolRegistry, build_repository_tool_registry

router = APIRouter(prefix="/api/v1/workflows", tags=["workflows"])


def get_llm_adapter(settings: Settings = Depends(get_settings)) -> GroqLLMAdapter:
    """Create the provider adapter lazily at request time."""

    return GroqLLMAdapter(settings)


def get_repository_tool_registry(
    settings: Settings = Depends(get_settings),
) -> ToolRegistry:
    """Create the explicit repository-tool registry at request time."""

    return build_repository_tool_registry(settings)


def get_persistence_service(
    settings: Settings = Depends(get_settings),
) -> PersistenceService:
    """Create a request-scoped persistence service."""

    return PersistenceService(settings)


def get_pull_request_service(
    settings: Settings = Depends(get_settings),
    persistence: PersistenceService = Depends(get_persistence_service),
) -> PullRequestService:
    """Create the exact-patch publication service at request time."""

    return PullRequestService(
        persistence=persistence,
        writer=GitHubPullRequestWriter(settings),
        settings=settings,
    )


def _extract_workflow_errors(audit_events: list[dict[str, Any]]) -> list[str]:
    """Build user-visible failure messages from persisted audit events.

    Only application error messages are returned; raw tracebacks and arbitrary
    exception representations are deliberately not exposed by this endpoint.
    """

    errors: list[str] = []

    for event in audit_events:
        event_type = event.get("event_type")
        metadata = event.get("metadata") or {}

        if event_type == "stage_failed":
            stage = str(metadata.get("stage") or metadata.get("node") or "unknown stage")
            messages = metadata.get("errors") or metadata.get("error")
            if isinstance(messages, str):
                messages = [messages]
            if isinstance(messages, list):
                errors.extend(
                    f"{stage}: {str(message)[:1000]}"
                    for message in messages[:10]
                    if message
                )
            else:
                errors.append(f"{stage}: stage failed. Check the execution logs.")

        elif event_type == "workflow_failed":
            messages = metadata.get("errors") or []
            if isinstance(messages, str):
                messages = [messages]
            if isinstance(messages, list):
                errors.extend(str(message)[:1000] for message in messages[:10] if message)

        elif event_type == "worker_failed":
            reason = metadata.get("reason")
            if reason:
                errors.append(f"Worker: {str(reason)[:1000]}")

    # Preserve order while removing repeated messages from stage and workflow events.
    return list(dict.fromkeys(errors))


def _extract_no_op_details(
    audit_events: list[dict[str, Any]],
) -> tuple[str | None, str | None]:
    """Return the latest persisted no-op candidate explanation, if present."""

    for event in reversed(audit_events):
        metadata = event.get("metadata") or {}
        reason = metadata.get("no_op_reason")
        message = metadata.get("no_op_message")
        if reason or message:
            return (
                str(reason)[:200] if reason else None,
                str(message)[:1000] if message else None,
            )
    return None, None


@router.post("", response_model=WorkflowResponse, status_code=202)
@router.post(
    "/issue-analysis",
    response_model=WorkflowResponse,
    include_in_schema=False,
    status_code=202,
)
async def issue_analysis(
    request: WorkflowRequest,
    http_request: Request,
    response: Response,
    persistence: PersistenceService = Depends(get_persistence_service),
) -> WorkflowResponse:
    """Create a durable workflow record and enqueue background execution."""

    try:
        reference = parse_issue_url(request.issue_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    request_id = http_request.headers.get("x-request-id") or str(uuid4())
    response.headers["X-Request-ID"] = request_id

    existing = (
        persistence.find_by_idempotency_key(request.idempotency_key)
        if request.idempotency_key
        else None
    )
    if existing is not None:
        return WorkflowResponse(
            workflow_id=existing["workflow_id"],
            request_id=request_id,
            celery_task_id=existing.get("celery_task_id"),
            status=existing["status"],
            errors=["idempotent_replay"],
        )

    workflow_id = str(uuid4())
    task_id = str(uuid4())
    try:
        created = persistence.create_run(
            workflow_id,
            reference.owner,
            reference.repo,
            reference.issue_number,
            idempotency_key=request.idempotency_key,
        )
        if created["workflow_id"] != workflow_id:
            return WorkflowResponse(
                workflow_id=created["workflow_id"],
                request_id=request_id,
                celery_task_id=created.get("celery_task_id"),
                status=created["status"],
                errors=["idempotent_replay"],
            )
        # Store the task ID before publishing. A dispatch failure is visible in PostgreSQL.
        persistence.set_celery_task_id(workflow_id, task_id)
        from app.workers.workflow_tasks import execute_workflow

        execute_workflow.apply_async(
            args=[workflow_id, reference.owner, reference.repo, reference.issue_number],
            task_id=task_id,
        )
    except Exception as exc:
        try:
            persistence.mark_failed(workflow_id, "task_submission_failed")
        except Exception:
            pass
        raise HTTPException(
            status_code=503, detail="workflow could not be queued"
        ) from exc

    return WorkflowResponse(
        workflow_id=workflow_id,
        request_id=request_id,
        celery_task_id=task_id,
        status=WorkflowStatus.QUEUED,
    )


@router.post("/{workflow_id}/approve", response_model=PullRequestResult)
def approve_workflow(
    workflow_id: str,
    request: ApprovalRequest,
    service: PullRequestService = Depends(get_pull_request_service),
) -> PullRequestResult:
    if request.workflow_id != workflow_id:
        raise HTTPException(
            status_code=422,
            detail="workflow ID does not match approval path",
        )

    try:
        return service.approve_and_publish(request)
    except PersistenceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except GitHubServiceError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"{exc.category}: {exc}",
        ) from exc


@router.post("/{workflow_id}/reject")
def reject_workflow(
    workflow_id: str,
    request: ApprovalRequest,
    service: PullRequestService = Depends(get_pull_request_service),
) -> dict:
    if request.workflow_id != workflow_id:
        raise HTTPException(
            status_code=422, detail="workflow ID does not match decision path"
        )
    try:
        return service.reject(request)
    except PersistenceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{workflow_id}/proposal")
def get_workflow_proposal(
    workflow_id: str,
    persistence: PersistenceService = Depends(get_persistence_service),
) -> dict:
    return _get_artifact_response(workflow_id, "proposal", persistence)


@router.get("/{workflow_id}/results")
def get_workflow_results(
    workflow_id: str,
    persistence: PersistenceService = Depends(get_persistence_service),
) -> dict:
    try:
        run = persistence.get_run(workflow_id)
    except PersistenceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {
        "workflow_id": workflow_id,
        "status": run["status"],
        "artifacts": [
            artifact
            for artifact in run["artifacts"]
            if artifact["type"]
            in {"diff", "sandbox_result", "review", "pull_request", "publication"}
        ],
    }


@router.get("/{workflow_id}")
def get_workflow(
    workflow_id: str,
    persistence: PersistenceService = Depends(get_persistence_service),
) -> dict:
    try:
        run = persistence.get_run(workflow_id)
        artifacts = {item["type"]: item["payload"] for item in run["artifacts"]}
        audit_events = run.get("audit_events") or []
        no_op_reason, no_op_message = _extract_no_op_details(audit_events)

        return {
            **run,
            "no_op_reason": no_op_reason,
            "no_op_message": no_op_message,
            "issue": artifacts.get("issue"),
            "analysis": artifacts.get("analysis"),
            "relevant_files": artifacts.get("relevant_files", []),
            "proposal": artifacts.get("proposal"),
            "validation": artifacts.get("validation"),
            "diff": artifacts.get("diff"),
            "sandbox_result": artifacts.get("sandbox_result"),
            "review": artifacts.get("review"),
            "pull_request": artifacts.get("pull_request"),
            "publication": artifacts.get("publication"),
            "human_decision": run.get("human_decision"),
            "celery_task_status": _celery_task_status(run.get("celery_task_id")),
            "errors": _extract_workflow_errors(audit_events),
        }
    except PersistenceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("")
def list_workflows(
    page: int = 1,
    page_size: int = 20,
    persistence: PersistenceService = Depends(get_persistence_service),
) -> dict:
    try:
        return persistence.list_runs(page=page, page_size=page_size)
    except PersistenceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _celery_task_status(task_id: str | None) -> str | None:
    """Return the broker result backend state without failing workflow reads."""
    if not task_id:
        return None
    try:
        from app.celery_app import celery_app

        return celery_app.AsyncResult(task_id).state
    except Exception:
        # Redis may be temporarily unavailable; workflow persistence remains
        # authoritative for the durable workflow status.
        return "unavailable"


def _get_artifact_response(
    workflow_id: str,
    artifact_type: str,
    persistence: PersistenceService,
) -> dict:
    try:
        run = persistence.get_run(workflow_id)
    except PersistenceError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    for artifact in reversed(run["artifacts"]):
        if artifact["type"] == artifact_type:
            return {
                "workflow_id": workflow_id,
                "artifact": artifact,
            }

    raise HTTPException(
        status_code=404,
        detail=f"{artifact_type} artifact not found",
    )
