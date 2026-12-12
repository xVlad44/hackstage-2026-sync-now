"""The phone sends no category: POST /api/match and /api/match-and-render detect it, say when to ask
(category_confirm), let the customer's correction win (category_confirmed) and say who picked (picked_by).

The real songbrain.match runs on a made-up catalogue in a temporary data folder. No model is ever reached: the
feature ranking answers unless a test hands the matcher a fake explainer (look and pick answered here). Cutter, clip
measuring and render are stand-ins. Media is generated with ffmpeg; nothing is downloaded."""
from __future__ import annotations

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
from songbrain import llm

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not on PATH")

SONGS = [("s-warm", 90.0, 0.45, ["warm", "easy"]), ("s-calm", 80.0, 0.3, ["calm", "soft"]),
         ("s-fast", 140.0, 0.85, ["energetic"]), ("s-mid", 110.0, 0.6, ["bright", "happy"])]
NOT_NEEDED = {"needed": False, "reason": None, "suggestions": []}
NO_SIGNAL = {"needed": True, "reason": "no_signal", "suggestions": [], "basis": "none"}
PICKED_BY = {"model": "Piese alese de Claude, din cuvintele tale",
             "model_clip": "Piese alese de Claude, din cadrele clipului",
             "model_both": "Piese alese de Claude, din cuvintele tale și din cadrele clipului",
             "features": "Piese alese după măsurători audio",
             "pin": "Piese alese de Claude la repetiție. Tăierea și montajul se fac acum."}


def not_needed(basis: str) -> dict:
    return {**NOT_NEEDED, "basis": basis}


@pytest.fixture(scope="session")
def video(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("cat_media") / "a.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x288:rate=30:duration=1",
                    "-pix_fmt", "yuv420p", "-y", str(out)], check=True)
    return out


def _analysis(sid: str, tempo: float, energy: float, moods: list[str]) -> dict:
    beat = 60.0 / tempo
    beats = [round(0.5 + i * beat, 3) for i in range(64)]
    return {"song_id": sid, "title": sid, "artist": "Test", "duration": 120.0, "tempo_bpm": tempo, "beats": beats,
            "downbeats": beats[::4],
            "phrases": [{"index": 0, "start": 0.5, "end": round(0.5 + 16 * beat, 3), "bars": 4, "energy": energy,
                         "section": "chorus"}],
            "sections": [], "words": [], "features": {"energy": energy, "moods": moods}}


class FakeExplainer:
    """Stands in for songbrain.explain inside the matcher: the look and the pick answer what a test sets."""

    def __init__(self, look: dict | None = None, pick: dict | None = None):
        self.look_calls: list[dict] = []
        self.pick_calls: list[dict] = []
        self._look = look or {"status": "none", "elapsed_s": 0.0}
        self._pick = pick or {"ok": True, "model": "claude-fake", "elapsed_s": 0.4, "category": None,
                              "picks": [{"song_id": "s-mid", "fit": 0.9, "reason": "Veselă, pentru o doză rece."}]}

    def look(self, backend, clip_path, info, categories):
        self.look_calls.append({"clip_path": clip_path})
        return dict(self._look, elapsed_s=0.3) if clip_path else {"status": "none", "elapsed_s": 0.0}

    def pick(self, backend, songs, **kwargs):
        self.pick_calls.append(kwargs)
        return dict(self._pick)

    @staticmethod
    def feature_songs(candidates):
        return [{"song_id": c["song_id"], "fit": c["score"], "reason": c["reasons"][0]} for c in candidates]


def look_reads(cid: str, confidence: float, product: str = "o doză de suc", why: str = "o doză",
               summary: str = "O doză pe o masă.") -> dict:
    return {"status": "ok", "model": "claude-look", "saw_frames": True, "clip_summary": summary,
            "category": {"id": cid, "confidence": confidence, "why": why}, "product": product,
            "ad_needs": "avânt", "note": None}


@pytest.fixture()
def data(tmp_path, monkeypatch, video) -> Path:
    d = tmp_path / "data"
    for sub in ("clips/preloaded", "renders", "cuts"):
        (d / sub).mkdir(parents=True)
    entries = []
    for sid, tempo, energy, moods in SONGS:
        (d / "songs" / sid).mkdir(parents=True)
        (d / "songs" / sid / "analysis.json").write_text(json.dumps(_analysis(sid, tempo, energy, moods)))
        entries.append({"song_id": sid, "rights": "clear", "tier": "hit",
                        "rules": {"approval_categories": ["alcohol", "tobacco", "betting"],
                                  "refused_categories": ["politics"]}})
    (d / "catalogue.json").write_text(json.dumps({"songs": entries}))
    shutil.copy(video, d / "clips/preloaded/a_first.mp4")
    shutil.copy(video, d / "clips/own.mp4")
    monkeypatch.setenv("SYNC_NOW_DATA", str(d))
    monkeypatch.setenv("SYNC_NOW_WEB_DIST", str(tmp_path / "no-dist"))
    monkeypatch.delenv("SYNC_NOW_PINS", raising=False)
    monkeypatch.delenv("SYNC_NOW_ACCESS_KEY", raising=False)  # the laptop's .env may switch the demo gate on
    return d


class Seats:
    def __init__(self, monkeypatch, data: Path, video: Path):
        self.live_calls: list[dict] = []
        self.explainer: FakeExplainer | None = None  # None: no backend, the feature ranking answers
        live = real_match.match

        def spy(**kwargs):
            self.live_calls.append(kwargs)
            return live(**kwargs)

        def choose_cut(analysis, target_length=15.0, prefer="chorus"):
            return {"song_id": analysis["song_id"], "start": 0.5, "end": 0.5 + target_length,
                    "length": target_length, "fade_in": 0.02, "fade_out": 0.35, "beats": [0.0], "downbeats": [0.0],
                    "reason": "stand-in"}

        def render_cut(cut):
            wav = data / "cuts" / f"{cut['song_id']}.wav"
            wav.write_bytes(b"RIFF" + b"\0" * 200)
            return {**cut, "audio_path": f"cuts/{wav.name}"}

        def render(job):
            out = data / "renders" / f"{job['job_id']}.mp4"
            shutil.copy(video, out)
            return {"job_id": job["job_id"], "status": "done", "video_path": f"renders/{out.name}", "duration": 1.0,
                    "shots": [], "elapsed_s": 0.01, "error": None}

        # Never a model: .env is not read, the matcher's backend is this test's fake or none, and the background
        # explanation is off.
        monkeypatch.setattr(llm, "load_env", lambda: None)
        monkeypatch.setenv("SYNC_NOW_LLM", "off")
        monkeypatch.setenv("SYNC_NOW_PICK", "features")
        monkeypatch.setattr(real_match, "_pick_backend",
                            lambda: (self.explainer, "cli") if self.explainer else (None, None))
        monkeypatch.setitem(sys.modules, "songbrain.match", real_match)
        monkeypatch.setattr(real_match, "match", spy)
        for name, attrs in {
            "cutter.cut": {"choose_cut": choose_cut, "render_cut": render_cut},
            "sync.render": {"render": render},
            "sync.clipinfo": {"describe": lambda p: {"duration": 1.0, "shots": [{"start": 0.0, "end": 1.0}],
                                                     "motion": 0.3, "brightness": 0.5, "warmth": 0.6}},
            "songbrain.explain": {"select_backend": lambda: (None, "niciun model nu este pornit"),
                                  "explain": lambda **k: pytest.fail("no explanation call")},
        }.items():
            mod = types.ModuleType(name)
            for k, v in attrs.items():
                setattr(mod, k, v)
            monkeypatch.setitem(sys.modules, name, mod)


@pytest.fixture()
def seats(monkeypatch, data, video) -> Seats:
    return Seats(monkeypatch, data, video)


@pytest.fixture()
def client(data, seats) -> TestClient:
    recent_songs.clear()
    yield TestClient(app)
    recent_songs.clear()


def last_log(data: Path) -> dict:
    return json.loads((data / "logs" / "match.jsonl").read_text(encoding="utf-8").splitlines()[-1])


def wait_jobs(client: TestClient, body: dict) -> None:
    for c in body["candidates"]:
        t_end = time.time() + 10
        while client.get(f"/api/jobs/{c['job_id']}").json()["status"] not in ("done", "failed"):
            assert time.time() < t_end
            time.sleep(0.02)


def both(client: TestClient, ask: dict) -> list[dict]:
    """The answers of POST /api/match and POST /api/match-and-render to the same request."""
    a = client.post("/api/match", json=ask)
    assert a.status_code == 200, a.text
    b = client.post("/api/match-and-render", json=ask)
    assert b.status_code == 200, b.text
    wait_jobs(client, b.json())
    return [a.json(), b.json()]


# ------------------------------------------------------------------------------------- 1. no category is the norm


@pytest.mark.parametrize("extra", [{}, {"category": None}, {"category": ""}, {"category": "  "},
                                   {"category_confirmed": None}])
def test_no_category_works_with_a_brief_and_with_a_clip(client, seats, extra):
    for body in both(client, {"brief": "ofertă la espresso și cappuccino", "customer_kind": "local_brand", **extra}):
        assert body["category_used"] == "coffee" and body["detected_category"]["source"] == "words"
        assert body["category_confirm"] == not_needed("words") and body["category_conflict"] is None
    for body in both(client, {"clip_path": "clips/own.mp4", "customer_kind": "local_brand", **extra}):
        assert body["category_used"] == "other" and body["category_confirm"] == NO_SIGNAL
        assert body["detected_category"]["id"] is None and len(body["candidates"]) == 3
    assert all("category" not in call for call in seats.live_calls)  # nothing sent to the matcher


def test_the_old_phone_sending_a_category_is_unchanged(client, seats):
    for body in both(client, {"brief": "ofertă la espresso", "category": "tech", "customer_kind": "agency"}):
        assert body["category_used"] == "tech" and body["detected_category"]["id"] == "coffee"
        assert body["category_confirm"] == not_needed("words")  # the customer chose it on the start screen
    assert seats.live_calls[-1]["category"] == "tech" and "category_confirmed" not in seats.live_calls[-1]


# ---------------------------------------------------------------------------------------- 2. when the phone asks


def test_a_weak_word_asks_and_a_sure_one_does_not(client, seats):
    for body in both(client, {"brief": "un meniu nou", "customer_kind": "local_brand"}):
        # one weak word: a guess to confirm, "not sure from your words"
        assert body["detected_category"]["id"] == "food" and body["detected_category"]["confidence"] == 0.5
        assert body["category_used"] == "food" and body["detected_category"]["source"] == "words"
        confirm = body["category_confirm"]
        assert confirm["needed"] is True and confirm["reason"] == "low_confidence" and confirm["basis"] == "words"
        assert [s["id"] for s in confirm["suggestions"]] == ["food"]
        assert all(set(s) == {"id", "label"} and s["label"] for s in confirm["suggestions"])
    for body in both(client, {"brief": "o bere rece", "customer_kind": "local_brand"}):
        assert body["detected_category"]["id"] == "alcohol" and body["detected_category"]["confidence"] == 0.7
        assert body["category_confirm"] == not_needed("words")  # "bere" names alcohol outright
    for body in both(client, {"brief": "bere rece și pizza", "customer_kind": "local_brand"}):
        # two categories named: the restricted one wins, so an alcohol brand never passes as food
        assert body["category_used"] == "alcohol" and body["category_confirm"]["needed"] is False
    for body in both(client, {"brief": "pun pariu că îți place cafeaua", "customer_kind": "local_brand"}):
        # a weak betting word does not take the category, but the customer is asked, betting first
        assert body["category_used"] == "coffee" and body["category_confirm"]["reason"] == "low_confidence"
        assert [s["id"] for s in body["category_confirm"]["suggestions"]] == ["betting", "coffee"]


def test_a_weak_look_asks_with_the_restricted_industry_first(client, seats):
    seats.explainer = FakeExplainer(look=look_reads("snacks", 0.45, product="o ciocolată", why="o ciocolată",
                                                    summary="O bucată pe o masă."))
    for body in both(client, {"brief": "bere, whisky și pizza", "clip_path": "clips/own.mp4",
                              "customer_kind": "local_brand"}):
        assert body["category_used"] == "snacks" and body["detected_category"]["source"] == "model"
        confirm = body["category_confirm"]
        assert confirm["needed"] is True and confirm["reason"] == "low_confidence"
        assert confirm["basis"] == "clip"  # not sure from the clip
        assert [s["id"] for s in confirm["suggestions"]] == ["alcohol", "snacks", "food"]  # restricted first
        assert body["picked_by"] == "model" and body["picked_by_label"] == PICKED_BY["model_both"]
    assert len(seats.explainer.look_calls) == 2 and len(seats.explainer.pick_calls) == 2  # one of each per call


def test_a_sure_look_does_not_ask(client, seats):
    seats.explainer = FakeExplainer(look=look_reads("soft_drinks", 0.9))
    body = client.post("/api/match", json={"clip_path": "clips/own.mp4", "customer_kind": "local_brand"}).json()
    assert body["category_used"] == "soft_drinks" and body["category_confirm"] == not_needed("clip")
    assert body["picked_by_label"] == PICKED_BY["model_clip"] and body["pinned_label"] is None


# -------------------------------------------------------------------------------- 3. the customer's correction wins


def test_a_confirmed_category_beats_the_clip(client, seats, data):
    seats.explainer = FakeExplainer(look=look_reads("soft_drinks", 0.9))
    ask = {"clip_path": "clips/own.mp4", "category": "coffee", "category_confirmed": True,
           "customer_kind": "local_brand"}
    for body in both(client, ask):
        assert body["category_used"] == "coffee" and body["category_conflict"] is None
        assert body["category_confirm"] == not_needed("clip")
        assert body["detected_category"]["id"] == "soft_drinks" and body["detected_category"]["confidence"] == 0.9
    assert seats.live_calls[-1]["category_confirmed"] is True
    assert seats.explainer.pick_calls[-1]["category"] == "Cafea (coffee)"  # the pick is for the customer's one
    line = last_log(data)
    assert line["category_confirmed"] is True and line["category_used"] == "coffee"
    # without the flag the clip still beats the form
    ask.pop("category_confirmed")
    body = client.post("/api/match", json=ask).json()
    assert body["category_used"] == "soft_drinks"
    assert body["category_conflict"] == {"sent": "coffee", "detected": "soft_drinks"}
    assert last_log(data)["category_confirmed"] is False


def test_confirmed_without_a_category_is_ignored(client, seats):
    seats.explainer = FakeExplainer(look=look_reads("soft_drinks", 0.9))
    body = client.post("/api/match", json={"clip_path": "clips/own.mp4", "category_confirmed": True}).json()
    assert body["category_used"] == "soft_drinks" and "category_confirmed" not in seats.live_calls[-1]
    body = client.post("/api/match", json={"clip_path": "clips/own.mp4", "category": "no-such-id",
                                           "category_confirmed": True}).json()
    assert body["category_used"] == "soft_drinks"  # an unknown id is dropped, and the flag with it


# ------------------------------------------------------------------------------------------------- 4. who picked


def test_picked_by_follows_the_explain_source_and_the_log(client, seats, data):
    body = client.post("/api/match", json={"brief": "cafea"}).json()
    assert (body["picked_by"], body["picked_by_label"]) == ("features", PICKED_BY["features"])
    assert last_log(data)["picked_by"] == "features"
    seats.explainer = FakeExplainer()
    body = client.post("/api/match", json={"brief": "cafea"}).json()
    assert (body["picked_by"], body["picked_by_label"]) == ("model", PICKED_BY["model"])
    assert body["explain"]["source"] == "model" and last_log(data)["picked_by"] == "model"
    seats.explainer = FakeExplainer(pick={"ok": False, "failure": "timeout", "note": "Prea lent.", "elapsed_s": 8.0})
    body = client.post("/api/match-and-render", json={"brief": "cafea"}).json()
    assert body["picked_by"] == "features" and body["picked_by_label"] == PICKED_BY["features"]  # it fell back
    assert last_log(data)["picked_by"] == "features"
    wait_jobs(client, body)


# ------------------------------------------------------------------------------------------------------------ pins


def save_pin(data: Path, brief: str | None, clip: str | None, category: str | None, detected: dict | None,
             saw_frames: bool = True) -> dict:
    """A pin as tools/demo_pin.py wrote it before these fields existed: no category_confirm, no picked_by_label."""
    sha = pins.clip_sha1(data / clip) if clip else None
    pin = {"key": pins.pin_key(brief, sha, category), "brief": brief, "clip_sha1": sha, "clip_path": clip,
           "category_sent": category, "created_at": "2026-12-12T18:00:00", "label": "Repetiție", "picked_by": "model",
           "candidates": [{"song_id": "s-warm", "score": 0.93, "reason": "Caldă, ca o cafea de dimineață."},
                          {"song_id": "s-calm", "score": 0.81, "reason": "Liniștită."}],
           "clip_summary": "O ceașcă pe o masă de lemn.", "saw_frames": saw_frames, "detected_category": detected}
    pins.save(pin)
    return pin


WEAK_COFFEE = {"id": "coffee", "label": "Cafea", "source": "model", "confidence": 0.5, "why": "o ceașcă"}
SURE_DRINK = {"id": "soft_drinks", "label": "Băuturi răcoritoare", "source": "model", "confidence": 0.9,
              "why": "o doză"}


def test_an_old_pin_replays_with_the_new_fields_and_says_pin(client, seats, data):
    pin = save_pin(data, "Cafenea de cartier", "clips/own.mp4", None, WEAK_COFFEE)
    for body in both(client, {"brief": "cafenea de cartier", "clip_path": "clips/own.mp4"}):
        assert body["pinned"] is True and seats.live_calls == []
        assert (body["picked_by"], body["picked_by_label"]) == ("pin", PICKED_BY["pin"])
        assert body["category_used"] == "coffee" and body["category_conflict"] is None
        confirm = body["category_confirm"]
        assert confirm["needed"] is True and confirm["reason"] == "low_confidence"
        assert confirm["suggestions"][0] == {"id": "coffee", "label": "Cafea"}
    assert body["explain_id"] and client.get(f"/api/explain/{body['explain_id']}").json()["source"] == "pin"
    line = last_log(data)
    assert line["picked_by"] == "pin" and line["pin_key"] == pin["key"]


def test_a_pin_with_nothing_detected_uses_other_and_asks(client, seats, data):
    save_pin(data, "Ceva frumos", None, None, None)
    body = client.post("/api/match", json={"brief": "ceva frumos"}).json()
    assert body["pinned"] is True and body["picked_by"] == "pin"
    assert body["category_used"] == "other" and body["category_confirm"] == NO_SIGNAL


def test_a_pin_for_the_category_sent_replays_for_a_confirmed_one(client, seats, data):
    save_pin(data, None, "clips/own.mp4", "coffee", WEAK_COFFEE)
    body = client.post("/api/match", json={"clip_path": "clips/own.mp4", "category": "coffee",
                                           "category_confirmed": True}).json()
    assert body["pinned"] is True and body["category_used"] == "coffee"
    assert body["category_conflict"] is None and body["category_confirm"] == not_needed("clip")


def test_a_pin_its_clip_picked_for_another_category_is_not_replayed_for_a_confirmed_one(client, seats, data):
    save_pin(data, None, "clips/own.mp4", "coffee", SURE_DRINK)  # that run's songs were for soft drinks
    ask = {"clip_path": "clips/own.mp4", "category": "coffee"}
    assert client.post("/api/match", json=ask).json()["pinned"] is True  # the rehearsed scene, as rehearsed
    body = client.post("/api/match", json={**ask, "category_confirmed": True}).json()
    assert body["pinned"] is False and len(seats.live_calls) == 1 and body["category_used"] == "coffee"
    assert body["picked_by"] == "features"


# ------------------------------------------------------------------- judges, 12 Dec: who picked, and a saved run


def _texts(body: dict) -> list[str]:
    """Every text of an answer a screen may show."""
    out = [body.get("picked_by_label"), body.get("pinned_label"), (body.get("detected_category") or {}).get("why")]
    for c in body.get("candidates") or []:
        out += [*c.get("reasons", []), c.get("reason_main"), *c.get("reasons_more", [])]
    explain = body.get("explain") or {}
    out += [explain.get("note"), explain.get("clip_summary")] + [s.get("reason") for s in explain.get("songs") or []]
    return [t for t in out if isinstance(t, str)]


COMPUTED_NOW = ("ales acum", "alese acum", "calculat", "în timp real", "chiar acum", "live")


def test_a_saved_run_says_so_and_never_that_it_was_picked_now(client, seats, data):
    save_pin(data, "Cafenea de cartier", "clips/own.mp4", None, WEAK_COFFEE)
    for body in both(client, {"brief": "cafenea de cartier", "clip_path": "clips/own.mp4"}):
        assert body["pinned"] is True
        assert body["pinned_label"] == "Piese alese de Claude la repetiție. Tăierea și montajul se fac acum."
        assert body["picked_by_label"] == body["pinned_label"] == PICKED_BY["pin"]
        assert body["category_confirm"]["basis"] == "clip"  # the rehearsal's look read the cup
        for c in body["candidates"]:
            assert c["reason_main"] == c["reasons"][0] and c["reasons_more"] == c["reasons"][1:]
        texts = _texts(body)
        assert not any(w in t.lower() for t in texts for w in COMPUTED_NOW), texts
        assert not any("brief" in t.lower() for t in texts), texts
    rec = client.get(f"/api/explain/{body['explain_id']}").json()
    assert rec["source"] == "pin" and rec["note"] == PICKED_BY["pin"]  # the explanation says it too


def test_a_saved_feature_run_does_not_claim_a_model(client, seats, data):
    pin = save_pin(data, "Ceva frumos", None, None, None)
    pin["picked_by"] = "features"
    pins.save(pin)
    body = client.post("/api/match", json={"brief": "ceva frumos"}).json()
    assert body["pinned"] is True and "Claude" not in body["pinned_label"]
    assert body["pinned_label"] == body["picked_by_label"] == \
        "Piese alese la repetiție, după măsurători audio. Tăierea și montajul se fac acum."


def test_a_live_answer_has_no_pinned_label_and_names_what_was_read(client, seats):
    body = client.post("/api/match", json={"brief": "cafea"}).json()
    assert body["pinned"] is False and body["pinned_label"] is None
    assert body["picked_by_label"] == "Piese alese după măsurători audio"
    seats.explainer = FakeExplainer()
    assert client.post("/api/match", json={"brief": "cafea"}).json()["picked_by_label"] == PICKED_BY["model"]
    seats.explainer = FakeExplainer(look=look_reads("coffee", 0.9))
    body = client.post("/api/match", json={"clip_path": "clips/own.mp4"}).json()
    assert body["picked_by_label"] == PICKED_BY["model_clip"]
    body = client.post("/api/match", json={"clip_path": "clips/own.mp4", "brief": "cafea"}).json()
    assert body["picked_by_label"] == PICKED_BY["model_both"]
    seats.explainer = FakeExplainer(look={"status": "skipped_face", "elapsed_s": 0.0})  # no frames, no words
    body = client.post("/api/match", json={"clip_path": "clips/own.mp4"}).json()
    assert body["picked_by_label"] == "Piese alese de Claude, din măsurătorile clipului"
    assert body["category_confirm"]["basis"] == "none"


def test_the_model_reason_leads_and_the_measured_one_follows(client, seats):
    seats.explainer = FakeExplainer()
    body = client.post("/api/match", json={"brief": "o doză rece"}).json()
    first = body["candidates"][0]
    assert first["song_id"] == "s-mid" and first["reason_main"] == "Veselă, pentru o doză rece."
    assert first["reasons"][0] == first["reason_main"] and first["reasons_more"] == first["reasons"][1:]
    assert first["reasons_more"][0].startswith("Tempo 110")


# ---------------------------------------------------------------------- other songs: exclude_song_ids and nudge

ALL_IDS = [s[0] for s in SONGS]


def test_other_songs_never_bring_back_the_ones_turned_down(client, seats):
    first = client.post("/api/match", json={"brief": "cafea"}).json()
    shown = [c["song_id"] for c in first["candidates"]]
    assert first["round"] == 1 and first["more_available"] is True and first["message"] is None
    ask = {"brief": "cafea", "category": "coffee", "category_confirmed": True, "exclude_song_ids": shown}
    for body in both(client, ask):
        ids = [c["song_id"] for c in body["candidates"]]
        assert ids and not set(ids) & set(shown)
        assert body["round"] == 2 and body["more_available"] is False  # four songs: the last one is shown now
        assert body["picked_by_label"] == "Alte piese, alese după măsurători audio"
        assert body["pinned"] is False and body["pinned_label"] is None
        assert body["category_used"] == "coffee" and body["category_confirm"]["needed"] is False
    assert seats.live_calls[-1]["exclude"] == shown


def test_nothing_left_is_a_200_with_a_message(client, seats):
    ask = {"brief": "cafea", "exclude_song_ids": ALL_IDS}
    for body in both(client, ask):
        assert body["candidates"] == [] and body["more_available"] is False
        assert body["message"] == "Ai văzut toate piesele potrivite din catalog pentru această categorie."
        assert body["round"] == 3  # 1 + 4 / 3 rounded up
    assert body["explain_id"] is None  # no render, no explanation


def test_unknown_ids_are_ignored_and_the_list_is_capped(client, seats):
    body = client.post("/api/match", json={"brief": "cafea", "exclude_song_ids": ["nu-exista", " ", 7]}).json()
    assert body["round"] == 1 and len(body["candidates"]) == 3  # nothing known: a first pick
    from api import routes_media as rm

    assert rm.clean_excludes(["s-warm", "s-warm", " s-calm ", "x"] + ALL_IDS * 20) == ["s-warm", "s-calm",
                                                                                        "s-fast", "s-mid"]
    assert rm.clean_nudge("  mai   lent  ") == "mai lent" and len(rm.clean_nudge("a" * 500)) == 120
    assert rm.clean_nudge("   ") is None and rm.pick_round([]) == 1 and rm.pick_round(["a"] * 4) == 3


def test_a_pinned_clip_is_not_replayed_for_other_songs(client, seats, data):
    save_pin(data, "Cafenea de cartier", "clips/own.mp4", None, WEAK_COFFEE)
    ask = {"brief": "cafenea de cartier", "clip_path": "clips/own.mp4"}
    assert client.post("/api/match", json=ask).json()["pinned"] is True  # the rehearsed scene, as rehearsed
    body = client.post("/api/match", json={**ask, "exclude_song_ids": ["s-warm"]}).json()
    assert body["pinned"] is False and body["pinned_label"] is None and len(seats.live_calls) == 1
    assert "s-warm" not in [c["song_id"] for c in body["candidates"]]
    body = client.post("/api/match", json={**ask, "nudge": "mai lent"}).json()  # words alone: a fresh pick too
    assert body["pinned"] is False and len(seats.live_calls) == 2


def test_the_model_gets_the_titles_turned_down_and_the_customers_words(client, seats, data):
    seats.explainer = FakeExplainer(pick={"ok": True, "model": "claude-fake", "elapsed_s": 0.4, "category": None,
                                          "picks": [{"song_id": "s-warm", "fit": 0.9, "reason": "Turned down."},
                                                    {"song_id": "s-calm", "fit": 0.8, "reason": "Liniștită."}]})
    body = client.post("/api/match", json={"brief": "cafea", "exclude_song_ids": ["s-warm", "s-fast"],
                                           "nudge": "  ceva mai lent  "}).json()
    ids = [c["song_id"] for c in body["candidates"]]
    assert ids[0] == "s-calm" and "s-warm" not in ids and "s-fast" not in ids  # never back, even if picked
    call = seats.explainer.pick_calls[-1]
    assert call["nudge"] == "ceva mai lent" and sorted(call["declined"]) == ["s-fast", "s-warm"]  # their titles
    assert body["picked_by_label"] == "Alte piese alese de Claude, fără cele pe care le-ai dat la o parte"
    line = last_log(data)
    assert line["exclude"] == ["s-warm", "s-fast"] and line["nudge"] == "ceva mai lent" and line["round"] == 2


def test_other_songs_never_ask_the_category_again(client, seats):
    first = client.post("/api/match", json={"brief": "un meniu nou"}).json()
    assert first["category_confirm"]["needed"] is True  # one weak word: asked on the first answer
    body = client.post("/api/match", json={"brief": "un meniu nou", "exclude_song_ids": ["s-mid"]}).json()
    assert body["category_confirm"]["needed"] is False and body["category_confirm"]["suggestions"] == []


# ---------------------------------------------------------------------------- songs the customer chose: song_ids

CUSTOMER_LABEL = "Piesă aleasă de tine, tăiată și montată automat"
CHOSEN_NONE = "Piesa aleasă nu poate fi oferită acum."


def add_songs(data: Path, *extra: tuple[str, str, str]) -> None:
    """Catalogue entries beside the four clear songs: (song_id, rights, title), each with an analysis.json."""
    catalogue = json.loads((data / "catalogue.json").read_text())
    for sid, rights, title in extra:
        (data / "songs" / sid).mkdir(parents=True)
        (data / "songs" / sid / "analysis.json").write_text(json.dumps({**_analysis(sid, 100.0, 0.5, []),
                                                                        "title": title}))
        catalogue["songs"].append({"song_id": sid, "rights": rights, "tier": "catalogue"})
    (data / "catalogue.json").write_text(json.dumps(catalogue))


def test_a_chosen_song_is_cut_and_rendered_with_the_model_off(client, seats, data):
    for body in both(client, {"brief": "cafea", "song_ids": ["s-fast", "s-calm"]}):
        assert [c["song_id"] for c in body["candidates"]] == ["s-fast", "s-calm"]  # the customer's order
        assert (body["picked_by"], body["picked_by_label"]) == ("customer", CUSTOMER_LABEL)
        assert body["pinned"] is False and body["pinned_label"] is None
        assert body["not_offered"] == [] and body["message"] is None and body["round"] == 1
        assert body["more_available"] is True  # two more clear songs in the catalogue
        first = body["candidates"][0]
        assert first["reason_main"].startswith("Aleasă de tine. Am tăiat refrenul (")
        assert first["reasons_more"][0].startswith("Tempo 140")  # the measured tempo line stays
        # Cut for the clip's length: 15 s with no clip; the pre-loaded clip's length for match-and-render.
        assert first["score"] is None and first["cut"]["length"] == (body["clip_length_s"] or 15.0)
    assert all(c["job_id"] for c in body["candidates"])  # match-and-render: one montage each
    assert all(client.get(f"/api/jobs/{c['job_id']}").json()["status"] == "done" for c in body["candidates"])
    assert body["explain_id"] is None  # nothing for a model to explain
    assert seats.live_calls[-1]["song_ids"] == ["s-fast", "s-calm"] and "recent" not in seats.live_calls[-1]
    assert recent_songs.ids() == []  # the customer's songs do not feed the rotation
    line = last_log(data)
    assert line["picked_by"] == "customer" and line["song_ids"] == ["s-fast", "s-calm"]


def test_a_chosen_song_never_asks_the_model_even_when_one_is_on(client, seats):
    seats.explainer = FakeExplainer()
    body = client.post("/api/match", json={"brief": "cafea", "clip_path": "clips/own.mp4",
                                           "song_ids": [" s-warm ", "s-warm", 7]}).json()
    assert [c["song_id"] for c in body["candidates"]] == ["s-warm"]  # trimmed, once; 7 is not in the catalogue
    assert body["not_offered"] == [{"song_id": "7", "title": None, "reason": "Piesa nu e în catalog"}]
    assert seats.explainer.look_calls == [] and seats.explainer.pick_calls == []
    assert "explain" not in body and body["picked_by"] == "customer"


def test_a_song_with_rights_to_check_is_not_rendered(client, seats, data):
    add_songs(data, ("s-check", "to_check", "Piesă de verificat"), ("s-gone", "excluded", "Piesă scoasă"))
    ask = {"brief": "cafea", "song_ids": ["s-check", "s-warm", "nu-exista"]}
    for body in both(client, ask):
        assert [c["song_id"] for c in body["candidates"]] == ["s-warm"]
        assert body["not_offered"] == [
            {"song_id": "s-check", "title": "Piesă de verificat", "reason": "Drepturile piesei sunt de verificat"},
            {"song_id": "nu-exista", "title": None, "reason": "Piesa nu e în catalog"}]
    assert len(body["candidates"]) == 1 and body["candidates"][0]["job_id"]  # one montage, for s-warm only
    for body in both(client, {"brief": "cafea", "song_ids": ["s-check", "s-gone"]}):
        assert body["candidates"] == [] and body["message"] == CHOSEN_NONE
        assert [n["reason"] for n in body["not_offered"]] == ["Drepturile piesei sunt de verificat",
                                                              "Piesa nu e în catalog"]
        assert body["not_offered"][1]["title"] == "Piesă scoasă"
        assert body["more_available"] is True  # the catalogue still has songs to show
    assert body["explain_id"] is None


def test_a_pinned_clip_with_song_ids_is_not_replayed(client, seats, data):
    save_pin(data, "Cafenea de cartier", "clips/own.mp4", None, WEAK_COFFEE)
    ask = {"brief": "cafenea de cartier", "clip_path": "clips/own.mp4"}
    assert client.post("/api/match", json=ask).json()["pinned"] is True  # the rehearsed scene, as rehearsed
    for body in both(client, {**ask, "song_ids": ["s-mid"]}):
        assert body["pinned"] is False and body["pinned_label"] is None
        assert [c["song_id"] for c in body["candidates"]] == ["s-mid"] and body["picked_by"] == "customer"
    assert len(seats.live_calls) == 2  # both answers came from the live matcher, none from the pin


def test_the_reason_has_the_section_and_the_times(client, seats):
    body = client.post("/api/match", json={"brief": "cafea", "song_ids": ["s-warm"]}).json()
    cand = body["candidates"][0]
    # The stand-in cutter cuts 0.5–15.5 s of a song whose chorus is its only phrase; no clip: a 15 s cut.
    assert cand["reason_main"] == ("Aleasă de tine. Am tăiat refrenul (0:00–0:16), cea mai potrivită parte "
                                   "pentru un clip de 15 s.")
    assert cand["reasons"][0] == cand["reason_main"] and cand["reasons_more"] == cand["reasons"][1:]


def test_the_category_sent_stands_and_excludes_do_not_touch_chosen_songs(client, seats):
    ask = {"brief": "un meniu nou", "category": "coffee", "category_confirmed": True,
           "song_ids": ["s-warm"], "exclude_song_ids": ["s-warm", "s-calm", "s-fast"], "nudge": "mai lent"}
    for body in both(client, ask):
        assert [c["song_id"] for c in body["candidates"]] == ["s-warm"]  # chosen, although turned down before
        assert body["category_used"] == "coffee" and body["category_confirm"]["needed"] is False
        assert body["round"] == 2  # the rounds count as for any answer
    call = seats.live_calls[-1]
    assert "exclude" not in call and "nudge" not in call and call["category_confirmed"] is True


def test_a_flagged_song_is_not_offered_for_kids_even_when_chosen(client, seats, data):
    (data / "songs" / "s-fast" / "meta.json").write_text(json.dumps({"notes": {"flags": ["explicit_language"]}}))
    body = client.post("/api/match", json={"brief": "jucării", "category": "kids", "category_confirmed": True,
                                           "song_ids": ["s-fast", "s-calm"]}).json()
    assert [c["song_id"] for c in body["candidates"]] == ["s-calm"]
    assert body["not_offered"] == [{"song_id": "s-fast", "title": "s-fast",
                                    "reason": "Piesa nu e potrivită pentru reclame pentru copii"}]


def test_the_clip_is_not_measured_again_for_a_chosen_song(client, seats, monkeypatch):
    measured: list[str] = []
    clipinfo = sys.modules["sync.clipinfo"]
    plain = clipinfo.describe
    monkeypatch.setattr(clipinfo, "describe", lambda p: measured.append(p) or plain(p))
    ask = {"brief": "cafea", "clip_path": "clips/own.mp4"}
    client.post("/api/match", json=ask)
    assert len(measured) == 1
    body = client.post("/api/match", json={**ask, "song_ids": ["s-mid"]}).json()
    assert len(measured) == 1 and [c["song_id"] for c in body["candidates"]] == ["s-mid"]


def test_song_ids_with_a_new_length_recut_the_same_songs_without_a_model(client, seats):
    seats.explainer = FakeExplainer()
    for length in (15, 30):
        body = client.post("/api/match", json={"brief": "cafea", "song_ids": ["s-warm", "s-mid"],
                                               "target_length_s": length}).json()
        assert [c["song_id"] for c in body["candidates"]] == ["s-warm", "s-mid"]
        assert all(c["cut"]["length"] == length for c in body["candidates"]) and body["target_length_s"] == length
        assert body["candidates"][0]["reason_main"].endswith(f"pentru un clip de {length} s.")
    assert seats.explainer.look_calls == [] and seats.explainer.pick_calls == []


# ------------------------------------------------------------ a saved pick for a product filmed live (pin_kind)

PRODUCT_LABEL = "Piese alese de Claude la repetiție, pentru același produs. Tăierea și montajul se fac acum."
SODA = {"id": "soft_drinks", "label": "Băuturi răcoritoare", "source": "model", "confidence": 0.9,
        "why": "o doză de cola"}


def save_product_pin(data: Path, words: list[str], category: str = "soft_drinks", **extra) -> dict:
    """A pin rehearsed on another recording of the product: its clip bytes are not the request's."""
    pin = {"key": pins.pin_key(None, "f" * 40, None), "brief": None, "clip_sha1": "f" * 40,
           "clip_path": "clips/repetitie.mp4", "category_sent": None, "created_at": "2026-12-12T18:00:00",
           "label": "Doza de cola", "picked_by": "model",
           "candidates": [{"song_id": "s-fast", "score": 0.92, "reason": "Alertă, ca o doză deschisă."},
                          {"song_id": "s-calm", "score": 0.7, "reason": "Liniștită, pentru final."}],
           "clip_summary": "O doză de cola pe masă.", "saw_frames": True, "detected_category": SODA,
           "category_used": category, "product": {"category": category, "words": words}, **extra}
    pins.save(pin)
    return pin


def product_look(cid: str = "soft_drinks", confidence: float = 0.9, why: str = "o doză de Coca-Cola",
                 summary: str = "O mână ține o doză roșie.") -> FakeExplainer:
    return FakeExplainer(look=look_reads(cid, confidence, why=why, summary=summary))


LIVE = {"clip_path": "clips/own.mp4"}


def test_a_product_pin_replays_for_the_same_product_filmed_again(client, seats, data):
    pin = save_product_pin(data, ["cola", "doza"])
    seats.explainer = product_look()
    for body in both(client, LIVE):
        assert body["pinned"] is True and body["pin_kind"] == "product" and body["picked_by"] == "pin"
        assert body["pinned_label"] == PRODUCT_LABEL and body["picked_by_label"] == PRODUCT_LABEL
        assert [c["song_id"] for c in body["candidates"]][:2] == ["s-fast", "s-calm"]
        assert body["candidates"][0]["reason_main"] == "Alertă, ca o doză deschisă."
        det = body["detected_category"]
        assert (det["id"], det["source"], det["confidence"]) == ("soft_drinks", "model", 0.9)  # the live look
        assert det["why"] == "o doză de Coca-Cola" and body["category_used"] == "soft_drinks"
        assert body["category_confirm"]["needed"] is False
    assert len(seats.explainer.look_calls) == 2 and seats.explainer.pick_calls == []  # looked, never picked
    explain = client.get(f"/api/explain/{body['explain_id']}").json()
    assert explain["source"] == "pin" and explain["pin_kind"] == "product" and explain["note"] == PRODUCT_LABEL
    assert explain["product_words"] == ["cola", "doza"] and explain["pin_key"] == pin["key"]
    line = last_log(data)
    assert line["picked_by"] == "pin" and line["pin_kind"] == "product" and line["pin_key"] == pin["key"]


def test_an_exact_pin_says_clip_and_a_live_pick_says_null(client, seats, data):
    save_pin(data, "Cafenea de cartier", "clips/own.mp4", None, WEAK_COFFEE)
    body = client.post("/api/match", json={"brief": "cafenea de cartier", **LIVE}).json()
    assert body["pinned"] is True and body["pin_kind"] == "clip"
    body = client.post("/api/match", json={"brief": "altceva", **LIVE}).json()
    assert body["pinned"] is False and body["pin_kind"] is None


@pytest.mark.parametrize("look, why", [
    (dict(cid="coffee"), "another category"),
    (dict(why="o sticlă de apă", summary="O sticlă pe masă."), "none of the words"),
    (dict(confidence=0.7), "a look under 0.75"),
])
def test_no_product_match_when_the_look_does_not_fit(client, seats, data, look, why):
    save_product_pin(data, ["cola", "doza"])
    seats.explainer = product_look(**look)
    body = client.post("/api/match", json=LIVE).json()
    assert body["pinned"] is False and body["pin_kind"] is None, why
    assert len(seats.explainer.pick_calls) == 1  # the live pick answered


def test_no_product_match_on_words_alone_with_excludes_or_switched_off(client, seats, data, monkeypatch):
    save_product_pin(data, ["cola", "doza"])
    body = client.post("/api/match", json={"brief": "o doză de cola", **LIVE}).json()  # the model is off
    assert body["detected_category"]["source"] == "words" and body["pinned"] is False
    seats.explainer = product_look()
    body = client.post("/api/match", json={**LIVE, "exclude_song_ids": ["s-warm"]}).json()
    assert body["pinned"] is False and len(seats.explainer.pick_calls) == 1
    body = client.post("/api/match", json={**LIVE, "song_ids": ["s-warm"]}).json()
    assert body["pinned"] is False and body["picked_by"] == "customer"
    monkeypatch.setenv("SYNC_NOW_PRODUCT_PINS", "off")
    body = client.post("/api/match", json=LIVE).json()
    assert body["pinned"] is False and len(seats.explainer.pick_calls) == 2
    monkeypatch.delenv("SYNC_NOW_PRODUCT_PINS")
    assert client.post("/api/match", json=LIVE).json()["pin_kind"] == "product"  # on again


def test_product_words_match_without_case_or_diacritics():
    assert pins.words_found(["doza", "doze", "cola"], ["Dozele de COCA-COLA", None]) == ["doze", "cola"]
    assert pins.words_found(["ceas"], ["Ceasul de mână"]) == ["ceas"]  # up to four more letters
    assert pins.words_found(["cola"], ["o colaborare"]) == [] and pins.clean_words(" Doză, cola,doza ,") == [
        "doza", "cola"]
    assert pins.product_of({"product": {"category": "soft_drinks", "words": []}}) is None


# ------------------------------------------------------------------------------- tools/demo_pin.py, product forms


def demo_pin_tool():
    import importlib.util

    spec = importlib.util.spec_from_file_location("demo_pin_tool", Path(__file__).resolve().parents[2]
                                                  / "tools" / "demo_pin.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def test_the_tool_pins_a_product_changes_its_words_and_clears_it(client, seats, data, capsys):
    tool = demo_pin_tool()
    seats.explainer = product_look()
    client.post("/api/match", json=LIVE)  # a rehearsal: the look read soft_drinks
    client.post("/api/match", json={**LIVE, "song_ids": ["s-warm"]})  # the customer's own song: not a pick
    assert tool.main(["pin", "2", "--label", "x"]) == 1 and "song_ids" in capsys.readouterr().err
    assert tool.main(["pin", "1", "--label", "Doza de cola", "--product", "cola, Doză"]) == 0
    saved = next(iter(pins.load_all().values()))
    assert saved["product"] == {"category": "soft_drinks", "words": ["cola", "doza"]}
    assert "product: soft_drinks, words cola, doza" in capsys.readouterr().out
    assert tool.main(["product", "doza de cola", "--words", "suc,cutie"]) == 0
    assert pins.load_all()[saved["key"]]["product"] == {"category": "soft_drinks", "words": ["suc", "cutie"]}
    capsys.readouterr()
    assert tool.main(["list"]) == 0 and "words suc, cutie" in capsys.readouterr().out
    assert tool.main(["check"]) == 0 and "product: soft_drinks" in capsys.readouterr().out
    assert tool.main(["product", saved["key"], "--clear"]) == 0
    assert "product" not in pins.load_all()[saved["key"]]
    capsys.readouterr()
    assert tool.main(["list"]) == 0 and "product: none" in capsys.readouterr().out
    assert tool.main(["product", "nu exista", "--words", "a"]) == 1


# ------------------------------------------------------------- style and nudge_suggestions through the real matcher

DIRECTIONS = ["Mai cald, de seară", "Mai energic, de petrecere"]


def test_the_models_directions_come_back_as_nudge_suggestions(client, seats):
    seats.explainer = FakeExplainer(pick={"ok": True, "model": "claude-fake", "elapsed_s": 0.4, "category": None,
                                          "directions": DIRECTIONS,
                                          "picks": [{"song_id": "s-mid", "fit": 0.9, "reason": "Veselă."}]})
    for body in both(client, {"brief": "cafea", **LIVE}):
        assert body["picked_by"] == "model" and body["nudge_suggestions"] == DIRECTIONS
    seats.explainer = FakeExplainer()  # a model that sent none
    assert client.post("/api/match", json={"brief": "cafea"}).json()["nudge_suggestions"] == []


def test_no_nudge_suggestions_for_a_pin_features_or_chosen_songs(client, seats, data):
    save_pin(data, "Cafenea de cartier", "clips/own.mp4", None, WEAK_COFFEE)
    seats.explainer = FakeExplainer(pick={"ok": True, "model": "claude-fake", "elapsed_s": 0.4, "category": None,
                                          "directions": DIRECTIONS,
                                          "picks": [{"song_id": "s-mid", "fit": 0.9, "reason": "Veselă."}]})
    pinned = client.post("/api/match", json={"brief": "cafenea de cartier", **LIVE}).json()
    chosen = client.post("/api/match", json={"brief": "cafea", "song_ids": ["s-warm"]}).json()
    seats.explainer = None
    features = client.post("/api/match", json={"brief": "cafea"}).json()
    seats.explainer = FakeExplainer(pick={"ok": False, "failure": "timeout", "note": "Prea lent.", "picks": [],
                                          "directions": DIRECTIONS, "elapsed_s": 8.0})
    failed = client.post("/api/match", json={"brief": "cafea"}).json()
    assert (pinned["pinned"], chosen["picked_by"], features["picked_by"], failed["picked_by"]) == (
        True, "customer", "features", "features")
    assert all(b["nudge_suggestions"] == [] for b in (pinned, chosen, features, failed))


def test_a_style_never_touches_the_pin_or_the_chosen_songs(client, seats, data):
    save_pin(data, "Cafenea de cartier", "clips/own.mp4", None, WEAK_COFFEE)
    ask = {"brief": "cafenea de cartier", **LIVE, "style": {"pace": "calm", "look": "warm"}}
    body = client.post("/api/match-and-render", json=ask).json()
    wait_jobs(client, body)
    assert body["pinned"] is True and body["style"] == {"pace": "calm", "look": "warm"}  # same pin key
    seats.explainer = FakeExplainer()
    plain = client.post("/api/match-and-render", json={"brief": "cafea", "song_ids": ["s-warm"]}).json()
    edit = client.post("/api/match-and-render", json={"brief": "cafea", "song_ids": ["s-warm"],
                                                      "style": {"zoom": "strong", "format": "1:1"}}).json()
    wait_jobs(client, plain)
    wait_jobs(client, edit)
    assert edit["candidates"][0]["cut"] == plain["candidates"][0]["cut"]  # the same cut, re-rendered
    assert edit["style"] == {"zoom": "strong", "format": "1:1"} and edit["picked_by"] == "customer"
    assert seats.explainer.look_calls == [] and seats.explainer.pick_calls == []
