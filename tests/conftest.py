"""Shared fixtures for isolated MongoDB application-data tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

os.environ["BREWNEST_TESTING"] = "1"

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from brewnest.mongo_db import (
    MongoDatabaseError,
    close_mongo_client,
    get_mongo_client,
    override_app_database,
)
from mongo_helpers import PRODUCTION_APP_DB_NAME, TEST_APP_DB_NAME


@pytest.fixture
def mongo_test_db():
    """Use a dedicated MongoDB database and never touch Atlas seed data."""
    if TEST_APP_DB_NAME == PRODUCTION_APP_DB_NAME:
        pytest.fail("Test database name must not match the application database.")

    try:
        client = get_mongo_client()
    except MongoDatabaseError as exc:
        pytest.fail(f"MongoDB is required for these tests: {exc}")

    client.drop_database(TEST_APP_DB_NAME)
    database = client[TEST_APP_DB_NAME]
    override_app_database(database)
    try:
        yield database
    finally:
        override_app_database(None)
        client.drop_database(TEST_APP_DB_NAME)


def pytest_sessionfinish(session, exitstatus) -> None:  # noqa: ARG001
    close_mongo_client()
