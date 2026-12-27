import hashlib
import hmac
import json
import secrets

from fastapi import Header, HTTPException

from . import db
from .guardrails import normalize_allergens

CITY_CENTRES = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}
DIETS = {"veg", "jain", "eggetarian", "nonveg"}


def canonical_city(city):
    c = (city or "").strip().lower()
    if c == "bangalore":
        c = "bengaluru"
    if c not in CITY_CENTRES:
        raise HTTPException(400, f"unsupported city: {city}")
    return c.capitalize()


def _hash_pw(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + ":" + digest.hex()


def _check_pw(password, stored):
    salt_hex, _ = stored.split(":")
    return hmac.compare_digest(_hash_pw(password, bytes.fromhex(salt_hex)), stored)


def _profile_values(p):
    diet = (p.get("diet") or "veg").lower()
    if diet in ("non-veg", "non_veg"):
        diet = "nonveg"
    if diet not in DIETS:
        raise HTTPException(400, f"diet must be one of {sorted(DIETS)}")
    city = canonical_city(p.get("city") or "Bengaluru")
    lat, lng = CITY_CENTRES[city.lower()]
    budget = int(p.get("budget") or 500)
    if budget <= 0:
        raise HTTPException(400, "budget must be positive")
    return {
        "name": p.get("name") or "",
        "city": city,
        "address": p.get("address") or f"{city} city centre",
        "lat": p.get("lat") or lat,
        "lng": p.get("lng") or lng,
        "diet": diet,
        "allergens": json.dumps(normalize_allergens(p.get("allergens"))),
        "budget": budget,
    }


def create_user(profile, email=None, password=None):
    v = _profile_values(profile)
    cur = db.execute(
        "INSERT INTO users (email, pw_hash, name, city, address, lat, lng, diet, allergens, budget) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (email, _hash_pw(password) if password else None, v["name"], v["city"], v["address"],
         v["lat"], v["lng"], v["diet"], v["allergens"], v["budget"]),
    )
    return cur.lastrowid


def update_profile(user_id, profile):
    v = _profile_values(profile)
    db.execute(
        "UPDATE users SET name=?, city=?, address=?, lat=?, lng=?, diet=?, allergens=?, budget=? WHERE id=?",
        (v["name"], v["city"], v["address"], v["lat"], v["lng"], v["diet"], v["allergens"],
         v["budget"], user_id),
    )


def issue_token(user_id):
    token = secrets.token_hex(24)
    db.execute("INSERT INTO tokens (token, user_id) VALUES (?, ?)", (token, user_id))
    return token


def revoke_token(token):
    db.execute("DELETE FROM tokens WHERE token = ?", (token,))


def signup(email, password, profile):
    email = (email or "").strip().lower()
    if "@" not in email or len(password or "") < 6:
        raise HTTPException(400, "valid email and a password of 6+ characters required")
    if db.one("SELECT id FROM users WHERE email = ?", (email,)):
        raise HTTPException(409, "email already registered")
    return issue_token(create_user(profile, email, password))


def login(email, password):
    row = db.one("SELECT id, pw_hash FROM users WHERE email = ?", ((email or "").strip().lower(),))
    if not row or not row["pw_hash"] or not _check_pw(password or "", row["pw_hash"]):
        raise HTTPException(401, "invalid email or password")
    return issue_token(row["id"])


def get_user(user_id):
    u = db.one("SELECT * FROM users WHERE id = ?", (user_id,))
    if u:
        u.pop("pw_hash", None)
        u["allergens"] = json.loads(u["allergens"])
    return u


def user_from_token(token):
    row = db.one("SELECT user_id FROM tokens WHERE token = ?", (token or "",))
    return get_user(row["user_id"]) if row else None


def bearer_token(authorization):
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return None


def current_user(authorization: str = Header(default=None)):
    user = user_from_token(bearer_token(authorization))
    if not user:
        raise HTTPException(401, "missing or invalid bearer token")
    return user
