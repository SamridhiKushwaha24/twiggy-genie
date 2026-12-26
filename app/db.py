import sqlite3, os, json
from pathlib import Path
DB_PATH = os.getenv("DB_PATH", "twiggy.db")
def connect():
    c=sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c
def init_db():
    c=connect()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, token TEXT UNIQUE, diet TEXT NOT NULL, allergens TEXT NOT NULL, city TEXT NOT NULL, budget REAL NOT NULL DEFAULT 500, address TEXT, lat REAL, lng REAL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, email TEXT UNIQUE, password_hash TEXT);
    CREATE TABLE IF NOT EXISTS restaurants(id TEXT PRIMARY KEY, name TEXT, city TEXT, cuisine TEXT, description TEXT, lat REAL, lng REAL, rating REAL, open_hours TEXT, is_open INTEGER, price_band INTEGER);
    CREATE TABLE IF NOT EXISTS dishes(id TEXT PRIMARY KEY, restaurant_id TEXT, name TEXT, veg_type TEXT, jain_friendly INTEGER, spice_level INTEGER, allergens TEXT, price REAL, prep_minutes INTEGER, rating REAL, FOREIGN KEY(restaurant_id) REFERENCES restaurants(id));
    CREATE TABLE IF NOT EXISTS carts(id TEXT PRIMARY KEY, user_id TEXT UNIQUE, updated_at TEXT DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(user_id) REFERENCES users(id));
    CREATE TABLE IF NOT EXISTS cart_items(id INTEGER PRIMARY KEY AUTOINCREMENT, cart_id TEXT, dish_id TEXT, quantity INTEGER, UNIQUE(cart_id,dish_id), FOREIGN KEY(cart_id) REFERENCES carts(id), FOREIGN KEY(dish_id) REFERENCES dishes(id));
    CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, user_id TEXT, status TEXT, total REAL, address TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(user_id) REFERENCES users(id));
    CREATE TABLE IF NOT EXISTS order_items(id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT, dish_id TEXT, quantity INTEGER, price REAL);
    CREATE TABLE IF NOT EXISTS confirmations(id TEXT PRIMARY KEY, user_id TEXT, cart_fingerprint TEXT, expires_at REAL, used INTEGER DEFAULT 0, challenged_at REAL);
    CREATE TABLE IF NOT EXISTS agent_sessions(user_id TEXT PRIMARY KEY, state_json TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY(user_id) REFERENCES users(id));
    """)
    cols=[r[1] for r in c.execute("PRAGMA table_info(confirmations)")]
    if "challenged_at" not in cols: c.execute("ALTER TABLE confirmations ADD COLUMN challenged_at REAL")
    c.commit(); c.close()
def seed():
    c=connect()
    if c.execute("SELECT COUNT(*) n FROM restaurants").fetchone()["n"]:
        c.close(); return
    root=Path(__file__).resolve().parent.parent/"data"
    restaurants=json.loads((root/"restaurants.json").read_text())
    dishes=json.loads((root/"dishes.json").read_text())
    for r in restaurants:
        c.execute("INSERT INTO restaurants VALUES(?,?,?,?,?,?,?,?,?,?,?)",(r["id"],r["name"],r["city"],r.get("cuisine",""),r.get("description",""),r.get("lat"),r.get("lng"),r.get("rating"),r.get("open_hours",""),int(bool(r.get("is_open",False))),r.get("price_band",1)))
    for d in dishes:
        allergens=d.get("allergens",[])
        c.execute("INSERT INTO dishes VALUES(?,?,?,?,?,?,?,?,?,?)",(d["id"],d["restaurant_id"],d["name"],d.get("veg_type","veg"),int(bool(d.get("jain_friendly",False))),d.get("spice_level",1),json.dumps(allergens),d.get("price",0),d.get("prep_minutes",20),d.get("rating",0)))
    c.commit(); c.close()
