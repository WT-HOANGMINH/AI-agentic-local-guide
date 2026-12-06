import re
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import Integer, cast, func
from sqlalchemy.orm import Session

from backend.auth_utils import get_current_user, get_optional_current_user
from backend.database import get_db
from backend.models.favorite import Favorite
from backend.models.place import Place
from backend.models.preference import UserPreference
from backend.models.user import User
from backend.schemas.place import PlaceResponse
from backend.schemas.recommendation import (
    ChatRecommendationRequest,
    ChatRecommendationResponse,
    PersonalizedRecommendationResponse,
)
from backend.services.place_repo import in_danang_filter

router = APIRouter(
    prefix="/recommendations",
    tags=["AI Recommendations"]
)


def _ranked_places(db: Session):
    favorite_counts = (
        db.query(
            Favorite.place_id.label("place_id"),
            func.count(Favorite.id).label("favorite_count"),
        )
        .group_by(Favorite.place_id)
        .subquery()
    )
    completeness = (
        cast(Place.address.is_not(None) & (Place.address != ""), Integer)
        + cast(Place.description.is_not(None) & (Place.description != ""), Integer)
        + cast(Place.latitude.is_not(None) & Place.longitude.is_not(None), Integer)
    )
    return (
        db.query(Place)
        .outerjoin(favorite_counts, favorite_counts.c.place_id == Place.id)
        .filter(Place.is_active.is_(True), in_danang_filter(Place))
        .order_by(
            func.coalesce(favorite_counts.c.favorite_count, 0).desc(),
            Place.rating.desc().nullslast(),
            completeness.desc(),
            Place.id.asc(),
        )
    )


def _find_matching_places_in_db(
    db: Session,
    text: str,
    categories: set[str] | None = None,
    limit: int = 5,
) -> list[Place]:
    """Prioritize named POIs, then fill recommendations from ranked database results."""
    text_lower = text.lower()
    query = _ranked_places(db)
    if categories:
        query = query.filter(Place.category.in_(categories))
    places = query.all()
    mentioned = [place for place in places if place.name.lower() in text_lower]
    mentioned_ids = {place.id for place in mentioned}
    ordered = mentioned + [place for place in places if place.id not in mentioned_ids]
    return ordered[:limit]


@router.post(
    "/chat",
    response_model=ChatRecommendationResponse,
    summary="Hỏi đáp & Nhận gợi ý du lịch từ AI Agent hybrid (Scikit-learn + Ollama)"
)
def chat_with_recommendation_agent(
    req: ChatRecommendationRequest,
    current_user: User | None = Depends(get_optional_current_user),
    db: Session = Depends(get_db)
):
    """
    Endpoint tương tác trực tiếp với AI Local Guide Agent.
    - Tự động tích hợp thông tin sở thích người dùng (nếu đã đăng nhập).
    - Sử dụng mô hình hybrid cục bộ (Scikit-learn + LangGraph/Ollama) để suy luận, tra cứu địa điểm và thời tiết.
    - Tự động kích hoạt cơ chế Smart Engine dự phòng nếu Ollama không khả dụng.
    """
    user_prompt = req.message.strip()
    user_context = ""
    user_pref = None

    if current_user and req.use_preferences:
        user_pref = db.query(UserPreference).filter(UserPreference.user_id == current_user.id).first()
        if user_pref:
            favs = user_pref.favorite_categories or "Chung"
            price = f"₫{'₫' * max(0, min(user_pref.preferred_price_level or 2, 5) - 1)}"
            style = user_pref.travel_style or "Tự do"
            diet = user_pref.dietary_preferences or "Bình thường"
            user_context = (
                f"\n[Ghi chú sở thích của du khách: Danh mục ưu tiên={favs}, "
                f"Mức chi tiêu={price}, Phong cách={style}, Khẩu vị={diet}]"
            )

    full_agent_message = f"{user_prompt}{user_context}"

    from backend.agent import ChatIn, chat as run_agent_chat

    agent_result = run_agent_chat(
        ChatIn(
            message=full_agent_message,
            latitude=req.latitude,
            longitude=req.longitude,
        ),
        db=db,
    )
    intent_categories = {
        "food": {"restaurant"},
        "cafe": {"cafe"},
        "attraction": {"tourist_attraction"},
        "accommodation": {"hotel", "homestay", "accommodation", "resort"},
        "itinerary": {"tourist_attraction", "restaurant", "cafe"},
    }
    categories = intent_categories.get(agent_result.get("intent"))
    suggested_places = _find_matching_places_in_db(
        db,
        user_prompt + " " + str(agent_result.get("reply") or ""),
        categories=categories,
        limit=5,
    )

    return {
        "reply": agent_result.get("reply") or (
            "Chưa tìm thấy câu trả lời phù hợp trong dữ liệu hiện có."
        ),
        "suggested_places": suggested_places,
        "source": agent_result.get("source", "scikit_learn_local"),
    }


@router.get(
    "/for-me",
    response_model=PersonalizedRecommendationResponse,
    summary="[Protected] Lấy danh sách địa điểm gợi ý theo hồ sơ sở thích cá nhân"
)
def get_personalized_recommendations(
    limit: int = Query(default=6, ge=1, le=20),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Phân tích hồ sơ sở thích của người dùng và lọc ra danh sách địa điểm phù hợp nhất:
    - Lọc theo danh mục yêu thích (tourist_attraction, restaurant, cafe, shopping).
    - Lọc theo mức giá tối đa người dùng mong muốn.
    """
    pref = db.query(UserPreference).filter(UserPreference.user_id == current_user.id).first()

    query = _ranked_places(db)

    fav_categories = []
    max_price = 5

    if pref:
        if pref.favorite_categories:
            fav_categories = [c.strip().lower() for c in pref.favorite_categories.split(",") if c.strip()]
            if fav_categories:
                query = query.filter(Place.category.in_(fav_categories))

        if pref.preferred_price_level:
            max_price = pref.preferred_price_level
            query = query.filter(Place.price_level <= max_price)

    places = query.limit(limit).all()

    summary = (
        f"Gợi ý cá nhân hóa cho {current_user.username} dựa trên danh mục yêu thích "
        f"({', '.join(fav_categories) if fav_categories else 'Tất cả'}) và mức giá tối đa ₫{max_price}."
    )

    return {
        "user_id": current_user.id,
        "summary": summary,
        "favorite_categories": fav_categories,
        "preferred_price_level": max_price,
        "places": places
    }


@router.get(
    "/trending",
    response_model=list[PlaceResponse],
    summary="Lấy danh sách các địa điểm du lịch thịnh hành nhất tại Đà Nẵng"
)
def get_trending_places(
    limit: int = Query(default=6, ge=1, le=20),
    db: Session = Depends(get_db)
):
    """Lấy danh sách các địa điểm nổi bật và được yêu thích nhất."""
    return _ranked_places(db).limit(limit).all()


@router.get(
    "",
    response_model=list[PlaceResponse],
    summary="Lấy danh sách gợi ý địa điểm theo danh mục hoặc nổi bật"
)
@router.get(
    "/",
    response_model=list[PlaceResponse],
    include_in_schema=False
)
def get_recommendations_by_category(
    category: str | None = Query(default=None, description="Lọc theo danh mục: all, tourist_attraction, restaurant, cafe, shopping hoặc tiếng Việt"),
    limit: int = Query(default=8, ge=1, le=50),
    db: Session = Depends(get_db)
):
    """
    Trả về danh sách địa điểm đề xuất theo danh mục hoặc nổi bật.
    Hỗ trợ cả danh mục chuẩn (tourist_attraction, restaurant, cafe, shopping) và danh mục tiếng Việt từ Frontend.
    """
    category_alias = {
        "tham quan": "tourist_attraction",
        "biển": "tourist_attraction",
        "thiên nhiên": "tourist_attraction",
        "văn hóa": "tourist_attraction",
        "ẩm thực": "restaurant",
        "quán ăn": "restaurant",
        "cà phê": "cafe",
        "mua sắm": "shopping",
    }

    query = _ranked_places(db)

    if category and category.strip().lower() != "all":
        cat_clean = category.strip().lower()
        db_cat = category_alias.get(cat_clean, cat_clean)
        query = query.filter(Place.category == db_cat)

        topic_words = {
            "biển": ["biển", "bãi"],
            "thiên nhiên": ["rừng", "núi", "đèo", "bán đảo", "suối", "thác", "hồ", "ghềnh"],
            "văn hóa": ["phố cổ", "chùa", "bảo tàng", "nhà thờ", "thánh địa", "làng", "công viên văn hóa"]
        }
        words = topic_words.get(cat_clean)
        if words:
            from sqlalchemy import or_
            filters = [Place.name.ilike(f"%{w}%") for w in words] + [Place.description.ilike(f"%{w}%") for w in words]
            query = query.filter(or_(*filters))

    return query.limit(limit).all()

