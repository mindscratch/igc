import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pytest

from igc import db
from igc.sync import upsert_collection, upsert_post


@dataclass
class FakeUser:
    username: str | None = "someone"
    full_name: str | None = "Some One"


@dataclass
class FakeMedia:
    pk: str = "111"
    code: str = "AbCdEf1"
    caption_text: str | None = "Try this #legday"
    user: FakeUser = field(default_factory=FakeUser)
    media_type: int = 2
    product_type: str = "clips"
    taken_at: datetime | None = datetime(2026, 1, 5, tzinfo=timezone.utc)


@dataclass
class FakeCollection:
    id: str = "10"
    name: str = "Workouts"
    media_count: int = 42


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.init_schema(c)
    upsert_collection(c, FakeCollection(), now=1000)
    c.commit()
    return c


def test_ingest_twice_is_one_row(conn):
    m = FakeMedia()
    upsert_post(conn, m, "10", 0, now=1000)
    upsert_post(conn, m, "10", 0, now=2000)
    assert conn.execute("SELECT count(*) FROM posts").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM collection_posts").fetchone()[0] == 1


def test_caption_backfilled_but_never_overwritten(conn):
    upsert_post(conn, FakeMedia(caption_text=None), "10", 0, now=1000)
    assert conn.execute("SELECT caption FROM posts").fetchone()[0] is None

    upsert_post(conn, FakeMedia(caption_text="first caption #tag"), "10", 0, now=2000)
    row = conn.execute("SELECT caption, hashtags FROM posts").fetchone()
    assert row["caption"] == "first caption #tag"
    assert row["hashtags"] == "tag"

    upsert_post(conn, FakeMedia(caption_text="edited caption"), "10", 0, now=3000)
    assert conn.execute("SELECT caption FROM posts").fetchone()[0] == "first caption #tag"


def test_post_in_two_collections(conn):
    upsert_collection(conn, FakeCollection(id="20", name="Recipes"), now=1000)
    m = FakeMedia()
    upsert_post(conn, m, "10", 0, now=1000)
    upsert_post(conn, m, "20", 3, now=1000)
    assert conn.execute("SELECT count(*) FROM posts").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM collection_posts").fetchone()[0] == 2


def test_full_sync_prune(conn):
    kept = FakeMedia(pk="1", code="aaa")
    dropped = FakeMedia(pk="2", code="bbb")
    upsert_post(conn, kept, "10", 0, now=1000)
    upsert_post(conn, dropped, "10", 1, now=1000)

    # simulate a --full pass that only re-sees `kept`
    conn.execute("UPDATE collection_posts SET seen_in_last_full_sync = 0 WHERE collection_id = '10'")
    upsert_post(conn, kept, "10", 0, now=2000)
    conn.execute(
        "DELETE FROM collection_posts WHERE collection_id = '10' AND seen_in_last_full_sync = 0"
    )
    conn.execute("DELETE FROM posts WHERE pk NOT IN (SELECT post_pk FROM collection_posts)")
    conn.commit()

    assert [r[0] for r in conn.execute("SELECT pk FROM posts")] == ["1"]
    # FTS index pruned too (delete trigger fired)
    assert conn.execute(
        "SELECT count(*) FROM posts_fts WHERE posts_fts MATCH '\"legday\"'"
    ).fetchone()[0] == 1


def test_media_without_user_or_date(conn):
    m = FakeMedia(user=None, taken_at=None)
    upsert_post(conn, m, "10", 0, now=1000)
    row = conn.execute("SELECT username, posted_at FROM posts").fetchone()
    assert row["username"] is None
    assert row["posted_at"] is None
