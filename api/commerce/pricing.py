"""Example prices. One grid per customer kind, scaled by the song's tier, organic or paid, territory, videos,
months and platforms. Every amount is an example (EUR) and every response says so."""
from __future__ import annotations

from . import labels

CURRENCY = "EUR"

# Base: one video, one platform, organic, Romania, three months, a new release.
BASE = {"creator_brand_deal": 150, "festival_sponsor": 190, "agency": 260}
TIER = {"catalogue": 0.8, "new_release": 1.0, "hit": 1.4}
PAID = {False: 1.0, True: 1.5}
TERRITORY = {"RO": 1.0, "CEE": 1.4, "worldwide": 2.0}
VIDEO_STEP = 0.25      # each video after the first adds a quarter of the price
PLATFORM_STEP = 0.10   # each platform after the first adds a tenth
MONTH_POINTS = [(1, 0.8), (3, 1.0), (6, 1.25), (12, 1.6), (24, 2.2)]
MONTHS_MIN, MONTHS_MAX = 1, 24
VIDEOS_MIN, VIDEOS_MAX = 1, 5

# Promo: a release-window offer. Free for an organic post of a new release, heavily discounted otherwise.
# The post must carry a credit line to the artist.
PROMO_DISCOUNT = {("new_release", False): 1.0, ("new_release", True): 0.75}
PROMO_DISCOUNT_OTHER = 0.5

DEFAULT_USE = {"platforms": ["tiktok", "instagram"], "paid": False, "territory": "RO", "videos": 1,
               "months": 12, "mode": "standard"}


class QuoteError(ValueError):
    """A use the grid cannot price. The message is Romanian, for the phone."""


def _num(value: float) -> str:
    """1.4 -> '1,4' (Romanian decimal comma)."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def eur(amount: int) -> str:
    """1234 -> '1.234 EUR'."""
    return f"{amount:,}".replace(",", ".") + " " + CURRENCY


def months_factor(months: int) -> float:
    pts = MONTH_POINTS
    if months <= pts[0][0]:
        return pts[0][1]
    for (m0, f0), (m1, f1) in zip(pts, pts[1:]):
        if months <= m1:
            return f0 + (f1 - f0) * (months - m0) / (m1 - m0)
    return pts[-1][1]


def normalise_use(use: dict | None) -> dict:
    """Fill defaults and check every field. Raises QuoteError with a Romanian message."""
    u = {**DEFAULT_USE, **{k: v for k, v in (use or {}).items() if v is not None}}
    platforms = u["platforms"]
    if isinstance(platforms, str):
        platforms = [platforms]
    platforms = list(dict.fromkeys(platforms))
    if not platforms:
        raise QuoteError("Alege cel puțin o platformă.")
    unknown = [p for p in platforms if p not in labels.PLATFORMS]
    if unknown:
        raise QuoteError(f"Platformă necunoscută: {', '.join(unknown)}.")
    if u["territory"] not in TERRITORY:
        raise QuoteError(f"Teritoriu necunoscut: {u['territory']}.")
    try:
        videos = int(u["videos"])
        months = int(u["months"])
    except (TypeError, ValueError):
        raise QuoteError("Numărul de clipuri și lunile trebuie să fie numere întregi.") from None
    if not VIDEOS_MIN <= videos <= VIDEOS_MAX:
        raise QuoteError(f"Numărul de clipuri este între {VIDEOS_MIN} și {VIDEOS_MAX}.")
    if not MONTHS_MIN <= months <= MONTHS_MAX:
        raise QuoteError(f"Perioada este între {MONTHS_MIN} și {MONTHS_MAX} luni.")
    if u["mode"] not in labels.MODES:
        raise QuoteError(f"Mod necunoscut: {u['mode']}.")
    return {"platforms": platforms, "paid": bool(u["paid"]), "territory": u["territory"], "videos": videos,
            "months": months, "mode": u["mode"]}


def credit_text(song: dict) -> str:
    artist = song.get("artist") or "artistul piesei"
    return f"Muzica: {artist} – „{song.get('title') or song['song_id']}”"


def quote(customer_kind: str, song: dict, use: dict | None) -> dict:
    """An example price with the steps that led to it."""
    if customer_kind not in BASE:
        raise QuoteError(f"Tip de client necunoscut: {customer_kind}.")
    u = normalise_use(use)
    tier = song.get("tier", "catalogue")
    tier_f = TIER.get(tier, TIER["catalogue"])
    video_f = 1 + VIDEO_STEP * (u["videos"] - 1)
    platform_f = 1 + PLATFORM_STEP * (len(u["platforms"]) - 1)
    month_f = months_factor(u["months"])
    base = BASE[customer_kind]

    steps = [
        {"key": "base", "label": f"Bază: {labels.kind_label(customer_kind)}", "amount": base,
         "detail": "1 clip, 1 platformă, organic, România, 3 luni"},
        {"key": "tier", "label": f"Piesă: {labels.TIERS.get(tier, tier).lower()}", "multiplier": tier_f},
        {"key": "paid", "label": "Promovare plătită" if u["paid"] else "Organic, fără promovare plătită",
         "multiplier": PAID[u["paid"]]},
        {"key": "territory", "label": f"Teritoriu: {labels.TERRITORIES[u['territory']]}",
         "multiplier": TERRITORY[u["territory"]]},
        {"key": "videos", "label": f"{u['videos']} {'clip' if u['videos'] == 1 else 'clipuri'}",
         "multiplier": video_f},
        {"key": "platforms", "label": f"{len(u['platforms'])} "
                                       f"{'platformă' if len(u['platforms']) == 1 else 'platforme'}",
         "multiplier": platform_f},
        {"key": "months", "label": f"{u['months']} {'lună' if u['months'] == 1 else 'luni'}",
         "multiplier": round(month_f, 3)},
    ]
    raw = base * tier_f * PAID[u["paid"]] * TERRITORY[u["territory"]] * video_f * platform_f * month_f
    standard = int(round(raw / 5.0) * 5)

    credit = None
    amount = standard
    if u["mode"] == "promo":
        discount = PROMO_DISCOUNT.get((tier, u["paid"]), PROMO_DISCOUNT_OTHER)
        amount = int(round(standard * (1 - discount) / 5.0) * 5)
        credit = credit_text(song)
        label = ("Ofertă de lansare: gratuit, cu credit pentru artist" if discount >= 1.0
                 else f"Ofertă de lansare: -{int(discount * 100)}%, cu credit pentru artist")
        steps.append({"key": "promo", "label": label, "multiplier": round(1 - discount, 2)})

    for s in steps:
        if "multiplier" in s:
            s["detail"] = f"× {_num(s['multiplier'])}"

    return {
        "example": True,
        "customer_kind": customer_kind,
        "song_id": song["song_id"],
        "use": u,
        "amount": amount,
        "currency": CURRENCY,
        "price": {"amount": amount, "currency": CURRENCY, "example": True},
        "standard_amount": standard,
        "label": f"{eur(amount)}, exemplu" if amount else "Gratuit, exemplu",
        "breakdown": steps,
        "mode": u["mode"],
        "credit_required": credit is not None,
        "credit_text": credit,
        "note": "Preț de exemplu, calculat dintr-o grilă de demonstrație.",
    }
