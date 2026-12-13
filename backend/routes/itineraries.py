import hashlib
import json
from collections import Counter
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth_utils import get_current_user
from backend.database import get_db
from backend.models.itinerary import Itinerary, ItineraryIdempotency, ItineraryItem
from backend.models.place import Place
from backend.models.user import User
from backend.services.weather_analyzer import analyze_date, classify_hour, poi_allowed
from backend.services.weather_planner import profile_of
from backend.services.weather_service import TZ, get_weather_forecast
from backend.schemas.itinerary import (
    ItineraryCreate,
    ItineraryDetailResponse,
    ItineraryFromChatCreate,
    ItineraryGenerateRequest,
    ItineraryItemCreate,
    ItineraryItemResponse,
    ItineraryItemsReplace,
    ItineraryItemUpdate,
    ItineraryListResponse,
    ItineraryPlanItem,
    ItineraryResponse,
    ItineraryUpdate,
)
from backend.services.place_repo import in_danang_filter

router = APIRouter(
    prefix="/itineraries",
    tags=["Trip Itineraries"]
)


@router.get(
    "/",
    response_model=ItineraryListResponse,
    summary="[Protected] Lấy danh sách lịch trình của người dùng hiện tại"
)
def get_user_itineraries(
    status_filter: str | None = Query(default=None, alias="status", description="Lọc theo trạng thái: planning, ongoing, completed"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Lấy danh sách các chuyến đi / lịch trình du lịch của chính người dùng."""
    query = db.query(Itinerary).filter(Itinerary.user_id == current_user.id)

    if status_filter:
        query = query.filter(Itinerary.status == status_filter.strip().lower())

    total = query.count()
    records = query.order_by(Itinerary.created_at.desc()).offset(skip).limit(limit).all()

    # Thống kê item_count cho mỗi itinerary
    result = []
    for it in records:
        it_dict = {
            "id": it.id,
            "user_id": it.user_id,
            "title": it.title,
            "description": it.description,
            "start_date": it.start_date,
            "end_date": it.end_date,
            "total_days": it.total_days,
            "budget_level": it.budget_level,
            "itinerary_data": it.itinerary_data,
            "status": it.status,
            "item_count": len(it.items),
            "created_at": it.created_at,
            "updated_at": it.updated_at
        }
        result.append(it_dict)

    return {
        "total": total,
        "itineraries": result
    }


@router.post(
    "/",
    response_model=ItineraryDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Protected] Tạo lịch trình chuyến đi mới"
)
def create_itinerary(
    data: ItineraryCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Tạo lịch trình du lịch mới cùng danh sách các địa điểm dừng chân ban đầu."""
    if any(item.day_number > data.total_days for item in data.items):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ngày trong lịch trình vượt quá thời lượng chuyến đi",
        )
    new_itinerary = Itinerary(
        user_id=current_user.id,
        title=data.title.strip(),
        description=data.description,
        start_date=data.start_date,
        end_date=data.end_date,
        total_days=data.total_days,
        budget_level=data.budget_level,
        itinerary_data=(
            data.itinerary_data.model_dump(mode="json")
            if data.itinerary_data else None
        ),
        status=data.status or "planning"
    )

    db.add(new_itinerary)

    # Thêm các items nếu có
    if data.items:
        db.flush()
        for item_data in data.items:
            item = ItineraryItem(
                itinerary_id=new_itinerary.id,
                place_id=item_data.place_id,
                day_number=item_data.day_number,
                order_index=item_data.order_index,
                time_slot=item_data.time_slot,
                notes=item_data.notes,
                estimated_cost=item_data.estimated_cost or 0.0
            )
            db.add(item)

    db.commit()
    db.refresh(new_itinerary)
    return new_itinerary


@router.post(
    "/generate-smart",
    response_model=ItineraryDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Protected] AI Smart Generator: Tự động khởi tạo lịch trình tối ưu tại Đà Nẵng"
)
def generate_smart_itinerary(
    req: ItineraryGenerateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Công cụ AI thông minh tự động xây dựng lịch trình du lịch Đà Nẵng tối ưu:
    - Sắp xếp logic theo các buổi: Sáng (tham quan/check-in) -> Trưa (ẩm thực) -> Chiều (biển/nghỉ dưỡng) -> Tối (cầu Rồng/chợ đêm).
    - Tự động lấy các địa điểm tốt nhất từ cơ sở dữ liệu Đà Nẵng và lưu trực tiếp vào tài khoản người dùng.
    """
    days = req.days
    travel_date = req.travel_date or datetime.now(TZ).date()
    title = req.title or f"Hành trình Đà Nẵng {days} ngày {days-1} đêm ({req.travel_style})"
    desc = (
        f"Lịch trình {req.travel_style.lower()} được tạo tự động bởi Agentic Local Guide. "
        f"Mức ngân sách: ₫{'₫' * max(0, min(req.budget_level, 5)-1)}."
    )

    forecast = None
    weather_notice = ""
    try:
        forecast = get_weather_forecast(forecast_days=7)
    except RuntimeError:
        weather_notice = (
            "Chưa thể xác minh dự báo thời tiết trực tiếp; lịch trình dùng cách chọn địa điểm thông thường."
        )
    if forecast and forecast.get("is_stale"):
        weather_notice = (
            "Dữ liệu thời tiết đang cũ; không dùng dữ liệu này để ưu tiên hoặc loại bỏ địa điểm."
        )

    new_it = Itinerary(
        user_id=current_user.id,
        title=title,
        description=desc + (f" {weather_notice}" if weather_notice else ""),
        start_date=travel_date.isoformat(),
        end_date=(travel_date + timedelta(days=days - 1)).isoformat(),
        total_days=days,
        budget_level=req.budget_level,
        status="planning"
    )
    db.add(new_it)
    db.flush()

    # Lấy danh sách địa điểm theo các nhóm
    active_danang = (Place.is_active.is_(True), in_danang_filter(Place))
    attractions = db.query(Place).filter(
        *active_danang,
        Place.category == "tourist_attraction",
    ).all()
    restaurants = db.query(Place).filter(
        *active_danang,
        Place.category == "restaurant",
    ).all()
    cafes = db.query(Place).filter(
        *active_danang,
        Place.category == "cafe",
    ).all()
    others = db.query(Place).filter(
        *active_danang,
        ~Place.category.in_(["tourist_attraction", "restaurant", "cafe"]),
    ).all()

    # Fallback nếu thiếu dữ liệu
    all_places = db.query(Place).filter(*active_danang).all()

    if forecast and not forecast.get("is_stale"):
        forecast_dates = {row.get("date") for row in forecast.get("daily", [])}
        requested_dates = {
            (travel_date + timedelta(days=offset)).isoformat()
            for offset in range(days)
        }
        if requested_dates - forecast_dates:
            weather_notice = (
                "Dự báo hiện không bao phủ toàn bộ ngày đi; những ngày chưa có dữ liệu "
                "được xếp theo cách thông thường."
            )
            new_it.description = f"{desc} {weather_notice}"

    time_slots = [
        ("08:30 - 11:30", "Buổi sáng tham quan, chụp ảnh và check-in", attractions),
        ("12:00 - 13:30", "Thưởng thức ẩm thực trưa đặc sản Đà Nẵng", restaurants),
        ("14:30 - 16:30", "Thư giãn ngắm cảnh, cà phê view đẹp", cafes),
        ("17:30 - 21:00", "Khám phá phố đêm, cầu Rồng hoặc bãi biển", attractions + others)
    ]

    attr_idx = 0
    rest_idx = 0
    cafe_idx = 0
    other_idx = 0
    selected_ids = set()
    generated_days = []

    def slot_risk(day_iso, slot_time):
        if not forecast or forecast.get("is_stale"):
            return None
        start, end = [
            part.strip() for part in slot_time.split("-", maxsplit=1)
        ]
        start_minute = int(start[:2]) * 60 + int(start[3:])
        end_minute = int(end[:2]) * 60 + int(end[3:])
        risks = []
        for hour in forecast.get("hours", []):
            if not hour.get("time", "").startswith(day_iso):
                continue
            minute = int(hour["time"][11:13]) * 60 + int(hour["time"][14:16])
            if start_minute <= minute < end_minute:
                risks.append(classify_hour(hour)["risk"])
        return max(risks) if risks else None

    for day in range(1, days + 1):
        day_iso = (travel_date + timedelta(days=day - 1)).isoformat()
        plan_items = []
        for slot_idx, (slot_time, note, pool) in enumerate(time_slots, start=1):
            candidates = [place for place in pool if place.id not in selected_ids]
            if not candidates:
                candidates = [place for place in all_places if place.id not in selected_ids]

            risk = slot_risk(day_iso, slot_time)
            chosen_place = None
            if candidates:
                if "Buổi sáng" in note and attractions:
                    cursor = attr_idx
                    attr_idx += 1
                elif "ẩm thực" in note and restaurants:
                    cursor = rest_idx
                    rest_idx += 1
                elif "cà phê" in note and cafes:
                    cursor = cafe_idx
                    cafe_idx += 1
                else:
                    cursor = other_idx
                    other_idx += 1
                cursor %= len(candidates)

                def score_candidate(index_place):
                    index, place = index_place
                    profile = profile_of(place)
                    if risk is None or risk <= 1:
                        weather_penalty = 0
                        profile_penalty = 0
                    else:
                        weather_penalty = 0 if poi_allowed(profile, risk) else 1
                        profile_penalty = {
                            "indoor": 0,
                            "weather_dependent": 1,
                            "outdoor": 2,
                        }.get(profile, 1)
                    return (
                        weather_penalty,
                        profile_penalty if risk is not None and risk >= 2 else 0,
                        (index - cursor) % len(candidates),
                    )

                chosen_place = min(enumerate(candidates), key=score_candidate)[1]
                selected_ids.add(chosen_place.id)

            item_title = chosen_place.name if chosen_place else "Tự do khám phá"
            item_kind = (
                "meal" if "ẩm thực" in note else
                "cafe" if "cà phê" in note else
                "visit" if chosen_place else "free_time"
            )
            start_time, end_time = [
                part.strip() for part in slot_time.split("-", maxsplit=1)
            ]

            item = ItineraryItem(
                itinerary_id=new_it.id,
                place_id=chosen_place.id if chosen_place else None,
                day_number=day,
                order_index=slot_idx,
                time_slot=slot_time,
                notes=f"Ngày {day}: {note}. Gợi ý: {chosen_place.name if chosen_place else 'Tự do khám phá'}.",
                estimated_cost=150000.0 if "ẩm thực" in note else (50000.0 if "cà phê" in note else 0.0)
            )
            db.add(item)
            plan_items.append({
                "order": slot_idx,
                "kind": item_kind,
                "place_id": chosen_place.id if chosen_place else None,
                "title": item_title,
                "start_time": start_time,
                "end_time": end_time,
                "description": note,
                "address": chosen_place.address if chosen_place else None,
                "estimated_cost_vnd": (
                    150000.0 if "ẩm thực" in note
                    else 50000.0 if "cà phê" in note
                    else 0.0
                ),
            })
        generated_days.append({"day_number": day, "items": plan_items})

    new_it.itinerary_data = {
        "title": title,
        "description": new_it.description,
        "travel_date": travel_date.isoformat(),
        "duration_days": days,
        "budget": {"level": req.budget_level, "currency": "VND"},
        "preferences": {
            "travel_style": req.travel_style,
            "preferred_categories": req.preferred_categories,
            "weather_notice": weather_notice or None,
            "weather_source": forecast.get("source") if forecast else None,
            "weather_reference_url": (
                "https://open-meteo.com/en/docs" if forecast else None
            ),
            "weather_fetched_at": forecast.get("fetched_at") if forecast else None,
            "weather_cache_status": (
                "unavailable" if not forecast else
                "stale" if forecast.get("is_stale") else
                "cached" if forecast.get("from_cache") else "fresh"
            ),
            "weather_valid_from": min(
                (row["date"] for row in forecast.get("daily", []) if row.get("date")),
                default=None,
            ) if forecast else None,
            "weather_valid_until": max(
                (row["date"] for row in forecast.get("daily", []) if row.get("date")),
                default=None,
            ) if forecast else None,
            "weather_region": forecast.get("location", "Da Nang, Vietnam") if forecast else None,
        },
        "days": generated_days,
        "verified_data_only": True,
    }
    db.commit()
    db.refresh(new_it)
    return new_it


@router.post(
    "/from-chat",
    response_model=ItineraryDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Protected] Lưu lịch trình đầy đủ do chat AI tạo"
)
def save_chat_itinerary(
    data: ItineraryFromChatCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
):
    plan = data.itinerary
    serialized_plan = json.dumps(
        plan.model_dump(mode="json"),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    request_hash = hashlib.sha256(serialized_plan.encode("utf-8")).hexdigest()
    key = (idempotency_key or request_hash).strip()
    if not key:
        key = request_hash

    previous_request = db.query(ItineraryIdempotency).filter(
        ItineraryIdempotency.user_id == current_user.id,
        ItineraryIdempotency.idempotency_key == key,
    ).first()
    if previous_request:
        if previous_request.request_hash != request_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Khóa lưu lịch trình đã được sử dụng cho nội dung khác.",
            )
        previous_itinerary = db.query(Itinerary).filter(
            Itinerary.id == previous_request.itinerary_id,
            Itinerary.user_id == current_user.id,
        ).first()
        if previous_itinerary:
            return previous_itinerary

    referenced_ids = {
        item.place_id
        for day in plan.days
        for item in day.items
        if item.place_id is not None
    }
    if referenced_ids:
        existing_ids = {
            place_id for (place_id,) in
            db.query(Place.id).filter(Place.id.in_(referenced_ids)).all()
        }
        missing_ids = referenced_ids - existing_ids
        if missing_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Lịch trình có địa điểm không tồn tại.",
            )

    level = plan.budget.level
    budget_level = level if isinstance(level, int) and 1 <= level <= 5 else 2
    itinerary = Itinerary(
        user_id=current_user.id,
        title=plan.title,
        description=plan.description,
        start_date=plan.travel_date,
        total_days=plan.duration_days,
        budget_level=budget_level,
        status="planning",
        itinerary_data=plan.model_dump(mode="json"),
    )
    db.add(itinerary)
    db.flush()

    for day in plan.days:
        for item in day.items:
            time_slot = (
                f"{item.start_time}–{item.end_time}"
                if item.start_time and item.end_time
                else item.start_time or item.end_time
            )
            note_parts = [
                item.title,
                item.description,
                item.address,
            ]
            if item.transport_minutes_from_previous is not None:
                note_parts.append(
                    f"Di chuyển ước tính {item.transport_minutes_from_previous} phút"
                )
            db.add(ItineraryItem(
                itinerary_id=itinerary.id,
                place_id=item.place_id,
                day_number=day.day_number,
                order_index=item.order,
                time_slot=time_slot,
                notes="\n".join(part for part in note_parts if part),
                estimated_cost=item.estimated_cost_vnd,
            ))

    db.add(ItineraryIdempotency(
        user_id=current_user.id,
        idempotency_key=key,
        request_hash=request_hash,
        itinerary_id=itinerary.id,
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        previous_request = db.query(ItineraryIdempotency).filter(
            ItineraryIdempotency.user_id == current_user.id,
            ItineraryIdempotency.idempotency_key == key,
        ).first()
        if previous_request and previous_request.request_hash == request_hash:
            previous_itinerary = db.query(Itinerary).filter(
                Itinerary.id == previous_request.itinerary_id,
                Itinerary.user_id == current_user.id,
            ).first()
            if previous_itinerary:
                return previous_itinerary
        raise
    db.refresh(itinerary)
    return itinerary


@router.get(
    "/{itinerary_id}",
    response_model=ItineraryDetailResponse,
    summary="[Protected] Xem chi tiết một lịch trình du lịch"
)
def get_itinerary_detail(
    itinerary_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Xem chi tiết toàn bộ các điểm dừng chân trong chuyến đi theo ID."""
    itinerary = db.query(Itinerary).filter(Itinerary.id == itinerary_id).first()

    if not itinerary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy lịch trình này"
        )

    if itinerary.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn không có quyền truy cập lịch trình này"
        )

    return itinerary


@router.put(
    "/{itinerary_id}",
    response_model=ItineraryDetailResponse,
    summary="[Protected] Cập nhật thông tin lịch trình"
)
def update_itinerary(
    itinerary_id: int,
    data: ItineraryUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Cập nhật tiêu đề, mô tả, ngày tháng hoặc trạng thái chuyến đi."""
    itinerary = db.query(Itinerary).filter(Itinerary.id == itinerary_id).with_for_update().first()

    if not itinerary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy lịch trình để cập nhật"
        )

    if itinerary.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn không có quyền sửa lịch trình này"
        )

    update_dict = data.model_dump(exclude_unset=True)
    if isinstance(update_dict.get("itinerary_data"), dict):
        update_dict["itinerary_data"] = data.itinerary_data.model_dump(mode="json")
    for field, val in update_dict.items():
        setattr(itinerary, field, val)

    db.commit()
    db.refresh(itinerary)
    return itinerary


@router.delete(
    "/{itinerary_id}",
    summary="[Protected] Xóa một lịch trình"
)
def delete_itinerary(
    itinerary_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Xóa lịch trình và toàn bộ các điểm dừng chân liên quan."""
    itinerary = db.query(Itinerary).filter(Itinerary.id == itinerary_id).with_for_update().first()

    if not itinerary:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không tìm thấy lịch trình để xóa"
        )

    if itinerary.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bạn không có quyền xóa lịch trình này"
        )

    db.query(ItineraryIdempotency).filter(
        ItineraryIdempotency.itinerary_id == itinerary.id
    ).delete(synchronize_session=False)
    db.delete(itinerary)
    db.commit()

    return {
        "status": "success",
        "message": f"Đã xóa thành công lịch trình id {itinerary_id}"
    }


# ==============================================================
# Quản lý từng điểm dừng chân (Items) trong lịch trình
# ==============================================================

def _lock_itinerary_for_item_edit(db: Session, itinerary_id: int, user_id: int) -> Itinerary:
    itinerary = db.query(Itinerary).filter(Itinerary.id == itinerary_id).with_for_update().first()
    if itinerary is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy lịch trình")
    if itinerary.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền chỉnh sửa lịch trình")
    return itinerary


def _plan_items_for_day(itinerary: Itinerary, day_number: int) -> list[dict] | None:
    plan = itinerary.itinerary_data
    if not isinstance(plan, dict) or not isinstance(plan.get("days"), list):
        return None
    for day in plan["days"]:
        if isinstance(day, dict) and day.get("day_number") == day_number:
            items = day.get("items", [])
            return items if isinstance(items, list) else None
    return None


def _set_plan_items_for_day(itinerary: Itinerary, day_number: int, items: list[dict]) -> None:
    plan = itinerary.itinerary_data
    itinerary.itinerary_data = {
        **plan,
        "days": [
            {**day, "items": items}
            if isinstance(day, dict) and day.get("day_number") == day_number else day
            for day in plan["days"]
        ],
    }


def _day_items(db: Session, itinerary_id: int, day_number: int):
    return db.query(ItineraryItem).filter(
        ItineraryItem.itinerary_id == itinerary_id,
        ItineraryItem.day_number == day_number,
    )


@router.put(
    "/{itinerary_id}/items",
    response_model=ItineraryDetailResponse,
    summary="[Protected] Thay thế có giao dịch toàn bộ điểm dừng"
)
def replace_itinerary_items(
    itinerary_id: int,
    data: ItineraryItemsReplace,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    itinerary = db.query(Itinerary).filter(Itinerary.id == itinerary_id).with_for_update().first()
    if not itinerary:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy lịch trình")
    if itinerary.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Không có quyền chỉnh sửa lịch trình")
    if any(item.day_number > itinerary.total_days for item in data.items):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Ngày trong lịch trình vượt quá thời lượng chuyến đi")

    requested_counts = Counter(item.place_id for item in data.items if item.place_id is not None)
    eligible = (Place.is_active.is_(True) & in_danang_filter(Place)).label("eligible")
    place_rows = (
        db.query(Place, eligible).filter(Place.id.in_(tuple(requested_counts))).all()
        if requested_counts else []
    )
    places = {place.id: place for place, _ in place_rows}
    if requested_counts.keys() - places.keys():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Địa điểm không tồn tại")

    restricted_ids = {place.id for place, allowed in place_rows if not allowed}
    if restricted_ids:
        saved_counts = Counter(
            place_id for (place_id,) in db.query(ItineraryItem.place_id).filter(
                ItineraryItem.itinerary_id == itinerary.id,
                ItineraryItem.place_id.in_(restricted_ids),
            ).all()
        )
        if any(requested_counts[place_id] > saved_counts[place_id] for place_id in restricted_ids):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Không thể thêm lượt ghé địa điểm đã ẩn hoặc ngoài Đà Nẵng",
            )

    db.query(ItineraryItem).filter(
        ItineraryItem.itinerary_id == itinerary.id
    ).delete(synchronize_session=False)
    for item_data in data.items:
        db.add(ItineraryItem(
            itinerary_id=itinerary.id,
            place_id=item_data.place_id,
            day_number=item_data.day_number,
            order_index=item_data.order_index,
            time_slot=item_data.time_slot,
            notes=item_data.notes,
            estimated_cost=item_data.estimated_cost,
        ))

    grouped = {day: [] for day in range(1, itinerary.total_days + 1)}
    for item_data in sorted(
        data.items,
        key=lambda item: (item.day_number, item.order_index),
    ):
        place = places.get(item_data.place_id)
        start_time = end_time = None
        if item_data.time_slot:
            parts = item_data.time_slot.split("-", maxsplit=1)
            start_time = parts[0].strip()
            end_time = parts[1].strip() if len(parts) == 2 else None
        grouped.setdefault(item_data.day_number, []).append({
            "order": item_data.order_index,
            "kind": "visit",
            "place_id": item_data.place_id,
            "title": place.name if place else (item_data.notes or "Hoạt động"),
            "start_time": start_time,
            "end_time": end_time,
            "description": item_data.notes,
            "address": place.address if place else None,
            "estimated_cost_vnd": item_data.estimated_cost,
        })

    itinerary.itinerary_data = {
        "title": itinerary.title,
        "description": itinerary.description,
        "travel_date": itinerary.start_date,
        "duration_days": itinerary.total_days,
        "budget": {"level": itinerary.budget_level, "currency": "VND"},
        "preferences": {},
        "days": [
            {"day_number": day, "items": items}
            for day, items in sorted(grouped.items())
        ],
        "verified_data_only": True,
    }
    db.commit()
    db.refresh(itinerary)
    return itinerary


@router.post(
    "/{itinerary_id}/items",
    response_model=ItineraryItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Protected] Thêm một điểm dừng chân vào lịch trình"
)
def add_itinerary_item(
    itinerary_id: int,
    item_data: ItineraryItemCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Thêm một địa điểm vào ngày cụ thể trong chuyến đi."""
    itinerary = _lock_itinerary_for_item_edit(db, itinerary_id, current_user.id)
    day_number = item_data.day_number
    if day_number > itinerary.total_days:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ngày trong lịch trình vượt quá thời lượng chuyến đi",
        )

    place_id = item_data.place_id
    place = None
    if place_id is not None:
        place = db.get(Place, place_id)
        if not place:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Địa điểm không tồn tại")

    day_items = _day_items(db, itinerary_id, day_number).all()
    plan_items = _plan_items_for_day(itinerary, day_number)
    if place_id is not None and (
        any(item.place_id == place_id for item in day_items)
        or any(activity.get("place_id") == place_id for activity in plan_items or [])
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Địa điểm đã có trong ngày đã chọn",
        )

    orders = {item.order_index for item in day_items if item.order_index is not None}
    orders.update(activity["order"] for activity in plan_items or [])
    order = item_data.order_index
    if "order_index" not in item_data.model_fields_set or order in orders:
        order = max(orders, default=0) + 1

    new_item = ItineraryItem(
        itinerary_id=itinerary.id,
        place_id=place_id,
        day_number=day_number,
        order_index=order,
        time_slot=item_data.time_slot,
        notes=item_data.notes,
        estimated_cost=item_data.estimated_cost,
    )
    if plan_items is not None:
        if len(plan_items) >= 100:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Ngày đã chọn đã có 100 hoạt động",
            )
        start, _, end = (item_data.time_slot or "").replace("–", "-", 1).partition("-")
        title = (place.name if place else item_data.notes or "").strip()[:200]
        activity = ItineraryPlanItem(
            order=order,
            kind="visit",
            place_id=place_id,
            title=title or "Hoạt động",
            start_time=start.strip()[:20] or None,
            end_time=end.strip()[:20] or None,
            description=item_data.notes[:2000] if item_data.notes else None,
            address=place.address if place else None,
            estimated_cost_vnd=item_data.estimated_cost,
        )
        _set_plan_items_for_day(itinerary, day_number, [*plan_items, activity.model_dump(mode="json")])
    db.add(new_item)
    db.commit()
    db.refresh(new_item)

    return new_item


@router.delete(
    "/{itinerary_id}/items/{item_id}",
    summary="[Protected] Xóa một điểm dừng chân khỏi lịch trình"
)
def delete_itinerary_item(
    itinerary_id: int,
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Xóa một địa điểm khỏi chuyến đi."""
    itinerary = _lock_itinerary_for_item_edit(db, itinerary_id, current_user.id)

    item = db.query(ItineraryItem).filter(ItineraryItem.id == item_id, ItineraryItem.itinerary_id == itinerary_id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy điểm dừng chân này")

    plan_items = _plan_items_for_day(itinerary, item.day_number)
    if plan_items is not None:
        matched = [
            index for index, activity in enumerate(plan_items)
            if activity.get("order") == item.order_index and activity.get("place_id") == item.place_id
        ]
        if len(matched) > 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Không thể xác định chính xác hoạt động trong lịch trình",
            )
        if matched and not _day_items(db, itinerary_id, item.day_number).filter(
            ItineraryItem.id != item_id,
            ItineraryItem.order_index == item.order_index,
            ItineraryItem.place_id == item.place_id,
        ).first():
            index = matched[0]
            _set_plan_items_for_day(itinerary, item.day_number, plan_items[:index] + plan_items[index + 1:])

    db.delete(item)
    db.commit()

    return {"status": "success", "message": f"Đã xóa điểm dừng chân {item_id}"}


@router.delete(
    "/{itinerary_id}/days/{day_number}/activities/{order}",
    summary="[Protected] Xóa hoạt động cũ chỉ lưu trong lịch trình",
)
def delete_itinerary_activity(
    itinerary_id: int,
    day_number: int,
    order: int,
    expected: ItineraryPlanItem,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    itinerary = _lock_itinerary_for_item_edit(db, itinerary_id, current_user.id)
    plan_items = _plan_items_for_day(itinerary, day_number) or []
    matched = [(index, activity) for index, activity in enumerate(plan_items) if activity.get("order") == order]
    if not matched:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy hoạt động này")
    if len(matched) != 1 or ItineraryPlanItem.model_validate(matched[0][1]) != expected:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Hoạt động đã thay đổi. Hãy tải lại lịch trình trước khi xóa.",
        )
    if _day_items(db, itinerary_id, day_number).filter(
        ItineraryItem.order_index == order,
        ItineraryItem.place_id == expected.place_id,
    ).first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Hoạt động đã có điểm dừng tương ứng. Hãy tải lại lịch trình trước khi xóa.",
        )
    index, _ = matched[0]
    _set_plan_items_for_day(itinerary, day_number, plan_items[:index] + plan_items[index + 1:])
    db.commit()
    return {"status": "success", "message": "Đã xóa hoạt động"}
