"""The artists' rules decide before any price: refused categories, rights readiness, the split."""
from __future__ import annotations

from . import labels

# Master and composition share what the artist does not take, 5 to 3 (0.5 / 0.3 next to an artist share of 0.2).
MASTER_WEIGHT, COMPOSITION_WEIGHT = 5, 3


def decide(song: dict, category: str) -> tuple[str, str | None]:
    """(status, refusal_reason) for a request. The artist's rules first, then the song's rights."""
    refused = song["rules"]["refused_categories"]
    if category in refused:
        return "refused", f"Refuzat: artistul nu acceptă {labels.category_noun(category)}"
    if song["rights"] == "excluded":
        return "refused", "Refuzat: piesa este exclusă din ofertă de casa de discuri"
    if song["rights"] != "clear":
        return "pending_approval", None
    return "draft_issued", None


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
