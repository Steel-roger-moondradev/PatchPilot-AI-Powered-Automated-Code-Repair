"""Small tests for workflow logging and evaluation rate helpers."""

import logging

import pytest

from evaluation.metrics import success_rate
from app.services.observability import log_stage


def test_success_rate_handles_empty_and_valid_samples():
    assert success_rate(0, 0) == 0.0
    assert success_rate(3, 4) == 0.75
    assert success_rate(4, 4) == 1.0


@pytest.mark.parametrize(
    ("successes", "total"),
    [(-1, 2), (3, 2), (0, -1)],
)
def test_success_rate_rejects_invalid_counts(successes, total):
    with pytest.raises(ValueError):
        success_rate(successes, total)


def test_log_stage_exposes_correlation_fields_without_payloads(caplog):
    with caplog.at_level(logging.INFO, logger="patchpilot.workflow"):
        log_stage(
            workflow_id="wf-123",
            node="repository_explorer",
            status="completed",
            duration_ms=23,
            retry_count=1,
        )

    record = caplog.records[-1]
    assert record.patchpilot == {
        "workflow_id": "wf-123",
        "node": "repository_explorer",
        "status": "completed",
        "duration_ms": 23,
        "retry_count": 1,
    }
    assert "wf-123" in record.getMessage()
