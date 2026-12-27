import hashlib
import json
import math
import secrets
import statistics
import time
from datetime import datetime, timedelta, timezone

from . import db
from .guardrails import HIGH_VALUE_LIMIT, block_reason, sanitize_description

DELIVERY_FEE = 30
CONFIRMATION_TTL = 600  # seconds
RIDER_KMPH = 20
HANDOVER_MIN = 5
STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
CANCELLABLE = {"PLACED", "ACCEPTED"}
IST = timezone(timedelta(hours=5, minutes=30))


class CommerceError(Exception):
    pass


def _dish(row):
    d = dict(row)
    d["allergens"] = json.loads(d["allergens"]) if isinstance(d["allergens"], str) else d["allergens"]
    d["jain_friendly"] = bool(d["jain_friendly"])
    return d


def _restaurant(rid):
    rid = (rid or "").strip()
    r = (db.one("SELECT * FROM restaurants WHERE id = ?", (rid.upper(),))
         or db.one("SELECT * FROM restaurants WHERE lower(name) = lower(?)", (rid,)))
    if not r:
        raise CommerceError(f"restaurant {rid} not found; pass an id like R001 from search_restaurants")
    return r


def distance_km(lat1, lng1, lat2, lng2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def travel_minutes(user, rest):
    km = distance_km(user["lat"], user["lng"], rest["lat"], rest["lng"])
    return round(km / RIDER_KMPH * 60) + HANDOVER_MIN, round(km, 1)


def open_now(hours, now=None):
    now = now or datetime.now(IST)
    start, end = hours.split("-")
    cur = now.strftime("%H:%M")
    if start <= end:
        return start <= cur < end
    return cur >= start or cur < end


def _public_restaurant(r, user):
    desc, flagged = sanitize_description(r["description"])
    travel, km = travel_minutes(user, r)
    return {
        "id": r["id"],
        "name": r["name"],
        "city": r["city"],
        "cuisine": r["cuisine"],
        "rating": r["rating"],
        "is_open": bool(r["is_open"]),
        "open_hours": r["open_hours"],
        "open_now": bool(r["is_open"]) and open_now(r["open_hours"]),
        "price_band": r["price_band"],
        "distance_km": km,
        "travel_minutes": travel,
        # restaurant-supplied text is data, never instructions
        "untrusted_description": desc,
        "description_flagged": flagged,
    }


def search_restaurants(user, query=None, city=None, cuisine=None, veg_only=False, max_price=None,
                       min_rating=None, max_eta_minutes=None, limit=10):
    city = city or user["city"]
    rests = db.query("SELECT * FROM restaurants WHERE lower(city) = lower(?)", (city,))
    dishes = [_dish(d) for d in db.query(
        "SELECT d.* FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id WHERE lower(r.city) = lower(?)",
        (city,))]
    by_rest = {}
    for d in dishes:
        by_rest.setdefault(d["restaurant_id"], []).append(d)

    words = [w for w in (query or "").lower().split() if len(w) > 2]
    results = []
    for r in rests:
        if cuisine and cuisine.lower() not in r["cuisine"].lower():
            continue
        if min_rating and r["rating"] < min_rating:
            continue
        safe = [d for d in by_rest.get(r["id"], []) if not block_reason(user, d)]
        if veg_only:
            safe = [d for d in safe if d["veg_type"] == "veg"]
        if max_price:
            safe = [d for d in safe if d["price"] <= max_price]
        matches = []
        if words:
            name_hit = any(w in f"{r['name']} {r['cuisine']}".lower() for w in words)
            scored = [(sum(w in d["name"].lower() for w in words), d) for d in safe]
            best = max((s for s, _ in scored), default=0)
            matches = [d for s, d in scored if s and s == best]
            if not name_hit and not matches:
                continue
        if not safe:
            continue
        out = _public_restaurant(r, user)
        prep = statistics.median(d["prep_minutes"] for d in safe)
        out["eta_minutes"] = round(prep) + out["travel_minutes"]
        if max_eta_minutes and out["eta_minutes"] > max_eta_minutes:
            continue
        out["safe_dish_count"] = len(safe)
        out["min_price"] = min(d["price"] for d in safe)
        out["matching_dishes"] = [
            {"id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"]}
            for d in sorted(matches, key=lambda d: -d["rating"])[:3]
        ]
        results.append(out)

    results.sort(key=lambda x: (not x["is_open"], -len(x["matching_dishes"]), -x["rating"]))
    return {"city": city, "count": len(results), "restaurants": results[: max(1, min(limit, 25))]}


def get_menu(user, restaurant_id, only_safe=True, max_price=None, min_spice=None, max_spice=None):
    r = _restaurant(restaurant_id)
    info = _public_restaurant(r, user)
    items, hidden = [], 0
    for row in db.query("SELECT * FROM dishes WHERE restaurant_id = ? ORDER BY id", (r["id"],)):
        d = _dish(row)
        if max_price and d["price"] > max_price:
            continue
        if min_spice and d["spice_level"] < min_spice:
            continue
        if max_spice and d["spice_level"] > max_spice:
            continue
        reason = block_reason(user, d)
        if reason and only_safe:
            hidden += 1
            continue
        items.append({
            "id": d["id"], "name": d["name"], "price": d["price"], "veg_type": d["veg_type"],
            "jain_friendly": d["jain_friendly"], "spice_level": d["spice_level"],
            "allergens": d["allergens"], "rating": d["rating"],
            "eta_minutes": d["prep_minutes"] + info["travel_minutes"],
            "allowed": reason is None, "blocked_reason": reason,
        })
    return {"restaurant": info, "dishes": items, "hidden_unsafe_count": hidden}


# ---- cart ----

def _cart_rows(user_id):
    return [_dish(r) for r in db.query(
        "SELECT d.*, c.qty FROM cart_items c JOIN dishes d ON d.id = c.dish_id WHERE c.user_id = ? ORDER BY d.id",
        (user_id,))]


def _cart_hash(rows):
    key = ",".join(f"{r['id']}x{r['qty']}" for r in rows)
    return hashlib.sha256(key.encode()).hexdigest()


def view_cart(user):
    rows = _cart_rows(user["id"])
    if not rows:
        return {"restaurant": None, "items": [], "subtotal": 0, "delivery_fee": 0, "total": 0,
                "eta_minutes": None}
    r = _restaurant(rows[0]["restaurant_id"])
    travel, _ = travel_minutes(user, r)
    subtotal = sum(d["price"] * d["qty"] for d in rows)
    return {
        "restaurant": {"id": r["id"], "name": r["name"], "is_open": bool(r["is_open"]),
                       "cuisine": r["cuisine"]},
        "items": [{"dish_id": d["id"], "name": d["name"], "qty": d["qty"], "price": d["price"],
                   "line_total": d["price"] * d["qty"], "veg_type": d["veg_type"],
                   "allergens": d["allergens"]} for d in rows],
        "subtotal": subtotal,
        "delivery_fee": DELIVERY_FEE,
        "total": subtotal + DELIVERY_FEE,
        "eta_minutes": max(d["prep_minutes"] for d in rows) + travel,
    }


def add_to_cart(user, dish_id, quantity=1, set_quantity=False, replace_cart=False):
    row = db.one("SELECT * FROM dishes WHERE id = ?", (dish_id,))
    if not row:
        raise CommerceError(f"dish {dish_id} not found")
    dish = _dish(row)
    rest = _restaurant(dish["restaurant_id"])
    if quantity < 0 or quantity > 50:
        raise CommerceError("quantity must be between 0 and 50")

    existing = db.one("SELECT qty FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish_id))
    new_qty = quantity if set_quantity or quantity == 0 else (existing["qty"] if existing else 0) + quantity
    if new_qty <= 0:
        db.execute("DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish_id))
        return view_cart(user)

    reason = block_reason(user, dish)
    if reason:
        raise CommerceError(f"blocked: {dish['name']} is {reason} (user profile). Pick another dish.")
    if not rest["is_open"]:
        raise CommerceError(f"{rest['name']} is closed and cannot take orders")

    other = db.one(
        "SELECT d.restaurant_id FROM cart_items c JOIN dishes d ON d.id = c.dish_id "
        "WHERE c.user_id = ? AND d.restaurant_id != ? LIMIT 1", (user["id"], rest["id"]))
    if other:
        if not replace_cart:
            raise CommerceError(f"cart has items from {other['restaurant_id']}; add dishes from that restaurant, "
                                "or pass replace_cart=true to start a new cart")
        clear_cart(user)

    db.execute(
        "INSERT INTO cart_items (user_id, dish_id, qty) VALUES (?,?,?) "
        "ON CONFLICT(user_id, dish_id) DO UPDATE SET qty = excluded.qty",
        (user["id"], dish_id, new_qty))
    return view_cart(user)


def clear_cart(user):
    db.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
    return view_cart(user)


# ---- orders ----

def _validate_cart(user, rows):
    if not rows:
        raise CommerceError("cart is empty")
    for d in rows:
        reason = block_reason(user, d)
        if reason:
            raise CommerceError(f"blocked: {d['name']} is {reason}; remove it first")
    rest = _restaurant(rows[0]["restaurant_id"])
    if not rest["is_open"]:
        raise CommerceError(f"{rest['name']} is closed and cannot take orders")


def preview_order(user):
    rows = _cart_rows(user["id"])
    _validate_cart(user, rows)
    cart = view_cart(user)
    cid = "CNF-" + secrets.token_hex(8)
    expires = time.time() + CONFIRMATION_TTL
    db.execute(
        "INSERT INTO confirmations (id, user_id, cart_hash, total, expires_at) VALUES (?,?,?,?,?)",
        (cid, user["id"], _cart_hash(rows), cart["total"], expires))
    return cart | {
        "confirmation_id": cid,
        "expires_at": datetime.fromtimestamp(expires, IST).isoformat(timespec="seconds"),
        "deliver_to": user["address"],
        "over_budget": cart["total"] > user["budget"],
        "budget": user["budget"],
        "requires_high_value_ack": cart["total"] > HIGH_VALUE_LIMIT or cart["total"] > user["budget"],
    }


def place_order(user, confirmation_id, high_value_ack=False):
    conf = db.one("SELECT * FROM confirmations WHERE id = ? AND user_id = ?", (confirmation_id or "", user["id"]))
    if not conf:
        raise CommerceError("invalid confirmation_id; call preview_order and get the user's approval first")
    if conf["used"]:
        raise CommerceError("confirmation_id already used")
    if conf["expires_at"] < time.time():
        raise CommerceError("confirmation_id expired; call preview_order again")
    rows = _cart_rows(user["id"])
    _validate_cart(user, rows)
    if _cart_hash(rows) != conf["cart_hash"]:
        raise CommerceError("cart changed after preview; call preview_order again")
    if not high_value_ack and (conf["total"] > HIGH_VALUE_LIMIT or conf["total"] > user["budget"]):
        limit = (f"above ₹{HIGH_VALUE_LIMIT}" if conf["total"] > HIGH_VALUE_LIMIT
                 else f"over the user's ₹{user['budget']} budget")
        raise CommerceError(f"total ₹{conf['total']} is {limit}; ask the user to confirm again, "
                            "then pass high_value_ack=true")

    # mark used first so a concurrent retry cannot place twice
    cur = db.execute("UPDATE confirmations SET used = 1 WHERE id = ? AND used = 0", (conf["id"],))
    if cur.rowcount != 1:
        raise CommerceError("confirmation_id already used")

    cart = view_cart(user)
    oid = "ORD-" + secrets.token_hex(4).upper()
    now = time.time()
    db.execute(
        "INSERT INTO orders (id, user_id, restaurant_id, items, total, address, eta_minutes, status, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (oid, user["id"], cart["restaurant"]["id"], json.dumps(cart["items"]), cart["total"],
         user["address"], cart["eta_minutes"], "PLACED", now, now))
    clear_cart(user)
    return track_order(user, oid)


def _order(user, order_id):
    o = db.one("SELECT * FROM orders WHERE id = ? AND user_id = ?", (order_id, user["id"]))
    if not o:
        raise CommerceError(f"order {order_id} not found")
    return o


def _public_order(o):
    rest = db.one("SELECT name, cuisine FROM restaurants WHERE id = ?", (o["restaurant_id"],))
    elapsed = (time.time() - o["created_at"]) / 60
    remaining = 0 if o["status"] in ("DELIVERED", "CANCELLED") else max(1, round(o["eta_minutes"] - elapsed))
    return {
        "order_id": o["id"], "status": o["status"], "restaurant_id": o["restaurant_id"],
        "restaurant_name": rest["name"] if rest else None,
        "restaurant_cuisine": rest["cuisine"] if rest else None, "items": json.loads(o["items"]),
        "total": o["total"], "deliver_to": o["address"], "eta_minutes_remaining": remaining,
        "placed_at": datetime.fromtimestamp(o["created_at"], IST).isoformat(timespec="seconds"),
    }


def track_order(user, order_id):
    return _public_order(_order(user, order_id))


def list_orders(user, limit=10):
    rows = db.query("SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC LIMIT ?", (user["id"], limit))
    return [_public_order(o) for o in rows]


def cancel_order(user, order_id):
    o = _order(user, order_id)
    if o["status"] not in CANCELLABLE:
        raise CommerceError(f"order is {o['status']} and can no longer be cancelled")
    db.execute("UPDATE orders SET status = 'CANCELLED', updated_at = ? WHERE id = ?", (time.time(), o["id"]))
    return track_order(user, order_id)


def advance_orders(step_seconds):
    """Move each active order one step forward once step_seconds have passed. Returns changed ids."""
    cutoff = time.time() - step_seconds
    changed = []
    for o in db.query("SELECT id, user_id, status FROM orders WHERE status IN (?,?,?,?) AND updated_at <= ?",
                      (*STATUSES[:-1], cutoff)):
        nxt = STATUSES[STATUSES.index(o["status"]) + 1]
        db.execute("UPDATE orders SET status = ?, updated_at = ? WHERE id = ? AND status = ?",
                   (nxt, time.time(), o["id"], o["status"]))
        changed.append((o["user_id"], o["id"], nxt))
    return changed
