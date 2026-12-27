from datetime import datetime

import pytest

from app import commerce, db, groups, suggestions
from app.commerce import IST, CommerceError


def test_over_budget_needs_second_confirmation(make_user):
    user = make_user(diet="veg", budget=300)
    commerce.add_to_cart(user, "D0001")  # 343 + 30 delivery
    p = commerce.preview_order(user)
    assert p["over_budget"] and p["requires_high_value_ack"]
    with pytest.raises(CommerceError, match="budget"):
        commerce.place_order(user, p["confirmation_id"])
    assert commerce.place_order(user, p["confirmation_id"], high_value_ack=True)["status"] == "PLACED"


def test_group_order_flow(make_user):
    host = make_user(diet="veg")
    g = groups.create_group(host, "R001")
    groups.add_item(g["code"], "Asha", "D0001", 2)
    groups.add_item(g["code"], "Ravi", "D0002", 1)  # nonveg: host is veg, so it gets skipped
    result = groups.checkout(host, g["code"])
    assert [i["dish_id"] for i in result["cart"]["items"]] == ["D0001"]
    assert result["skipped"][0]["member"] == "Ravi"
    with pytest.raises(CommerceError, match="closed"):
        groups.add_item(g["code"], "Late", "D0001", 1)


def test_group_rejects_other_menu_and_other_host(make_user):
    host = make_user()
    g = groups.create_group(host, "R001")
    with pytest.raises(CommerceError, match="menu"):
        groups.add_item(g["code"], "Asha", "D0030", 1)
    groups.add_item(g["code"], "Asha", "D0001", 1)
    with pytest.raises(CommerceError, match="host"):
        groups.checkout(make_user(), g["code"])


def test_group_closed_restaurant(make_user):
    closed = db.one("SELECT id FROM restaurants WHERE is_open = 0 LIMIT 1")["id"]
    with pytest.raises(CommerceError, match="closed"):
        groups.create_group(make_user(), closed)


@pytest.mark.parametrize("hour,slot", [(8, "breakfast"), (13, "lunch"), (17, "evening snacks"),
                                       (21, "dinner"), (1, "late night")])
def test_meal_slot(hour, slot):
    assert suggestions.meal_slot(hour)[0] == slot


def test_suggestions_are_safe_and_use_weather(make_user, monkeypatch):
    monkeypatch.setattr(suggestions, "weather", lambda lat, lng: {"temp_c": 24, "raining": True})
    user = make_user(diet="jain", allergens=["dairy"], budget=300)
    s = suggestions.suggestions(user, now=datetime(2026, 12, 27, 20, 0, tzinfo=IST))
    assert s["meal_slot"] == "dinner" and "raining" in s["reason"]
    assert s["picks"]
    for p in s["picks"]:
        dish = commerce._dish(db.one("SELECT * FROM dishes WHERE id = ?", (p["dish_id"],)))
        assert dish["veg_type"] == "veg" and dish["jain_friendly"] and "dairy" not in dish["allergens"]
        assert p["price"] <= 300


def test_usual_from_past_orders(make_user):
    user = make_user(diet="veg", budget=5000)
    assert suggestions.usual(user) is None
    for _ in range(2):
        commerce.add_to_cart(user, "D0001")
        commerce.place_order(user, commerce.preview_order(user)["confirmation_id"])
    u = suggestions.usual(user)
    assert u["restaurant_id"] == "R001" and u["orders"] == 2 and u["items"][0]["dish_id"] == "D0001"
