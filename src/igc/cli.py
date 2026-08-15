import json
import os
import sys
import time
from datetime import datetime, timezone

import typer
from rich.console import Console
from rich.table import Table

from . import __version__, config, db, ig, search as search_mod, sync as sync_mod

app = typer.Typer(
    help="Search your own Instagram saved-post collections.",
    no_args_is_help=True,
)
console = Console()
err_console = Console(stderr=True)


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"igc {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False, "--version", callback=_version_callback, is_eager=True
    ),
) -> None:
    pass


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def _fail(message: str, code: int = 1) -> None:
    err_console.print(f"[red]error:[/] {message}")
    raise typer.Exit(code)


@app.command()
def login(
    sessionid: str = typer.Option(
        None,
        "--sessionid",
        help="Instagram sessionid cookie; prompts securely if omitted "
        "(also reads IG_SESSIONID env var)",
    ),
) -> None:
    """Log in by pasting your browser's Instagram sessionid cookie.

    Get it from a logged-in browser: DevTools > Application > Cookies >
    https://www.instagram.com > sessionid.
    """
    value = sessionid or os.environ.get("IG_SESSIONID") or typer.prompt(
        "sessionid", hide_input=True
    )
    try:
        username = ig.login_with_sessionid(value)
    except Exception as e:
        _fail(
            f"login failed ({e}). Re-copy the sessionid cookie from a browser "
            "where you're currently logged in to Instagram."
        )
    console.print(
        f"logged in as [bold]@{username}[/] — session saved to {config.session_path()}"
    )


@app.command()
def collections(
    refresh: bool = typer.Option(False, "--refresh", help="fetch the list from Instagram first"),
) -> None:
    """List your collections (from the local DB by default)."""
    conn = db.connect()
    if refresh:
        try:
            cl = ig.load_client()
            now = int(time.time())
            for c in ig.get_collections(cl):
                sync_mod.upsert_collection(conn, c, now)
            conn.commit()
        except (ig.SessionMissing, ig.SessionExpired, ig.ChallengeNeeded, ig.Throttled) as e:
            _fail(str(e), code=2 if isinstance(e, ig.SessionExpired) else 1)
    rows = conn.execute(
        """
        SELECT c.id, c.name, c.media_count, c.last_synced_at,
               (SELECT count(*) FROM collection_posts cp WHERE cp.collection_id = c.id) AS local_count
          FROM collections c ORDER BY c.name COLLATE NOCASE
        """
    ).fetchall()
    if not rows:
        console.print("no collections yet — run [bold]igc collections --refresh[/] or [bold]igc sync[/]")
        return
    table = Table(box=None, header_style="bold")
    table.add_column("collection")
    table.add_column("synced posts", justify="right")
    table.add_column("on instagram", justify="right")
    table.add_column("last synced")
    for r in rows:
        table.add_row(
            r["name"],
            str(r["local_count"]),
            str(r["media_count"] if r["media_count"] is not None else "?"),
            _fmt_ts(r["last_synced_at"]),
        )
    console.print(table)


@app.command()
def sync(
    names: list[str] = typer.Argument(None, help="collection names (default: all)"),
    full: bool = typer.Option(False, "--full", help="page to exhaustion and prune removed posts"),
    limit: int = typer.Option(None, "--limit", help="max posts per collection (smoke tests)"),
) -> None:
    """Pull saved-post metadata from Instagram into the local database."""
    conn = db.connect()
    try:
        cl = ig.load_client()
        remote = ig.get_collections(cl)
    except (ig.SessionMissing, ig.SessionExpired, ig.ChallengeNeeded, ig.Throttled) as e:
        _fail(str(e), code=2 if isinstance(e, ig.SessionExpired) else 1)

    if names:
        wanted = {n.lower() for n in names}
        selected = [c for c in remote if c.name.lower() in wanted]
        missing = wanted - {c.name.lower() for c in selected}
        if missing:
            available = ", ".join(c.name for c in remote)
            _fail(f"no such collection(s): {', '.join(sorted(missing))}. Available: {available}")
    else:
        selected = remote

    any_ok = False
    for c in selected:
        try:
            s = sync_mod.sync_collection(conn, cl, c, full=full, limit=limit)
        except (ig.SessionExpired, ig.Throttled, ig.ChallengeNeeded) as e:
            err_console.print(f"[red]aborted:[/] {e}")
            raise typer.Exit(2 if isinstance(e, ig.SessionExpired) else 1)
        if s.error:
            err_console.print(f"[yellow]{s.name}[/]: failed after {s.pages} pages — {s.error}")
            continue
        any_ok = True
        bits = [f"{s.pages} pages", f"{s.new} new", f"{s.known} known"]
        if s.stopped_early:
            bits.append("stopped early")
        if s.pruned:
            bits.append(f"{s.pruned} pruned")
        console.print(f"[bold]{s.name}[/]: " + ", ".join(bits))

    if not any_ok:
        _fail("every collection failed and nothing was ingested")


@app.command()
def search(
    query: list[str] = typer.Argument(..., help="search terms (quote a phrase: \"leg day\")"),
    collection: str = typer.Option(None, "--collection", "-c", help="restrict to one collection"),
    limit: int = typer.Option(20, "--limit", "-n", help="max results"),
    as_json: bool = typer.Option(False, "--json", help="emit JSON for scripting"),
) -> None:
    """Search synced posts by caption, hashtags, or account username."""
    conn = db.connect()
    collection_id = None
    if collection:
        try:
            collection_id = search_mod.resolve_collection(conn, collection)["id"]
        except search_mod.CollectionLookupError as e:
            _fail(str(e))

    plain = as_json or not sys.stdout.isatty()
    hl_open, hl_close = ("**", "**") if plain else ("[bold yellow]", "[/bold yellow]")
    results = search_mod.run_search(
        conn, query, collection_id=collection_id, limit=limit,
        hl_open=hl_open, hl_close=hl_close,
    )

    if as_json:
        print(json.dumps(
            [
                {
                    "url": r.url,
                    "username": r.username,
                    "posted_at": r.posted_at,
                    "snippet": r.snippet,
                    "collections": r.collections,
                }
                for r in results
            ],
            indent=2,
        ))
        return
    if not results:
        console.print("no matches — try fewer words, or `igc sync` to refresh")
        raise typer.Exit(1)
    table = Table(box=None, header_style="bold", show_lines=True)
    table.add_column("match", overflow="fold", max_width=48)
    table.add_column("account")
    table.add_column("collection(s)")
    table.add_column("posted")
    table.add_column("url", overflow="fold", style="cyan")
    for r in results:
        table.add_row(
            r.snippet,
            f"@{r.username}" if r.username else "—",
            r.collections or "—",
            _fmt_ts(r.posted_at),
            r.url,
        )
    console.print(table)


if __name__ == "__main__":
    app()
