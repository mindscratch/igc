# ig-collections (`igc`)

Search your own Instagram saved-post collections from the terminal — the search
Instagram never built. Syncs post *metadata only* (captions, hashtags, account,
URL) into a local SQLite database with full-text search; media stays on Instagram.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -e .
```

(Or `pip install -e ".[dev]"` for tests. Requires Python ≥3.11 with FTS5-enabled
sqlite — python.org and Homebrew builds both qualify.)

## Log in

Instagram blocks anonymous access, so `igc` reuses your browser session:

1. Log in to instagram.com in your browser.
2. DevTools → **Application** → **Cookies** → `https://www.instagram.com` → copy the `sessionid` value.
3. Run `igc login` and paste it at the hidden prompt (or set `IG_SESSIONID`).

The session is saved to `~/.local/share/igc/session.json` (chmod 600). If it
expires (`igc` will tell you), repeat these steps.

## Use

```sh
igc collections --refresh      # list your collections
igc sync                       # pull everything (incremental; fast when caught up)
igc sync Recipes --limit 30    # one collection, capped (good first smoke test)
igc sync --full                # exhaustive re-sync; prunes unsaved/moved posts
igc search "sheet pan"         # phrase search
igc search leg day             # AND search (both words, any order)
igc search meal* -c recipes    # prefix match, restricted to one collection
igc search pasta --json        # machine-readable output
```

Search matches captions, hashtags, and the posting account's username, ranked
by relevance (hashtag and username hits weigh more than caption prose).
Results include the post URL — click through to view.

## Caveats

- **Unofficial API.** Sync uses [instagrapi], which reverse-engineers Instagram's
  private API. It will break sometimes; that's the deal. Search keeps working
  offline off the local DB regardless.
- **Your real account.** Collections are only visible to their owner, so this
  runs as you. Volume is tiny and requests are rate-limited (1–2 s delays,
  aborts on throttle warnings), but don't cron it aggressively — sync on demand.
- **Caption-only search.** A reel whose content lives entirely in the video is
  invisible to keyword search. Semantic search / OCR is a possible v2.

Data lives in `~/.local/share/igc/` (override with `IGC_DATA_DIR`).

[instagrapi]: https://github.com/subzeroid/instagrapi
