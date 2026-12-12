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

# id -> (form label, noun used in a refusal: "Refuzat: artistul nu acceptă <noun>"). In the order of
# CATEGORY_GROUPS below, group by group, with "other" (in no group) last.
CATEGORIES: dict[str, tuple[str, str]] = {
    # food_drink
    "coffee": ("Cafea", "cafea"),
    "food": ("Mâncare și restaurante", "mâncare și restaurante"),
    "snacks": ("Dulciuri și snacks", "dulciuri și snacks"),
    "soft_drinks": ("Băuturi răcoritoare", "băuturi răcoritoare"),
    "energy_drinks": ("Băuturi energizante", "băuturi energizante"),
    # style
    "fashion": ("Modă", "modă"),
    "beauty": ("Cosmetice", "cosmetice"),
    "fitness": ("Sport și fitness", "sport și fitness"),
    # home_shopping
    "retail": ("Magazine și supermarketuri", "magazine"),
    "home": ("Casă și decorațiuni", "produse pentru casă"),
    "kids": ("Produse pentru copii", "produse pentru copii"),
    "pets": ("Animale de companie", "produse pentru animale de companie"),
    # tech_services
    "tech": ("Tehnologie", "tehnologie"),
    "telecom": ("Telefonie și internet", "telefonie și internet"),
    "finance": ("Bănci și finanțe", "bănci și finanțe"),
    "gaming": ("Jocuri video", "jocuri video"),
    "education": ("Educație și cursuri", "educație și cursuri"),
    "real_estate": ("Imobiliare", "reclame imobiliare"),
    # travel_auto_events
    "automotive": ("Auto", "reclame auto"),
    "travel": ("Turism", "turism"),
    "events": ("Evenimente și festivaluri", "evenimente"),
    # health
    "health": ("Sănătate și farmacie", "produse de sănătate"),
    "supplements": ("Suplimente alimentare", "suplimente alimentare"),
    "weight_loss": ("Slăbit și diete", "produse de slăbit și diete"),
    # sensitive
    "alcohol": ("Alcool", "alcool"),
    "tobacco": ("Tutun și vape", "tutun și vape"),
    "betting": ("Pariuri și jocuri de noroc", "pariuri"),
    "politics": ("Politică", "mesaje politice"),
    "adult": ("Conținut pentru adulți", "conținut pentru adulți"),
    "weapons": ("Arme", "reclame la arme"),
    "religion": ("Religie", "mesaje religioase"),
    "social_causes": ("Cauze sociale și ONG-uri", "cauze sociale și ONG-uri"),
    "crypto": ("Criptomonede și investiții", "criptomonede și investiții"),
    # in no group, always last
    "other": ("Altele", "alte categorii"),
}

# The groups of categories, named the way ad platforms and music licensors group advertisers: the one source of
# truth for GET /api/options "category_groups" and each category's "group" and "sensitive". `other` is in no group.
CATEGORY_GROUPS: tuple[dict, ...] = (
    {"id": "food_drink", "label": "Mâncare și băuturi", "sensitive": False, "description": None,
     "categories": ("coffee", "food", "snacks", "soft_drinks", "energy_drinks")},
    {"id": "style", "label": "Modă, frumusețe și sport", "sensitive": False, "description": None,
     "categories": ("fashion", "beauty", "fitness")},
    {"id": "home_shopping", "label": "Casă și cumpărături", "sensitive": False, "description": None,
     "categories": ("retail", "home", "kids", "pets")},
    {"id": "tech_services", "label": "Tehnologie și servicii", "sensitive": False, "description": None,
     "categories": ("tech", "telecom", "finance", "gaming", "education", "real_estate")},
    {"id": "travel_auto_events", "label": "Călătorii, auto și evenimente", "sensitive": False, "description": None,
     "categories": ("automotive", "travel", "events")},
    {"id": "health", "label": "Sănătate", "sensitive": False, "description": None,
     "categories": ("health", "supplements", "weight_loss")},
    {"id": "sensitive", "label": "Categorii sensibile", "sensitive": True,
     "description": ("Categorii pe care platformele de reclame le tratează ca sensibile. "
                     "Tu hotărăști pentru fiecare."),
     "categories": ("alcohol", "tobacco", "betting", "politics", "adult", "weapons", "religion", "social_causes",
                    "crypto")},
)
_GROUP_OF: dict[str, str] = {cid: g["id"] for g in CATEGORY_GROUPS for cid in g["categories"]}
# The sensitive group's categories: the engine's restricted set (songbrain.match.RESTRICTED_CATEGORIES must equal it;
# api/tests/test_category_groups.py checks).
SENSITIVE_CATEGORIES: frozenset[str] = frozenset(
    cid for g in CATEGORY_GROUPS if g["sensitive"] for cid in g["categories"])

# The starting mode of a category that no catalogue list and no stored rule names: the categories added on 12 Dec
# that should not start automatic. Every category not listed here starts automatic, as before (pets, gaming,
# education, real_estate included). The catalogue's own lists and the stored overrides always win over these.
DEFAULT_MODES: dict[str, str] = {
    "adult": "refused",
    "weapons": "refused",
    "religion": "approval",
    "social_causes": "approval",
    "crypto": "approval",
    "supplements": "approval",
    "weight_loss": "approval",
}


def default_mode(category: str) -> str:
    return DEFAULT_MODES.get(category, "auto")


def category_group(category: str | None) -> str | None:
    """The group id of a category; None for `other` and for an unknown id."""
    return _GROUP_OF.get(category or "")


def is_sensitive(category: str | None) -> bool:
    return (category or "") in SENSITIVE_CATEGORIES


def category_options() -> list[dict]:
    """GET /api/options "categories": [{"id", "label", "group", "sensitive"}], group by group, `other` last."""
    return [{"id": cid, "label": entry[0], "group": category_group(cid), "sensitive": is_sensitive(cid)}
            for cid, entry in CATEGORIES.items()]


def group_options() -> list[dict]:
    """GET /api/options "category_groups": [{"id", "label", "sensitive", "description", "categories": [ids]}]."""
    return [{"id": g["id"], "label": g["label"], "sensitive": g["sensitive"], "description": g["description"],
             "categories": list(g["categories"])} for g in CATEGORY_GROUPS]


def lower_first(text: str) -> str:
    """A label inside a sentence: only its first letter lowered ("Cauze sociale și ONG-uri" -> "cauze sociale și
    ONG-uri"). Same as .lower() for every label without a capital inside."""
    return text[:1].lower() + text[1:] if text else text

PLATFORMS: dict[str, str] = {
    "tiktok": "TikTok",
    "instagram": "Instagram Reels",
    "youtube_shorts": "YouTube Shorts",
    "facebook": "Facebook",
}
# The brand's account on each platform of a use (POST /api/sales "accounts", clearance.py): the use's platform id
# (PLATFORMS above) -> the account key. The one place this mapping lives.
PLATFORM_ACCOUNT_KEYS: dict[str, str] = {
    "youtube_shorts": "youtube",
    "instagram": "instagram",
    "facebook": "facebook",
    "tiktok": "tiktok",
}
# The account keys in the order the clearance items are listed, with their labels.
ACCOUNT_PLATFORMS: dict[str, str] = {
    "youtube": "YouTube",
    "instagram": "Instagram",
    "facebook": "Facebook",
    "tiktok": "TikTok",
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
    "clearance_done": "Pas de platformă marcat ca făcut",
    "clearance_undone": "Marcaj de platformă retras",
}

# GET /api/licences/{licence_id}/status -> "label", and the status line on the licence page.
LICENCE_STATUSES: dict[str, str] = {
    "active": "Draft, nu licență",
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

# How a use is shown: organic or paid promotion (the licence page's "Difuzare").
PAID: dict[bool, str] = {False: "Organic", True: "Promovare plătită"}

MODES: dict[str, str] = {
    "standard": "Standard",
    "promo": "Ofertă de lansare",
}

# The two sides of a sync fee (rules.split). The artist is paid out of the master side by the label.
SPLIT_PARTS: dict[str, str] = {
    "master": "Master (casa de discuri)",
    "composition": "Compoziție (editori și autori)",
}
# Sales saved before the two-part split carry a third part, "artist"; it is shown with this label.
OLD_SPLIT_PARTS: dict[str, str] = {"artist": "Artist"}
# The order a split's parts are listed in (GET /api/summary "split_amounts" with old and new sales mixed).
SPLIT_ORDER = ("master", "composition", "artist")
SPLIT_NOTE = "Artistul este plătit din partea de master, după contractul lui cu casa de discuri."


def split_part_label(part: str) -> str:
    return SPLIT_PARTS.get(part) or OLD_SPLIT_PARTS.get(part) or part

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
