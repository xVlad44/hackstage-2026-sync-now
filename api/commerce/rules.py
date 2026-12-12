"""The artists' rules decide before any price: rights readiness, blocked brands, the mode per industry, the split."""
from __future__ import annotations

from . import labels

# Master and composition share what the artist does not take, 5 to 3 (0.5 / 0.3 next to an artist share of 0.2).
MASTER_WEIGHT, COMPOSITION_WEIGHT = 5, 3

REASON_EXCLUDED = "Refuzat: piesa este exclusă din ofertă de casa de discuri"
REASON_BRAND_BLOCKED = "Refuzat: brandul nu este acceptat de artist"
REASON_REFUSED_AT_APPROVAL = "Refuzat de artist la aprobare"
REASON_REFUSED_AT_RIGHTS = "Refuzat de casa de discuri la verificarea drepturilor"
PENDING_RIGHTS = "Așteaptă verificarea drepturilor piesei de către casa de discuri"


def pending_for_category(category: str) -> str:
    return f"Așteaptă acordul artistului pentru categoria {labels.category_label(category)}"


def refused_for_category(category: str) -> str:
    return f"Refuzat: artistul nu acceptă {labels.category_noun(category)}"


def decide(song: dict, category: str, brand_status: str | None = None) -> dict:
    """How a request is decided (docs/artist-controls-api.md). Returns
    {"status", "refusal_reason", "pending_reason", "rule"}.

    Order: excluded rights; blocked brand; refused industry ("niciodată"); rights to check; industry "doar cu
    acord" without an approved brand; otherwise auto. Every refusal is checked before any wait, so a request the
    rules refuse never lands in the approval queue (the spec lists rights "to_check" first; see the report)."""
    mode = (song["rules"].get("categories") or {}).get(category)
    if mode is None:  # an old-style song view without modes
        mode = "refused" if category in song["rules"].get("refused_categories", []) else "auto"

    def out(status: str, rule: str, refusal: str | None = None, pending: str | None = None) -> dict:
        return {"status": status, "refusal_reason": refusal, "pending_reason": pending, "rule": rule}

    if song["rights"] == "excluded":
        return out("refused", "rights", refusal=REASON_EXCLUDED)
    if brand_status == "blocked":
        return out("refused", "brand_blocked", refusal=REASON_BRAND_BLOCKED)
    if mode == "refused":
        return out("refused", "refused", refusal=refused_for_category(category))
    if song["rights"] != "clear":
        return out("pending_approval", "rights", pending=PENDING_RIGHTS)
    if mode == "approval":
        if brand_status == "approved":
            return out("draft_issued", "brand_approved")
        return out("pending_approval", "approval", pending=pending_for_category(category))
    return out("draft_issued", "auto")


def split(song: dict) -> dict:
    """Master, composition and artist shares from the rules. They sum to 1."""
    rules = song["rules"]
    artist = round(min(max(float(rules.get("artist_share", 0.2)), 0.0), 1.0), 4)
    rest = 1.0 - artist
    if "master_share" in rules and "composition_share" in rules:
        m, c = float(rules["master_share"]), float(rules["composition_share"])
        total = (m + c) or 1.0
        master = round(rest * m / total, 4)
    else:
        master = round(rest * MASTER_WEIGHT / (MASTER_WEIGHT + COMPOSITION_WEIGHT), 4)
    composition = round(1.0 - artist - master, 4)
    return {"master": master, "composition": composition, "artist": artist}
