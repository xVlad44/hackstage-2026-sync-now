"""Sales (shape 5) in SQLite at data/sales.db. A short-lived connection per call plus a process lock and
BEGIN IMMEDIATE, so several request threads (and the seed script in another process) can write safely."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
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
"""


class SaleNotFound(LookupError):
    pass


class NotWaiting(RuntimeError):
    """A decision on a sale that is not pending_approval."""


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


def create_sale(*, customer_kind: str, customer_name: str, category: str, song: dict, use: dict | None,
                video_path: str | None = None, created_at: str | None = None) -> dict:
    """Apply the rules, price the use and store the sale. Raises pricing.QuoteError on a bad request."""
    if category not in labels.CATEGORIES:
        raise pricing.QuoteError(f"Categorie necunoscută: {category}.")
    name = " ".join((customer_name or "").split())[:80]
    if not name:
        raise pricing.QuoteError("Scrie numele brandului.")
    q = pricing.quote(customer_kind, song, use)
    from . import controls  # controls imports this module
    d = rules.decide(song, category, controls.brand_status(name, song["song_id"]))
    status, reason = d["status"], d["refusal_reason"]
    created = created_at or _now()

    with _connect(write=True) as conn:
        next_id = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM sales").fetchone()[0]
        licence_id = None
        if status == "draft_issued":
            licence_id = _next_licence_id(conn, created)
        sale = {
            "sale_id": f"s_{next_id:03d}",
            "licence_id": licence_id,
            "created_at": created,
            "customer_kind": customer_kind,
            "customer_name": name,
            "category": category,
            "song_id": song["song_id"],
            "use": q["use"],
            "price": q["price"],
            "split": rules.split(song),
            "status": status,
            "refusal_reason": reason,
            "video_path": video_path,
            "pending_reason": d["pending_reason"],
            "decision": {"by": "rules", "rule": d["rule"], "at": created},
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
                "category_mode": (song["rules"].get("categories") or {}).get(category),
                "artist_share": song["rules"]["artist_share"],
                "rights": song["rights"],
            },
            "price_source": q.get("price_source", "grid"),
            "artist_price": (song.get("price") or {}).get("base") if q.get("price_source") == "artist" else None,
        }
        conn.execute(
            "INSERT INTO sales (id, sale_id, licence_id, created_at, customer_kind, song_id, status, amount, data) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (next_id, sale["sale_id"], licence_id, created, customer_kind, song["song_id"], status,
             q["amount"], json.dumps(sale, ensure_ascii=False)),
        )
    return sale


def _next_licence_id(conn: sqlite3.Connection, at: str) -> str:
    """The next draft number. Only issued drafts take one, so numbers stay consecutive and increasing."""
    issued = conn.execute("SELECT COUNT(*) FROM sales WHERE licence_id IS NOT NULL").fetchone()[0]
    return f"SN-{at[:4]}-{issued + 1:04d}"


def _load(data: str) -> dict:
    """A stored sale, with the fields added later filled for rows written before them."""
    sale = json.loads(data)
    sale.setdefault("pending_reason", None)
    sale.setdefault("decision", None)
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


def decide_sale(sale_id: str, approve: bool) -> dict:
    """The console's decision on a waiting sale. Approving issues the next draft number; refusing stores the
    reason. Raises SaleNotFound or NotWaiting."""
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
        })
        conn.execute("UPDATE sales SET licence_id = ?, status = ?, data = ? WHERE sale_id = ?",
                     (licence_id, status, json.dumps(sale, ensure_ascii=False), sale_id))
    return sale


def count() -> int:
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]


def reset() -> None:
    with _connect(write=True) as conn:
        conn.execute("DELETE FROM sales")


def summary(titles: dict[str, str] | None = None) -> dict:
    """What the console's header and charts need. Only issued drafts count towards the example total."""
    titles = titles or {}
    with _connect() as conn:
        rows = [_load(r["data"]) for r in conn.execute("SELECT data FROM sales ORDER BY id")]

    counts = {"total": len(rows), "draft_issued": 0, "refused": 0, "pending_approval": 0}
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
        "example_total": {"amount": total, "currency": pricing.CURRENCY, "example": True},
        "split_amounts": {k: round(v, 2) for k, v in split_amounts.items()},
        "by_customer_kind": list(by_kind.values()),
        "by_song": sorted(by_song.values(), key=lambda b: (-b["count"], b["song_id"])),
        "refusals": [{"sale_id": s["sale_id"], "customer_name": s["customer_name"], "song_id": s["song_id"],
                      "refusal_reason": s["refusal_reason"], "created_at": s["created_at"]}
                     for s in reversed(rows) if s["status"] == "refused"],
        "last_sale_at": max((s["created_at"] for s in rows), default=None),
    }
