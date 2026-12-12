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


# piesa-doi is on offer, piesa-trei's rights are still to check, piesa-unu is not in the label's catalogue.
CATALOGUE = {"songs": [
    {"song_id": "piesa-doi", "rights": "clear", "tier": "new_release", "rules": {"artist_share": 0.2}},
    {"song_id": "piesa-trei", "rights": "to_check", "tier": "hit", "rules": {"artist_share": 0.2}},
]}


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    d = tmp_path_factory.mktemp("detect") / "data"
    mp = pytest.MonkeyPatch()
    mp.setenv("SYNC_NOW_DATA", str(d))
    for song_id, seed in SEEDS.items():
        S.write_song_folder(d / "songs", song_id, S.song(seed, 45.0), song_id.replace("-", " ").title())
    (d / "catalogue.json").write_text(json.dumps(CATALOGUE), encoding="utf-8")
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


def add_sale(data: Path, sale_id: str, song_id: str, status: str, licence_id: str | None,
             created_at: str = "2026-12-12T10:00:00Z", months: int = 12) -> None:
    from api.commerce import store
    conn = sqlite3.connect(data / "sales.db")
    conn.executescript(store.SCHEMA)
    sale = {"sale_id": sale_id, "licence_id": licence_id, "created_at": created_at,
            "customer_kind": "local_brand", "customer_name": "Cafeneaua Exemplu", "song_id": song_id,
            "status": status, "price": {"amount": 100, "currency": "EUR", "example": True},
            "use": {"platforms": ["tiktok"], "paid": False, "territory": "RO", "videos": 1, "months": months,
                    "mode": "standard"}}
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
    # a catalogue song with clear rights: on offer at the example price
    assert body["offerable"] is True and body["rights"] == "clear" and body["rights_label"] == "Drepturi verificate"
    offer = body["offer"]
    assert offer["song_id"] == "piesa-doi" and offer["customer_kind"] == "local_brand"
    assert offer["example"] is True and isinstance(offer["total"], int) and offer["currency"] == "EUR"
    from api.commerce.pricing import eur
    assert offer["label"] == eur(offer["total"])
    assert "exemplu" not in offer["label"]
    assert list((data / "detect").iterdir()) == []  # the upload is deleted


def test_detect_lists_only_active_drafts_for_that_song(client, data, clip):
    add_sale(data, "s_901", "piesa-doi", "draft_issued", "SN-2026-0901")
    add_sale(data, "s_902", "piesa-doi", "refused", None)
    add_sale(data, "s_903", "piesa-unu", "draft_issued", "SN-2026-0903")
    add_sale(data, "s_904", "piesa-doi", "revoked", "SN-2026-0904")
    # issued long ago for one month: its term is over, so it is no longer a draft for this song
    add_sale(data, "s_905", "piesa-doi", "draft_issued", "SN-2025-0905", created_at="2025-01-10T10:00:00Z",
             months=1)
    body = post(client, clip).json()
    assert body["has_draft"] is True
    assert body["drafts"] == [{"sale_id": "s_901", "licence_id": "SN-2026-0901",
                               "customer_name": "Cafeneaua Exemplu", "created_at": "2026-12-12T10:00:00Z"}]


def test_drafts_for_leaves_out_expired_drafts(data):
    add_sale(data, "s_906", "piesa-trei", "draft_issued", "SN-2025-0906", created_at="2025-03-01T10:00:00Z",
             months=3)
    assert routes_detect.drafts_for("piesa-trei") == []


def test_no_offer_when_rights_are_to_check(client, data, tmp_path):
    import soundfile as sf
    wav = tmp_path / "trei.wav"
    sf.write(wav, S.song(SEEDS["piesa-trei"], 45.0)[8 * S.SR: 20 * S.SR], S.SR)
    body = post(client, wav, ctype="audio/wav").json()
    assert body["found"] and body["song"]["song_id"] == "piesa-trei"
    assert body["offer"] is None and body["offerable"] is False
    assert body["rights"] == "to_check" and body["rights_label"] == "Drepturi de verificat"


def test_no_offer_when_the_song_is_not_in_the_catalogue(client, data, tmp_path):
    y = S.song(SEEDS["piesa-unu"], 45.0)[10 * S.SR: 22 * S.SR]
    body = post(client, S.to_mp4(S.add_noise(y, 12.0, seed=2), tmp_path / "unu.mp4")).json()
    assert body["found"] and body["song"]["song_id"] == "piesa-unu"
    assert body["offer"] is None and body["offerable"] is False
    assert body["rights"] == "not_in_catalogue" and body["rights_label"] == "Nu este în catalogul casei de discuri"


def test_rights_state_when_the_catalogue_cannot_be_read(data, monkeypatch):
    from api.commerce import catalogue

    def broken(song_id):
        raise OSError("catalogue.json")

    monkeypatch.setattr(catalogue, "get_song", broken)
    song = {"song_id": "piesa-doi", "title": "Piesa Doi", "found": True}
    body = routes_detect.answer({"found": True, "matches": [song]})
    assert body["offer"] is None and body["offerable"] is False
    assert body["rights"] == "unknown" and body["rights_label"].startswith("Drepturi neverificate")


def test_excluded_song_is_not_offered(data, monkeypatch):
    from api.commerce import catalogue, labels
    excluded = {"song_id": "piesa-doi", "rights": "excluded", "rights_label": labels.RIGHTS["excluded"]}
    monkeypatch.setattr(catalogue, "get_song", lambda song_id: excluded)
    body = routes_detect.answer({"found": True, "matches": [{"song_id": "piesa-doi", "found": True}]})
    assert body["offer"] is None and body["offerable"] is False
    assert body["rights"] == "excluded" and body["rights_label"] == "Scoasă din catalog"


def test_detect_unknown_sound(client, data, tmp_path):
    other = S.to_mp4(S.add_noise(S.song(777, 12.0), 10.0), tmp_path / "alta.mp4")
    body = post(client, other).json()
    assert body["found"] is False and body["song"] is None
    assert body["drafts"] == [] and body["has_draft"] is False and body["offer"] is None
    assert body["offerable"] is False and body["rights"] is None and body["rights_label"] is None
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


@pytest.mark.parametrize("how", ["missing", "not a number", "negative"])
def test_detect_needs_a_content_length(client, data, how):
    """Without a usable Content-Length the 200 MB cap could only be checked after reading the whole body: 411."""
    body = b"--x\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.mp4\"\r\n\r\nabc\r\n--x--\r\n"
    headers = {"content-type": "multipart/form-data; boundary=x"}
    if how == "missing":
        r = client.post("/api/detect", content=iter([body]), headers=headers)  # chunked, no length
    else:
        headers["content-length"] = "abc" if how == "not a number" else "-5"
        r = client.post("/api/detect", content=body, headers=headers)
    assert r.status_code == 411
    out = r.json()
    assert out["code"] == "length_required" and "Content-Length" in out["detail"]
    assert out["note"] == "Verificăm doar fișierul încărcat." and "!" not in out["detail"]
    assert not (data / "detect").exists() or list((data / "detect").iterdir()) == []


def test_detect_too_large_by_its_length(client):
    r = client.post("/api/detect", content=b"abc", headers={"content-type": "multipart/form-data; boundary=x",
                                                            "content-length": str(300 * 1024 * 1024)})
    assert r.status_code == 413 and r.json()["code"] == "too_large"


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
