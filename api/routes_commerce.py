"""Commerce routes: catalogue, form options, example quotes, sales, the console summary, the draft licence page
and its QR. `main.py` includes `router` (no prefix)."""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import segno
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from api.commerce import controls, labels, pricing, store
from api.commerce.catalogue import get_song, load_catalogue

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


class QuoteIn(BaseModel):
    customer_kind: str
    song_id: str
    use: UseIn = Field(default_factory=UseIn)


class SaleIn(QuoteIn):
    customer_name: str
    category: str
    video_path: str | None = None
    flow_started_at: Any = None  # ISO 8601 from the phone; stored as null when it does not parse or is out of range


class SongRulesIn(BaseModel):
    categories: dict[str, str] | None = None
    price_base: Any = None  # whole EUR, or null for the grid; validated by pricing.check_artist_price


class AllRulesIn(BaseModel):
    categories: dict[str, str]
    artist: str | None = None


class BrandIn(BaseModel):
    brand: str
    status: str
    scope: str = controls.SCOPE_ALL


class DecisionIn(BaseModel):
    decision: str
    remember_brand: bool = False


class RevokeIn(BaseModel):
    by: str = "label"


def _song_or_404(song_id: str) -> dict:
    song = get_song(song_id)
    if song is None:
        raise HTTPException(404, detail={"error": "unknown_song", "message": f"Piesa {song_id} nu este în catalog."})
    return song


def _bad(err: ValueError) -> HTTPException:
    return HTTPException(422, detail={"error": "bad_request", "message": str(err)})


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
    return {
        "customer_kinds": [{"id": k, **v} for k, v in labels.CUSTOMER_KINDS.items()],
        "categories": [{"id": k, "label": v[0]} for k, v in labels.CATEGORIES.items()],
        "platforms": [{"id": k, "label": v} for k, v in labels.PLATFORMS.items()],
        "territories": [{"id": k, "label": v} for k, v in labels.TERRITORIES.items()],
        "videos": list(range(pricing.VIDEOS_MIN, pricing.VIDEOS_MAX + 1)),
        "months": [1, 3, 6, 12],
        "paid": [{"id": False, "label": "Organic"}, {"id": True, "label": "Promovare plătită"}],
        "modes": [{"id": k, "label": v} for k, v in labels.MODES.items()],
        "defaults": pricing.DEFAULT_USE,
        "currency": pricing.CURRENCY,
    }


@router.post("/api/quote")
def quote(body: QuoteIn) -> dict:
    """An example price; `handoff.required` says the request is above the self-service threshold (an example)."""
    song = _song_or_404(body.song_id)
    try:
        return pricing.quote(body.customer_kind, song, body.use.model_dump(exclude_none=True))
    except pricing.QuoteError as err:
        raise _bad(err) from None


@router.post("/api/sales")
def create_sale(body: SaleIn) -> dict:
    song = _song_or_404(body.song_id)
    try:
        sale = store.create_sale(customer_kind=body.customer_kind, customer_name=body.customer_name,
                                 category=body.category, song=song,
                                 use=body.use.model_dump(exclude_none=True), video_path=body.video_path,
                                 flow_started_at=body.flow_started_at)
    except pricing.QuoteError as err:
        raise _bad(err) from None
    return store.with_events(sale)


@router.get("/api/sales")
def list_sales(limit: int = Query(200, ge=1, le=1000), status: str | None = None) -> list[dict]:
    if status is not None and status not in labels.STATUSES:
        raise HTTPException(422, detail={"error": "bad_request", "message": f"Stare necunoscută: {status}. "
                                         f"Stări: {', '.join(labels.STATUSES)}."})
    return store.list_sales(limit, status=status)


@router.get("/api/sales/{sale_id}")
def get_sale(sale_id: str) -> dict:
    return store.with_events(_sale_or_404(sale_id))


@router.post("/api/sales/{sale_id}/decision")
def decide_sale(sale_id: str, body: DecisionIn) -> dict:
    if body.decision not in ("approve", "refuse"):
        raise HTTPException(422, detail={"error": "bad_request",
                                         "message": f"Decizie necunoscută: {body.decision}. Decizii: approve, refuse."})
    approve = body.decision == "approve"
    try:
        sale = store.decide_sale(sale_id, approve, remember_brand=body.remember_brand)
    except store.SaleNotFound:
        raise HTTPException(404, detail={"error": "unknown_sale",
                                         "message": f"Cererea {sale_id} nu există."}) from None
    except store.NotWaiting as err:
        raise HTTPException(409, detail={"error": "not_waiting",
                                         "message": f"Cererea {sale_id} nu așteaptă o decizie "
                                                    f"(stare: {labels.STATUSES.get(str(err), str(err))})."}) from None
    if body.remember_brand:
        controls.set_brand(sale["customer_name"], controls.APPROVED if approve else controls.BLOCKED,
                           scope=sale["song_id"])
    return store.with_events(sale)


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
    return store.with_events(sale)


# ---------- artist controls (docs/artist-controls-api.md) ----------

def _rules_entry(song: dict) -> dict:
    return {"song_id": song["song_id"], "title": song["title"], "artist": song["artist"], "rights": song["rights"],
            "categories": song["rules"]["categories"], "price": song["price"]}


def _check_categories(categories: dict) -> dict[str, str]:
    try:
        return controls.check_categories(categories)
    except controls.ControlError as err:
        raise _bad(err) from None


@router.get("/api/rules")
def get_rules() -> dict:
    return {
        "example": True,
        "categories": [{"id": k, "label": v[0]} for k, v in labels.CATEGORIES.items()],
        "modes": [{"id": k, "label": v} for k, v in controls.MODES.items()],
        "songs": [_rules_entry(s) for s in load_catalogue()],
        "brands": controls.list_brands(),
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
    needle = controls.brand_key(body.artist or "")
    songs = [s for s in load_catalogue() if not needle or needle in controls.brand_key(s["artist"])]
    if songs:
        controls.set_modes([s["song_id"] for s in songs], categories)
    return {"changed": len(songs)}


@router.put("/api/brands")
def put_brand(body: BrandIn) -> dict:
    scope = (body.scope or controls.SCOPE_ALL).strip() or controls.SCOPE_ALL
    if scope != controls.SCOPE_ALL:
        _song_or_404(scope)
    try:
        controls.set_brand(body.brand, body.status, scope)
    except controls.ControlError as err:
        raise _bad(err) from None
    return {"brands": controls.list_brands()}


@router.get("/api/summary")
def summary() -> dict:
    return store.summary({s["song_id"]: s["title"] for s in load_catalogue()})


def _date_ro(d: datetime) -> str:
    return f"{d.day} {labels.MONTHS_RO[d.month - 1]} {d.year}"


def _add_months(d: datetime, months: int) -> datetime:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    for day in (d.day, 30, 29, 28):
        try:
            return d.replace(year=year, month=month, day=day)
        except ValueError:
            continue
    return d + timedelta(days=30 * months)


def _pct(share: float) -> str:
    text = f"{share * 100:.1f}".rstrip("0").rstrip(".")
    return text.replace(".", ",") + "%"


def _how_issued(sale: dict, category_label: str) -> str:
    """One line for the licence page: issued automatically, after the approval, or because the brand is
    validated. Sales stored before decisions existed were all issued automatically."""
    decision = sale.get("decision") or {"by": "rules", "rule": "auto"}
    if decision.get("by") == "label":
        if decision.get("rule") == "rights":
            return "Cum a fost emis: după verificarea drepturilor piesei de către casa de discuri."
        return f"Cum a fost emis: după acordul artistului pentru categoria {category_label.lower()}."
    if decision.get("rule") == "brand_approved":
        return (f"Cum a fost emis: automat, pentru că artistul a validat brandul {sale['customer_name']}; "
                f"categoria {category_label.lower()} cere altfel acordul artistului.")
    return f"Cum a fost emis: automat, categoria {category_label.lower()} este pe „Automat” la această piesă."


def _term(sale: dict) -> tuple[datetime, datetime]:
    """The draft's term: from its issue (the label's approval, else the request) for the months of the use."""
    issued_at = sale.get("issued_at")
    if not issued_at:
        decision = sale.get("decision") or {}
        issued_at = decision["at"] if decision.get("by") == "label" and decision.get("at") else sale["created_at"]
    start = datetime.fromisoformat(issued_at.replace("Z", "+00:00"))
    return start, _add_months(start, int(sale["use"]["months"]))


def _licence_status(sale: dict, now: datetime | None = None) -> dict:
    """{licence_id, status: active | revoked | expired, label, term_start, term_end, checked_at}."""
    now = now or datetime.now(timezone.utc)
    start, end = _term(sale)
    if sale["status"] == "revoked":
        status = "revoked"
        label = (labels.LICENCE_REVOKED_BY_ARTIST if sale.get("revoked_by") == "artist"
                 else labels.LICENCE_STATUSES["revoked"])
    else:
        status = "expired" if now > end else "active"
        label = labels.LICENCE_STATUSES[status]
    return {"licence_id": sale["licence_id"], "status": status, "label": label, "term_start": store._iso(start),
            "term_end": store._iso(end), "checked_at": store._iso(now)}


def _licence_context(sale: dict, request: Request) -> dict[str, Any]:
    use = sale["use"]
    start, end = _term(sale)
    amount = sale["price"]["amount"]
    split_rows = [{"label": labels.SPLIT_PARTS.get(k, k), "pct": _pct(v),
                   "amount": pricing.eur(int(round(amount * v)))} for k, v in sale["split"].items()]
    applied = sale.get("rules_applied") or {}
    refused_labels = applied.get("refused_labels") or []
    rules_rows = []
    if refused_labels:
        rules_rows.append(f"Artistul nu acceptă: {', '.join(lbl.lower() for lbl in refused_labels)}.")
    else:
        rules_rows.append("Artistul nu a exclus nicio categorie.")
    approval_labels = applied.get("approval_labels") or []
    if approval_labels:
        rules_rows.append(f"Doar cu acordul artistului: {', '.join(lbl.lower() for lbl in approval_labels)}.")
    category_label = sale.get("category_label") or labels.category_label(sale["category"])
    rules_rows.append(f"Categoria cerută, {category_label.lower()}, nu este pe lista refuzată.")
    rules_rows.append(_how_issued(sale, category_label))
    rules_rows.append(f"Cota artistului: {_pct(float(applied.get('artist_share', sale['split']['artist'])))}.")
    if sale.get("price_source") == "artist" and sale.get("artist_price"):
        rules_rows.append(f"Preț de pornire stabilit de artist: {pricing.eur(int(sale['artist_price']))} "
                          f"pentru un brand local (exemplu).")
    rules_rows.append(f"Drepturile piesei: {labels.RIGHTS.get(applied.get('rights', 'clear'), '').lower()}.")
    if sale.get("credit_text"):
        rules_rows.append("Ofertă de lansare: postarea poartă creditul de mai jos.")
    return {
        "s": sale,
        "kind_label": labels.kind_label(sale["customer_kind"]),
        "category_label": sale.get("category_label") or labels.category_label(sale["category"]),
        "platforms": ", ".join(labels.PLATFORMS.get(p, p) for p in use["platforms"]),
        "paid_label": "Promovare plătită" if use["paid"] else "Organic, fără promovare plătită",
        "territory": labels.TERRITORIES.get(use["territory"], use["territory"]),
        "videos_label": f"{use['videos']} {'clip' if use['videos'] == 1 else 'clipuri'}",
        "months_label": f"{use['months']} {'lună' if use['months'] == 1 else 'luni'}",
        "mode_label": labels.MODES.get(use.get("mode", "standard"), ""),
        "issued": _date_ro(start),
        "term": f"{_date_ro(start)} – {_date_ro(end)}",
        "price": pricing.eur(amount) if amount else "Gratuit",
        "split_rows": split_rows,
        "rules_rows": rules_rows,
        "qr_url": f"/api/licences/{sale['licence_id']}/qr.svg",
        "page_url": _absolute_licence_url(request, sale["licence_id"]),
        "licence_status": _licence_status(sale),
    }


def _absolute_licence_url(request: Request, licence_id: str) -> str:
    return str(request.base_url).rstrip("/") + f"/licence/{licence_id}"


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
