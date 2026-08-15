import sqlite3
from dataclasses import dataclass


class CollectionLookupError(Exception):
    pass


@dataclass
class SearchResult:
    pk: str
    url: str
    username: str | None
    posted_at: int | None
    snippet: str
    collections: str | None


def build_match_expr(terms: list[str]) -> str:
    """Turn raw user terms into a safe FTS5 MATCH expression.

    Each whitespace-separated token is double-quoted (so FTS operators like
    NEAR, -, OR arrive inert); a trailing * survives outside the quotes as a
    prefix match. A term that itself contains spaces (one shell-quoted arg)
    becomes a phrase query. Tokens are ANDed.
    """
    parts: list[str] = []
    for term in terms:
        term = term.strip()
        if not term:
            continue
        prefix = ""
        if term.endswith("*") and len(term) > 1:
            term = term.rstrip("*")
            prefix = "*"
        if not any(ch.isalnum() for ch in term):
            # a term with no word characters tokenizes to an empty phrase,
            # which FTS5 rejects
            continue
        # a quoted multi-word string is a phrase in FTS5; single words work the same way
        escaped = term.replace('"', '""')
        parts.append(f'"{escaped}"{prefix}')
    return " ".join(parts)


def resolve_collection(conn: sqlite3.Connection, name: str) -> sqlite3.Row:
    """Find one collection by name: exact (nocase) first, then substring."""
    rows = conn.execute(
        "SELECT id, name FROM collections WHERE name = ? COLLATE NOCASE", (name,)
    ).fetchall()
    if not rows:
        rows = conn.execute(
            "SELECT id, name FROM collections WHERE name LIKE '%' || ? || '%' COLLATE NOCASE",
            (name,),
        ).fetchall()
    if len(rows) == 1:
        return rows[0]
    all_names = [r["name"] for r in conn.execute("SELECT name FROM collections ORDER BY name")]
    if not rows:
        raise CollectionLookupError(
            f"No collection matches {name!r}. Available: {', '.join(all_names) or '(none synced yet)'}"
        )
    raise CollectionLookupError(
        f"{name!r} is ambiguous: {', '.join(r['name'] for r in rows)}"
    )


def run_search(
    conn: sqlite3.Connection,
    terms: list[str],
    collection_id: str | None = None,
    limit: int = 20,
    hl_open: str = "**",
    hl_close: str = "**",
) -> list[SearchResult]:
    match = build_match_expr(terms)
    if not match:
        return []
    rows = conn.execute(
        """
        SELECT p.pk, p.url, p.username, p.posted_at,
               snippet(posts_fts, 0, :hl_open, :hl_close, ' … ', 14) AS snip,
               (SELECT group_concat(c.name, ', ')
                  FROM collection_posts cp JOIN collections c ON c.id = cp.collection_id
                 WHERE cp.post_pk = p.pk) AS collection_names,
               bm25(posts_fts, 1.0, 2.0, 3.0) AS rank
          FROM posts_fts
          JOIN posts p ON p.rowid = posts_fts.rowid
         WHERE posts_fts MATCH :match
           AND (:collection_id IS NULL OR EXISTS (
                 SELECT 1 FROM collection_posts cp2
                  WHERE cp2.post_pk = p.pk AND cp2.collection_id = :collection_id))
         ORDER BY rank
         LIMIT :limit
        """,
        {
            "match": match,
            "collection_id": collection_id,
            "limit": limit,
            "hl_open": hl_open,
            "hl_close": hl_close,
        },
    ).fetchall()
    return [
        SearchResult(
            pk=r["pk"],
            url=r["url"],
            username=r["username"],
            posted_at=r["posted_at"],
            snippet=r["snip"] or "",
            collections=r["collection_names"],
        )
        for r in rows
    ]
