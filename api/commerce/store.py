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

from . import labels, pricing, rules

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
CREATE TABLE IF NOT EXISTS sale_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id TEXT NOT NULL,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    actor TEXT,
    detail TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS sale_events_sale ON sale_events (sale_id, id);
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
    """The draft's term: from its issue (the label's approval, else the request) for the months of the use."""
    issued_at = sale.get("issued_at")
    if not issued_at:
        decision = sale.get("decision") or {}
        issued_at = decision["at"] if decision.get("by") == "label" and decision.get("at") else sale["created_at"]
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


def _rule_text(sale: dict, rule: str) -> str:
    """One Romanian line for the artist's rule that applied (what happened next is the following event)."""
    category = (sale.get("category_label") or labels.category_label(sale.get("category", ""))).lower()
    if rule == "auto":
        return f"Categoria {category} este pe „Automat” la această piesă."
    if rule == "approval":
        return f"Categoria {category} este pe „Doar cu acord” la această piesă."
    if rule == "refused":
        return f"Categoria {category} este pe „Niciodată” la această piesă."
    if rule == "brand_approved":
        return (f"Categoria {category} este pe „Doar cu acord” la această piesă; brandul "
                f"{sale.get('customer_name', '')} este validat de artist.")
    if rule == "brand_blocked":
        return f"Brandul {sale.get('customer_name', '')} este blocat de artist."
    if rule == "rights":
        if (sale.get("rules_applied") or {}).get("rights") == "excluded":
            return "Piesa este exclusă din ofertă de casa de discuri."
        return "Drepturile piesei sunt de verificat de casa de discuri."
    return "Regulile artistului nu refuză cererea."


def _issued_detail(sale: dict) -> dict:
    amount = int((sale.get("price") or {}).get("amount") or 0)
    return {"licence_id": sale.get("licence_id"), "amount": amount, "currency": pricing.CURRENCY, "example": True,
            "text": f"Draft {sale.get('licence_id')}, "
                    + (f"{pricing.eur(amount)}, exemplu." if amount else "gratuit, exemplu.")}


def _creation_events(sale: dict, d: dict, mode: str | None) -> list[dict]:
    """What create_sale writes: the request, the artist's rule (`d`, from rules.decide), then the outcome."""
    at, rule = sale["created_at"], d["rule"]
    out = [_event("requested", at, "brand", customer_name=sale["customer_name"], category=sale["category"],
                  song_id=sale["song_id"], flow_started_at=sale.get("flow_started_at"),
                  text=f"{sale['customer_name']} cere piesa {sale.get('song_title') or sale['song_id']} pentru "
                       f"{(sale.get('category_label') or sale['category']).lower()}."),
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
            out.append(_event("brand_validated", at, "rules", brand=sale["customer_name"],
                              text=f"Brandul {sale['customer_name']} este validat de artist."))
        out.append(_event("draft_issued", at, "rules", **_issued_detail(sale)))
    return out


def _derived_events(sale: dict) -> list[dict]:
    """A short trail built from a sale's own fields, for rows stored before the trail existed."""
    d = sale.get("decision") or {}
    at = sale["created_at"]
    out = [_event("requested", at, "brand", customer_name=sale.get("customer_name"),
                  category=sale.get("category"), song_id=sale.get("song_id"), derived=True)]
    if d.get("rule"):  # a label decision keeps the rule that made the request wait
        out.append(_event("rule_applied", at, "rules", rule=d["rule"], derived=True, text=_rule_text(sale, d["rule"])))
    if d.get("by") == "label":
        out.append(_event("waiting", at, "rules", derived=True))
        decided = d.get("at") or at
        if sale.get("licence_id"):
            out.append(_event("approved", decided, "label", derived=True))
        elif sale.get("status") == "refused":
            out.append(_event("refused", decided, "label", reason=sale.get("refusal_reason"), derived=True,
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

def create_sale(*, customer_kind: str, customer_name: str, category: str, song: dict, use: dict | None,
                video_path: str | None = None, created_at: str | None = None, flow_started_at=None,
                seed: bool = False) -> dict:
    """Apply the rules, price the use and store the sale with its trail. Raises pricing.QuoteError on a bad request.

    Order of outcomes: a refusal by the artist's rules stays refused; else a request above the self-service
    threshold (pricing.handoff_reasons) becomes a lead for the label's team; else pending or issued as the rules
    say."""
    if category not in labels.CATEGORIES:
        raise pricing.QuoteError(f"Categorie necunoscută: {category}.")
    name = " ".join((customer_name or "").split())[:80]
    if not name:
        raise pricing.QuoteError("Scrie numele brandului.")
    q = pricing.quote(customer_kind, song, use)
    from . import controls  # controls imports this module
    d = rules.decide(song, category, controls.brand_status(name, song["song_id"]))
    status, reason, pending, rule = d["status"], d["refusal_reason"], d["pending_reason"], d["rule"]
    lead_reasons = pricing.handoff_reasons(q["use"]) if status != "refused" else []
    if lead_reasons:
        status, pending, rule = "lead", None, "handoff"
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
            "decision": {"by": "rules", "rule": rule, "at": created},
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
        }
        sale["seconds_to_draft"] = seconds_to_draft(sale)
        conn.execute(
            "INSERT INTO sales (id, sale_id, licence_id, created_at, customer_kind, song_id, status, amount, data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (next_id, sale["sale_id"], licence_id, created, customer_kind, song["song_id"], status,
             amount, json.dumps(sale, ensure_ascii=False)),
        )
        _write_events(conn, sale["sale_id"], _creation_events(sale, d, mode))
    return sale


def _next_licence_id(conn: sqlite3.Connection, at: str) -> str:
    """The next draft number. Only issued drafts take one, so numbers stay consecutive and increasing (a withdrawn
    draft keeps its number)."""
    issued = conn.execute("SELECT COUNT(*) FROM sales WHERE licence_id IS NOT NULL").fetchone()[0]
    return f"SN-{at[:4]}-{issued + 1:04d}"


_SEED_NAMES: set[str] | None = None


def _seed_names() -> set[str]:
    global _SEED_NAMES
    if _SEED_NAMES is None:
        try:
            from .seed import EXAMPLES  # seed imports this module; imported late
            _SEED_NAMES = {e[2] for e in EXAMPLES}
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
    if "seed" not in sale:  # rows written before the flag: the seed script's fictional names
        sale["seed"] = sale.get("customer_name") in _seed_names()
    d = sale.get("decision") or {}
    if "issued_at" not in sale:
        sale["issued_at"] = ((d.get("at") if d.get("by") == "label" and d.get("at") else sale["created_at"])
                             if sale.get("licence_id") else None)
    if "decided_at" not in sale:
        if d.get("by") == "label":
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


def decide_sale(sale_id: str, approve: bool, remember_brand: bool = False) -> dict:
    """The console's decision on a waiting sale. Approving issues the next draft number; refusing stores the
    reason. With `remember_brand` the brand is validated (approve) or blocked (refuse) for this song in the same
    transaction, and its step joins the trail only once the brand is stored. Raises SaleNotFound, NotWaiting or
    controls.ControlError (a brand name that cannot be stored; nothing is written then)."""
    from . import controls  # controls imports this module
    now = _now()
    with _connect(write=True) as conn:
        row = conn.execute("SELECT data FROM sales WHERE sale_id = ?", (sale_id,)).fetchone()
        if row is None:
            raise SaleNotFound(sale_id)
        sale = _load(row["data"])
        if sale["status"] != "pending_approval":
            raise NotWaiting(sale["status"])
        rule = (sale.get("decision") or {}).get("rule") or (
            "rights" if (sale.get("rules_applied") or {}).get("rights", "clear") != "clear" else "approval")
        licence_id = None
        if approve:
            licence_id = _next_licence_id(conn, now)
            status, reason = "draft_issued", None
        else:
            status = "refused"
            reason = rules.REASON_REFUSED_AT_RIGHTS if rule == "rights" else rules.REASON_REFUSED_AT_APPROVAL
        sale.update({
            "licence_id": licence_id,
            "licence_url": f"/licence/{licence_id}" if licence_id else None,
            "status": status,
            "status_label": labels.STATUSES[status],
            "refusal_reason": reason,
            "pending_reason": None,
            "decision": {"by": "label", "rule": rule, "at": now},
            "issued_at": now if approve else None,
            "decided_at": now,
        })
        sale["seconds_to_draft"] = seconds_to_draft(sale)
        conn.execute("UPDATE sales SET licence_id = ?, status = ?, data = ? WHERE sale_id = ?",
                     (licence_id, status, json.dumps(sale, ensure_ascii=False), sale_id))
        if remember_brand:  # stored before its event is written; a failure rolls the whole decision back
            controls.write_brand(conn, sale["customer_name"], controls.APPROVED if approve else controls.BLOCKED,
                                 scope=sale["song_id"])
        if approve:
            events = [_event("approved", now, "label", rule=rule, remember_brand=remember_brand,
                             text="Aprobată în consola casei de discuri.")]
            if remember_brand:
                events.append(_event("brand_validated", now, "label", brand=sale["customer_name"],
                                     scope=sale["song_id"],
                                     text=f"Brandul {sale['customer_name']} este validat pentru această piesă."))
            events.append(_event("draft_issued", now, "label", **_issued_detail(sale)))
        else:
            events = [_event("refused", now, "label", rule=rule, reason=reason, remember_brand=remember_brand,
                             text=reason)]
            if remember_brand:
                events.append(_event("brand_blocked", now, "label", brand=sale["customer_name"],
                                     scope=sale["song_id"],
                                     text=f"Brandul {sale['customer_name']} este blocat pentru această piesă."))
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


def summary(titles: dict[str, str] | None = None) -> dict:
    """What the console's header and charts need. Only issued drafts count towards the example total: a withdrawn
    draft or a lead for the label's team adds no money."""
    titles = titles or {}
    with _connect() as conn:
        rows = [_load(r["data"]) for r in conn.execute("SELECT data FROM sales ORDER BY id")]

    counts = {"total": len(rows), "draft_issued": 0, "refused": 0, "pending_approval": 0, "revoked": 0, "lead": 0}
    total = 0
    split_amounts = {"master": 0.0, "composition": 0.0, "artist": 0.0}
    by_kind: dict[str, dict] = {k: {"customer_kind": k, "label": v["label"], "count": 0, "refused": 0,
                                    "example_amount": 0} for k, v in labels.CUSTOMER_KINDS.items()}
    by_song: dict[str, dict] = {}
    for s in rows:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
        issued = s["status"] == "draft_issued"
        amount = s["price"]["amount"] if issued else 0
        total += amount
        if issued:
            for part, share in s["split"].items():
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
        "split_amounts": {k: round(v, 2) for k, v in split_amounts.items()},
        "by_customer_kind": list(by_kind.values()),
        "by_song": sorted(by_song.values(), key=lambda b: (-b["count"], b["song_id"])),
        "refusals": [{"sale_id": s["sale_id"], "customer_name": s["customer_name"], "song_id": s["song_id"],
                      "refusal_reason": s["refusal_reason"], "created_at": s["created_at"]}
                     for s in reversed(rows) if s["status"] == "refused"],
        "last_sale_at": max((s["created_at"] for s in rows), default=None),
    }
