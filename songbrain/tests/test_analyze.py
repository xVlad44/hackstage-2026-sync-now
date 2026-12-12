"""songbrain.analyze against the generated ground truth (tools/make_test_media.py).

The ground-truth analysis.json files are only read. Results are written under tmp_path.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from songbrain.analyze import LABELS, analyze, load_words, write_analysis  # noqa: E402

SONGS = ["demo-01", "demo-02", "demo-03"]
TOL = 0.07


def _song_dir(song_id: str) -> Path:
    return ROOT / "data" / "songs" / song_id


def _have(song_id: str) -> bool:
    return (_song_dir(song_id) / "master.wav").exists() and (_song_dir(song_id) / "analysis.json").exists()


@pytest.fixture(scope="module")
def results():
    out = {}
    for sid in SONGS:
        if not _have(sid):
            continue
        gt = json.loads((_song_dir(sid) / "analysis.json").read_text())
        t0 = time.perf_counter()
        a = analyze(_song_dir(sid) / "master.wav", sid, title=gt["title"], artist=gt["artist"])
        out[sid] = (a, gt, time.perf_counter() - t0)
    if not out:
        pytest.skip("no generated test songs; run tools/make_test_media.py")
    return out


def _near(t: float, ref: np.ndarray) -> bool:
    return bool(len(ref)) and float(np.min(np.abs(ref - t))) < TOL


def _overlap(a: dict, b: dict) -> float:
    return max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


@pytest.mark.parametrize("sid", SONGS)
def test_shape(results, sid):
    if sid not in results:
        pytest.skip(f"{sid} missing")
    a, _, _ = results[sid]
    keys = {"song_id", "title", "artist", "audio_path", "duration", "tempo_bpm", "beats", "downbeats", "phrases",
            "sections", "words", "features"}
    assert keys <= set(a)
    assert a["song_id"] == sid and a["audio_path"] == f"songs/{sid}/master.wav"
    assert 70 <= a["tempo_bpm"] <= 180
    assert a["beats"] == sorted(a["beats"]) and set(a["downbeats"]) <= set(a["beats"])
    for p in a["phrases"]:
        assert {"index", "start", "end", "bars", "energy", "section"} <= set(p)
        assert 0.0 <= p["energy"] <= 1.0 and p["section"] in LABELS and p["end"] > p["start"]
    for s in a["sections"]:
        assert s["label"] in LABELS and s["end"] > s["start"]
    assert 0.0 <= a["features"]["energy"] <= 1.0 and a["features"]["moods"]
    assert a["words"] == []  # no words.json beside the generated songs
    json.dumps(a)  # plain JSON types only


@pytest.mark.parametrize("sid", SONGS)
def test_tempo_and_beats(results, sid):
    if sid not in results:
        pytest.skip(f"{sid} missing")
    a, gt, _ = results[sid]
    assert abs(a["tempo_bpm"] - gt["tempo_bpm"]) / gt["tempo_bpm"] < 0.02
    pred = np.array(a["beats"])
    hit = np.mean([_near(b, pred) for b in gt["beats"]])
    assert hit >= 0.90, f"{sid}: only {hit:.1%} of beats within 70 ms"


@pytest.mark.parametrize("sid", SONGS)
def test_downbeat_phase_and_phrases(results, sid):
    if sid not in results:
        pytest.skip(f"{sid} missing")
    a, gt, _ = results[sid]
    gdb = np.array(gt["downbeats"])
    on = np.mean([_near(d, gdb) for d in a["downbeats"]])
    assert on >= 0.90, f"{sid}: only {on:.1%} of downbeats on true downbeats (bar phase wrong?)"
    assert all(_near(p["start"], gdb) for p in a["phrases"]), "a phrase starts off a true downbeat"
    gstarts = np.array([p["start"] for p in gt["phrases"]])
    found = np.mean([_near(s, np.array([p["start"] for p in a["phrases"]])) for s in gstarts[1:]])
    assert found >= 0.75, f"{sid}: only {found:.0%} of true phrase starts found"


@pytest.mark.parametrize("sid", SONGS)
def test_chorus_sections(results, sid):
    if sid not in results:
        pytest.skip(f"{sid} missing")
    a, gt, _ = results[sid]
    true_ch = [s for s in gt["sections"] if s["label"] == "chorus"]
    pred_ch = [s for s in a["sections"] if s["label"] == "chorus"]
    assert pred_ch, f"{sid}: no chorus found"
    for t in true_ch:
        covered = sum(_overlap(t, p) for p in pred_ch) / (t["end"] - t["start"])
        assert covered >= 0.8, f"{sid}: true chorus {t} only {covered:.0%} covered"
    for p in pred_ch:
        inside = sum(_overlap(p, t) for t in true_ch) / (p["end"] - p["start"])
        assert inside >= 0.8, f"{sid}: predicted chorus {p} mostly outside the true choruses"


def test_speed(results):
    for sid, (_, _, elapsed) in results.items():
        assert elapsed < 10.0, f"{sid} took {elapsed:.1f} s"


def test_report(results, capsys):
    """Prints the measured numbers per song (pytest -s shows them)."""
    lines = []
    for sid, (a, gt, el) in results.items():
        pred, gdb = np.array(a["beats"]), np.array(gt["downbeats"])
        hit = np.mean([_near(b, pred) for b in gt["beats"]])
        db = np.mean([_near(d, gdb) for d in a["downbeats"]])
        lines.append(f"{sid}: tempo {a['tempo_bpm']} (true {gt['tempo_bpm']}), beats within 70 ms {hit:.1%}, "
                     f"downbeats on true {db:.1%}, sections {[s['label'] for s in a['sections']]}, {el:.2f} s")
    with capsys.disabled():
        print("\n" + "\n".join(lines))


def test_cli_writes_analysis(tmp_path):
    sid = "demo-02"
    if not _have(sid):
        pytest.skip("no generated test songs")
    env = dict(os.environ, SYNC_NOW_DATA=str(tmp_path))
    proc = subprocess.run([sys.executable, "-m", "songbrain.analyze", str(_song_dir(sid) / "master.wav"),
                           "--song-id", "cli-test", "--title", "T", "--artist", "A"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    out = json.loads((tmp_path / "songs" / "cli-test" / "analysis.json").read_text())
    assert out["song_id"] == "cli-test" and out["title"] == "T" and out["beats"]


def test_cli_all_skips_existing(tmp_path):
    sid = "demo-03"
    if not _have(sid):
        pytest.skip("no generated test songs")
    d = tmp_path / "songs" / "new-song"
    d.mkdir(parents=True)
    os.symlink(_song_dir(sid) / "master.wav", d / "master.wav")
    (tmp_path / "songs" / "done-song").mkdir()
    (tmp_path / "songs" / "done-song" / "analysis.json").write_text('{"keep": true}')
    os.symlink(_song_dir(sid) / "master.wav", tmp_path / "songs" / "done-song" / "master.wav")
    env = dict(os.environ, SYNC_NOW_DATA=str(tmp_path))
    proc = subprocess.run([sys.executable, "-m", "songbrain.analyze", "--all"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert json.loads((d / "analysis.json").read_text())["song_id"] == "new-song"
    assert json.loads((tmp_path / "songs" / "done-song" / "analysis.json").read_text()) == {"keep": True}


def test_ground_truth_is_protected(tmp_path):
    f = tmp_path / "analysis.json"
    f.write_text(json.dumps({"ground_truth": True}))
    with pytest.raises(SystemExit):
        write_analysis({"song_id": "x"}, f)
    assert json.loads(f.read_text()) == {"ground_truth": True}


def test_words_json_beside_audio(tmp_path):
    (tmp_path / "words.json").write_text(json.dumps([{"text": "hi", "start": 1, "end": 1.5}, {"bad": 1}]))
    assert load_words(tmp_path / "master.wav") == [{"text": "hi", "start": 1.0, "end": 1.5}]
    assert load_words(tmp_path / "sub" / "master.wav") == []


def test_align_without_key_returns_empty(monkeypatch, tmp_path):
    from songbrain import lyrics

    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    monkeypatch.setattr(lyrics, "REPO_ROOT", tmp_path)  # no .env there
    assert lyrics.align(str(tmp_path / "x.wav"), "some words") == []
