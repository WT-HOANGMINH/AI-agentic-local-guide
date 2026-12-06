from datetime import date
from contextlib import nullcontext
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from types import SimpleNamespace

from backend import database as database_module
from backend import main
from backend.main import app
from backend.database import Base, engine
from backend.models.place import Place, PlacePrice
from backend.routes import ai_guide, auth
from backend.routes.ai_guide import ChatRequest
from backend.services import llm_service


def test_request_analysis_uses_validated_json_and_conversation_history(monkeypatch):
    request = {}

    def chat_once(messages, **kwargs):
        request["messages"] = messages
        request["kwargs"] = kwargs
        return '{"intent":"general","confidence":0.97,"requires_local_data":false}'

    monkeypatch.setattr(llm_service, "_chat_once", chat_once)

    result = llm_service.analyze_request(
        "Mặc gì cho chuyến đi?",
        history=[
            {"role": "user", "content": "Tôi đi Đà Nẵng 3 ngày"},
            {"role": "assistant", "content": "Mình có thể giúp bạn chuẩn bị."},
        ],
    )

    assert result.intent == "general"
    assert result.requires_local_data is False
    assert request["kwargs"]["schema"]["title"] == "RequestAnalysis"
    prompt = str(request["messages"])
    assert "Tôi đi Đà Nẵng 3 ngày" in prompt
    assert "Mặc gì cho chuyến đi?" in prompt


def test_chat_request_requires_latitude_and_longitude_as_a_pair():
    assert ChatRequest(message="Tìm quán gần tôi").latitude is None
    with pytest.raises(ValueError):
        ChatRequest(message="Tìm quán gần tôi", latitude=16.0)
    with pytest.raises(ValueError):
        ChatRequest(message="Tìm quán gần tôi", longitude=108.0)


def test_explicit_local_database_url_does_not_fall_back_to_sqlite(monkeypatch):
    attempted_urls = []

    def fail_to_connect(url):
        attempted_urls.append(url)
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(database_module, "connect_database", fail_to_connect)

    with pytest.raises(RuntimeError, match="database unavailable"):
        database_module.connect_local_database(
            "postgresql://local-user@127.0.0.1/guide"
        )

    assert attempted_urls == [
        "postgresql+psycopg://local-user@127.0.0.1/guide"
    ]


def test_database_readiness_reports_engine_and_active_place_count(monkeypatch):
    class FakeConnection:
        def execute(self, query, params=None):
            return SimpleNamespace(scalar_one=lambda: 249)

    fake_connection = FakeConnection()
    monkeypatch.setattr(
        main,
        "engine",
        SimpleNamespace(
            dialect=SimpleNamespace(name="postgresql"),
            connect=lambda: nullcontext(fake_connection),
        ),
    )

    assert main.database_test() == {
        "status": "OK",
        "database": "postgresql",
        "active_places_count": 249,
    }


def test_database_readiness_returns_service_unavailable_on_query_failure(monkeypatch):
    class FailedConnection:
        def execute(self, query, params=None):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(
        main,
        "engine",
        SimpleNamespace(
            dialect=SimpleNamespace(name="postgresql"),
            connect=lambda: nullcontext(FailedConnection()),
        ),
    )

    with pytest.raises(main.HTTPException) as error:
        main.database_test()

    assert error.value.status_code == 503


def test_database_health_reports_live_danang_counts_without_out_of_scope_rows(monkeypatch):
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    session = sessionmaker(bind=test_engine)()
    session.add_all([
        Place(
            name="Da Nang attraction",
            category="tourist_attraction",
            address="Sơn Trà, Đà Nẵng",
            latitude=16.1,
            longitude=108.2,
            is_active=True,
        ),
        Place(
            name="Da Nang restaurant",
            category="restaurant",
            address="Da Nang",
            is_active=True,
        ),
        Place(
            name="Hoi An restaurant",
            category="restaurant",
            address="Hội An, Quảng Nam",
            zone="hoi_an",
            is_active=True,
        ),
        Place(
            name="Inactive Da Nang cafe",
            category="cafe",
            address="Đà Nẵng",
            is_active=False,
        ),
    ])
    session.flush()
    restaurant = session.query(Place).filter_by(name="Da Nang restaurant").one()
    session.add(PlacePrice(
        place_id=restaurant.id,
        item_name="meal",
        price_min_vnd=50_000,
        price_max_vnd=70_000,
        currency="VND",
        unit="portion",
        source_url="https://example.test/menu",
        verified_at=date(2025, 1, 1),
    ))
    session.commit()
    session.close()
    monkeypatch.setattr(main, "engine", test_engine)

    try:
        response = TestClient(app).get("/api/health/database")
        assert response.status_code == 200
        assert response.json() == {
            "status": "OK",
            "database": "sqlite",
            "scope": "Da Nang",
            "counts": {
                "total_places": 4,
                "active_places": 3,
                "active_danang_pois": 2,
                "restaurants": 1,
                "attractions": 1,
                "valid_coordinates": 1,
                "pois_with_price_records": 1,
            },
        }
    finally:
        test_engine.dispose()


def test_database_health_does_not_return_success_when_database_is_unavailable(monkeypatch):
    class FailedEngine:
        dialect = SimpleNamespace(name="postgresql")

        def connect(self):
            raise RuntimeError("connection string must not be exposed")

    monkeypatch.setattr(main, "engine", FailedEngine())

    response = TestClient(app).get("/api/health/database")

    assert response.status_code == 503
    assert "connection string" not in response.text


def test_count_question_uses_live_database_and_da_nang_filter(monkeypatch):
    test_engine = create_engine("sqlite://")
    Base.metadata.create_all(test_engine)
    session = sessionmaker(bind=test_engine)()
    session.add_all([
        Place(
            name="Da Nang restaurant",
            category="restaurant",
            address="Hải Châu, Đà Nẵng",
            latitude=16.06,
            longitude=108.22,
            is_active=True,
        ),
        Place(
            name="Da Nang Son Tra attraction",
            category="tourist_attraction",
            address="Bãi biển Mỹ Khê",
            zone="son_tra",
            latitude=16.1,
            longitude=108.25,
            is_active=True,
        ),
        Place(
            name="Son Tra peninsula attraction",
            category="tourist_attraction",
            address="Đỉnh Bàn Cờ",
            zone="son_tra_ban_dao",
            latitude=16.11,
            longitude=108.27,
            is_active=True,
        ),
        Place(
            name="Inactive Da Nang attraction",
            category="tourist_attraction",
            address="Sơn Trà, Đà Nẵng",
            is_active=False,
        ),
        Place(
            name="Hoi An restaurant",
            category="restaurant",
            address="Hội An, Quảng Nam",
            zone="hoi_an",
            is_active=True,
        ),
    ])
    session.commit()
    monkeypatch.setattr(ai_guide, "SessionLocal", lambda: session)
    monkeypatch.setattr(
        ai_guide,
        "_route",
        lambda *_args: (_ for _ in ()).throw(
            AssertionError("count questions must not fall through to NLU")
        ),
    )

    try:
        result = ai_guide._compute(
            "Có bao nhiêu nhà hàng ở Đà Nẵng?",
            ai_guide.State(),
        )
        assert "1 nhà hàng" in result["text"]
        assert result["router"] == "database"
        assert result["_skip_llm"] is True

        all_places = ai_guide._compute(
            "Hiện tại database có bao nhiêu địa điểm?",
            ai_guide.State(),
        )
        assert "5 địa điểm tổng cộng" in all_places["text"]
        assert "4 đang hoạt động" in all_places["text"]
        assert "Trong phạm vi Đà Nẵng có 3 địa điểm đang hoạt động" in all_places["text"]
        assert "3 địa điểm có tọa độ hợp lệ" in all_places["text"]
        assert "đang hoạt động đang hoạt động" not in all_places["text"]

        son_tra = ai_guide._compute(
            "Có bao nhiêu địa điểm ở Sơn Trà?",
            ai_guide.State(),
        )
        assert son_tra["text"] == "Có 2 địa điểm đang hoạt động tại Sơn Trà."
        assert "sqlite" not in son_tra["text"].lower()

        all_restaurants = ai_guide._compute(
            "Có bao nhiêu nhà hàng trong database?",
            ai_guide.State(),
        )
        assert "2 nhà hàng đang hoạt động tổng cộng" in all_restaurants["text"]
        assert "trong phạm vi Đà Nẵng có 1" in all_restaurants["text"]
    finally:
        test_engine.dispose()


def test_nearby_query_forces_local_route_when_classifier_says_general(monkeypatch):
    observed = {}

    class FakeDatabase:
        def close(self):
            pass

    def respond(state, message, intent, confidence, db, **kwargs):
        observed.update(intent=intent, pos=state.pos, lat=kwargs["lat"], lng=kwargs["lng"])
        return {"text": "Verified nearby places", "steps": []}

    monkeypatch.setattr(ai_guide, "_route", lambda message, state: ("general", 0.9, "ollama"))
    monkeypatch.setattr(ai_guide, "SessionLocal", FakeDatabase)
    monkeypatch.setattr(ai_guide, "respond", respond)

    result = ai_guide._compute(
        "Find places near here",
        ai_guide.State(),
        16.06,
        108.22,
    )

    assert result["intent"] == "attraction"
    assert result["router"] == "local"
    assert observed == {
        "intent": "attraction",
        "pos": (16.06, 108.22),
        "lat": 16.06,
        "lng": 108.22,
    }


def test_general_chat_uses_llm_analysis_without_intent_classifier(monkeypatch):
    monkeypatch.setattr(ai_guide, "is_ollama_available", lambda: True)
    monkeypatch.setattr(
        ai_guide,
        "analyze_request",
        lambda message, history: llm_service.RequestAnalysis(
            intent="general",
            confidence=0.97,
            requires_local_data=False,
        ),
    )
    monkeypatch.setattr(
        ai_guide,
        "predict_intent",
        lambda message: (_ for _ in ()).throw(
            AssertionError("classifier should not route LLM-analyzed requests")
        ),
    )
    monkeypatch.setattr(
        ai_guide,
        "ask_llm",
        lambda message, history=None, grounded_answer=None: (
            "Bạn nên chuẩn bị trang phục thoải mái."
        ),
    )

    response = TestClient(app).post(
        "/api/ai-guide/chat",
        json={"message": "Tôi nên mặc gì khi đi du lịch?"},
    )

    assert response.status_code == 200
    assert response.json()["intent"] == "general"
    assert response.json()["reply"] == "Bạn nên chuẩn bị trang phục thoải mái."


def test_verified_nearby_results_skip_llm_rewriting(monkeypatch):
    monkeypatch.setattr(ai_guide, "is_ollama_available", lambda: True)

    mode = ai_guide._llm_mode({
        "_skip_llm": True,
        "status": "completed",
        "intent": "attraction",
        "text": "Khoảng cách Haversine và thứ tự POI",
    })

    assert mode == "skip"


def test_ollama_stream_yields_only_user_facing_model_output(monkeypatch):
    request = {}

    def stream_chat(messages, **kwargs):
        request["messages"] = messages
        yield "Câu trả lời"
        yield " đã xác minh"

    monkeypatch.setattr(llm_service, "_stream_chat", stream_chat)

    result = list(llm_service.stream_grounded_answer("Câu hỏi", "Dữ liệu thật"))

    assert result == ["Câu trả lời", " đã xác minh"]
    assert "Dữ liệu thật" in str(request["messages"])


def test_ollama_stream_chat_finishes_think_stripper(monkeypatch):
    class FakeResponse:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def iter_lines(self):
            yield b'{"message":{"content":"Hello "},"done":false}'
            yield b'{"message":{"content":"<think>private</think>world"},"done":true}'

    class FakeClient:
        def stream(self, *_args, **_kwargs):
            return FakeResponse()

    config = SimpleNamespace(base_url="http://ollama", timeout=10)
    monkeypatch.setattr(llm_service, "get_ollama_config", lambda: config)
    monkeypatch.setattr(llm_service, "_require_available", lambda _config: None)
    monkeypatch.setattr(llm_service, "_build_payload", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(llm_service, "_get_client", lambda _base_url: FakeClient())

    result = list(llm_service._stream_chat([], num_predict=16))

    assert "".join(result) == "Hello world"


def test_local_frontend_origin_can_use_session_cookie():
    client = TestClient(app)
    response = client.post(
        "/auth/logout",
        headers={"Origin": "http://127.0.0.1:5500"},
        cookies={"danang_session": "test-session"},
    )
    assert response.status_code == 204


def test_untrusted_origin_is_rejected_for_session_cookie():
    client = TestClient(app)
    response = client.post(
        "/auth/logout",
        headers={"Origin": "https://untrusted.example"},
        cookies={"danang_session": "test-session"},
    )
    assert response.status_code == 403


def test_production_csrf_allows_configured_frontend_origin(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FRONTEND_URL", "https://guide.example")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://api.example")
    response = TestClient(app).post(
        "/auth/logout",
        headers={"Origin": "https://guide.example"},
        cookies={"danang_session": "test-session"},
    )
    assert response.status_code == 204


def test_production_csrf_allows_configured_frontend_origin_with_path(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FRONTEND_URL", "https://guide.example/app")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://api.example")
    response = TestClient(app).post(
        "/auth/logout",
        headers={"Origin": "https://guide.example"},
        cookies={"danang_session": "test-session"},
    )
    assert response.status_code == 204


def test_production_csrf_rejects_unconfigured_origin(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("FRONTEND_URL", "https://guide.example")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://api.example")
    response = TestClient(app).post(
        "/auth/logout",
        headers={"Origin": "https://attacker.example"},
        cookies={"danang_session": "test-session"},
    )
    assert response.status_code == 403


def test_chat_stream_marks_non_streaming_fallback(monkeypatch):
    monkeypatch.setattr(ai_guide, "is_ollama_available", lambda: False)
    monkeypatch.setattr(
        ai_guide,
        "_compute",
        lambda message, state, lat=None, lng=None, on_step=None: {
            "steps": ["Đang truy cập dữ liệu"],
            "text": "Suggested places",
            "intent": "attraction",
            "confidence": 1.0,
            "status": "completed",
            "suggestions": [],
        },
    )

    client = TestClient(app)
    response = client.post(
        "/api/ai-guide/chat-stream",
        json={"message": "places", "session_id": "stream-fallback-test"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert '"type": "result"' in response.text
    assert '"streaming": false' in response.text
    assert '"phase": "received"' in response.text
    assert '"phase": "analyzing"' in response.text
    assert '"phase": "analyzed"' in response.text
    assert '"completed": true' in response.text
    assert '"text": "Đã truy cập dữ liệu"' in response.text
    assert (
        response.text.index('"phase": "received"')
        < response.text.index('"phase": "analyzing"')
    )
    assert (
        response.text.index('"phase": "analyzing"')
        < response.text.index('"phase": "analyzed"')
    )
    assert (
        response.text.index('"phase": "analyzed"')
        < response.text.index('"completed": true')
    )
    assert "Gemini" not in response.text
    assert '"type": "token"' not in response.text
    assert '"type": "done"' in response.text


def test_chat_stream_hides_place_count_in_progress_step(monkeypatch):
    monkeypatch.setattr(ai_guide, "is_ollama_available", lambda: False)
    monkeypatch.setattr(
        ai_guide,
        "_compute",
        lambda message, state, lat=None, lng=None, on_step=None: {
            "steps": ["Đang truy cập cơ sở dữ liệu địa điểm (49 địa điểm)"],
            "text": "Suggested places",
            "intent": "attraction",
            "confidence": 1.0,
            "status": "completed",
            "suggestions": [],
        },
    )

    response = TestClient(app).post(
        "/api/ai-guide/chat-stream",
        json={"message": "places", "session_id": "stream-place-count-test"},
    )

    assert response.status_code == 200
    assert '"text": "Đã truy cập cơ sở dữ liệu địa điểm"' in response.text
    assert "(49 địa điểm)" not in response.text


def test_google_oauth_reports_missing_configuration(monkeypatch):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "")
    response = TestClient(app).get("/auth/google/url")
    assert response.status_code == 503
    assert "GOOGLE_CLIENT_ID" in response.json()["error"]


def test_google_oauth_url_uses_state_cookie(monkeypatch):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv(
        "GOOGLE_REDIRECT_URI",
        "https://guide.example/auth/google/callback",
    )
    response = TestClient(app).get("/auth/google/url")
    assert response.status_code == 200
    assert response.json()["auth_url"].startswith(
        "https://accounts.google.com/o/oauth2/v2/auth?"
    )
    assert "google_oauth_state=" in response.headers["set-cookie"]
    assert "state=" in response.json()["auth_url"]
    assert "redirect_uri=https%3A%2F%2Fguide.example%2Fauth%2Fgoogle%2Fcallback" in response.json()["auth_url"]


def test_google_oauth_rejects_missing_production_redirect_uri(monkeypatch):
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setattr(auth, "IS_PRODUCTION", True)
    monkeypatch.delenv("GOOGLE_REDIRECT_URI", raising=False)

    response = TestClient(app).get("/auth/google/url")

    assert response.status_code == 503
    assert "GOOGLE_REDIRECT_URI" in response.json()["error"]


def test_google_oauth_callback_rejects_missing_state():
    response = TestClient(app).get(
        "/auth/google/callback",
        params={"code": "test-code", "state": "unmatched-state"},
    )
    assert response.status_code == 400


def test_google_oauth_callback_exchanges_code_and_creates_session(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(auth, "GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setattr(auth, "GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv(
        "GOOGLE_REDIRECT_URI",
        "http://127.0.0.1:8000/auth/google/callback",
    )
    monkeypatch.setenv("FRONTEND_URL", "")
    monkeypatch.setenv("PUBLIC_ORIGIN", "")
    monkeypatch.setattr(
        auth.httpx,
        "post",
        lambda *args, **kwargs: SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"id_token": "verified-google-id-token"},
        ),
    )
    monkeypatch.setattr(
        auth.id_token,
        "verify_oauth2_token",
        lambda *args, **kwargs: {
            "email": "google.oauth.callback@example.com",
            "email_verified": True,
            "name": "OAuth Callback",
            "sub": "google-oauth-callback-subject",
        },
    )
    client = TestClient(app)
    state = "test-google-state"
    client.cookies.set(auth.STATE_COOKIE, state)

    response = client.get(
        "/auth/google/callback",
        params={"code": "authorization-code", "state": state},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].endswith(
        "/app/index.html?auth=success&provider=google"
    )
    assert "danang_session=" in response.headers["set-cookie"]
    assert f"{auth.STATE_COOKIE}=" in response.headers["set-cookie"]


def test_database_readiness_reports_engine_and_place_count():
    response = TestClient(app).get("/db-test")

    assert response.status_code == 200
    assert response.json()["database"] == engine.dialect.name
    assert isinstance(response.json()["active_places_count"], int)


def test_production_oauth_session_cookie_supports_cross_site_frontend(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(auth, "IS_PRODUCTION", True)
    user = SimpleNamespace(id=1, username="oauth-user", role="user")
    response = auth._oauth_session_response(user, "google")

    session_cookie = response.headers["set-cookie"].lower()
    assert "samesite=none" in session_cookie
    assert "secure" in session_cookie
    assert "httponly" in session_cookie


def test_oauth_redirect_uses_separate_frontend_domain(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", "https://danang-guide.onrender.com")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://ai-agentic-local-guide-3.onrender.com")

    redirect_url = auth._oauth_redirect_url("google", success=True)

    assert redirect_url == (
        "https://danang-guide.onrender.com/index.html"
        "?auth=success&provider=google"
    )


def test_oauth_redirect_keeps_app_path_for_same_origin_frontend(monkeypatch):
    monkeypatch.setenv("FRONTEND_URL", "https://guide.example")
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://guide.example")

    redirect_url = auth._oauth_redirect_url("google", success=True)

    assert redirect_url == (
        "https://guide.example/app/index.html"
        "?auth=success&provider=google"
    )


def test_facebook_oauth_reports_missing_configuration(monkeypatch):
    monkeypatch.delenv("FACEBOOK_APP_ID", raising=False)
    monkeypatch.delenv("FACEBOOK_APP_SECRET", raising=False)
    response = TestClient(app).get("/auth/facebook/url")
    assert response.status_code == 503
    assert "FACEBOOK_APP_ID" in response.json()["error"]


def test_facebook_oauth_callback_rejects_missing_state():
    response = TestClient(app).get(
        "/auth/facebook/callback",
        params={"code": "test-code", "state": "unmatched-state"},
    )
    assert response.status_code == 400


def test_facebook_oauth_url_uses_state_cookie(monkeypatch):
    monkeypatch.setenv("FACEBOOK_APP_ID", "test-app-id")
    monkeypatch.setenv("FACEBOOK_APP_SECRET", "test-app-secret")
    response = TestClient(app).get("/auth/facebook/url")
    assert response.status_code == 200
    assert response.json()["auth_url"].startswith(
        "https://www.facebook.com/v24.0/dialog/oauth?"
    )
    assert "facebook_oauth_state=" in response.headers["set-cookie"]
    assert "state=" in response.json()["auth_url"]
