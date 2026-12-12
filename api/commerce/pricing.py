"""Example prices. One grid per customer kind, scaled by the song's tier, organic or paid, territory, videos,
months and platforms. Every amount is an example (EUR) and every response says so."""
from __future__ import annotations

from . import handoff as policy
from . import labels

CURRENCY = "EUR"

# Base: one video, one platform, organic, Romania, three months, a new release.
BASE = {"local_brand": 120, "creator_brand_deal": 150, "festival_sponsor": 190, "agency": 260}
REFERENCE_KIND = "local_brand"  # an artist's price is the price for this customer kind
ARTIST_PRICE_MIN, ARTIST_PRICE_MAX = 20, 20000
TIER = {"catalogue": 0.8, "new_release": 1.0, "hit": 1.4}
PAID = {False: 1.0, True: 1.5}
TERRITORY = {"RO": 1.0, "CEE": 1.4, "worldwide": 2.0}
VIDEO_STEP = 0.25      # each video after the first adds a quarter of the price
PLATFORM_STEP = 0.10   # each platform after the first adds a tenth
MONTH_POINTS = [(1, 0.8), (3, 1.0), (6, 1.25), (12, 1.6), (24, 2.2)]
MONTHS_OPTIONS = (1, 3, 6, 12)  # the periods a request may ask for (GET /api/options "months")
MONTHS_MIN, MONTHS_MAX = MONTHS_OPTIONS[0], MONTHS_OPTIONS[-1]
PRICE_MIN = ARTIST_PRICE_MIN  # no priced total goes under it (a free launch offer stays free)
ROUND_TO = 5
VIDEOS_MIN, VIDEOS_MAX = 1, 5   # VIDEOS_MAX: the most a brand can license on its own (self-service)
VIDEOS_REQUEST_MAX = 50         # a request may ask for more than VIDEOS_MAX; it then goes to the label's team

# Hand-off: a request above the self-service limits gets no instant draft; it is prepared for the label's own
# team. The limits are one declared policy in handoff.py (EXAMPLES for the demo). Nothing is sent to anyone.
HANDOFF_TEAM_LABEL = policy.TEAM_LABEL
HANDOFF_NOTE = policy.NOTE
HANDOFF_QUOTE_LABEL = "Fără preț pe loc: cerere pentru echipa de parteneriate"  # a quote's label above it

# Promo: a release-window offer. Free for an organic post of a new release, heavily discounted otherwise.
# The post must carry a credit line to the artist.
# It is offered on new releases only (the phone shows it there); a request for it on another tier is a 422.
PROMO_DISCOUNT = {("new_release", False): 1.0, ("new_release", True): 0.75}
PROMO_DISCOUNT_OTHER = 0.5
PROMO_TIERS = ("new_release",)

DEFAULT_USE = {"platforms": ["tiktok", "instagram"], "paid": False, "territory": "RO", "videos": 1,
               "months": 12, "mode": "standard", "artist_appears": False}
# A paid use also carries `paid_budget` (handoff.BUDGET_TIERS; missing means the first). It never changes the
# price; it only decides the hand-off. An organic use has paid_budget null.


class QuoteError(ValueError):
    """A use the grid cannot price. The message is Romanian, for the phone."""


def _num(value: float) -> str:
    """1.4 -> '1,4' (Romanian decimal comma)."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def eur(amount: int) -> str:
    """1234 -> '1.234 EUR'."""
    return f"{amount:,}".replace(",", ".") + " " + CURRENCY


def eur_exact(value: float) -> str:
    """216.666 -> '216,67 EUR', 215.0 -> '215 EUR'."""
    whole = int(value)
    if abs(value - round(value)) < 0.005:
        return eur(int(round(value)))
    cents = f"{value:.2f}".split(".")[1]
    return f"{whole:,}".replace(",", ".") + "," + cents + " " + CURRENCY


def videos_label(n: int) -> str:
    return labels.count_ro(n, "clip", "clipuri")


def months_label(n: int) -> str:
    return labels.count_ro(n, "lună", "luni")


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
    if not VIDEOS_MIN <= videos <= VIDEOS_REQUEST_MAX:
        raise QuoteError(f"Numărul de clipuri este între {VIDEOS_MIN} și {VIDEOS_MAX}; până la "
                         f"{VIDEOS_REQUEST_MAX}, cererea se pregătește pentru {HANDOFF_TEAM_LABEL}.")
    if months not in MONTHS_OPTIONS:
        choices = ", ".join(str(m) for m in MONTHS_OPTIONS[:-1]) + f" sau {MONTHS_OPTIONS[-1]}"
        raise QuoteError(f"Perioada poate fi de {choices} luni.")
    if u["mode"] not in labels.MODES:
        raise QuoteError(f"Tip de preț necunoscut: {u['mode']}.")
    budget = None
    if u["paid"]:
        budget = u.get("paid_budget") or policy.DEFAULT_BUDGET
        if budget not in policy.BUDGET_IDS:
            raise QuoteError(f"Buget de promovare necunoscut: {budget}. Bugete: {', '.join(policy.BUDGET_IDS)}.")
    return {"platforms": platforms, "paid": bool(u["paid"]), "territory": u["territory"], "videos": videos,
            "months": months, "mode": u["mode"], "artist_appears": bool(u["artist_appears"]),
            "paid_budget": budget}


def handoff_reasons(use: dict | None, standard: int | None = None) -> list[str]:
    """Why a request is above the self-service limits (handoff.py, example limits), in Romanian; [] when it is not.
    Without `standard` the price trigger is not checked. Raises QuoteError on a use the grid cannot read."""
    return policy.evaluate(normalise_use(use), standard)["reasons"]


def handoff(use: dict | None, standard: int | None = None) -> dict:
    """The `handoff` object of a quote: {"required", "reasons", "reason_ids", "policy_version", "note", "team"}."""
    return policy.evaluate(normalise_use(use), standard)


def credit_text(song: dict) -> str:
    artist = song.get("artist") or "artistul piesei"
    return f"Muzica: {artist} – „{song.get('title') or song['song_id']}”"


def grid_base(tier: str) -> int:
    """The grid's base for the reference customer (a local brand) and the song's tier, in whole EUR."""
    return int(round(BASE[REFERENCE_KIND] * TIER.get(tier, TIER["catalogue"])))


def song_price(tier: str, artist_base: int | None) -> dict:
    """The `price` object per song: the artist's base when set, else the grid's."""
    if artist_base is not None:
        return {"base": int(artist_base), "currency": CURRENCY, "source": "artist"}
    return {"base": grid_base(tier), "currency": CURRENCY, "source": "grid"}


def check_artist_price(value) -> int | None:
    """None, or a whole number of EUR between the limits. Raises QuoteError otherwise."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not ARTIST_PRICE_MIN <= value <= ARTIST_PRICE_MAX:
        raise QuoteError(f"Prețul artistului trebuie să fie un număr întreg de euro, de la {eur(ARTIST_PRICE_MIN)} "
                         f"la {eur(ARTIST_PRICE_MAX)} (exemplu). Lasă câmpul gol ca piesa să revină la prețul "
                         f"din grila de exemplu.")
    return value


def _round5(value: float) -> int:
    return int(round(value / ROUND_TO) * ROUND_TO)


def quote(customer_kind: str, song: dict, use: dict | None) -> dict:
    """An example price with the steps that led to it. When the artist set a price for the song, it replaces the
    grid's base and tier: it is scaled by the customer kind, and every other factor applies as usual.

    The steps always explain the total: the first step's amount times every multiplier shown, then, when that
    product is not already the total, a last step "Rotunjit la 5 EUR" (or "Preț minim" when the total was raised
    to the minimum). A priced total is never under PRICE_MIN; a free launch offer stays free."""
    if customer_kind not in BASE:
        raise QuoteError(f"Tip de client necunoscut: {customer_kind}." if customer_kind else "Alege tipul de client.")
    u = normalise_use(use)
    tier = song.get("tier", "catalogue")
    if u["mode"] == "promo" and tier not in PROMO_TIERS:
        raise QuoteError("Oferta de lansare se aplică doar pieselor lansate recent.")
    tier_f = TIER.get(tier, TIER["catalogue"])
    video_f = 1 + VIDEO_STEP * (u["videos"] - 1)
    platform_f = 1 + PLATFORM_STEP * (len(u["platforms"]) - 1)
    month_f = round(months_factor(u["months"]), 3)
    price = song.get("price") or {}
    artist = price.get("source") == "artist" and price.get("base") is not None

    if artist:
        kind_f = BASE[customer_kind] / BASE[REFERENCE_KIND]
        base = int(round(price["base"] * kind_f))  # the amount the step shows is the amount the price uses
        tier_f = 1.0
        detail = ("1 clip, 1 platformă, organic, România, 3 luni" if customer_kind == REFERENCE_KIND else
                  f"{eur(int(price['base']))} pentru un brand local × {_num(kind_f)} pentru "
                  f"{labels.kind_label(customer_kind).lower()}; 1 clip, 1 platformă, organic, România, 3 luni")
        steps = [{"key": "artist_price", "label": "Preț stabilit de artist", "amount": base, "detail": detail}]
    else:
        base = BASE[customer_kind]
        steps = [
            {"key": "base", "label": f"Bază: {labels.kind_label(customer_kind)}", "amount": base,
             "detail": "1 clip, 1 platformă, organic, România, 3 luni"},
            {"key": "tier", "label": f"Piesă: {labels.TIERS.get(tier, tier).lower()}", "multiplier": tier_f},
        ]
    n_platforms = len(u["platforms"])
    steps += [
        {"key": "paid", "label": "Difuzare: promovare plătită" if u["paid"] else "Difuzare: organic",
         "multiplier": PAID[u["paid"]]},
        {"key": "territory", "label": f"Teritoriu: {labels.TERRITORIES[u['territory']]}",
         "multiplier": TERRITORY[u["territory"]]},
        {"key": "videos", "label": videos_label(u["videos"]), "multiplier": video_f},
        {"key": "platforms", "label": labels.count_ro(n_platforms, "platformă", "platforme"),
         "multiplier": platform_f},
        {"key": "months", "label": months_label(u["months"]), "multiplier": month_f},
    ]
    raw = base * tier_f * PAID[u["paid"]] * TERRITORY[u["territory"]] * video_f * platform_f * month_f
    standard = max(_round5(raw), PRICE_MIN)

    credit = None
    product = raw
    amount = standard
    if u["mode"] == "promo":
        discount = PROMO_DISCOUNT.get((tier, u["paid"]), PROMO_DISCOUNT_OTHER)
        mult = round(1 - discount, 2)
        product = raw * mult
        amount = _round5(product)
        credit = credit_text(song)
        label = ("Ofertă de lansare: gratuit, cu credit pentru artist" if discount >= 1.0
                 else f"Ofertă de lansare: -{int(discount * 100)}%, cu credit pentru artist")
        steps.append({"key": "promo", "label": label, "multiplier": mult})
    if 0 < amount < PRICE_MIN:
        amount = PRICE_MIN

    for st in steps:
        if "multiplier" in st:
            st["detail"] = f"× {_num(st['multiplier'])}"
    if amount and abs(product - amount) >= 0.005:
        if amount == PRICE_MIN and product < PRICE_MIN:
            steps.append({"key": "minimum", "label": f"Preț minim: {eur(PRICE_MIN)}", "amount": amount,
                          "detail": f"din {eur_exact(product)}"})
        else:
            steps.append({"key": "rounding", "label": f"Rotunjit la {ROUND_TO} EUR", "amount": amount,
                          "detail": f"din {eur_exact(product)}"})

    # Above the self-service threshold there is no instant price: the numbers stay (the phone reads them), the
    # label says the request is for the label's team, and `priced` is false.
    hand = policy.evaluate(u, standard)  # the one hand-off evaluation, also used by the sale
    priced = not hand["required"]
    if not priced:
        label = HANDOFF_QUOTE_LABEL
    else:
        label = f"{eur(amount)}, exemplu" if amount else "Gratuit, exemplu"

    return {
        "example": True,
        "customer_kind": customer_kind,
        "song_id": song["song_id"],
        "use": u,
        "amount": amount,
        "currency": CURRENCY,
        "price": {"amount": amount, "currency": CURRENCY, "example": True},
        "standard_amount": standard,
        "label": label,
        "priced": priced,
        "breakdown": steps,
        "mode": u["mode"],
        "credit_required": credit is not None,
        "credit_text": credit,
        "price_source": "artist" if artist else "grid",
        "handoff": hand,
        "note": ("Preț exemplu, pornind de la prețul stabilit de artist." if artist
                 else "Preț exemplu, din grila de demonstrație."),
    }
