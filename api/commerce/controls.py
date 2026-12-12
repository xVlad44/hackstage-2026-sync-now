"""Artist controls (docs/artist-controls-api.md): a mode per song and industry, the artist's price per song, and
validated or blocked brands.

Starting modes come from the catalogue (`approval_categories`, `refused_categories`); changes made through the API
are overrides in data/sales.db, so they survive a restart and a rewrite of catalogue.json. A song's effective
modes are the starting modes with the overrides on top. The artist's price is an override too; without one the
example grid prices the song."""
from __future__ import annotations

import unicodedata

from . import labels, store

AUTO, APPROVAL, REFUSED = "auto", "approval", "refused"
MODES: dict[str, str] = {AUTO: "Automat", APPROVAL: "Doar cu acord", REFUSED: "Niciodată"}

APPROVED, BLOCKED, NONE = "approved", "blocked", "none"
BRAND_STATUSES = (APPROVED, BLOCKED, NONE)
SCOPE_ALL = "all"


class ControlError(ValueError):
    """A bad industry, mode, status or brand. The message is plain Romanian, for the console."""


# ---------- names ----------

def brand_key(name: str) -> str:
    """Casefold, strip accents, collapse whitespace: "  Cafea   EXEMPLU " and "cafea exemplu" are one brand."""
    decomposed = unicodedata.normalize("NFKD", name or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


def clean_name(name: str) -> str:
    return " ".join((name or "").split())[:80]


# ---------- modes ----------

def starting_modes(refused_categories: list[str] | None, approval_categories: list[str] | None = None) -> dict:
    """From the catalogue's lists: refused -> refused, approval -> approval, the rest auto. Refused wins when a
    category is in both; a missing list is empty."""
    refused = set(refused_categories or [])
    approval = set(approval_categories or [])
    return {c: REFUSED if c in refused else APPROVAL if c in approval else AUTO for c in labels.CATEGORIES}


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
    with store._connect(write=True) as conn:
        conn.execute("DELETE FROM rule_overrides")
        conn.execute("DELETE FROM price_overrides")
        conn.execute("DELETE FROM brands")


# ---------- brands ----------

def list_brands() -> list[dict]:
    with store._connect() as conn:
        rows = conn.execute("SELECT brand, status, scope, updated_at FROM brands ORDER BY brand_key, scope")
        return [{"brand": r["brand"], "status": r["status"], "scope": r["scope"], "updated_at": r["updated_at"]}
                for r in rows]


def _checked_brand(brand: str, status: str) -> tuple[str, str]:
    name = clean_name(brand)
    key = brand_key(name)
    if not key:
        raise ControlError("Scrie numele brandului.")
    if status not in BRAND_STATUSES:
        raise ControlError(f"Stare necunoscută pentru brand: {status}. Stări: approved, blocked, none.")
    return name, key


def write_brand(conn, brand: str, status: str, scope: str = SCOPE_ALL) -> None:
    """set_brand inside a write transaction the caller already holds (store.decide_sale)."""
    name, key = _checked_brand(brand, status)
    if status == NONE:
        conn.execute("DELETE FROM brands WHERE brand_key = ? AND scope = ?", (key, scope))
        return
    conn.execute(
        "INSERT INTO brands (brand_key, scope, brand, status, updated_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (brand_key, scope) DO UPDATE SET brand = excluded.brand, status = excluded.status, "
        "updated_at = excluded.updated_at",
        (key, scope, name, status, store._now()),
    )


def set_brand(brand: str, status: str, scope: str = SCOPE_ALL) -> None:
    """approved / blocked upserts the entry for (brand, scope); none removes it."""
    _checked_brand(brand, status)  # a bad name or status raises before anything is opened for writing
    with store._connect(write=True) as conn:
        write_brand(conn, brand, status, scope)


def brand_status(brand: str, song_id: str) -> str | None:
    """"blocked" when the brand is blocked for this song or for all, else "approved" when it is approved for this
    song or for all, else None. Blocked always wins."""
    key = brand_key(brand)
    if not key:
        return None
    with store._connect() as conn:
        found = {r["status"] for r in conn.execute(
            "SELECT status FROM brands WHERE brand_key = ? AND scope IN (?, ?)", (key, song_id, SCOPE_ALL))}
    if BLOCKED in found:
        return BLOCKED
    if APPROVED in found:
        return APPROVED
    return None
