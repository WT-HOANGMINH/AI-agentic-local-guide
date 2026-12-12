import os
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest


TEST_DB_PATH = Path(tempfile.gettempdir()) / f"danangguide-test-{uuid4().hex}.sqlite3"
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"


@pytest.fixture(scope="session", autouse=True)
def prepare_test_database():
    from backend.database import Base, engine
    from backend.main import app  # noqa: F401

    assert engine.dialect.name == "sqlite"
    assert Path(engine.url.database).resolve() == TEST_DB_PATH.resolve()
    try:
        Base.metadata.create_all(bind=engine)
        yield
    finally:
        engine.dispose()
        TEST_DB_PATH.unlink(missing_ok=True)
