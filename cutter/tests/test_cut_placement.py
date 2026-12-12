"""Where the cut lands on a long song: a chorus window wins over one extra bar, and never the first eight bars."""
from __future__ import annotations

import numpy as np

from cutter.cut import alternatives, choose_cut


def song(bar_lens, sections):
    """An analysis with the given bar lengths and [(label, first_bar, end_bar)] sections; 4-bar phrases."""
    lines = np.concatenate([[0.5], 0.5 + np.cumsum(bar_lens)])
    beats = [float(a + (b - a) * q / 4) for a, b in zip(lines[:-1], lines[1:]) for q in range(4)]
    phrases, secs = [], []
    for lab, s, e in sections:
        secs.append({"label": lab, "start": float(lines[s]), "end": float(lines[e])})
        for p in range(s, e, 4):
            q = min(p + 4, e)
            phrases.append({"index": len(phrases), "start": float(lines[p]), "end": float(lines[q]), "bars": q - p,
                            "energy": 0.9 if lab == "chorus" else 0.5, "section": lab})
    return {"song_id": "synth-long", "audio_path": "songs/synth-long/master.wav", "duration": float(lines[-1] + 1),
            "tempo_bpm": 115.0, "beats": beats, "downbeats": [float(x) for x in lines[:-1]], "phrases": phrases,
            "sections": secs, "words": [], "features": {"energy": 0.6, "moods": []}}, lines


def test_short_opening_bars_do_not_pull_the_cut_out_of_the_chorus():
    # the a-mea shape: the first bars read short (1.85 s, a tracker error), so 5 bars fit 10 s only there
    bars = [1.85] * 4 + [2.08] * 44
    a, lines = song(bars, [("intro", 0, 2), ("verse", 2, 16), ("chorus", 16, 24), ("verse", 24, 32),
                           ("chorus", 32, 40), ("outro", 40, 48)])
    c = choose_cut(a, 10.0)
    assert c["start"] >= lines[8] - 1e-6
    choruses = [s for s in a["sections"] if s["label"] == "chorus"]
    assert any(s["start"] - 1e-6 <= c["start"] and c["end"] <= s["end"] + 1e-6 for s in choruses), c
    assert len(c["downbeats"]) == 4 and "refren" in c["reason"]
    for alt in alternatives(a, 10.0, n=3):
        assert alt["start"] >= lines[8] - 1e-6


def test_never_from_the_first_eight_bars_of_a_long_song():
    # the only chorus sits in bars 2-8: the cut still starts at bar 8 or later
    a, lines = song([2.08] * 30, [("intro", 0, 2), ("chorus", 2, 8), ("verse", 8, 26), ("outro", 26, 30)])
    c = choose_cut(a, 8.4)
    assert c["start"] >= lines[8] - 1e-6
    assert abs(c["length"] - 4 * 2.08) < 1e-6


def test_full_chorus_window_keeps_the_most_bars_when_it_fits():
    # even bars: the chorus has a window of the full bar count, so no bar is given up
    a, lines = song([2.0] * 40, [("intro", 0, 4), ("verse", 4, 16), ("chorus", 16, 24), ("verse", 24, 36),
                                 ("outro", 36, 40)])
    c = choose_cut(a, 10.0)
    assert len(c["downbeats"]) == 5 and lines[16] - 1e-6 <= c["start"] and c["end"] <= lines[24] + 1e-6
