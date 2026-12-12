"""Pins: a saved pick replayed for one exact scenario (api/pins.py, tools/demo_pin.py, docs/demo-pins.md).

The real songbrain.match builds the replayed candidates from a made-up catalogue in a temporary data folder; its
live `match` (the call that asks the model) is a spy, so a test can tell a replay from a live pick. Cutter, clip
measuring and render are stand-ins. Media is generated with ffmpeg; nothing is downloaded."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import songbrain.match as real_match
from api import pins
from api.jobs import recent_songs
from api.main import app
from common.paths import REPO_ROOT

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not on PATH")

_spec = importlib.util.spec_from_file_location("demo_pin", REPO_ROOT / "tools" / "demo_pin.py")
demo_pin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo_pin)

SONGS = [  # song_id, tempo, energy, moods, rights
    ("s-warm", 90.0, 0.45, ["warm", "easy"], "clear"),
    ("s-calm", 80.0, 0.3, ["calm", "soft"], "clear"),
    ("s-fast", 140.0, 0.85, ["energetic"], "clear"),
    ("s-mid", 110.0, 0.6, ["bright", "happy"], "clear"),
    ("s-gone", 100.0, 0.5, ["warm"], "to_check"),
]
DETECTED = {"id": "coffee", "label": "Cafea", "source": "model", "confidence": 0.8, "why": "o ceașcă"}
LIVE_IDS = ["s-mid", "s-calm", "s-warm"]


def _video(out: Path, src: str) -> Path:
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", f"{src}=size=160x288:rate=30:duration=1",
                    "-pix_fmt", "yuv420p", "-y", str(out)], check=True)
    return out


@pytest.fixture(scope="session")
def videos(tmp_path_factory) -> tuple[Path, Path]:
    d = tmp_path_factory.mktemp("pin_media")
    return _video(d / "a.mp4", "testsrc"), _video(d / "b.mp4", "testsrc2")


def _analysis(sid: str, tempo: float, energy: float, moods: list[str]) -> dict:
    beat = 60.0 / tempo
    beats = [round(0.5 + i * beat, 3) for i in range(64)]
    return {"song_id": sid, "title": sid, "artist": "Test", "duration": 120.0, "tempo_bpm": tempo, "beats": beats,
            "downbeats": beats[::4],
            "phrases": [{"index": 0, "start": 0.5, "end": round(0.5 + 16 * beat, 3), "bars": 4, "energy": energy,
                         "section": "chorus"}],
            "sections": [], "words": [], "features": {"energy": energy, "moods": moods}}


@pytest.fixture()
def data(tmp_path, monkeypatch, videos) -> Path:
    d = tmp_path / "data"
    for sub in ("clips/preloaded", "renders", "cuts"):
        (d / sub).mkdir(parents=True)
    entries = []
    for sid, tempo, energy, moods, rights in SONGS:
        (d / "songs" / sid).mkdir(parents=True)
        (d / "songs" / sid / "analysis.json").write_text(json.dumps(_analysis(sid, tempo, energy, moods)))
        entries.append({"song_id": sid, "rights": rights, "tier": "hit", "rules": {}})
    (d / "catalogue.json").write_text(json.dumps({"songs": entries}))
    shutil.copy(videos[0], d / "clips/preloaded/a_first.mp4")
    shutil.copy(videos[0], d / "clips/own.mp4")
    shutil.copy(videos[1], d / "clips/other.mp4")
    monkeypatch.setenv("SYNC_NOW_DATA", str(d))
    monkeypatch.setenv("SYNC_NOW_WEB_DIST", str(tmp_path / "no-dist"))
    monkeypatch.delenv("SYNC_NOW_PINS", raising=False)
    return d


class Seats:
    def __init__(self, monkeypatch, data: Path, videos):
        self.live_calls: list[dict] = []
        self.cut_targets: list[float] = []

        def live_match(**kwargs):  # stands for the live pick, the call that asks the model
            self.live_calls.append(kwargs)
            return {"candidates": [{"song_id": sid, "score": round(0.9 - i / 10, 2), "reasons": [f"Live {sid}."],
                                    "cut": {"song_id": sid, "length": kwargs.get("clip_length") or 15.0}}
                                   for i, sid in enumerate(LIVE_IDS)],
                    "explain": {"status": "done", "source": "model", "backend": "cli", "model": "stand-in",
                                "saw_frames": True, "clip_summary": "O ceașcă pe o masă.", "note": None,
                                "elapsed_s": 6.0,
                                "songs": [{"song_id": sid, "fit": 0.8, "reason": f"Live {sid}."} for sid in LIVE_IDS]},
                    "detected_category": DETECTED, "category_used": kwargs.get("category") or "coffee"}

        def choose_cut(analysis, target_length=15.0, prefer="chorus"):
            self.cut_targets.append(target_length)
            return {"song_id": analysis["song_id"], "start": 0.5, "end": 0.5 + target_length,
                    "length": target_length, "fade_in": 0.02, "fade_out": 0.35, "beats": [0.0], "downbeats": [0.0],
                    "reason": "stand-in"}

        def render_cut(cut):
            wav = data / "cuts" / f"{cut['song_id']}.wav"
            wav.write_bytes(b"RIFF" + b"\0" * 200)
            return {**cut, "audio_path": f"cuts/{wav.name}"}

        def render(job):
            out = data / "renders" / f"{job['job_id']}.mp4"
            shutil.copy(videos[0], out)
            return {"job_id": job["job_id"], "status": "done", "video_path": f"renders/{out.name}", "duration": 1.0,
                    "shots": [], "elapsed_s": 0.01, "error": None}

        monkeypatch.setitem(sys.modules, "songbrain.match", real_match)
        monkeypatch.setattr(real_match, "match", live_match)
        for name, attrs in {
            "cutter.cut": {"choose_cut": choose_cut, "render_cut": render_cut},
            "sync.render": {"render": render},
            "sync.clipinfo": {"describe": lambda p: {"duration": 1.0, "shots": [{"start": 0.0, "end": 1.0}],
                                                     "motion": 0.3, "brightness": 0.5, "warmth": 0.6}},
        }.items():
            mod = types.ModuleType(name)
            for k, v in attrs.items():
                setattr(mod, k, v)
            monkeypatch.setitem(sys.modules, name, mod)


@pytest.fixture()
def seats(monkeypatch, data, videos) -> Seats:
    return Seats(monkeypatch, data, videos)


@pytest.fixture()
def client(data, seats) -> TestClient:
    recent_songs.clear()
    yield TestClient(app)
    recent_songs.clear()


def make_pin(brief: str | None, clip: str | None, category: str | None, songs: list[tuple[str, float, str]],
             data: Path, clip_summary: str | None = "O ceașcă pe o masă de lemn.", detected: dict | None = DETECTED,
             label: str = "") -> dict:
    sha = pins.clip_sha1(data / clip) if clip else None
    pin = {"key": pins.pin_key(brief, sha, category), "brief": brief, "clip_sha1": sha, "clip_path": clip,
           "category_sent": category, "created_at": "2026-12-12T18:00:00", "label": label, "picked_by": "model",
           "candidates": [{"song_id": s, "score": sc, "reason": r} for s, sc, r in songs],
           "clip_summary": clip_summary, "saw_frames": True, "detected_category": detected}
    pins.save(pin)
    return pin


PINNED = [("s-warm", 0.93, "Caldă, ca o cafea de dimineață."), ("s-calm", 0.81, "Liniștită."),
          ("s-fast", 0.6, "Un contrast alert.")]


def last_log(data: Path) -> dict:
    return json.loads((data / "logs" / "match.jsonl").read_text(encoding="utf-8").splitlines()[-1])


def wait_jobs(client: TestClient, body: dict) -> None:
    for c in body["candidates"]:
        t_end = time.time() + 10
        while client.get(f"/api/jobs/{c['job_id']}").json()["status"] not in ("done", "failed"):
            assert time.time() < t_end
            time.sleep(0.02)


# ---------------------------------------------------------------------------------------------------------------- key


def test_brief_normalisation_and_key():
    assert pins.normalise_brief("  Promo de TOAMNĂ,  pentru o cafenea!! ") == "promo de toamna pentru o cafenea"
    assert pins.normalise_brief("Cafea și ţuică — ș/ş ț/ţ") == "cafea si tuica s s t t"
    assert pins.normalise_brief("black-friday_deals") == "black friday deals"
    assert pins.normalise_brief(None) == pins.normalise_brief("") == pins.normalise_brief(" ?! ") == ""
    key = pins.pin_key("Promo de toamnă!", "abc", "coffee")
    assert key == pins.pin_key("promo   de TOAMNA", "abc", "coffee")
    others = {pins.pin_key("promo de toamna", None, "coffee"), pins.pin_key("promo de toamna", "abc", None),
              pins.pin_key("promo de vara", "abc", "coffee"), pins.pin_key("promo de toamna", "abd", "coffee")}
    assert key not in others and len(others) == 4
    assert pins.pin_key(None, "abc", None) == pins.pin_key("", "abc", None)


# ---------------------------------------------------------------------------------------------------------------- hit


def test_hit_replays_the_pinned_songs_without_the_model(client, seats, data):
    pin = make_pin("Promo de toamnă", "clips/own.mp4", "coffee", PINNED, data)
    recent_songs.add(["s-warm", "s-calm"])  # shown just before: a pin ignores this memory
    r = client.post("/api/match", json={"brief": "promo de TOAMNA!", "clip_path": "clips/own.mp4",
                                        "category": "coffee", "customer_kind": "local_brand"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert seats.live_calls == []  # the model is never asked
    assert body["pinned"] is True
    assert [c["song_id"] for c in body["candidates"]] == ["s-warm", "s-calm", "s-fast"]
    assert [c["score"] for c in body["candidates"]] == [0.93, 0.81, 0.6]
    for c, (_, _, reason) in zip(body["candidates"], PINNED):
        assert c["reasons"][0] == reason and c["reasons"][1].startswith("Tempo ")
        assert c["cut"]["song_id"] == c["song_id"]
    assert len(seats.cut_targets) == 3 and all(abs(t - 1.0) < 0.1 for t in seats.cut_targets)  # this clip's length
    assert body["detected_category"] == DETECTED and body["category_used"] == "coffee"
    assert body["explain"]["source"] == "pin" and body["explain"]["status"] == "done"
    assert recent_songs.ids() == ["s-warm", "s-calm"]  # not fed by the pin
    line = last_log(data)
    assert line["picked_by"] == "pin" and line["pin_key"] == pin["key"]
    assert line["customer_kind"] == "local_brand" and [c["song_id"] for c in line["candidates"]] == \
        ["s-warm", "s-calm", "s-fast"]
    # the same bytes under another file name are the same scenario
    shutil.copy(data / "clips/own.mp4", data / "clips/copy.mp4")
    r = client.post("/api/match", json={"brief": "Promo de toamnă", "clip_path": "clips/copy.mp4",
                                        "category": "coffee"})
    assert r.json()["pinned"] is True and seats.live_calls == []


def test_match_and_render_hit_has_the_explanation_ready_at_once(client, seats, data):
    pin = make_pin("Cafenea de cartier", None, None, PINNED, data)
    body = client.post("/api/match-and-render", json={"brief": "cafenea de cartier."}).json()
    assert seats.live_calls == [] and body["pinned"] is True and body["preloaded"] is True
    assert "explain" not in body
    assert [c["song_id"] for c in body["candidates"]] == ["s-warm", "s-calm", "s-fast"]
    rec = client.get(f"/api/explain/{body['explain_id']}").json()  # no polling needed
    assert rec["status"] == "done" and rec["source"] == "pin" and rec["pin_key"] == pin["key"]
    assert rec["clip_summary"] == "O ceașcă pe o masă de lemn."
    assert rec["songs"] == [{"song_id": s, "fit": f, "reason": r} for s, f, r in PINNED]
    assert body["detected_category"] == DETECTED and body["category_used"] == "coffee"
    wait_jobs(client, body)


# --------------------------------------------------------------------------------------------------------------- miss


def test_miss_goes_live(client, seats, data):
    body = client.post("/api/match", json={"brief": "promo de toamnă"}).json()  # no pins folder at all
    assert body["pinned"] is False and len(seats.live_calls) == 1
    assert [c["song_id"] for c in body["candidates"]] == LIVE_IDS
    assert recent_songs.ids() == LIVE_IDS
    assert last_log(data)["picked_by"] == "model" and last_log(data)["pin_key"] is None
    make_pin("altceva", None, None, PINNED, data)
    body = client.post("/api/match-and-render", json={"brief": "promo de toamnă"}).json()
    assert body["pinned"] is False and len(seats.live_calls) == 2
    wait_jobs(client, body)


def test_other_clip_brief_or_category_misses(client, seats, data):
    make_pin("Promo de toamnă", "clips/own.mp4", "coffee", PINNED, data)
    asks = [
        {"brief": "Promo de vară", "clip_path": "clips/own.mp4", "category": "coffee"},  # other brief
        {"brief": "Promo de toamnă", "clip_path": "clips/other.mp4", "category": "coffee"},  # other clip
        {"brief": "Promo de toamnă", "clip_path": "clips/own.mp4"},  # no category
        {"brief": "Promo de toamnă", "clip_path": "clips/own.mp4", "category": "tech"},  # other category
        {"brief": "Promo de toamnă", "category": "coffee"},  # no clip
    ]
    for n, ask in enumerate(asks, 1):
        body = client.post("/api/match", json=ask).json()
        assert body["pinned"] is False, ask
        assert len(seats.live_calls) == n, ask


def test_a_song_no_longer_on_offer_is_dropped_and_filled(client, seats, data):
    make_pin("Promo de toamnă", None, "coffee",
             [("s-gone", 0.95, "Nu mai e oferită."), ("s-warm", 0.9, "Caldă."), ("s-calm", 0.8, "Calmă.")], data)
    body = client.post("/api/match", json={"brief": "Promo de toamnă", "category": "coffee"}).json()
    assert body["pinned"] is True and seats.live_calls == []
    ids = [c["song_id"] for c in body["candidates"]]
    assert ids[:2] == ["s-warm", "s-calm"] and len(ids) == 3 and "s-gone" not in ids
    assert body["candidates"][2]["reasons"][-1] == pins.FILL_REASON
    assert [s["song_id"] for s in body["explain"]["songs"]] == ["s-warm", "s-calm"]
    # no pinned song left on offer: the pin is ignored and the live pick answers
    make_pin("Doar piese scoase", None, None, [("s-gone", 0.9, "x"), ("nu-exista", 0.8, "y")], data)
    body = client.post("/api/match", json={"brief": "doar piese scoase"}).json()
    assert body["pinned"] is False and len(seats.live_calls) == 1


def test_pins_off_switch(client, seats, data, monkeypatch):
    make_pin("Promo de toamnă", None, None, PINNED, data)
    monkeypatch.setenv("SYNC_NOW_PINS", "off")
    body = client.post("/api/match", json={"brief": "Promo de toamnă"}).json()
    assert body["pinned"] is False and len(seats.live_calls) == 1
    monkeypatch.setenv("SYNC_NOW_PINS", "on")
    assert client.post("/api/match", json={"brief": "Promo de toamnă"}).json()["pinned"] is True


def test_a_new_pin_is_seen_without_a_restart(client, seats, data):
    ask = {"brief": "Promo de toamnă", "clip_path": "clips/own.mp4"}
    assert client.post("/api/match", json=ask).json()["pinned"] is False
    pin = make_pin("Promo de toamnă", "clips/own.mp4", None, PINNED, data)
    assert client.post("/api/match", json=ask).json()["pinned"] is True
    assert pins.delete(pin["key"])
    assert client.post("/api/match", json=ask).json()["pinned"] is False
    assert len(seats.live_calls) == 2


def test_a_broken_replay_falls_back_to_live(client, seats, data, monkeypatch):
    make_pin("Promo de toamnă", None, None, PINNED, data)

    def boom(*a, **k):
        raise RuntimeError("cutter exploded")

    monkeypatch.setattr(real_match, "candidates_from_picks", boom)
    body = client.post("/api/match", json={"brief": "Promo de toamnă"}).json()
    assert body["pinned"] is False and len(seats.live_calls) == 1


# --------------------------------------------------------------------------------------------------------------- tool


def test_tool_recent_pin_list_check_unpin(client, seats, data, capsys):
    ask = {"brief": "Promo de toamnă", "clip_path": "clips/own.mp4", "category": "coffee"}
    client.post("/api/match", json=ask)  # log line 1, live
    client.post("/api/match", json={"brief": "Cafenea de cartier"})  # log line 2, live
    capsys.readouterr()

    assert demo_pin.main(["recent"]) == 0
    out = capsys.readouterr().out
    assert "   1  " in out and "   2  " in out and "picked by model" in out and "own.mp4" in out
    assert "category sent coffee, used coffee" in out and "1. s-mid 0.90   2. s-calm 0.80" in out

    assert demo_pin.main(["pin", "1", "--label", "Scena 1: cafea"]) == 0
    key = pins.pin_key("Promo de toamnă", pins.clip_sha1(data / "clips/own.mp4"), "coffee")
    assert key in capsys.readouterr().out
    saved = json.loads((data / "pins" / f"{key}.json").read_text(encoding="utf-8"))
    assert saved["label"] == "Scena 1: cafea" and saved["clip_summary"] == "O ceașcă pe o masă."
    assert saved["detected_category"] == DETECTED and saved["category_sent"] == "coffee"
    assert [c["song_id"] for c in saved["candidates"]] == LIVE_IDS and saved["candidates"][0]["reason"] == "Live s-mid."

    body = client.post("/api/match", json=ask).json()  # the server sees it at once
    assert body["pinned"] is True and len(seats.live_calls) == 2
    assert [c["song_id"] for c in body["candidates"]] == LIVE_IDS
    assert body["candidates"][0]["reasons"][0] == "Live s-mid." and body["candidates"][0]["score"] == 0.9

    assert demo_pin.main(["list"]) == 0
    out = capsys.readouterr().out
    assert key in out and "Scena 1: cafea" in out and "own.mp4" in out
    assert demo_pin.main(["check"]) == 0
    out = capsys.readouterr().out
    assert "OK" in out and "replays as pinned" in out

    cat = json.loads((data / "catalogue.json").read_text())
    cat["songs"][1]["rights"] = "to_check"  # s-calm
    (data / "catalogue.json").write_text(json.dumps(cat))
    assert demo_pin.main(["check"]) == 1
    out = capsys.readouterr().out
    assert "s-calm NOT ON OFFER (rights to_check)" in out and "replays 2 of 3" in out
    shutil.copy(data / "clips/other.mp4", data / "clips/own.mp4")
    assert demo_pin.main(["check"]) == 1
    assert "CHANGED" in capsys.readouterr().out

    assert demo_pin.main(["pin", "2"]) == 0
    assert demo_pin.main(["pin", "99"]) == 1
    capsys.readouterr()
    assert demo_pin.main(["unpin", key]) == 0
    assert demo_pin.main(["unpin", key]) == 1
    capsys.readouterr()
    demo_pin.main(["list"])
    assert key not in capsys.readouterr().out
    assert demo_pin.main(["unpin", "--all"]) == 0
    assert "removed 1" in capsys.readouterr().out
    demo_pin.main(["list"])
    assert "no pins" in capsys.readouterr().out
