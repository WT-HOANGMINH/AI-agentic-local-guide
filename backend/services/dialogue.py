"""Bộ điều phối hội thoại v2: hiểu (intent + slot) -> hỏi lại nếu thiếu -> chọn địa điểm / lập lịch / chỉnh lịch
-> diễn đạt có 'hồn' + gợi ý bấm chọn + liên kết bản đồ. Không dùng LLM/API bên ngoài."""
import math
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from backend.services import compose, nlg, place_repo
from backend.services import planner_service
from backend.services import planner as pl
from backend.services.ranker import INTEREST_QUERY, MEAL_QUERY, get_ranker
from backend.services.slot_service import AREA_ALIASES, area_of, extract_slots, strip_accents
from backend.services import weather_chat as wx
from backend.services.place_estimate import estimate_place_price, format_estimate
from backend.services import weather_planner as wp
from backend.services.weather_service import get_weather_forecast

CATEGORY_OF = {"food": {"restaurant"}, "cafe": {"cafe"}, "attraction": {"tourist_attraction"},
               "accommodation": {"hotel", "homestay", "accommodation", "resort"}}
REMOVE_ACC = re.compile(r"\b(bỏ|bớt|xóa|xoá|loại|remove|drop|delete)\b")
REMOVE_ASCII = re.compile(r"\b(bo|bot|xoa|loai|remove|drop|delete)\b")
ADD_ACC = re.compile(r"\b(thêm|add|include)\b")
ADD_ASCII = re.compile(r"\b(them|add|include)\b")
REPLACE_ACC = re.compile(r"\b(thay|đổi|doi|swap|replace|change)\b")
REPLACE_ASCII = re.compile(r"\b(thay|doi|swap|replace|change)\b")
WALK_RE = re.compile(r"(khong|it|han che|tranh|duoi|toi da).{0,25}di bo|di bo.{0,25}(duoi|khong qua|it thoi|\d+\s*(m|met|km)\b)")
DAY_RE = re.compile(r"\b(?:ngay|day)\s*(\d)\b")
FLEX_RE = re.compile(r"(tuy ban|gi cung duoc|bat ky|up to you|you decide|anything)")
THANKS_RE = re.compile(r"\b(cam on|thanks|thank you|tam biet|bye|het roi|vay la du|du roi|khong can nua)\b")
NEARBY_RE = re.compile(
    r"\b(?:gan\s+(?:toi|cho toi|day|vi tri hien tai|vi tri cua toi)|"
    r"quanh (?:day|toi)|xung quanh (?:day|toi)|vi tri (?:hien tai|cua toi)|"
    r"near me|nearby|near here|near my location|around me|around here|my location|current location)\b"
)
CHILD_SUITABILITY_RE = re.compile(
    r"\b(?:tre em|tre nho|con nho|phu hop cho be|kid friendly|kids friendly|"
    r"child friendly|children friendly|suitable for children)\b"
)
NEAR_BEACH_RE = re.compile(
    r"\b(?:gan bien|gan bai bien|nearest to (?:the )?beach|closest to (?:the )?beach)\b"
)
RELATED_SEARCH_RE = re.compile(
    r"\b(?:con (?:quan|nha hang|dia diem|cho) nao|any other|what about|còn (?:quán|nhà hàng|địa điểm) nào)\b"
)
CONTEXTUAL_NEARBY_RE = re.compile(
    r"\b(?:gan do|quanh do|xung quanh do|near there|near it|around there|around that place)\b"
)
NEARBY_SLOT_RE = re.compile(
    r"^(?:cho(?: toi)?|toi|day|vi tri(?: hien tai| cua toi)?|"
    r"near me|nearby|near here|my location|current location)$"
)
NEARBY_CATEGORY_CUES = {
    "food": re.compile(r"\b(?:quan an|nha hang|restaurant|food|an gi|mon an)\b"),
    "cafe": re.compile(r"\b(?:quan ca phe|cafe|coffee|milk tea|tra sua)\b"),
    "accommodation": re.compile(r"\b(?:khach san|homestay|resort|hotel|accommodation)\b"),
    "attraction": re.compile(
        r"\b(?:tham quan|du lich|diem den|danh lam|thang canh|tourist attraction|sightseeing)\b"
    ),
}


def is_current_location_request(message):
    cue = strip_accents(message)
    return bool(NEARBY_RE.search(cue) or CONTEXTUAL_NEARBY_RE.search(cue))


def current_location_intent(message, fallback="attraction"):
    cue = strip_accents(message)
    for intent, pattern in NEARBY_CATEGORY_CUES.items():
        if pattern.search(cue):
            return intent
    return fallback if fallback in CATEGORY_OF else "attraction"


PERSIST = {
    "days", "interests", "budget_vnd", "budget_level", "budget_scope", "cuisine", "people",
    "start_time", "early", "flexible", "companion", "limit_walk",
    "meal", "dish", "wants", "wish_places", "places", "zone",
    "food_query", "include_meals", "midday_rest", "cafe_requested",
    "day_end", "stops_per_day", "travel_date",
    "dietary_restrictions", "transport_mode", "origin",
}
MEAL_WINDOW = {"breakfast": ("08:00", "09:00"), "lunch": ("11:30", "13:00"), "dinner": ("18:30", "20:00")}
FRIENDLY = {"itinerary": "lập lịch trình", "food": "tìm quán ăn", "cafe": "tìm quán cà phê",
            "attraction": "tìm địa điểm tham quan", "accommodation": "tìm chỗ ở", "transport": "hỏi đường đi",
            "weather": "hỏi thời tiết", "modify_itinerary": "chỉnh lịch trình", "clarify_reply": "trả lời câu hỏi của mình",
            "greeting": "chào hỏi", "ask_detail": "hỏi chi tiết địa điểm", "out_of_scope": "hỏi ngoài phạm vi"}
CHOICE_OK = {
    "days": lambda v: type(v) is int and 1 <= v <= 7,
    "interests": lambda v: v in INTEREST_QUERY,
    "meal": lambda v: v in {"breakfast", "lunch", "dinner"},
    "companion": lambda v: v in {"couple", "family", "friends", "solo"},
    "flexible": lambda v: v is True,
}


@dataclass
class State:
    slots: dict = field(default_factory=dict)
    pending: str | None = None
    pending_for: str | None = None
    asked: set = field(default_factory=set)
    plan: list = field(default_factory=list)
    lang: str = "vi"
    pos: tuple[float, float] | None = None
    history: list[dict[str, str]] = field(default_factory=list)
    route_dest: object | None = None
    requested_place_ids: set = field(default_factory=set)
    starting_new_itinerary: bool = False
    travel_date: str | None = None
    wx_date: str | None = None
    last_place_id: int | None = None
    last_search_intent: str | None = None
    last_search_place_ids: list[int] = field(default_factory=list)
    last_search_context: dict = field(default_factory=dict)


def wants_remove(msg):
    """'bỏ/bớt/xóa' - phân biệt với 'bộ' trong 'đi bộ': chỉ dùng bản không dấu khi cả câu gõ không dấu."""
    m = msg.lower()
    return bool(REMOVE_ACC.search(m) or (m.isascii() and REMOVE_ASCII.search(m)))


def wants_add(msg):
    m = msg.lower()
    return bool(ADD_ACC.search(m) or (m.isascii() and ADD_ASCII.search(m)))


def wants_replace(msg):
    m = msg.lower()
    normalized = strip_accents(m)
    return bool(REPLACE_ACC.search(m) or REPLACE_ACC.search(normalized) or REPLACE_ASCII.search(normalized))


def reply(text, steps, suggestions=None, links=None, closing=None):
    meta = suggestions if isinstance(suggestions, dict) else {}
    options = meta.get("options", []) if meta else (suggestions or [])
    for option in options:
        if isinstance(option, dict) and "message" not in option:
            option["message"] = option.get("text", option.get("label", ""))
    return {
        "text": text,
        "steps": steps,
        "suggestions": options,
        "suggestion_mode": meta.get("mode", "single"),
        "multi_template": meta.get("multi_template"),
        "confirm_label": meta.get("confirm_label"),
        "links": links or [],
        "closing": closing,
    }


def is_attraction(p):
    if p.category == "tourist_attraction":
        return True
    return p.category == "shopping" and strip_accents(p.name).startswith(("cho ", "lang "))


def fits_meal(p, meal):
    ot, ct = getattr(p, "open_time", None), getattr(p, "close_time", None)
    if not meal or not ot or not ct:
        return True
    must_open_by, must_close_after = MEAL_WINDOW[meal]
    return ot <= must_open_by and ct >= must_close_after


def dish_match(p, dishes):
    text = strip_accents(f"{p.name} {p.description or ''}")
    return any(d in text for d in dishes)


def cuisine_match(place, cuisine):
    if cuisine == "vietnamese":
        text = strip_accents(
            f"{place.name} {place.description or ''} "
            f"{getattr(place, 'cuisine', '') or ''}"
        )
        return any(term in text for term in ("vietnamese", "viet food", "am thuc viet", "mon viet"))
    return False


def respects_dietary_restrictions(place, restrictions):
    if not restrictions:
        return True
    text = strip_accents(
        f"{place.name} {place.description or ''} "
        f"{getattr(place, 'cuisine', '') or ''}"
    )
    seafood_terms = ("hai san", "seafood", "tom", "cua", "muc", "oc", "ca")
    if "no_seafood" in restrictions and any(term in text for term in seafood_terms):
        return False
    if "vegetarian" in restrictions and not any(
        term in text for term in ("chay", "vegetarian", "vegan", "rau")
    ):
        return False
    if "no_pork" in restrictions and any(term in text for term in ("heo", "pork", "ba chi")):
        return False
    if "no_beef" in restrictions and any(term in text for term in ("bo", "beef")):
        return False
    if "non_spicy" in restrictions and any(term in text for term in ("cay", "spicy")):
        return False
    return True


def find_place(db, names, message):
    """Khớp tên người dùng nêu với địa điểm trong dữ liệu. Chặt để không nhận nhầm một mảnh tên:
    - cả tên địa điểm xuất hiện trong câu, hoặc
    - cụm người dùng nêu (từ 2 từ trở lên) nằm trọn, đúng ranh giới từ, trong tên địa điểm."""
    msg = " " + strip_accents(message) + " "
    cands = [c for c in (strip_accents(n).strip() for n in names) if len(c) > 2]
    best, best_len = None, 0
    for p in place_repo.all_active(db):
        pn = strip_accents(p.name).strip()
        hits = []
        if " " + pn + " " in msg:
            hits.append(len(pn))
        for c in cands:
            if " " + pn + " " in " " + c + " ":
                hits.append(len(pn))
            elif len(c.split()) >= 2 and " " + c + " " in " " + pn + " ":
                hits.append(len(c))
        if hits and max(hits) > best_len:
            best, best_len = p, max(hits)
    return best


def phrase_around(msg, fragment):
    """Để báo 'không tìm thấy', lấy cả cụm tên viết hoa chứa mảnh được nhận diện (vd 'Rồng Vàng Hạ Long')."""
    for m in re.finditer(r"(?:[A-ZÀ-Ỹ][^\s,.;:!?]*\s?)+", msg):
        if fragment.lower() in m.group(0).lower():
            return m.group(0).strip()
    return fragment


def apply_choice(slots, choice):
    """Lựa chọn bấm chọn từ giao diện: kiểm tra chặt rồi ghi thẳng vào slot (không phụ thuộc NLU)."""
    if not isinstance(choice, dict):
        return
    slot, values = choice.get("slot"), choice.get("values")
    if slot not in CHOICE_OK or not isinstance(values, list):
        return
    ok = [v for v in values if CHOICE_OK[slot](v)]
    if not ok:
        return
    if slot == "interests":
        slots["interests"] = list(dict.fromkeys(ok))
    else:
        slots[slot] = ok[0]


def merge_slots(st, slots):
    for k, v in slots.items():
        if k == "interests":
            cur = st.slots.setdefault("interests", [])
            cur.extend(i for i in v if i not in cur)
        elif k == "dietary_restrictions":
            cur = st.slots.setdefault("dietary_restrictions", [])
            cur.extend(i for i in v if i not in cur)
        elif k in PERSIST:
            st.slots[k] = v


def by_id_of(db, plan):
    ids = {s["id"] for d in plan for s in d["stops"] if s["id"] is not None}
    return {p.id: p for p in place_repo.by_ids(db, ids)}


def describe_slots(slots):
    parts = []
    if slots.get("places"):
        parts.append("địa điểm: " + ", ".join(slots["places"]))
    if slots.get("dish"):
        parts.append("món: " + ", ".join(compose.DISH_LABEL.get(d, d) for d in slots["dish"]))
    if slots.get("limit_walk"):
        parts.append("hạn chế đi bộ")
    for key, label in (("meal", "bữa"), ("days", "số ngày"), ("start_time", "giờ bắt đầu"),
                       ("companion", "đi cùng"), ("budget_vnd", "ngân sách")):
        if key in slots:
            parts.append(f"{label}: {slots[key]}")
    if slots.get("wants"):
        parts.append("mong muốn: " + ", ".join({"coffee": "cà phê", "rest": "nghỉ trưa"}[w] for w in slots["wants"]))
    if slots.get("interests"):
        parts.append("sở thích: " + ", ".join(nlg.label(i, "vi") for i in slots["interests"]))
    if slots.get("early"):
        parts.append("muốn đi sớm")
    return "; ".join(parts)


# ---------- giải thích thời gian di chuyển ----------
def explain(plan, lang, only=None):
    out = []
    for i, d in enumerate(plan):
        if only is not None and i != only:
            continue
        if d["saved"] >= 10:
            out.append(nlg.say("explain_saved", lang, d=i + 1, t=d["travel_min"], s=d["saved"]))
        elif d["travel_min"] == 0:
            pass
        elif d["zones"] and len(d["zones"]) <= 2:
            out.append(nlg.say("explain_near", lang, d=i + 1, t=d["travel_min"], zones=", ".join(d["zones"])))
        else:
            out.append(nlg.say("explain_near2", lang, d=i + 1, t=d["travel_min"]))
    return " ".join(out)


def brief(p):
    desc = (p.description or "").strip().split(". ")[0][:110]
    bits = [desc] if desc else []
    if p.address:
        bits.append(f"Địa chỉ: {p.address}")
    if p.rating is not None:
        bits.append(f"Đánh giá: {p.rating:g}/5")
    if p.opening_hours and "kiem tra" not in strip_accents(p.opening_hours):
        bits.append(f"Giờ mở cửa: {p.opening_hours}")
    verified_prices = [
        price for price in (getattr(p, "prices", None) or ())
        if getattr(price, "currency", None) == "VND"
        and getattr(price, "source_url", None)
        and getattr(price, "verified_at", None) is not None
    ]
    if verified_prices:
        price = min(verified_prices, key=lambda item: item.price_max_vnd)
        low = f"{price.price_min_vnd:,}".replace(",", ".")
        high = f"{price.price_max_vnd:,}".replace(",", ".")
        amount = low if price.price_min_vnd == price.price_max_vnd else f"{low}–{high}"
        bits.append(f"{price.item_name}: {amount} VND/{price.unit}")
    else:
        estimate = format_estimate(p)
        if estimate["price_source_status"] == "estimate":
            bits.append(f"Giá tham khảo: {estimate['estimated_price_text']}")
    return " – ".join(bits)


def _verified_price_within(place, budget_vnd):
    return any(
        getattr(price, "currency", None) == "VND"
        and getattr(price, "price_max_vnd", budget_vnd + 1) <= budget_vnd
        and bool(getattr(price, "source_url", None))
        and getattr(price, "verified_at", None) is not None
        for price in (getattr(place, "prices", None) or ())
    )


def _itinerary_place_budget_compatible(place, budget_vnd):
    if budget_vnd is None:
        return True
    verified = [
        price for price in (getattr(place, "prices", None) or ())
        if getattr(price, "currency", None) == "VND"
        and getattr(price, "source_url", None)
        and getattr(price, "verified_at", None) is not None
    ]
    if not verified:
        return True
    return any(
        getattr(price, "price_max_vnd", budget_vnd + 1) <= budget_vnd
        for price in verified
    )


def _place_area_matches(place, area):
    return (
        getattr(place, "zone", None) == area
        or area_of(f"{place.name} {place.address or ''}") == area
    )


def _previous_assistant_place(db, st):
    previous_answer = next(
        (
            item.get("content", "")
            for item in reversed(st.history)
            if item.get("role") == "assistant"
        ),
        "",
    )
    matches = [
        (previous_answer.casefold().find(place.name.casefold()), place)
        for place in place_repo.all_active(db)
        if place.name and place.name.casefold() in previous_answer.casefold()
    ]
    return min(matches, key=lambda match: match[0])[1] if matches else None


# ---------- tìm kiếm ----------
def handle_search(st, db, intent, msg, slots, place, steps):
    lang, meal = st.lang, slots.get("meal")
    cue = strip_accents(msg)
    is_search_followup = bool(
        CONTEXTUAL_NEARBY_RE.search(cue)
        or NEAR_BEACH_RE.search(cue)
        or RELATED_SEARCH_RE.search(cue)
    )
    previous_context = st.last_search_context if is_search_followup else {}

    if NEAR_BEACH_RE.search(cue):
        return handle_nearest_to_beach(st, db, steps)
    if not is_search_followup:
        st.last_search_place_ids = []
        st.last_search_context = {}
        st.last_search_intent = None

    if NEARBY_RE.search(cue):
        if st.pos is None:
            st.pending = st.pending_for = intent
            option = compose.opt(
                "Dùng vị trí của tôi" if lang == "vi" else "Use my location",
                "__geo__",
            )
            steps.append("Chưa có vị trí được chia sẻ → chưa thể xác định địa điểm gần bạn")
            return reply(
                "Mình chưa được cấp vị trí nên chưa thể xếp địa điểm theo khoảng cách. "
                "Bạn có thể chia sẻ vị trí hoặc nêu khu vực muốn tìm."
                if lang == "vi" else
                "I don't have your location, so I can't rank nearby places yet. "
                "Share it or tell me which area to search.",
                steps,
                compose.sug([option]),
            )

        rk = get_ranker(db)
        lat, lng = st.pos
        category_intent = next(
            (key for key, pattern in NEARBY_CATEGORY_CUES.items() if pattern.search(cue)),
            None,
        )
        categories = (
            CATEGORY_OF[category_intent]
            if category_intent else
            set().union(*CATEGORY_OF.values(), {"shopping"})
        )
        candidates, seen = [], set()
        for p in rk.places:
            if p.id in seen or p.category not in categories:
                continue
            if p.latitude is None or p.longitude is None:
                continue
            if not (-90 <= p.latitude <= 90 and -180 <= p.longitude <= 180):
                continue
            seen.add(p.id)
            distance = planner_service.haversine((lat, lng), (p.latitude, p.longitude))
            candidates.append((distance, p))

        candidates.sort(key=lambda item: (item[0], -(item[1].rating or 0)))
        try:
            radius_km = min(10.0, max(0.1, float(os.getenv("NEARBY_SEARCH_RADIUS_KM", "5"))))
        except ValueError:
            radius_km = 5.0
        max_radius_km = 10.0
        nearby = [(distance, p) for distance, p in candidates if distance <= radius_km]
        if len(nearby) < 5:
            nearby = [(distance, p) for distance, p in candidates if distance <= max_radius_km]
        nearby = nearby[:5]
        steps.append("Đang tìm trong dữ liệu địa điểm")
        if not nearby:
            if lang == "vi":
                text = (
                    f"Mình chưa có địa điểm phù hợp trong phạm vi {max_radius_km:g} km từ vị trí bạn chia sẻ. "
                    "Dữ liệu hiện tập trung ở Đà Nẵng; bạn có thể cho mình biết khu vực ở Đà Nẵng "
                    "hoặc thử danh mục khác."
                )
            else:
                text = (
                    f"I couldn't find a matching place within {max_radius_km:g} km of the shared location. "
                    "Our data focuses on Da Nang; tell me an area in Da Nang or try another category."
                )
            result = reply(text, steps, compose.sug_menu(lang))
            result["_skip_llm"] = True
            return result
        category_labels = {
            "restaurant": "Quán ăn" if lang == "vi" else "Restaurant",
            "cafe": "Quán cà phê" if lang == "vi" else "Cafe",
            "tourist_attraction": "Điểm tham quan" if lang == "vi" else "Attraction",
            "hotel": "Khách sạn" if lang == "vi" else "Hotel",
            "homestay": "Homestay",
            "accommodation": "Lưu trú" if lang == "vi" else "Accommodation",
            "resort": "Resort",
            "shopping": "Mua sắm" if lang == "vi" else "Shopping",
        }
        lines = []
        for i, (distance, p) in enumerate(nearby, 1):
            details = [category_labels.get(p.category, p.category), f"{distance:.1f} km"]
            if p.address:
                details.append(p.address)
            description = (p.description or "").strip()
            if description:
                details.append(description[:220].rstrip())
            lines.append(f"{i}. {p.name} — " + " · ".join(details))
        max_distance = max(distance for distance, _ in nearby)
        radius_note = (
            f" (mở rộng tới {max_radius_km:g} km)" if max_distance > radius_km else ""
        )
        listed_places = [p for _, p in nearby]
        st.last_place_id = listed_places[0].id
        st.last_search_intent = intent
        st.last_search_place_ids = [p.id for p in listed_places]
        st.last_search_context = {"intent": intent}
        result = reply(
            "Các địa điểm gần vị trí bạn chia sẻ"
            + radius_note
            + " (xếp theo khoảng cách đường chim bay, không phải tuyến đường):\n\n"
            + "\n".join(lines),
            steps,
            compose.sug_after_search(nearby[0][1].name, lang),
            compose.maps_links(
                [{"stops": [{"id": p.id, "kind": "visit"}]} for p in listed_places],
                {p.id: p for p in listed_places},
                lang,
            ),
        )
        result["_skip_llm"] = True
        return result

    if len(msg.split()) <= 3 and not slots and intent not in st.asked:
        st.asked.add(intent)
        st.pending = st.pending_for = intent
        steps.append("Câu hỏi còn thiếu thông tin → mình sẽ hỏi lại bạn")
        builder = {"food": compose.sug_meal, "cafe": compose.sug_cafe, "attraction": compose.sug_interests}.get(intent)
        return reply(nlg.say(f"ask_{intent}", lang), steps, builder(lang) if builder else None)
    st.pending = st.pending_for = None
    st.asked.discard(intent)
    rk = get_ranker(db)
    steps.append("Đang truy cập cơ sở dữ liệu địa điểm")
    interests = slots.get("interests", [])
    famous = intent == "attraction" and not interests and not place
    search_dish = slots.get("dish") or previous_context.get("dish", [])
    search_cuisine = slots.get("cuisine") or previous_context.get("cuisine")
    query = " ".join([msg] + [INTEREST_QUERY[i] for i in interests] + [MEAL_QUERY.get(meal, "")]
                     + search_dish + ([search_cuisine] if search_cuisine else [])
                     + (["noi tieng bieu tuong"] if famous else []))
    results = rk.rank(
        query,
        k=max(len(rk.places), 1),
        categories=CATEGORY_OF[intent],
        anchor=place,
    )
    area = (
        slots.get("zone")
        or area_of(msg)
        or previous_context.get("zone")
    )
    if area == "hoi_an":
        result = reply(
            "Trợ lý hiện chỉ tra cứu POI ở Đà Nẵng; dữ liệu Hội An/Quảng Nam nằm ngoài phạm vi hỗ trợ.",
            steps,
        )
        result["_skip_llm"] = True
        return result
    if area:
        results = [candidate for candidate in results if _place_area_matches(candidate, area)]
        steps.append(f"Đang lọc địa điểm theo khu vực {area.replace('_', ' ')}")
    if intent == "food" and search_dish:
        results = [candidate for candidate in results if dish_match(candidate, search_dish)]
        if not results:
            result = reply(
                "Mình chưa tìm thấy quán có món này trong dữ liệu Đà Nẵng.",
                steps,
            )
            result["_skip_llm"] = True
            return result
    if intent == "food" and search_cuisine:
        results = [
            candidate for candidate in results
            if cuisine_match(candidate, search_cuisine)
        ]
        if not results:
            result = reply(
                "Dữ liệu hiện chưa phân loại ẩm thực một cách có thể xác minh; "
                "mình chưa thể xác nhận quán nào phục vụ món Việt.",
                steps,
            )
            result["_skip_llm"] = True
            return result
    dietary_restrictions = slots.get("dietary_restrictions") or st.slots.get("dietary_restrictions", [])
    if intent == "food" and dietary_restrictions:
        results = [
            candidate for candidate in results
            if respects_dietary_restrictions(candidate, dietary_restrictions)
        ]
        steps.append("Đang loại quán không phù hợp ràng buộc ẩm thực")
    budget_vnd = slots.get("budget_vnd")
    if budget_vnd is None:
        budget_vnd = previous_context.get("budget_vnd")
    budget_scope = slots.get("budget_scope") or previous_context.get("budget_scope")
    group_total_notice = (
        budget_vnd is not None and budget_scope == "group_total"
    )
    if budget_vnd is not None and not group_total_notice:
        results = [
            candidate
            for candidate in results
            if _verified_price_within(candidate, budget_vnd)
        ]
        steps.append(f"Đang lọc theo giá tối đa {budget_vnd:,} VND có nguồn xác minh")
        if not results:
            has_verified_prices = any(
                getattr(price, "currency", None) == "VND"
                and bool(getattr(price, "source_url", None))
                and getattr(price, "verified_at", None) is not None
                for candidate in rk.places
                if candidate.category in CATEGORY_OF[intent]
                for price in (getattr(candidate, "prices", None) or ())
            )
            text = (
                f"Mình chưa tìm thấy địa điểm có mức giá đã ghi nhận dưới "
                f"{budget_vnd:,} VND."
                if has_verified_prices
                else (
                    f"Dữ liệu hiện chưa có mức giá VND kèm nguồn xác minh cho "
                    f"{'quán ăn' if intent == 'food' else 'địa điểm'}; "
                    f"mình chưa thể xác nhận nơi nào dưới {budget_vnd:,} VND."
                )
            )
            result = reply(text, steps)
            result["_skip_llm"] = True
            return result
    steps.append("Đang xếp hạng theo mức độ phù hợp" + (f" và khoảng cách tới {compose.short(place.name)}" if place else ""))
    if area and not results:
        result = reply(
            f"Mình chưa tìm thấy địa điểm phù hợp trong khu vực "
            f"{area.replace('_', ' ')} ở dữ liệu hiện có.",
            steps,
            compose.sug_menu(lang),
        )
        result["_skip_llm"] = True
        return result
    if meal:
        results = [p for p in results if fits_meal(p, meal)]
        steps.append(f"Đang lọc quán mở cửa phù hợp bữa {meal}: còn {len(results)} quán")
    if slots.get("budget_level") == "low":
        results = [
            p for p in results
            if p.price_level is not None and p.price_level <= 2
        ]
        steps.append("Đang lọc theo mức giá thấp đã ghi nhận trong dữ liệu")
    results = results[:5 if intent == "attraction" else 4]
    if not results:
        return reply(nlg.say("no_result", lang), steps, compose.sug_menu(lang))
    lines = [nlg.search_intro(lang, compose.short(place.name) if place else "", meal)]
    lines += [f"{i}. {p.name}" + (f" – {brief(p)}" if brief(p) else "") for i, p in enumerate(results, 1)]
    st.last_place_id = results[0].id
    st.last_search_intent = intent
    st.last_search_place_ids = [candidate.id for candidate in results]
    st.last_search_context = {
        "intent": intent,
        "zone": area,
        "budget_vnd": budget_vnd,
        "budget_scope": budget_scope,
        "dish": search_dish,
        "cuisine": search_cuisine,
    }
    if famous:
        lines.append("\n(Mình chọn theo mức độ nổi bật trong dữ liệu hiện có; đây không phải bảng xếp hạng chính thức.)")
    links = []
    for p in results[:4]:
        links += compose.place_link(p, lang)
    steps.append("Đang tạo liên kết Google Maps cho các địa điểm")
    text = "\n".join(lines)
    if group_total_notice:
        text += (
            "\n\nNgân sách bạn nêu là tổng cho cả nhóm/chuyến đi; dữ liệu giá theo từng món "
            "không đủ để xác nhận tổng chi phí, nên mình không dùng số này làm giá mỗi người."
        )
    text += "\n\n" + nlg.say("search_followup", lang) + " " + compose.closing(None, lang, "search")
    return reply(text, steps, compose.sug_after_search(results[0].name, lang), links)


def handle_nearest_to_beach(st, db, steps):
    previous_places = place_repo.by_ids(db, st.last_search_place_ids)
    beaches = [
        item
        for item in place_repo.all_active(db)
        if item.category == "tourist_attraction"
        and "bien" in strip_accents(item.name)
        and item.latitude is not None
        and item.longitude is not None
    ]
    candidates = [
        item
        for item in previous_places
        if item.latitude is not None and item.longitude is not None
    ]
    if not candidates or not beaches:
        result = reply(
            "Mình chưa có đủ danh sách kết quả trước đó và tọa độ bãi biển để so sánh khoảng cách chính xác.",
            steps,
        )
        result["_skip_llm"] = True
        return result

    distances = []
    for candidate in candidates:
        distance = min(
            planner_service.haversine(
                (candidate.latitude, candidate.longitude),
                (beach.latitude, beach.longitude),
            )
            for beach in beaches
        )
        distances.append((distance, candidate))
    distances.sort(key=lambda item: item[0])
    lines = [
        f"{index}. {candidate.name} — khoảng {distance:.1f} km đường chim bay"
        for index, (distance, candidate) in enumerate(distances[:3], 1)
    ]
    result = reply(
        "Trong các kết quả vừa tìm, địa điểm gần bãi biển nhất là:\n" + "\n".join(lines),
        steps,
        links=[
            link
            for _, candidate in distances[:3]
            for link in compose.place_link(candidate, st.lang)
        ],
    )
    result["_skip_llm"] = True
    return result


# ---------- lập lịch ----------
def resolve_must(db, rk, names, scores):
    """Tên/khu vực người dùng nêu -> danh sách địa điểm cụ thể trong dữ liệu."""
    must, seen = [], set()
    for raw in names:
        zone, pick = area_of(raw), []
        if zone:
            cands = [p for p in rk.places if is_attraction(p) and getattr(p, "zone", None) == zone]
            if not cands:
                p = find_place(db, [raw], raw)
                cands = [p] if p else []
            longs = [p for p in cands if pl.is_long(p)]
            if longs:
                pick = [max(longs, key=lambda p: scores.get(p.id, 0))]
            else:
                budget = 0
                for p in sorted(cands, key=lambda p: -scores.get(p.id, 0)):
                    if len(pick) < 2 and budget + pl.duration(p) <= 150:
                        pick.append(p)
                        budget += pl.duration(p)
        else:
            p = find_place(db, [raw], raw)
            pick = [p] if p else []
        for p in pick:
            if p.id not in seen:
                must.append(p)
                seen.add(p.id)
    return must


def make_day_kwargs(rk, foods, dish, meal, wants, must_ids, day_end=None, include_meals=False):
    dish_foods = [p for p in foods if dish and dish_match(p, dish)]

    def kw(group, used):
        out = {"must_ids": set(must_ids)}
        if include_meals and not group:
            out["food_only"] = True
        if day_end is not None:
            out["day_end"] = day_end
        full_day_attraction = any(pl.is_long(place) for place in group)
        near = None
        if (meal == "breakfast" or include_meals) and not full_day_attraction:
            cands = rk.rank(" ".join(dish + [MEAL_QUERY["breakfast"]]), k=20, categories={"restaurant"}, exclude=used)
            cands = [p for p in cands if fits_meal(p, "breakfast")]
            if dish:
                cands = [p for p in cands if dish_match(p, dish)] or cands
            if cands:
                out["breakfast"], near = cands[0], cands[0]
                out["day_start"] = "07:00"
        elif dish and dish_foods:
            out["foods"] = dish_foods                       # bữa trưa/tối ưu tiên đúng món người dùng muốn
        if "coffee" in wants and not full_day_attraction:
            cs = rk.rank("ca phe", k=10, categories={"cafe"}, anchor=near, exclude=used)
            early = [p for p in cs if (getattr(p, "open_time", None) or "00:00") <= "08:30"] or cs
            if early:
                out["coffee"] = early[0]
        if "rest" in wants:
            out["rest_min"] = 90
        return out
    return kw


def _zone_fragment(value, zone):
    normalized = strip_accents(value).strip()
    return any(
        normalized == alias
        for alias in AREA_ALIASES.get(zone, ())
    )


def _area_location_context(message, area):
    normalized_message = strip_accents(message)
    normalized_area = strip_accents(area).strip()
    return bool(
        re.search(
            rf"\b(?:o|tai|khu vuc|in|near|around|at)"
            rf"(?:\s+(?:khu vuc|area|region))?\s+{re.escape(normalized_area)}\b",
            normalized_message,
        )
    )


def itinerary_data(st, msg, by_id):
    activities = []
    cost_attendance = 0
    cost_meals = 0
    cost_cafe = 0
    cost_transport = 0
    travelers = st.slots.get("people") or 1
    budget_is_verified = True
    for day_number, day in enumerate(st.plan, 1):
        stops = list(day["stops"])
        for item in day.get("breaks", []):
            stops.append({
                **item,
                "id": None,
                "kind": "break",
            })
        day_items = []
        for order, stop in enumerate(sorted(stops, key=lambda x: pl.to_min(x["start"])), 1):
            place = by_id.get(stop.get("id"))
            kind = stop.get("kind", "activity")
            estimated_cost = None
            if place is not None:
                verified = [
                    price for price in (getattr(place, "prices", None) or ())
                    if getattr(price, "currency", None) == "VND"
                    and getattr(price, "source_url", None)
                    and getattr(price, "verified_at", None) is not None
                ]
                if kind == "meal":
                    if verified:
                        estimated_cost = max(price.price_max_vnd for price in verified) * travelers
                    else:
                        budget_is_verified = False
                        low, high, _, _ = estimate_place_price(place)
                        estimated_cost = round((low + high) / 2) * travelers
                    cost_meals += estimated_cost
                elif kind == "cafe":
                    if verified:
                        estimated_cost = max(price.price_max_vnd for price in verified) * travelers
                    else:
                        budget_is_verified = False
                        low, high, _, _ = estimate_place_price(place)
                        estimated_cost = round((low + high) / 2) * travelers
                    cost_cafe += estimated_cost
                elif kind == "visit" and place.category == "tourist_attraction":
                    if verified:
                        estimated_cost = max(price.price_max_vnd for price in verified) * travelers
                    else:
                        budget_is_verified = False
                        low, high, _, _ = estimate_place_price(place)
                        estimated_cost = round((low + high) / 2) * travelers
                    cost_attendance += estimated_cost
            day_items.append({
                "order": order,
                "kind": kind,
                "place_id": getattr(place, "id", None),
                "title": stop.get("name") or getattr(place, "name", "Hoạt động tự do"),
                "start_time": stop.get("start"),
                "end_time": stop.get("end"),
                "description": getattr(place, "description", None),
                "address": getattr(place, "address", None),
                "estimated_cost_vnd": estimated_cost,
                "transport_minutes_from_previous": stop.get("travel"),
            })
        cost_transport += max(50_000 * travelers, day.get("travel_min", 0) * 2_000 * travelers)
        activities.append({
            "day_number": day_number,
            "estimated_travel_minutes": day.get("travel_min"),
            "items": day_items,
        })

    preferences = {
        key: st.slots[key]
        for key in ("interests", "wants", "dish", "companion", "limit_walk", "zone", "include_meals")
        if key in st.slots
    }
    original_request = "\n".join(
        [item["content"] for item in st.history if item.get("role") == "user"] + [msg]
    )
    return {
        "title": f"Lịch trình Đà Nẵng {len(st.plan)} ngày",
        "description": "Lịch trình được tạo từ cuộc trò chuyện DaNang Guide.",
        "original_request": original_request,
        "travel_date": st.slots.get("travel_date"),
        "duration_days": len(st.plan),
        "travelers": st.slots.get("people"),
        "budget": {
            "amount": st.slots.get("budget_vnd"),
            "currency": "VND",
            "level": st.slots.get("budget_level"),
        },
        "preferences": preferences,
        "days": activities,
        "estimated_cost": {
            "attendance_vnd": cost_attendance,
            "meals_vnd": cost_meals,
            "cafe_vnd": cost_cafe,
            "transport_vnd": cost_transport,
            "total_vnd": cost_attendance + cost_meals + cost_cafe + cost_transport,
            "travelers": travelers,
            "verified_data_only": budget_is_verified,
        },
        "verified_data_only": budget_is_verified,
    }


def handle_itinerary(st, db, place, steps, msg):
    lang, s, assumed = st.lang, st.slots, False
    wish_places, dish = s.get("wish_places", []), s.get("dish", [])
    wants, meal = s.get("wants", []), s.get("wish_meal")
    if wish_places:
        ranker = get_ranker(db)
        preliminary_scores = ranker.score_map(" ".join(wish_places))
        st.requested_place_ids = {
            item.id for item in resolve_must(db, ranker, wish_places, preliminary_scores)
        }
    rich = (
        len(wish_places) + len(dish) + len(wants) + (1 if meal else 0) >= 1
        or bool(s.get("include_meals"))
        or bool(s.get("day_end") or s.get("stops_per_day"))
    )

    if "days" not in s:
        if "days" in st.asked:
            st.pending, st.pending_for = "days", "itinerary"
            steps.append("Bạn đã nêu thêm yêu cầu → mình vẫn cần biết số ngày")
            return reply(nlg.say("ask_days", lang), steps, compose.sug_days(lang))
        if rich:
            s["days"], assumed = 1, True
        else:
            st.asked.add("days")
            st.pending, st.pending_for = "days", "itinerary"
            steps.append("Thiếu số ngày → mình sẽ hỏi lại bạn")
            return reply(nlg.say("ask_days", lang), steps, compose.sug_days(lang))
    if not rich and not s.get("interests") and not s.get("flexible") and "interests" not in st.asked:
        st.asked.add("interests")
        st.pending, st.pending_for = "interests", "itinerary"
        steps.append("Chưa rõ sở thích → mình sẽ hỏi lại bạn")
        return reply(nlg.say("ask_interest", lang), steps, compose.sug_interests(lang))

    st.pending = st.pending_for = None
    rk = get_ranker(db)
    steps.append("Đang truy cập cơ sở dữ liệu địa điểm")
    interests = s.get("interests", [])
    scores = rk.score_map(" ".join(INTEREST_QUERY[i] for i in interests) or "noi tieng pho bien")
    attrs = [p for p in rk.places if is_attraction(p)]
    food_primary = (
        bool(s.get("include_meals"))
        or bool(dish)
        or bool(meal)
        or "food" in interests
    )
    if food_primary and set(interests).issubset({"food"}):
        attrs = []
    must = resolve_must(db, rk, wish_places, scores)
    st.requested_place_ids = {p.id for p in must}
    if must:
        steps.append("Đã khớp địa điểm bạn nêu: " + ", ".join(compose.short(p.name) for p in must))
        if food_primary:
            attrs = list({p.id: p for p in (attrs + must)}.values())
    for p in must:
        scores[p.id] = 2.0
    low = s.get("budget_level") == "low" or (s.get("budget_vnd") or 10 ** 9) <= 500_000
    foods = [
        p for p in rk.places
        if p.category == "restaurant"
        and respects_dietary_restrictions(p, s.get("dietary_restrictions", []))
        and (
            _itinerary_place_budget_compatible(p, s["budget_vnd"])
            if s.get("budget_vnd") is not None and s.get("budget_scope") != "group_total"
            else (
                True
                if s.get("budget_scope") == "group_total"
                else True
            )
        )
    ]
    cafes = [
        p for p in rk.places
        if p.category == "cafe"
        and (
            _verified_price_within(p, s["budget_vnd"])
            if s.get("budget_vnd") is not None and s.get("budget_scope") != "group_total"
            else True
        )
    ]
    n_days = min(int(s["days"]), 7)
    start = s.get("start_time") or ("06:30" if s.get("early") else None)
    steps.append("Đang ước tính thời gian di chuyển giữa các khu vực")
    steps.append("Đang tìm kiếm địa điểm phù hợp với yêu cầu")
    per_day = int(s.get("stops_per_day", 4))
    groups = (
        [must] if (must and n_days == 1)
        else pl.split_days(attrs, scores, n_days, per_day=per_day)
    )
    if not attrs and not must:
        groups = [[] for _ in range(n_days)]
    steps.append("Đang xếp lịch theo giờ mở cửa, thời lượng tham quan và bữa ăn")
    kwfn = make_day_kwargs(
        rk, foods, dish, meal, wants, [p.id for p in must],
        day_end=s.get("day_end"),
        include_meals=bool(s.get("include_meals")),
    )
    st.plan = pl.plan_groups(groups, foods, cafes, start, kwfn)
    if food_primary and not attrs and not must:
        food_only_plan = []
        used_meal_ids = set()
        for day_number in range(n_days):
            meal_candidates = [
                p for p in foods
                if p.id not in used_meal_ids
                and fits_meal(p, "breakfast")
            ]
            breakfast_place = meal_candidates[0] if meal_candidates else (foods[0] if foods else None)
            if breakfast_place is not None:
                used_meal_ids.add(breakfast_place.id)
            day_plan = pl.build_day(
                [],
                foods,
                cafes,
                "07:00",
                breakfast=breakfast_place,
                avoid=used_meal_ids,
                food_only=True,
            )
            day_plan["attr_ids"] = []
            day_plan["opts"] = {
                "breakfast_id": getattr(breakfast_place, "id", None),
                "coffee_id": None,
                "rest_min": 0,
                "must_ids": [],
            }
            used_meal_ids.update(
                stop["id"]
                for stop in day_plan["stops"]
                if stop.get("kind") == "meal" and stop.get("id") is not None
            )
            food_only_plan.append(day_plan)
        if food_only_plan:
            st.plan = food_only_plan
    if not st.plan:
        return reply(nlg.say("no_result", lang), steps, compose.sug_menu(lang))
    for k in ("days", "start_time", "early"):
        s.pop(k, None)
    st.asked -= {"days", "interests"}
    st.starting_new_itinerary = False

    by_id = by_id_of(db, st.plan)
    companion = s.get("companion")
    who = compose.who(lang, companion)
    scope = ("một ngày" if lang == "vi" else "a day") if len(st.plan) == 1 else (
        f"{len(st.plan)} ngày" if lang == "vi" else f"{len(st.plan)} days")
    summary = compose.wishes_summary(
        {"dish": dish, "meal": meal, "wants": wants, "include_meals": s.get("include_meals")},
        [w.title() for w in wish_places],
        lang,
    )
    if summary:
        intro = (f"Mình đã sắp xếp {scope} thật trọn vẹn cho {who} rồi nhé! Mình hiểu {who} muốn: {summary}."
                 if lang == "vi" else f"I've put together {scope} for {who}! Here's what I understood: {summary}.")
    else:
        topic = ""
        if interests:
            labs = ", ".join(nlg.label(i, lang) for i in interests)
            topic = f" (ưu tiên: {labs})" if lang == "vi" else f" (focus: {labs})"
        intro = nlg.say("plan_intro", lang, n=len(st.plan), topic=topic)
    parts = [intro]
    if s.get("budget_vnd") is not None:
        budget_scope = s.get("budget_scope")
        if budget_scope == "per_person":
            parts.append(
                f"Mình đã ghi nhận ngân sách {s['budget_vnd']:,} VND/người "
                "và đang dùng mức giá tham khảo để kiểm tra tổng chi phí."
                if lang == "vi"
                else f"I noted a budget of {s['budget_vnd']:,} VND per person "
                     "and am checking against estimated prices."
            )
        elif budget_scope == "group_total":
            parts.append(
                f"Mình đã ghi nhận ngân sách {s['budget_vnd']:,} VND cho cả nhóm "
                "và đang dùng mức giá tham khảo để kiểm tra tổng chi phí."
                if lang == "vi"
                else f"I noted a total budget of {s['budget_vnd']:,} VND "
                     "and am checking against estimated prices."
            )
        else:
            parts.append(
                f"Mình đã ghi nhận ngân sách {s['budget_vnd']:,} VND "
                "và đang dùng mức giá tham khảo để kiểm tra tổng chi phí."
                if lang == "vi"
                else f"I noted a budget of {s['budget_vnd']:,} VND "
                     "and am checking against estimated prices."
            )
    if assumed:
        parts.append("Bạn chưa nói số ngày nên mình tạm xếp trong 1 ngày; nếu muốn chia ra nhiều ngày, bạn chọn bên dưới nhé."
                     if lang == "vi" else "You didn't say how many days, so I assumed 1; pick another length below to split it up.")
    elif not interests and not rich:
        parts.append(nlg.say("plan_popular", lang))
    if s.get("limit_walk"):
        parts.append("Mình ghi nhận bạn muốn hạn chế đi bộ nên ưu tiên các điểm gần nhau và di chuyển bằng xe; "
                     "tuy nhiên dữ liệu hiện chưa có khoảng cách đi bộ trong từng điểm nên mình chưa kiểm chứng được "
                     "quãng đi bộ cụ thể." if lang == "vi" else
                     "I noted you want to limit walking, so I favored nearby stops and travel by vehicle; I can't verify "
                     "the walking distance inside each site with the current data.")
    parts.append(compose.render_plan(st.plan, None, by_id, lang))
    cost_data = itinerary_data(st, msg, by_id)["estimated_cost"]
    if lang == "vi":
        cost_lines = [
            "",
            "Chi phí dự kiến:",
            f"• Vé tham quan: {cost_data['attendance_vnd']:,} VND",
            f"• Ăn uống: {cost_data['meals_vnd']:,} VND",
            f"• Cà phê: {cost_data['cafe_vnd']:,} VND",
            f"• Di chuyển: {cost_data['transport_vnd']:,} VND",
            f"• Tổng cộng: {cost_data['total_vnd']:,} VND",
        ]
        if cost_data["verified_data_only"]:
            cost_lines.append("Các mức trên được tính từ giá đã có nguồn xác minh.")
        else:
            cost_lines.append(
                "Các mục chưa có giá xác minh được tính bằng ước tính tham khảo; "
                "hãy kiểm tra lại vé, thực đơn và giá xe trước khi đi."
            )
        budget_vnd = s.get("budget_vnd")
        if budget_vnd is not None:
            travelers = cost_data["travelers"]
            effective_budget = budget_vnd * travelers if s.get("budget_scope") == "per_person" else budget_vnd
            difference = effective_budget - cost_data["total_vnd"]
            if difference >= 0:
                cost_lines.append(
                    f"Tổng ước tính còn dưới ngân sách khoảng {difference:,} VND."
                )
            else:
                cost_lines.append(
                    f"Tổng ước tính có thể vượt ngân sách khoảng {abs(difference):,} VND."
                )
        parts += cost_lines
    else:
        cost_lines = [
            "",
            "Estimated budget:",
            f"• Admission: {cost_data['attendance_vnd']:,} VND",
            f"• Meals: {cost_data['meals_vnd']:,} VND",
            f"• Coffee: {cost_data['cafe_vnd']:,} VND",
            f"• Transport: {cost_data['transport_vnd']:,} VND",
            f"• Total: {cost_data['total_vnd']:,} VND",
        ]
        cost_lines.append(
            "Items without source-verified prices are estimates; recheck ticket, menu and transport prices."
        )
        parts += cost_lines
    notes = " ".join(x for x in (compose.why_lines(st.plan, None, by_id, lang), explain(st.plan, lang)) if x)
    if notes:
        parts += ["", notes]
    tips = compose.tips_for(st.plan, by_id, lang)
    parts += ["", ("Mẹo nhỏ:" if lang == "vi" else "Quick tips:")] + [f"• {t}" for t in tips]
    parts += ["", compose.closing(companion, lang)]
    steps.append("Đang tạo liên kết Google Maps cho các điểm dừng")
    result = reply(
        "\n".join(parts),
        steps,
        compose.sug_after_plan(st.plan, by_id, lang, assumed),
        compose.maps_links(st.plan, by_id, lang),
    )
    result["itinerary"] = itinerary_data(st, msg, by_id)
    return result


def replan_day(db, st, idx, pinned_id=None, start=None, remove_id=None, add_ids=(), breakfast=None, coffee=None,
               rest_min=None, avoid_extra=()):
    day = st.plan[idx]
    opts = dict(day.get("opts") or {})
    ids = [i for i in day["attr_ids"] if i != remove_id] + [i for i in add_ids if i not in day["attr_ids"]]
    by_id = {p.id: p for p in place_repo.by_ids(db, ids)}
    attrs = [by_id[i] for i in ids if i in by_id]
    foods = place_repo.restaurants(db)
    budget = st.slots.get("budget_vnd")
    if budget is not None and st.slots.get("budget_scope") != "group_total":
        foods = [p for p in foods if _itinerary_place_budget_compatible(p, budget)]
    foods = [p for p in foods if respects_dietary_restrictions(p, st.slots.get("dietary_restrictions", []))]
    avoid = {s["id"] for j, d in enumerate(st.plan) if j != idx for s in d["stops"] if s["kind"] == "meal"}
    avoid.update(set(avoid_extra))
    if breakfast is None and opts.get("breakfast_id"):
        breakfast = place_repo.get(db, opts["breakfast_id"])
    if coffee is None and opts.get("coffee_id"):
        coffee = place_repo.get(db, opts["coffee_id"])
    if breakfast is not None:
        opts["breakfast_id"] = breakfast.id
    if coffee is not None:
        opts["coffee_id"] = coffee.id
    if rest_min is not None:
        opts["rest_min"] = rest_min
    pinned = by_id.get(pinned_id)
    must_ids = set(opts.get("must_ids") or [])
    long_in = next((p for p in attrs if pl.is_long(p)), None)
    displaced = []
    if long_in is not None and len(attrs) > 1:      # điểm cả ngày chiếm trọn ngày, trừ các điểm người dùng yêu cầu rõ
        displaced = [p for p in attrs if p.id != long_in.id and p.id not in must_ids]
        attrs = [p for p in attrs if p not in displaced]
        pinned = pinned or long_in
    if start is None and pinned and pl.is_long(pinned) and pl.to_min(day["start"]) >= 7 * 60 + 30 and not breakfast:
        start = "07:00"
    res = pl.build_day(attrs, foods, None, start or day["start"], pinned=pinned, breakfast=breakfast, avoid=avoid,
                       coffee=coffee, rest_min=opts.get("rest_min", 0))
    gone = set(res["dropped_ids"]) | {p.id for p in displaced}
    res["attr_ids"] = [i for i in ids if i not in gone]
    res["dropped_ids"] = res["dropped_ids"] + [p.id for p in displaced]
    res["dropped"] = res["dropped"] + [p.name for p in displaced]
    res["opts"] = opts
    st.plan[idx] = res
    return res


def relocate_dropped(db, st, idx):
    moved, res = [], st.plan[idx]
    for pid, name in list(zip(res["dropped_ids"], res["dropped"])):
        p = place_repo.get(db, pid)
        for j, d in enumerate(st.plan):
            if j == idx or len(d["attr_ids"]) >= 3 or pl.is_long(p):
                continue
            if any(pl.is_long(x) for x in place_repo.by_ids(db, d["attr_ids"])):
                continue
            r = replan_day(db, st, j, add_ids=[pid])
            if pid in r["attr_ids"]:
                moved.append((name, j + 1))
                res["dropped"].remove(name)
                break
    return moved


def _day_of(st, pid):
    return next((i for i, d in enumerate(st.plan) if pid in d["attr_ids"]), None)


def handle_modify(st, db, msg, slots, place, steps):
    lang, cue = st.lang, strip_accents(msg)
    m = DAY_RE.search(cue)
    idx = int(m.group(1)) - 1 if m else None
    if place and idx is None:
        idx = _day_of(st, place.id)
    if idx is None or idx >= len(st.plan):
        idx = 0
    rk = get_ranker(db)
    first_ids = st.plan[idx]["attr_ids"]
    anchor = place_repo.get(db, first_ids[0]) if first_ids else None
    avoid = {s["id"] for d in st.plan for s in d["stops"]}
    wants_cafe = re.search(r"(cafe|ca phe|coffee)", cue)
    steps.append(f"Đang truy cập lịch trình hiện tại ({len(st.plan)} ngày) để chỉnh")

    if slots.get("budget_vnd") is not None:
        budget = slots["budget_vnd"]
        st.slots["budget_vnd"] = budget
        if slots.get("budget_scope"):
            st.slots["budget_scope"] = slots["budget_scope"]
        for day_idx in range(len(st.plan)):
            replan_day(db, st, day_idx)
        head = (
            f"Đã cập nhật ngân sách xuống {budget:,} VND và xếp lại các điểm phù hợp."
            if lang == "vi"
            else f"Updated the budget to {budget:,} VND and replanned compatible stops."
        )
    elif wants_replace(msg) or ("thay" in cue and "quan" in cue):
        meal_kind = "lunch"
        if re.search(r"\bsang|breakfast\b", cue):
            meal_kind = "breakfast"
        elif re.search(r"\btoi|dinner\b", cue):
            meal_kind = "dinner"
        meal_stops = [
            s for s in st.plan[idx]["stops"]
            if s.get("kind") == "meal"
            and (
                meal_kind == "lunch" and 11 * 60 <= pl.to_min(s["start"]) < 15 * 60
                or meal_kind == "breakfast" and pl.to_min(s["start"]) < 11 * 60
                or meal_kind == "dinner" and pl.to_min(s["start"]) >= 15 * 60
            )
        ]
        if not meal_stops:
            return reply(
                "Mình chưa xác định được bữa ăn cần thay trong lịch hiện tại." if lang == "vi"
                else "I couldn't identify the meal to replace in the current itinerary.",
                steps,
            )
        old_stop = meal_stops[0]
        old_id = old_stop.get("id")
        avoid_extra = {old_id} if old_id is not None else set()
        res = replan_day(db, st, idx, avoid_extra=avoid_extra)
        new_stop = next(
            (
                s for s in res["stops"]
                if s.get("kind") == "meal"
                and (
                    meal_kind == "lunch" and 11 * 60 <= pl.to_min(s["start"]) < 15 * 60
                    or meal_kind == "breakfast" and pl.to_min(s["start"]) < 11 * 60
                    or meal_kind == "dinner" and pl.to_min(s["start"]) >= 15 * 60
                )
            ),
            None,
        )
        if new_stop is None or new_stop.get("id") == old_id:
            return reply(nlg.say("no_result", lang), steps)
        head = (
            f"Đã thay bữa {meal_kind} bằng {new_stop['name']} và giữ các hoạt động khác."
            if lang == "vi"
            else f"Replaced the {meal_kind} stop with {new_stop['name']} and kept the rest."
        )
    elif wants_remove(msg):
        if not place:
            return reply(nlg.say("modify_which", lang), steps, compose.sug_remove(st.plan, lang))
        idx = _day_of(st, place.id)
        if idx is None:
            return reply(nlg.say("not_in_plan", lang, name=compose.short(place.name)), steps)
        replan_day(db, st, idx, remove_id=place.id)
        head = nlg.say("modify_removed", lang, name=compose.short(place.name), d=idx + 1)
    elif wants_add(msg) and slots.get("meal") == "breakfast":
        pick = rk.rank(MEAL_QUERY["breakfast"], k=12, categories={"restaurant"}, anchor=anchor, exclude=avoid)
        pick = [p for p in pick if fits_meal(p, "breakfast")]
        if not pick:
            return reply(nlg.say("no_result", lang), steps)
        replan_day(db, st, idx, breakfast=pick[0])
        head = nlg.say("modify_added", lang, name=compose.short(pick[0].name), d=idx + 1)
    elif wants_add(msg) and wants_cafe and not place:
        pick = rk.rank("ca phe view dep", k=1, categories={"cafe"}, anchor=anchor, exclude=avoid)
        if not pick:
            return reply(nlg.say("no_result", lang), steps)
        replan_day(db, st, idx, coffee=pick[0])
        head = nlg.say("modify_added", lang, name=compose.short(pick[0].name), d=idx + 1)
    elif wants_add(msg) and place:
        have = _day_of(st, place.id)
        if have is not None:
            return reply(nlg.say("already_in_plan", lang, name=compose.short(place.name), d=have + 1), steps)
        if not m:
            def gap(i):
                ids = st.plan[i]["attr_ids"]
                return pl.travel_min(place_repo.get(db, ids[0]) if ids else None, place)
            idx = min(range(len(st.plan)), key=gap)
        replan_day(db, st, idx, add_ids=[place.id])
        head = nlg.say("modify_added", lang, name=compose.short(place.name), d=idx + 1)
    else:
        new_start = slots.get("start_time") or ("06:30" if slots.get("early") else None)
        if not place and not new_start:
            return reply(nlg.say("modify_which_time", lang), steps)
        extra = [place.id] if place and _day_of(st, place.id) is None else []
        res = replan_day(db, st, idx, pinned_id=place.id if place else None, start=new_start, add_ids=extra)
        pin = (f" ({compose.short(place.name)} đi đầu tiên)" if lang == "vi" else f" ({compose.short(place.name)} first)") if place else ""
        head = nlg.say("modify_time", lang, d=idx + 1, pin=pin, start=res["start"])
        first = res["stops"][0] if res["stops"] else None
        if place and first and first["id"] == place.id and getattr(place, "open_time", None) == first["start"]:
            head += " " + nlg.say("earliest", lang, name=compose.short(place.name), t=first["start"])
    steps.append(f"Đang xếp lại ngày {idx + 1} với ràng buộc mới")

    moved = relocate_dropped(db, st, idx)
    changed = [idx] + sorted({d - 1 for _, d in moved})
    by_id = by_id_of(db, st.plan)
    notes = " ".join(x for x in (compose.why_lines(st.plan, [idx], by_id, lang),
                                 explain(st.plan, lang, idx)) if x)
    parts = [head, compose.render_plan(st.plan, changed, by_id, lang)]
    if notes:
        parts += ["", notes]
    parts += [nlg.say("moved", lang, name=compose.short(n), d=d) for n, d in moved]
    parts += ["", "Bạn cần mình chỉnh gì nữa không?" if lang == "vi" else "Anything else you'd like to change?"]
    steps.append("Đang tạo liên kết Google Maps cho các điểm dừng")
    result = reply(
        "\n".join(parts),
        steps,
        compose.sug_after_plan(st.plan, by_id, lang),
        compose.maps_links([st.plan[i] for i in changed], by_id, lang),
    )
    result["itinerary"] = itinerary_data(st, msg, by_id)
    return result


def handle_transport(st, db, msg, slots, place, steps):
    lang = st.lang
    cue = strip_accents(msg)
    match = re.search(
        r"\b(?:từ|tu|from)\s+(.+?)\s+\b(?:đến|den|to)\s+(.+?)(?:\s+(?:đường|duong|thế nào|the nao|bao xa).*)?$",
        msg,
        re.IGNORECASE,
    )
    origin_text = match.group(1).strip() if match else None
    destination_text = match.group(2).strip() if match else None
    destination = find_place(db, slots.get("places", []), msg) or find_place(db, [], msg) or place
    origin = find_place(db, [origin_text], origin_text or "") if origin_text else None

    if destination is None and st.route_dest is not None:
        destination = place_repo.get(db, st.route_dest)
    if destination is None:
        st.pending = st.pending_for = "transport"
        return reply(nlg.say("ask_transport", lang), steps)

    dest_name = compose.short(destination.name)
    dest_query = (
        f"{destination.latitude},{destination.longitude}"
        if pl.has_coords(destination) else f"{dest_name}, Đà Nẵng"
    )

    if st.pos is not None:
        lat, lng = st.pos
        if pl.has_coords(destination):
            km = math.hypot((destination.latitude - lat) * 111, (destination.longitude - lng) * 105)
            minutes = round(km * 1.4 / 30 * 60) + 5
            text = nlg.say("route_gps", lang, b=dest_name, k=round(km, 1), t=minutes)
            text += " " + nlg.say("route_note", lang)
            origin_query = f"{lat},{lng}"
        else:
            text = nlg.say("route_text_origin", lang, a="vị trí của bạn", b=dest_name)
            origin_query = f"{lat},{lng}"
        st.pending = st.pending_for = None
        st.route_dest = None
        steps.append(f"Đang ước tính quãng đường tới {dest_name} từ tọa độ đã chia sẻ")
        return reply(
            text,
            steps,
            links=compose.route_link(origin_query, dest_query, lang),
            closing=compose.closing(None, lang, "search"),
        )

    if origin_text:
        origin_label = origin_text
        if origin is not None:
            origin_label = compose.short(origin.name)
            origin_query = (
                f"{origin.latitude},{origin.longitude}"
                if pl.has_coords(origin) else origin_label + ", Đà Nẵng"
            )
            if pl.has_coords(origin) and pl.has_coords(destination):
                km = pl.km(origin, destination)
                minutes = pl.travel_min(origin, destination)
                text = nlg.say(
                    "route", lang, a=origin_label, b=dest_name,
                    k=round(km, 1), t=minutes,
                ) + " " + nlg.say("route_note", lang)
            else:
                text = nlg.say("route_text_origin", lang, a=origin_label, b=dest_name)
        else:
            origin_query = origin_text
            text = nlg.say("route_text_origin", lang, a=origin_label, b=dest_name)
        st.pending = st.pending_for = None
        st.route_dest = None
        steps.append(f"Đang tạo chỉ đường từ {origin_label} đến {dest_name}")
        return reply(
            text,
            steps,
            links=compose.route_link(origin_query, dest_query, lang),
            closing=compose.closing(None, lang, "search"),
        )

    st.route_dest = destination.id
    st.pending = st.pending_for = "transport"
    label = "Dùng vị trí của tôi" if lang == "vi" else "Use my location"
    option = compose.opt(label, "__geo__")
    text = nlg.say("ask_origin", lang, name=dest_name)
    steps.append(f"Đã tìm thấy điểm đến {dest_name}; đang chờ điểm xuất phát")
    return reply(
        text,
        steps,
        compose.sug([option]),
        compose.route_link("Đà Nẵng", dest_query, lang),
    )


def capture_travel_date(st, message, intent):
    if intent != "itinerary":
        return
    today = datetime.now(wx.TZ).date()
    target, explicit = wx.parse_target_date(message, today)
    if explicit:
        st.travel_date = target.isoformat()
        st.wx_date = st.travel_date
        st.slots["travel_date"] = st.travel_date


def handle_weather(st, db=None, message=None, steps=None):
    # Keep the original dialogue call shape for compatibility with existing routes.
    if steps is None and isinstance(db, list):
        steps = db
        steps.append("Đang truy cập dự báo thời tiết từ Open-Meteo")
        lat, lng = st.pos if st.pos is not None else (None, None)
        return reply(planner_service.weather_text(lat, lng), steps)

    steps = steps or []
    message = message or ""
    today = datetime.now(wx.TZ).date()
    remembered = getattr(st, "travel_date", None)
    if remembered:
        try:
            remembered = date.fromisoformat(remembered)
        except ValueError:
            remembered = None
    target, explicit = wx.parse_target_date(message, today, remembered)
    if not explicit and remembered is None and "neu" in strip_accents(message):
        return reply(
            "Bạn định đi vào ngày nào nhỉ? Cho mình ngày cụ thể để tra dự báo đúng nhé.",
            steps,
        )

    steps.append("Đang truy cập dự báo thời tiết từ Open-Meteo")
    try:
        forecast = get_weather_forecast(forecast_days=wx.FORECAST_DAYS)
    except RuntimeError:
        return reply(
            "Mình đang không kết nối được nguồn dự báo và chưa có dữ liệu lưu đủ mới, "
            "nên chưa thể xác nhận thời tiết. Bạn thử lại sau nhé.",
            steps,
        )

    st.travel_date = target.isoformat()
    st.wx_date = st.travel_date
    plan_start = None
    if st.plan and remembered:
        plan_start = remembered
    elif st.plan and st.slots.get("travel_date"):
        try:
            plan_start = date.fromisoformat(st.slots["travel_date"])
        except (TypeError, ValueError):
            plan_start = None

    itinerary_text = None
    if plan_start and plan_start <= target < plan_start + timedelta(days=len(st.plan)):
        idx = (target - plan_start).days
        ranker = get_ranker(db)
        pool = list(getattr(ranker, "places", []))
        report = wp.adjust_day(
            idx=idx,
            iso=target.isoformat(),
            forecast=forecast,
            get_day=lambda: st.plan[idx],
            by_id_fn=lambda: by_id_of(db, st.plan),
            used_ids_fn=lambda: {
                place_id
                for day in st.plan
                for place_id in day.get("attr_ids", [])
            },
            replan=lambda old_id, new_id: replan_day(
                db, st, idx, remove_id=old_id, add_ids=[new_id]
            ),
            pool=pool,
            travel_min=pl.travel_min,
            protected=getattr(st, "requested_place_ids", set()),
            backups_pool=pool,
        )
        for day in st.plan:
            day.setdefault("dropped", [])
        label = f"ngày {idx + 1}"
        itinerary_text = "\n".join(
            [
                f"Mình đã kiểm tra lại lịch trình cho {label} theo dự báo mới nhất.",
                wp.day_block(label, report, forecast),
                compose.render_plan(st.plan, [idx], by_id_of(db, st.plan), st.lang),
            ]
        )

    if itinerary_text is not None:
        result = reply(itinerary_text, steps)
        result["itinerary"] = itinerary_data(st, message, by_id_of(db, st.plan))
        result["weather"] = {
            **wx.weather_metadata(forecast, target, report["analysis"]),
            "max_risk": report["risk"],
        }
        result["_skip_llm"] = True
        return result

    result = wx.build_weather_reply(forecast, target, today, db)
    result["steps"] = steps + result.get("steps", [])
    return result


def handle_detail(st, db, place, steps):
    if not place:
        st.pending = st.pending_for = "ask_detail"
        return reply(nlg.say("ask_which_place", st.lang), steps)
    st.pending = st.pending_for = None
    vi = st.lang == "vi"
    lines = [place.name]
    if place.description:
        lines.append(place.description)
    if getattr(place, "open_time", None) and getattr(place, "close_time", None):
        lines.append(f"{'Giờ mở cửa' if vi else 'Hours'}: {place.open_time}–{place.close_time}")
    elif place.opening_hours:
        lines.append(f"{'Giờ mở cửa' if vi else 'Hours'}: {place.opening_hours}")
    if place.price_level:
        lines.append(f"{'Mức giá' if vi else 'Price level'}: {place.price_level}/5")
    estimate = format_estimate(place)
    lines.append(
        f"{'Giá tham khảo' if vi else 'Estimated price'}: "
        f"{estimate['estimated_price_text']}"
        if estimate["price_source_status"] == "estimate"
        else f"{'Giá đã xác minh' if vi else 'Verified price'}: "
             f"{estimate['estimated_price_text']}"
    )
    ticket_info = getattr(place, "ticket_info", None)
    ticket_source_url = getattr(place, "ticket_source_url", None)
    if ticket_info:
        lines.append(f"{'Thông tin vé' if vi else 'Ticket information'}: {ticket_info}")
        if ticket_source_url:
            lines.append(f"{'Nguồn' if vi else 'Source'}: {ticket_source_url}")
    prices = getattr(place, "prices", None) or []
    if prices:
        lines.append("Giá đã xác minh:" if vi else "Verified prices:")
        for price in prices:
            price_range = (
                f"{price.price_min_vnd:,} VND"
                if price.price_min_vnd == price.price_max_vnd
                else f"{price.price_min_vnd:,}–{price.price_max_vnd:,} VND"
            )
            source_note = (
                f"nguồn: {price.source_url}; xác minh ngày {price.verified_at}"
                if vi else
                f"source: {price.source_url}; verified {price.verified_at}"
            )
            lines.append(
                f"- {price.item_name}: {price_range} / {price.unit} ({source_note})"
            )
    else:
        lines.append(
            "Chưa có giá cụ thể kèm nguồn xác minh trong dữ liệu."
            if vi else "No specific source-verified price is available in the data."
        )
    if place.address:
        lines.append(f"{'Địa chỉ' if vi else 'Address'}: {place.address}")
    lines.append("Thông tin có thể thay đổi, bạn nên kiểm tra lại trước khi đi." if vi
                 else "Details may change; please double-check before you go.")
    lines.append(compose.closing(None, st.lang, "search"))
    steps.append(f"Đang truy cập thông tin chi tiết của {compose.short(place.name)}")
    return reply("\n".join(lines), steps, compose.sug_place(compose.short(place.name), st.lang),
                 compose.place_link(place, st.lang))


# ---------- hàm chính ----------
def respond(st, msg, intent, conf, db, choice=None, lat=None, lng=None, on_step=None):
    """Điểm vào chính. Trả về {text, steps, suggestions, links}."""
    if lat is not None and lng is not None:
        st.pos = (lat, lng)
    missing = []
    res = _respond(st, msg, intent, conf, db, choice, missing)
    if CHILD_SUITABILITY_RE.search(strip_accents(msg)):
        note = (
            "Dữ liệu địa điểm hiện không có đánh giá phù hợp cho trẻ em; "
            "mình không thể xác nhận mức độ an toàn hay thân thiện với trẻ."
            if st.lang == "vi" else
            "The place data has no child-suitability assessment, so I can't verify "
            "whether a place is safe or child-friendly."
        )
        res["text"] = f"{res['text']}\n\n{note}"
        res["_skip_llm"] = True
    if missing and res:
        names = ", ".join(f"“{m}”" for m in missing)
        note = (f"Mình chưa tìm thấy {names} trong dữ liệu địa điểm hiện có nên chưa thể đưa vào hoặc cung cấp "
                f"thông tin về nơi này (mình không muốn đoán bừa).\n\n" if st.lang == "vi" else
                f"I couldn't find {names} in my place data, so I can't include it or share details (I don't want to guess).\n\n")
        res["text"] = note + res["text"]
    res["status"] = "needs_clarification" if st.pending_for else "completed"
    if on_step is not None:
        for step in res.get("steps", []):
            on_step(step)
    return res


def _respond(st, msg, intent, conf, db, choice, missing_box):
    lang = st.lang = nlg.detect_lang(msg, st.lang)
    capture_travel_date(st, msg, intent)
    slots, _ = extract_slots(msg)
    apply_choice(slots, choice)
    if st.pending_for == "transport" and re.search(
        r"\b(?:từ|tu|from)\s+.+?\s+(?:đến|den|to)\s+.+",
        msg,
        re.IGNORECASE,
    ):
        intent = "transport"
    if st.pending_for == "itinerary" and any(
        key in slots for key in ("places", "dish", "wants", "days", "interests", "companion", "budget_vnd")
    ):
        intent = "itinerary"
    if "days" in slots and intent in CATEGORY_OF and any(
        key in slots for key in ("dish", "wants", "places", "interests", "include_meals")
    ):
        intent = "itinerary"
    if is_current_location_request(msg) and slots.get("places"):
        slots["places"] = [
            place for place in slots["places"]
            if not NEARBY_SLOT_RE.fullmatch(strip_accents(place).strip())
        ]
        if not slots["places"]:
            slots.pop("places")
    if intent == "itinerary" and st.plan and not slots:
        st.slots.clear()
        st.starting_new_itinerary = True
    raw_places = slots.get("places", [])
    if raw_places:                                   # chỉ giữ tên khớp được với dữ liệu; còn lại báo thẳng là không tìm thấy
        zone_fragments = {
            sp for sp in raw_places
            if slots.get("zone")
            and _zone_fragment(sp, slots["zone"])
            and _area_location_context(msg, sp)
        }
        known = [
            sp for sp in raw_places
            if sp not in zone_fragments
            and (area_of(sp) or find_place(db, [sp], sp))
        ]
        missing_box[:] = list(dict.fromkeys(
            phrase_around(msg, sp)
            for sp in raw_places
            if sp not in known and sp not in zone_fragments
        ))
        if known:
            slots["places"] = known
        else:
            slots.pop("places")
    cue, words = strip_accents(msg), len(msg.split())
    if FLEX_RE.search(cue):
        slots["flexible"] = True
    if WALK_RE.search(cue):
        slots["limit_walk"] = True
    steps = [f"Đang phân tích câu hỏi → bạn muốn {FRIENDLY.get(intent, 'được hỗ trợ')} (độ tin cậy {conf:.0%})"]
    info = describe_slots(slots)
    if info:
        steps.append("Đã nhận diện yêu cầu: " + info)
    if missing_box:
        steps.append("Không tìm thấy trong dữ liệu địa điểm: " + ", ".join(missing_box))

    if THANKS_RE.search(cue) and not slots and words <= 8:
        st.pending = st.pending_for = None
        return reply(compose.closing(st.slots.get("companion"), lang, "bye"), steps)

    explicit_intents = {
        "accommodation", "ask_detail", "attraction", "cafe", "food",
        "itinerary", "transport", "weather",
    }
    if st.pending_for == "clarify_reply" and intent in explicit_intents:
        st.pending = st.pending_for = None
    elif st.pending_for and (
        intent == "clarify_reply"
        or (words <= 6 and slots)
        or st.pending_for == "itinerary" and any(
            key in slots for key in ("places", "dish", "wants", "days", "interests", "companion", "budget_vnd")
        )
    ):
        intent = st.pending_for                      # tin nhắn ngắn / lựa chọn bấm = trả lời câu hỏi vừa đặt
    elif intent == "clarify_reply":
        intent = "itinerary" if "days" in slots else ("attraction" if slots.get("interests") else "unclear")
    if intent == "modify_itinerary" and not st.plan:
        intent = "itinerary"
    contextual_nearby = bool(CONTEXTUAL_NEARBY_RE.search(strip_accents(msg)))
    if (
        contextual_nearby or RELATED_SEARCH_RE.search(strip_accents(msg))
        or NEAR_BEACH_RE.search(strip_accents(msg))
    ):
        intent = st.last_search_intent or (
            intent if intent in CATEGORY_OF else "attraction"
        )
    capture_travel_date(st, msg, intent)

    if intent in CATEGORY_OF or intent == "itinerary":
        if area_of(msg) == "hoi_an" or slots.get("zone") == "hoi_an":
            st.pending = st.pending_for = None
            result = reply(
                "Trợ lý hiện chỉ tra cứu và lập lịch bằng POI ở Đà Nẵng; "
                "dữ liệu Hội An/Quảng Nam nằm ngoài phạm vi hỗ trợ.",
                steps,
            )
            result["_skip_llm"] = True
            return result

    is_modify = bool(st.plan) and not (intent == "itinerary" and "days" in slots) and bool(
        intent == "modify_itinerary" or wants_remove(msg) or wants_add(msg)
        or wants_replace(msg) or slots.get("budget_vnd") is not None
        or "early" in slots or "start_time" in slots)
    if not is_modify:
        merge_slots(st, slots)
        if intent == "itinerary" and (slots.get("places") or slots.get("dish") or slots.get("wants")):
            # Explicitly replace list-like wishes; do not accumulate stale constraints.
            st.slots["wish_places"] = list(slots.get("places", []))
            st.slots["dish"] = list(slots.get("dish", []))
            st.slots["wants"] = list(slots.get("wants", []))
            if "meal" in slots:
                st.slots["wish_meal"] = slots["meal"]

    place = None
    if slots.get("places") or intent in {"ask_detail", "modify_itinerary"}:
        place = find_place(db, slots.get("places", []), msg)
        if place:
            steps.append(f"Đã nhận ra địa điểm trong dữ liệu: {compose.short(place.name)}")
    if contextual_nearby and place is None:
        place = (
            place_repo.get(db, st.last_place_id)
            if st.last_place_id is not None
            else None
        ) or _previous_assistant_place(db, st)
        if place is not None:
            st.last_place_id = place.id
            steps.append(
                f"Đang dùng địa điểm gần nhất trong hội thoại: {compose.short(place.name)}"
            )
        else:
            clarification = (
                "Bạn muốn tìm gần địa điểm nào? Hãy nhắc tên một nơi trong dữ liệu để mình lọc chính xác."
                if lang == "vi"
                else "Which place should I search near? Name a place from the database so I can filter accurately."
            )
            return reply(clarification, steps)

    if conf < 0.40 and not slots and not st.plan and not st.pending_for:
        st.pending = st.pending_for = "clarify_reply"
        return reply(nlg.say("ask_unclear", lang), steps, compose.sug_menu(lang))

    # chỉ nhắc tên một địa điểm / khu vực: hỏi lại xem người dùng cần gì
    only_place = (bool(slots.get("places")) and not (set(slots) - {"places"}) and words <= 4
                  and not st.pending_for and intent not in {"ask_detail", "transport", "modify_itinerary", "itinerary"})
    if only_place and not is_modify:
        label = compose.short(place.name) if place else slots["places"][0].title()
        steps.append("Bạn chỉ nhắc tên địa điểm → mình sẽ hỏi bạn muốn biết điều gì")
        text = (f"Bạn muốn mình giúp gì về {label}? Mình có thể cho bạn biết giờ mở cửa và giá vé, "
                f"xếp vào lịch trình hoặc gợi ý chỗ ăn gần đó." if lang == "vi" else
                f"What would you like to know about {label}? I can share hours and tickets, add it to an itinerary, "
                f"or suggest food nearby.")
        return reply(text, steps, compose.sug_place(label, lang), compose.place_link(place, lang) if place else None)

    if is_modify:
        return handle_modify(st, db, msg, slots, place, steps)
    if intent == "greeting":
        return reply(nlg.say("greet", lang), steps, compose.sug_menu(lang))
    if intent == "out_of_scope":
        return reply(nlg.say("offscope", lang), steps, compose.sug_menu(lang))
    if intent == "itinerary":
        return handle_itinerary(st, db, place, steps, msg)
    if intent in CATEGORY_OF:
        return handle_search(st, db, intent, msg, slots, place, steps)
    if intent == "transport":
        return handle_transport(st, db, msg, slots, place, steps)
    if intent == "ask_detail":
        return handle_detail(st, db, place, steps)
    if intent == "weather":
        return handle_weather(st, db, msg, steps)
    return reply(nlg.say("ask_unclear", lang), steps, compose.sug_menu(lang))
