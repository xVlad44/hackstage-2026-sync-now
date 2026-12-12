"""Tests for songbrain.explain and songbrain.llm_cli. No network and no real model: path B runs a fake `claude`
script (a real child process), path A a fake SDK client."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from common.paths import data_dir
from songbrain import explain as ex, llm, llm_cli, match as m

DATA = data_dir()
CLIP = "clips/test_multishot_landscape.mp4"
SECRET_VARS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")

ANSWER = {
    "clip_summary": "Un model de test colorat, filmat din cinci cadre, cu lumină uniformă.",
    "songs": [
        {"song_id": "demo-01", "fit": 0.86, "reason": "Cele cinci cadre lente cer tempoul 100 al refrenului cald."},
        {"song_id": "demo-02", "fit": 0.4, "reason": "Strofa energică e mai alertă decât mişcarea lentă din clip."},
    ],
}

CANDIDATES = [
    {"song_id": "demo-01", "score": 0.81,
     "reasons": ["Tempo 100, potrivit pentru cadre cu ritm mediu.", "Atmosferă caldă, energie medie.", m.NO_MODEL],
     "cut": {"song_id": "demo-01", "start": 29.32, "end": 38.92, "length": 9.6, "beats": [0.0], "downbeats": [0.0]}},
    {"song_id": "demo-02", "score": 0.62,
     "reasons": ["Tempo 124, mai alert decât clipul.", "Atmosferă energică, energie ridicată.", m.NO_MODEL],
     "cut": {"song_id": "demo-02", "start": 10.0, "end": 19.5, "length": 9.5, "beats": [0.0], "downbeats": [0.0]}},
]

FAKE_CLAUDE = r'''#!{python}
import json, os, sys, time
record = {{"pid": os.getpid(), "cwd": os.getcwd(), "cwd_files": sorted(os.listdir(".")), "argv": sys.argv[1:],
          "env": {{k: os.environ.get(k) for k in {secret!r}}}, "stdin": sys.stdin.read()}}
with open(os.environ["FAKE_CLAUDE_RECORD"], "w") as fh:
    json.dump(record, fh)
mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")
log = os.environ.get("FAKE_CLAUDE_LOG")
if log:
    with open(log, "a") as fh:
        fh.write(f"start {{time.monotonic()}}\n")
if mode == "sleep":
    time.sleep(30)
if mode == "slow":
    time.sleep(0.4)
if log:
    with open(log, "a") as fh:
        fh.write(f"end {{time.monotonic()}}\n")
print(json.dumps({{"type": "system", "subtype": "init", "model": "claude-sonnet-fake"}}))
if mode == "error":
    print(json.dumps({{"type": "result", "subtype": "error_during_execution", "is_error": True}}))
    sys.exit(1)
text = "nu am JSON aici" if mode == "bad" else "Iată:\n```json\n" + os.environ["FAKE_CLAUDE_ANSWER"] + "\n```"
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": text,
                  "duration_api_ms": 1200, "usage": {{"input_tokens": 800}}}}))
'''


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Never read .env here (it may say SYNC_NOW_LLM=cli) and start every test from a known environment."""
    monkeypatch.setattr(llm, "load_env", lambda: None)
    for name in ("SYNC_NOW_LLM", "SYNC_NOW_CLI_TIMEOUT", "SYNC_NOW_CLI_MODEL", "SYNC_NOW_CLI_EFFORT", "SYNC_NOW_PICK",
                 "SYNC_NOW_LOOK_TIMEOUT", "SYNC_NOW_LOOK_MODEL",
                 "SYNC_NOW_PICK_TIMEOUT", *SECRET_VARS):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_cli(tmp_path, monkeypatch):
    """A fake `claude` first on PATH. Returns a reader for what the child saw."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "claude"
    exe.write_text(FAKE_CLAUDE.format(python=sys.executable, secret=SECRET_VARS))
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    record = tmp_path / "record.json"
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_CLAUDE_RECORD", str(record))
    monkeypatch.setenv("FAKE_CLAUDE_ANSWER", json.dumps(ANSWER, ensure_ascii=False))
    monkeypatch.setenv("SYNC_NOW_LLM", "cli")
    # Set the company-key variables in the parent: the child must never see them.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "parent-only")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://parent-only.invalid")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "parent-only")
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    return lambda: json.loads(record.read_text())


def _blocks(seen: dict) -> list[dict]:
    line = seen["stdin"].strip()
    assert "\n" not in line  # one line
    msg = json.loads(line)
    assert msg["type"] == "user" and msg["message"]["role"] == "user"
    return msg["message"]["content"]


# ------------------------------------------------------------------------------------------------------------ path B

def test_cli_success(fake_cli):
    res = ex.explain(brief="promo de cafea", clip_path=CLIP, customer_kind="agency", candidates=CANDIDATES)
    assert res["source"] == "model" and res["backend"] == "cli" and res["model"] == "claude-sonnet-fake"
    assert res["saw_frames"] is True and res["note"] is None
    assert res["clip_summary"] == ANSWER["clip_summary"]
    assert [s["song_id"] for s in res["songs"]] == ["demo-01", "demo-02"]
    assert res["songs"][0] == {"song_id": "demo-01", "fit": 0.86, "reason": ANSWER["songs"][0]["reason"]}
    assert "mișcarea" in res["songs"][1]["reason"]  # cedilla ş normalised to comma-below ș
    assert res["elapsed_s"] >= 0

    seen = fake_cli()
    assert seen["argv"] == ["-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                            "--model", "sonnet", "--effort", "low", "--tools", "", "--strict-mcp-config",
                            "--setting-sources", "",
                            "--disable-slash-commands", "--no-session-persistence", "--system-prompt",
                            llm.EXPLAIN_SYSTEM_PROMPT + llm.EXPLAIN_JSON_RULE]
    blocks = _blocks(seen)
    images = [b for b in blocks if b["type"] == "image"]
    assert 1 <= len(images) <= 4 and all(b["source"]["media_type"] == "image/jpeg" for b in images)
    text = blocks[-1]["text"]
    assert "promo de cafea" in text and "Customer kind: Agenție (agency)." in text and "Clip (measured locally)" in text
    songs = json.loads(text.split("Songs:\n", 1)[1])
    assert songs[0] == {"song_id": "demo-01", "title": songs[0]["title"], "tempo_bpm": songs[0]["tempo_bpm"],
                        "moods": songs[0]["moods"], "cut_section": "chorus", "cut_start_s": 29.32, "cut_end_s": 38.92,
                        "cut_time": "0:29–0:39", "cut_length": "9,6 s"}  # as a person reads them
    assert "artist" not in text  # nothing beyond title, tempo, moods, section and cut times


def test_cli_child_env_and_cwd(fake_cli):
    ex.explain(brief="cafea", clip_path=CLIP, candidates=CANDIDATES)
    seen = fake_cli()
    assert seen["env"] == {name: None for name in SECRET_VARS}  # stripped although the parent has them
    assert os.environ["ANTHROPIC_API_KEY"] == "parent-only"  # the parent is untouched
    cwd = Path(seen["cwd"]).resolve()
    assert cwd.name.startswith("sn_cli_")
    assert cwd.parent == Path(tempfile.gettempdir()).resolve()
    assert seen["cwd_files"] == ["input.jsonl"]  # fresh and empty but for the input
    assert not cwd.exists()  # deleted afterwards


def test_cli_model_alias_from_env(fake_cli, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_CLI_MODEL", "opus")
    ex.explain(brief="cafea", candidates=CANDIDATES)
    argv = fake_cli()["argv"]
    assert argv[argv.index("--model") + 1] == "opus"


def test_cli_effort_from_env(fake_cli, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_CLI_EFFORT", "medium")
    ex.explain(brief="cafea", candidates=CANDIDATES)
    argv = fake_cli()["argv"]
    assert argv[argv.index("--effort") + 1] == "medium"


def test_cli_timeout_kills_the_child(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "sleep")
    monkeypatch.setenv("SYNC_NOW_CLI_TIMEOUT", "2")  # 1 s can pass before a loaded machine starts the child
    t0 = time.monotonic()
    res = ex.explain(brief="cafea", candidates=CANDIDATES)
    assert time.monotonic() - t0 < 5.0
    assert res["source"] == "features" and res["note"] == ex.TIMEOUT_NOTE
    assert [s["song_id"] for s in res["songs"]] == ["demo-01", "demo-02"]
    assert res["songs"][0]["reason"] == CANDIDATES[0]["reasons"][1]  # the feature reason stays
    seen = fake_cli()
    with pytest.raises(ProcessLookupError):
        os.kill(seen["pid"], 0)
    assert not Path(seen["cwd"]).exists()


def test_cli_bad_json_falls_back(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "bad")
    res = ex.explain(brief="cafea", clip_path=CLIP, candidates=CANDIDATES)
    assert res["source"] == "features" and res["note"] == ex.BAD_ANSWER_NOTE
    assert res["saw_frames"] is False and res["clip_summary"] is None


def test_cli_error_result_falls_back(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "error")
    res = ex.explain(brief="cafea", candidates=CANDIDATES)
    assert res["source"] == "features" and res["note"] == ex.ERROR_NOTE


def test_face_found_sends_no_frames(fake_cli, monkeypatch):
    monkeypatch.setattr(m, "frames_have_face", lambda frames: True)
    res = ex.explain(brief="cafea", clip_path=CLIP, candidates=CANDIDATES)
    assert [b for b in _blocks(fake_cli()) if b["type"] == "image"] == []
    assert res["source"] == "model" and res["saw_frames"] is False
    assert res["clip_summary"] is None  # only when frames were sent
    assert res["note"] == ex.FACE_NOTE


def test_face_check_that_cannot_run_fails_closed(fake_cli, monkeypatch):
    monkeypatch.setattr(m, "frames_have_face", lambda frames: None)
    res = ex.explain(clip_path=CLIP, candidates=CANDIDATES)
    assert [b for b in _blocks(fake_cli()) if b["type"] == "image"] == []
    assert res["note"] == ex.FACE_UNCHECKED_NOTE and res["saw_frames"] is False


def test_at_most_two_children(fake_cli, monkeypatch, tmp_path):
    log = tmp_path / "children.log"
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "slow")
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(log))
    results = []
    threads = [threading.Thread(target=lambda: results.append(ex.explain(brief="cafea", candidates=CANDIDATES)))
               for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert [r["source"] for r in results] == ["model"] * 3
    events = sorted((float(t), kind) for kind, t in (line.split() for line in log.read_text().splitlines()))
    running = peak = 0
    for _, kind in events:
        running += 1 if kind == "start" else -1
        peak = max(peak, running)
    assert peak <= 2


def test_parse_stream_and_json_tolerance():
    out = "\n".join([
        json.dumps({"type": "system", "subtype": "init", "model": "claude-x"}),
        "not json",
        json.dumps({"type": "result", "is_error": False, "result": "ok", "duration_api_ms": 5, "usage": {}}),
    ])
    assert llm_cli.parse_stream(out)["text"] == "ok" and llm_cli.parse_stream(out)["model"] == "claude-x"
    with pytest.raises(llm_cli.CliError):
        llm_cli.parse_stream(json.dumps({"type": "result", "is_error": True, "subtype": "error_max_turns"}))
    with pytest.raises(llm_cli.CliError):
        llm_cli.parse_stream("")
    assert llm.json_object_in('Sigur. {"a": {"b": 1}} Gata.') == {"a": {"b": 1}}
    assert llm.json_object_in('```json\n{"songs": []}\n```') == {"songs": []}
    with pytest.raises(llm.ModelError):
        llm.json_object_in("[1, 2]")


# ------------------------------------------------------------------------------------------------------- backends

@pytest.mark.parametrize("mode, key, on_path, expected", [
    (None, False, True, None),
    (None, True, True, "api"),
    ("api", True, True, "api"),
    ("api", False, True, None),
    ("cli", False, True, "cli"),
    ("cli", True, True, "cli"),
    ("cli", True, False, None),
    ("off", True, True, None),
    ("OFF", False, True, None),
    ("something", True, True, "api"),
])
def test_backend_selection(monkeypatch, tmp_path, mode, key, on_path, expected):
    if mode is not None:
        monkeypatch.setenv("SYNC_NOW_LLM", mode)
    if key:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(llm_cli, "available", lambda: on_path)
    chosen, note = ex.select_backend()
    assert chosen == expected
    assert (note is None) == (expected is not None)


def test_cli_not_on_path_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("SYNC_NOW_LLM", "cli")
    assert llm_cli.available() is False
    res = ex.explain(brief="cafea", candidates=CANDIDATES)
    assert res["source"] == "features" and res["backend"] is None and res["note"] == ex.CLI_MISSING_NOTE


def test_off_needs_no_child(monkeypatch):
    monkeypatch.setenv("SYNC_NOW_LLM", "off")
    monkeypatch.setattr(llm_cli, "ask", lambda *a, **k: pytest.fail("no child when off"))
    res = ex.explain(brief="cafea", candidates=CANDIDATES)
    assert res["source"] == "features" and res["note"] == ex.OFF_NOTE
    assert res["songs"][1] == {"song_id": "demo-02", "fit": 0.62, "reason": CANDIDATES[1]["reasons"][1]}


def test_without_candidates_it_matches_first(monkeypatch):
    monkeypatch.setenv("SYNC_NOW_LLM", "off")
    res = ex.explain(brief="cafea caldă")
    assert [s["song_id"] for s in res["songs"]] == [c["song_id"] for c in m.match(brief="cafea caldă")["candidates"]]


# ------------------------------------------------------------------------------------------------------------ path A

class FakeClient:
    def __init__(self, answer):
        self.calls: list[dict] = []
        self._answer = answer
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **params):
        self.calls.append(params)
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps(self._answer))])


def test_api_path_uses_the_sdk_request(monkeypatch):
    client = FakeClient(ANSWER)
    monkeypatch.setenv("SYNC_NOW_LLM", "api")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(llm, "make_client", lambda timeout: client)
    monkeypatch.setattr(llm_cli, "ask", lambda *a, **k: pytest.fail("path B must not run"))
    monkeypatch.setattr(m, "frames_have_face", lambda frames: False)
    res = ex.explain(brief="cafea", clip_path=CLIP, candidates=CANDIDATES)
    assert res["source"] == "model" and res["backend"] == "api" and res["model"] == llm.model_id()
    assert res["clip_summary"] == ANSWER["clip_summary"] and res["saw_frames"] is True
    params = client.calls[0]
    assert params["system"] == llm.EXPLAIN_SYSTEM_PROMPT
    assert params["output_config"]["format"]["schema"] == llm.EXPLAIN_SCHEMA
    assert any(b["type"] == "image" for b in params["messages"][0]["content"])


# ------------------------------------------------------------------------------------------------- the model picks

OFFERED = [
    ({"song_id": "zeu", "tier": "hit", "rules": {"refused_categories": ["betting"], "artist_share": 0.2}},
     {"song_id": "zeu", "title": "Zeu", "artist": "Artist Z", "tempo_bpm": 146.0,
      "features": {"energy": 0.77, "moods": ["energetic"], "mode": "minor", "brightness": 0.7}}),
    ({"song_id": "vis", "tier": "catalogue", "rules": {"refused_categories": ["tobacco"]}},
     {"song_id": "vis", "title": "Vis", "artist": "Artist V", "tempo_bpm": 98.0,
      "features": {"energy": 0.69, "moods": ["easy", "warm"], "mode": "major", "brightness": 0.5}}),
]
PICK_ANSWER = {"clip_summary": "", "picks": [
    {"song_id": "zeu", "fit": 0.9, "reason": "Tempoul de 146 BPM se potriveşte cu graba de Black Friday."},
    {"song_id": "vis", "fit": 0.5, "reason": "Se potrivește doar parțial: ritmul e relaxat."}]}


def test_pick_through_the_cli_child(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_ANSWER", json.dumps(PICK_ANSWER, ensure_ascii=False))
    out = ex.pick("cli", OFFERED, brief="black friday macbooks", customer_kind="agency", category="Tehnologie")
    assert out["ok"] is True and out["failure"] is None and out["model"] == "claude-sonnet-fake"
    assert [p["song_id"] for p in out["picks"]] == ["zeu", "vis"]
    assert "potrivește" in out["picks"][0]["reason"]  # cedilla normalised
    assert out["category"] is None  # PICK_ANSWER carries no category object
    seen = fake_cli()
    assert seen["env"] == {name: None for name in SECRET_VARS}
    assert seen["argv"][-1] == llm.PICK_SYSTEM_PROMPT + llm.PICK_JSON_RULE
    assert "--tools" in seen["argv"] and "--no-session-persistence" in seen["argv"]
    text = _blocks(seen)[-1]["text"]
    assert "Brand category: Tehnologie." in text
    assert "refused" not in text and "betting" not in text and "tobacco" not in text


def test_pick_cap_kills_a_slow_child(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "sleep")
    t0 = time.monotonic()
    out = ex.pick("cli", OFFERED, brief="x", timeout=2.0)  # 1 s can pass before a loaded machine starts the child
    assert time.monotonic() - t0 < 3.5
    assert out["ok"] is False and out["failure"] == "timeout" and out["note"] == ex.TIMEOUT_NOTE
    time.sleep(0.5)  # the child got the same deadline and is killed by llm_cli
    with pytest.raises(ProcessLookupError):
        os.kill(fake_cli()["pid"], 0)


def test_pick_timeout_from_env(monkeypatch):
    assert ex.pick_timeout_s() == ex.PICK_DEFAULT_TIMEOUT_S == 8.0
    monkeypatch.setenv("SYNC_NOW_PICK_TIMEOUT", "3.5")
    assert ex.pick_timeout_s() == 3.5
    monkeypatch.setenv("SYNC_NOW_PICK_TIMEOUT", "nope")
    assert ex.pick_timeout_s() == 8.0


@pytest.mark.parametrize("pick_env, expected", [(None, "cli"), ("model", "cli"), ("features", None),
                                                ("FEATURES", None)])
def test_pick_backend_switch(monkeypatch, pick_env, expected):
    monkeypatch.setenv("SYNC_NOW_LLM", "cli")
    monkeypatch.setattr(llm_cli, "available", lambda: True)
    if pick_env is not None:
        monkeypatch.setenv("SYNC_NOW_PICK", pick_env)
    assert ex.pick_backend() == expected


def test_explain_without_candidates_never_picks(monkeypatch):
    monkeypatch.setenv("SYNC_NOW_LLM", "cli")
    monkeypatch.setattr(llm_cli, "available", lambda: True)
    calls = []
    monkeypatch.setattr(ex, "pick", lambda *a, **k: calls.append(1) or pytest.fail("explain must not pick"))
    monkeypatch.setattr(llm_cli, "ask", lambda *a, **k: {"text": json.dumps(ANSWER), "model": "m"})
    ex.explain(brief="cafea caldă")
    assert calls == []


# ------------------------------------------------------------------------------------------------- the look

LOOK_ANSWER = {"clip_summary": "O doză roșie pe un scaun albastru, în lumină slabă.",
               "category": {"id": "soft_drinks", "confidence": 0.93, "why": "o doză de suc"},
               "product": "doză de suc", "ad_needs": "avânt şi prospețime"}
LOOK_CATEGORIES = [{"id": "coffee", "label": "Cafea"}, {"id": "soft_drinks", "label": "Băuturi răcoritoare"}]


def test_look_through_the_cli_child(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_ANSWER", json.dumps(LOOK_ANSWER, ensure_ascii=False))
    monkeypatch.setenv("SYNC_NOW_LOOK_MODEL", "haiku")
    out = ex.look("cli", CLIP, None, LOOK_CATEGORIES)
    assert out["status"] == "ok" and out["saw_frames"] is True and out["model"] == "claude-sonnet-fake"
    assert out["category"] == {"id": "soft_drinks", "confidence": 0.93, "why": "o doză de suc"}
    assert out["product"] == "doză de suc" and out["ad_needs"] == "avânt și prospețime"  # cedilla normalised
    seen = fake_cli()
    assert seen["env"] == {name: None for name in SECRET_VARS}
    assert seen["argv"][seen["argv"].index("--model") + 1] == "haiku"
    assert seen["argv"][-1] == llm.LOOK_SYSTEM_PROMPT + llm.LOOK_JSON_RULE
    blocks = _blocks(seen)
    assert len([b for b in blocks if b["type"] == "image"]) == ex.LOOK_FRAMES == 2
    assert "soft_drinks: Băuturi răcoritoare" in blocks[-1]["text"] and "Songs" not in blocks[-1]["text"]


def test_look_model_defaults_to_the_cli_model(monkeypatch):
    monkeypatch.setenv("SYNC_NOW_CLI_MODEL", "sonnet")
    assert ex.look_model() == "sonnet"
    monkeypatch.setenv("SYNC_NOW_LOOK_MODEL", "haiku")
    assert ex.look_model() == "haiku"
    assert ex.look_timeout_s() == 6.0
    monkeypatch.setenv("SYNC_NOW_LOOK_TIMEOUT", "4")
    assert ex.look_timeout_s() == 4.0


def test_look_timeout_kills_a_slow_child(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "sleep")
    t0 = time.monotonic()
    out = ex.look("cli", CLIP, None, LOOK_CATEGORIES, timeout=2.0)
    assert time.monotonic() - t0 < 3.5
    assert out["status"] == "timeout" and out["saw_frames"] is False and out["category"] is None


def test_look_error_and_bad_answer(fake_cli, monkeypatch):
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "error")
    assert ex.look("cli", CLIP, None, LOOK_CATEGORIES)["status"] == "error"
    monkeypatch.setenv("FAKE_CLAUDE_MODE", "ok")
    monkeypatch.setenv("FAKE_CLAUDE_ANSWER", json.dumps({"clip_summary": "", "product": ""}))
    assert ex.look("cli", CLIP, None, LOOK_CATEGORIES)["status"] == "error"  # says nothing at all


def test_look_skips_frames_with_a_face(monkeypatch):
    monkeypatch.setattr(m, "frames_have_face", lambda frames: True)
    monkeypatch.setattr(llm_cli, "ask", lambda *a, **k: pytest.fail("no call when a face shows"))
    out = ex.look("cli", CLIP, None, LOOK_CATEGORIES)
    assert out["status"] == "skipped_face" and out["note"] == ex.FACE_NOTE
    assert ex.look("cli", None)["status"] == "none"


def test_parse_look_is_strict_about_the_category():
    out = llm.parse_look(json.dumps({**LOOK_ANSWER, "category": {"id": "weapons", "confidence": 0.9, "why": "x"}}),
                         {"coffee", "soft_drinks"})
    assert out["category"]["id"] is None and out["product"] == "doză de suc"


def test_the_prompts_ask_for_the_screens_words():
    """Item 10 of the judges' review: the texts a person reads never say "brief", "industrie" or "domeniu"; song
    times are written 1:44–1:53 and lengths 9,6 s; a clip with the song cut in is a "montaj"."""
    for prompt in (llm.PICK_SYSTEM_PROMPT, llm.PICK_SEEN_SYSTEM_PROMPT, llm.EXPLAIN_SYSTEM_PROMPT):
        assert llm.WORDS_RULE in prompt
        assert "\"cuvintele tale\", never \"brief\"" in prompt and "never \"industrie\" or" in prompt
    assert "cut_time (like 1:44–1:53)" in llm.EXPLAIN_SYSTEM_PROMPT and "9,6 s" in llm.EXPLAIN_SYSTEM_PROMPT
    assert "\"montaj\"" in llm.EXPLAIN_SYSTEM_PROMPT
    # The look and the pick still name the product as the model reads it (item 6 was dropped: brands may show).
    assert "product: 2 to 6 words naming the product" in llm.LOOK_SYSTEM_PROMPT
