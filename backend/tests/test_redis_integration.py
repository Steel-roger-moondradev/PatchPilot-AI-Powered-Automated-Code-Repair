"""Small real-broker smoke test, enabled by TEST_REDIS_URL."""

import os
from uuid import uuid4

import pytest
from celery.contrib.testing.worker import start_worker

from app.celery_app import celery_app


REDIS_URL = os.getenv("TEST_REDIS_URL")
pytestmark = pytest.mark.skipif(
    not REDIS_URL,
    reason="set TEST_REDIS_URL to run the Redis/Celery integration test",
)


def test_celery_can_execute_a_task_through_redis():
    previous_broker = celery_app.conf.broker_url
    previous_backend = celery_app.conf.result_backend
    celery_app.conf.update(
        broker_url=REDIS_URL,
        result_backend=REDIS_URL,
        task_always_eager=False,
    )

    task_name = f"patchpilot.tests.echo.{uuid4().hex}"

    @celery_app.task(name=task_name)
    def echo(value):
        return value

    try:
        with start_worker(
            celery_app,
            queues=["celery"],
            pool="solo",
            perform_ping_check=False,
            concurrency=1,
        ):
            result = echo.apply_async(args=["redis-ok"], queue="celery")
            assert result.get(timeout=15) == "redis-ok"
    finally:
        celery_app.conf.update(
            broker_url=previous_broker,
            result_backend=previous_backend,
        )
        celery_app.tasks.pop(task_name, None)
