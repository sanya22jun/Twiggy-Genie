import secrets
import time

from . import commerce, db
from .commerce import CommerceError


def create_group(user, restaurant_id):
    rest = commerce._restaurant(restaurant_id)
    if not rest["is_open"]:
        raise CommerceError(f"{rest['name']} is closed")
    code = secrets.token_urlsafe(6)
    db.execute("INSERT INTO group_orders (code, owner_id, restaurant_id, created_at) VALUES (?,?,?,?)",
               (code, user["id"], rest["id"], time.time()))
    return get_group(code)


def _group(code):
    g = db.one("SELECT * FROM group_orders WHERE code = ?", (code,))
    if not g:
        raise CommerceError("group order not found")
    return g


def get_group(code, with_menu=False):
    g = _group(code)
    rest = commerce._restaurant(g["restaurant_id"])
    owner = db.one("SELECT name, email FROM users WHERE id = ?", (g["owner_id"],))
    items = db.query(
        "SELECT gi.id, gi.member, gi.dish_id, gi.qty, d.name, d.price FROM group_items gi "
        "JOIN dishes d ON d.id = gi.dish_id WHERE gi.code = ? ORDER BY gi.id", (code,))
    out = {
        "code": code, "status": g["status"],
        "restaurant": {"id": rest["id"], "name": rest["name"], "cuisine": rest["cuisine"]},
        "host": owner["name"] or (owner["email"] or "your friend").split("@")[0],
        "items": items, "subtotal": sum(i["price"] * i["qty"] for i in items),
    }
    if with_menu:
        out["menu"] = [commerce._dish(d) for d in db.query(
            "SELECT id, name, price, veg_type, jain_friendly, spice_level, allergens, rating, prep_minutes, "
            "restaurant_id FROM dishes WHERE restaurant_id = ? ORDER BY id", (rest["id"],))]
    return out


def add_item(code, member, dish_id, qty=1):
    g = _group(code)
    if g["status"] != "OPEN":
        raise CommerceError("this group order is closed")
    member = (member or "").strip()[:30]
    if not member:
        raise CommerceError("enter your name first")
    if not 1 <= qty <= 10:
        raise CommerceError("quantity must be 1 to 10")
    dish = db.one("SELECT restaurant_id FROM dishes WHERE id = ?", (dish_id,))
    if not dish or dish["restaurant_id"] != g["restaurant_id"]:
        raise CommerceError("dish is not on this restaurant's menu")
    db.execute("INSERT INTO group_items (code, member, dish_id, qty) VALUES (?,?,?,?)", (code, member, dish_id, qty))
    return get_group(code)


def remove_item(code, item_id):
    if _group(code)["status"] != "OPEN":
        raise CommerceError("this group order is closed")
    db.execute("DELETE FROM group_items WHERE id = ? AND code = ?", (item_id, code))
    return get_group(code)


def checkout(user, code):
    """Moves the group's items into the host's cart. The host's own guardrails still apply."""
    g = _group(code)
    if g["owner_id"] != user["id"]:
        raise CommerceError("only the host can check out this group")
    group = get_group(code)
    if not group["items"]:
        raise CommerceError("nobody has added anything yet")
    commerce.clear_cart(user)
    skipped = []
    for item in group["items"]:
        try:
            commerce.add_to_cart(user, item["dish_id"], item["qty"])
        except CommerceError as e:
            skipped.append({"member": item["member"], "dish": item["name"], "reason": str(e)})
    db.execute("UPDATE group_orders SET status = 'CHECKED_OUT' WHERE code = ?", (code,))
    return {"cart": commerce.view_cart(user), "skipped": skipped}
