"""The label's catalogue (shape 6) joined with each song's analysis (shape 1). Read fresh on each call: the files
are small and other seats may rewrite them while the server runs."""
from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

from common.paths import data_dir

from . import controls, labels, pricing

# Automatic tags per song. Tempo and energy come from the analysis; the analysis's energy values are bunched
# between about 0.55 and 0.9, so the energy bands are cut inside that range rather than at thirds of 0..1.
TEMPO_SLOW_BELOW, TEMPO_FAST_FROM = 95.0, 120.0
ENERGY_CALM_BELOW, ENERGY_HIGH_FROM = 0.65, 0.75
TAGS_NOTE = "Etichete automate, neverificate."


def _read_json(path: Path) -> dict | None:
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def tempo_label(bpm: float | None) -> str | None:
    if bpm is None or bpm <= 0:
        return None
    return "lent" if bpm < TEMPO_SLOW_BELOW else "rapid" if bpm >= TEMPO_FAST_FROM else "mediu"


def energy_label(energy: float | None) -> str | None:
    if energy is None:
        return None
    return "calmă" if energy < ENERGY_CALM_BELOW else "ridicată" if energy >= ENERGY_HIGH_FROM else "medie"


def _strings(value: Any) -> list[str]:
    return [" ".join(v.split()) for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


def _song_notes(song_id: str) -> dict:
    """The label's notes on a song (songs/<id>/meta.json, "notes"), cleaned the way the matcher cleans them
    (songbrain.match.load_notes) plus "basis". Only "notes" is read from meta.json; no lyric or caption file is."""
    meta = _read_json(data_dir() / "songs" / song_id / "meta.json")
    raw = meta.get("notes") if isinstance(meta, dict) else None
    if not isinstance(raw, dict):
        return {}
    try:
        notes = dict(importlib.import_module("songbrain.match").load_notes(song_id))
    except Exception:  # noqa: BLE001 - the matcher's seat may be mid-edit; fall back to a plain read
        notes = {k: " ".join(raw[k].split()) for k in ("language", "genre", "theme")
                 if isinstance(raw.get(k), str) and raw[k].strip()}
        notes["lyric_mood"] = _strings(raw.get("lyric_mood"))[:5]
        notes["flags"] = list(dict.fromkeys(_strings(raw.get("flags"))))
    basis = raw.get("basis")
    notes["basis"] = basis.strip() if isinstance(basis, str) and basis.strip() else None
    return notes


def song_tags(song_id: str, analysis: dict) -> dict:
    """{"moods", "tempo_bpm", "tempo_label", "energy", "energy_label", "language", "genre", "lyric_mood", "theme",
    "flags", "basis", "auto": true, "note"}. A missing source gives null or an empty list."""
    features = analysis.get("features") if isinstance(analysis.get("features"), dict) else {}
    bpm = _number(analysis.get("tempo_bpm"))
    bpm = round(bpm, 1) if bpm is not None and bpm > 0 else None
    energy = _number(features.get("energy"))
    energy = round(min(max(energy, 0.0), 1.0), 2) if energy is not None else None
    notes = _song_notes(song_id)
    return {
        "moods": _strings(features.get("moods")),
        "tempo_bpm": bpm,
        "tempo_label": tempo_label(bpm),
        "energy": energy,
        "energy_label": energy_label(energy),
        "language": notes.get("language"),
        "genre": notes.get("genre"),
        "lyric_mood": list(notes.get("lyric_mood") or []),
        "theme": notes.get("theme"),
        "flags": list(notes.get("flags") or []),
        "basis": notes.get("basis"),
        "auto": True,
        "note": TAGS_NOTE,
    }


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
        "tags": song_tags(song_id, analysis),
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
