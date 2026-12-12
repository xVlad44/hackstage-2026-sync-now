"""Read-only views for the label console: requests by industry, today's counters for the stage, and the console
seen as one artist. Every amount is an example. Sales are read through store.list_sales; nothing here writes.

Fields added to a sale after 12 Dec 15:00 (statuses "revoked" and "lead"; flow_started_at, issued_at, decided_at,
revoked_at, seconds_to_draft, seed) may be missing on older rows, so every read uses .get."""
from __future__ import annotations

import re
import statistics
from datetime import datetime, time, timezone

from . import controls, credits, labels, pricing, store
from .catalogue import load_catalogue

SALES_LIMIT = 1000
DEMAND_NOTE = "Cereri la masa noastră, nu cererea din piață."

# status -> counter key in these views
BUCKETS = {"draft_issued": "issued", "pending_approval": "waiting", "refused": "refused", "revoked": "revoked",
           "lead": "lead"}
COUNTERS = ("issued", "waiting", "refused", "revoked", "lead")
# Used only when neither the sale nor labels.STATUSES has a label for the status yet.
STATUS_FALLBACK = {"revoked": "Revocat", "lead": "Contact"}


class BadSince(ValueError):
    """`since` is not an ISO date or date-time. The message is Romanian, for the console."""


# ---------- helpers ----------

def _local_now() -> datetime:
    """The laptop's local time, timezone-aware. Tests replace it."""
    return datetime.now().astimezone()


def _iso_utc(d: datetime) -> str:
    return d.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse(value) -> datetime | None:
    """An ISO date-time from a sale (UTC with Z, or with an offset) as an aware datetime; None when unreadable.
    A naive value is taken as UTC, the way the store writes it."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        d = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_since(value: str) -> datetime:
    """`since` from the query: a date (local midnight) or a date-time (no offset means local time)."""
    text = (value or "").strip()
    text = re.sub(r"(T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?) (\d{2}:?\d{2})$", r"\1+\2", text)  # an unescaped "+"
    try:
        if len(text) == 10:
            d = datetime.combine(datetime.fromisoformat(text).date(), time())
        else:
            d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise BadSince(f"Parametrul since nu este o dată ISO: {value}. Forma corectă: 2026-12-12T15:00:00+02:00.") from None
    return d if d.tzinfo else d.replace(tzinfo=_local_now().tzinfo)


def _sales(include_seed: bool) -> list[dict]:
    rows = store.list_sales(limit=SALES_LIMIT)
    return rows if include_seed else [s for s in rows if not s.get("seed")]


def _bucket(sale: dict) -> str | None:
    return BUCKETS.get(sale.get("status") or "")


def _empty_counts() -> dict:
    return {**{k: 0 for k in COUNTERS}, "total": 0}


def _count(counts: dict, sale: dict) -> None:
    b = _bucket(sale)
    if b:
        counts[b] += 1
    counts["total"] += 1


def _amount(sale: dict) -> int:
    value = (sale.get("price") or {}).get("amount")
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _artist_share(sale: dict) -> float:
    for value in ((sale.get("split") or {}).get("artist"), (sale.get("rules_applied") or {}).get("artist_share")):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return 0.0


def _status_label(sale: dict) -> str:
    status = sale.get("status") or ""
    return sale.get("status_label") or labels.STATUSES.get(status) or STATUS_FALLBACK.get(status) or status


def _category_label(sale: dict) -> str:
    return sale.get("category_label") or labels.category_label(sale.get("category") or "")


def seconds_to_draft(sale: dict) -> float | None:
    """Seconds from the start of the flow on the phone to the draft. Only a sale with flow_started_at is measured:
    created_at is the moment of an automatic draft, so measuring from it would always read 0. The sale's own
    seconds_to_draft when it is a number; else issued_at minus flow_started_at; else None (not measured). A
    negative difference is not a measurement."""
    start = _parse(sale.get("flow_started_at"))
    if start is None:
        return None
    value = sale.get("seconds_to_draft")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
        return float(value)
    issued = _parse(sale.get("issued_at"))
    if issued is None:
        return None
    seconds = (issued - start).total_seconds()
    return seconds if seconds >= 0 else None


def approved_by_label(sale: dict) -> bool:
    """A person approved it by hand in a console (the label, or the artist): its time to draft includes a wait."""
    return (sale.get("decision") or {}).get("by") in labels.DECIDERS


def decided_by_person(sale: dict) -> bool:
    return (sale.get("decision") or {}).get("by") in labels.DECIDERS


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def _now_iso() -> str:
    return _iso_utc(datetime.now(timezone.utc))


# ---------- 1. demand by industry ----------

def demand(include_seed: bool = False) -> dict:
    by_cat: dict[str, dict] = {}
    totals = _empty_counts()
    for s in _sales(include_seed):
        cat = s.get("category") or "other"
        row = by_cat.setdefault(cat, {"id": cat, "label": _category_label(s), **_empty_counts()})
        _count(row, s)
        _count(totals, s)
    order = {c: i for i, c in enumerate(labels.CATEGORIES)}
    categories = sorted(by_cat.values(), key=lambda r: (-r["total"], order.get(r["id"], len(order)), r["id"]))
    return {"categories": categories, "totals": totals, "include_seed": include_seed, "note": DEMAND_NOTE,
            "generated_at": _now_iso()}


# ---------- 2. today's counters ----------

def _song_credits() -> dict[str, str]:
    return {s["song_id"]: s.get("artist") or "" for s in load_catalogue()}


def credited_to(sale: dict, artist: str, song_credit: dict[str, str]) -> bool:
    """The request is for a song whose credit names this artist (whole names, credits.py). A song no longer in the
    catalogue falls back to the artist stored on the sale."""
    credit = song_credit.get(sale.get("song_id") or "")
    return credits.credit_matches(artist, credit if credit is not None else sale.get("artist"))


def today(include_seed: bool = False, since: datetime | None = None, artist: str | None = None) -> dict:
    """Counters since local midnight (or `since`). The buckets add up to `requests`: issued + waiting +
    refused_by_rules + refused_by_decision + revoked + leads."""
    now = _local_now()
    start = since if since is not None else datetime.combine(now.date(), time(), tzinfo=now.tzinfo)
    artist = artist.strip() if artist and artist.strip() else None
    song_credit = _song_credits() if artist else {}
    rows = []
    for s in _sales(include_seed):
        created = _parse(s.get("created_at"))
        if created is None or created < start:
            continue
        if artist and not credited_to(s, artist, song_credit):
            continue
        if _bucket(s) is None:  # a status the counters do not know is not a request they can place
            continue
        rows.append(s)

    counts = {k: 0 for k in COUNTERS}
    refused_by_rules = 0
    refused_by_decision = 0
    issued_total = 0
    measured: list[float] = []   # drafts issued by the rules, from the phone's flow start
    by_label: list[float] = []   # drafts the label approved by hand: kept out of the median
    promo: dict[str, dict] = {}
    for s in rows:
        b = _bucket(s)
        if b:
            counts[b] += 1
        if s.get("status") == "refused":
            if decided_by_person(s):
                refused_by_decision += 1
            else:
                refused_by_rules += 1
        if s.get("status") == "draft_issued":
            issued_total += _amount(s)
        took = seconds_to_draft(s)
        if took is not None:
            (by_label if approved_by_label(s) else measured).append(took)
        if s.get("status") == "draft_issued" and (s.get("use") or {}).get("mode") == "promo":
            sid = s.get("song_id") or ""
            entry = promo.setdefault(sid, {"song_id": sid, "title": s.get("song_title") or sid, "count": 0})
            entry["count"] += 1

    return {
        "date": start.astimezone(now.tzinfo).date().isoformat(),
        "since": start.isoformat(),
        "include_seed": include_seed,
        "artist": artist,
        "requests": len(rows),
        "issued": counts["issued"],
        "issued_total": {"amount": issued_total, "currency": pricing.CURRENCY, "example": True},
        "waiting": counts["waiting"],
        "refused_by_rules": refused_by_rules,
        "refused_by_decision": refused_by_decision,
        "revoked": counts["revoked"],
        "leads": counts["lead"],
        "median_seconds_to_draft": _median(measured),
        "measured_drafts": len(measured),
        "approved_by_label": {"median_seconds_to_draft": _median(by_label), "measured_drafts": len(by_label)},
        "launch_offer_drafts": sorted(promo.values(), key=lambda e: (-e["count"], e["song_id"])),
        "last_request_at": max((s.get("created_at") for s in rows if s.get("created_at")), default=None),
        "generated_at": _now_iso(),
    }


# ---------- 3. the console seen as one artist ----------

def artist_key(name: str) -> str:
    """Case, accents and spacing do not matter; the artist string is otherwise taken as written."""
    return controls.brand_key(name)


def _artist_index(include_seed: bool) -> tuple[dict[str, dict], list[dict]]:
    """{artist key: {"artist", "songs": [song views]}} from the catalogue, and the sales to attribute."""
    groups: dict[str, dict] = {}
    for song in load_catalogue():
        key = artist_key(song.get("artist") or "")
        if not key:
            continue
        groups.setdefault(key, {"artist": song["artist"], "songs": []})["songs"].append(song)
    return groups, _sales(include_seed)


def _sale_artist_key(sale: dict, song_artist: dict[str, str]) -> str:
    return song_artist.get(sale.get("song_id") or "") or artist_key(sale.get("artist") or "")


def _totals(sales: list[dict]) -> dict:
    counts = _empty_counts()
    example_total = 0
    share_total = 0.0
    for s in sales:
        _count(counts, s)
        if s.get("status") == "draft_issued":
            amount = _amount(s)
            example_total += amount
            share_total += amount * _artist_share(s)
    return {"requests": counts["total"], **{k: counts[k] for k in COUNTERS}, "example_total": example_total,
            "artist_share_total": round(share_total, 2), "currency": pricing.CURRENCY, "example": True}


def artists(include_seed: bool = True) -> list[dict]:
    groups, sales = _artist_index(include_seed)
    song_artist = {s["song_id"]: key for key, g in groups.items() for s in g["songs"]}
    per_artist: dict[str, list[dict]] = {key: [] for key in groups}
    for s in sales:
        key = _sale_artist_key(s, song_artist)
        if key in per_artist:
            per_artist[key].append(s)
    out = []
    for key, g in groups.items():
        out.append({"artist": g["artist"],
                    "songs": [{"song_id": s["song_id"], "title": s["title"]} for s in g["songs"]],
                    **_totals(per_artist[key])})
    return sorted(out, key=lambda a: (-a["requests"], artist_key(a["artist"])))


def _song_rules(song: dict) -> dict:
    rules = song.get("rules") or {}
    price = song.get("price") or {}
    return {
        "song_id": song["song_id"],
        "title": song["title"],
        "rights": song.get("rights"),
        "rights_label": song.get("rights_label"),
        "offered": song.get("offered"),
        "tier": song.get("tier"),
        "tier_label": song.get("tier_label"),
        "categories": rules.get("categories") or {},
        "approval_labels": rules.get("approval_labels") or [],
        "refused_labels": rules.get("refused_labels") or [],
        "artist_share": rules.get("artist_share"),
        "price": price,
        "artist_price": price.get("base") if price.get("source") == "artist" else None,
    }


def _request_row(sale: dict, titles: dict[str, str]) -> dict:
    amount = _amount(sale)
    sid = sale.get("song_id") or ""
    return {
        "sale_id": sale.get("sale_id"),
        "created_at": sale.get("created_at"),
        "customer_name": sale.get("customer_name"),
        "category": sale.get("category"),
        "category_label": _category_label(sale),
        "song_id": sid,
        "song_title": titles.get(sid) or sale.get("song_title") or sid,
        "status": sale.get("status"),
        "status_label": _status_label(sale),
        "amount": amount,
        "artist_share_amount": round(amount * _artist_share(sale), 2),
        "currency": (sale.get("price") or {}).get("currency") or pricing.CURRENCY,
        "example": True,
        "seed": bool(sale.get("seed")),
    }


def artist_detail(name: str, include_seed: bool = True) -> dict | None:
    """That artist's songs with their rules and price, requests newest first, and totals; None when unknown. The
    artist is found by whole names in each song's credit (credits.py): "Ana Exemplu" finds the songs credited to
    "Ana Exemplu" and to "Ana Exemplu & Ion Exemplu", never "Diana Exemplu"."""
    songs = [s for s in load_catalogue() if credits.credit_matches(name, s.get("artist"))]
    if not songs:
        return None
    sales = _sales(include_seed)
    song_ids = {s["song_id"] for s in songs}
    in_catalogue = set(_song_credits())
    mine = [s for s in sales if (s.get("song_id") in song_ids) or
            (s.get("song_id") not in in_catalogue and credits.credit_matches(name, s.get("artist")))]
    titles = {s["song_id"]: s["title"] for s in songs}
    group = {"artist": credits.display_name(name, [s.get("artist") or "" for s in songs]), "songs": songs}
    return {
        "artist": group["artist"],
        "example": True,
        "modes": [{"id": k, "label": v} for k, v in controls.MODES.items()],
        "categories": [{"id": k, "label": v[0]} for k, v in labels.CATEGORIES.items()],
        "songs": [_song_rules(s) for s in group["songs"]],
        "requests": [_request_row(s, titles) for s in mine],  # list_sales is newest first
        "totals": _totals(mine),
        "include_seed": include_seed,
        "generated_at": _now_iso(),
    }
