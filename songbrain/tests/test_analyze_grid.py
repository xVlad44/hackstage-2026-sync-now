"""Steady beat grid and the double-tempo check, on synthesised audio (no real songs needed)."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from songbrain import features as F  # noqa: E402

SR = F.SR
RNG = np.random.default_rng(7)


def _burst(n: int, lo: float, hi: float, decay: float, rng=RNG) -> np.ndarray:
    """Band-limited noise burst with an exponential decay (a click, a snare, a hat)."""
    x = rng.standard_normal(n)
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[(f < lo) | (f > hi)] = 0
    x = np.fft.irfft(spec, n)
    x /= np.abs(x).max() + 1e-9
    return x * np.exp(-np.arange(n) / (decay * SR))


def _kick(n: int) -> np.ndarray:
    t = np.arange(n) / SR
    return np.sin(2 * np.pi * (55 + 60 * np.exp(-t / 0.03)) * t) * np.exp(-t / 0.12)


def _place(y: np.ndarray, times, sound: np.ndarray, gain: float = 1.0) -> None:
    for t in times:
        i = int(round(t * SR))
        if 0 <= i < len(y):
            m = min(len(sound), len(y) - i)
            y[i:i + m] += gain * sound[:m]


def _click_track(times, dur: float) -> np.ndarray:
    y = np.zeros(int(dur * SR), dtype=np.float32)
    _place(y, times, _burst(int(0.04 * SR), 500, 8000, 0.01), 0.8)
    _place(y, times, _kick(int(0.2 * SR)), 0.6)
    return y + 1e-3 * RNG.standard_normal(len(y)).astype(np.float32)


def _jitter(times, ms: float) -> np.ndarray:
    return np.sort(np.asarray(times) + np.clip(RNG.normal(0, ms / 1000, len(times)), -0.045, 0.045))


def test_click_track_with_jittered_detections_gets_a_steady_grid():
    true = 1.0 + 0.5 * np.arange(110)  # 120 bpm for 55 s
    sp = F.compute_spectra(_click_track(true, 57.0))
    det = _jitter(true, 20)
    cv_before = np.std(np.diff(det)) / np.mean(np.diff(det))
    beats, info = F.fit_grid(sp, det)
    d = np.diff(beats)
    assert cv_before > 0.04
    assert np.std(d) / np.mean(d) < 0.002, "grid spacing is not steady"
    assert info["steady_share"] >= 0.9 and len(beats) == len(true)
    # the onset envelope peaks a fixed ~20 ms before a click (its 93 ms window): tracked beats carry the same offset
    err = beats - true
    off = float(np.median(err))
    assert abs(off) < 0.035 and np.abs(err - off).max() < 0.008, f"grid not parallel to the clicks: {off:.4f}"
    assert abs(F.grid_tempo(beats, info) - 120.0) < 0.1


def test_tempo_change_gives_two_lines_joined_at_the_change():
    a = 1.0 + 0.5 * np.arange(64)          # 120 bpm
    b = a[-1] + 0.6 * np.arange(1, 65)     # then 100 bpm
    true = np.concatenate([a, b])
    sp = F.compute_spectra(_click_track(true, float(true[-1] + 2)))
    beats, info = F.fit_grid(sp, _jitter(true, 15))
    bpms = sorted(round(s["bpm"]) for s in info["segments"] if s["used"] == "grid")
    assert 100 in bpms and 120 in bpms
    assert len(beats) == len(true)
    err = beats - true
    assert abs(float(np.median(err))) < 0.035
    assert np.mean(np.abs(err - np.median(err)) < 0.012) >= 0.9


def test_unsteady_detections_stay_as_tracked():
    ibi = 0.5 * np.exp(np.cumsum(RNG.normal(0, 0.03, 100)))  # rubato: the beat drifts freely
    true = 1.0 + np.concatenate([[0], np.cumsum(ibi[:-1])])
    sp = F.compute_spectra(_click_track(true, float(true[-1] + 2)))
    beats, info = F.fit_grid(sp, true)
    assert info["steady_share"] < 0.5
    assert np.mean(np.isin(np.round(beats, 6), np.round(true, 6))) > 0.5


def _drum_song(bpm: float, bars: int, backbeat: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """4/4 pop beat: kick on 1 and 3, snare on 2 and 4, hats on every eighth. Returns (audio, quarter-note times)."""
    q = 60.0 / bpm
    quarters = 0.5 + q * np.arange(4 * bars)
    eighths = 0.5 + (q / 2) * np.arange(8 * bars)
    y = np.zeros(int((quarters[-1] + 2) * SR), dtype=np.float32)
    _place(y, quarters[0::2], _kick(int(0.25 * SR)), 0.9)
    _place(y, quarters[1::2] if backbeat else quarters, _burst(int(0.15 * SR), 1200, 5000, 0.05), 0.7)
    _place(y, eighths, _burst(int(0.03 * SR), 7000, 10000, 0.01), 0.15)
    return y + 1e-3 * RNG.standard_normal(len(y)).astype(np.float32), quarters


def test_doubled_tempo_with_backbeat_is_halved():
    y, quarters = _drum_song(80.0, 24)
    sp = F.compute_spectra(y)
    q = quarters[1] - quarters[0]
    eighths = np.sort(np.concatenate([quarters, quarters + q / 2]))  # what a tracker at 160 bpm would give
    ev = F.tempo_evidence(sp, eighths)
    assert ev["halve"], ev
    kept = eighths[ev["parity"]::2]
    assert np.allclose(kept, quarters[:len(kept)], atol=1e-6), "halving kept the off-beat eighths"


def test_right_tempo_with_backbeat_is_not_halved():
    y, quarters = _drum_song(80.0, 24)
    sp = F.compute_spectra(y)
    ev = F.tempo_evidence(sp, quarters)  # backbeat on every second detected beat
    assert not ev["halve"] and ev["snare_lag2"] > 0, ev
    # nor without a backbeat (snare on every beat), nor when the beats are not steady
    y2, q2 = _drum_song(80.0, 24, backbeat=False)
    assert not F.tempo_evidence(F.compute_spectra(y2), q2)["halve"]
    q = quarters[1] - quarters[0]
    eighths = np.sort(np.concatenate([quarters, quarters + q / 2]))
    assert not F.tempo_evidence(sp, eighths, steady=False)["halve"]
