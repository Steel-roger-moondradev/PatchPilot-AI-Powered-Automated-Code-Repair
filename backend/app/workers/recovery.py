"""One-shot recovery for queued workflows whose publish may have been interrupted.

Run periodically from a scheduler, or manually after an API/broker interruption:
    python -m app.workers.recovery
"""

from app.config import get_settings
from app.services.persistence import PersistenceService
from app.workers.workflow_tasks import execute_workflow


def recover_stale_queued_workflows() -> int:
    persistence = PersistenceService(get_settings())
    try:
        pending = persistence.list_stale_queued_runs(older_than_seconds=120)
        for run in pending:
            execute_workflow.apply_async(
                args=[
                    run["workflow_id"],
                    run["owner"],
                    run["repo"],
                    run["issue_number"],
                ],
                task_id=run["celery_task_id"],
            )
        return len(pending)
    finally:
        persistence.engine.dispose()


if __name__ == "__main__":
    print(f"Re-enqueued {recover_stale_queued_workflows()} stale queued workflow(s).")
