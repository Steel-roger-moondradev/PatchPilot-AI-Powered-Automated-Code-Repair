"""Shared test fixtures."""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.main import app


@pytest.fixture
def client() -> TestClient:
    """Return an isolated synchronous test client for the API."""

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def postgres_test_db():
    """Provide an isolated PostgreSQL database for persistence tests."""

    database_url = os.getenv("TEST_DATABASE_URL")

    if not database_url:
        pytest.fail("TEST_DATABASE_URL environment variable is required")

    parsed_url = make_url(database_url)

    if (
        parsed_url.drivername != "postgresql+psycopg"
        or parsed_url.database != "patchpilot_test"
        or parsed_url.host
        not in {
            "postgres",
            "localhost",
            "127.0.0.1",
            "host.docker.internal",
        }
    ):
        pytest.fail(
            "TEST_DATABASE_URL must point to the local patchpilot_test PostgreSQL database"
        )

    engine = create_engine(database_url)

    def clear_tables():
        with engine.begin() as connection:
            connection.execute(
                text(
                    "TRUNCATE TABLE "
                    "human_review_decisions, audit_events, workflow_artifacts, workflow_runs "
                    "RESTART IDENTITY CASCADE"
                )
            )

    try:
        clear_tables()
        yield database_url
    finally:
        clear_tables()
        engine.dispose()
