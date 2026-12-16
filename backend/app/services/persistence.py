"""PostgreSQL persistence for workflow runs, bounded artifacts, and audit events."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.config import Settings, get_settings
from app.db.models import (
    AuditEvent,
    HumanReviewDecision,
    WorkflowArtifact,
    WorkflowRun,
)
from app.schemas.workflow import WorkflowStatus, transition_status
from app.services.observability import log_stage

SECRET_KEY = re.compile(r"(token|secret|password|api[_-]?key|authorization)", re.I)
ALLOWED_ARTIFACTS = {
    "issue",
    "analysis",
    "relevant_files",
    "proposal",
    "diff",
    "validation",
    "sandbox_result",
    "review",
    "pull_request",
    "publication",
}


class PersistenceError(RuntimeError):
    """Raised for explicit workflow persistence failures."""


class PersistenceService:
    """Short-lived-session repository for restart-safe workflow history."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        database_url: str | None = None,
    ):
        self.settings = settings or get_settings()
        url = database_url or self.settings.database_url

        if not url.startswith("postgresql+psycopg://"):
            raise PersistenceError(
                "A PostgreSQL connection using Psycopg 3 is required"
            )

        self.engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            pool_timeout=30,
            pool_recycle=1800,
        )

        self.session_factory = sessionmaker(
            bind=self.engine,
            expire_on_commit=False,
        )

    def create_run(
        self,
        workflow_id: str,
        owner: str,
        repo: str,
        issue_number: int,
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        if idempotency_key:
            existing = self.find_by_idempotency_key(idempotency_key)
            if existing is not None:
                return existing
        now = _now()
        run = WorkflowRun(
            id=workflow_id,
            owner=owner,
            repo=repo,
            issue_number=issue_number,
            status=WorkflowStatus.QUEUED.value,
            created_at=now,
            updated_at=now,
            idempotency_key=idempotency_key,
        )
        try:
            with self.session_factory.begin() as session:
                session.add(run)
                session.add(
                    AuditEvent(
                        workflow_id=workflow_id,
                        event_type="workflow_created",
                        metadata_json=_json({"stage": "create"}),
                        created_at=now,
                    )
                )
        except SQLAlchemyError as exc:
            # A concurrent request may win the unique idempotency-key insert.
            if idempotency_key:
                existing = self.find_by_idempotency_key(idempotency_key)
                if existing is not None:
                    return existing
            raise PersistenceError(
                f"workflow creation failed ({type(exc).__name__})"
            ) from exc
        log_stage(workflow_id=workflow_id, node="persistence", status="created")
        return self.get_run(workflow_id)

    def find_by_idempotency_key(self, idempotency_key: str) -> dict[str, Any] | None:
        with self.session_factory() as session:
            run = session.scalar(
                select(WorkflowRun).where(
                    WorkflowRun.idempotency_key == idempotency_key
                )
            )
            if run is None:
                return None
            return _run_payload(run, [], [])

    def set_celery_task_id(self, workflow_id: str, task_id: str) -> None:
        """Persist the broker task identifier before publishing the message."""
        try:
            with self.session_factory.begin() as session:
                run = session.get(WorkflowRun, workflow_id)
                if run is None:
                    raise PersistenceError("unknown workflow ID")
                if run.celery_task_id and run.celery_task_id != task_id:
                    raise PersistenceError(
                        "workflow already has a different Celery task"
                    )
                run.celery_task_id = task_id
                run.updated_at = _now()
        except PersistenceError:
            raise
        except SQLAlchemyError as exc:
            raise PersistenceError("Celery task ID persistence failed") from exc

    def claim_run(self, workflow_id: str, task_id: str | None = None) -> bool:
        """Atomically claim a queued or expired workflow for its persisted task."""
        from sqlalchemy import update

        try:
            with self.session_factory.begin() as session:
                conditions = [
                    WorkflowRun.id == workflow_id,
                    (
                        (WorkflowRun.status == WorkflowStatus.QUEUED.value)
                        | (
                            (WorkflowRun.status == WorkflowStatus.RUNNING.value)
                            & (
                                WorkflowRun.updated_at
                                < datetime.utcnow().replace(tzinfo=None)
                                - timedelta(minutes=5)
                            )
                        )
                    ),
                ]
                if task_id:
                    conditions.append(WorkflowRun.celery_task_id == task_id)
                result = session.execute(
                    update(WorkflowRun)
                    .where(*conditions)
                    .values(status=WorkflowStatus.RUNNING.value, updated_at=_now())
                )
                if result.rowcount == 1:
                    session.add(
                        AuditEvent(
                            workflow_id=workflow_id,
                            event_type="status_changed",
                            metadata_json=_json(
                                {"stage": "worker_started", "status": "running"}
                            ),
                            created_at=_now(),
                        )
                    )
                    return True
                return False
        except SQLAlchemyError as exc:
            raise PersistenceError("workflow claim failed") from exc

    def list_stale_queued_runs(
        self, *, older_than_seconds: int = 120
    ) -> list[dict[str, Any]]:
        """Return queued runs whose publish/worker claim may have been interrupted."""
        from datetime import timedelta

        cutoff = _now() - timedelta(seconds=older_than_seconds)
        with self.session_factory() as session:
            rows = session.scalars(
                select(WorkflowRun).where(
                    WorkflowRun.status == WorkflowStatus.QUEUED.value,
                    WorkflowRun.updated_at < cutoff,
                    WorkflowRun.celery_task_id.is_not(None),
                )
            ).all()
            return [
                {
                    "workflow_id": row.id,
                    "owner": row.owner,
                    "repo": row.repo,
                    "issue_number": row.issue_number,
                    "celery_task_id": row.celery_task_id,
                }
                for row in rows
            ]

    def touch_run(self, workflow_id: str) -> None:
        """Refresh the worker lease timestamp while LangGraph emits node updates."""
        from sqlalchemy import update

        try:
            with self.session_factory.begin() as session:
                session.execute(
                    update(WorkflowRun)
                    .where(
                        WorkflowRun.id == workflow_id,
                        WorkflowRun.status == WorkflowStatus.RUNNING.value,
                    )
                    .values(updated_at=_now())
                )
        except SQLAlchemyError as exc:
            raise PersistenceError("workflow heartbeat failed") from exc

    def release_for_retry(self, workflow_id: str) -> None:
        """Return a transiently failed attempt to queued before Celery retries it."""
        from sqlalchemy import update

        try:
            with self.session_factory.begin() as session:
                session.execute(
                    update(WorkflowRun)
                    .where(
                        WorkflowRun.id == workflow_id,
                        WorkflowRun.status == WorkflowStatus.RUNNING.value,
                    )
                    .values(status=WorkflowStatus.QUEUED.value, updated_at=_now())
                )
        except SQLAlchemyError as exc:
            raise PersistenceError("workflow retry release failed") from exc

    def mark_failed(self, workflow_id: str, reason: str) -> None:
        """Safely mark queued/running workflow as failed after exhausted execution."""
        from sqlalchemy import update

        try:
            with self.session_factory.begin() as session:
                result = session.execute(
                    update(WorkflowRun)
                    .where(
                        WorkflowRun.id == workflow_id,
                        WorkflowRun.status.in_(
                            [WorkflowStatus.QUEUED.value, WorkflowStatus.RUNNING.value]
                        ),
                    )
                    .values(status=WorkflowStatus.FAILED.value, updated_at=_now())
                )
                if result.rowcount:
                    session.add(
                        AuditEvent(
                            workflow_id=workflow_id,
                            event_type="worker_failed",
                            metadata_json=_json({"reason": reason}),
                            created_at=_now(),
                        )
                    )
        except SQLAlchemyError as exc:
            raise PersistenceError("workflow failure update failed") from exc

    def update_status(
        self,
        workflow_id: str,
        target: WorkflowStatus,
        *,
        patch_hash: str | None = None,
        stage: str = "workflow",
    ) -> dict[str, Any]:
        try:
            with self.session_factory.begin() as session:
                run = session.get(WorkflowRun, workflow_id)
                if run is None:
                    raise PersistenceError("unknown workflow ID")
                current = WorkflowStatus(run.status)
                if current != target:
                    transition_status(current, target)
                run.status = target.value
                run.updated_at = _now()
                if patch_hash is not None:
                    run.patch_hash = patch_hash
                session.add(
                    AuditEvent(
                        workflow_id=workflow_id,
                        event_type="status_changed",
                        metadata_json=_json({"stage": stage, "status": target.value}),
                        created_at=_now(),
                    )
                )
        except PersistenceError:
            raise
        except (SQLAlchemyError, ValueError) as exc:
            raise PersistenceError("workflow status update failed") from exc
        log_stage(
            workflow_id=workflow_id,
            node=stage,
            status=target.value,
            error_category=None,
        )
        return self.get_run(workflow_id)

    def save_artifact(
        self,
        workflow_id: str,
        artifact_type: str,
        payload: Any,
        *,
        patch_hash: str | None = None,
    ) -> None:
        if artifact_type not in ALLOWED_ARTIFACTS:
            raise PersistenceError("unsupported artifact type")
        try:
            with self.session_factory.begin() as session:
                if session.get(WorkflowRun, workflow_id) is None:
                    raise PersistenceError("unknown workflow ID")
                session.add(
                    WorkflowArtifact(
                        workflow_id=workflow_id,
                        artifact_type=artifact_type,
                        payload=_json(payload),
                        patch_hash=patch_hash,
                        created_at=_now(),
                    )
                )
        except PersistenceError:
            raise
        except SQLAlchemyError as exc:
            raise PersistenceError("artifact save failed") from exc

    def append_audit_event(
        self, workflow_id: str, event_type: str, metadata: dict[str, Any]
    ) -> None:
        try:
            with self.session_factory.begin() as session:
                if session.get(WorkflowRun, workflow_id) is None:
                    raise PersistenceError("unknown workflow ID")
                session.add(
                    AuditEvent(
                        workflow_id=workflow_id,
                        event_type=event_type,
                        metadata_json=_json(metadata),
                        created_at=_now(),
                    )
                )
        except PersistenceError:
            raise
        except SQLAlchemyError as exc:
            raise PersistenceError("audit event save failed") from exc

    def record_human_decision(
        self,
        workflow_id: str,
        decision: str,
        patch_hash: str,
        comment: str | None = None,
    ) -> dict[str, Any]:
        """Persist an immutable human decision bound to one patch hash."""
        if decision not in {"approved", "rejected"}:
            raise PersistenceError("human decision must be approved or rejected")
        try:
            with self.session_factory.begin() as session:
                run = session.get(WorkflowRun, workflow_id)
                if run is None:
                    raise PersistenceError("unknown workflow ID")
                if run.patch_hash != patch_hash:
                    raise PersistenceError("human decision patch hash is stale")
                existing = session.get(HumanReviewDecision, workflow_id)
                if existing is not None:
                    if (
                        existing.decision == decision
                        and existing.patch_hash == patch_hash
                    ):
                        return {
                            "decision": existing.decision,
                            "patch_hash": existing.patch_hash,
                            "comment": existing.comment,
                            "decided_at": existing.decided_at.isoformat() + "Z",
                        }
                    raise PersistenceError("a different human decision already exists")
                now = _now()
                row = HumanReviewDecision(
                    workflow_id=workflow_id,
                    decision=decision,
                    patch_hash=patch_hash,
                    comment=(comment[:2000] if comment else None),
                    decided_at=now,
                )
                session.add(row)
                session.add(
                    AuditEvent(
                        workflow_id=workflow_id,
                        event_type="human_" + decision,
                        metadata_json=_json(
                            {
                                "patch_hash": patch_hash,
                                "comment": comment[:2000] if comment else None,
                            }
                        ),
                        created_at=now,
                    )
                )
                return {
                    "decision": decision,
                    "patch_hash": patch_hash,
                    "comment": row.comment,
                    "decided_at": now.isoformat() + "Z",
                }
        except PersistenceError:
            raise
        except SQLAlchemyError as exc:
            raise PersistenceError("human decision persistence failed") from exc

    def get_run(self, workflow_id: str) -> dict[str, Any]:
        with self.session_factory() as session:
            run = session.get(WorkflowRun, workflow_id)
            if run is None:
                raise PersistenceError("unknown workflow ID")
            artifacts = session.scalars(
                select(WorkflowArtifact)
                .where(WorkflowArtifact.workflow_id == workflow_id)
                .order_by(WorkflowArtifact.created_at, WorkflowArtifact.id)
            ).all()
            decision = session.get(HumanReviewDecision, workflow_id)
            events = session.scalars(
                select(AuditEvent)
                .where(AuditEvent.workflow_id == workflow_id)
                .order_by(AuditEvent.created_at, AuditEvent.id)
            ).all()
            payload = _run_payload(run, artifacts, events)
            payload["human_decision"] = (
                {
                    "decision": decision.decision,
                    "patch_hash": decision.patch_hash,
                    "comment": decision.comment,
                    "decided_at": decision.decided_at.isoformat() + "Z",
                }
                if decision
                else None
            )
            return payload

    def list_runs(self, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
        if page < 1 or page_size < 1 or page_size > 100:
            raise PersistenceError(
                "page must be positive and page_size must be between 1 and 100"
            )
        with self.session_factory() as session:
            total = len(session.scalars(select(WorkflowRun.id)).all())
            rows = session.scalars(
                select(WorkflowRun)
                .order_by(WorkflowRun.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).all()
            return {
                "items": [_run_payload(run, [], []) for run in rows],
                "page": page,
                "page_size": page_size,
                "total": total,
            }


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _json(value: Any) -> str:
    return json.dumps(
        _scrub(_to_json(value)),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _to_json(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return value


def _scrub(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if SECRET_KEY.search(str(key)) else _scrub(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    return value


def _run_payload(
    run: WorkflowRun,
    artifacts: list[WorkflowArtifact],
    events: list[AuditEvent],
) -> dict[str, Any]:
    return {
        "workflow_id": run.id,
        "owner": run.owner,
        "repo": run.repo,
        "issue_number": run.issue_number,
        "status": run.status,
        "created_at": run.created_at.isoformat() + "Z",
        "updated_at": run.updated_at.isoformat() + "Z",
        "patch_hash": run.patch_hash,
        "idempotency_key": run.idempotency_key,
        "celery_task_id": run.celery_task_id,
        "artifacts": [
            {
                "type": item.artifact_type,
                "payload": json.loads(item.payload),
                "patch_hash": item.patch_hash,
                "created_at": item.created_at.isoformat() + "Z",
            }
            for item in artifacts
        ],
        "audit_events": [
            {
                "event_type": item.event_type,
                "metadata": json.loads(item.metadata_json),
                "created_at": item.created_at.isoformat() + "Z",
            }
            for item in events
        ],
    }
