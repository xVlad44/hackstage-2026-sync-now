"""The artists' rules decide before any price: rights readiness, blocked brands, the mode per category, the split.

Rules (`decision.rule`): auto, approval (the category needs the artist's agreement), refused, brand_approved,
brand_blocked, rights (the song's rights are to be checked), rights_approval (both: rights to check and the
artist's agreement for the category), handoff (a lead for the label's team)."""
from __future__ import annotations

import math

from . import labels

AUTO, APPROVAL, REFUSED = "auto", "approval", "refused"
WAITING_RULES = ("approval", "rights", "rights_approval")
RIGHTS_RULES = ("rights", "rights_approval")

REASON_EXCLUDED = "Refuzat: piesa este scoasă din catalog de casa de discuri"
PENDING_RIGHTS = "Așteaptă verificarea drepturilor piesei de către casa de discuri"
# A lead whose category needs the artist's agreement (pricing.handoff_reasons gives the others).
LEAD_NEEDS_AGREEMENT = "Categoria cere și acordul artistului"

# Who decided in a console, as the subject of a sentence ("Refuzată de artist", "Aprobată de casa de discuri").
ACTOR = {"artist": "artist", "label": "casa de discuri"}


def _cat(category: str) -> str:
    return labels.lower_first(labels.category_label(category))


def pending_for_category(category: str) -> str:
    return f"Așteaptă acordul artistului pentru categoria {_cat(category)}"


def pending_rights_and_agreement(category: str) -> str:
    return f"Drepturi de verificat și acordul artistului pentru categoria {_cat(category)}"


def refused_for_category(category: str) -> str:
    return f"Refuzat: artistul nu acceptă {labels.category_noun(category)}"


def brand_blocked_reason(row: dict | None) -> str:
    """A brand blocked by a credited artist. It is about this account only: never a rule for every client."""
    row = row or {}
    return (f"Refuzat: brandul {row.get('brand') or ''} e blocat pentru piesele lui "
            f"{row.get('artist') or 'artistul piesei'}")


def refused_by_decision(by: str, rule: str | None) -> str:
    """The refusal reason the customer sees when a person refused a waiting request."""
    who = ACTOR.get(by, ACTOR["label"])
    if rule == "rights":
        return f"Refuzată de {who} la verificarea drepturilor"
    if rule == "rights_approval":
        return f"Refuzată de {who} la verificarea drepturilor și la acord"
    return f"Refuzată de {who} la acord"


def approved_text(by: str, rule: str | None) -> str:
    """The trail's line for an approval. A wait for the rights check is approved for this request only."""
    who = ACTOR.get(by, ACTOR["label"])
    if rule == "rights":
        return f"Aprobată de {who} pentru această cerere; drepturile piesei rămân de verificat."
    if rule == "rights_approval":
        agreement = "acordul artistului" if by == "artist" else "acordul dat de casa de discuri în numele artistului"
        return (f"Aprobată de {who} pentru această cerere, cu {agreement}; "
                f"drepturile piesei rămân de verificat.")
    if by == "artist":
        return "Aprobată de artist."
    return "Aprobată de casa de discuri, în numele artistului."


def refused_text(by: str, rule: str | None) -> str:
    """The trail's line for a refusal by a person."""
    if rule in RIGHTS_RULES:
        return refused_by_decision(by, rule) + "."
    if by == "artist":
        return "Refuzată de artist."
    return "Refuzată de casa de discuri, în numele artistului."


def decide(song: dict, category: str, brand_status: str | None = None, brand_row: dict | None = None) -> dict:
    """How a request is decided (docs/artist-controls-api.md). Returns
    {"status", "refusal_reason", "pending_reason", "rule"}.

    Order: rights excluded; blocked brand; refused category ("niciodată"); rights to check (with the artist's
    agreement too when the category needs it and the brand is not validated: rule rights_approval); category
    "doar cu acord" without a validated brand; otherwise auto. Every refusal is checked before any wait, so a
    request the rules refuse never lands in the approval queue."""
    mode = (song["rules"].get("categories") or {}).get(category)
    if mode is None:  # an old-style song view without modes: the category's starting mode (labels.DEFAULT_MODES)
        mode = REFUSED if category in song["rules"].get("refused_categories", []) else labels.default_mode(category)

    def out(status: str, rule: str, refusal: str | None = None, pending: str | None = None) -> dict:
        return {"status": status, "refusal_reason": refusal, "pending_reason": pending, "rule": rule}

    if song["rights"] == "excluded":
        return out("refused", "rights", refusal=REASON_EXCLUDED)
    if brand_status == "blocked":
        return out("refused", "brand_blocked", refusal=brand_blocked_reason(brand_row))
    if mode == REFUSED:
        return out("refused", "refused", refusal=refused_for_category(category))
    needs_agreement = mode == APPROVAL and brand_status != "approved"
    if song["rights"] != "clear":
        if needs_agreement:
            return out("pending_approval", "rights_approval", pending=pending_rights_and_agreement(category))
        return out("pending_approval", "rights", pending=PENDING_RIGHTS)
    if mode == APPROVAL:
        if brand_status == "approved":
            return out("draft_issued", "brand_approved")
        return out("pending_approval", "approval", pending=pending_for_category(category))
    return out("draft_issued", "auto")


def _share(value) -> float | None:
    """A share from the catalogue: a finite number of 0 or more, else None."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def split(song: dict) -> dict:
    """The sync fee's two sides: {"master": m, "composition": c}, summing to 1. From the song's `master_share` and
    `composition_share` when both are there (in proportion), else half and half, as a sync fee is usually split
    between the recording and the publishing side. The artist is not a third slice: the label pays the artist out
    of the master side under the recording contract (labels.SPLIT_NOTE). A song's `artist_share` is ignored here."""
    rules = song.get("rules") or {}
    m, c = _share(rules.get("master_share")), _share(rules.get("composition_share"))
    if m is None or c is None or m + c <= 0:
        m, c = 1.0, 1.0
    master = round(m / (m + c), 4)
    return {"master": master, "composition": round(1.0 - master, 4)}
