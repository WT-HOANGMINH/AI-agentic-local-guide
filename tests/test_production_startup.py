import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect

from backend import main
from backend.services import llm_service


@pytest.fixture
def startup_engine(monkeypatch):
    database = create_engine("sqlite://")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ENABLE_DEMO_ADMIN", "true")
    monkeypatch.setattr(main, "engine", database)
    monkeypatch.setattr(llm_service, "warmup_ollama", lambda: None)
    try:
        yield database
    finally:
        database.dispose()


def test_production_startup_checks_schema_without_writing(startup_engine):
    main.Base.metadata.create_all(startup_engine)
    statements = []

    @event.listens_for(startup_engine, "before_cursor_execute")
    def record_statement(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement)

    main.startup_event()

    assert len(statements) == len(main.Base.metadata.tables)
    assert all(statement.lstrip().startswith("SELECT ") for statement in statements)


def test_production_startup_requires_oauth_table_without_creating_it(startup_engine):
    existing_tables = [
        table for table in main.Base.metadata.sorted_tables if table.name != "oauth_identities"
    ]
    main.Base.metadata.create_all(startup_engine, tables=existing_tables)

    with pytest.raises(RuntimeError, match=r"readiness check failed \(oauth_identities\)"):
        main.startup_event()

    assert not inspect(startup_engine).has_table("oauth_identities")


@pytest.mark.parametrize("existing_users_table", [False, True])
def test_production_startup_rejects_missing_schema_without_repairing_it(
    startup_engine, existing_users_table,
):
    tables = [table for table in main.Base.metadata.sorted_tables if table.name != "users"]
    main.Base.metadata.create_all(startup_engine, tables=tables)
    if existing_users_table:
        with startup_engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")

    with pytest.raises(RuntimeError, match=r"readiness check failed \(users\)"):
        main.startup_event()

    schema = inspect(startup_engine)
    if existing_users_table:
        assert [column["name"] for column in schema.get_columns("users")] == ["id"]
    else:
        assert not schema.has_table("users")


@pytest.mark.parametrize(
    ("origin", "expected_status"),
    [
        ("https://guide.example.test", 200),
        ("https://api.example.test", 200),
        ("http://localhost:5173", 400),
        ("http://127.0.0.1:5500", 400),
        ("https://unconfigured.example.test", 400),
    ],
)
def test_production_cors_requires_configured_https_origin(monkeypatch, origin, expected_status):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FRONTEND_URL", "https://guide.example.test/app")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://api.example.test:443")
    monkeypatch.setenv("APP_URL", "http://localhost:5173")
    monkeypatch.delenv("API_BASE_URL", raising=False)
    app = FastAPI()
    app.add_middleware(CORSMiddleware, **main._cors_origin_options(), allow_methods=["POST"])

    response = TestClient(app).options(
        "/auth/login",
        headers={"Origin": origin, "Access-Control-Request-Method": "POST"},
    )

    assert response.status_code == expected_status
    assert response.headers.get("access-control-allow-origin") == (
        origin if expected_status == 200 else None
    )
