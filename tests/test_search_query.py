import sqlite3

import pytest

from igc import db
from igc.search import (
    CollectionLookupError,
    build_match_expr,
    resolve_collection,
    run_search,
)


# --- build_match_expr -------------------------------------------------------

def test_single_word():
    assert build_match_expr(["legs"]) == '"legs"'


def test_multiple_args_are_anded():
    assert build_match_expr(["leg", "day"]) == '"leg" "day"'


def test_shell_quoted_phrase():
    assert build_match_expr(["leg day"]) == '"leg day"'


def test_prefix_star():
    assert build_match_expr(["meal*"]) == '"meal"*'


def test_fts_operators_come_out_inert():
    # NEAR/-/OR must arrive quoted, not as operators
    assert build_match_expr(["NEAR"]) == '"NEAR"'
    assert build_match_expr(["-foo"]) == '"-foo"'
    assert build_match_expr(["a OR b"]) == '"a OR b"'


def test_embedded_quotes_escaped():
    assert build_match_expr(['say "hi"']) == '"say ""hi"""'


def test_punctuation_only_terms_dropped():
    assert build_match_expr(["---", "!!"]) == ""
    assert build_match_expr(["*"]) == ""


# --- FTS integration against an in-memory DB --------------------------------

@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.init_schema(c)
    seed(c)
    return c


def seed(c):
    c.execute("INSERT INTO collections (id, name) VALUES ('10', 'Workouts'), ('20', 'Recipes')")
    posts = [
        ("1", "aaa1", "chef_anna", "Sheet pan salmon for busy nights", "mealprep dinner"),
        ("2", "bbb2", "liftcoach", "Quad destroyer leg day routine", "legday gym"),
        ("3", "ccc3", "chef_anna", "Ten minute pasta", None),
    ]
    for pk, code, user, caption, tags in posts:
        c.execute(
            "INSERT INTO posts (pk, shortcode, url, username, caption, hashtags, first_seen_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 0)",
            (pk, code, f"https://www.instagram.com/p/{code}/", user, caption, tags),
        )
    c.executemany(
        "INSERT INTO collection_posts (collection_id, post_pk, saved_order) VALUES (?, ?, ?)",
        [("20", "1", 0), ("10", "2", 0), ("20", "3", 1), ("10", "3", 1)],
    )
    c.commit()


def test_search_finds_caption_word(conn):
    results = run_search(conn, ["salmon"])
    assert len(results) == 1
    assert results[0].url.endswith("/aaa1/")
    assert "**salmon**" in results[0].snippet


def test_search_finds_hashtag(conn):
    results = run_search(conn, ["legday"])
    assert [r.pk for r in results] == ["2"]


def test_search_finds_username(conn):
    results = run_search(conn, ["chef_anna"])
    assert {r.pk for r in results} == {"1", "3"}


def test_phrase_vs_and(conn):
    # "pan salmon" as phrase matches; reversed phrase doesn't
    assert len(run_search(conn, ["pan salmon"])) == 1
    assert len(run_search(conn, ["salmon pan"])) == 0
    # but ANDed words match regardless of order
    assert len(run_search(conn, ["salmon", "pan"])) == 1


def test_collection_filter(conn):
    assert {r.pk for r in run_search(conn, ["chef_anna"], collection_id="20")} == {"1", "3"}
    assert run_search(conn, ["salmon"], collection_id="10") == []


def test_collections_listed_on_result(conn):
    (r,) = run_search(conn, ["pasta"])
    assert set(r.collections.split(", ")) == {"Workouts", "Recipes"}


def test_fts_stays_in_sync_on_update_and_delete(conn):
    conn.execute("UPDATE posts SET caption = 'now with shrimp' WHERE pk = '3'")
    conn.commit()
    assert [r.pk for r in run_search(conn, ["shrimp"])] == ["3"]
    assert run_search(conn, ["pasta"]) == []
    conn.execute("DELETE FROM posts WHERE pk = '3'")
    conn.commit()
    assert run_search(conn, ["shrimp"]) == []


def test_no_alnum_query_returns_empty(conn):
    assert run_search(conn, ["--"]) == []


# --- resolve_collection ------------------------------------------------------

def test_resolve_exact_nocase(conn):
    assert resolve_collection(conn, "workouts")["id"] == "10"


def test_resolve_substring(conn):
    assert resolve_collection(conn, "recip")["id"] == "20"


def test_resolve_missing_lists_available(conn):
    with pytest.raises(CollectionLookupError, match="Workouts"):
        resolve_collection(conn, "nope")


def test_resolve_exact_beats_substring(conn):
    conn.execute("INSERT INTO collections (id, name) VALUES ('30', 'Recipes To Try')")
    conn.commit()
    assert resolve_collection(conn, "recipes")["id"] == "20"


def test_resolve_ambiguous(conn):
    conn.execute("INSERT INTO collections (id, name) VALUES ('30', 'Recipes To Try')")
    conn.commit()
    with pytest.raises(CollectionLookupError, match="ambiguous"):
        resolve_collection(conn, "recip")
