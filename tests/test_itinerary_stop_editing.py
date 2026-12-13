import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.auth_utils import get_current_user
from backend.database import Base, get_db
from backend.main import app
from backend.models.place import Place
from backend.models.user import User


@pytest.fixture
def saved_trips(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions.begin() as db:
        user = User(username="stop-editor", email="stop-editor@example.com", password="test")
        places = [
            Place(name=name, address="Đà Nẵng", category="tourist_attraction", is_active=True)
            for name in ("Bãi biển Mỹ Khê", "Ngũ Hành Sơn", "Bảo tàng Chăm")
        ]
        db.add_all([user, *places])
        db.flush()
        owner_id = user.id
        place_ids = [place.id for place in places]

    def override_db():
        with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: User(id=owner_id))
    client = TestClient(app)
    try:
        yield client, place_ids
    finally:
        client.close()
        engine.dispose()


def test_add_place_to_selected_day_without_overwriting_other_days(saved_trips):
    client, (beach, mountain, _) = saved_trips
    invalid = client.post("/itineraries/", json={
        "title": "Chuyến đi không hợp lệ",
        "total_days": 2,
        "items": [{"place_id": beach, "day_number": 3}],
    })
    assert invalid.status_code == 400
    assert client.get("/itineraries/").json()["total"] == 0

    created = client.post("/itineraries/", json={
        "title": "Cuối tuần",
        "total_days": 2,
        "start_date": "2026-12-20",
        "items": [{"place_id": beach, "day_number": 2}],
    })
    assert created.status_code == 201
    url = f"/itineraries/{created.json()['id']}"
    for place_id, day, order in ((beach, 1, 1), (mountain, 2, 2)):
        added = client.post(url + "/items", json={"place_id": place_id, "day_number": day})
        assert added.status_code == 201, added.text
        assert added.json()["day_number"] == day
        assert added.json()["order_index"] == order

    assert client.post(url + "/items", json={"place_id": beach, "day_number": 2}).status_code == 409
    assert client.post(url + "/items", json={"place_id": beach, "day_number": 3}).status_code == 400
    items = client.get(url).json()["items"]
    assert [(row["day_number"], row["place_id"]) for row in items] == [
        (1, beach), (2, beach), (2, mountain),
    ]


def test_delete_one_ai_stop_updates_both_sources_and_preserves_neighbors(saved_trips):
    client, (beach, _, _) = saved_trips
    created = client.post("/itineraries/from-chat", json={
        "itinerary": {
            "title": "Cuối tuần ở biển",
            "duration_days": 2,
            "preferences": {"weather_notice": "Có thể mưa"},
            "days": [
                {"day_number": 1, "items": [
                    {"order": 1, "kind": "visit", "title": "Bãi biển sáng", "place_id": beach},
                    {"order": 2, "kind": "free_time", "title": "Nghỉ trưa"},
                    {"order": 3, "kind": "free_time", "title": "Dạo đêm"},
                ]},
                {"day_number": 2, "items": [
                    {"order": 1, "kind": "visit", "title": "Bãi biển chiều", "place_id": beach},
                ]},
            ],
        },
    })
    assert created.status_code == 201, created.text
    saved = created.json()
    url = f"/itineraries/{saved['id']}"
    remove_ids = [saved["items"][1]["id"], saved["items"][3]["id"]]
    for row_id in remove_ids:
        assert client.delete(f"{url}/items/{row_id}").status_code == 200

    result = client.get(url).json()
    assert [(row["day_number"], row["order_index"]) for row in result["items"]] == [(1, 1), (1, 3)]
    plan = result["itinerary_data"]
    assert [[activity["title"] for activity in day["items"]] for day in plan["days"]] == [
        ["Bãi biển sáng", "Dạo đêm"], [],
    ]
    assert plan["preferences"] == {"weather_notice": "Có thể mưa"}
    assert client.delete(f"{url}/items/{remove_ids[0]}").status_code == 404


def test_append_after_legacy_snapshot_and_delete_with_optimistic_match(saved_trips):
    client, (beach, mountain, _) = saved_trips
    created = client.post("/itineraries/", json={
        "title": "Lịch trình cũ",
        "itinerary_data": {
            "title": "Lịch trình cũ",
            "duration_days": 1,
            "days": [{"day_number": 1, "items": [
                {"order": 1, "kind": "visit", "title": "Bãi biển Mỹ Khê", "place_id": beach},
                {"order": 4, "kind": "free_time", "title": "Dạo quanh sông"},
            ]}],
        },
        "items": [{"place_id": beach}],
    })
    assert created.status_code == 201
    saved = created.json()
    url = f"/itineraries/{saved['id']}"
    added = client.post(url + "/items", json={"place_id": mountain, "day_number": 1})
    assert added.status_code == 201
    assert added.json()["order_index"] == 5
    assert client.post(url + "/items", json={"place_id": mountain, "day_number": 1}).status_code == 409

    activities = client.get(url).json()["itinerary_data"]["days"][0]["items"]
    paired, snapshot, appended = activities
    assert appended["title"] == "Ngũ Hành Sơn"
    assert client.request("DELETE", url + "/days/1/activities/1", json=paired).status_code == 409
    endpoint = url + "/days/1/activities/4"
    assert client.request("DELETE", endpoint, json={**snapshot, "title": "Tên cũ"}).status_code == 409
    assert client.request("DELETE", endpoint, json=snapshot).status_code == 200
    result = client.get(url).json()
    assert [row["place_id"] for row in result["items"]] == [beach, mountain]
    assert result["itinerary_data"]["days"][0]["items"] == [paired, appended]
