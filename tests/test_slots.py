import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.services import slot_service as ss  # noqa: E402


def test_value_parsers():
    assert ss._time("6h30") == {"start_time": "06:30"}
    assert ss._time("7 am") == {"start_time": "07:00"}
    assert ss._time("sáng sớm") == {"early": True}
    assert ss._budget("500k") == {"budget_vnd": 500000}
    assert ss._budget("1 triệu") == {"budget_vnd": 1000000}
    assert ss._budget("rẻ") == {"budget_level": "low"}
    assert ss._num("hai ngày") == 2 and ss._num("3 ngày 2 đêm") == 3


def test_explicit_vnd_budget_is_extracted_from_search_question():
    slots, _ = ss.extract_slots("Tìm quán ăn dưới 100.000 đồng")

    assert slots["budget_vnd"] == 100_000


def test_budget_variants_and_per_person_or_group_scope_are_preserved():
    assert ss.extract_slots("Tìm quán khoảng 100k")[0]["budget_vnd"] == 100_000
    assert ss.extract_slots("ngân sách 100 nghìn")[0]["budget_vnd"] == 100_000

    per_person, _ = ss.extract_slots("ngân sách tầm 100.000 đồng mỗi người")
    group_total, _ = ss.extract_slots("ngân sách 200.000 đồng tổng cộng cho cả nhóm")

    assert per_person["budget_vnd"] == 100_000
    assert per_person["budget_scope"] == "per_person"
    assert group_total["budget_vnd"] == 200_000
    assert group_total["budget_scope"] == "group_total"
    assert ss.extract_slots("Tìm món Việt ở Đà Nẵng")[0]["cuisine"] == "vietnamese"


def test_tagger_if_trained():
    if not ss.model_ready():
        return          # chưa huấn luyện: bỏ qua (chạy train_slots.py trước)
    s, _ = ss.extract_slots("lịch trình 2 ngày thích biển")
    assert s.get("days") == 2 and "beach" in s.get("interests", [])
    s, _ = ss.extract_slots("thêm bữa sáng vào ngày 1")
    assert s.get("meal") == "breakfast" and "days" not in s      # "ngày 1" là thứ tự ngày, không phải số ngày
