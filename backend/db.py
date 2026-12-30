import sqlite3
from datetime import date

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, folder TEXT NOT NULL, name TEXT NOT NULL,
  width INTEGER, height INTEGER, size INTEGER, mtime REAL, sha1 TEXT, missing INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS people(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE COLLATE NOCASE NOT NULL);
-- Box is 0..1 relative to the photo; NULL box = "in this photo" tag without a location.
-- status: new | named | unknown | ignored
CREATE TABLE IF NOT EXISTS faces(
  id INTEGER PRIMARY KEY AUTOINCREMENT, photo_id INTEGER NOT NULL REFERENCES photos(id),
  x REAL, y REAL, w REAL, h REAL, px REAL, score REAL, norm REAL, clarity REAL, embedding BLOB,
  manual INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'new',
  person_id INTEGER REFERENCES people(id));
CREATE INDEX IF NOT EXISTS faces_photo ON faces(photo_id);
CREATE INDEX IF NOT EXISTS faces_person ON faces(person_id);
CREATE TABLE IF NOT EXISTS rejections(
  face_id INTEGER NOT NULL, person_id INTEGER NOT NULL, PRIMARY KEY(face_id, person_id));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value REAL NOT NULL);
CREATE TABLE IF NOT EXISTS history(
  id INTEGER PRIMARY KEY AUTOINCREMENT, client TEXT NOT NULL, data TEXT NOT NULL);
"""


def connect() -> sqlite3.Connection:
    config.DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DATA / "index.db", check_same_thread=False, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    columns = {r["name"] for r in con.execute("PRAGMA table_info(faces)")}
    if "clarity" not in columns:  # indexes from before the blur slider; scan() fills it in
        con.execute("ALTER TABLE faces ADD COLUMN clarity REAL")
    if "sharp" in columns:
        con.execute("ALTER TABLE faces DROP COLUMN sharp")
    return con


def backup(con: sqlite3.Connection, keep: int = 10) -> None:
    """One snapshot per day: the labels are the part that can't be regenerated."""
    folder = config.DATA / "backups"
    folder.mkdir(exist_ok=True)
    dest = folder / f"index-{date.today()}.db"
    if not dest.exists():
        out = sqlite3.connect(dest)
        con.backup(out)
        out.close()
    for old in sorted(folder.glob("index-*.db"))[:-keep]:
        old.unlink()
