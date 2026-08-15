import sqlite3
from pathlib import Path

from . import config

SCHEMA_VERSION = "1"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE IF NOT EXISTS collections (
  id                TEXT PRIMARY KEY,
  name              TEXT NOT NULL,
  media_count       INTEGER,
  last_synced_at    INTEGER,
  last_full_sync_at INTEGER
);

CREATE TABLE IF NOT EXISTS posts (
  pk            TEXT PRIMARY KEY,
  shortcode     TEXT NOT NULL UNIQUE,
  url           TEXT NOT NULL,
  username      TEXT,
  full_name     TEXT,
  caption       TEXT,
  hashtags      TEXT,
  media_type    INTEGER,
  product_type  TEXT,
  posted_at     INTEGER,
  first_seen_at INTEGER NOT NULL,
  updated_at    INTEGER
);

CREATE TABLE IF NOT EXISTS collection_posts (
  collection_id          TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
  post_pk                TEXT NOT NULL REFERENCES posts(pk) ON DELETE CASCADE,
  saved_order            INTEGER,
  seen_in_last_full_sync INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (collection_id, post_pk)
);
CREATE INDEX IF NOT EXISTS idx_cp_post ON collection_posts(post_pk);

-- External-content FTS (not contentless) so snippet()/highlight() can return text.
CREATE VIRTUAL TABLE IF NOT EXISTS posts_fts USING fts5(
  caption, hashtags, username,
  content='posts', content_rowid='rowid',
  tokenize="unicode61 remove_diacritics 2"
);

CREATE TRIGGER IF NOT EXISTS posts_ai AFTER INSERT ON posts BEGIN
  INSERT INTO posts_fts(rowid, caption, hashtags, username)
  VALUES (new.rowid, new.caption, new.hashtags, new.username);
END;

CREATE TRIGGER IF NOT EXISTS posts_ad AFTER DELETE ON posts BEGIN
  INSERT INTO posts_fts(posts_fts, rowid, caption, hashtags, username)
  VALUES ('delete', old.rowid, old.caption, old.hashtags, old.username);
END;

CREATE TRIGGER IF NOT EXISTS posts_au AFTER UPDATE OF caption, hashtags, username ON posts BEGIN
  INSERT INTO posts_fts(posts_fts, rowid, caption, hashtags, username)
  VALUES ('delete', old.rowid, old.caption, old.hashtags, old.username);
  INSERT INTO posts_fts(rowid, caption, hashtags, username)
  VALUES (new.rowid, new.caption, new.hashtags, new.username);
END;
"""


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path if path is not None else config.db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    try:
        conn.executescript(SCHEMA_SQL)
    except sqlite3.OperationalError as e:
        if "fts5" in str(e).lower():
            raise SystemExit(
                "This Python's sqlite3 lacks FTS5 support, which igc requires. "
                "Use a python.org or Homebrew Python build."
            ) from e
        raise
    conn.execute(
        "INSERT INTO meta (key, value) VALUES ('schema_version', ?) "
        "ON CONFLICT(key) DO NOTHING",
        (SCHEMA_VERSION,),
    )
    conn.commit()
