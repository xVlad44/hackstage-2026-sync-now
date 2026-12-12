"""api/routes_detect.py through a small FastAPI app that holds only this router. Generated sound only."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "songbrain" / "tests"))
import synth_songs as S  # noqa: E402

from api import routes_detect  # noqa: E402

pytestmark = pytest.mark.skipif(S.FFMPEG is None, reason="ffmpeg not on PATH")

SEEDS = {"piesa-unu": 101, "piesa-doi": 202, "piesa-trei": 303}


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    d = tmp_path_factory.mktemp("detect") / "data"
    mp = pytest.MonkeyPatch()
    mp.setenv("SYNC_NOW_DATA", str(d))
    for song_id, seed in SEEDS.items():
        S.write_song_folder(d / "songs", song_id, S.song(seed, 45.0), song_id.replace("-", " ").title())
    yield d
    mp.undo()


@pytest.fixture(scope="module")
def client(data):
    app = FastAPI()
    app.include_router(routes_detect.router)
    return TestClient(app)


@pytest.fixture(scope="module")
def clip(data, tmp_path_factory) -> Path:
    y = S.song(SEEDS["piesa-doi"], 45.0)[int(12.0 * S.SR): int(24.0 * S.SR)]
    return S.to_mp4(S.add_noise(y, 12.0, seed=1), tmp_path_factory.mktemp("clips") / "reclama.mp4")


def add_sale(data: Path, sale_id: str, song_id: str, status: str, licence_id: str | None) -> None:
    from api.commerce import store
    conn = sqlite3.connect(data / "sales.db")
    conn.executescript(store.SCHEMA)
    sale = {"sale_id": sale_id, "licence_id": licence_id, "created_at": "2026-12-12T10:00:00Z",
            "customer_kind": "local_brand", "customer_name": "Cafeneaua Exemplu", "song_id": song_id,
            "status": status, "price": {"amount": 100, "currency": "EUR", "example": True}}
    conn.execute("INSERT INTO sales (sale_id, licence_id, created_at, customer_kind, song_id, status, amount, data) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (sale_id, licence_id, sale["created_at"], "local_brand", song_id, status, 100, json.dumps(sale)))
    conn.commit()
    conn.close()


def post(client: TestClient, path: Path, name: str | None = None, ctype: str = "video/mp4"):
    with open(path, "rb") as fh:
        return client.post("/api/detect", files={"file": (name or path.name, fh, ctype)})


def test_status_before_any_build(client, data):
    st = client.get("/api/detect/status").json()
    assert st == {"songs_indexed": 0, "built_at": None, "building": False, "songs_available": 3}


def test_detect_finds_the_song_and_no_draft(client, data, clip):
    r = post(client, clip)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["found"] is True
    song = body["song"]
    assert song["song_id"] == "piesa-doi" and song == body["matches"][0]
    assert abs(song["offset_s"] - 12.0) < 0.5
    assert abs(song["song_start_s"] - (12.0 + song["clip_start_s"])) < 0.5
    assert 0.5 <= song["confidence"] <= 1.0
    assert body["drafts"] == [] and body["has_draft"] is False and body["drafts_checked"] is True
    assert body["note"] == "Verificăm doar fișierul încărcat."
    try:
        from api.commerce import pricing  # noqa: F401
    except Exception:  # noqa: BLE001
        assert body["offer"] is None
    else:
        offer = body["offer"]
        assert offer["song_id"] == "piesa-doi" and offer["customer_kind"] == "local_brand"
        assert offer["example"] is True and isinstance(offer["total"], int) and offer["currency"] == "EUR"
        assert "exemplu" in offer["label"]
    assert list((data / "detect").iterdir()) == []  # the upload is deleted


def test_detect_lists_only_issued_drafts_for_that_song(client, data, clip):
    add_sale(data, "s_901", "piesa-doi", "draft_issued", "SN-2026-0901")
    add_sale(data, "s_902", "piesa-doi", "refused", None)
    add_sale(data, "s_903", "piesa-unu", "draft_issued", "SN-2026-0903")
    body = post(client, clip).json()
    assert body["has_draft"] is True
    assert body["drafts"] == [{"sale_id": "s_901", "licence_id": "SN-2026-0901",
                               "customer_name": "Cafeneaua Exemplu", "created_at": "2026-12-12T10:00:00Z"}]


def test_detect_unknown_sound(client, data, tmp_path):
    other = S.to_mp4(S.add_noise(S.song(777, 12.0), 10.0), tmp_path / "alta.mp4")
    body = post(client, other).json()
    assert body["found"] is False and body["song"] is None
    assert body["drafts"] == [] and body["has_draft"] is False and body["offer"] is None
    assert body["note"] == "Verificăm doar fișierul încărcat."


def test_detect_audio_file(client, data, tmp_path):
    import soundfile as sf
    wav = tmp_path / "sunet.wav"
    sf.write(wav, S.song(SEEDS["piesa-trei"], 45.0)[5 * S.SR: 15 * S.SR], S.SR)
    body = post(client, wav, ctype="audio/wav").json()
    assert body["found"] and body["song"]["song_id"] == "piesa-trei"


def test_detect_no_audio(client, data, tmp_path):
    r = post(client, S.to_mp4(None, tmp_path / "mut.mp4", seconds=4))
    assert r.status_code == 422
    assert r.json()["code"] == "no_audio" and "sunet" in r.json()["detail"]
    assert list((data / "detect").iterdir()) == []


def test_detect_too_short(client, data, tmp_path):
    r = post(client, S.to_mp4(S.song(1, 2.0), tmp_path / "scurt.mp4"))
    assert r.status_code == 422
    assert r.json()["code"] == "too_short" and "3 secunde" in r.json()["detail"]


def test_detect_needs_a_file(client):
    r = client.post("/api/detect", data={"x": "1"})
    assert r.status_code == 422 and r.json()["code"] == "no_file"


def test_detect_empty_file(client, tmp_path):
    empty = tmp_path / "gol.mp4"
    empty.write_bytes(b"")
    r = post(client, empty)
    assert r.status_code == 422 and r.json()["code"] == "empty"


def test_status_and_rebuild(client, data):
    st = client.get("/api/detect/status").json()
    assert st["songs_indexed"] == 3 and st["building"] is False and st["built_at"]
    r = client.post("/api/detect/rebuild?wait=true").json()
    assert r["started"] is True and r["songs_indexed"] == 3 and r["building"] is False
