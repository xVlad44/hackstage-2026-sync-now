"""Sales (shape 5) in SQLite at data/sales.db. A short-lived connection per call plus a process lock and
BEGIN IMMEDIATE, so several request threads (and the seed script in another process) can write safely."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from common.paths import data_dir

from . import credits, labels, pricing, rules

_LOCK = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id TEXT UNIQUE NOT NULL,
    licence_id TEXT UNIQUE,
    created_at TEXT NOT NULL,
    customer_kind TEXT NOT NULL,
    song_id TEXT NOT NULL,
    status TEXT NOT NULL,
    amount INTEGER NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sales_created ON sales (created_at);
CREATE TABLE IF NOT EXISTS rule_overrides (
    song_id TEXT NOT NULL,
    category TEXT NOT NULL,
    mode TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (song_id, category)
);
CREATE TABLE IF NOT EXISTS price_overrides (
    song_id TEXT PRIMARY KEY,
    price_base INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brands (
    brand_key TEXT NOT NULL,
    scope TEXT NOT NULL,
    brand TEXT NOT NULL,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (brand_key, scope)
);
CREATE TABLE IF NOT EXISTS brand_artists (
    account_id TEXT NOT NULL,
    artist_key TEXT NOT NULL,
    artist TEXT NOT NULL,
    brand TEXT NOT NULL,
    brand_key TEXT NOT NULL,
    status TEXT NOT NULL,
    by TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    from_sale_id TEXT,
    PRIMARY KEY (account_id, artist_key)
);
CREATE TABLE IF NOT EXISTS sale_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id TEXT NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    actor TEXT,
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS sale_events_sale ON sale_events (sale_id, id);
CREATE TABLE IF NOT EXISTS counters (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
"""


class SaleNotFound(LookupError):
    pass


class NotWaiting(RuntimeError):
    """A decision on a sale that is not pending_approval."""


class NotRevocable(RuntimeError):
    """A revoke of a sale that is not draft_issued. The message is the sale's status."""


# Who may withdraw a draft (POST /api/sales/{sale_id}/revoke, body "by").
REVOKE_BY = ("label", "artist")

# flow_started_at from the phone is kept only inside this window around the request's creation.
FLOW_FUTURE_TOLERANCE_S = 5
FLOW_MAX_AGE_S = 6 * 3600


def db_path() -> Path:
    return data_dir() / "sales.db"


@contextmanager
def _connect(write: bool = False):
    conn = sqlite3.connect(db_path(), timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout = 15000")
        conn.executescript(SCHEMA)
        if write:
            with _LOCK:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    yield conn
                    conn.execute("COMMIT")
                except BaseException:
                    conn.execute("ROLLBACK")
                    raise
        else:
            yield conn
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_time(value) -> datetime | None:
    """An ISO 8601 string as an aware UTC datetime (naive means UTC); None when it does not parse."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        d = datetime.fromisoformat(value.strip().replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        return None
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def clean_flow_start(value, reference: str) -> str | None:
    """flow_started_at from the phone, or None when it does not parse, is more than 5 s after the request or
    older than 6 hours before it."""
    start, ref = parse_time(value), parse_time(reference)
    if start is None or ref is None:
        return None
    ahead = (start - ref).total_seconds()
    if ahead > FLOW_FUTURE_TOLERANCE_S or -ahead > FLOW_MAX_AGE_S:
        return None
    return _iso(start)


def _seconds_between(start: str | None, end: str | None) -> int | None:
    a, b = parse_time(start), parse_time(end)
    if a is None or b is None:
        return None
    return max(0, int(round((b - a).total_seconds())))


def seconds_to_draft(sale: dict) -> int | None:
    """issued_at minus flow_started_at, whole seconds, never negative. None when no draft was issued or the phone
    sent no usable flow_started_at: created_at is the moment of an automatic draft, so measuring from it would
    always read 0."""
    if not sale.get("issued_at") or not sale.get("flow_started_at"):
        return None
    return _seconds_between(sale["flow_started_at"], sale["issued_at"])


# ---------- the draft's term and status ----------

def add_months(d: datetime, months: int) -> datetime:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return d.replace(year=year, month=month, day=day)
        except ValueError:
            continue
    return d + timedelta(days=30 * months)


def licence_term(sale: dict) -> tuple[datetime, datetime]:
    """The draft's term: from its issue (the console's approval, else the request) for the months of the use."""
    issued_at = sale.get("issued_at")
    if not issued_at:
        decision = sale.get("decision") or {}
        issued_at = (decision["at"] if decision.get("by") in labels.DECIDERS and decision.get("at")
                     else sale["created_at"])
    start = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
    return start, add_months(start, int(sale["use"]["months"]))


def licence_status(sale: dict, now: datetime | None = None) -> dict:
    """{licence_id, status: active | revoked | expired, label, term_start, term_end, checked_at}."""
    now = now or datetime.now(timezone.utc)
    start, end = licence_term(sale)
    if sale["status"] == "revoked":
        status = "revoked"
        label = (labels.LICENCE_REVOKED_BY_ARTIST if sale.get("revoked_by") == "artist"
                 else labels.LICENCE_STATUSES["revoked"])
    else:
        status = "expired" if now > end else "active"
        label = labels.LICENCE_STATUSES[status]
    return {"licence_id": sale["licence_id"], "status": status, "label": label, "term_start": _iso(start),
            "term_end": _iso(end), "checked_at": _iso(now)}


# ---------- the decision trail ----------

def _event(kind: str, at: str, by: str | None, **detail) -> dict:
    return {"at": at, "kind": kind, "label": labels.EVENT_KINDS.get(kind, kind), "by": by, "detail": detail}


def _write_events(conn: sqlite3.Connection, sale_id: str, events: list[dict]) -> None:
    conn.executemany(
        "INSERT INTO sale_events (sale_id, at, kind, actor, detail) VALUES (?, ?, ?, ?, ?)",
        [(sale_id, e["at"], e["kind"], e["by"], json.dumps(e["detail"], ensure_ascii=False)) for e in events],
    )


def decision(by: str, rule: str, at: str, customer_line: str | None = None) -> dict:
    """A sale's `decision`: who decided (`by`: rules, label or artist, with `by_label`), by which rule, when, and
    `customer_line`, a line the customer can read when the brand list decided the request (else null)."""
    return {"by": by, "by_label": labels.decided_by_label(by), "rule": rule, "at": at,
            "customer_line": customer_line}


IDENTITY_ACCOUNT, IDENTITY_TYPED = "account", "typed"
BRAND_NOT_REMEMBERED = "Brandul nu vine dintr-un cont, deci nu a fost ținut minte"


# ---------- brand texts (a brand row is per account and artist: controls.py) ----------

def brand_trail_text(row: dict) -> str:
    """The trail's line for a brand row: "{artist} a validat brandul {brand} pentru toate piesele sale" (row by the
    artist), "Casa de discuri a validat brandul {brand} pentru piesele lui {artist}" (row by the label); the same
    with "a blocat"."""
    verb = "a validat" if row.get("status") == "approved" else "a blocat"
    brand, artist = row.get("brand") or "", row.get("artist") or "artistul piesei"
    if row.get("by") == "artist":
        return f"{artist} {verb} brandul {brand} pentru toate piesele sale"
    return f"Casa de discuri {verb} brandul {brand} pentru piesele lui {artist}"


def customer_line(rule: str, row: dict | None) -> str | None:
    """A line the customer can read when the brand list decided the request; None otherwise."""
    if not row or rule not in ("brand_approved", "brand_blocked"):
        return None
    brand, artist = row.get("brand") or "", row.get("artist") or "artistul piesei"
    if rule == "brand_blocked":
        return f"Brandul {brand} e blocat pentru piesele lui {artist}"
    if row.get("by") == "artist":
        return f"Emis pe loc: {artist} a validat brandul {brand}"
    return f"Emis pe loc: brandul {brand} e validat pentru piesele lui {artist}"


def brand_issued_phrase(sale: dict) -> str:
    """For the licence page: "brandul {brand} e validat pentru piesele lui {artist}" (a sale stored before rows
    named the artist: "brandul {brand} e validat")."""
    row = sale.get("brand_entry") or {}
    brand = row.get("brand") or sale.get("customer_name", "")
    if row.get("artist"):
        return f"brandul {brand} e validat pentru piesele lui {row['artist']}"
    return f"brandul {brand} e validat"


def _rule_text(sale: dict, rule: str) -> str:
    """One Romanian line for the artist's rule that applied (what happened next is the following event)."""
    category = labels.lower_first(sale.get("category_label") or labels.category_label(sale.get("category", "")))
    row = sale.get("brand_entry") or {"brand": sale.get("customer_name"), "status": "approved"}
    if rule == "auto":
        return f"Categoria {category} este pe „Automat” la această piesă."
    if rule == "approval":
        return f"Categoria {category} este pe „Doar cu acord” la această piesă."
    if rule == "refused":
        return f"Categoria {category} este pe „Niciodată” la această piesă."
    if rule == "brand_approved":
        return f"Categoria {category} este pe „Doar cu acord” la această piesă; {_lower_first(brand_trail_text(row))}."
    if rule == "brand_blocked":
        return brand_trail_text({**row, "status": "blocked"}) + "."
    if rule == "rights":
        if (sale.get("rules_applied") or {}).get("rights") == "excluded":
            return "Piesa este scoasă din catalog de casa de discuri."
        return "Drepturile piesei sunt de verificat de casa de discuri."
    if rule == "rights_approval":
        return (f"Drepturile piesei sunt de verificat de casa de discuri, iar categoria {category} este pe "
                f"„Doar cu acord” la această piesă.")
    return "Regulile artistului nu refuză cererea."


def _lower_first(text: str) -> str:
    """"Casa de discuri a validat…" -> "casa de discuri a validat…" inside a sentence (an artist's name keeps its
    capital)."""
    return text[0].lower() + text[1:] if text.startswith("Casa de discuri") else text


def _issued_detail(sale: dict) -> dict:
    amount = int((sale.get("price") or {}).get("amount") or 0)
    return {"licence_id": sale.get("licence_id"), "amount": amount, "currency": pricing.CURRENCY, "example": True,
            "text": f"Draft {sale.get('licence_id')}, "
                    + (f"{pricing.eur(amount)}, exemplu." if amount else "gratuit, exemplu.")}


def _creation_events(sale: dict, d: dict, mode: str | None) -> list[dict]:
    """What create_sale writes: the request, the artist's rule (`d`, from evaluate_request), then the outcome."""
    at, rule = sale["created_at"], d.get("artist_rule") or d["rule"]
    out = [_event("requested", at, "brand", customer_name=sale["customer_name"], category=sale["category"],
                  song_id=sale["song_id"], flow_started_at=sale.get("flow_started_at"),
                  text=f"{sale['customer_name']} cere piesa {sale.get('song_title') or sale['song_id']} pentru "
                       f"{labels.lower_first(sale.get('category_label') or sale['category'])}."),
           _event("rule_applied", at, "rules", rule=rule, category=sale["category"], mode=mode,
                  text=_rule_text(sale, rule))]
    status = sale["status"]
    if status == "lead":
        out.append(_event("lead_prepared", at, "rules", reasons=sale["lead_reasons"],
                          team=pricing.HANDOFF_TEAM_LABEL, note=pricing.HANDOFF_NOTE,
                          text=f"Pregătită pentru {pricing.HANDOFF_TEAM_LABEL}. Nu s-a trimis nimic."))
    elif status == "refused":
        out.append(_event("refused", at, "rules", reason=sale["refusal_reason"], text=sale["refusal_reason"]))
    elif status == "pending_approval":
        out.append(_event("waiting", at, "rules", reason=sale["pending_reason"], text=sale["pending_reason"]))
    elif status == "draft_issued":
        if rule == "brand_approved":
            row = sale.get("brand_entry") or {}
            out.append(_event("brand_validated", at, "rules", brand=sale["customer_name"],
                              artist=row.get("artist"), entry_by=row.get("by"), text=brand_trail_text(row) + "."))
        out.append(_event("draft_issued", at, "rules", **_issued_detail(sale)))
    return out


def _derived_events(sale: dict) -> list[dict]:
    """A short trail built from a sale's own fields, for rows stored before the trail existed."""
    d = sale.get("decision") or {}
    at = sale["created_at"]
    out = [_event("requested", at, "brand", customer_name=sale.get("customer_name"),
                  category=sale.get("category"), song_id=sale.get("song_id"), derived=True)]
    if d.get("rule"):  # a console decision keeps the rule that made the request wait
        out.append(_event("rule_applied", at, "rules", rule=d["rule"], derived=True, text=_rule_text(sale, d["rule"])))
    if d.get("by") in labels.DECIDERS:
        by = d["by"]
        out.append(_event("waiting", at, "rules", derived=True))
        decided = d.get("at") or at
        if sale.get("licence_id"):
            out.append(_event("approved", decided, by, derived=True, text=rules.approved_text(by, d.get("rule"))))
        elif sale.get("status") == "refused":
            out.append(_event("refused", decided, by, reason=sale.get("refusal_reason"), derived=True,
                              text=sale.get("refusal_reason")))
    elif sale.get("status") == "refused":
        out.append(_event("refused", d.get("at") or at, "rules", reason=sale.get("refusal_reason"), derived=True,
                          text=sale.get("refusal_reason")))
    elif sale.get("status") == "pending_approval":
        out.append(_event("waiting", at, "rules", reason=sale.get("pending_reason"), derived=True,
                          text=sale.get("pending_reason")))
    elif sale.get("status") == "lead":
        out.append(_event("lead_prepared", at, "rules", reasons=sale.get("lead_reasons") or [],
                          team=pricing.HANDOFF_TEAM_LABEL, note=pricing.HANDOFF_NOTE, derived=True))
    if sale.get("licence_id") and sale.get("issued_at"):
        out.append(_event("draft_issued", sale["issued_at"], d.get("by") or "rules", derived=True,
                          **_issued_detail(sale)))
    if sale.get("revoked_at"):
        out.append(_event("revoked", sale["revoked_at"], sale.get("revoked_by") or "label", derived=True))
    return out


def sale_events(sale: dict) -> list[dict]:
    """The decision trail, oldest first. Stored events; a sale stored before the trail existed gets the events its
    own fields show (marked "derived": true in detail) in front of the ones stored since."""
    with _connect() as conn:
        rows = conn.execute("SELECT at, kind, actor, detail FROM sale_events WHERE sale_id = ? ORDER BY id",
                            (sale["sale_id"],)).fetchall()
    stored = []
    for r in rows:
        try:
            detail = json.loads(r["detail"] or "{}")
        except ValueError:
            detail = {}
        stored.append({"at": r["at"], "kind": r["kind"], "label": labels.EVENT_KINDS.get(r["kind"], r["kind"]),
                       "by": r["actor"], "detail": detail if isinstance(detail, dict) else {}})
    if any(e["kind"] == "requested" for e in stored):
        return stored
    kinds = {e["kind"] for e in stored}
    merged = [e for e in _derived_events(sale) if e["kind"] not in kinds] + stored
    return sorted(merged, key=lambda e: e["at"] or "")  # stable: same second keeps the order above


def with_events(sale: dict) -> dict:
    """The single-sale view: the sale plus its trail. Lists stay without it."""
    return {**sale, "events": sale_events(sale)}


# ---------- sales ----------

class PriceChanged(RuntimeError):
    """The phone showed `quoted_total`, but the example price computed now differs. `quote` is the new quote."""

    def __init__(self, quote: dict):
        super().__init__(quote["amount"])
        self.quote = quote


def check_quoted_total(value) -> int | None:
    """`quoted_total` from the phone: None, or a whole number of EUR. Raises pricing.QuoteError otherwise."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value < 0:
        raise pricing.QuoteError("Prețul arătat clientului (quoted_total) este un număr întreg de euro.")
    return int(value)


def evaluate_request(song: dict, category: str, q: dict, account_id: str | None) -> dict:
    """The one decision of a request, shared by the sale (create_sale) and the quote's preview (outcome_preview):
    {"status", "rule", "refusal_reason", "pending_reason", "lead_reasons", "brand_row"}. `q` is the quote for the
    request's use; `account_id` the requesting account, or None for a typed name (the brand list then never
    applies). Writes nothing.

    Order: a refusal by the artist's rules stays refused (song out of the catalogue, a brand blocked by a credited
    artist, a category on "Niciodată"); else a request above the hand-off policy (handoff.py) becomes a lead for the
    label's team; else it waits (rights to check, the artist's agreement) or is issued, as the rules say. A brand
    validated by a credited artist passes only a category on "Doar cu acord"."""
    from . import controls  # controls imports this module
    row = controls.brand_for_song(account_id, song.get("artist")) if account_id else None
    brand_status = row["status"] if row else None
    d = rules.decide(song, category, brand_status, row)
    status, rule = d["status"], d["rule"]
    pending, lead_reasons = d["pending_reason"], []
    if status != "refused" and q["handoff"]["required"]:
        lead_reasons = list(q["handoff"]["reasons"])
        mode_now = (song["rules"].get("categories") or {}).get(category)
        if mode_now == rules.APPROVAL and brand_status != "approved":
            lead_reasons.append(rules.LEAD_NEEDS_AGREEMENT)
        status, pending, rule = "lead", None, "handoff"
    return {"status": status, "rule": rule, "artist_rule": d["rule"], "refusal_reason": d["refusal_reason"],
            "pending_reason": pending, "lead_reasons": lead_reasons,
            "brand_row": row if rule in ("brand_approved", "brand_blocked") else None}


PREVIEW_LINES = {
    "draft": "Primești pe loc un draft de licență. Prețul este un exemplu.",
    "approval": "Cererea așteaptă acordul artistului înainte de draft.",
    "lead": "Fără preț pe loc: cererea e pentru echipa de parteneriate.",
    "rights": "Drepturile piesei sunt de verificat: cererea așteaptă casa de discuri.",
}


def outcome_preview(ev: dict) -> dict:
    """What "Cere licența" would do now, from evaluate_request: {"status": draft | approval | refused | lead |
    rights, "line"}."""
    if ev["status"] == "refused":
        return {"status": "refused", "line": ev["refusal_reason"]}
    if ev["status"] == "lead":
        return {"status": "lead", "line": PREVIEW_LINES["lead"]}
    if ev["status"] == "pending_approval":
        kind = "rights" if ev["rule"] in rules.RIGHTS_RULES else "approval"
        return {"status": kind, "line": PREVIEW_LINES[kind]}
    return {"status": "draft", "line": PREVIEW_LINES["draft"]}


def create_sale(*, customer_kind: str | None = None, customer_name: str | None = None, category: str, song: dict,
                use: dict | None, video_path: str | None = None, created_at: str | None = None,
                flow_started_at=None, seed: bool = False, quoted_total=None, account: dict | None = None,
                accounts: dict | None = None) -> dict:
    """Apply the rules, price the use and store the sale with its trail. Raises pricing.QuoteError on a bad request
    and PriceChanged (nothing stored) when `quoted_total`, the amount the phone showed, differs from the example
    price computed now.

    Order of outcomes: a refusal by the artist's rules stays refused; else a request above the self-service
    threshold (pricing.handoff_reasons) becomes a lead for the label's team; else pending or issued as the rules
    say.

    Identity: with `account` (an entry of api.accounts: account_id, name, customer_kind) the name and kind come
    from the account and the brand list (validated, blocked) applies. Without it the request is "typed": the name
    is whatever was typed, and the brand list never passes or refuses it; the artist's rules alone decide.

    `accounts`: what the brand typed per platform ({"instagram", "facebook", "youtube", "tiktok"}), kept only for the
    platforms of the use (clearance.clean_accounts)."""
    from .clearance import clean_accounts  # clearance imports this module
    if category not in labels.CATEGORIES:
        raise pricing.QuoteError(f"Categorie necunoscută: {category}.")
    if account is not None:
        customer_name, customer_kind = account["name"], account["customer_kind"]
    identity = IDENTITY_ACCOUNT if account is not None else IDENTITY_TYPED
    account_id = account["account_id"] if account is not None else None
    name = " ".join((customer_name or "").split())[:80]
    if not name:
        raise pricing.QuoteError("Scrie numele brandului.")
    shown = check_quoted_total(quoted_total)
    q = pricing.quote(customer_kind, song, use)
    if shown is not None and q["priced"] and shown != q["amount"]:
        raise PriceChanged(q)
    ev = evaluate_request(song, category, q, account_id)
    status, reason, pending, rule = ev["status"], ev["refusal_reason"], ev["pending_reason"], ev["rule"]
    lead_reasons, row = ev["lead_reasons"], ev["brand_row"]
    created = created_at or _now()
    flow_start = clean_flow_start(flow_started_at, created)
    amount = 0 if status == "lead" else q["amount"]
    price = {"amount": amount, "currency": pricing.CURRENCY, "example": True} if status == "lead" else q["price"]
    mode = (song["rules"].get("categories") or {}).get(category)

    with _connect(write=True) as conn:
        next_id = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM sales").fetchone()[0]
        licence_id = None
        if status == "draft_issued":
            licence_id = _next_licence_id(conn, created)
        issued_at = created if status == "draft_issued" else None
        sale = {
            "sale_id": f"s_{next_id:03d}",
            "licence_id": licence_id,
            "created_at": created,
            "customer_kind": customer_kind,
            "customer_name": name,
            "category": category,
            "song_id": song["song_id"],
            "use": q["use"],
            "price": price,
            "split": rules.split(song),
            "status": status,
            "refusal_reason": reason,
            "video_path": video_path,
            "pending_reason": pending,
            "decision": decision("rules", rule, created, customer_line(rule, row)),
            # Extras for the console and the licence page; shape 5's fields above are unchanged.
            "song_title": song["title"],
            "artist": song["artist"],
            "tier": song["tier"],
            "credit_text": q["credit_text"],
            "licence_url": f"/licence/{licence_id}" if licence_id else None,
            "status_label": labels.STATUSES[status],
            "customer_kind_label": labels.kind_label(customer_kind),
            "category_label": labels.category_label(category),
            "rules_applied": {
                "refused_categories": song["rules"]["refused_categories"],
                "refused_labels": song["rules"]["refused_labels"],
                "approval_labels": song["rules"].get("approval_labels", []),
                "category_mode": mode,
                "artist_share": song["rules"]["artist_share"],
                "rights": song["rights"],
            },
            "price_source": q.get("price_source", "grid"),
            "artist_price": (song.get("price") or {}).get("base") if q.get("price_source") == "artist" else None,
            # The lifecycle (docs/api-notes/sale-lifecycle.md).
            "flow_started_at": flow_start,
            "issued_at": issued_at,
            "decided_at": created if status in ("draft_issued", "refused") else None,
            "revoked_at": None,
            "seconds_to_draft": None,
            "seed": bool(seed),
            "lead_reasons": lead_reasons,
            # The brand row that decided (validated or blocked by a credited artist), so texts can name the artist
            # and who made it; null when the brand list did not decide.
            "brand_entry": ({k: row[k] for k in ("status", "artist", "by", "brand", "account_id")}
                            if row else None),
            # Who is asking: an account of GET /api/accounts, or a name typed by hand (the brand list ignores it).
            "account_id": account_id,
            "identity": identity,
            # The brand's account per platform of the use, as typed (clearance.py); the label's marks on the steps.
            "accounts": clean_accounts(accounts, q["use"]["platforms"]),
            "clearance_marks": {},
        }
        sale["seconds_to_draft"] = seconds_to_draft(sale)
        conn.execute(
            "INSERT INTO sales (id, sale_id, licence_id, created_at, customer_kind, song_id, status, amount, data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (next_id, sale["sale_id"], licence_id, created, customer_kind, song["song_id"], status,
             amount, json.dumps(sale, ensure_ascii=False)),
        )
        _write_events(conn, sale["sale_id"], _creation_events(sale, ev, mode))
    return sale


LICENCE_COUNTER = "licence"


def last_licence_number(conn: sqlite3.Connection | None = None) -> int:
    """The highest draft number ever given: the kept counter, or the numbers still in the sales table, whichever is
    higher. A reset of the sales does not lower it."""
    if conn is None:
        with _connect() as c:
            return last_licence_number(c)
    row = conn.execute("SELECT value FROM counters WHERE name = ?", (LICENCE_COUNTER,)).fetchone()
    last = int(row[0]) if row else 0
    for (licence_id,) in conn.execute("SELECT licence_id FROM sales WHERE licence_id IS NOT NULL"):
        tail = str(licence_id).rsplit("-", 1)[-1]
        if tail.isdigit():
            last = max(last, int(tail))
    return last


def _next_licence_id(conn: sqlite3.Connection, at: str) -> str:
    """The next draft number. Only issued drafts take one, so numbers keep increasing (a withdrawn draft keeps its
    number). The last number is kept in its own row, which a reset of the sales does not clear, so a number is
    never given twice and a QR scanned earlier never opens another brand's draft."""
    n = last_licence_number(conn) + 1
    conn.execute("INSERT INTO counters (name, value) VALUES (?, ?) "
                 "ON CONFLICT (name) DO UPDATE SET value = excluded.value", (LICENCE_COUNTER, n))
    return f"SN-{at[:4]}-{n:04d}"


_SEED_NAMES: set[str] | None = None


def _seed_names() -> set[str]:
    global _SEED_NAMES
    if _SEED_NAMES is None:
        try:
            from .seed import EXAMPLES  # seed imports this module; imported late
            _SEED_NAMES = {e[2] for e in EXAMPLES if e[7] is None}  # an account's name is not only the seed's
        except Exception:  # noqa: BLE001 - the flag is a hint for the console, never a reason to fail a read
            _SEED_NAMES = set()
    return _SEED_NAMES


def _load(data: str) -> dict:
    """A stored sale, with the fields added later filled for rows written before them."""
    sale = json.loads(data)
    sale.setdefault("pending_reason", None)
    sale.setdefault("decision", None)
    sale.setdefault("flow_started_at", None)
    sale.setdefault("revoked_at", None)
    sale.setdefault("lead_reasons", [])
    sale.setdefault("brand_entry", None)
    sale.setdefault("account_id", None)
    sale.setdefault("identity", IDENTITY_ACCOUNT if sale.get("account_id") else IDENTITY_TYPED)
    sale.setdefault("accounts", {})
    sale.setdefault("clearance_marks", {})
    if "seed" not in sale:  # rows written before the flag: the seed script's fictional names
        sale["seed"] = sale.get("customer_name") in _seed_names()
    d = sale.get("decision") or {}
    if isinstance(sale.get("decision"), dict) and ("by_label" not in d or "customer_line" not in d):
        line = customer_line(d.get("rule") or "", sale.get("brand_entry")) if d.get("by") == "rules" else None
        sale["decision"] = {"by_label": labels.decided_by_label(d.get("by")), "customer_line": line, **d}
    if "issued_at" not in sale:
        sale["issued_at"] = ((d.get("at") if d.get("by") in labels.DECIDERS and d.get("at") else sale["created_at"])
                             if sale.get("licence_id") else None)
    if "decided_at" not in sale:
        if d.get("by") in labels.DECIDERS:
            sale["decided_at"] = d.get("at")
        elif sale.get("status") in ("draft_issued", "refused", "revoked"):
            sale["decided_at"] = d.get("at") or sale["created_at"]
        else:
            sale["decided_at"] = None
    if "seconds_to_draft" not in sale or not sale.get("flow_started_at"):
        # Rows stored before 12 Dec 17:00 without flow_started_at kept a 0 measured from created_at: not a time.
        sale["seconds_to_draft"] = seconds_to_draft(sale)
    return sale


def list_sales(limit: int = 200, status: str | None = None) -> list[dict]:
    with _connect() as conn:
        if status:
            rows = conn.execute("SELECT data FROM sales WHERE status = ? ORDER BY created_at DESC, id DESC LIMIT ?",
                                (status, limit))
        else:
            rows = conn.execute("SELECT data FROM sales ORDER BY created_at DESC, id DESC LIMIT ?", (limit,))
        return [_load(r["data"]) for r in rows]


def get_sale(sale_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT data FROM sales WHERE sale_id = ?", (sale_id,)).fetchone()
        return _load(row["data"]) if row else None


def get_by_licence(licence_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT data FROM sales WHERE licence_id = ?", (licence_id,)).fetchone()
        return _load(row["data"]) if row else None


class BrandBlocked(RuntimeError):
    """An approval for an account blocked by one of the song's credited artists. `row` is that brand row."""

    def __init__(self, row: dict):
        super().__init__(row.get("artist"))
        self.row = row


def waiting_rule(sale: dict) -> str:
    """The rule that made a sale wait: approval, rights, or rights_approval (both)."""
    return (sale.get("decision") or {}).get("rule") or (
        "rights" if (sale.get("rules_applied") or {}).get("rights", "clear") != "clear" else "approval")


def decide_sale(sale_id: str, approve: bool, remember_brand: bool = False, by: str = "label",
                artist: str | None = None) -> dict:
    """A console's decision on a waiting sale, made by the label or by the artist (`by`). Approving issues the next
    draft number; refusing stores the reason. With `remember_brand`, for a request from an account, the brand row
    for (account, `artist`: one of the song's credited artists, the first by default) is written in the same
    transaction: approved on an approval, blocked on a refusal; its step joins the trail only once it is stored.
    For a typed name nothing is remembered (`brand_remembered` false, `brand_note` says why). An approval for an
    account that a credited artist has blocked raises BrandBlocked and writes nothing. Raises SaleNotFound,
    NotWaiting, BrandBlocked, ValueError (an unknown `by`) or controls.ControlError (nothing is written then)."""
    from . import controls  # controls imports this module
    if by not in labels.DECIDERS:
        raise ValueError(by)
    now = _now()
    with _connect(write=True) as conn:
        row = conn.execute("SELECT data FROM sales WHERE sale_id = ?", (sale_id,)).fetchone()
        if row is None:
            raise SaleNotFound(sale_id)
        sale = _load(row["data"])
        if sale["status"] != "pending_approval":
            raise NotWaiting(sale["status"])
        from_account = sale.get("identity") == IDENTITY_ACCOUNT and bool(sale.get("account_id"))
        if approve and from_account:  # re-checked now: a brand blocked since the request came in gets no draft
            found = controls.brand_for_song(sale["account_id"], sale.get("artist"), conn)
            if found and found["status"] == controls.BLOCKED:
                raise BrandBlocked(found)
        credited = credits.credit_names(sale.get("artist"))
        brand_artist = artist or (credited[0] if credited else None)
        rule = waiting_rule(sale)
        licence_id = None
        if approve:
            licence_id = _next_licence_id(conn, now)
            status, reason = "draft_issued", None
        else:
            status = "refused"
            reason = rules.refused_by_decision(by, rule)
        sale.update({
            "licence_id": licence_id,
            "licence_url": f"/licence/{licence_id}" if licence_id else None,
            "status": status,
            "status_label": labels.STATUSES[status],
            "refusal_reason": reason,
            "pending_reason": None,
            "decision": decision(by, rule, now),
            "issued_at": now if approve else None,
            "decided_at": now,
        })
        sale["seconds_to_draft"] = seconds_to_draft(sale)
        # "Remember the brand" only for a request from an account: a typed name is not an identity.
        remember = remember_brand and from_account and bool(brand_artist)
        sale["brand_remembered"] = remember
        sale["brand_note"] = BRAND_NOT_REMEMBERED if remember_brand and not from_account else None
        conn.execute("UPDATE sales SET licence_id = ?, status = ?, data = ? WHERE sale_id = ?",
                     (licence_id, status, json.dumps(sale, ensure_ascii=False), sale_id))
        brand_row = {"brand": sale["customer_name"], "artist": brand_artist, "by": by,
                     "status": controls.APPROVED if approve else controls.BLOCKED}
        if remember:  # stored before its event is written; a failure rolls the whole decision back
            controls.write_brand_row(conn, sale["account_id"], sale["customer_name"], brand_artist,
                                     brand_row["status"], by=by, from_sale_id=sale_id)
        if approve:
            events = [_event("approved", now, by, rule=rule, remember_brand=remember,
                             text=rules.approved_text(by, rule))]
            if remember:
                events.append(_event("brand_validated", now, by, brand=sale["customer_name"], artist=brand_artist,
                                     account_id=sale["account_id"], text=brand_trail_text(brand_row) + "."))
            events.append(_event("draft_issued", now, by, **_issued_detail(sale)))
        else:
            events = [_event("refused", now, by, rule=rule, reason=reason, remember_brand=remember,
                             text=rules.refused_text(by, rule))]
            if remember:
                events.append(_event("brand_blocked", now, by, brand=sale["customer_name"], artist=brand_artist,
                                     account_id=sale["account_id"], text=brand_trail_text(brand_row) + "."))
        _write_events(conn, sale_id, events)
    return sale


def revoke_sale(sale_id: str, by: str = "label") -> dict:
    """Withdraw an issued draft: status "revoked", the licence number stays taken and its page says so. Only from
    draft_issued. Raises SaleNotFound, NotRevocable or ValueError (an unknown `by`)."""
    if by not in REVOKE_BY:
        raise ValueError(by)
    now = _now()
    with _connect(write=True) as conn:
        row = conn.execute("SELECT data FROM sales WHERE sale_id = ?", (sale_id,)).fetchone()
        if row is None:
            raise SaleNotFound(sale_id)
        sale = _load(row["data"])
        if sale["status"] != "draft_issued":
            raise NotRevocable(sale["status"])
        sale.update({"status": "revoked", "status_label": labels.STATUSES["revoked"], "revoked_at": now,
                     "revoked_by": by})
        conn.execute("UPDATE sales SET status = ?, data = ? WHERE sale_id = ?",
                     ("revoked", json.dumps(sale, ensure_ascii=False), sale_id))
        who = "casa de discuri" if by == "label" else "artist"
        _write_events(conn, sale_id, [_event("revoked", now, by, licence_id=sale.get("licence_id"),
                                             text=f"Draftul {sale.get('licence_id')} a fost retras de {who}.")])
    return sale


def count() -> int:
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]


def reset() -> None:
    with _connect(write=True) as conn:
        conn.execute("DELETE FROM sales")
        conn.execute("DELETE FROM sale_events")


def ordered_split_amounts(amounts: dict[str, float]) -> dict[str, float]:
    """The parts that occur, in the order master, composition, artist (any other part after them), rounded to the
    cent; a part that is zero is left out."""
    order = [p for p in labels.SPLIT_ORDER if p in amounts] + [p for p in amounts if p not in labels.SPLIT_ORDER]
    return {p: round(amounts[p], 2) for p in order if round(amounts[p], 2) != 0}


def summary(titles: dict[str, str] | None = None) -> dict:
    """What the console's header and charts need. Only issued drafts count towards the example total: a withdrawn
    draft or a lead for the label's team adds no money."""
    titles = titles or {}
    with _connect() as conn:
        rows = [_load(r["data"]) for r in conn.execute("SELECT data FROM sales ORDER BY id")]

    counts = {"total": len(rows), "draft_issued": 0, "refused": 0, "pending_approval": 0, "revoked": 0, "lead": 0}
    total = 0
    split_amounts: dict[str, float] = {}  # whatever parts occur: new sales have two, sales saved earlier three
    by_kind: dict[str, dict] = {k: {"customer_kind": k, "label": v["label"], "count": 0, "refused": 0,
                                    "example_amount": 0} for k, v in labels.CUSTOMER_KINDS.items()}
    by_song: dict[str, dict] = {}
    for s in rows:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
        issued = s["status"] == "draft_issued"
        amount = s["price"]["amount"] if issued else 0
        total += amount
        if issued:
            for part, share in (s.get("split") or {}).items():
                if isinstance(share, (int, float)) and not isinstance(share, bool):
                    split_amounts[part] = split_amounts.get(part, 0.0) + amount * share
        k = by_kind.setdefault(s["customer_kind"], {"customer_kind": s["customer_kind"],
                                                    "label": labels.kind_label(s["customer_kind"]),
                                                    "count": 0, "refused": 0, "example_amount": 0})
        song = by_song.setdefault(s["song_id"], {"song_id": s["song_id"],
                                                 "title": titles.get(s["song_id"]) or s.get("song_title")
                                                 or s["song_id"],
                                                 "count": 0, "refused": 0, "example_amount": 0})
        for bucket in (k, song):
            bucket["count"] += 1
            bucket["refused"] += s["status"] == "refused"
            bucket["example_amount"] += amount

    return {
        "example": True,
        "currency": pricing.CURRENCY,
        "counts": counts,
        "refused_count": counts["refused"],
        "pending": counts["pending_approval"],
        "revoked_count": counts["revoked"],
        "lead_count": counts["lead"],
        "example_total": {"amount": total, "currency": pricing.CURRENCY, "example": True},
        "split_amounts": ordered_split_amounts(split_amounts),
        "split_note": labels.SPLIT_NOTE,
        "by_customer_kind": list(by_kind.values()),
        "by_song": sorted(by_song.values(), key=lambda b: (-b["count"], b["song_id"])),
        "refusals": [{"sale_id": s["sale_id"], "customer_name": s["customer_name"], "song_id": s["song_id"],
                      "refusal_reason": s["refusal_reason"], "created_at": s["created_at"]}
                     for s in reversed(rows) if s["status"] == "refused"],
        "last_sale_at": max((s["created_at"] for s in rows), default=None),
    }
