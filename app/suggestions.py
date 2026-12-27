import json
import time
from datetime import datetime

import httpx

from . import commerce, db
from .guardrails import block_reason

WEATHER_TTL = 1800
_weather_cache = {}

# (start hour, end hour, slot, cuisines that fit)
SLOTS = [
    (5, 11, "breakfast", ["South Indian", "Healthy"]),
    (11, 16, "lunch", ["North Indian", "Biryani", "South Indian"]),
    (16, 19, "evening snacks", ["Street Food", "Chinese"]),
    (19, 23, "dinner", ["North Indian", "Biryani", "Chinese", "Seafood"]),
    (23, 29, "late night", ["Desserts", "Biryani", "Street Food"]),
]


def meal_slot(hour):
    h = hour if hour >= 5 else hour + 24
    for start, end, slot, cuisines in SLOTS:
        if start <= h < end:
            return slot, cuisines
    return "anytime", ["North Indian"]


def weather(lat, lng):
    key = (round(lat, 1), round(lng, 1))
    hit = _weather_cache.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    try:
        r = httpx.get("https://api.open-meteo.com/v1/forecast", timeout=3, params={
            "latitude": lat, "longitude": lng, "current": "temperature_2m,precipitation,weather_code"})
        cur = r.raise_for_status().json()["current"]
        data = {"temp_c": cur["temperature_2m"], "raining": cur["precipitation"] > 0 or 51 <= cur["weather_code"] <= 82}
    except (httpx.HTTPError, KeyError, ValueError):
        data = None
    _weather_cache[key] = (time.time() + WEATHER_TTL, data)
    return data


def weather_hint(w):
    if not w:
        return None, []
    if w["raining"]:
        return "it's raining, so something hot and comforting", ["Street Food", "Chinese"]
    if w["temp_c"] >= 32:
        return f"it's {w['temp_c']:.0f}°C, so something light or cold", ["Desserts", "Healthy"]
    if w["temp_c"] <= 18:
        return f"it's {w['temp_c']:.0f}°C, so something warm", ["North Indian", "Biryani"]
    return None, []


def usual(user):
    """Most ordered restaurant and the dishes usually ordered there, or None."""
    orders = db.query("SELECT restaurant_id, items FROM orders WHERE user_id = ? AND status != 'CANCELLED'",
                      (user["id"],))
    if not orders:
        return None
    counts = {}
    for o in orders:
        counts[o["restaurant_id"]] = counts.get(o["restaurant_id"], 0) + 1
    rid = max(counts, key=counts.get)
    dishes = {}
    for o in orders:
        if o["restaurant_id"] != rid:
            continue
        for i in json.loads(o["items"]):
            d = dishes.setdefault(i["dish_id"], {"dish_id": i["dish_id"], "name": i["name"], "qty": i["qty"], "times": 0})
            d["times"] += 1
    rest = commerce._restaurant(rid)
    top = sorted(dishes.values(), key=lambda d: -d["times"])[:3]
    return {"restaurant_id": rid, "restaurant": rest["name"], "cuisine": rest["cuisine"], "is_open": bool(rest["is_open"]),
            "orders": counts[rid], "items": [{k: d[k] for k in ("dish_id", "name", "qty")} for d in top]}


def suggestions(user, now=None, limit=4):
    now = now or datetime.now(commerce.IST)
    slot, cuisines = meal_slot(now.hour)
    w = weather(user["lat"], user["lng"])
    why_weather, weather_cuisines = weather_hint(w)
    wanted = weather_cuisines + [c for c in cuisines if c not in weather_cuisines]

    rows = db.query(
        "SELECT d.*, r.name AS restaurant_name, r.cuisine, r.rating AS restaurant_rating FROM dishes d "
        "JOIN restaurants r ON r.id = d.restaurant_id WHERE r.city = ? AND r.is_open = 1", (user["city"],))
    picks, seen = [], set()
    for row in sorted(rows, key=lambda d: (wanted.index(d["cuisine"]) if d["cuisine"] in wanted else 99,
                                           -d["rating"])):
        d = commerce._dish(row)
        if d["cuisine"] not in wanted or d["restaurant_id"] in seen or block_reason(user, d):
            continue
        if d["price"] > user["budget"]:
            continue
        seen.add(d["restaurant_id"])
        picks.append({"dish_id": d["id"], "dish": d["name"], "price": d["price"], "restaurant_id": d["restaurant_id"],
                      "restaurant": row["restaurant_name"], "cuisine": d["cuisine"], "rating": d["rating"]})
        if len(picks) == limit:
            break

    reason = f"It's {slot} time in {user['city']}"
    if why_weather:
        reason += f" and {why_weather}"
    return {"meal_slot": slot, "weather": w, "reason": reason + ".", "cuisines": wanted, "picks": picks}
