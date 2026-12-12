"""Tempo octave: a hint picks x0.5 / x1 / x2 of the detected tempo; without one, 70-180 bpm holds. Synthetic audio."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from songbrain import features as F  # noqa: E402
from songbrain.analyze import analyze  # noqa: E402

SR = F.SR


def _burst(n, lo, hi, decay, seed):
    rng = np.random.default_rng(seed)
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[(f < lo) | (f > hi)] = 0
    x = np.fft.irfft(spec, n)
    return x / (np.abs(x).max() + 1e-9) * np.exp(-np.arange(n) / (decay * SR))


def _kick(n):
    t = np.arange(n) / SR
    return np.sin(2 * np.pi * (55 + 60 * np.exp(-t / 0.03)) * t) * np.exp(-t / 0.12)


def _place(y, times, sound, gain=1.0):
    for t in times:
        i = int(round(t * SR))
        if 0 <= i < len(y):
            m = min(len(sound), len(y) - i)
            y[i:i + m] += gain * sound[:m]


def drum_song(bpm, bars, snare_beats=(1, 3), seed=3):
    """4/4: a loud kick on beat 1, a softer one on 3, snare on `snare_beats`, hats on eighths, and a bass note
    that changes every bar (so bar lines are audible). Returns (audio, quarter times, bar start times)."""
    q = 60.0 / bpm
    quarters = 0.5 + q * np.arange(4 * bars)
    y = np.zeros(int((quarters[-1] + 2) * SR), dtype=np.float64)
    _place(y, quarters[0::4], _kick(int(0.25 * SR)), 1.0)
    _place(y, quarters[2::4], _kick(int(0.25 * SR)), 0.5)
    for b in snare_beats:
        _place(y, quarters[b::4], _burst(int(0.15 * SR), 1200, 5000, 0.05, seed), 0.7)
    _place(y, 0.5 + (q / 2) * np.arange(8 * bars), _burst(int(0.03 * SR), 7000, 10000, 0.01, seed + 1), 0.15)
    notes = [55.0, 73.4, 61.7, 82.4]  # A1 D2 B1 E2
    n_bar = int(4 * q * SR)
    t = np.arange(n_bar) / SR
    for i, s in enumerate(quarters[0::4]):
        a = int(round(s * SR))
        m = min(n_bar, len(y) - a)
        y[a:a + m] += 0.3 * np.sin(2 * np.pi * notes[i % 4] * t[:m]) * np.exp(-t[:m] / (2 * q))
    y += 1e-3 * np.random.default_rng(seed + 2).standard_normal(len(y))
    return (y / np.abs(y).max() * 0.8).astype(np.float32), quarters, quarters[0::4]


@pytest.fixture(scope="module")
def song100(tmp_path_factory):
    y, quarters, bars = drum_song(100.0, 24)
    path = tmp_path_factory.mktemp("hint") / "master.wav"
    sf.write(str(path), y, SR)
    base = analyze(path, "hint-test")
    return path, base


def _check(a):
    return a["features"]["tempo_check"]


def test_without_hint_the_detected_tempo_stands(song100):
    _, a = song100
    c = _check(a)
    assert c["action"] == "kept" and c["tempo_hint"] is None
    assert abs(a["tempo_bpm"] - 100.0) < 1.0


def test_hint_that_doubles(song100):
    path, base = song100
    det = _check(base)["detected_bpm"]
    a = analyze(path, "hint-test", tempo_hint=2 * det + 3)  # the hint is near, not equal: it only picks the octave
    c = _check(a)
    assert c["action"] == "doubled" and c["octave"] == 2.0 and c["tempo_hint"] == 2 * det + 3
    assert abs(a["tempo_bpm"] - 2 * det) < 0.02
    b0, b1 = np.array(base["beats"]), np.array(a["beats"])
    assert abs(len(b1) - (2 * len(b0) - 1)) <= 1
    assert all(np.min(np.abs(b1 - t)) < 0.002 for t in b0), "the detected beats are kept, midpoints added"
    assert set(a["downbeats"]) <= set(a["beats"]) and a["phrases"] and a["sections"]


def test_hint_that_halves(song100):
    path, base = song100
    det = _check(base)["detected_bpm"]
    a = analyze(path, "hint-test", tempo_hint=det / 2 - 2)
    c = _check(a)
    assert c["action"] == "halved" and c["octave"] == 0.5
    assert abs(a["tempo_bpm"] - det / 2) < 0.02
    assert abs(len(a["beats"]) - len(base["beats"]) / 2) <= 1
    assert set(a["beats"]) <= set(base["beats"])
    assert set(a["downbeats"]) <= set(a["beats"])


def test_hint_that_agrees(song100):
    path, base = song100
    det = _check(base)["detected_bpm"]
    a = analyze(path, "hint-test", tempo_hint=det * 1.2)
    assert _check(a)["action"] == "kept" and a["tempo_bpm"] == base["tempo_bpm"] and a["beats"] == base["beats"]


def test_octave_rules():
    assert F.choose_octave(110.0, True)[0] == 1.0          # halving would give 55: kept
    assert F.choose_octave(154.5, True)[0] == 0.5          # 77 is allowed (victima)
    assert F.choose_octave(138.0, True)[0] == 1.0          # 69 would be under the floor
    assert F.choose_octave(173.0, False)[0] == 0.5         # 160 and up: halved
    assert F.choose_octave(160.0, False)[0] == 0.5
    assert F.choose_octave(146.0, False)[0] == 1.0         # under 160, no snare evidence: kept
    assert F.choose_octave(64.0, False)[0] == 2.0
    assert F.choose_octave(120.0, False)[0] == 1.0
    assert F.choose_octave(140.0, False, hint=72.0)[0] == 0.5
    assert F.choose_octave(69.0, True, hint=138.0)[0] == 2.0
    assert F.choose_octave(138.0, True, hint=138.0)[0] == 1.0  # the hint overrules the snare test
    assert F.choose_octave(170.0, False, hint=170.0)[0] == 1.0  # and the 160 bound


def test_floor_70_on_audio(tmp_path):
    # half-time feel at 110 bpm: the snare only on beat 3, so the snare test reads "every fourth beat"
    y, _, _ = drum_song(110.0, 24, snare_beats=(2,))
    path = tmp_path / "master.wav"
    sf.write(str(path), y, SR)
    a = analyze(path, "floor-test")
    c = _check(a)
    assert a["tempo_bpm"] >= 70.0
    assert c["halve"], c  # the test did fire ...
    assert c["action"] == "kept" and "below 70" in c["reason"]  # ... and the floor held
    assert "lag4-lag2" in c["snare_test"] and len(c["kick_by_phase"]) == 4


def test_downbeats_after_doubling_stay_on_bar_starts():
    # a tracker at half tempo gives every other quarter; doubling restores the quarters, and the bar phase is then
    # found again from the audio, on the true bar starts
    y, quarters, bars = drum_song(120.0, 20)
    sp = F.compute_spectra(y)
    for parity in (0, 1):
        doubled = F.double_beats(quarters[parity::2] + 0.004)
        assert np.max(np.abs(doubled - quarters[parity:parity + len(doubled)])) < 0.01
        down = doubled[F.downbeat_phase(sp, doubled)::4]
        on = np.mean([np.min(np.abs(bars - d)) < 0.03 for d in down])
        assert on >= 0.9, f"parity {parity}: only {on:.0%} of downbeats on bar starts"


def test_double_beats_fills_a_missed_beat():
    b = np.array([0.0, 0.5, 1.0, 2.0, 2.5])  # the beat at 1.5 is missing
    assert np.allclose(F.double_beats(b), np.arange(0.0, 2.51, 0.25))


def test_cli_all_force_real_reads_hint_and_spares_ground_truth(tmp_path):
    y, _, _ = drum_song(100.0, 16)
    songs = tmp_path / "songs"
    for sid in ("real-a", "gt-b"):
        (songs / sid).mkdir(parents=True)
        sf.write(str(songs / sid / "master.wav"), y, SR)
    (songs / "real-a" / "meta.json").write_text(json.dumps({"title": "A", "artist": "X", "tempo_hint": "50"}))
    (songs / "real-a" / "analysis.json").write_text(json.dumps({"song_id": "real-a", "old": True}))
    gt = {"song_id": "gt-b", "ground_truth": True}
    (songs / "gt-b" / "analysis.json").write_text(json.dumps(gt))
    env = dict(os.environ, SYNC_NOW_DATA=str(tmp_path))
    proc = subprocess.run([sys.executable, "-m", "songbrain.analyze", "--all", "--force-real"], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, proc.stderr
    a = json.loads((songs / "real-a" / "analysis.json").read_text())
    assert a["title"] == "A" and a["features"]["tempo_check"]["tempo_hint"] == 50.0
    assert a["features"]["tempo_check"]["action"] == "halved" and abs(a["tempo_bpm"] - 50.0) < 1.0
    assert json.loads((songs / "gt-b" / "analysis.json").read_text()) == gt
