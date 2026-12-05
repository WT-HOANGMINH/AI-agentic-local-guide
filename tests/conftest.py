import os
import tempfile
import uuid
from pathlib import Path

import pytest


_TEST_DB_PATH = Path(tempfile.gettempdir()) / (
    f"danangguide-pytest-{uuid.uuid4().hex}.sqlite3"
)

# Set this before test modules import backend.database; never inherit a developer
# or CI DATABASE_URL that could point at a shared or production database.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_PATH.as_posix()}"


@pytest.fixture(scope="session", autouse=True)
def create_isolated_test_schema():
    from backend.database import Base, engine
    from backend.main import app  # noqa: F401

    Base.metadata.create_all(bind=engine)
    yield

    engine.dispose()
    try:
        _TEST_DB_PATH.unlink()
    except FileNotFoundError:
        pass
