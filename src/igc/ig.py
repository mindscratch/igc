"""Thin wrapper around instagrapi.

Everything that touches instagrapi's semi-private surface lives here, so a
rename in a future release is a one-file fix. Instagram scraping breaks
sometimes; that's the deal.
"""

import os
import time
from typing import Any, Iterator

from instagrapi import Client
from instagrapi.exceptions import (
    ChallengeRequired,
    LoginRequired,
    PleaseWaitFewMinutes,
)

from . import config


class SessionMissing(Exception):
    pass


class SessionExpired(Exception):
    pass


class Throttled(Exception):
    pass


class ChallengeNeeded(Exception):
    pass


def _new_client() -> Client:
    cl = Client()
    cl.delay_range = [1.0, 2.0]  # be gentle: random sleep between private-API calls
    cl.request_timeout = 10
    return cl


def login_with_sessionid(sessionid: str) -> str:
    """Log in from a browser sessionid cookie, persist session, return username."""
    sessionid = sessionid.strip().strip('"').strip("'")
    cl = _new_client()
    cl.login_by_sessionid(sessionid)
    username = cl.account_info().username
    path = config.session_path()
    cl.dump_settings(path)
    os.chmod(path, 0o600)
    return username


def load_client() -> Client:
    path = config.session_path()
    if not path.exists():
        raise SessionMissing("no saved session — run `igc login` first")
    cl = _new_client()
    cl.load_settings(path)
    return cl


def map_exception(e: Exception) -> Exception:
    """Translate instagrapi exceptions into igc's own, pass others through."""
    if isinstance(e, LoginRequired):
        return SessionExpired("Instagram session expired — run `igc login` again")
    if isinstance(e, PleaseWaitFewMinutes):
        return Throttled("Instagram asked us to slow down — try again in ~30 minutes")
    if isinstance(e, ChallengeRequired):
        return ChallengeNeeded(
            "Instagram raised a security challenge — open the Instagram app or "
            "website, clear the challenge, then run `igc login` again"
        )
    return e


def get_collections(cl: Client) -> list[Any]:
    """All saved collections: objects with .id, .name, .media_count."""
    try:
        return cl.collections()
    except Exception as e:
        raise map_exception(e) from e


def iter_collection_pages(cl: Client, collection_pk: str) -> Iterator[list[Any]]:
    """Yield pages (~21 Media each) of a collection, newest-saved first.

    collection_medias_v1_chunk is semi-private instagrapi API — keep every
    call site going through this generator.
    """
    max_id = ""
    while True:
        for attempt in range(1, config.PAGE_FAILURE_LIMIT + 1):
            try:
                medias, max_id = cl.collection_medias_v1_chunk(collection_pk, max_id=max_id)
                break
            except (LoginRequired, PleaseWaitFewMinutes, ChallengeRequired) as e:
                raise map_exception(e) from e
            except Exception as e:
                if attempt == config.PAGE_FAILURE_LIMIT:
                    raise
                time.sleep(2 * attempt)
        if medias:
            yield medias
        if not max_id or not medias:
            return
