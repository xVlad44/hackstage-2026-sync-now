"""Commerce routes: catalogue, form options, example quotes, sales, the console summary, the draft licence page
and its QR. `main.py` includes `router` (no prefix)."""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from typing import Any

import segno
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from api import accounts
from api.commerce import clearance, controls, credits, labels, pricing, rules, store
from api.commerce import handoff as handoff_policy
from api.commerce.catalogue import get_song, load_catalogue
from api.commerce.public_base import public_base
from api.jobs import lite_url

router = APIRouter(tags=["commerce"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))


class UseIn(BaseModel):
    platforms: list[str] | None = None
    paid: bool | None = None
    territory: str | None = None
    videos: int | None = None
    months: int | None = None
    mode: str | None = None
    artist_appears: bool | None = None  # the artist appears in the campaign: always handed to the label's team
    paid_budget: str | None = None  # paid media budget tier (GET /api/options "paid_budgets"); read only when paid


class QuoteIn(BaseModel):
    customer_kind: str | None = None  # ignored when account_id is sent: the account's kind is used
    song_id: str
    use: UseIn = Field(default_factory=UseIn)
    account_id: str | None = None  # a demo account (GET /api/accounts): the customer's identity
    category: str | None = None  # with it, the quote answers outcome_preview (what the request would do now)


class SaleIn(QuoteIn):
    customer_name: str | None = None  # ignored when account_id is sent: the account's name is used
    category: str  # required for a sale
    video_path: str | None = None
    flow_started_at: Any = None  # ISO 8601 from the phone; stored as null when it does not parse or is out of range
    quoted_total: Any = None  # the example total the phone showed; 409 price_changed when the price is now different
    # The brand's account per platform of the use: {"instagram", "facebook", "youtube", "tiktok"} (clearance.py)
    accounts: Any = None


class SongRulesIn(BaseModel):
    categories: dict[str, str] | None = None
    price_base: Any = None  # whole EUR, or null for the grid; validated by pricing.check_artist_price


class AllRulesIn(BaseModel):
    categories: dict[str, str]
    artist: str | None = None


class BrandIn(BaseModel):
    account_id: str | None = None  # the account (GET /api/accounts) the row is about
    artist: str | None = None  # a name credited in the catalogue
    status: str  # approved, blocked, none
    by: str = "label"  # who validates or blocks: "label" or "artist"
    brand: str | None = None  # legacy rows only: {brand, status: "none", scope} removes one
    scope: str | None = None


class DecisionIn(BaseModel):
    decision: str
    remember_brand: bool = False
    by: str = "label"  # who decides: "label" (in the artist's name) or "artist"
    artist: str | None = None  # which credited artist the remembered brand row is for (default: the first)


class RevokeIn(BaseModel):
    by: str = "label"


class ClearanceIn(BaseModel):
    platform: str  # youtube, instagram, facebook, tiktok (labels.ACCOUNT_PLATFORMS)
    status: str  # done, or prepared to take the mark back


def _song_or_404(song_id: str) -> dict:
    song = get_song(song_id)
    if song is None:
        raise HTTPException(404, detail={"error": "unknown_song", "message": f"Piesa {song_id} nu este în catalog."})
    return song


def _bad(err: ValueError) -> HTTPException:
    return HTTPException(422, detail={"error": "bad_request", "message": str(err)})


def _account(account_id: str | None) -> dict | None:
    """The demo account for this id; None when no id was sent; 422 for an unknown id."""
    if account_id is None or not str(account_id).strip():
        return None
    found = accounts.find_account(str(account_id).strip())
    if found is None:
        raise HTTPException(422, detail={"error": "unknown_account",
                                         "message": f"Contul „{accounts._short(account_id)}” nu "
                                                    f"există. Alege un cont din listă."})
    return found


def _sale_or_404(sale_id: str) -> dict:
    sale = store.get_sale(sale_id)
    if sale is None:
        raise HTTPException(404, detail={"error": "unknown_sale", "message": f"Cererea {sale_id} nu există."})
    return sale


@router.get("/api/catalogue")
def catalogue() -> dict:
    return {"songs": load_catalogue()}


@router.get("/api/options")
def options() -> dict:
    policy = handoff_policy.load_policy()
    return {
        "customer_kinds": [{"id": k, **v} for k, v in labels.CUSTOMER_KINDS.items()],
        "categories": labels.category_options(),  # {"id", "label", "group", "sensitive"}, group by group, other last
        "category_groups": labels.group_options(),
        "platforms": [{"id": k, "label": v} for k, v in labels.PLATFORMS.items()],
        "territories": [{"id": k, "label": v} for k, v in labels.TERRITORIES.items()],
        "videos": list(range(pricing.VIDEOS_MIN, (handoff_policy.limit("videos_over_max", policy) or
                                                  pricing.VIDEOS_MAX) + 1)),
        "months": list(pricing.MONTHS_OPTIONS),
        "paid": [{"id": False, "label": "Organic"}, {"id": True, "label": "Promovare plătită"}],
        "modes": [{"id": k, "label": v} for k, v in labels.MODES.items()],
        "defaults": {**pricing.DEFAULT_USE, "paid_budget": handoff_policy.DEFAULT_BUDGET},
        "currency": pricing.CURRENCY,
        "paid_budgets": handoff_policy.paid_budgets(),
        "handoff_policy": handoff_policy.public(policy),
    }


@router.post("/api/quote")
def quote(body: QuoteIn) -> dict:
    """An example price; `handoff.required` says the request is above the self-service threshold (an example)."""
    song = _song_or_404(body.song_id)
    account = _account(body.account_id)
    kind = account["customer_kind"] if account else body.customer_kind
    category = (body.category or "").strip() or None
    if category is not None and category not in labels.CATEGORIES:
        raise HTTPException(422, detail={"error": "bad_request", "message": f"Categorie necunoscută: {category}."})
    try:
        q = pricing.quote(kind or "", song, body.use.model_dump(exclude_none=True))
    except pricing.QuoteError as err:
        raise _bad(err) from None
    preview = None
    if category is not None:  # the same evaluation the sale makes, creating nothing
        preview = store.outcome_preview(store.evaluate_request(song, category, q,
                                                               account["account_id"] if account else None))
    return {**q, "account_id": account["account_id"] if account else None, "category": category,
            "outcome_preview": preview, "split": rules.split(song), "split_note": labels.SPLIT_NOTE}


def rule_now(sale: dict, songs: dict[str, dict] | None = None) -> str | None:
    """The song's mode for the sale's category as it is now ("auto", "approval", "refused"); None when the song is
    no longer in the catalogue."""
    song = (songs or {}).get(sale.get("song_id")) if songs is not None else get_song(sale.get("song_id") or "")
    if song is None:
        return None
    return (song["rules"].get("categories") or {}).get(sale.get("category") or "")


def _view(sale: dict, songs: dict[str, dict] | None = None) -> dict:
    """A sale as the API shows it: `rule_now` on a waiting sale (the rule may have changed since the request came
    in), null on every other; `split_note` beside the split (a sale saved earlier keeps its three-part split);
    `clearance`, the platforms' checklist (null for a refused sale)."""
    return {**sale, "rule_now": rule_now(sale, songs) if sale.get("status") == "pending_approval" else None,
            "split_note": labels.SPLIT_NOTE, "clearance": clearance.view(sale),
            "video_lite_url": lite_url(sale.get("video_path"))}  # the montage's light copy, null when none


def _one(sale: dict) -> dict:
    return store.with_events(_view(sale))


@router.post("/api/sales")
def create_sale(body: SaleIn) -> dict:
    song = _song_or_404(body.song_id)
    account = _account(body.account_id)
    try:
        sale = store.create_sale(customer_kind=body.customer_kind, customer_name=body.customer_name,
                                 category=body.category, song=song,
                                 use=body.use.model_dump(exclude_none=True), video_path=body.video_path,
                                 flow_started_at=body.flow_started_at, quoted_total=body.quoted_total,
                                 account=account, accounts=body.accounts)
    except pricing.QuoteError as err:
        raise _bad(err) from None
    except store.PriceChanged as err:
        new = err.quote
        raise HTTPException(409, detail={
            "error": "price_changed",
            "message": f"Prețul s-a schimbat între timp. Prețul nou este {pricing.eur(new['amount'])}. "
                       f"Verifică-l și cere din nou draftul de licență.",
            "quote": new}) from None
    return _one(sale)


@router.get("/api/sales")
def list_sales(limit: int = Query(200, ge=1, le=1000), status: str | None = None,
               artist: str | None = None) -> list[dict]:
    """Newest first. `status` filters by status, `artist` by a whole name in the song's credit."""
    if status is not None and status not in labels.STATUSES:
        raise HTTPException(422, detail={"error": "bad_request", "message": f"Stare necunoscută: {status}. "
                                         f"Stări: {', '.join(labels.STATUSES)}."})
    songs = {s["song_id"]: s for s in load_catalogue()}
    rows = store.list_sales(limit, status=status)
    if artist and artist.strip():
        rows = [r for r in rows
                if credits.credit_matches(artist, (songs.get(r.get("song_id")) or {}).get("artist", r.get("artist")))]
    return [_view(r, songs) for r in rows]


@router.get("/api/sales/{sale_id}")
def get_sale(sale_id: str) -> dict:
    return _one(_sale_or_404(sale_id))


@router.post("/api/sales/{sale_id}/decision")
def decide_sale(sale_id: str, body: DecisionIn) -> dict:
    """The label (in the artist's name) or the artist approves or refuses a waiting request. An approval is
    re-checked now: 409 rule_now_refused when the song's rule for the category is now "Niciodată", 409
    brand_blocked when the brand is blocked for this song or for every song."""
    if body.decision not in ("approve", "refuse"):
        raise HTTPException(422, detail={"error": "bad_request",
                                         "message": f"Decizie necunoscută: {body.decision}. Decizii: approve, refuse."})
    if body.by not in labels.DECIDERS:
        raise HTTPException(422, detail={"error": "bad_request",
                                         "message": f"Cine decide: {', '.join(labels.DECIDERS)}, nu {body.by}."})
    approve = body.decision == "approve"
    current = _sale_or_404(sale_id)
    credited = credits.credit_names(current.get("artist"))
    artist = None
    if body.artist is not None and body.artist.strip():
        artist = next((n for n in credited if credits.name_key(n) == credits.name_key(body.artist)), None)
        if artist is None:
            raise HTTPException(422, detail={
                "error": "bad_request",
                "message": f"„{accounts._short(body.artist)}” nu este artist al piesei. Artiștii piesei: "
                           f"{', '.join(credited) or 'niciunul'}."})
    if approve and current.get("status") == "pending_approval" and rule_now(current) == rules.REFUSED:
        category = labels.lower_first(current.get("category_label")
                                      or labels.category_label(current.get("category") or ""))
        title = current.get("song_title") or current.get("song_id")
        raise HTTPException(409, detail={
            "error": "rule_now_refused",
            "message": f"Categoria {category} este acum pe „Niciodată” la piesa {title}. Cererea nu mai poate fi "
                       f"aprobată; o poți refuza."})
    try:
        # With remember_brand the brand is stored in the same transaction as the decision and its trail step.
        sale = store.decide_sale(sale_id, approve, remember_brand=body.remember_brand, by=body.by, artist=artist)
    except store.SaleNotFound:
        raise HTTPException(404, detail={"error": "unknown_sale",
                                         "message": f"Cererea {sale_id} nu există."}) from None
    except store.NotWaiting as err:
        raise HTTPException(409, detail={"error": "not_waiting",
                                         "message": f"Cererea {sale_id} nu așteaptă o decizie "
                                                    f"(stare: {labels.STATUSES.get(str(err), str(err))})."}) from None
    except store.BrandBlocked as err:
        raise HTTPException(409, detail={
            "error": "brand_blocked",
            "message": f"Brandul {err.row.get('brand')} e blocat pentru piesele lui {err.row.get('artist')}. Cererea "
                       f"nu poate fi aprobată; o poți refuza sau poți scoate blocarea din „Branduri validate și "
                       f"blocate”."}) from None
    except controls.ControlError as err:
        raise _bad(err) from None
    return _one(sale)


def _clearance_fail(err: clearance.ClearanceError) -> HTTPException:
    return HTTPException(err.code, detail={"error": err.error, "message": err.message})


@router.post("/api/sales/{sale_id}/clearance")
def mark_clearance(sale_id: str, body: ClearanceIn) -> dict:
    """The label marks one platform step done ("done") or takes the mark back ("prepared"). Nothing is sent to a
    platform or a distributor. 404 for an unknown sale or a platform not in its use; 409 when the draft is not
    issued or the step has no account; 422 for another status."""
    try:
        sale = clearance.mark(sale_id, body.platform, body.status)
    except store.SaleNotFound:
        raise HTTPException(404, detail={"error": "unknown_sale",
                                         "message": f"Cererea {sale_id} nu există."}) from None
    except clearance.ClearanceError as err:
        raise _clearance_fail(err) from None
    return _one(sale)


@router.get("/api/sales/{sale_id}/clearance/request")
def clearance_request(sale_id: str) -> dict:
    """A text the label can paste to its distributor for the allowlist steps; nothing is sent."""
    try:
        return clearance.request_text(_sale_or_404(sale_id))
    except clearance.ClearanceError as err:
        raise _clearance_fail(err) from None


@router.post("/api/sales/{sale_id}/revoke")
def revoke_sale(sale_id: str, body: RevokeIn | None = None) -> dict:
    """Withdraw an issued draft. Its licence page then says "Draft retras de casa de discuri"."""
    by = (body.by if body else "label") or "label"
    if by not in store.REVOKE_BY:
        raise HTTPException(422, detail={"error": "bad_request",
                                         "message": f"Cine retrage draftul: {', '.join(store.REVOKE_BY)}, nu {by}."})
    try:
        sale = store.revoke_sale(sale_id, by=by)
    except store.SaleNotFound:
        raise HTTPException(404, detail={"error": "unknown_sale",
                                         "message": f"Cererea {sale_id} nu există."}) from None
    except store.NotRevocable as err:
        raise HTTPException(409, detail={"error": "not_revocable",
                                         "message": f"Doar un draft emis se poate retrage. Cererea {sale_id} are "
                                                    f"starea: {labels.STATUSES.get(str(err), str(err))}."}) from None
    return _one(sale)


# ---------- artist controls (docs/artist-controls-api.md) ----------

def _rules_entry(song: dict) -> dict:
    return {"song_id": song["song_id"], "title": song["title"], "artist": song["artist"], "rights": song["rights"],
            "categories": song["rules"]["categories"], "price": song["price"]}


def _check_categories(categories: dict) -> dict[str, str]:
    try:
        return controls.check_categories(categories)
    except controls.ControlError as err:
        raise _bad(err) from None


def _songs_for(artist: str | None) -> list[dict]:
    """Every song, or with `artist` the songs whose credit names that artist (whole names; credits.py)."""
    songs = load_catalogue()
    if artist is None or not artist.strip():
        return songs
    return [s for s in songs if credits.credit_matches(artist, s["artist"])]


@router.get("/api/rules")
def get_rules(artist: str | None = None) -> dict:
    """Modes and prices per song, and the brand entries. With `artist`: that artist's songs, and the brand entries
    for those songs or for every song."""
    songs = _songs_for(artist)
    return {
        "example": True,
        "categories": [{"id": k, "label": v[0], "group": labels.category_group(k)}
                       for k, v in labels.CATEGORIES.items()],
        "modes": [{"id": k, "label": v} for k, v in controls.MODES.items()],
        "songs": [_rules_entry(s) for s in songs],
        "brands": controls.list_brands(artist),
    }


@router.put("/api/rules/{song_id}")
def put_song_rules(song_id: str, body: SongRulesIn) -> dict:
    """Modes for some industries, the artist's price, or both. Everything is checked before anything is stored."""
    _song_or_404(song_id)
    has_price = "price_base" in body.model_fields_set
    categories = _check_categories(body.categories) if body.categories or not has_price else None
    try:
        price = pricing.check_artist_price(body.price_base) if has_price else None
    except pricing.QuoteError as err:
        raise _bad(err) from None
    if categories:
        controls.set_modes([song_id], categories)
    if has_price:
        controls.set_price(song_id, price)
    return _rules_entry(_song_or_404(song_id))


@router.put("/api/rules")
def put_all_rules(body: AllRulesIn) -> dict:
    categories = _check_categories(body.categories)
    songs = _songs_for(body.artist)  # whole names in the credit: "Ana" never changes "Diana"
    if songs:
        controls.set_modes([s["song_id"] for s in songs], categories)
    return {"changed": len(songs)}


@router.put("/api/brands")
def put_brand(body: BrandIn) -> dict:
    """Validate or block an account for every song of one artist, or remove that row ("none"). The old body
    {brand, status: "none", scope} still removes a legacy row."""
    if body.account_id is None and body.brand is not None:  # a legacy row: removal only
        if body.status != controls.NONE:
            raise HTTPException(422, detail={
                "error": "bad_request",
                "message": "Un brand se validează sau se blochează pentru un cont și un artist: trimite account_id "
                           "și artist. Cu brand și scope se poate doar șterge o intrare veche (status none)."})
        try:
            controls.remove_legacy(body.brand, (body.scope or controls.SCOPE_ALL).strip() or controls.SCOPE_ALL)
        except controls.ControlError as err:
            raise _bad(err) from None
        return {"brands": controls.list_brands()}
    account = _account(body.account_id)
    if account is None:
        raise HTTPException(422, detail={"error": "bad_request",
                                         "message": "Alege contul brandului (account_id)."})
    wanted = credits.name_key(body.artist or "")
    artist = next((n for n in controls.credited_artists() if credits.name_key(n) == wanted), None) if wanted else None
    if artist is None:
        raise HTTPException(422, detail={"error": "bad_request",
                                         "message": f"Artistul „{accounts._short(body.artist or '')}” nu este în "
                                                    f"catalog."})
    try:
        controls.set_brand_row(account["account_id"], account["name"], artist, body.status, by=body.by)
    except controls.ControlError as err:
        raise _bad(err) from None
    return {"brands": controls.list_brands()}


@router.get("/api/summary")
def summary() -> dict:
    return store.summary({s["song_id"]: s["title"] for s in load_catalogue()})


def _date_ro(d: datetime) -> str:
    return f"{d.day} {labels.MONTHS_RO[d.month - 1]} {d.year}"


def _pct(share: float) -> str:
    text = f"{share * 100:.1f}".rstrip("0").rstrip(".")
    return text.replace(".", ",") + "%"


def _how_issued(sale: dict, category_label: str) -> str:
    """One line for the licence page: issued automatically, after a person's approval (the artist's, or the
    label's in the artist's name), or because the brand is validated. Sales stored before decisions existed were
    all issued automatically."""
    decision = sale.get("decision") or {"by": "rules", "rule": "auto"}
    by, rule, cat = decision.get("by"), decision.get("rule"), labels.lower_first(category_label)
    if by in labels.DECIDERS:
        who = rules.ACTOR[by]
        if rule == "rights":
            return (f"Cum a fost emis: aprobată de {who} pentru această cerere; "
                    f"drepturile piesei rămân de verificat.")
        agreement = ("după acordul artistului" if by == "artist"
                     else "după acordul dat de casa de discuri în numele artistului")
        if rule == "rights_approval":
            return (f"Cum a fost emis: {agreement} pentru categoria {cat}, doar pentru această cerere; "
                    f"drepturile piesei rămân de verificat.")
        return f"Cum a fost emis: {agreement}, pentru categoria {cat}."
    if rule == "brand_approved":
        return (f"Cum a fost emis: pe loc, pentru că {store.brand_issued_phrase(sale)}; "
                f"categoria {cat} cere altfel acordul artistului.")
    return f"Cum a fost emis: automat, categoria {cat} este pe „Automat” la această piesă."


# The rights of the song, as the licence page says them ("Drepturile piesei: verificate").
RIGHTS_WORDS = {"clear": "verificate", "to_check": "de verificat", "excluded": "scoasă din catalog"}
# The sentence under the price, from where the price comes from. Always followed by "Nu s-a plătit nimic."
PRICE_NOTES = {"artist": "Preț calculat pornind de la prețul stabilit de artist.",
               "grid": "Preț calculat din grila de prețuri."}


# The draft's term and status live in the store, so /api/detect can tell an active draft from an expired one.
_term = store.licence_term
_licence_status = store.licence_status


def _paid_label(use: dict) -> str:
    """"Organic", or "Promovare plătită, buget până la 1.000 EUR" (the budget tier of a paid use)."""
    if not use.get("paid"):
        return labels.PAID[False]
    tier = handoff_policy.budget_label(use.get("paid_budget") or handoff_policy.DEFAULT_BUDGET) or ""
    return f"{labels.PAID[True]}, buget {tier[:1].lower()}{tier[1:]}"


def _split_amounts(amount: int, split: dict[str, float]) -> list[int]:
    """Each part's whole EUR, in the split's order: the first parts rounded half up, the last part the rest, so
    the parts always add up to the price (295 EUR at 50/50: 148 + 147, never 148 + 148)."""
    shares = list(split.values())
    out = [int(amount * v + 0.5) for v in shares[:-1]]
    return out + [amount - sum(out)] if shares else []


def _licence_context(sale: dict, request: Request) -> dict[str, Any]:
    use = sale["use"]
    start, end = _term(sale)
    amount = sale["price"]["amount"]
    split_rows = [{"label": labels.split_part_label(k), "pct": _pct(v), "amount": pricing.eur(part)}
                  for (k, v), part in zip(sale["split"].items(), _split_amounts(int(amount), sale["split"]))]
    applied = sale.get("rules_applied") or {}
    refused_labels = applied.get("refused_labels") or []
    rules_rows = []
    if refused_labels:
        refused_text = ', '.join(labels.lower_first(lbl) for lbl in refused_labels)
        rules_rows.append(f"Artistul nu acceptă: {refused_text}.")
    else:
        rules_rows.append("Artistul nu a exclus nicio categorie.")
    approval_labels = applied.get("approval_labels") or []
    if approval_labels:
        approval_text = ', '.join(labels.lower_first(lbl) for lbl in approval_labels)
        rules_rows.append(f"Doar cu acordul artistului: {approval_text}.")
    category_label = sale.get("category_label") or labels.category_label(sale["category"])
    rules_rows.append(f"Categoria cerută, {labels.lower_first(category_label)}, nu este pe lista refuzată.")
    rules_rows.append(_how_issued(sale, category_label))
    if "artist" in (sale.get("split") or {}):  # a sale saved before the two-part split
        rules_rows.append(f"Cota artistului: {_pct(float(sale['split']['artist']))}.")
    if sale.get("price_source") == "artist" and sale.get("artist_price"):
        rules_rows.append(f"Preț de pornire stabilit de artist: {pricing.eur(int(sale['artist_price']))} "
                          f"pentru un brand local.")
    rights = applied.get("rights", "clear")
    rules_rows.append(f"Drepturile piesei: {RIGHTS_WORDS.get(rights, labels.RIGHTS.get(rights, rights).lower())}.")
    if sale.get("credit_text"):
        rules_rows.append("Ofertă de lansare: postarea poartă creditul de mai jos.")
    return {
        "s": sale,
        "kind_label": labels.kind_label(sale["customer_kind"]),
        "category_label": sale.get("category_label") or labels.category_label(sale["category"]),
        "platforms": ", ".join(labels.PLATFORMS.get(p, p) for p in use["platforms"]),
        "paid_label": _paid_label(use),
        "territory": labels.TERRITORIES.get(use["territory"], use["territory"]),
        "videos_label": pricing.videos_label(int(use["videos"])),
        "months_label": pricing.months_label(int(use["months"])),
        "mode_label": labels.MODES.get(use.get("mode", "standard"), "").lower(),
        "price_note": PRICE_NOTES.get(sale.get("price_source") or "grid", PRICE_NOTES["grid"]),
        "revoked_line": _licence_status(sale)["label"] if sale.get("status") == "revoked" else None,
        "issued": _date_ro(start),
        "term": f"{_date_ro(start)} – {_date_ro(end)}",
        "price": pricing.eur(amount) if amount else "Gratuit",
        "split_rows": split_rows,
        "split_note": labels.SPLIT_NOTE,
        "clearance": clearance.view(sale),
        "rules_rows": rules_rows,
        "qr_url": f"/api/licences/{sale['licence_id']}/qr.svg",
        "page_url": _absolute_licence_url(request, sale["licence_id"]),
        "licence_status": _licence_status(sale),
    }


def _absolute_licence_url(request: Request, licence_id: str) -> str:
    """The licence page's address as a phone can open it (SYNC_NOW_PUBLIC_BASE, else the LAN address when the
    request came from the laptop itself): the QR code and the printed link use it."""
    return public_base(str(request.base_url)) + f"/licence/{licence_id}"


@router.get("/api/public-base")
def get_public_base(request: Request) -> dict:
    """The base address QR codes point at, for screens that show one ({"base": "http://192.168.1.20:8000"})."""
    return {"base": public_base(str(request.base_url))}


@router.get("/licence/{licence_id}", response_class=HTMLResponse)
def licence_page(request: Request, licence_id: str) -> HTMLResponse:
    sale = store.get_by_licence(licence_id)
    if sale is None:
        return templates.TemplateResponse(request, "licence_missing.html", {"licence_id": licence_id},
                                          status_code=404)
    return templates.TemplateResponse(request, "licence.html", _licence_context(sale, request))


@router.get("/api/licences/{licence_id}/status")
def licence_status(licence_id: str) -> dict:
    """Whether a draft is still active: the licence page asks this every few seconds."""
    sale = store.get_by_licence(licence_id)
    if sale is None:
        raise HTTPException(404, detail={"error": "unknown_licence",
                                         "message": f"Nu există un draft cu codul {licence_id}."})
    return _licence_status(sale)


@router.get("/api/licences/{licence_id}/qr.svg")
def licence_qr(request: Request, licence_id: str) -> Response:
    if store.get_by_licence(licence_id) is None:
        raise HTTPException(404, detail={"error": "unknown_licence",
                                         "message": f"Nu există un draft cu codul {licence_id}."})
    url = _absolute_licence_url(request, licence_id)
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=8, border=2, dark="#141614", light="#ffffff",
                                    xmldecl=False, title=url)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})
