"""Commerce routes: catalogue, form options, example quotes, sales, the console summary, the draft licence page
and its QR. `main.py` includes `router` (no prefix)."""
from __future__ import annotations

import io
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import segno
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from api.commerce import labels, pricing, store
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


class QuoteIn(BaseModel):
    customer_kind: str
    song_id: str
    use: UseIn = Field(default_factory=UseIn)


class SaleIn(QuoteIn):
    customer_name: str
    category: str
    video_path: str | None = None


def _song_or_404(song_id: str) -> dict:
    song = get_song(song_id)
    if song is None:
        raise HTTPException(404, detail={"error": "unknown_song", "message": f"Piesa {song_id} nu este în catalog."})
    return song


def _bad(err: pricing.QuoteError) -> HTTPException:
    return HTTPException(422, detail={"error": "bad_request", "message": str(err)})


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
    song = _song_or_404(body.song_id)
    try:
        return pricing.quote(body.customer_kind, song, body.use.model_dump(exclude_none=True))
    except pricing.QuoteError as err:
        raise _bad(err) from None


@router.post("/api/sales")
def create_sale(body: SaleIn) -> dict:
    song = _song_or_404(body.song_id)
    try:
        return store.create_sale(customer_kind=body.customer_kind, customer_name=body.customer_name,
                                 category=body.category, song=song,
                                 use=body.use.model_dump(exclude_none=True), video_path=body.video_path)
    except pricing.QuoteError as err:
        raise _bad(err) from None


@router.get("/api/sales")
def list_sales(limit: int = Query(200, ge=1, le=1000)) -> list[dict]:
    return store.list_sales(limit)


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


def _licence_context(sale: dict, request: Request) -> dict[str, Any]:
    use = sale["use"]
    start = datetime.fromisoformat(sale["created_at"].replace("Z", "+00:00"))
    end = _add_months(start, int(use["months"]))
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
    rules_rows.append(f"Categoria cerută, {sale.get('category_label', sale['category']).lower()}, "
                      f"nu este pe lista refuzată.")
    rules_rows.append(f"Cota artistului: {_pct(float(applied.get('artist_share', sale['split']['artist'])))}.")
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
