"""Artist controls (docs/artist-controls-api.md): a mode per song and industry, the artist's price per song, and
validated or blocked brands.

Starting modes come from the catalogue (`approval_categories`, `refused_categories`); changes made through the API
are overrides in data/sales.db, so they survive a restart and a rewrite of catalogue.json. A song's effective
modes are the starting modes with the overrides on top. The artist's price is an override too; without one the
example grid prices the song."""
from __future__ import annotations

from . import credits, labels, store

AUTO, APPROVAL, REFUSED = "auto", "approval", "refused"
MODES: dict[str, str] = {AUTO: "Automat", APPROVAL: "Doar cu acord", REFUSED: "Niciodată"}


class ControlError(ValueError):
    """A bad industry, mode, status or brand. The message is plain Romanian, for the console."""


# ---------- names ----------

def clean_name(name: str) -> str:
    return " ".join((name or "").split())[:80]


# ---------- modes ----------

def starting_modes(refused_categories: list[str] | None, approval_categories: list[str] | None = None) -> dict:
    """From the catalogue's lists: refused -> refused, approval -> approval, the rest the category's starting mode
    (labels.default_mode: auto, except the categories added on 12 Dec that start under approval or refused). Refused
    wins when a category is in both; a missing list is empty. Stored overrides go on top (catalogue._song_view)."""
    refused = set(refused_categories or [])
    approval = set(approval_categories or [])
    return {c: REFUSED if c in refused else APPROVAL if c in approval else labels.default_mode(c)
            for c in labels.CATEGORIES}


def check_categories(categories: dict) -> dict[str, str]:
    """Validate {industry: mode}. Raises ControlError naming the first bad industry or mode."""
    if not isinstance(categories, dict) or not categories:
        raise ControlError("Trimite cel puțin o categorie cu un mod.")
    for cat, mode in categories.items():
        if cat not in labels.CATEGORIES:
            raise ControlError(f"Categorie necunoscută: {cat}.")
        if mode not in MODES:
            raise ControlError(f"Mod necunoscut pentru {cat}: {mode}. Moduri: auto, approval, refused.")
    return dict(categories)


def overrides() -> dict[str, dict[str, str]]:
    """{song_id: {industry: mode}} as stored."""
    out: dict[str, dict[str, str]] = {}
    with store._connect() as conn:
        for r in conn.execute("SELECT song_id, category, mode FROM rule_overrides"):
            if r["category"] in labels.CATEGORIES and r["mode"] in MODES:
                out.setdefault(r["song_id"], {})[r["category"]] = r["mode"]
    return out


def set_modes(song_ids: list[str], categories: dict[str, str]) -> None:
    """Store the overrides for every song given. Validate with check_categories first."""
    now = store._now()
    with store._connect(write=True) as conn:
        conn.executemany(
            "INSERT INTO rule_overrides (song_id, category, mode, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (song_id, category) DO UPDATE SET mode = excluded.mode, updated_at = excluded.updated_at",
            [(sid, cat, mode, now) for sid in song_ids for cat, mode in categories.items()],
        )


def price_overrides() -> dict[str, int]:
    """{song_id: price_base} for the songs whose artist set a price."""
    with store._connect() as conn:
        return {r["song_id"]: int(r["price_base"]) for r in conn.execute("SELECT song_id, price_base FROM price_overrides")}


def set_price(song_id: str, price_base: int | None) -> None:
    """Store the artist's price (validated by pricing.check_artist_price); None goes back to the grid."""
    with store._connect(write=True) as conn:
        if price_base is None:
            conn.execute("DELETE FROM price_overrides WHERE song_id = ?", (song_id,))
            return
        conn.execute(
            "INSERT INTO price_overrides (song_id, price_base, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT (song_id) DO UPDATE SET price_base = excluded.price_base, updated_at = excluded.updated_at",
            (song_id, int(price_base), store._now()),
        )


def reset_controls() -> None:
    """Clear rule overrides, artist prices and every brand row (the per-artist rows and the legacy ones)."""
    with store._connect(write=True) as conn:
        conn.execute("DELETE FROM rule_overrides")
        conn.execute("DELETE FROM price_overrides")
        conn.execute("DELETE FROM brand_artists")
        conn.execute("DELETE FROM brands")


# ---------- brands ----------
# A brand row is (account, artist, status): the account of GET /api/accounts is approved ("validated") or blocked
# for every song credited to that artist. One row per (account, artist); a write replaces it. Who made it ("label"
# or "artist"), when (created_at, updated_at) and the request it came from (from_sale_id, with "remember the brand"
# on a decision) are kept. Only requests from an account are matched against the rows (store.create_sale).
#
# Rows of the earlier model (table `brands`, a brand name with a song id or "all" as scope) stay where they are,
# untouched: they have no effect any more, are listed with "legacy": true and their old scope, and can still be
# removed with the old body {brand, status: "none", scope}.

APPROVED, BLOCKED, NONE = "approved", "blocked", "none"
BRAND_STATUSES = (APPROVED, BLOCKED, NONE)
SCOPE_ALL = "all"  # legacy rows only


def brand_key(name: str) -> str:
    """Casefold, strip accents, collapse whitespace (credits.name_key)."""
    return credits.name_key(name)


def _row(r) -> dict:
    return {"brand": r["brand"], "account_id": r["account_id"], "status": r["status"], "artist": r["artist"],
            "by": r["by"], "by_label": labels.decided_by_label(r["by"]), "created_at": r["created_at"],
            "updated_at": r["updated_at"], "from_sale_id": r["from_sale_id"], "legacy": False}


def _legacy(r) -> dict:
    return {"brand": r["brand"], "account_id": None, "status": r["status"], "artist": None, "by": None,
            "by_label": None, "created_at": None, "updated_at": r["updated_at"], "from_sale_id": None,
            "legacy": True, "scope": r["scope"]}


def list_brands(artist: str | None = None) -> list[dict]:
    """Every brand row, the per-artist rows first, then the legacy rows. With `artist`, only that artist's rows
    (whole names, credits.py; legacy rows have no artist and are left out)."""
    with store._connect() as conn:
        rows = [_row(r) for r in conn.execute("SELECT * FROM brand_artists ORDER BY brand_key, artist_key")]
        legacy = [_legacy(r) for r in conn.execute("SELECT brand, status, scope, updated_at FROM brands "
                                                   "ORDER BY brand_key, scope")]
    if artist is not None and artist.strip():
        return [r for r in rows if credits.credit_matches(artist, r["artist"])]
    return rows + legacy


def _check(status: str, by: str | None) -> None:
    if status not in BRAND_STATUSES:
        raise ControlError(f"Stare necunoscută pentru brand: {status}. Stări: approved, blocked, none.")
    if by not in labels.DECIDERS:
        raise ControlError(f"Cine decide pentru brand: {', '.join(labels.DECIDERS)}, nu {by}.")


def write_brand_row(conn, account_id: str, brand: str, artist: str, status: str, by: str = "label",
                    from_sale_id: str | None = None) -> None:
    """Upsert (or with "none" remove) the row for (account, artist) inside a write transaction the caller holds
    (store.decide_sale). created_at is kept while the status stays the same and starts again when it changes."""
    _check(status, by)
    name, artist_name = clean_name(brand), " ".join((artist or "").split())
    if not account_id or not brand_key(name):
        raise ControlError("Brandul vine dintr-un cont: trimite account_id.")
    akey = brand_key(artist_name)
    if not akey:
        raise ControlError("Alege artistul pentru care se ține minte brandul.")
    if status == NONE:
        conn.execute("DELETE FROM brand_artists WHERE account_id = ? AND artist_key = ?", (account_id, akey))
        return
    now = store._now()
    conn.execute(
        "INSERT INTO brand_artists (account_id, artist_key, artist, brand, brand_key, status, by, created_at, "
        "updated_at, from_sale_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT (account_id, artist_key) DO UPDATE SET artist = excluded.artist, brand = excluded.brand, "
        "brand_key = excluded.brand_key, "
        "created_at = CASE WHEN brand_artists.status = excluded.status THEN brand_artists.created_at "
        "ELSE excluded.created_at END, "
        "status = excluded.status, by = excluded.by, updated_at = excluded.updated_at, "
        "from_sale_id = excluded.from_sale_id",
        (account_id, akey, artist_name, name, brand_key(name), status, by, now, now, from_sale_id),
    )


def set_brand_row(account_id: str, brand: str, artist: str, status: str, by: str = "label") -> None:
    _check(status, by)  # raises before anything is opened for writing
    with store._connect(write=True) as conn:
        write_brand_row(conn, account_id, brand, artist, status, by)


def remove_legacy(brand: str, scope: str) -> bool:
    """Remove one legacy row (old body {brand, status: "none", scope}). True when a row was removed."""
    key = brand_key(clean_name(brand))
    if not key:
        raise ControlError("Scrie numele brandului.")
    with store._connect(write=True) as conn:
        cur = conn.execute("DELETE FROM brands WHERE brand_key = ? AND scope = ?", (key, scope or SCOPE_ALL))
        return cur.rowcount > 0


def rows_for(account_id: str | None, artists: list[str], conn=None) -> list[dict]:
    """This account's rows for any of these artists (the song's credited names)."""
    if not account_id or not artists:
        return []
    keys = {brand_key(a) for a in artists if brand_key(a)}
    if conn is None:
        with store._connect() as c:
            return rows_for(account_id, artists, c)
    rows = [_row(r) for r in conn.execute("SELECT * FROM brand_artists WHERE account_id = ?", (account_id,))]
    return [r for r in rows if brand_key(r["artist"]) in keys]


def brand_for_song(account_id: str | None, credit: str | None, conn=None) -> dict | None:
    """The row that decides for this account and a song with this credit: a block of any credited artist wins,
    else an approval of any credited artist, else None."""
    rows = rows_for(account_id, credits.credit_names(credit), conn)
    for status in (BLOCKED, APPROVED):
        found = [r for r in rows if r["status"] == status]
        if found:
            return found[0]
    return None


def credited_artists() -> list[str]:
    """Every name credited in the catalogue, as written, each once."""
    from .catalogue import load_catalogue  # catalogue imports this module
    out: list[str] = []
    seen: set[str] = set()
    for song in load_catalogue():
        for name in credits.credit_names(song.get("artist")):
            if brand_key(name) not in seen:
                seen.add(brand_key(name))
                out.append(name)
    return out
