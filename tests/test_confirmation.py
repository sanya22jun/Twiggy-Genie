import time

import pytest

from app import commerce, db
from app.commerce import CommerceError


@pytest.fixture
def user_with_cart(make_user):
    user = make_user(diet="veg", budget=5000)
    commerce.add_to_cart(user, "D0001")
    return user


def test_place_without_confirmation_fails(user_with_cart):
    with pytest.raises(CommerceError, match="invalid confirmation_id"):
        commerce.place_order(user_with_cart, "CNF-made-up")


def test_happy_path(user_with_cart):
    p = commerce.preview_order(user_with_cart)
    order = commerce.place_order(user_with_cart, p["confirmation_id"])
    assert order["status"] == "PLACED"
    assert commerce.view_cart(user_with_cart)["items"] == []


def test_confirmation_single_use(user_with_cart):
    p = commerce.preview_order(user_with_cart)
    commerce.place_order(user_with_cart, p["confirmation_id"])
    commerce.add_to_cart(user_with_cart, "D0001")
    with pytest.raises(CommerceError, match="already used"):
        commerce.place_order(user_with_cart, p["confirmation_id"])


def test_other_users_confirmation_rejected(user_with_cart, make_user):
    p = commerce.preview_order(user_with_cart)
    other = make_user(diet="veg")
    commerce.add_to_cart(other, "D0001")
    with pytest.raises(CommerceError, match="invalid confirmation_id"):
        commerce.place_order(other, p["confirmation_id"])


def test_expired_confirmation(user_with_cart):
    p = commerce.preview_order(user_with_cart)
    db.execute("UPDATE confirmations SET expires_at = ? WHERE id = ?", (time.time() - 1, p["confirmation_id"]))
    with pytest.raises(CommerceError, match="expired"):
        commerce.place_order(user_with_cart, p["confirmation_id"])


def test_cart_changed_after_preview(user_with_cart):
    p = commerce.preview_order(user_with_cart)
    commerce.add_to_cart(user_with_cart, "D0001")
    with pytest.raises(CommerceError, match="cart changed"):
        commerce.place_order(user_with_cart, p["confirmation_id"])


def test_high_value_needs_ack(user_with_cart):
    commerce.add_to_cart(user_with_cart, "D0001", quantity=10, set_quantity=True)
    p = commerce.preview_order(user_with_cart)
    assert p["requires_high_value_ack"]
    with pytest.raises(CommerceError, match="above"):
        commerce.place_order(user_with_cart, p["confirmation_id"])
    assert commerce.place_order(user_with_cart, p["confirmation_id"], high_value_ack=True)["status"] == "PLACED"


def test_lifecycle_and_cancel(user_with_cart):
    p = commerce.preview_order(user_with_cart)
    oid = commerce.place_order(user_with_cart, p["confirmation_id"])["order_id"]
    db.execute("UPDATE orders SET updated_at = 0 WHERE id = ?", (oid,))
    commerce.advance_orders(step_seconds=1)
    assert commerce.track_order(user_with_cart, oid)["status"] == "ACCEPTED"
    assert commerce.cancel_order(user_with_cart, oid)["status"] == "CANCELLED"


def test_cannot_cancel_after_preparing(user_with_cart):
    p = commerce.preview_order(user_with_cart)
    oid = commerce.place_order(user_with_cart, p["confirmation_id"])["order_id"]
    db.execute("UPDATE orders SET status = 'PREPARING' WHERE id = ?", (oid,))
    with pytest.raises(CommerceError, match="no longer"):
        commerce.cancel_order(user_with_cart, oid)


def test_orders_isolated_between_users(user_with_cart, make_user):
    p = commerce.preview_order(user_with_cart)
    oid = commerce.place_order(user_with_cart, p["confirmation_id"])["order_id"]
    with pytest.raises(CommerceError, match="not found"):
        commerce.track_order(make_user(), oid)
