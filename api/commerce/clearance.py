"""The platforms' side of a draft (CONTRACTS.md, "Clearance"): the brand's account on each platform of the use and a
checklist the label works through with its distributor, so YouTube, Meta and TikTok do not block the brand's video.

Prepared steps only: nothing is ever sent to a platform or a distributor, and no account is ever said to be on a
list unless the label itself marked the step done. Every text stays inside what the platforms' own pages say; each
item names the page its fact comes from."""
from __future__ import annotations

import json
from datetime import datetime

from . import labels, store

ACCOUNT_MAX = 80

NOTE = ("Pași pregătiți pentru casa de discuri și distribuitorul ei. Nimic nu a fost trimis și niciun cont nu a "
        "fost trecut pe vreo listă.")
REQUEST_NOTE = "Text pregătit. Nimic nu a fost trimis."

ALLOWLIST, PROOF = "allowlist", "proof"
MISSING, PREPARED, DONE = "missing_account", "prepared", "done"
MARK_STATUSES = (DONE, PREPARED)  # POST /api/sales/{sale_id}/clearance "status"
MARKED_BY = "label"  # only the label marks a step

STATUS_LABELS = {MISSING: "Brandul nu a dat contul", PREPARED: "Pregătit, de făcut"}
DONE_LABEL = "Marcat ca făcut de casa de discuri, {when}"

_META = {
    "kind": ALLOWLIST,
    "title": "Lista albă Meta",
    "what": ("Pagina și contul brandului se trec pe lista albă a deținătorului de drepturi, ca sunetul să nu fie "
             "oprit automat."),
    "who": "Deținătorul de drepturi, de obicei prin distribuitor",
    "caution": ("Decizia e a deținătorului de drepturi. Meta nu spune public că lista acoperă și reclamele sau "
                "postările promovate: de confirmat cu distribuitorul. Postările de dinainte rămân revendicate."),
    "source": "facebook.com/government-nonprofits/blog/music-for-videos-on-facebook-and-instagram",
}
# The step per account key (labels.ACCOUNT_PLATFORMS). Fixed texts, checked on the platforms' own pages on 12 Dec.
STEPS: dict[str, dict[str, str]] = {
    "youtube": {
        "kind": ALLOWLIST,
        "title": "Lista albă Content ID",
        "what": ("Canalul brandului se adaugă pe lista albă a celui care administrează Content ID pentru catalog. "
                 "De atunci, clipurile urcate pe canal nu mai primesc revendicări automate."),
        "who": "Casa de discuri sau distribuitorul care ține contul de Content ID",
        "caution": ("Lista e pe canal, nu pe piesă și nu pe perioadă: canalul se scoate de pe listă când expiră "
                    "licența. Revendicările de dinainte nu se retrag singure. Dacă și editorul revendică piesa, "
                    "adaugă canalul separat."),
        "source": "support.google.com/youtube/answer/6070344",
    },
    "instagram": _META,
    "facebook": _META,
    "tiktok": {
        "kind": PROOF,
        "title": "Dovada licenței pentru TikTok",
        "what": ("TikTok nu are o listă albă publică. Clipul se urcă cu sunetul inclus, iar brandul răspunde de "
                 "drepturi; licența e dovada."),
        "who": "Brandul, cu licența de la casa de discuri",
        "caution": ("TikTok poate opri sunetul dacă socotește folosirea neautorizată. La campaniile administrate "
                    "cere documentul de autorizare."),
        "source": "ads.tiktok.com/help/article/ad-serving-policy",
    },
}


class ClearanceError(Exception):
    """A mark or a request text the API refuses: `code` (404, 409, 422), `error` and a Romanian `message`."""

    def __init__(self, code: int, error: str, message: str):
        super().__init__(message)
        self.code, self.error, self.message = code, error, message


# ---------- accounts ----------

def account_keys(platforms) -> list[str]:
    """The account keys of a use's platforms (labels.PLATFORM_ACCOUNT_KEYS), in labels.ACCOUNT_PLATFORMS order."""
    wanted = {labels.PLATFORM_ACCOUNT_KEYS.get(p) for p in platforms or [] if isinstance(p, str)}
    return [k for k in labels.ACCOUNT_PLATFORMS if k in wanted]


def clean_accounts(raw, platforms) -> dict[str, str]:
    """What the brand typed per platform, kept only for the platforms of its use: trimmed (inner spaces
    collapsed), at most ACCOUNT_MAX characters; empty values, non-text values and other keys are dropped."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key in account_keys(platforms):
        value = raw.get(key)
        if isinstance(value, str):
            text = " ".join(value.split())[:ACCOUNT_MAX].strip()
            if text:
                out[key] = text
    return out


# ---------- the checklist ----------

def date_ro(d: datetime) -> str:
    return f"{d.day} {labels.MONTHS_RO[d.month - 1]} {d.year}"


def when_ro(at: str | None) -> str:
    """"12 decembrie 2026, 18:40" in the laptop's local time; "" when it does not parse."""
    d = store.parse_time(at)
    if d is None:
        return ""
    local = d.astimezone()
    return f"{date_ro(local)}, {local:%H:%M}"


def _term(sale: dict) -> tuple[datetime, datetime] | None:
    """The draft's term, or None while no draft was issued (waiting, a lead, refused)."""
    if not sale.get("licence_id") or not sale.get("issued_at"):
        return None
    try:
        return store.licence_term(sale)
    except (KeyError, TypeError, ValueError):
        return None


def window(sale: dict) -> dict:
    """{"from", "to"}: the date the draft was issued and that date plus the use's months; nulls while it waits."""
    term = _term(sale)
    if term is None:
        return {"from": None, "to": None}
    start, end = term
    return {"from": start.date().isoformat(), "to": end.date().isoformat()}


def items(sale: dict) -> list[dict]:
    """One item per platform of the use (Instagram and Facebook are two items when both are there)."""
    accounts = sale.get("accounts") if isinstance(sale.get("accounts"), dict) else {}
    marks = sale.get("clearance_marks") if isinstance(sale.get("clearance_marks"), dict) else {}
    out = []
    for key in account_keys((sale.get("use") or {}).get("platforms")):
        step = STEPS[key]
        account = accounts.get(key) or None
        mark = marks.get(key) if isinstance(marks.get(key), dict) else {}
        done_at = None
        if account and mark.get("status") == DONE:
            status, done_at = DONE, mark.get("at")
            status_label = DONE_LABEL.format(when=when_ro(done_at))
        elif account is None and step["kind"] == ALLOWLIST:
            status, status_label = MISSING, STATUS_LABELS[MISSING]
        else:  # TikTok's proof is prepared with or without an account
            status, status_label = PREPARED, STATUS_LABELS[PREPARED]
        out.append({"platform": key, "platform_label": labels.ACCOUNT_PLATFORMS[key], "account": account,
                    "kind": step["kind"], "title": step["title"], "what": step["what"], "who": step["who"],
                    "caution": step["caution"], "status": status, "status_label": status_label,
                    "done_at": done_at, "source": step["source"]})
    return out


def view(sale: dict) -> dict | None:
    """A sale's `clearance`: {"window", "items", "note"}; None for a refused sale."""
    if sale.get("status") == "refused":
        return None
    return {"window": window(sale), "items": items(sale), "note": NOTE}


# ---------- the label marks a step ----------

def _status_label(sale: dict) -> str:
    return labels.STATUSES.get(sale.get("status") or "", sale.get("status") or "")


def mark(sale_id: str, platform: str, status: str) -> dict:
    """The label marks one step done ("done") or takes the mark back ("prepared"). Stored on the sale with the time
    and written to its trail. Only on an issued draft; a step without the brand's account cannot be marked done.
    Raises store.SaleNotFound or ClearanceError (nothing is written then). A mark that changes nothing writes
    nothing."""
    if status not in MARK_STATUSES:
        raise ClearanceError(422, "bad_request", f"Stare necunoscută pentru un pas: {str(status)[:40]}. "
                                                 f"Stări: done, prepared.")
    now = store._now()
    with store._connect(write=True) as conn:
        row = conn.execute("SELECT data FROM sales WHERE sale_id = ?", (sale_id,)).fetchone()
        if row is None:
            raise store.SaleNotFound(sale_id)
        sale = store._load(row["data"])
        if platform not in account_keys((sale.get("use") or {}).get("platforms")):
            raise ClearanceError(404, "unknown_platform",
                                 f"Platforma {str(platform)[:40]} nu este în folosirea cererii {sale_id}.")
        if sale.get("status") != "draft_issued":
            raise ClearanceError(409, "not_issued",
                                 f"Pașii de platformă se marchează doar pe un draft emis. Cererea {sale_id} are "
                                 f"starea: {_status_label(sale)}.")
        label, title = labels.ACCOUNT_PLATFORMS[platform], STEPS[platform]["title"]
        account = (sale.get("accounts") or {}).get(platform)
        marks = dict(sale.get("clearance_marks") or {})
        was_done = (marks.get(platform) or {}).get("status") == DONE
        if status == DONE:
            if not account:
                raise ClearanceError(409, "missing_account",
                                     f"Brandul nu a dat contul de {label}. Pasul nu se poate marca ca făcut fără "
                                     f"cont.")
            if was_done:
                return sale
            marks[platform] = {"status": DONE, "at": now, "by": MARKED_BY}
            event = store._event("clearance_done", now, MARKED_BY, platform=platform, account=account,
                                 text=f"Casa de discuri a marcat ca făcut pasul „{title}” pentru {label} "
                                      f"({account}).")
        else:
            if not was_done:
                return sale
            marks.pop(platform, None)
            event = store._event("clearance_undone", now, MARKED_BY, platform=platform, account=account,
                                 text=f"Casa de discuri a retras marcajul pasului „{title}” pentru {label}.")
        sale["clearance_marks"] = marks
        conn.execute("UPDATE sales SET data = ? WHERE sale_id = ?", (json.dumps(sale, ensure_ascii=False), sale_id))
        store._write_events(conn, sale_id, [event])
    return sale


# ---------- the text for the distributor ----------

def request_text(sale: dict) -> dict:
    """{"text", "note"}: a short Romanian text the label can paste to its distributor, asking for the allowlist
    steps that have an account (TikTok is never in it: nothing is asked of the distributor there). Raises
    ClearanceError 409 unless the draft is issued and at least one allowlist step has an account."""
    sale_id = sale.get("sale_id")
    if sale.get("status") != "draft_issued":
        raise ClearanceError(409, "not_issued", f"Textul se pregătește doar pentru un draft emis. Cererea {sale_id} "
                                                f"are starea: {_status_label(sale)}.")
    asked = {i["platform"]: i for i in items(sale) if i["kind"] == ALLOWLIST and i["account"]}
    term = _term(sale)
    if not asked or term is None:
        raise ClearanceError(409, "no_accounts", "Brandul nu a dat niciun cont pentru o listă albă (YouTube, "
                                                 "Instagram sau Facebook). Nu e nimic de cerut distribuitorului.")
    start, end = term
    artist = (sale.get("artist") or "").strip()
    song = f"„{sale.get('song_title') or sale.get('song_id')}”" + (f", {artist}" if artist else "")
    lines = [
        "Bună ziua,",
        "",
        "Pentru draftul de licență de sincronizare de mai jos, vă rugăm să treceți pe lista albă conturile brandului.",
        "",
        f"Brand: {sale.get('customer_name')}",
        f"Piesa: {song}",
        f"Draft de licență: {sale.get('licence_id')}",
        f"Perioada: {date_ro(start)} – {date_ro(end)}",
        "",
    ]
    if "youtube" in asked:
        lines.append(f"YouTube, canalul {asked['youtube']['account']}: vă rugăm să adăugați canalul pe lista albă "
                     f"Content ID și să îl scoateți de pe listă pe {date_ro(end)}, la sfârșitul perioadei.")
    meta = []
    if "instagram" in asked:
        meta.append(f"contul de Instagram {asked['instagram']['account']}")
    if "facebook" in asked:
        meta.append(f"pagina de Facebook {asked['facebook']['account']}")
    if meta:
        pronoun = "le" if len(meta) == 2 else ("îl" if "instagram" in asked else "o")
        lines.append(f"Meta, {' și '.join(meta)}: vă rugăm să {pronoun} adăugați pe lista albă, ca sunetul piesei "
                     f"să nu fie oprit automat, și să ne spuneți dacă lista acoperă și postările promovate și "
                     f"reclamele.")
    lines += ["", "Mulțumim."]
    return {"text": "\n".join(lines), "note": REQUEST_NOTE}
