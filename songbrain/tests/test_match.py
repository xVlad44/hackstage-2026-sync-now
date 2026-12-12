"""Tests for songbrain.match (no network: the model client is always faked)."""
from __future__ import annotations

import importlib.util
import json
import sys
import time
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from common.paths import data_dir
from songbrain import llm, match as m

DATA = data_dir()
CLIP = "clips/test_multishot_landscape.mp4"
CLIP_SHORT = "clips/test_short_portrait.mp4"


def _standin_choose_cut(analysis, target_length=15.0, prefer="chorus"):
    start = analysis["phrases"][0]["start"]
    return {"song_id": analysis["song_id"], "start": start, "end": start + min(target_length, 9.6),
            "length": min(target_length, 9.6), "fade_in": 0.02, "fade_out": 0.35, "beats": [0.0],
            "downbeats": [0.0], "reason": "stand-in"}


@pytest.fixture(autouse=True)
def _cutter_available(monkeypatch):
    """Use the real cutter when it exists; a tiny stand-in otherwise."""
    if importlib.util.find_spec("cutter.cut") is None:
        monkeypatch.setitem(sys.modules, "cutter.cut", types.SimpleNamespace(choose_cut=_standin_choose_cut))


@pytest.fixture
def no_model(monkeypatch):
    monkeypatch.setattr(llm, "available", lambda: False)


class FakeClient:
    """Stands in for anthropic.Anthropic: records each call, answers like the SDK (content blocks + stop_reason)."""

    def __init__(self, answer=None, delay=0.0, error=None):
        self.calls: list[dict] = []
        self._answer, self._delay, self._error = answer, delay, error
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **params):
        self.calls.append(params)
        if self._delay:
            time.sleep(self._delay)
        if self._error:
            raise self._error
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps(self._answer))])


def _with_model(monkeypatch, client):
    monkeypatch.setattr(llm, "available", lambda: True)
    monkeypatch.setattr(llm, "make_client", lambda timeout: client)


def _images(params) -> list[dict]:
    return [b for b in params["messages"][0]["content"] if b["type"] == "image"]


def _clear_ids():
    cat = json.loads((DATA / "catalogue.json").read_text())
    return {s["song_id"] for s in cat["songs"] if s["rights"] == "clear"}


# ------------------------------------------------------------------------------------------------------- feature path

def test_brief_gives_only_clear_songs_best_first(no_model):
    res = m.match(brief="agenție, promo de toamnă pentru o cafenea")
    cands = res["candidates"]
    assert [c["song_id"] for c in cands] == ["demo-01", "demo-02"]  # demo-03 is "to_check": never offered
    assert {c["song_id"] for c in cands} <= _clear_ids()
    scores = [c["score"] for c in cands]
    assert scores == sorted(scores, reverse=True)
    assert all(0.0 <= s <= 1.0 for s in scores)
    for c in cands:
        assert 2 <= len(c["reasons"]) <= 3
        assert c["cut"]["song_id"] == c["song_id"]
        assert c["cut"]["length"] > 0


def test_no_model_sentence_present(no_model):
    for c in m.match(brief="ceva")["candidates"]:
        assert any("fără model" in r for r in c["reasons"])
        assert any(r.startswith("Tempo ") for r in c["reasons"])


def test_warm_slow_brief_prefers_demo03_like_features_but_only_clear_songs(no_model):
    brief = "un clip cald și lent, liniștit, de toamnă"
    want = m.combine(m.wanted_from_brief(brief), None)
    analyses = {sid: json.loads((DATA / "songs" / sid / "analysis.json").read_text())
                for sid in ("demo-01", "demo-02", "demo-03")}
    s = {sid: m.score_song(a, want) for sid, a in analyses.items()}
    assert s["demo-03"] > s["demo-01"] > s["demo-02"]  # the slow, calm song fits best on features
    ids = [c["song_id"] for c in m.match(brief=brief)["candidates"]]
    assert ids == ["demo-01", "demo-02"]  # ... but it is not clear, so the warm mid-tempo song leads


def test_energetic_brief_prefers_fast_song(no_model):
    ids = [c["song_id"] for c in m.match(brief="festival de vară, energic, sport")["candidates"]]
    assert ids[0] == "demo-02"


def test_lexicon_ignores_diacritics_and_reports_words():
    w = m.wanted_from_brief("Dimineață caldă cu CAFEA")
    stems = [s for _, s in w["hits"]]
    assert stems == ["dimine", "cald", "cafe"]
    assert "warm" in w["moods"] and w["tempo"] is not None
    assert m.wanted_from_brief(None)["tempo"] is None


def test_reasons_use_romanian_diacritics(no_model):
    text = " ".join(r for c in m.match(brief="toamnă caldă")["candidates"] for r in c["reasons"])
    assert "ă" in text and ("ț" in text or "ș" in text)
    assert "ţ" not in text and "ş" not in text  # comma-below forms only


def test_clip_path_uses_clip_length_and_describes_shots(no_model):
    res = m.match(clip_path=CLIP)
    cands = res["candidates"]
    assert [c["song_id"] for c in cands] and len(cands) == 2
    dur = m._ffprobe_duration(DATA / CLIP)
    for c in cands:
        assert c["cut"]["length"] <= dur + 0.05  # decision 1: never longer than the clip
        assert "cadr" in c["reasons"][0] or c["reasons"][0].startswith("Tempo ")


def test_clip_with_warm_slow_clipinfo(monkeypatch, no_model):
    fake = types.ModuleType("sync.clipinfo")
    fake.describe = lambda p: {"duration": 10.0, "width": 1080, "height": 1920, "fps": 30.0,
                               "shots": [{"start": 0.0, "end": 10.0}], "motion": 0.1, "brightness": 0.5,
                               "warmth": 0.8}
    monkeypatch.setitem(sys.modules, "sync.clipinfo", fake)
    cands = m.match(clip_path=CLIP)["candidates"]
    assert cands[0]["song_id"] == "demo-01"
    assert "un singur cadru de 10 s" in cands[0]["reasons"][0]


def test_clipinfo_failure_falls_back_to_ffprobe(monkeypatch, no_model):
    broken = types.ModuleType("sync.clipinfo")

    def boom(p):
        raise RuntimeError("not ready")

    broken.describe = boom
    monkeypatch.setitem(sys.modules, "sync.clipinfo", broken)
    info = m.clip_info(DATA / CLIP_SHORT)
    assert info["measured"] is False and abs(info["duration"] - 6.5) < 0.2
    cands = m.match(clip_path=CLIP_SHORT)["candidates"]
    assert len(cands) == 2 and all(c["cut"]["length"] <= 6.55 for c in cands)


def test_clip_length_overrides_target(monkeypatch, no_model):
    seen = []

    def spy(analysis, target_length=15.0, prefer="chorus"):
        seen.append(target_length)
        return _standin_choose_cut(analysis, target_length)

    monkeypatch.setitem(sys.modules, "cutter.cut", types.SimpleNamespace(choose_cut=spy))
    m.match(brief="cafea", clip_length=8.0)
    m.match(brief="cafea")
    assert seen == [8.0, 8.0, 15.0, 15.0]


def test_missing_cutter_uses_fallback_window(monkeypatch, no_model):
    monkeypatch.setitem(sys.modules, "cutter.cut", None)  # import raises ImportError
    for c in m.match(brief="cafea", clip_length=10.0)["candidates"]:
        cut = c["cut"]
        assert 0 < cut["length"] <= 10.0 and cut["beats"][0] == 0.0
        assert "audio_path" not in cut


def test_missing_clip_raises(no_model):
    with pytest.raises(FileNotFoundError):
        m.match(clip_path="clips/does_not_exist.mp4")


# ---------------------------------------------------------------------------------------------------------- model path

ANSWER = {"songs": [
    {"song_id": "demo-02", "fit": 0.95, "reason": "Refrenul luminos se potrivește cu un promo de cafea."},
    {"song_id": "demo-01", "fit": 0.1, "reason": "Prea așezată pentru acest brief."},
]}


def test_model_path_blends_and_uses_model_reason(monkeypatch):
    client = FakeClient(ANSWER)
    _with_model(monkeypatch, client)
    cands = m.match(brief="promo de toamnă pentru o cafenea")["candidates"]
    assert len(client.calls) == 1
    params = client.calls[0]
    assert params["model"] == llm.model_id()
    assert params["output_config"]["format"]["type"] == "json_schema"
    text = params["messages"][0]["content"][-1]["text"]
    assert "demo-01" in text and "demo-02" in text and "demo-03" not in text  # only clear songs go out
    assert _images(params) == []  # no clip, no frames
    assert cands[0]["song_id"] == "demo-02"  # the model's strong preference wins the blend
    assert cands[0]["reasons"][1] == ANSWER["songs"][0]["reason"]
    assert not any("fără model" in r for c in cands for r in c["reasons"])
    feat = m.score_song(json.loads((DATA / "songs/demo-02/analysis.json").read_text()),
                        m.combine(m.wanted_from_brief("promo de toamnă pentru o cafenea"), None))
    assert cands[0]["score"] == round(0.5 * feat + 0.5 * 0.95, 2)


def test_model_path_sends_frames_when_no_face(monkeypatch):
    client = FakeClient(ANSWER)
    _with_model(monkeypatch, client)
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    m.match(clip_path=CLIP)
    imgs = _images(client.calls[0])
    assert 1 <= len(imgs) <= 4
    assert all(b["source"]["media_type"] == "image/jpeg" for b in imgs)


def test_face_guard_sends_no_frames(monkeypatch):
    client = FakeClient(ANSWER)
    _with_model(monkeypatch, client)
    monkeypatch.setattr(m, "frames_have_face", lambda frames: True)
    cands = m.match(brief="cafea", clip_path=CLIP)["candidates"]
    params = client.calls[0]
    assert _images(params) == []
    assert "cafea" in params["messages"][0]["content"][-1]["text"]  # brief and song data still go
    assert any(r == m.FACE_NOTE for c in cands for r in c["reasons"])


def test_face_check_that_cannot_run_fails_closed(monkeypatch):
    client = FakeClient(ANSWER)
    _with_model(monkeypatch, client)
    monkeypatch.setattr(m, "frames_have_face", lambda frames: None)
    cands = m.match(clip_path=CLIP)["candidates"]
    assert _images(client.calls[0]) == []
    assert any(r == m.FACE_UNCHECKED_NOTE for c in cands for r in c["reasons"])


def test_face_detector_on_real_frames():
    frames = m.sample_frames(DATA / CLIP, 10.0)
    assert 1 <= len(frames) <= 4
    assert m.frames_have_face(frames) is False  # generated test pattern: no face
    skdata = pytest.importorskip("skimage.data")
    import cv2

    ok, jpeg = cv2.imencode(".jpg", cv2.cvtColor(skdata.astronaut(), cv2.COLOR_RGB2BGR))  # bundled sample image
    assert ok and m.frames_have_face([jpeg.tobytes()]) is True


def test_model_timeout_falls_back_within_budget(monkeypatch):
    client = FakeClient(ANSWER, delay=3.0)
    _with_model(monkeypatch, client)
    monkeypatch.setattr(m, "MODEL_BUDGET_S", 0.4)
    t0 = time.monotonic()
    cands = m.match(brief="cafea")["candidates"]
    assert time.monotonic() - t0 < 2.0
    assert [c["song_id"] for c in cands] == ["demo-01", "demo-02"]
    for c in cands:
        assert c["reasons"][-1] == m.TIMEOUT_NOTE and "fără model" in c["reasons"][-1]


def test_model_error_falls_back(monkeypatch):
    _with_model(monkeypatch, FakeClient(error=RuntimeError("boom")))
    for c in m.match(brief="cafea")["candidates"]:
        assert c["reasons"][-1] == m.ERROR_NOTE


def test_model_bad_json_falls_back(monkeypatch):
    client = FakeClient("not an object")
    _with_model(monkeypatch, client)
    for c in m.match(brief="cafea")["candidates"]:
        assert "fără model" in c["reasons"][-1]


def test_parse_answer_clamps_and_filters():
    out = llm.parse_answer(json.dumps({"songs": [
        {"song_id": "demo-01", "fit": 1.7, "reason": "  bun  "},
        {"song_id": "demo-03", "fit": 0.9, "reason": "nu e oferit"},
        {"song_id": "demo-02", "fit": "x", "reason": "?"},
    ]}), {"demo-01", "demo-02"})
    assert out == {"demo-01": {"fit": 1.0, "reason": "bun"}}
    with pytest.raises(llm.ModelError):
        llm.parse_answer("{}", {"demo-01"})


def test_refusal_raises():
    class Refusing(FakeClient):
        def _create(self, **params):
            return SimpleNamespace(stop_reason="refusal", content=[])

    with pytest.raises(llm.ModelError):
        llm.rate_songs("x", [{"song_id": "demo-01"}], [], client=Refusing())


def test_cli_prints_json(capsys, no_model):
    assert m.main(["--brief", "cafea caldă"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["candidates"]) == 2
