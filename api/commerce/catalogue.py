"""The label's catalogue (shape 6) joined with each song's analysis (shape 1). Read fresh on each call: the files
are small and other seats may rewrite them while the server runs."""
from __future__ import annotations

import json
from pathlib import Path

from common.paths import data_dir

from . import controls, labels, pricing


def _read_json(path: Path) -> dict | None:
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _song_view(entry: dict, overrides: dict[str, str] | None = None, artist_price: int | None = None) -> dict:
    """One song. `rules.categories` holds the effective mode per industry (the catalogue's starting modes with the
    console's overrides on top); `refused_categories` is derived from it, in the catalogue's order first."""
    song_id = entry["song_id"]
    analysis = _read_json(data_dir() / "songs" / song_id / "analysis.json") or {}
    rules = entry.get("rules") or {}
    start_refused = list(rules.get("refused_categories") or [])
    modes = {**controls.starting_modes(start_refused, rules.get("approval_categories")), **(overrides or {})}
    refused = [c for c in start_refused if modes.get(c, controls.REFUSED) == controls.REFUSED]
    refused += [c for c, m in modes.items() if m == controls.REFUSED and c not in refused]
    approval = [c for c, m in modes.items() if m == controls.APPROVAL]
    rights = entry.get("rights", "to_check")
    tier = entry.get("tier", "catalogue")
    return {
        "song_id": song_id,
        "title": analysis.get("title") or song_id,
        "artist": analysis.get("artist") or "",
        "tempo_bpm": analysis.get("tempo_bpm"),
        "duration": analysis.get("duration"),
        "moods": (analysis.get("features") or {}).get("moods", []),
        "rights": rights,
        "rights_label": labels.RIGHTS.get(rights, rights),
        "offered": rights == "clear",
        "tier": tier,
        "tier_label": labels.TIERS.get(tier, tier),
        "price": pricing.song_price(tier, artist_price),
        "rules": {
            "refused_categories": refused,
            "refused_labels": [labels.category_label(c) for c in refused],
            "categories": modes,
            "approval_categories": approval,
            "approval_labels": [labels.category_label(c) for c in approval],
            "artist_share": float(rules.get("artist_share", 0.2)),
            **({"master_share": rules["master_share"]} if "master_share" in rules else {}),
            **({"composition_share": rules["composition_share"]} if "composition_share" in rules else {}),
        },
        "has_analysis": bool(analysis),
    }


def load_catalogue() -> list[dict]:
    raw = _read_json(data_dir() / "catalogue.json") or {}
    stored = controls.overrides()
    prices = controls.price_overrides()
    return [_song_view(e, stored.get(e["song_id"]), prices.get(e["song_id"]))
            for e in raw.get("songs", []) if e.get("song_id")]


def get_song(song_id: str) -> dict | None:
    for song in load_catalogue():
        if song["song_id"] == song_id:
            return song
    return None
