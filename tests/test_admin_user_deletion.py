import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.database import Base, get_db
from backend.main import app
from backend.models.ai_chat import AIChatConversation, AIChatMessage
from backend.models.favorite import Favorite
from backend.models.itinerary import Itinerary, ItineraryIdempotency, ItineraryItem
from backend.models.place import Place
from backend.models.preference import UserPreference
from backend.models.user import OAuthIdentity, User
from backend.services.auth_service import create_access_token


def seed_account_data(db, user, place):
    itinerary = Itinerary(user_id=user.id, title="Trip")
    conversation = AIChatConversation(user_id=user.id, session_id="session", title="Trip chat")
    db.add_all([itinerary, conversation])
    db.flush()
    db.add_all([
        ItineraryItem(itinerary_id=itinerary.id, place_id=place.id),
        ItineraryIdempotency(
            user_id=user.id,
            idempotency_key="itinerary-request",
            request_hash="synthetic",
            itinerary_id=itinerary.id,
        ),
        AIChatMessage(conversation_id=conversation.id, role="user", content="Hello"),
        Favorite(user_id=user.id, place_id=place.id),
        UserPreference(user_id=user.id),
        OAuthIdentity(user_id=user.id, provider="facebook", subject=f"test-app:{user.id}"),
    ])


@pytest.mark.parametrize("foreign_keys", [False, True])
def test_admin_deletes_only_target_account_and_owned_data(monkeypatch, foreign_keys):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    if foreign_keys:
        @event.listens_for(engine, "connect")
        def enforce_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

    def test_database():
        with Session(engine) as db:
            yield db

    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            admin = User(username="admin", password="synthetic", role="admin")
            target = User(username="target", password="synthetic")
            other = User(username="other", password="synthetic")
            place = Place(name="Test place", category="tourist_attraction", address="Test address")
            db.add_all([admin, target, other, place])
            db.flush()
            seed_account_data(db, target, place)
            seed_account_data(db, other, place)
            admin_id, target_id, other_id, place_id = admin.id, target.id, other.id, place.id
            db.commit()

        monkeypatch.setitem(app.dependency_overrides, get_db, test_database)
        admin_token = create_access_token({"sub": str(admin_id)})
        other_token = create_access_token({"sub": str(other_id)})
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        path = f"/users/{target_id}"

        with TestClient(app) as client:
            assert client.delete(path).status_code == 401
            assert client.delete(path, headers={"Authorization": f"Bearer {other_token}"}).status_code == 403
            assert client.delete(f"/users/{admin_id}", headers=admin_headers).status_code == 400
            assert client.delete(path, headers=admin_headers).status_code == 200
            assert client.delete(path, headers=admin_headers).status_code == 404

        with Session(engine) as db:
            assert db.get(User, target_id) is None
            assert db.get(User, admin_id) is not None
            assert db.get(User, other_id) is not None
            assert db.get(Place, place_id) is not None

            for model in (Itinerary, ItineraryIdempotency, AIChatConversation, Favorite, UserPreference, OAuthIdentity):
                assert db.scalars(select(model.user_id)).all() == [other_id]

            itinerary_item = db.scalars(select(ItineraryItem)).one()
            chat_message = db.scalars(select(AIChatMessage)).one()
            assert itinerary_item.itinerary.user_id == other_id
            assert chat_message.conversation.user_id == other_id
    finally:
        engine.dispose()
