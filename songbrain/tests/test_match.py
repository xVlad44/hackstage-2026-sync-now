"""Tests for songbrain.match (no network: the model backend is always faked).

They run on their own data folder (SYNC_NOW_DATA): the demo songs' analyses copied from data/songs, a catalogue
written here, and data/clips linked in, so songs the label adds to the real catalogue cannot change the results."""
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
from songbrain import explain as ex, llm, llm_cli, match as m

DATA = data_dir()  # the real data folder (read at import, before any fixture): analyses and clips are copied from it
SECRET_VARS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
# SYNC_NOW_LOOK_*: another test file may have loaded .env into os.environ before these run.
ENV_VARS = ("SYNC_NOW_LLM", "SYNC_NOW_PICK", "SYNC_NOW_PICK_TIMEOUT", "SYNC_NOW_CLI_TIMEOUT", "SYNC_NOW_CLI_MODEL",
            "SYNC_NOW_LOOK_TIMEOUT", "SYNC_NOW_LOOK_MODEL")
DEMO_CATALOGUE = [
    {"song_id": "demo-01", "rights": "clear", "tier": "hit", "rules": {"refused_categories": ["betting"]}},
    {"song_id": "demo-02", "rights": "clear", "tier": "catalogue", "rules": {"refused_categories": ["betting"]}},
    {"song_id": "demo-03", "rights": "to_check", "tier": "catalogue", "rules": {"refused_categories": []}},
]
CLIP = "clips/test_multishot_landscape.mp4"
CLIP_SHORT = "clips/test_short_portrait.mp4"


def _standin_choose_cut(analysis, target_length=15.0, prefer="chorus"):
    start = analysis["phrases"][0]["start"]
    return {"song_id": analysis["song_id"], "start": start, "end": start + min(target_length, 9.6),
            "length": min(target_length, 9.6), "fade_in": 0.02, "fade_out": 0.35, "beats": [0.0],
            "downbeats": [0.0], "reason": "stand-in"}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Never read .env (it may say SYNC_NOW_LLM=cli) and never reach a real model unless a test fakes one."""
    monkeypatch.setattr(llm, "load_env", lambda: None)
    for name in (*ENV_VARS, *SECRET_VARS):
        monkeypatch.delenv(name, raising=False)


def _write_catalogue(root: Path, songs: list[dict]) -> None:
    (root / "catalogue.json").write_text(json.dumps({"songs": songs}), encoding="utf-8")


@pytest.fixture(autouse=True)
def demo_data(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "data"
    for entry in DEMO_CATALOGUE:
        sid = entry["song_id"]
        (root / "songs" / sid).mkdir(parents=True)
        (root / "songs" / sid / "analysis.json").write_bytes((DATA / "songs" / sid / "analysis.json").read_bytes())
    (root / "clips").symlink_to(DATA / "clips", target_is_directory=True)
    _write_catalogue(root, DEMO_CATALOGUE)
    monkeypatch.setenv("SYNC_NOW_DATA", str(root))
    return root


@pytest.fixture(autouse=True)
def _cutter_available(monkeypatch):
    """Use the real cutter when it exists; a tiny stand-in otherwise."""
    if importlib.util.find_spec("cutter.cut") is None:
        monkeypatch.setitem(sys.modules, "cutter.cut", types.SimpleNamespace(choose_cut=_standin_choose_cut))


@pytest.fixture
def no_model(monkeypatch):
    """No backend (clean_env already ensures it; kept so the feature tests say what they assume)."""
    monkeypatch.setenv("SYNC_NOW_LLM", "off")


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
    cat = json.loads((data_dir() / "catalogue.json").read_text())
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

def test_face_detector_on_real_frames():
    frames = m.sample_frames(DATA / CLIP, 10.0)
    assert 1 <= len(frames) <= 4
    assert m.frames_have_face(frames) is False  # generated test pattern: no face
    skdata = pytest.importorskip("skimage.data")
    import cv2

    ok, jpeg = cv2.imencode(".jpg", cv2.cvtColor(skdata.astronaut(), cv2.COLOR_RGB2BGR))  # bundled sample image
    assert ok and m.frames_have_face([jpeg.tobytes()]) is True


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


# ------------------------------------------------------------------------------- a bigger catalogue, made up here

# (song_id, tempo, overall energy, moods, tier). The first three in alphabetical order are slow, quiet catalogue songs.
MADE_UP = [
    ("acasa", 82.0, 0.35, ["calm", "soft"], "catalogue"),
    ("alb", 84.0, 0.40, ["calm"], "catalogue"),
    ("arc", 85.0, 0.38, ["soft", "warm"], "catalogue"),
    ("ras", 100.0, 0.70, ["easy", "bright"], "hit"),
    ("tare", 116.0, 0.72, ["energetic", "warm"], "new_release"),
    ("vis", 98.0, 0.69, ["easy", "warm"], "hit"),
    ("zeu", 146.0, 0.77, ["energetic", "bright", "punchy"], "hit"),
]


@pytest.fixture
def made_up(demo_data, monkeypatch) -> Path:
    """Seven clear songs plus one "to_check" song, built from demo-01's analysis with other tempos and features."""
    base = json.loads((demo_data / "songs" / "demo-01" / "analysis.json").read_text())
    entries = []
    for sid, tempo, energy, moods, tier in MADE_UP + [("zzz-unchecked", 120.0, 0.7, ["bright"], "hit")]:
        a = dict(base, song_id=sid, title=sid.capitalize(), artist=f"Artist {sid}", tempo_bpm=tempo,
                 features={"energy": energy, "moods": moods, "mode": "major", "brightness": 0.6})
        (demo_data / "songs" / sid).mkdir(parents=True)
        (demo_data / "songs" / sid / "analysis.json").write_text(json.dumps(a))
        rights = "to_check" if sid.startswith("zzz") else "clear"
        entries.append({"song_id": sid, "rights": rights, "tier": tier,
                        "rules": {"refused_categories": ["betting", "tobacco"], "artist_share": 0.2}})
    _write_catalogue(demo_data, entries)
    monkeypatch.setitem(sys.modules, "cutter.cut", types.SimpleNamespace(choose_cut=_standin_choose_cut))
    return demo_data


# --------------------------------------------------------------------------------------------- no cue: a stated default

def test_no_signal_is_not_alphabetical_and_spreads_tempos(made_up, no_model):
    cands = m.match(brief="ceva pentru clientul nostru")["candidates"]
    ids = [c["song_id"] for c in cands]
    assert len(ids) == 3 and len(set(ids)) == 3
    assert ids != sorted(s[0] for s in MADE_UP)[:3]
    assert ids[0] in {"ras", "vis", "zeu"}  # a hit with energy near the middle-high range leads
    tempos = {s[0]: s[1] for s in MADE_UP}
    picked = [tempos[i] for i in ids]
    assert all(abs(a - b) >= m.SPREAD_BPM for i, a in enumerate(picked) for b in picked[i + 1:])
    for c in cands:
        assert m.NO_SIGNAL_REASON in c["reasons"]
        assert c["reasons"][-1] == m.NO_MODEL and c["reasons"][0].startswith("Tempo ")
        assert 0.3 <= c["score"] <= 0.7  # no cue: a modest score, never a confident one


def test_no_signal_order_is_stable(made_up, no_model):
    assert [c["song_id"] for c in m.match(brief="xyz")["candidates"]] == \
        [c["song_id"] for c in m.match(brief="abc")["candidates"]]


def test_retail_and_product_words_give_a_cue():
    for brief, stem in [("black friday macbooks", "black friday"), ("Reduceri la laptopuri", "reduce"),
                        ("ofertă de vacanță", "oferta"), ("promoție la pizza", "promoti"), ("bere rece", "bere"),
                        ("o mașină nouă", "masin"), ("parfum și bijuterii", "parfum"), ("gaming week", "gaming"),
                        ("telefon nou", "telefon"), ("electronice ieftine", "electronic"), ("lux", "lux"),
                        ("burger", "burger")]:
        w = m.wanted_from_brief(brief)
        assert stem in [s for _, s in w["hits"]], brief
        assert w["tempo"] is not None and w["energy"] is not None and w["moods"], brief
    assert m.wanted_from_brief("produsele sale, de autor")["hits"] == []  # no false hits on "sale", "autor"


def test_category_label_gives_a_cue_when_the_brief_has_none(made_up, no_model):
    cands = m.match(brief="macheta nouă", category="Sport și fitness")["candidates"]
    assert all(m.NO_SIGNAL_REASON not in c["reasons"] for c in cands)
    assert cands[0]["song_id"] in {"zeu", "tare"}  # the fast, energetic songs


# ------------------------------------------------------------------------------------------------ the model chooses

NO_PRODUCT_LOOK = {"clip_summary": "Un model de test colorat.", "category": {"id": "", "confidence": 0.1, "why": ""},
                   "product": "", "ad_needs": ""}


class FakeCli:
    """Stands in for llm_cli.ask: records each call and answers like it ({"text", "model"}). Calls with the look's
    system prompt go to `look_calls` and get `look`; every other call is a pick, in `calls`, and gets `answer`."""

    def __init__(self, answer=None, delay=0.0, error=None, look=None, look_delay=0.0, look_error=None):
        self.calls: list[dict] = []
        self.look_calls: list[dict] = []
        self._answer, self._delay, self._error = answer, delay, error
        self._look, self._look_delay, self._look_error = look or NO_PRODUCT_LOOK, look_delay, look_error

    def __call__(self, system, content, *, timeout=None, model=None):
        is_look = system.startswith(llm.LOOK_SYSTEM_PROMPT)
        (self.look_calls if is_look else self.calls).append(
            {"system": system, "content": content, "timeout": timeout, "model": model})
        delay, error, answer = ((self._look_delay, self._look_error, self._look) if is_look
                                else (self._delay, self._error, self._answer))
        if delay:
            time.sleep(delay)
        if error:
            raise error
        return {"text": "```json\n" + json.dumps(answer, ensure_ascii=False) + "\n```",
                "model": "claude-look" if is_look else "claude-fake", "wall_s": 0.1}


def _cli_backend(monkeypatch, fake: FakeCli) -> FakeCli:
    monkeypatch.setenv("SYNC_NOW_LLM", "cli")
    monkeypatch.setattr(llm_cli, "available", lambda: True)
    monkeypatch.setattr(llm_cli, "ask", fake)
    return fake


def _answer(*picks, summary=""):
    return {"clip_summary": summary,
            "picks": [{"song_id": sid, "fit": fit, "reason": reason} for sid, fit, reason in picks]}


def _sent_text(call) -> str:
    return call["content"][-1]["text"]


def _sent_songs(call) -> list[dict]:
    return json.loads(_sent_text(call).split("Songs:\n", 1)[1])


def test_model_picks_in_its_order_with_its_reasons(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(
        ("zeu", 0.91, "Tempoul de 146 BPM ține pasul cu reducerile de Black Friday."),
        ("tare", 0.74, "Energia caldă se potrivește doar parțial cu un laptop."),
        ("vis", 0.55, "Ritmul relaxat dă o alternativă calmă."))))
    res = m.match(brief="black friday macbooks", customer_kind="agency", category="Tehnologie")
    assert [c["song_id"] for c in res["candidates"]] == ["zeu", "tare", "vis"]
    first = res["candidates"][0]
    assert first["score"] == 0.91
    assert first["reasons"][0] == "Tempoul de 146 BPM ține pasul cu reducerile de Black Friday."
    assert first["reasons"][1].startswith("Tempo 146") and len(first["reasons"]) == 2
    assert first["cut"]["song_id"] == "zeu"
    assert not any("fără model" in r for c in res["candidates"] for r in c["reasons"])
    assert len(fake.calls) == 1 and fake.calls[0]["system"] == llm.PICK_SYSTEM_PROMPT + llm.PICK_JSON_RULE

    rec = res["explain"]
    assert rec["status"] == "done" and rec["source"] == "model" and rec["backend"] == "cli"
    assert rec["model"] == "claude-fake" and rec["saw_frames"] is False and rec["clip_summary"] is None
    assert rec["songs"][1] == {"song_id": "tare", "fit": 0.74,
                               "reason": "Energia caldă se potrivește doar parțial cu un laptop."}
    assert rec["elapsed_s"] >= 0


def test_pick_request_offers_all_clear_songs_without_rules(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.8, "Bun."))))
    m.match(brief="black friday macbooks", customer_kind="festival_sponsor", category="Tehnologie")
    call = fake.calls[0]
    text = _sent_text(call)
    assert "Brand category: Tehnologie." in text and "Customer kind: Sponsor de festival (festival_sponsor)." in text
    assert "black friday macbooks" in text
    songs = _sent_songs(call)
    assert sorted(s["song_id"] for s in songs) == sorted(s[0] for s in MADE_UP)  # every clear song, no "to_check"
    assert set(songs[0]) == {"song_id", "title", "artist", "tempo_bpm", "energy", "moods", "mode", "brightness",
                             "tier", "energy_rank", "tempo_rank"}  # no notes written for these songs
    for banned in ("refused", "rules", "artist_share", "betting", "tobacco"):
        assert banned not in text  # refusals happen at the licence step, never in the pick
    assert [b for b in call["content"] if b["type"] == "image"] == []  # no clip: no frames
    assert 0 < call["timeout"] <= ex.PICK_DEFAULT_TIMEOUT_S


def test_unknown_and_repeated_ids_are_dropped_and_filled(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(_answer(
        ("nu-exista", 0.99, "Inventată."), ("zeu", 0.9, "Rapidă."), ("zeu", 0.2, "Din nou."),
        ("zzz-unchecked", 0.9, "Nu e oferită."), ("tare", 0.7, "Caldă."))))
    res = m.match(brief="black friday", category="Tehnologie")
    ids = [c["song_id"] for c in res["candidates"]]
    assert ids[:2] == ["zeu", "tare"] and len(ids) == 3 and len(set(ids)) == 3
    assert "zzz-unchecked" not in ids and "nu-exista" not in ids
    filler = res["candidates"][2]
    assert filler["reasons"][-1] == m.FILL_REASON and filler["reasons"][0].startswith("Tempo ")
    assert [s["song_id"] for s in res["explain"]["songs"]] == ["zeu", "tare"]
    assert res["candidates"][0]["reasons"][0] == "Rapidă."


def test_a_pick_the_model_rates_as_poor_is_dropped_and_the_rest_come_best_first(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(_answer(
        ("tare", 0.72, "Caldă."), ("vis", 0.1, "se potrivește doar parțial"), ("zeu", 0.8, "Rapidă."))))
    res = m.match(brief="credit ipotecar", category="Tehnologie")
    ids = [c["song_id"] for c in res["candidates"]]
    assert ids[:2] == ["zeu", "tare"] and len(ids) == 3 and len(set(ids)) == 3
    assert all(c["score"] >= m.MIN_PICK_FIT for c in res["candidates"][:2])
    assert [s["song_id"] for s in res["explain"]["songs"]] == ["zeu", "tare"]


def test_fewer_than_three_picks_are_filled_from_features(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(_answer(("vis", 0.6, "Singura potrivită."))))
    res = m.match(brief="ceva", category="Tehnologie")
    ids = [c["song_id"] for c in res["candidates"]]
    assert ids[0] == "vis" and len(ids) == 3 and len(set(ids)) == 3
    assert all(c["reasons"][-1] == m.FILL_REASON for c in res["candidates"][1:])
    assert res["explain"]["status"] == "done" and len(res["explain"]["songs"]) == 1


def test_candidates_from_picks_builds_like_a_model_pick_without_asking(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.8, "Nu trebuie întrebat."))))
    picks = [{"song_id": "zeu", "fit": 0.91, "reason": "Salvată: rapidă."},
             {"song_id": "zzz-unchecked", "fit": 0.9, "reason": "Nu mai e oferită."},
             {"song_id": "nu-exista", "fit": 0.8, "reason": "Inventată."},
             {"song_id": "tare", "fit": 0.74, "reason": "Salvată: caldă."}]
    out = m.candidates_from_picks(picks, brief="black friday macbooks", clip_length=7.5, category="Tehnologie")
    assert fake.calls == []  # no model call
    assert [p["song_id"] for p in out["kept"]] == ["zeu", "tare"]
    cands = out["candidates"]
    ids = [c["song_id"] for c in cands]
    assert ids[:2] == ["zeu", "tare"] and len(ids) == 3 and len(set(ids)) == 3
    assert "zzz-unchecked" not in ids and "nu-exista" not in ids
    first = cands[0]
    assert first["score"] == 0.91 and first["reasons"][0] == "Salvată: rapidă."
    assert first["reasons"][1].startswith("Tempo 146") and len(first["reasons"]) == 2
    assert first["cut"]["song_id"] == "zeu" and first["cut"]["length"] == 7.5  # cut for this clip's length
    assert cands[2]["reasons"][-1] == m.FILL_REASON  # the default filler line
    custom = m.candidates_from_picks(picks[:1], brief="x", fill_reason="Completează.")
    assert all(c["reasons"][-1] == "Completează." for c in custom["candidates"][1:])
    assert m.candidates_from_picks([{"song_id": "nu-exista", "fit": 1, "reason": "x"}])["kept"] == []


def test_pick_timeout_falls_back_within_the_cap(made_up, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_PICK_TIMEOUT", "0.6")
    _cli_backend(monkeypatch, FakeCli(_answer(("zeu", 0.9, "x")), delay=3.0))
    t0 = time.monotonic()
    res = m.match(brief="black friday macbooks")
    assert time.monotonic() - t0 < 1.5
    cands = res["candidates"]
    assert len(cands) == 3 and all(c["reasons"][-1] == m.PICK_TIMEOUT_REASON for c in cands)
    assert [c["song_id"] for c in cands] == [c["song_id"] for c in m.match(brief="black friday macbooks",
                                                                             model_pick=False)["candidates"]]
    rec = res["explain"]
    assert rec["status"] == "failed" and rec["source"] == "features" and rec["note"] == ex.TIMEOUT_NOTE
    assert [s["song_id"] for s in rec["songs"]] == [c["song_id"] for c in cands]


def test_pick_error_falls_back_and_says_so(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(error=llm_cli.CliError("exit 1")))
    res = m.match(brief="black friday macbooks")
    assert all(c["reasons"][-1] == m.PICK_ERROR_REASON for c in res["candidates"])
    assert not any("fără model" in r for c in res["candidates"] for r in c["reasons"])
    assert res["explain"]["status"] == "failed" and res["explain"]["note"] == ex.ERROR_NOTE


def test_unreadable_answer_falls_back(made_up, monkeypatch):
    fake = FakeCli({"picks": "none"})
    _cli_backend(monkeypatch, fake)
    res = m.match(brief="pizza")
    assert res["explain"]["status"] == "failed" and res["explain"]["note"] == ex.BAD_ANSWER_NOTE
    assert len(fake.calls) == 1  # one attempt, never a second


def test_pick_features_switch_forces_todays_behaviour(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("zeu", 0.9, "x"))))
    monkeypatch.setenv("SYNC_NOW_PICK", "features")
    res = m.match(brief="black friday macbooks", category="Tehnologie")
    assert fake.calls == [] and "explain" not in res
    assert all(c["reasons"][-1] == m.NO_MODEL for c in res["candidates"])


def test_no_backend_means_no_pick(made_up, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_LLM", "cli")
    monkeypatch.setattr(llm_cli, "available", lambda: False)  # claude not on PATH
    monkeypatch.setattr(llm_cli, "ask", lambda *a, **k: pytest.fail("no backend: no call"))
    res = m.match(brief="black friday")
    assert "explain" not in res and all(c["reasons"][-1] == m.NO_MODEL for c in res["candidates"])


def test_frames_go_to_the_look_only_and_never_with_a_face(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.8, "Bun."))))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    res = m.match(clip_path=CLIP)
    images = [b for b in fake.look_calls[0]["content"] if b["type"] == "image"]
    assert len(images) == 2  # LOOK_FRAMES
    assert [b for b in fake.calls[0]["content"] if b["type"] == "image"] == []  # the pick is text only
    assert "Clip (measured locally)" in _sent_text(fake.calls[0])
    assert res["explain"]["saw_frames"] is True and res["explain"]["clip_summary"] == "Un model de test colorat."
    assert res["explain"]["look"] == "ok"

    monkeypatch.setattr(m, "frames_have_face", lambda frames: True)
    res = m.match(clip_path=CLIP)
    assert len(fake.look_calls) == 1  # a face: the look is skipped, no call
    assert [b for b in fake.calls[-1]["content"] if b["type"] == "image"] == []
    assert res["explain"]["saw_frames"] is False and res["explain"]["clip_summary"] is None
    assert res["explain"]["note"] == ex.FACE_NOTE and res["explain"]["look"] == "skipped_face"

    monkeypatch.setattr(m, "frames_have_face", lambda frames: None)  # the check could not run: fail closed
    res = m.match(clip_path=CLIP)
    assert len(fake.look_calls) == 1
    assert res["explain"]["note"] == ex.FACE_UNCHECKED_NOTE and res["explain"]["look"] == "skipped_face"


def test_api_backend_pick_uses_the_sdk_path(made_up, monkeypatch):
    client = FakeClient(_answer(("tare", 0.8, "Caldă și energică.")))
    monkeypatch.setenv("SYNC_NOW_LLM", "api")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(llm, "make_client", lambda timeout: client)
    monkeypatch.setattr(llm_cli, "ask", lambda *a, **k: pytest.fail("path B must not run"))
    res = m.match(brief="vacanță", category="Turism")
    assert res["candidates"][0]["song_id"] == "tare" and res["explain"]["backend"] == "api"
    params = client.calls[0]
    assert params["system"] == llm.PICK_SYSTEM_PROMPT
    assert params["output_config"]["format"]["schema"] == llm.PICK_SCHEMA
    assert "Brand category: Turism." in params["messages"][0]["content"][-1]["text"]


# ------------------------------------------------------------------------------------- variety across requests

def test_recent_songs_rotate_the_feature_ranking(made_up, no_model):
    first = m.match(brief="black friday")["candidates"]
    ids = [c["song_id"] for c in first]
    assert ids[:2] == ["tare", "zeu"]  # close in score (0.82 and 0.78 on features)
    again = m.match(brief="black friday", recent=["tare"])["candidates"]
    assert [c["song_id"] for c in again][:2] == ["zeu", "tare"]  # the song shown last steps back
    assert {c["song_id"]: c["score"] for c in again} == {c["song_id"]: c["score"] for c in first}  # scores stay
    # A whole recent list brings in a song that was not shown, when it is close enough.
    shown = [c["song_id"] for c in m.match(brief="cafea")["candidates"]]
    fresh = [c["song_id"] for c in m.match(brief="cafea", recent=shown)["candidates"]]
    assert fresh != shown and set(fresh) - set(shown)


def test_recent_songs_rotate_the_no_cue_default(made_up, no_model):
    first = [c["song_id"] for c in m.match(brief="ceva")["candidates"]]
    second = [c["song_id"] for c in m.match(brief="ceva", recent=first)["candidates"]]
    assert second != first


def test_recent_ids_reach_the_pick_request(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.8, "Bun."))))
    m.match(brief="pizza", recent=["zeu", "nu-exista", "tare", "zeu"])
    text = _sent_text(fake.calls[0])
    assert "Shown to the last customers (most recent first): zeu, tare." in text  # unknown and repeated ids dropped
    assert "recently shown song" in fake.calls[0]["system"]
    fake.calls.clear()
    m.match(brief="pizza")
    assert "Shown to the last customers" not in _sent_text(fake.calls[0])


def test_song_order_follows_the_shuffle(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.8, "Bun."))))
    monkeypatch.setattr(ex.random, "shuffle", lambda xs: xs.reverse())  # stub: a known reorder
    m.match(brief="pizza")
    assert [s["song_id"] for s in _sent_songs(fake.calls[0])] == [s[0] for s in reversed(MADE_UP)]


def test_song_order_changes_between_calls(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.8, "Bun."))))
    ex.random.seed(7)
    orders = set()
    for _ in range(4):
        m.match(brief="pizza")
        orders.add(tuple(s["song_id"] for s in _sent_songs(fake.calls[-1])))
    assert len(orders) > 1


# ------------------------------------------------------------------------------------- the ad's category

CATEGORIES = [{"id": "coffee", "label": "Cafea"}, {"id": "tech", "label": "Tehnologie"},
              {"id": "alcohol", "label": "Alcool"}, {"id": "betting", "label": "Pariuri și jocuri de noroc"},
              {"id": "kids", "label": "Produse pentru copii"}, {"id": "retail", "label": "Magazine și supermarketuri"},
              {"id": "soft_drinks", "label": "Băuturi răcoritoare"}, {"id": "home", "label": "Casă și decorațiuni"}]
NONE_DETECTED = {"id": None, "label": None, "source": None, "confidence": None, "why": None}


@pytest.mark.parametrize("brief, cid", [
    ("ofertă la espresso în cafeneaua noastră", "coffee"), ("Coffee to go", "coffee"),
    ("meniu nou cu pizza", "food"), ("colecția de rochii de vară", "fashion"), ("ruj și machiaj", "beauty"),
    ("abonament la sală de fitness", "fitness"), ("o mașină electrică", "automotive"),
    ("laptopuri de gaming", "tech"), ("abonament cu telefon 5G", "telecom"), ("vacanță la hotel", "travel"),
    ("credit cu dobândă mică la bancă", "finance"), ("jucării pentru copii", "kids"),
    ("o băutură energizantă", "energy_drinks"), ("bere, vin și whisky", "alcohol"), ("țigări și vape", "tobacco"),
    ("pariuri la casino", "betting"), ("votați partidul", "politics"),
    ("o doză de suc", "soft_drinks"), ("cola rece și limonadă", "soft_drinks"), ("apă minerală", "soft_drinks"),
    ("ciocolată și biscuiți", "snacks"), ("reduceri la supermarket", "retail"), ("canapea și decorațiuni", "home"),
    ("vitamine de la farmacie", "health"), ("bilete la concert", "events"),
])
def test_word_list_finds_each_category(brief, cid):
    assert m.detect_by_words(brief)["id"] == cid


def test_word_list_finds_nothing_in_plain_text():
    for brief in ("produsele sale, de autor", "un clip frumos", "", None, "o colaborare", "eventual acasă"):
        assert m.detect_by_words(brief) is None


def test_categories_by_words_without_a_model(made_up, no_model):
    res = m.match(brief="ofertă la espresso în cafeneaua noastră", categories=CATEGORIES)
    assert res["detected_category"] == {"id": "coffee", "label": "Cafea", "source": "words", "confidence": 0.8,
                                        "why": "în cuvintele tale: „espresso”, „cafeneaua”"}
    assert res["category_used"] == "coffee"
    res = m.match(brief="ceva frumos", categories=CATEGORIES)
    assert res["detected_category"] == NONE_DETECTED and res["category_used"] == "other"  # never null: ask
    assert res["category_confirm"] == {"needed": True, "reason": "no_signal", "suggestions": [], "basis": "none"}


def test_the_requested_category_wins_for_category_used(made_up, no_model):
    res = m.match(brief="ofertă la espresso", category="tech", categories=CATEGORIES)
    assert res["detected_category"]["id"] == "coffee"  # still reported
    assert res["category_used"] == "tech"
    assert m.match(brief="x", category="Tehnologie", categories=CATEGORIES)["category_used"] == "tech"  # a label


def test_a_category_found_by_words_steers_the_ranking_like_a_requested_one(made_up, no_model):
    by_words = m.match(brief="o promo cu un pahar de vin")  # "vin" -> alcohol; "promo" alone is a cue already
    assert by_words["detected_category"]["id"] == "alcohol"
    quiet = m.match(brief="un pahar de whisky")  # no lexicon cue: the alcohol category steers the ranking
    requested = m.match(brief="un pahar", category="alcohol")
    assert [c["song_id"] for c in quiet["candidates"]] == [c["song_id"] for c in requested["candidates"]]
    assert all(m.NO_SIGNAL_REASON not in c["reasons"] for c in quiet["candidates"])


def _with_category(category, *picks):
    answer = _answer(*picks)
    answer["category"] = category
    return answer


def test_the_model_reports_the_category(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_with_category(
        {"id": "coffee", "confidence": 0.82, "why": "espresso şi cafenea în brief"}, ("ras", 0.8, "Bun."))))
    res = m.match(brief="ofertă la espresso în cafeneaua noastră", categories=CATEGORIES)
    assert res["detected_category"] == {"id": "coffee", "label": "Cafea", "source": "model", "confidence": 0.82,
                                        "why": "espresso și cafenea în brief"}
    assert res["category_used"] == "coffee"
    text = _sent_text(fake.calls[0])
    assert "Ad categories (id: label): coffee: Cafea; tech: Tehnologie;" in text
    assert "Brand category" not in text  # the customer chose none
    assert "never from people" in fake.calls[0]["system"]


def test_the_customer_category_is_told_and_wins(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_with_category(
        {"id": "coffee", "confidence": 0.7, "why": "o ceașcă"}, ("ras", 0.8, "Bun."))))
    res = m.match(brief="espresso", category="tech", categories=CATEGORIES)
    assert "Brand category: Tehnologie (tech)." in _sent_text(fake.calls[0])
    assert res["detected_category"]["id"] == "coffee" and res["category_used"] == "tech"


def test_an_unknown_category_id_becomes_null(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(_with_category(
        {"id": "weapons", "confidence": 0.9, "why": "x"}, ("ras", 0.8, "Bun."))))
    res = m.match(brief="espresso", categories=CATEGORIES)
    assert res["detected_category"]["id"] is None and res["detected_category"]["source"] == "model"
    assert res["category_used"] == "other"
    assert res["category_confirm"]["needed"] is True and res["category_confirm"]["reason"] == "no_signal"
    assert res["category_confirm"]["suggestions"] == [{"id": "coffee", "label": "Cafea"}]  # the brief's word


def test_no_category_in_the_answer_falls_back_to_words(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.8, "Bun."))))
    res = m.match(brief="pariuri la casino", categories=CATEGORIES)
    assert res["detected_category"]["source"] == "words" and res["detected_category"]["id"] == "betting"


def test_failed_pick_falls_back_to_words(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(error=llm_cli.CliError("exit 1")))
    res = m.match(brief="bere rece", categories=CATEGORIES)
    assert res["detected_category"]["source"] == "words" and res["category_used"] == "alcohol"


def test_no_frames_and_no_brief_ignores_the_model_category(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(_with_category(
        {"id": "tech", "confidence": 0.9, "why": "ghicit"}, ("ras", 0.8, "Bun."))))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: True)  # no frames go out
    res = m.match(clip_path=CLIP, categories=CATEGORIES)
    assert res["detected_category"] == NONE_DETECTED and res["category_used"] == "other"
    assert res["category_confirm"] == {"needed": True, "reason": "no_signal", "suggestions": [], "basis": "none"}


def test_parse_category_is_strict():
    ids = {"coffee", "tech"}
    assert llm.parse_category({"id": "tech", "confidence": 1.7, "why": "  un  laptop "}, ids) == \
        {"id": "tech", "confidence": 1.0, "why": "un laptop"}
    assert llm.parse_category({"id": "TECH", "confidence": "x", "why": ""}, ids) == \
        {"id": None, "confidence": None, "why": None}
    assert llm.parse_category({"id": None}, ids)["id"] is None
    assert llm.parse_category("tech", ids) is None and llm.parse_category(None, ids) is None


@pytest.mark.parametrize("kind, line", [
    ("local_brand", "Customer kind: Brand local (local_brand)."), ("agency", "Customer kind: Agenție (agency)."),
    ("pirate", "Customer kind: Client (other)."), ("", "Customer kind: Client (other)."),
])
def test_customer_kind_label_sent_to_the_model(made_up, monkeypatch, kind, line):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.8, "Bun."))))
    m.match(brief="pizza", customer_kind=kind)
    assert line in _sent_text(fake.calls[0])


# ------------------------------------------------------------------------------------- the label's notes

def _notes(root: Path, sid: str, notes) -> None:
    (root / "songs" / sid / "meta.json").write_text(json.dumps({"song_id": sid, "title": sid, "notes": notes}),
                                                    encoding="utf-8")


def test_notes_reach_the_request_and_empty_ones_are_left_out(made_up, monkeypatch):
    _notes(made_up, "zeu", {"language": "ro", "genre": "pop", "lyric_mood": ["melancolic", ""],
                            "theme": "despre o despărțire", "flags": ["explicit_language", "unknown-flag"],
                            "basis": "lyrics"})
    _notes(made_up, "ras", {"language": None, "genre": "", "lyric_mood": [], "theme": None, "flags": []})
    (made_up / "songs" / "vis" / "meta.json").write_text("{not json", encoding="utf-8")
    _notes(made_up, "tare", "a string, not an object")
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("vis", 0.8, "Bun."))))
    res = m.match(brief="pizza")
    sent = {song["song_id"]: song for song in _sent_songs(fake.calls[0])}
    assert {k: sent["zeu"][k] for k in ("language", "genre", "lyric_mood", "theme", "flags")} == {
        "language": "ro", "genre": "pop", "lyric_mood": ["melancolic"], "theme": "despre o despărțire",
        "flags": ["explicit_language"]}
    assert "basis" not in sent["zeu"]
    for sid in ("ras", "vis", "tare", "acasa"):  # empty, unreadable, malformed and missing notes: no note fields
        assert not set(sent[sid]) & {"language", "genre", "lyric_mood", "theme", "flags"}, sid
    assert res["candidates"][0]["song_id"] == "vis"  # a song with broken notes still works
    assert "Use the notes." in fake.calls[0]["system"] and "Never quote lyrics." in fake.calls[0]["system"]


def test_ranks_say_where_a_song_stands(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.8, "Bun."))))
    m.match(brief="pizza")
    sent = {song["song_id"]: song for song in _sent_songs(fake.calls[0])}
    n = len(MADE_UP)
    assert sent["zeu"]["tempo_rank"] == f"1 of {n}" and sent["zeu"]["energy_rank"] == f"1 of {n}"
    assert sent["acasa"]["tempo_rank"] == f"{n} of {n}" and sent["acasa"]["energy_rank"] == f"{n} of {n}"
    assert sent["tare"]["energy_rank"] == f"2 of {n}"  # 0.72, below zeu's 0.77


def test_flagged_songs_never_go_to_kids_in_the_feature_ranking(made_up, no_model):
    before = [c["song_id"] for c in m.match(brief="black friday", category="kids")["candidates"]]
    assert "zeu" in before
    _notes(made_up, "zeu", {"flags": ["violence"]})
    after = [c["song_id"] for c in m.match(brief="black friday", category="kids")["candidates"]]
    assert "zeu" not in after and len(after) == 3
    assert "zeu" in [c["song_id"] for c in m.match(brief="black friday")["candidates"]]  # other briefs keep it


def test_flagged_songs_rank_lower_for_coffee(made_up, no_model):
    plain = {c["song_id"]: c["score"] for c in m.match(brief="black friday", category="coffee")["candidates"]}
    order = list(plain)
    _notes(made_up, order[0], {"flags": ["alcohol"]})
    flagged = m.match(brief="black friday", category="coffee")["candidates"]
    ids = [c["song_id"] for c in flagged]
    assert ids[0] != order[0]
    if order[0] in ids:
        assert {c["song_id"]: c["score"] for c in flagged}[order[0]] == round(plain[order[0]] - m.FLAG_PENALTY, 2)


def test_flagged_model_pick_is_dropped_for_kids(made_up, monkeypatch):
    _notes(made_up, "zeu", {"flags": ["sexual"]})
    _cli_backend(monkeypatch, FakeCli(_answer(("zeu", 0.9, "Rapidă."), ("ras", 0.7, "Veselă."))))
    res = m.match(brief="jucării", category="kids")
    ids = [c["song_id"] for c in res["candidates"]]
    assert "zeu" not in ids and ids[0] == "ras" and len(ids) == 3
    assert [x["song_id"] for x in res["explain"]["songs"]] == ["ras"]


# ------------------------------------------------------------------- new categories and the clip beating the form

def test_new_category_profiles_steer_the_ranking(made_up, no_model):
    def first(cat):
        return m.match(brief="macheta", category=cat, categories=CATEGORIES)["candidates"]
    assert first("soft_drinks")[0]["song_id"] in {"tare", "zeu", "ras"}  # upbeat and bright
    assert all(m.NO_SIGNAL_REASON not in c["reasons"] for c in first("soft_drinks"))
    assert all(m.NO_SIGNAL_REASON not in c["reasons"] for c in first("home"))
    assert all(m.NO_SIGNAL_REASON in c["reasons"] for c in first("retail"))  # neutral: the stated default
    assert all(m.NO_SIGNAL_REASON in c["reasons"] for c in first("other"))


def _look(category, summary="O doză roșie pe un scaun.", product="doză de suc", needs="avânt și prospețime"):
    return {"clip_summary": summary, "category": category, "product": product, "ad_needs": needs}


def _clip_pick(monkeypatch, category, *picks):
    """A clip whose look reads `category`; the pick answers `picks` (and no category: it has the look's)."""
    fake = _cli_backend(monkeypatch, FakeCli(_answer(*picks), look=_look(category)))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    return fake


def test_the_clip_beats_the_form(made_up, monkeypatch):
    fake = _clip_pick(monkeypatch, {"id": "soft_drinks", "confidence": 0.8, "why": "o doză de suc"},
                      ("zeu", 0.85, "Ritmul de 146 BPM dă avânt unei doze de suc."))
    res = m.match(clip_path=CLIP, category="coffee", categories=CATEGORIES)
    assert res["category_used"] == "soft_drinks"
    assert res["category_conflict"] == {"sent": "coffee", "detected": "soft_drinks"}
    assert res["detected_category"]["id"] == "soft_drinks" and res["detected_category"]["source"] == "model"
    text = _sent_text(fake.calls[0])
    assert ("Brand category: Băuturi răcoritoare (soft_drinks): the clip clearly shows it, although the form said "
            "Cafea (coffee).") in text
    assert "Category the clip shows: Băuturi răcoritoare (soft_drinks), confidence 0.80." in text
    assert "Product: doză de suc." in text and "What an ad for it needs from its music: avânt și prospețime." in text
    assert "Ad categories" not in text  # the pick does not read the category again
    system = fake.calls[0]["system"]
    assert system == llm.PICK_SEEN_SYSTEM_PROMPT + llm.PICK_SEEN_JSON_RULE
    assert "a fizzy drink wants lift" in system and "never for all three picks" in system


def test_a_weak_reading_does_not_beat_the_form(made_up, monkeypatch):
    _clip_pick(monkeypatch, {"id": "soft_drinks", "confidence": 0.4, "why": "poate suc"}, ("ras", 0.7, "Bun."))
    res = m.match(clip_path=CLIP, category="coffee", categories=CATEGORIES)
    assert res["category_used"] == "coffee" and res["category_conflict"] is None
    assert res["detected_category"]["id"] == "soft_drinks"  # still reported


def test_without_frames_the_sent_category_wins(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(_with_category({"id": "soft_drinks", "confidence": 0.95, "why": "suc"},
                                                     ("ras", 0.7, "Bun."))))
    res = m.match(brief="o doză de suc rece", category="coffee", categories=CATEGORIES)  # a brief only
    assert res["category_used"] == "coffee" and res["category_conflict"] is None
    monkeypatch.setattr(m, "frames_have_face", lambda frames: True)  # a face: no frames go out
    res = m.match(brief="o doză de suc", clip_path=CLIP, category="coffee", categories=CATEGORIES)
    assert res["category_used"] == "coffee" and res["category_conflict"] is None


def test_no_conflict_when_nothing_was_sent_or_it_agrees(made_up, monkeypatch):
    _clip_pick(monkeypatch, {"id": "soft_drinks", "confidence": 0.9, "why": "o doză"}, ("ras", 0.7, "Bun."))
    res = m.match(clip_path=CLIP, categories=CATEGORIES)
    assert res["category_used"] == "soft_drinks" and res["category_conflict"] is None
    res = m.match(clip_path=CLIP, category="soft_drinks", categories=CATEGORIES)
    assert res["category_used"] == "soft_drinks" and res["category_conflict"] is None


def test_a_detected_category_that_wins_also_sets_the_rules(made_up, monkeypatch):
    _notes(made_up, "zeu", {"flags": ["violence"]})
    _clip_pick(monkeypatch, {"id": "kids", "confidence": 0.9, "why": "o jucărie"},
               ("zeu", 0.9, "Rapidă."), ("ras", 0.7, "Veselă."))
    res = m.match(clip_path=CLIP, category="coffee", categories=CATEGORIES)
    ids = [c["song_id"] for c in res["candidates"]]
    assert res["category_used"] == "kids" and "zeu" not in ids and len(ids) == 3  # fillers follow kids too


def test_category_conflict_is_null_without_a_model(made_up, no_model):
    res = m.match(brief="o doză de suc", category="coffee", categories=CATEGORIES)
    assert res["category_conflict"] is None and res["category_used"] == "coffee"


# ------------------------------------------------------------------------------- two calls: the look, then the pick

CAN_LOOK = _look({"id": "soft_drinks", "confidence": 0.93, "why": "o doză de suc"})


def test_look_then_text_pick_reports_both_timings(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("zeu", 0.9, "Avânt pentru o doză rece.")), look=CAN_LOOK))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    res = m.match(clip_path=CLIP, category="coffee", categories=CATEGORIES)
    rec = res["explain"]
    assert rec["look"] == "ok" and rec["look_model"] == "claude-look" and rec["model"] == "claude-fake"
    assert rec["elapsed_s"] == round(rec["look_elapsed_s"] + rec["pick_elapsed_s"], 2)
    assert rec["saw_frames"] is True and rec["clip_summary"] == "O doză roșie pe un scaun."
    assert res["detected_category"]["source"] == "model" and res["detected_category"]["confidence"] == 0.93
    assert res["category_used"] == "soft_drinks" and res["category_conflict"]["detected"] == "soft_drinks"
    assert len(fake.look_calls) == 1 and len(fake.calls) == 1
    assert fake.look_calls[0]["timeout"] <= ex.LOOK_DEFAULT_TIMEOUT_S


def test_without_a_clip_there_is_no_look(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_with_category({"id": "coffee", "confidence": 0.8, "why": "espresso"},
                                                            ("ras", 0.8, "Bun."))))
    res = m.match(brief="ofertă la espresso", categories=CATEGORIES)
    assert fake.look_calls == [] and res["explain"]["look"] == "none"
    assert fake.calls[0]["system"] == llm.PICK_SYSTEM_PROMPT + llm.PICK_JSON_RULE  # still reads the brief's category
    assert res["detected_category"]["id"] == "coffee" and res["detected_category"]["source"] == "model"


@pytest.mark.parametrize("look_kw, status", [({"look_delay": 4.0}, "timeout"),
                                             ({"look_error": llm_cli.CliError("exit 1")}, "error")])
def test_a_failed_look_never_blocks_the_pick(made_up, monkeypatch, look_kw, status):
    monkeypatch.setenv("SYNC_NOW_LOOK_TIMEOUT", "2")
    fake = _cli_backend(monkeypatch, FakeCli(_with_category({"id": "", "confidence": 0.0, "why": ""},
                                                            ("ras", 0.8, "Bun.")), **look_kw))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    t0 = time.monotonic()
    res = m.match(clip_path=CLIP, category="coffee", categories=CATEGORIES)
    assert time.monotonic() - t0 < 3.5
    rec = res["explain"]
    assert rec["status"] == "done" and rec["look"] == status and rec["saw_frames"] is False
    assert res["candidates"][0]["song_id"] == "ras"
    assert res["category_used"] == "coffee" and res["category_conflict"] is None  # the category sent goes on
    assert "Brand category: Cafea (coffee)." in _sent_text(fake.calls[0])
    assert fake.calls[0]["system"] == llm.PICK_SYSTEM_PROMPT + llm.PICK_JSON_RULE  # the no-look reply shape


def test_a_failed_pick_keeps_the_looks_reading(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(error=llm_cli.CliError("exit 1"), look=CAN_LOOK))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    res = m.match(clip_path=CLIP, category="coffee", categories=CATEGORIES)
    assert res["explain"]["status"] == "failed" and res["explain"]["look"] == "ok"
    assert res["category_used"] == "soft_drinks" and res["detected_category"]["source"] == "model"
    assert all(c["reasons"][-1] == m.PICK_ERROR_REASON for c in res["candidates"])


def test_api_backend_makes_both_calls(made_up, monkeypatch):
    both = {**CAN_LOOK, **_answer(("tare", 0.8, "Caldă și energică."))}  # one fake answer serves both parsers
    client = FakeClient(both)
    monkeypatch.setenv("SYNC_NOW_LLM", "api")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(llm, "make_client", lambda timeout: client)
    monkeypatch.setattr(llm_cli, "ask", lambda *a, **k: pytest.fail("path B must not run"))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    res = m.match(clip_path=CLIP, categories=CATEGORIES)
    look, pick = client.calls
    assert look["system"] == llm.LOOK_SYSTEM_PROMPT and look["output_config"]["format"]["schema"] == llm.LOOK_SCHEMA
    assert pick["system"] == llm.PICK_SEEN_SYSTEM_PROMPT
    assert pick["output_config"]["format"]["schema"] == llm.PICK_SEEN_SCHEMA
    assert res["candidates"][0]["song_id"] == "tare" and res["category_used"] == "soft_drinks"


# --------------------------------------------------------------- no category sent; when to ask; the customer's word

MORE_CATEGORIES = CATEGORIES + [{"id": "food", "label": "Mâncare"}, {"id": "snacks", "label": "Dulciuri și snacks"},
                                {"id": "energy_drinks", "label": "Băuturi energizante"}]
NOT_NEEDED = {"needed": False, "reason": None, "suggestions": []}


def _not_needed(basis):
    return {**NOT_NEEDED, "basis": basis}


@pytest.mark.parametrize("sent", [None, "", "   "])
def test_no_category_is_the_normal_case(made_up, no_model, sent):
    res = m.match(brief="ofertă la espresso și cappuccino", category=sent, categories=CATEGORIES)
    assert res["category_used"] == "coffee" and res["detected_category"]["source"] == "words"
    assert res["detected_category"]["confidence"] == 0.8 and res["category_confirm"] == _not_needed("words")
    res = m.match(clip_path=CLIP, category=sent, categories=CATEGORIES)  # a clip, no model, no brief
    assert res["category_used"] == "other" and len(res["candidates"]) == 3
    assert res["category_confirm"] == {"needed": True, "reason": "no_signal", "suggestions": [], "basis": "none"}


def test_one_sure_word_is_enough_and_one_weak_word_is_a_guess(made_up, no_model):
    res = m.match(brief="ofertă la espresso", categories=CATEGORIES)
    assert res["detected_category"]["confidence"] == 0.7 and res["category_used"] == "coffee"
    assert res["category_confirm"] == _not_needed("words")  # "espresso" names coffee outright: no question
    res = m.match(brief="un meniu nou de toamnă", categories=MORE_CATEGORIES)  # "meniu" alone: a guess
    assert res["detected_category"]["confidence"] == 0.5 and res["category_used"] == "food"
    assert res["detected_category"]["source"] == "words"
    assert res["category_confirm"] == {"needed": True, "reason": "low_confidence", "basis": "words",
                                       "suggestions": [{"id": "food", "label": "Mâncare"}]}


def test_rank_by_words_counts_over_every_text():
    assert m.rank_by_words("bere, whisky și pizza", None, "o doză") == ["alcohol", "food", "soft_drinks"]
    assert m.rank_by_words("o cafea și o bere") == ["coffee", "alcohol"]  # a tie keeps the list's order
    assert m.rank_by_words(None, "", "un clip frumos") == []


def test_suggestions_put_restricted_ones_first_and_stop_at_three():
    det = {"id": "snacks", "label": "Dulciuri", "source": "model", "confidence": 0.4, "why": "o ciocolată"}
    out = m.suggest_categories(det, ["bere, whisky, vodka și pizza"], MORE_CATEGORIES, m.RESTRICTED_CATEGORIES)
    assert [s["id"] for s in out] == ["alcohol", "snacks", "food"]  # an alcohol brand cannot slip through
    assert out[2] == {"id": "food", "label": "Mâncare"}
    sport = m.suggest_categories(None, ["Pariuri sportive pentru derby"], MORE_CATEGORIES + [
        {"id": "betting", "label": "Pariuri"}, {"id": "fitness", "label": "Sport și fitness"}], None)
    assert [s["id"] for s in sport] == ["betting", "fitness"]
    many = m.suggest_categories(None, ["cafea, pizza, ciocolată, bere și vacanță"], None, set())
    assert len(many) == 3 and many[0] == {"id": "coffee", "label": "coffee"}  # no list: the id is the label
    # a detected restricted category stays first: it is what was seen, not a push
    beer = {"id": "alcohol", "label": "Alcool", "source": "model", "confidence": 0.5, "why": "o sticlă"}
    assert [s["id"] for s in m.suggest_categories(beer, ["și o cafea"], CATEGORIES, None)] == ["alcohol", "coffee"]
    # ids outside the category list are never offered
    assert m.suggest_categories(None, ["pizza și cafea"], CATEGORIES, set()) == [{"id": "coffee", "label": "Cafea"}]


def test_restricted_categories_read_the_catalogue_rules(made_up):
    cat = json.loads((made_up / "catalogue.json").read_text())
    cat["songs"][0]["rules"]["approval_categories"] = ["energy_drinks"]
    (made_up / "catalogue.json").write_text(json.dumps(cat))
    held = m.restricted_categories()
    assert {"energy_drinks", "alcohol", "tobacco", "betting", "politics"} <= held and "coffee" not in held


def test_category_confirm_rule():
    weak = {"id": "coffee", "label": "Cafea", "source": "words", "confidence": 0.5, "why": "x"}
    sure = dict(weak, confidence=0.6)
    assert m.category_confirm(sure) == _not_needed("words")  # 0.6 is enough
    assert m.category_confirm(weak, texts=["espresso"])["reason"] == "low_confidence"
    assert m.category_confirm(dict(weak, confidence=None))["reason"] == "low_confidence"
    assert m.category_confirm(NONE_DETECTED) == {"needed": True, "reason": "no_signal", "suggestions": [],
                                                 "basis": "none"}
    assert m.category_confirm(None)["reason"] == "no_signal"
    assert m.category_confirm(NONE_DETECTED, sent="tech", used="tech") == _not_needed("none")  # the customer's
    assert m.category_confirm(weak, sent="tech", used="coffee", confirmed=True) == _not_needed("words")


def test_basis_tells_words_from_clip():
    look = {"id": "snacks", "label": "Dulciuri", "source": "model", "confidence": 0.4, "why": "o ciocolată"}
    assert m.category_confirm(look, from_clip=True)["basis"] == "clip"  # not sure from the clip
    assert m.category_confirm(look, from_clip=False)["basis"] == "words"  # the model read the words only
    words = dict(look, source="words")
    assert m.category_confirm(words, from_clip=True)["basis"] == "words"  # the word list never reads frames
    assert m.category_confirm(NONE_DETECTED, from_clip=True)["basis"] == "none"
    assert m.confirm_basis(None) == "none" and set(m.BASES) == {"words", "clip", "none"}


def test_the_customer_confirmed_category_beats_the_clip(made_up, monkeypatch):
    fake = _clip_pick(monkeypatch, {"id": "soft_drinks", "confidence": 0.9, "why": "o doză de suc"},
                      ("ras", 0.8, "Caldă, pentru o cafea."))
    res = m.match(clip_path=CLIP, category="coffee", categories=CATEGORIES, category_confirmed=True)
    assert res["category_used"] == "coffee" and res["category_conflict"] is None
    assert res["detected_category"]["id"] == "soft_drinks" and res["detected_category"]["confidence"] == 0.9
    assert res["category_confirm"] == _not_needed("clip")
    text = _sent_text(fake.calls[0])
    assert "Brand category: Cafea (coffee)." in text and "although the form said" not in text
    assert len(fake.look_calls) == 1 and len(fake.calls) == 1  # no extra model call
    # without the flag the clip still beats the form
    res = m.match(clip_path=CLIP, category="coffee", categories=CATEGORIES)
    assert res["category_used"] == "soft_drinks" and res["category_conflict"] == {"sent": "coffee",
                                                                                  "detected": "soft_drinks"}
    assert res["category_confirm"] == _not_needed("clip")  # read with 0.9: nothing to ask


def test_confirmed_without_a_category_changes_nothing(made_up, monkeypatch):
    _clip_pick(monkeypatch, {"id": "soft_drinks", "confidence": 0.9, "why": "o doză"}, ("ras", 0.8, "Bun."))
    res = m.match(clip_path=CLIP, categories=CATEGORIES, category_confirmed=True)
    assert res["category_used"] == "soft_drinks" and res["category_conflict"] is None


def test_a_weak_look_is_a_guess_with_suggestions_from_its_words(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.7, "Bun.")),
                                             look=_look({"id": "snacks", "confidence": 0.45, "why": "o ciocolată"},
                                                        product="o ciocolată", summary="O bucată pe o masă.")))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    res = m.match(brief="bere, whisky și pizza", clip_path=CLIP, categories=MORE_CATEGORIES)
    assert res["category_used"] == "snacks" and res["detected_category"]["source"] == "model"
    assert res["category_confirm"]["needed"] is True and res["category_confirm"]["reason"] == "low_confidence"
    # restricted first: the brief's alcohol words cannot slip through behind the look's guess
    assert [s["id"] for s in res["category_confirm"]["suggestions"]] == ["alcohol", "snacks", "food"]
    assert res["category_confirm"]["basis"] == "clip"  # not sure from the clip
    assert len(fake.look_calls) == 1 and len(fake.calls) == 1


def test_a_look_without_a_product_leaves_the_category_to_the_brief(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(_answer(("ras", 0.7, "Bun."))))  # the look sees a test pattern
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    res = m.match(brief="ofertă la espresso și cappuccino", clip_path=CLIP, categories=CATEGORIES)
    assert res["explain"]["look"] == "ok"
    assert res["detected_category"]["id"] == "coffee" and res["detected_category"]["source"] == "words"
    assert res["category_used"] == "coffee" and res["category_confirm"] == _not_needed("words")
    res = m.match(clip_path=CLIP, categories=CATEGORIES)  # nothing anywhere: the look's empty reading stays
    assert res["detected_category"]["source"] == "model" and res["detected_category"]["id"] is None
    assert res["category_used"] == "other" and res["category_confirm"]["reason"] == "no_signal"


def test_a_failed_pick_still_tells_when_to_ask(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(error=llm_cli.CliError("exit 1")))
    res = m.match(brief="un meniu nou", categories=MORE_CATEGORIES)  # one weak word
    assert res["explain"]["status"] == "failed" and res["category_used"] == "food"
    assert res["category_confirm"]["reason"] == "low_confidence" and res["category_confirm"]["basis"] == "words"


# ------------------------------------------------------------- judges, 12 Dec: words only, restricted first, reasons

# One phrase per category in Romanian with diacritics, the same without them, and one in English. Each names its
# category outright, so each must be sure (0.6 or more) from the words alone.
WORD_TABLE = {
    "coffee": ("O cafenea nouă în centru", "O cafenea noua in centru", "A new coffee place downtown"),
    "food": ("Pizza proaspătă și burgeri", "Pizza proaspata si burgeri", "Fresh pizza and burgers"),
    "snacks": ("Ciocolată cu alune și biscuiți", "Ciocolata cu alune si biscuiti", "Chocolate cookies for the break"),
    "fashion": ("Colecția nouă de rochii și pantofi", "Colectia noua de rochii si pantofi", "New sneakers and clothes"),
    "beauty": ("Un parfum nou și un ruj", "Un parfum nou si un ruj", "Lipstick and skincare"),
    "fitness": ("Abonament la sală de fitness", "Abonament la sala de fitness", "Gym workout every morning"),
    "automotive": ("O mașină electrică nouă", "O masina electrica noua", "Test drive the new car"),
    "tech": ("Laptopuri de gaming la preț bun", "Laptopuri de gaming la pret bun", "Gaming laptops and gadgets"),
    "telecom": ("Telefon nou cu abonament și roaming", "Telefon nou cu abonament si roaming",
                "A new phone with unlimited roaming"),
    "travel": ("Vacanță la mare, hotel cu plajă", "Vacanta la mare, hotel cu plaja", "Summer holiday at the beach"),
    "finance": ("Credit cu dobândă mică la bancă", "Credit cu dobanda mica la banca", "Low rates from your bank"),
    "kids": ("Jucării pentru copii", "Jucarii pentru copii", "Toys for kids"),
    "retail": ("Reduceri mari la supermarket și mall", "Reduceri mari la supermarket si mall",
               "Black Friday at the mall"),
    "home": ("Canapea nouă pentru dormitor", "Canapea noua pentru dormitor", "A new sofa and furniture"),
    "health": ("Vitamine de la farmacie, fără rețetă", "Vitamine de la farmacie, fara reteta",
               "Vitamins from the pharmacy"),
    "events": ("Concert și festival de vară", "Concert si festival de vara", "Wedding and conference season"),
    "energy_drinks": ("O băutură energizantă", "O bautura energizanta", "Energy drinks with taurine"),
    "soft_drinks": ("O doză de suc acidulat", "O doza de suc acidulat", "Cold lemonade and soda"),
    "alcohol": ("Bere rece și vin roșu", "Bere rece si vin rosu", "Cold beer and wine"),
    "tobacco": ("Țigări și tutun de calitate", "Tigari si tutun de calitate", "Cigarettes and vaping"),
    "betting": ("Pariuri pe meciul de fotbal, cote mărite", "Pariuri pe meciul de fotbal, cote marite",
                "Sports betting and casino"),
    "politics": ("Votați partidul nostru la alegerile locale", "Votati partidul nostru la alegerile locale",
                 "Vote in the election"),
    # the categories added on 12 Dec with the groups
    "pets": ("Hrană pentru câini și pisici", "Hrana pentru caini si pisici", "Pet food from the pet shop"),
    "gaming": ("Jocuri video noi pe consolă", "Jocuri video noi pe consola", "Video games on PlayStation"),
    "education": ("Cursuri de programare la universitate", "Cursuri de programare la universitate",
                  "University courses online"),
    "real_estate": ("Apartamente noi într-un ansamblu rezidențial", "Apartamente noi intr-un ansamblu rezidential",
                    "Real estate in the city"),
    "supplements": ("Suplimente alimentare cu vitamine", "Suplimente alimentare cu vitamine",
                    "Vitamin supplements every day"),
    "weight_loss": ("Program de slăbit rapid", "Program de slabit rapid", "A weight loss program"),
    "adult": ("Conținut pentru adulți", "Continut pentru adulti", "Erotic lingerie"),
    "weapons": ("Arme de vânătoare și muniție", "Arme de vanatoare si munitie", "Hunting weapons"),
    "religion": ("Slujbă la biserica parohiei", "Slujba la biserica parohiei", "Sunday church service"),
    "social_causes": ("Donații pentru un ONG local", "Donatii pentru un ONG local", "Charity for an NGO"),
    "crypto": ("Investiții în criptomonede și bitcoin", "Investitii in criptomonede si bitcoin",
               "Buy bitcoin and crypto"),
}


@pytest.mark.parametrize("cid, phrase", [(cid, p) for cid, ps in WORD_TABLE.items() for p in ps])
def test_every_category_is_sure_from_its_words(cid, phrase):
    hit = m.detect_by_words(phrase)
    assert hit is not None and hit["id"] == cid, (phrase, hit)
    assert hit["sure"] is True and hit["confidence"] >= m.CONFLICT_CONFIDENCE, (phrase, hit)


def test_the_word_table_covers_every_category():
    assert set(WORD_TABLE) | {"other"} == set(m.CATEGORY_WORDS) and len(m.CATEGORY_WORDS) == 34
    assert set(m.CATEGORY_SPECIFICITY) == set(m.CATEGORY_WORDS)
    assert all(set(weak) <= set(m.CATEGORY_WORDS[cid]) for cid, weak in m.CATEGORY_WEAK.items())


def test_betting_still_wins_over_gaming_and_the_new_lookalike_words_only_ask():
    for brief in ("Pariuri și jocuri video", "cazino online și gaming", "jocuri de noroc pe consolă",
                  "Pariuri sportive pentru gameri"):
        hit = m.detect_by_words(brief)
        assert hit["id"] == "betting" and hit["confidence"] >= m.CONFLICT_CONFIDENCE, (brief, hit)
    assert m.detect_by_words("Laptopuri de gaming")["id"] == "tech"  # two tech words, as before
    assert m.detect_by_words("gaming week")["id"] == "gaming"
    # words that also mean something else: alone they ask, never decide
    for brief, cid in [("Comanda e în curs de livrare", "education"), ("trading", "crypto"),
                       ("fundația casei", "social_causes")]:
        hit = m.detect_by_words(brief)
        assert hit["id"] == cid and hit["confidence"] < m.CONFLICT_CONFIDENCE, (brief, hit)
    assert m.detect_by_words("Arma secretă a bucătăriei: pizza")["id"] == "food"
    assert m.detect_by_words("o dietă echilibrată la restaurant")["id"] == "food"
    assert m.detect_by_words("fără cost suplimentar") is None  # "supliment" is a whole word only


@pytest.mark.parametrize("word", ["cafenea", "espresso", "cappuccino", "Cafenea", "CAPPUCCINO", "cafeneaua"])
def test_one_coffee_word_is_sure_without_a_model(made_up, no_model, word):
    res = m.match(brief=word, categories=CATEGORIES)
    det = res["detected_category"]
    assert det["id"] == "coffee" and det["source"] == "words" and det["confidence"] >= 0.6
    assert res["category_confirm"] == _not_needed("words")


@pytest.mark.parametrize("brief, cid", [
    ("Pariuri sportive pentru derby", "betting"), ("Pariuri sportive pentru derby, cote live", "betting"),
    ("sala de pariuri", "betting"), ("aplicație de pariuri", "betting"), ("aplicatie de pariuri", "betting"),
    ("pizza și bere", "alcohol"), ("bere la festival", "alcohol"), ("un joc de sloturi online", "betting"),
    ("tutun pentru narghilea la petrecere", "tobacco"), ("concert pentru partidul nostru", "politics"),
    ("haine de sport", "fashion"), ("o mașină de cafea", "coffee"), ("cafea și desert", "coffee"),
    ("energy drink for the gym", "energy_drinks"),
])
def test_two_categories_named_the_restricted_then_the_more_specific_wins(brief, cid):
    hit = m.detect_by_words(brief)
    assert hit["id"] == cid and hit["confidence"] >= 0.6, hit


def test_the_judges_betting_brief_is_betting_and_never_asks_as_sport(made_up, no_model):
    cats = CATEGORIES + [{"id": "betting", "label": "Pariuri"}, {"id": "fitness", "label": "Sport și fitness"}]
    res = m.match(brief="Pariuri sportive pentru derby, cote live", categories=cats)
    assert res["detected_category"]["id"] == "betting" and res["category_used"] == "betting"
    assert res["detected_category"]["source"] == "words" and res["category_confirm"]["needed"] is False


def test_a_weak_restricted_word_does_not_take_the_category_but_asks_first():
    for brief, cid, held in [("pun pariu că îți place cafeaua", "coffee", "betting"),
                             ("alegeri sănătoase cu suc natural", "soft_drinks", "politics")]:
        hit = m.detect_by_words(brief)
        assert hit["id"] == cid and hit["confidence"] < m.CONFLICT_CONFIDENCE, hit  # asked, not decided
        det = {"id": cid, "source": "words", "confidence": hit["confidence"]}
        sugg = m.category_confirm(det, texts=[brief], restricted=m.RESTRICTED_CATEGORIES)["suggestions"]
        assert [s["id"] for s in sugg] == [held, cid]  # the restricted one first
    assert m.detect_by_words("bere și pariuri")["confidence"] < 0.6  # two restricted ones: ask which
    assert m.detect_by_words("politica de retur")["confidence"] == 0.5  # one weak word: a guess


def test_words_never_hit_lookalikes():
    for brief in ("alergie la polen", "un clip frumos", "eventual acasă", "produsele sale, de autor"):
        assert m.detect_by_words(brief) is None, brief
    assert m.detect_by_words("alergare de dimineață")["id"] == "fitness"


def test_no_text_says_brief():
    res = m.match(brief="ceva pentru clientul nostru", categories=CATEGORIES)  # no cue
    res2 = m.match(brief="o cafea caldă", categories=CATEGORIES)
    texts = [r for x in (res, res2) for c in x["candidates"] for r in c["reasons"]]
    texts.append(res2["detected_category"]["why"])
    assert res2["detected_category"]["why"] == "în cuvintele tale: „cafea”"
    assert any("Cuvintele tale nu spun" in t for t in texts)
    for t in texts:
        low = t.lower()
        assert "brief" not in low and "industri" not in low and "domeniu" not in low, t


def test_time_and_length_texts():
    assert m.span_text(104.2, 113.4) == "1:44–1:53" and m.time_text(9.6) == "0:10" and m.time_text(0) == "0:00"
    assert m.length_text(9.6) == "9,6 s" and m.length_text(10.0) == "10 s"


# -------------------------------------------------------------------------------- the song reasons agree

def test_a_model_reason_is_the_main_one_and_the_measured_one_is_secondary(made_up, monkeypatch):
    _cli_backend(monkeypatch, FakeCli(_answer(("zeu", 0.9, "Se potrivește direct cu doza din clip."))))
    res = m.match(brief="o doză rece", customer_kind="agency")
    first = res["candidates"][0]
    assert first["reasons"][0] == "Se potrivește direct cu doza din clip."  # unchanged for older readers
    assert first["reason_main"] == "Se potrivește direct cu doza din clip."
    assert first["reasons_more"] == first["reasons"][1:] and first["reasons_more"][0].startswith("Tempo 146")
    for c in res["candidates"]:
        assert c["reason_main"] in c["reasons"] and set(c["reasons_more"]) == set(c["reasons"]) - {c["reason_main"]}


DRAWBACKS = ("mai lent decât", "mai alert decât", "decât ritmul", "decât clipul")


def test_the_fallback_for_cafea_never_speaks_of_a_tempo_nobody_asked_for(made_up, no_model):
    for brief in ("cafea", "o cafenea de cartier", "promo de toamnă pentru o cafenea"):
        for c in m.match(brief=brief)["candidates"]:
            for r in c["reasons"]:
                assert "cerut" not in r and not any(d in r for d in DRAWBACKS), (brief, r)
            assert c["reason_main"] and c["reasons_more"]
    # a tempo the customer named may be called "cerut"
    slow = m.match(brief="ceva lent și calm")["candidates"]
    assert any("cerut („lent”)" in r for c in slow for r in c["reasons"])
    assert not any(d in r for c in slow for r in c["reasons"] for d in DRAWBACKS)


def test_a_clip_tempo_reason_is_never_a_drawback(monkeypatch, made_up, no_model):
    fake = types.ModuleType("sync.clipinfo")
    fake.describe = lambda p: {"duration": 9.6, "width": 1080, "height": 1920, "fps": 30.0,
                               "shots": [{"start": 0.0, "end": 9.6}], "motion": 0.1, "brightness": 0.5,
                               "warmth": 0.5}
    monkeypatch.setitem(sys.modules, "sync.clipinfo", fake)
    reasons = [c["reasons"][0] for c in m.match(clip_path=CLIP, brief="energic")["candidates"]]
    assert all(r.startswith("Tempo ") and not any(d in r for d in DRAWBACKS) for r in reasons), reasons
    assert any("peste un singur cadru de 9,6 s cu mișcare lentă" in r for r in reasons), reasons


def test_a_pin_reason_is_the_main_one(made_up, no_model):
    out = m.candidates_from_picks([{"song_id": "zeu", "fit": 0.9, "reason": "Salvată: rapidă."}], brief="x")
    first = out["candidates"][0]
    assert first["reason_main"] == "Salvată: rapidă." and first["reasons_more"][0].startswith("Tempo ")


# ------------------------------------------------------------------------------------------------ length cap

def test_the_cut_is_never_longer_than_the_cap(monkeypatch, made_up, no_model):
    seen = []

    def spy(analysis, target_length=15.0, prefer="chorus"):
        seen.append(target_length)
        return _standin_choose_cut(analysis, target_length)

    monkeypatch.setitem(sys.modules, "cutter.cut", types.SimpleNamespace(choose_cut=spy))
    monkeypatch.setattr(m, "MAX_TARGET_LENGTH", m.DEFAULT_MAX_CLIP_S)  # whatever a local .env says
    m.match(brief="cafea", clip_length=90.0)
    m.candidates_from_picks([{"song_id": "zeu", "fit": 0.9, "reason": "x"}], brief="x", clip_length=75.0)
    assert seen and set(seen) == {60.0}
    seen.clear()
    m.match(brief="cafea", clip_length=30.0)
    assert set(seen) == {30.0}  # the cut follows the clip's own length under the cap
    assert m.target_length(9.6, None) == 9.6 and m.target_length(None, {"duration": 61.0}) == 60.0
    assert m.target_length(None, None) == 15.0  # no clip: the default length
    monkeypatch.setattr(m, "MAX_TARGET_LENGTH", 15.0)  # as SYNC_NOW_MAX_CLIP_S=15 would set it
    assert m.target_length(42.0, None) == 15.0


def test_the_cut_cap_is_read_from_the_environment(caplog):
    assert m.DEFAULT_MAX_CLIP_S == 60.0 and m.MAX_TARGET_LENGTH == m.max_clip_from_env()
    assert m.max_clip_from_env("") == 60.0 and m.max_clip_from_env("30") == 30.0 and m.max_clip_from_env("5") == 5.0
    with caplog.at_level("WARNING", logger="songbrain.match"):
        for bad in ("abc", "4.9", "121", "inf"):
            assert m.max_clip_from_env(bad) == 60.0, bad
    assert sum("SYNC_NOW_MAX_CLIP_S" in r.getMessage() for r in caplog.records) == 4


# ------------------------------------------------------------------------- other songs: exclude and nudge

@pytest.fixture
def no_kept_clips():
    """The clip measurements and looks kept per clip file are process-wide: start each test without them."""
    m._CLIP_CACHE.clear()
    m._LOOK_CACHE.clear()
    yield
    m._CLIP_CACHE.clear()
    m._LOOK_CACHE.clear()


def test_excluded_songs_never_return_without_a_model(made_up, no_model):
    first = m.match(brief="black friday")
    shown = [c["song_id"] for c in first["candidates"]]
    assert len(shown) == 3 and first["more_available"] is True
    second = m.match(brief="black friday", exclude=shown)
    ids = [c["song_id"] for c in second["candidates"]]
    assert len(ids) == 3 and not set(ids) & set(shown) and second["more_available"] is True  # 7 songs: 1 left
    third = m.match(brief="black friday", exclude=shown + ids)
    assert len(third["candidates"]) == 1 and third["more_available"] is False
    everything = [s[0] for s in MADE_UP]
    last = m.match(brief="black friday", exclude=everything)
    assert last["candidates"] == [] and last["more_available"] is False
    assert last["category_confirm"]["basis"] in m.BASES  # the usual fields are still there


def test_excluded_songs_never_return_with_the_model(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("zeu", 0.95, "Rapidă."), ("tare", 0.8, "Caldă."))))
    res = m.match(brief="black friday", exclude=["zeu", "ras"], nudge="  ceva mai   lent,  în română  ")
    ids = [c["song_id"] for c in res["candidates"]]
    assert "zeu" not in ids and "ras" not in ids and ids[0] == "tare" and len(ids) == 3
    sent = _sent_songs(fake.calls[0])
    assert {s["song_id"] for s in sent} == {s[0] for s in MADE_UP} - {"zeu", "ras"}  # only what remains
    text = _sent_text(fake.calls[0])
    assert "asked for others; they are not on offer now, never pick or mention them: " in text
    assert "Zeu" in text and "Ras" in text  # the titles of the songs turned down
    assert "The customer's own words about what they want instead (follow them first): ceva mai lent, în română" \
        in text
    assert [s["song_id"] for s in res["explain"]["songs"]] == ["tare"]


def test_a_first_pick_sends_neither_list_nor_words(made_up, monkeypatch):
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("zeu", 0.95, "Rapidă."))))
    m.match(brief="black friday")
    assert "turned down" not in _sent_text(fake.calls[0]) and "asked for others" not in _sent_text(fake.calls[0])


def test_the_nudge_steers_the_feature_ranking_with_the_word_rules(made_up, no_model):
    tempos = {s[0]: s[1] for s in MADE_UP}
    plain = m.match(brief="black friday")["candidates"][0]
    slower = m.match(brief="black friday", nudge="mai lent și calm")["candidates"][0]
    assert tempos[slower["song_id"]] < tempos[plain["song_id"]]
    assert any("cerut („lent”)" in r for r in slower["reasons"])  # the customer named the tempo
    assert m.match(brief="black friday", nudge="x" * 500)["candidates"]  # long words are cut, never an error


def test_other_songs_reuse_the_clip_measurements_and_the_look(made_up, monkeypatch, no_kept_clips):
    calls = []
    fake_info = types.ModuleType("sync.clipinfo")

    def describe(path):
        calls.append(path)
        return {"duration": 9.6, "width": 1080, "height": 1920, "fps": 30.0, "shots": [{"start": 0.0, "end": 9.6}],
                "motion": 0.3, "brightness": 0.5, "warmth": 0.5}

    fake_info.describe = describe
    monkeypatch.setitem(sys.modules, "sync.clipinfo", fake_info)
    fake = _cli_backend(monkeypatch, FakeCli(_answer(("zeu", 0.9, "Rapidă.")), look=CAN_LOOK))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    first = m.match(clip_path=CLIP, categories=CATEGORIES)
    assert len(calls) == 1 and len(fake.look_calls) == 1
    again = m.match(clip_path=CLIP, categories=CATEGORIES, category="soft_drinks", category_confirmed=True,
                    exclude=[c["song_id"] for c in first["candidates"]])
    assert len(calls) == 1 and len(fake.look_calls) == 1  # measured once, looked at once
    assert again["explain"]["look"] == "ok" and again["explain"]["clip_summary"] == CAN_LOOK["clip_summary"]
    assert not {c["song_id"] for c in again["candidates"]} & {c["song_id"] for c in first["candidates"]}
    assert again["category_used"] == "soft_drinks" and again["category_confirm"]["needed"] is False
    m.match(clip_path=CLIP, categories=CATEGORIES)  # a first pick measures and looks again, as before
    assert len(calls) == 2 and len(fake.look_calls) == 2


def test_more_available_counts_only_songs_on_offer_for_the_category(made_up, no_model):
    _notes(made_up, "zeu", {"flags": ["violence"]})
    others = [s[0] for s in MADE_UP if s[0] not in ("zeu", "ras")]
    assert m.more_available(["ras"], "kids", others) is False  # only zeu is left, and it is never for kids
    assert m.more_available(["ras"], "coffee", others) is True


# ------------------------------------------------------------------------------------- a song the customer chose

SECTIONED = {"song_id": "x", "sections": [{"label": "verse", "start": 80.0, "end": 104.0},
                                          {"label": "chorus", "start": 104.0, "end": 130.0},
                                          {"label": "bridge", "start": 130.0, "end": 140.0}]}


def test_the_chosen_reason_names_the_section_and_the_times():
    assert m.chosen_reason(SECTIONED, {"start": 104.2, "end": 113.4}, 9.6) == (
        "Aleasă de tine. Am tăiat refrenul (1:44–1:53), cea mai potrivită parte pentru un clip de 9,6 s.")
    assert m.chosen_reason(SECTIONED, {"start": 96.0, "end": 126.0}, 30.0) == (
        "Aleasă de tine. Am tăiat strofa, apoi refrenul (1:36–2:06), cea mai potrivită parte pentru un clip de "
        "30 s.")
    phrases_only = {"song_id": "y", "sections": [], "phrases": [{"section": "intro", "start": 0.0, "end": 8.0}]}
    assert "Am tăiat introul (0:00–0:08)" in m.chosen_reason(phrases_only, {"start": 0.0, "end": 8.0}, 8.0)
    assert "Am tăiat un fragment (" in m.chosen_reason({"song_id": "z"}, {"start": 1.0, "end": 9.0}, 8.0)


def test_clean_song_ids_keeps_order_and_caps_at_three():
    assert m.clean_song_ids([" a ", "a", "b", True, None, 7, "c", "d"]) == ["a", "b", "7"]
    assert m.clean_song_ids(None) == [] and m.clean_song_ids(["  "]) == []


# ------------------------------------------------------------------- directions for other songs (nudge_suggestions)

def test_the_pick_brings_up_to_three_directions_in_the_same_answer(made_up, monkeypatch):
    answer = _answer(("zeu", 0.91, "Tempoul de 146 BPM ține pasul cu reducerile."),
                     ("vis", 0.6, "Ritmul relaxat dă o alternativă calmă."))
    answer["directions"] = ["  Mai cald, de seară! ", "Mai energic, de petrecere", "mai cald, de seara", 7, "",
                            "Ceva în română, cu versuri despre vară", "Mai puțin cunoscut"]
    fake = _cli_backend(monkeypatch, FakeCli(answer))
    res = m.match(brief="black friday macbooks", customer_kind="agency")
    assert res["nudge_suggestions"] == ["Mai cald, de seară", "Mai energic, de petrecere",
                                        "Ceva în română, cu versuri"]  # strings, trimmed, once, 32 chars, three
    assert all(len(s) <= 32 for s in res["nudge_suggestions"]) and len(fake.calls) == 1  # no second call
    assert '"directions"' in llm.PICK_JSON_RULE and '"directions"' in llm.PICK_SEEN_JSON_RULE
    assert "directions" in llm.PICK_SCHEMA["properties"] and "directions" in llm.PICK_SEEN_SCHEMA["properties"]
    assert "Mai puțin cunoscut" in llm.PICK_SYSTEM_PROMPT and "Mai puțin cunoscut" in llm.PICK_SEEN_SYSTEM_PROMPT


def test_a_pick_without_directions_still_works(made_up, monkeypatch):
    for directions in (None, "Mai cald", [None, 3], {"a": "b"}):
        answer = _answer(("zeu", 0.91, "Tempoul de 146 BPM ține pasul cu reducerile."))
        if directions is not None:
            answer["directions"] = directions
        _cli_backend(monkeypatch, FakeCli(answer))
        res = m.match(brief="black friday macbooks", customer_kind="agency")
        assert res["explain"]["status"] == "done" and res["candidates"][0]["song_id"] == "zeu"
        assert res["nudge_suggestions"] == []


def test_no_directions_without_a_model_pick(made_up, monkeypatch):
    monkeypatch.setattr(m, "_pick_backend", lambda: (None, None))
    assert m.match(brief="black friday macbooks")["nudge_suggestions"] == []  # the feature ranking
    assert m.match(brief="x", song_ids=["zeu"])["nudge_suggestions"] == []  # songs the customer chose


def test_parse_directions_is_strict():
    assert llm.parse_directions(["„Mai lent”.", "MAI LENT", "Mai lent"]) == ["Mai lent"]
    assert llm.parse_directions(["a" * 50]) == ["a" * 32] and llm.parse_directions("Mai lent") == []
    parsed = llm.parse_pick('{"picks": [{"song_id": "a", "fit": 0.8, "reason": "Bun."}]}', {"a"})
    assert parsed["directions"] == [] and parsed["picks"][0]["song_id"] == "a"
