"""Pull collection + post metadata into the local DB.

Media never gets downloaded; captions are truncated. Ingest is idempotent:
re-syncing dedupes by media pk and only backfills fields that are null.
"""

import sqlite3
import time
from dataclasses import dataclass
from typing import Any

from . import ig
from .textutils import extract_hashtags, post_url, truncate_caption


@dataclass
class SyncSummary:
    name: str
    pages: int
    new: int
    known: int
    stopped_early: bool
    pruned: int
    error: str | None = None


def upsert_collection(conn: sqlite3.Connection, collection: Any, now: int) -> None:
    conn.execute(
        """
        INSERT INTO collections (id, name, media_count)
        VALUES (?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          name = excluded.name,
          media_count = excluded.media_count
        """,
        (str(collection.id), collection.name, collection.media_count),
    )


def upsert_post(
    conn: sqlite3.Connection,
    media: Any,
    collection_id: str,
    saved_order: int,
    now: int,
) -> None:
    """Ingest one media and its collection membership (both idempotent)."""
    caption = truncate_caption(getattr(media, "caption_text", None))
    hashtags = " ".join(extract_hashtags(caption)) or None
    user = getattr(media, "user", None)
    taken_at = getattr(media, "taken_at", None)
    conn.execute(
        """
        INSERT INTO posts (pk, shortcode, url, username, full_name, caption,
                           hashtags, media_type, product_type, posted_at,
                           first_seen_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(pk) DO UPDATE SET
          username     = COALESCE(posts.username, excluded.username),
          full_name    = COALESCE(posts.full_name, excluded.full_name),
          caption      = COALESCE(posts.caption, excluded.caption),
          hashtags     = COALESCE(posts.hashtags, excluded.hashtags),
          media_type   = COALESCE(posts.media_type, excluded.media_type),
          product_type = COALESCE(posts.product_type, excluded.product_type),
          posted_at    = COALESCE(posts.posted_at, excluded.posted_at),
          updated_at   = excluded.updated_at
        """,
        (
            str(media.pk),
            media.code,
            post_url(media.code),
            getattr(user, "username", None),
            getattr(user, "full_name", None),
            caption,
            hashtags,
            getattr(media, "media_type", None),
            getattr(media, "product_type", None) or None,
            int(taken_at.timestamp()) if taken_at else None,
            now,
            now,
        ),
    )
    conn.execute(
        """
        INSERT INTO collection_posts (collection_id, post_pk, saved_order, seen_in_last_full_sync)
        VALUES (?, ?, ?, 1)
        ON CONFLICT(collection_id, post_pk) DO UPDATE SET
          saved_order = excluded.saved_order,
          seen_in_last_full_sync = 1
        """,
        (collection_id, str(media.pk), saved_order),
    )


def _membership_exists(conn: sqlite3.Connection, collection_id: str, pk: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM collection_posts WHERE collection_id = ? AND post_pk = ?",
            (collection_id, pk),
        ).fetchone()
        is not None
    )


def sync_collection(
    conn: sqlite3.Connection,
    cl: Any,
    collection: Any,
    full: bool = False,
    limit: int | None = None,
) -> SyncSummary:
    now = int(time.time())
    collection_id = str(collection.id)
    upsert_collection(conn, collection, now)
    if full:
        conn.execute(
            "UPDATE collection_posts SET seen_in_last_full_sync = 0 WHERE collection_id = ?",
            (collection_id,),
        )
    conn.commit()

    pages = new = known = order = 0
    stopped_early = False
    try:
        for page in ig.iter_collection_pages(cl, collection_id):
            pages += 1
            page_new = 0
            for media in page:
                is_new = not _membership_exists(conn, collection_id, str(media.pk))
                upsert_post(conn, media, collection_id, order, now)
                order += 1
                if is_new:
                    page_new += 1
                    new += 1
                else:
                    known += 1
            conn.commit()  # keep progress if a later page dies
            if limit is not None and order >= limit:
                stopped_early = True
                break
            if not full and page_new == 0:
                # whole page already known — incremental sync is caught up
                stopped_early = True
                break
        exhausted = not stopped_early
    except (ig.SessionExpired, ig.Throttled, ig.ChallengeNeeded):
        conn.commit()
        raise
    except Exception as e:
        conn.commit()
        return SyncSummary(collection.name, pages, new, known, stopped_early, 0, error=str(e))

    pruned = 0
    if full and exhausted and limit is None:
        cur = conn.execute(
            "DELETE FROM collection_posts WHERE collection_id = ? AND seen_in_last_full_sync = 0",
            (collection_id,),
        )
        pruned = cur.rowcount
        conn.execute(
            "DELETE FROM posts WHERE pk NOT IN (SELECT post_pk FROM collection_posts)"
        )
        conn.execute(
            "UPDATE collections SET last_full_sync_at = ? WHERE id = ?", (now, collection_id)
        )
    conn.execute(
        "UPDATE collections SET last_synced_at = ? WHERE id = ?", (now, collection_id)
    )
    conn.commit()
    return SyncSummary(collection.name, pages, new, known, stopped_early, pruned)
