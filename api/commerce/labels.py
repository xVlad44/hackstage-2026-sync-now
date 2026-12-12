"""Romanian labels for everything the phone form and the console show. Ids stay English (CONTRACTS.md)."""
from __future__ import annotations

CUSTOMER_KINDS: dict[str, dict[str, str]] = {
    "local_brand": {
        "label": "Brand local",
        "hint": "O afacere locală care postează pentru propriul brand",
    },
    "festival_sponsor": {
        "label": "Sponsor de festival",
        "hint": "Un brand care sponsorizează un festival și postează de acolo",
    },
    "creator_brand_deal": {
        "label": "Creator cu un brand",
        "hint": "Un creator care face o colaborare plătită cu un brand",
    },
    "agency": {
        "label": "Agenție",
        "hint": "O agenție care face o campanie pentru un client",
    },
}

# id -> (form label, noun used in a refusal: "Refuzat: artistul nu acceptă <noun>")
CATEGORIES: dict[str, tuple[str, str]] = {
    "coffee": ("Cafea", "cafea"),
    "food": ("Mâncare și restaurante", "mâncare și restaurante"),
    "snacks": ("Dulciuri și snacks", "dulciuri și snacks"),
    "fashion": ("Modă", "modă"),
    "beauty": ("Cosmetice", "cosmetice"),
    "fitness": ("Sport și fitness", "sport și fitness"),
    "automotive": ("Auto", "reclame auto"),
    "tech": ("Tehnologie", "tehnologie"),
    "telecom": ("Telefonie și internet", "telefonie și internet"),
    "travel": ("Turism", "turism"),
    "finance": ("Bănci și finanțe", "bănci și finanțe"),
    "kids": ("Produse pentru copii", "produse pentru copii"),
    "retail": ("Magazine și supermarketuri", "magazine"),
    "home": ("Casă și decorațiuni", "produse pentru casă"),
    "health": ("Sănătate și farmacie", "produse de sănătate"),
    "events": ("Evenimente și festivaluri", "evenimente"),
    "energy_drinks": ("Băuturi energizante", "băuturi energizante"),
    "soft_drinks": ("Băuturi răcoritoare", "băuturi răcoritoare"),
    "other": ("Altele", "alte categorii"),
    "alcohol": ("Alcool", "alcool"),
    "tobacco": ("Tutun și vape", "tutun și vape"),
    "betting": ("Pariuri și jocuri de noroc", "pariuri"),
    "politics": ("Politică", "mesaje politice"),
}

PLATFORMS: dict[str, str] = {
    "tiktok": "TikTok",
    "instagram": "Instagram Reels",
    "youtube_shorts": "YouTube Shorts",
    "facebook": "Facebook",
}

TERRITORIES: dict[str, str] = {
    "RO": "România",
    "CEE": "Europa Centrală și de Est",
    "worldwide": "Global",
}

TIERS: dict[str, str] = {
    "catalogue": "Catalog",
    "new_release": "Lansare nouă",
    "hit": "Hit",
}

RIGHTS: dict[str, str] = {
    "clear": "Drepturi verificate",
    "to_check": "Drepturi de verificat",
    "excluded": "Scoasă din catalog",
}

STATUSES: dict[str, str] = {
    "draft_issued": "Draft emis",
    "refused": "Refuzată",
    "pending_approval": "Așteaptă acordul",
    "revoked": "Draft retras",
    "lead": "Pregătită pentru echipa de parteneriate",
}

# The decision trail of a sale (GET /api/sales/{sale_id} -> "events"): kind -> label.
EVENT_KINDS: dict[str, str] = {
    "requested": "Cerere de la brand",
    "rule_applied": "Regula artistului",
    "waiting": "Așteaptă acordul",
    "approved": "Aprobată",
    "refused": "Refuzată",
    "brand_validated": "Brand validat",
    "brand_blocked": "Brand blocat",
    "draft_issued": "Draft emis",
    "revoked": "Draft retras",
    "lead_prepared": "Pregătită pentru echipa de parteneriate",
}

# GET /api/licences/{licence_id}/status -> "label", and the status line on the licence page.
LICENCE_STATUSES: dict[str, str] = {
    "active": "Draft activ",
    "revoked": "Casa de discuri a retras acest draft.",
    "expired": "Draft expirat",
}
LICENCE_REVOKED_BY_ARTIST = "Artistul a retras acest draft."

# Who decided a request (sale "decision.by" -> "decision.by_label"); also who made a brand entry.
DECIDED_BY: dict[str, str] = {
    "rules": "regulile artistului",
    "label": "casa de discuri",
    "artist": "artistul",
}
# The people who decide in a console (POST /api/sales/{id}/decision "by", PUT /api/brands "by").
DECIDERS = ("label", "artist")


def decided_by_label(by: str | None) -> str | None:
    return DECIDED_BY.get(by or "")

MODES: dict[str, str] = {
    "standard": "Standard",
    "promo": "Ofertă de lansare",
}

SPLIT_PARTS: dict[str, str] = {
    "master": "Master (casa de discuri)",
    "composition": "Compoziție (editură)",
    "artist": "Artist",
}

MONTHS_RO = [
    "ianuarie", "februarie", "martie", "aprilie", "mai", "iunie",
    "iulie", "august", "septembrie", "octombrie", "noiembrie", "decembrie",
]


def count_ro(n: int, one: str, many: str) -> str:
    """Romanian count: "1 clip", "2 clipuri", "20 de clipuri", "101 clipuri" ("de" from 20 on, by the last two
    digits, and for 0)."""
    if n == 1:
        return f"1 {one}"
    rest = abs(n) % 100
    return f"{n} de {many}" if n == 0 or rest == 0 or rest >= 20 else f"{n} {many}"


def category_label(category: str) -> str:
    return CATEGORIES.get(category, (category, category))[0]


def category_noun(category: str) -> str:
    return CATEGORIES.get(category, (category, category))[1]


def kind_label(kind: str) -> str:
    return CUSTOMER_KINDS.get(kind, {"label": kind})["label"]
