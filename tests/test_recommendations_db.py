from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.database import Base
from backend.models.favorite import Favorite
from backend.models.place import Place
from backend.models.user import User
from backend.routes.recommendations import (
    _find_matching_places_in_db,
    get_recommendations_by_category,
)
from backend.services.place_repo import active_danang_query


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine)()


def test_recommendations_prioritize_favorites_and_filter_inactive_rows():
    engine, db = _session()
    try:
        user = User(
            username="recommendation-test",
            email="recommendation-test@example.com",
            password="not-a-real-password",
        )
        favorite = Place(
            name="Favorite Restaurant",
            category="restaurant",
            address="Da Nang",
            rating=3.0,
            is_active=True,
        )
        highly_rated = Place(
            name="Popular Restaurant",
            category="restaurant",
            address="Da Nang",
            rating=5.0,
            is_active=True,
        )
        inactive = Place(
            name="Inactive Restaurant",
            category="restaurant",
            address="Da Nang",
            rating=5.0,
            is_active=False,
        )
        hoi_an = Place(
            name="Hoi An Restaurant",
            category="restaurant",
            address="Hội An, Quảng Nam",
            zone="hoi_an",
            rating=5.0,
            is_active=True,
        )
        db.add_all([user, favorite, highly_rated, inactive, hoi_an])
        db.flush()
        db.add(Favorite(user_id=user.id, place_id=favorite.id))
        db.commit()

        results = get_recommendations_by_category(
            category="restaurant",
            limit=10,
            db=db,
        )

        assert [place.id for place in results[:2]] == [
            favorite.id,
            highly_rated.id,
        ]
        assert inactive not in results
    finally:
        db.close()
        engine.dispose()


def test_chat_suggestions_are_database_backed_and_category_filtered():
    engine, db = _session()
    try:
        named = Place(
            name="Named Restaurant",
            category="restaurant",
            address="Da Nang",
            rating=3.0,
            is_active=True,
        )
        popular = Place(
            name="Popular Restaurant",
            category="restaurant",
            address="Da Nang",
            rating=5.0,
            is_active=True,
        )
        cafe = Place(
            name="Popular Cafe",
            category="cafe",
            address="Da Nang",
            rating=5.0,
            is_active=True,
        )
        hoi_an = Place(
            name="Hoi An Restaurant",
            category="restaurant",
            address="Hội An, Quảng Nam",
            zone="hoi_an",
            rating=5.0,
            is_active=True,
        )
        db.add_all([named, popular, cafe, hoi_an])
        db.commit()

        results = _find_matching_places_in_db(
            db,
            "Please tell me about Named Restaurant",
            categories={"restaurant"},
            limit=5,
        )

        assert results[0].name == "Named Restaurant"
        assert {place.category for place in results} == {"restaurant"}
        assert len(results) == 2
    finally:
        db.close()
        engine.dispose()


def test_danang_scope_excludes_nearby_quang_nam_with_danang_in_address():
    engine, db = _session()
    try:
        danang_place = Place(
            name="Da Nang Cafe",
            category="cafe",
            address="Da Nang, Hai Chau",
            is_active=True,
        )
        nearby_quang_nam = Place(
            name="Rừng thông Bồ Bồ",
            category="attraction",
            address="Quảng Nam (cách Đà Nẵng khoảng 22 km)",
            is_active=True,
        )
        hoi_an = Place(
            name="Hội An Place",
            category="attraction",
            address="Đà Nẵng day trip: Hội An, Quảng Nam",
            is_active=True,
        )
        my_son = Place(
            name="Thánh địa Mỹ Sơn",
            category="attraction",
            address="Mỹ Sơn, Quảng Nam (cách Đà Nẵng khoảng 45 km)",
            zone="my_son",
            is_active=True,
        )
        db.add_all([danang_place, nearby_quang_nam, hoi_an, my_son])
        db.commit()

        results = active_danang_query(db).all()

        assert {place.id for place in results} == {danang_place.id}
    finally:
        db.close()
        engine.dispose()
