import re

FREE_CUES = (
    "bãi biển", "bai bien", "bãi tắm", "cầu ", "duong pho",
    "đường phố", "pho co", "chợ đêm", "cho dem", "cong vien",
    "công viên", "bãi", "du thuyen", "đồng lúa",
)


def estimate_place_price(place):
    verified = [
        price for price in (getattr(place, "prices", None) or ())
        if getattr(price, "currency", None) == "VND"
        and getattr(price, "source_url", None)
        and getattr(price, "verified_at", None) is not None
    ]
    if verified:
        low = min(price.price_min_vnd for price in verified)
        high = max(price.price_max_vnd for price in verified)
        return low, high, "Đã xác minh", True

    category = (getattr(place, "category", "") or "").lower()
    name = (getattr(place, "name", "") or "").lower()
    description = (getattr(place, "description", "") or "").lower()
    text = f"{name} {description}"

    level = getattr(place, "price_level", None) or 2
    level = max(1, min(5, int(level)))

    if category == "restaurant":
        base = {1: (30000, 50000), 2: (50000, 90000), 3: (90000, 150000),
                4: (150000, 250000), 5: (250000, 400000)}[level]
        return *base, "Ước tính / người", False
    if category == "cafe":
        base = {1: (25000, 40000), 2: (35000, 60000), 3: (60000, 90000),
                4: (90000, 120000), 5: (120000, 180000)}[level]
        return *base, "Ước tính / người", False
    if category in {"hotel", "homestay", "accommodation", "resort"}:
        base = {1: (250000, 450000), 2: (450000, 700000), 3: (700000, 1200000),
                4: (1200000, 2200000), 5: (2200000, 5000000)}[level]
        return *base, "Ước tính / đêm", False
    if category == "shopping":
        return 50000, 300000, "Ước tính / người", False

    if category == "tourist_attraction":
        normalized = re.sub(r"\s+", " ", text)
        if any(cue in normalized for cue in FREE_CUES):
            return 0, 0, "Miễn phí / ước tính", False
        if "bà nà" in normalized:
            return 800000, 950000, "Ước tính vé / người", False
        if "hải đăng" in normalized or "ngũ hành sơn" in normalized:
            return 30000, 60000, "Ước tính vé / người", False
        if "bảo tàng" in normalized or "bảo tàng" in name:
            return 30000, 80000, "Ước tính vé / người", False
        return 30000, 100000, "Ước tính vé / người", False

    return 50000, 150000, "Ước tính / người", False


def format_estimate(place):
    low, high, label, verified = estimate_place_price(place)
    low_text = f"{low:,}".replace(",", ".")
    high_text = f"{high:,}".replace(",", ".")
    if low == high:
        amount = f"{low_text} VND"
    else:
        amount = f"{low_text}-{high_text} VND"
    return {
        "estimated_price_vnd_min": low,
        "estimated_price_vnd_max": high,
        "estimated_price_label": label,
        "price_source_status": "verified" if verified else "estimate",
        "estimated_price_text": f"{amount} ({label})",
    }
