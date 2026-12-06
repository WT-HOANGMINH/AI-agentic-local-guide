"""Điểm truy cập dữ liệu địa điểm duy nhất cho các dịch vụ AI (dễ thay thế khi kiểm thử)."""

from sqlalchemy import and_, or_

DA_NANG_ZONES = (
    "trung_tam",
    "son_tra",
    "son_tra_ban_dao",
    "ba_na",
    "ngu_hanh_son",
    "lien_chieu",
    "hoa_vang",
)


def in_danang_filter(model=None):
    from backend.models.place import Place

    model = model or Place
    address = model.address
    out_of_scope_address_patterns = (
        "%Hội An%",
        "%Hoi An%",
        "%Quảng Nam%",
        "%Quang Nam%",
        "%Mỹ Sơn%",
        "%My Son%",
        "%Cù Lao Chàm%",
        "%Cu Lao Cham%",
    )
    out_of_scope_zones = ("hoi_an", "my_son", "cu_la_cham")
    return and_(
        or_(
            address.ilike("%Đà Nẵng%"),
            address.like("%đà nẵng%"),
            address.like("%ĐÀ NẴNG%"),
            address.ilike("%Da Nang%"),
            model.zone.in_(DA_NANG_ZONES),
        ),
        ~or_(
            *(address.ilike(pattern) for pattern in out_of_scope_address_patterns)
        ),
        or_(
            model.zone.is_(None),
            model.zone.notin_(out_of_scope_zones),
        ),
    )


def active_danang_query(db):
    from backend.models.place import Place
    return (
        db.query(Place)
        .filter(Place.is_active.is_(True), in_danang_filter(Place))
    )


def all_active(db):
    return active_danang_query(db).all()


def by_ids(db, ids):
    from backend.models.place import Place
    ids = list(ids)
    return (
        db.query(Place)
        .filter(
            Place.id.in_(ids),
            Place.is_active.is_(True),
            in_danang_filter(Place),
        )
        .all()
        if ids
        else []
    )


def get(db, place_id):
    from backend.models.place import Place
    return (
        db.query(Place)
        .filter(
            Place.id == place_id,
            Place.is_active.is_(True),
            in_danang_filter(Place),
        )
        .first()
    )


def restaurants(db):
    return [p for p in all_active(db) if p.category == "restaurant"]
