"""Jednoduchá SQLite databáza hráčov (tokeny + Discord webhook)."""
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

DATA_DIR = Path(os.environ.get("SC_DATA_DIR", Path(__file__).resolve().parent / "data"))
WEBHOOK_RE = re.compile(r"^https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT UNIQUE NOT NULL,
  api_token TEXT UNIQUE NOT NULL,
  overlay_token TEXT UNIQUE NOT NULL,
  webhook_url TEXT NOT NULL,
  language TEXT NOT NULL DEFAULT 'sk',
  pilot_name TEXT NOT NULL DEFAULT '',
  mention TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1,
  created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS manifests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  sig TEXT NOT NULL,
  places TEXT NOT NULL,
  message_id TEXT NOT NULL,
  delivered INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL DEFAULT 0,
  completed INTEGER NOT NULL DEFAULT 0,
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_manifests ON manifests(user_id, sig);
"""


def conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DATA_DIR / "users.db")
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    if "data" not in {r[1] for r in c.execute("PRAGMA table_info(manifests)")}:
        c.execute("ALTER TABLE manifests ADD COLUMN data TEXT")      # migracia: ulozeny prepravny list (JSON)
    return c


def check_webhook(url):
    if not WEBHOOK_RE.match(url or ""):
        raise ValueError("Webhook musí mať tvar https://discord.com/api/webhooks/<id>/<token>")


def add_user(name, webhook, language="sk", mention=""):
    check_webhook(webhook)
    if language not in ("sk", "en"):
        raise ValueError("language musí byť sk alebo en")
    api, overlay = secrets.token_urlsafe(32), secrets.token_urlsafe(16)
    with conn() as c:
        c.execute("INSERT INTO users(name,api_token,overlay_token,webhook_url,language,pilot_name,mention,created)"
                  " VALUES(?,?,?,?,?,?,?,?)", (name, api, overlay, webhook, language, name, mention, int(time.time())))
    return get_by_name(name)


def _one(sql, arg):
    with conn() as c:
        r = c.execute(sql, (arg,)).fetchone()
    return dict(r) if r else None


def get_by_name(name):
    return _one("SELECT * FROM users WHERE name=?", name)


def get_by_api(token):
    return _one("SELECT * FROM users WHERE api_token=? AND enabled=1", token)


def get_by_overlay(token):
    return _one("SELECT * FROM users WHERE overlay_token=? AND enabled=1", token)


def list_users():
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM users ORDER BY id")]


def update(name, **fields):
    if "webhook_url" in fields:
        check_webhook(fields["webhook_url"])
    sets = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        cur = c.execute(f"UPDATE users SET {sets} WHERE name=?", (*fields.values(), name))
    return cur.rowcount > 0


def rotate(name, which):
    col = {"api": "api_token", "overlay": "overlay_token"}[which]
    new = secrets.token_urlsafe(32 if which == "api" else 16)
    return update(name, **{col: new}) and get_by_name(name)


def remove(name):
    with conn() as c:
        return c.execute("DELETE FROM users WHERE name=?", (name,)).rowcount > 0


# ------------------------------------------------------------------ manifesty (odoslane spravy)
def manifest_candidates(user_id, sig):
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM manifests WHERE user_id=? AND sig=? ORDER BY updated DESC LIMIT 10", (user_id, sig))]


def manifest_add(user_id, sig, places, message_id, delivered, total, completed, data=None):
    now = int(time.time())
    with conn() as c:
        c.execute("INSERT INTO manifests(user_id,sig,places,message_id,delivered,total,completed,created,updated,data)"
                  " VALUES(?,?,?,?,?,?,?,?,?,?)", (user_id, sig, places, message_id, delivered, total, int(completed), now, now, data))
        # drzime len poslednych 200 na hraca
        c.execute("DELETE FROM manifests WHERE user_id=? AND id NOT IN "
                  "(SELECT id FROM manifests WHERE user_id=? ORDER BY updated DESC LIMIT 200)", (user_id, user_id))


def manifest_update(mid, delivered, completed, data=None):
    with conn() as c:
        c.execute("UPDATE manifests SET delivered=?, completed=?, updated=?, data=COALESCE(?, data) WHERE id=?",
                  (delivered, int(completed), int(time.time()), data, mid))


def manifest_recent(user_id, limit=20):
    with conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM manifests WHERE user_id=? ORDER BY updated DESC LIMIT ?", (user_id, limit))]


def manifest_last(user_id):
    return _one("SELECT * FROM manifests WHERE user_id=? ORDER BY updated DESC LIMIT 1", user_id)


def manifest_delete(mid):
    with conn() as c:
        c.execute("DELETE FROM manifests WHERE id=?", (mid,))
