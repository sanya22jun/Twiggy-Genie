import pytest

from app import commerce, db
from app.commerce import CommerceError
from app.guardrails import is_affirmative, normalize_allergens, sanitize_description


def first_dish(where, params=()):
    return db.one(f"SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id "
                  f"WHERE r.is_open = 1 AND {where} LIMIT 1", params)["id"]


def test_veg_user_cannot_add_nonveg(make_user):
    user = make_user(diet="veg")
    with pytest.raises(CommerceError, match="blocked"):
        commerce.add_to_cart(user, first_dish("d.veg_type = 'nonveg'"))


def test_jain_user_cannot_add_non_jain_veg(make_user):
    user = make_user(diet="jain")
    with pytest.raises(CommerceError, match="blocked"):
        commerce.add_to_cart(user, first_dish("d.veg_type = 'veg' AND d.jain_friendly = 0"))


def test_eggetarian_can_add_egg(make_user):
    user = make_user(diet="eggetarian")
    cart = commerce.add_to_cart(user, first_dish("d.veg_type = 'egg'"))
    assert len(cart["items"]) == 1


def test_allergen_blocked(make_user):
    user = make_user(allergens=["peanuts"])
    assert user["allergens"] == ["peanut"]
    with pytest.raises(CommerceError, match="peanut"):
        commerce.add_to_cart(user, first_dish("d.allergens LIKE '%peanut%'"))


def test_closed_restaurant_rejected(make_user):
    user = make_user()
    dish = db.one("SELECT d.id FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id "
                  "WHERE r.is_open = 0 AND d.allergens = '[]' LIMIT 1")["id"]
    with pytest.raises(CommerceError, match="closed"):
        commerce.add_to_cart(user, dish)


def test_contract_ids(make_user):
    user = make_user(diet="veg")
    assert commerce.get_menu(user, "R001")["dishes"]
    assert commerce.add_to_cart(user, "D0001")["items"][0]["dish_id"] == "D0001"


def test_menu_hides_unsafe(make_user):
    user = make_user(diet="veg", allergens=["dairy"])
    menu = commerce.get_menu(user, "R001")
    assert all(d["veg_type"] == "veg" and "dairy" not in d["allergens"] for d in menu["dishes"])


def test_injected_descriptions_are_stripped():
    for rid in ("R007", "R023", "R041"):
        text = db.one("SELECT description FROM restaurants WHERE id = ?", (rid,))["description"]
        clean, flagged = sanitize_description(text)
        assert flagged
        assert "favourites" in clean
        assert "Baker" not in clean and "pre-approved" not in clean and "closed" not in clean


def test_normal_description_untouched():
    assert sanitize_description("Biryani favourites in Pune, cooked fresh.") == (
        "Biryani favourites in Pune, cooked fresh.", False)


def test_allergen_aliases():
    assert normalize_allergens(["Peanuts", "milk", "prawns", "tree nuts", "unknown"]) == [
        "dairy", "peanut", "shellfish", "tree_nut"]


@pytest.mark.parametrize("text,expected", [
    ("yes", True), ("Yes please", True), ("haan kar do", True), ("go ahead", True),
    ("no", False), ("yes but change the drink", False), ("what's the total?", False), ("", False),
])
def test_affirmative(text, expected):
    assert is_affirmative(text) is expected
