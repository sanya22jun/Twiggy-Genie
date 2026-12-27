import json
import os
import sqlite3
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "twiggy_genie_v1"
DB_PATH = os.getenv("DB_PATH", str(ROOT / "twiggy.db"))

_lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE,
    pw_hash TEXT,
    name TEXT,
    city TEXT NOT NULL,
    address TEXT,
    lat REAL,
    lng REAL,
    diet TEXT NOT NULL CHECK (diet IN ('veg','jain','eggetarian','nonveg')),
    allergens TEXT NOT NULL DEFAULT '[]',
    budget INTEGER NOT NULL DEFAULT 500,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS restaurants (
    id TEXT PRIMARY KEY,
    name TEXT, city TEXT, cuisine TEXT, description TEXT,
    lat REAL, lng REAL, rating REAL, open_hours TEXT,
    is_open INTEGER, price_band INTEGER
);
CREATE TABLE IF NOT EXISTS dishes (
    id TEXT PRIMARY KEY,
    restaurant_id TEXT REFERENCES restaurants(id),
    name TEXT, veg_type TEXT, jain_friendly INTEGER, spice_level INTEGER,
    allergens TEXT, price INTEGER, prep_minutes INTEGER, rating REAL
);
CREATE INDEX IF NOT EXISTS idx_dishes_rest ON dishes(restaurant_id);
CREATE TABLE IF NOT EXISTS cart_items (
    user_id INTEGER NOT NULL REFERENCES users(id),
    dish_id TEXT NOT NULL REFERENCES dishes(id),
    qty INTEGER NOT NULL,
    PRIMARY KEY (user_id, dish_id)
);
CREATE TABLE IF NOT EXISTS confirmations (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    cart_hash TEXT NOT NULL,
    total INTEGER NOT NULL,
    expires_at REAL NOT NULL,
    used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
    items TEXT NOT NULL,
    total INTEGER NOT NULL,
    address TEXT,
    eta_minutes INTEGER,
    status TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE TABLE IF NOT EXISTS group_orders (
    code TEXT PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES users(id),
    restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
    status TEXT NOT NULL DEFAULT 'OPEN',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS group_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL REFERENCES group_orders(code),
    member TEXT NOT NULL,
    dish_id TEXT NOT NULL REFERENCES dishes(id),
    qty INTEGER NOT NULL
);
"""


def conn():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA foreign_keys = ON")
        _conn.execute("PRAGMA journal_mode = WAL")
    return _conn


def query(sql, params=()):
    with _lock:
        return [dict(r) for r in conn().execute(sql, params).fetchall()]


def one(sql, params=()):
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql, params=()):
    with _lock:
        return conn().execute(sql, params)


def init_db():
    with _lock:
        conn().executescript(SCHEMA)
        if one("SELECT COUNT(*) AS n FROM restaurants")["n"] == 0:
            _seed()


def _seed():
    restaurants = json.loads((DATA_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATA_DIR / "dishes.json").read_text(encoding="utf-8"))
    c = conn()
    c.execute("BEGIN")
    c.executemany(
        "INSERT INTO restaurants VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(r["id"], r["name"], r["city"], r["cuisine"], r["description"], r["lat"], r["lng"],
          r["rating"], r["open_hours"], int(r["is_open"]), r["price_band"]) for r in restaurants],
    )
    c.executemany(
        "INSERT INTO dishes VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(d["id"], d["restaurant_id"], d["name"], d["veg_type"], int(d["jain_friendly"]),
          d["spice_level"], json.dumps(d["allergens"]), d["price"], d["prep_minutes"], d["rating"])
         for d in dishes],
    )
    c.execute("COMMIT")
