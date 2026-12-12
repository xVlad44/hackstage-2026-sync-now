"""Tests for cutter.cut against the ground-truth demo songs (tools/make_test_media.py) and small synthetic songs."""
from __future__ import annotations

import json
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from common.paths import REPO_ROOT, to_abs
from cutter.cut import alternatives, choose_cut, render_cut

SONGS_DIR = REPO_ROOT / "data" / "songs"
SONGS = ["demo-01", "demo-02", "demo-03"]
TARGETS = [15.0, 10.0, 6.5, 4.0]
DIACRITICS = set("ăâîșțĂÂÎȘȚ")


def load(song_id: str) -> dict:
    return json.loads((SONGS_DIR / song_id / "analysis.json").read_text(encoding="utf-8"))


def bar_lines(a: dict) -> list:
    lines = list(a["downbeats"])
    if a["phrases"] and a["phrases"][-1]["end"] > lines[-1] + 1e-6:
        lines.append(a["phrases"][-1]["end"])
    return lines


def bar_len(a: dict) -> float:
    return float(np.median(np.diff(a["downbeats"])))


def inside_word(t: float, words: list, tol: float = 0.01) -> list:
    return [w for w in words if w["start"] + tol < t < w["end"] - tol]


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Renders go to a private data dir; the demo songs are linked in read-only."""
    (tmp_path / "songs").symlink_to(SONGS_DIR, target_is_directory=True)
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path))
    return tmp_path


# ------------------------------------------------------------------------------- choose_cut


@pytest.mark.parametrize("song", SONGS)
@pytest.mark.parametrize("target", TARGETS)
def test_window_is_sane(song, target):
    a = load(song)
    c = choose_cut(a, target)
    lines, bar = bar_lines(a), bar_len(a)
    # starts exactly on a ground-truth downbeat, ends on a bar line
    assert c["start"] in a["downbeats"]
    assert any(abs(c["end"] - x) < 1e-6 for x in lines)
    # not above target, whole bars, the most bars that fit, two bars when two fit
    assert c["length"] <= target + 1e-6
    k = round(c["length"] / bar)
    assert abs(c["length"] - k * bar) < 0.01
    assert (k + 1) * bar > target + 1e-6
    assert k >= (2 if 2 * bar <= target else 1)
    # beats and downbeats relative to the cut, inside it, starting at zero
    assert c["beats"][0] == 0.0 and c["downbeats"][0] == 0.0
    assert all(0.0 <= b < c["length"] for b in c["beats"])
    assert len(c["downbeats"]) == k
    for d in c["downbeats"]:
        assert any(abs(d - b) < 1e-3 for b in c["beats"])
    # fades and reason
    assert abs(c["fade_in"] - 0.02) < 1e-9
    assert 0.25 <= c["fade_out"] <= 0.5
    assert isinstance(c["reason"], str) and DIACRITICS & set(c["reason"])
    assert "audio_path" not in c
    assert set(c) == {"song_id", "start", "end", "length", "fade_in", "fade_out", "beats", "downbeats", "reason"}


@pytest.mark.parametrize("song", SONGS)
@pytest.mark.parametrize("target", TARGETS)
def test_no_edge_inside_a_word(song, target):
    a = load(song)
    c = choose_cut(a, target)
    assert not inside_word(c["start"], a["words"])
    assert not inside_word(c["end"], a["words"])


@pytest.mark.parametrize("song", SONGS)
@pytest.mark.parametrize("target", TARGETS)
def test_chorus_when_it_fits(song, target):
    a = load(song)
    c = choose_cut(a, target)
    choruses = [s for s in a["sections"] if s["label"] == "chorus"]
    assert any(s["start"] - 1e-6 <= c["start"] and c["end"] <= s["end"] + 1e-6 for s in choruses)
    assert "refren" in c["reason"]
    # and the song's first and last phrases stay out
    assert c["start"] >= a["phrases"][0]["end"] - 1e-6
    assert c["end"] <= a["phrases"][-1]["start"] + 1e-6


def test_long_target_takes_whole_phrases():
    a = load("demo-01")  # bar 2.4 s, phrases of 4 bars = 9.6 s
    c = choose_cut(a, 30.0)
    assert abs(c["length"] - 28.8) < 1e-6
    assert c["start"] in [p["start"] for p in a["phrases"]]
    assert any(abs(c["end"] - p["end"]) < 1e-6 for p in a["phrases"])
    assert "fraze întregi" in c["reason"]


def test_prefer_other_section():
    a = load("demo-01")
    c = choose_cut(a, 10.0, prefer="verse")
    verses = [s for s in a["sections"] if s["label"] == "verse"]
    assert any(s["start"] - 1e-6 <= c["start"] and c["end"] <= s["end"] + 1e-6 for s in verses)
    assert "strofă" in c["reason"]


def test_without_words_or_sections():
    a = load("demo-02")
    a["words"], a["sections"] = [], []
    c = choose_cut(a, 15.0)
    assert c["start"] in a["downbeats"] and c["length"] <= 15.0


def test_downbeats_only_from_beats():
    a = load("demo-03")
    a["downbeats"], a["phrases"], a["sections"], a["words"] = [], [], [], []
    c = choose_cut(a, 10.0)
    assert c["start"] in a["beats"][::4] and c["length"] <= 10.0


# synthetic song: 120 bpm, bar 2 s, intro [0, 8), chorus [8, 16), outro [16, 24)
def synthetic(words):
    return {
        "song_id": "synth", "audio_path": "songs/synth/master.wav", "duration": 24.5, "tempo_bpm": 120.0,
        "beats": [i * 0.5 for i in range(48)], "downbeats": [i * 2.0 for i in range(12)],
        "phrases": [
            {"index": 0, "start": 0.0, "end": 8.0, "bars": 4, "energy": 0.3, "section": "intro"},
            {"index": 1, "start": 8.0, "end": 16.0, "bars": 4, "energy": 0.9, "section": "chorus"},
            {"index": 2, "start": 16.0, "end": 24.0, "bars": 4, "energy": 0.3, "section": "outro"},
        ],
        "sections": [{"label": "intro", "start": 0.0, "end": 8.0}, {"label": "chorus", "start": 8.0, "end": 16.0},
                     {"label": "outro", "start": 16.0, "end": 24.0}],
        "words": words, "features": {"energy": 0.5, "moods": []},
    }


def test_word_over_the_end_finishes_in_a_longer_fade():
    c = choose_cut(synthetic([{"text": "luuung", "start": 15.6, "end": 16.3}]), 8.0)
    assert (c["start"], c["end"]) == (8.0, 16.0)
    assert c["fade_out"] == 0.5
    assert "se stinge" in c["reason"]


def test_word_too_long_for_the_fade_moves_the_edge():
    words = [{"text": "luuuuung", "start": 15.6, "end": 16.9}]
    c = choose_cut(synthetic(words), 8.0)
    assert c["end"] != 16.0
    assert not inside_word(c["start"], words) and not inside_word(c["end"], words)


def test_never_starts_inside_a_word():
    words = [{"text": "ridicat", "start": 7.7, "end": 8.4}]
    c = choose_cut(synthetic(words), 8.0)
    assert c["start"] != 8.0 and not inside_word(c["start"], words)


def test_target_shorter_than_one_bar_gives_one_bar_and_says_so():
    c = choose_cut(synthetic([]), 1.5)
    assert c["length"] == 2.0 and "mai lungă decât clipul" in c["reason"]


# ----------------------------------------------------------------------------- alternatives


@pytest.mark.parametrize("song", SONGS)
def test_alternatives_are_distinct(song):
    a = load(song)
    alts = alternatives(a, 15.0, n=3)
    assert len(alts) == 3
    assert alts[0] == choose_cut(a, 15.0)
    for i, x in enumerate(alts):
        assert x["start"] in a["downbeats"] and x["length"] <= 15.0
        assert not inside_word(x["start"], a["words"]) and not inside_word(x["end"], a["words"])
        for y in alts[i + 1:]:
            assert x["end"] <= y["start"] + 1e-6 or y["end"] <= x["start"] + 1e-6


# ---------------------------------------------------------------------------------- render


@pytest.mark.parametrize("song", SONGS)
def test_render(song, isolated_data):
    c = choose_cut(load(song), 15.0)
    t0 = time.perf_counter()
    r = render_cut(c)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.5
    assert r["audio_path"] == f"cuts/{song}_{c['start']:.2f}_{c['end']:.2f}.wav"
    path = to_abs(r["audio_path"])
    assert path.is_file() and path.parent == isolated_data / "cuts"
    info = sf.info(str(path))
    assert info.samplerate == 44100 and info.channels == 2
    assert abs(info.duration - c["length"]) < 0.010
    x, _ = sf.read(str(path))
    assert np.abs(x[0]).max() < 1e-3 and np.abs(x[-1]).max() < 1e-3
    assert np.abs(x[len(x) // 2 - 2205:len(x) // 2 + 2205]).max() > 0.01  # music in the middle
    # idempotent: second call reuses the file
    mtime = path.stat().st_mtime_ns
    assert render_cut(c) == r and path.stat().st_mtime_ns == mtime


@pytest.mark.parametrize("ext", ["flac", "mp3", "m4a"])
def test_render_other_formats(ext, isolated_data):
    song_dir = isolated_data / "fmt" / ext
    song_dir.mkdir(parents=True)
    src = SONGS_DIR / "demo-01" / "master.wav"
    master = song_dir / f"master.{ext}"
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-t", "20", str(master)],
                   check=True)
    # a private songs/ entry for this format (songs/ itself is the read-only link to the demo songs)
    sid = f"fmt-{ext}"
    analysis = load("demo-01")
    analysis.update(song_id=sid, audio_path=f"fmt/{ext}/master.{ext}")
    (isolated_data / "songs").unlink()
    (isolated_data / "songs" / sid).mkdir(parents=True)
    (isolated_data / "songs" / sid / "analysis.json").write_text(json.dumps(analysis), encoding="utf-8")
    cut = {"song_id": sid, "start": 2.92, "end": 12.52, "length": 9.6, "fade_in": 0.02, "fade_out": 0.36,
           "beats": [], "downbeats": [], "reason": "test"}
    r = render_cut(cut)
    x, sr = sf.read(str(to_abs(r["audio_path"])))
    assert sr == 44100 and x.shape[1] == 2
    assert abs(len(x) / sr - 9.6) < 0.010
    assert np.abs(x[0]).max() < 1e-3 and np.abs(x[-1]).max() < 1e-3
    assert np.abs(x).max() > 0.05


# --------------------------------------------------------------------------------------- CLI


def test_cli_prints_the_cutspec():
    res = subprocess.run([sys.executable, "-m", "cutter.cut", "--song", "demo-01", "--length", "15"],
                         cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    out = json.loads(res.stdout)
    assert out == choose_cut(load("demo-01"), 15.0)
    assert not math.isnan(out["length"])
