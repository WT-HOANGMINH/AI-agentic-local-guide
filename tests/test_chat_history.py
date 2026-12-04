import time

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.auth_utils import get_current_user
from backend.database import Base
from backend.main import app
from backend.models.user import User
from backend.routes import ai_guide
from backend.services.auth_service import create_access_token, verify_access_token


def test_login_token_remains_valid_across_app_restarts_for_several_days():
    token = create_access_token({"sub": "1"})

    payload = verify_access_token(token)

    assert payload is not None
    assert payload["exp"] - time.time() > 6 * 24 * 60 * 60


def test_authenticated_chat_history_survives_session_cache_restart(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine)
    db = test_session()
    user = User(
        username="chat-history-user",
        email="chat-history-user@example.invalid",
        password="test-password",
    )
    other_user = User(
        username="chat-history-other",
        email="chat-history-other@example.invalid",
        password="test-password",
    )
    db.add_all([user, other_user])
    db.commit()
    db.refresh(user)
    db.refresh(other_user)
    db.close()

    active_user = {"value": user}
    previous_overrides = app.dependency_overrides.copy()
    previous_session_factory = ai_guide.SessionLocal
    app.dependency_overrides[get_current_user] = lambda: active_user["value"]
    app.dependency_overrides[ai_guide.get_optional_current_user] = (
        lambda: active_user["value"]
    )
    monkeypatch.setattr(ai_guide, "SessionLocal", test_session)
    observed_histories = []

    async def compute(*args):
        state = args[1]
        observed_histories.append(list(state.history))
        return {
            "text": "Câu trả lời đã lưu",
            "steps": [],
            "intent": "general",
            "confidence": 1.0,
            "router": "local",
        }

    monkeypatch.setattr(ai_guide, "_compute_request", compute)
    monkeypatch.setattr(
        ai_guide,
        "_apply_llm",
        lambda *args: args[2]["text"],
    )

    try:
        client = TestClient(app)
        first = client.post(
            "/api/ai-guide/chat",
            json={"message": "Tôi muốn đi Đà Nẵng", "session_id": "saved-session"},
        )
        assert first.status_code == 200, first.text

        ai_guide.SESSIONS.pop((user.id, "saved-session"), None)
        second = client.post(
            "/api/ai-guide/chat",
            json={"message": "Gợi ý giúp tôi", "session_id": "saved-session"},
        )
        assert second.status_code == 200, second.text
        assert observed_histories[1] == [
            {"role": "user", "content": "Tôi muốn đi Đà Nẵng"},
            {"role": "assistant", "content": "Câu trả lời đã lưu"},
        ]

        listing = client.get("/api/ai-guide/history")
        assert listing.status_code == 200
        assert len(listing.json()["conversations"]) == 1
        detail = client.get("/api/ai-guide/history/saved-session")
        assert detail.status_code == 200
        assert len(detail.json()["messages"]) == 4

        active_user["value"] = other_user
        assert client.get("/api/ai-guide/history").json()["conversations"] == []
        assert client.get(
            "/api/ai-guide/history/saved-session"
        ).status_code == 404

        active_user["value"] = user
        reset = client.post(
            "/api/ai-guide/reset",
            json={"session_id": "saved-session"},
        )
        assert reset.status_code == 200
        assert client.get("/api/ai-guide/history").json()["conversations"] == []
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        ai_guide.SESSIONS.pop((user.id, "saved-session"), None)
        ai_guide.SESSIONS.pop((other_user.id, "saved-session"), None)
        ai_guide.SessionLocal = previous_session_factory
        engine.dispose()


def test_invalid_chat_token_is_not_treated_as_an_unsaved_guest():
    response = TestClient(app).post(
        "/api/ai-guide/chat",
        headers={"Authorization": "Bearer expired-or-invalid"},
        json={"message": "Xin chào"},
    )

    assert response.status_code == 401
