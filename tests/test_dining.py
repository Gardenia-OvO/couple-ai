from decimal import Decimal

import pytest

from app.ai.dining import per_person, preferences
from app.ai.places import Place, search_nearby_places


@pytest.mark.parametrize("query,expected", [
    ("两人预算201元，吃什么", "100.5"), ("人均不超过80元", "80"),
    ("双人合计￥150", "75"), ("总预算 250 元", None), ("两人总预算 250 元", "125"),
    ("每人60以内", "60"), ("预算100", None), ("人均80到120", None),
    ("两个人3公里内", None), ("人均50或人均80", None),
    ("人均0元", None), ("两人周六18点吃饭", None),
])
def test_budget(query, expected):
    assert per_person(query) == (Decimal(expected) if expected else None)


def test_limits_win_over_likes_and_unknown_allergens_still_require_confirmation():
    plan = preferences("喜欢粤菜和火锅", ["不吃海鲜、火锅", "喜欢海鲜"])
    assert plan.likes == {"粤菜"}
    assert plan.rank({"name": "虾馆"}) is None
    assert plan.rank({"name": "火锅"}) is None
    assert plan.rank({"name": "粤菜", "address": "火锅路"}) == -1
    assert preferences("吃什么", ["对某种食材过敏"]).verify
    assert preferences("吃什么", []) is None


def test_unpriced_and_conflicting_candidates_do_not_leak_to_model_or_cards():
    policy = preferences("找餐厅，人均80元", ["喜欢川菜", "花生过敏"])
    place = Place(area="本地", dining=policy)
    def fetch(params):
        return {"status": 0, "results": [
            {"name": "样例甲", "detail_info": {"price": "未知"}},
            {"name": "样例乙", "detail_info": {"price": 80.01}},
            {"name": "样例丙", "detail_info": {"price": 50, "tag": "花生"}},
        ]}
    cards = []
    result = search_nearby_places("餐厅", place=place, region="异地", fetch=fetch, ak="fake", cards=cards)
    assert "样例" not in result and not cards
    assert "异地" in result and "没有可推荐" in result and "核实" in result
    result = search_nearby_places("电影院", place=place, fetch=fetch, ak="fake", cards=cards)
    assert len(cards) == 3 and "地图参考人均" not in result
