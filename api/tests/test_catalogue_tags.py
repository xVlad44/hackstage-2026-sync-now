"""Automatic tags on each song of GET /api/catalogue (docs/api-notes/insights.md). Runs against a temporary data
directory; the app holds only the commerce router, which serves the catalogue."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

CATALOGUE = {"songs": [
    {"song_id": "t-full", "rights": "clear", "tier": "hit", "rules": {"refused_categories": [], "artist_share": 0.2}},
    {"song_id": "t-slow", "rights": "clear", "tier": "catalogue", "rules": {"artist_share": 0.2}},
    {"song_id": "t-bare", "rights": "to_check", "tier": "new_release", "rules": {"artist_share": 0.2}},
    {"song_id": "t-badmeta", "rights": "clear", "tier": "hit", "rules": {"artist_share": 0.2}},
]}

TAG_KEYS = {"moods", "tempo_bpm", "tempo_label", "energy", "energy_label", "language", "genre", "lyric_mood",
            "theme", "flags", "basis", "auto", "note"}
SONG_KEYS = {"song_id", "title", "artist", "tempo_bpm", "duration", "moods", "rights", "rights_label", "offered",
             "tier", "tier_label", "price", "rules", "has_analysis"}


def _write(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False), encoding="utf-8")


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path))
    _write(tmp_path / "catalogue.json", CATALOGUE)
    songs = tmp_path / "songs"
    _write(songs / "t-full" / "analysis.json", {
        "song_id": "t-full", "title": "Piesa plină", "artist": "Ton de probă", "tempo_bpm": 128.04, "duration": 180.0,
        "features": {"energy": 0.812, "moods": ["energetic", "bright"]}})
    _write(songs / "t-full" / "meta.json", {
        "song_id": "t-full", "source": "test",
        "notes": {"language": "ro", "genre": "pop", "lyric_mood": ["jucăuș", "  îndrăgostit  "],
                  "theme": "despre o vară la mare", "flags": ["alcohol", "not_a_flag"], "basis": "lyrics"}})
    _write(songs / "t-slow" / "analysis.json", {
        "song_id": "t-slow", "title": "Piesa lentă", "artist": "Ton de probă", "tempo_bpm": 82.0,
        "features": {"energy": 0.58}})
    _write(songs / "t-slow" / "meta.json", {"notes": {"language": "en", "genre": None, "lyric_mood": [],
                                                      "theme": None, "flags": [], "basis": "title"}})
    _write(songs / "t-badmeta" / "analysis.json", {
        "song_id": "t-badmeta", "title": "Piesa medie", "artist": "Ton de probă", "tempo_bpm": 105,
        "features": {"energy": 0.7, "moods": "warm"}})
    _write(songs / "t-badmeta" / "meta.json", "{ not json")
    # files the tags must never read or serve
    for sid in ("t-full", "t-slow"):
        _write(songs / sid / "captions.txt", "SECRET-CAPTION-LINE")
        _write(songs / sid / "video_text.json", {"description": "SECRET-VIDEO-TEXT"})
    return tmp_path


@pytest.fixture()
def client(data):
    from api.routes_commerce import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def songs(client) -> dict:
    r = client.get("/api/catalogue")
    assert r.status_code == 200, r.text
    return {s["song_id"]: s for s in r.json()["songs"]}


def test_catalogue_tags_full(client):
    tags = songs(client)["t-full"]["tags"]
    assert set(tags) == TAG_KEYS
    assert tags["moods"] == ["energetic", "bright"]
    assert tags["tempo_bpm"] == 128.0 and tags["tempo_label"] == "rapid"
    assert tags["energy"] == 0.81 and tags["energy_label"] == "ridicată"
    assert tags["language"] == "ro" and tags["genre"] == "pop"
    assert tags["lyric_mood"] == ["jucăuș", "îndrăgostit"]
    assert tags["theme"] == "despre o vară la mare"
    assert tags["flags"] == ["alcohol"]  # only the known flags
    assert tags["basis"] == "lyrics"
    assert tags["auto"] is True and tags["note"] == "Etichete automate, neverificate."


def test_catalogue_tags_partial_and_missing(client):
    by_id = songs(client)
    slow = by_id["t-slow"]["tags"]
    assert slow["tempo_label"] == "lent" and slow["energy_label"] == "calmă"
    assert slow["moods"] == [] and slow["language"] == "en" and slow["basis"] == "title"
    assert slow["genre"] is None and slow["theme"] is None and slow["lyric_mood"] == [] and slow["flags"] == []

    bare = by_id["t-bare"]["tags"]  # no analysis, no meta
    assert set(bare) == TAG_KEYS
    assert bare["tempo_bpm"] is None and bare["tempo_label"] is None
    assert bare["energy"] is None and bare["energy_label"] is None
    assert bare["moods"] == [] and bare["lyric_mood"] == [] and bare["flags"] == []
    assert bare["language"] is None and bare["basis"] is None and bare["auto"] is True

    bad = by_id["t-badmeta"]["tags"]  # broken meta.json, moods not a list
    assert bad["tempo_label"] == "mediu" and bad["energy_label"] == "medie"
    assert bad["moods"] == [] and bad["language"] is None and bad["basis"] is None


def test_catalogue_tags_never_serve_captions_or_video_text(client):
    text = client.get("/api/catalogue").text
    assert "SECRET-CAPTION-LINE" not in text and "SECRET-VIDEO-TEXT" not in text


def test_catalogue_keeps_existing_fields(client):
    full = songs(client)["t-full"]
    assert SONG_KEYS <= set(full)
    assert full["moods"] == ["energetic", "bright"] and full["tempo_bpm"] == 128.04  # untouched, unrounded
    assert full["title"] == "Piesa plină" and full["has_analysis"] is True


def test_catalogue_tags_without_the_matcher(client, monkeypatch):
    """When songbrain.match cannot be imported (another seat mid-edit), the tags fall back to a plain read."""
    import importlib

    from api.commerce import catalogue
    real = importlib.import_module

    def broken(name, *a, **k):
        if name == "songbrain.match":
            raise ImportError("mid-edit")
        return real(name, *a, **k)

    monkeypatch.setattr(catalogue.importlib, "import_module", broken)
    tags = songs(client)["t-full"]["tags"]
    assert tags["language"] == "ro" and tags["lyric_mood"] == ["jucăuș", "îndrăgostit"]
    assert tags["basis"] == "lyrics" and "alcohol" in tags["flags"]


def test_tag_bands():
    from api.commerce import catalogue
    assert [catalogue.tempo_label(v) for v in (None, 0, 94.9, 95, 119.9, 120)] == [
        None, None, "lent", "mediu", "mediu", "rapid"]
    assert [catalogue.energy_label(v) for v in (None, 0.64, 0.65, 0.749, 0.75)] == [
        None, "calmă", "medie", "medie", "ridicată"]
