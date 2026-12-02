from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import settings

# Point the app at a separate test database BEFORE app.db is imported, because
# app.db builds its engine from settings at import time.
_dev_url = make_url(settings.database_url)
_test_url = _dev_url.set(database=f"{_dev_url.database}_test")
settings.database_url = _test_url.render_as_string(hide_password=False)

from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from scripts import seed  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def test_db():
    """Create metering_test if missing and migrate it to head. Runs once per session."""
    admin = create_engine(_dev_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": _test_url.database}
        )
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{_test_url.database}"'))
    admin.dispose()

    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    yield
    engine.dispose()


@pytest.fixture
def clean_db(test_db):
    """Empty every table, then load the real seed data. Runs before each DB test."""
    assert engine.url.database.endswith("_test"), "refusing to wipe a non-test database"
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE usage_events, processed_events, subscriptions, tenants, plans "
                "RESTART IDENTITY CASCADE"
            )
        )
    seed.main()


@pytest.fixture
def client(clean_db):
    return TestClient(app)