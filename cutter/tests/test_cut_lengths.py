"""choose_cut at the usual short-video lengths (15, 30 and 60 s), on songs made up here (no data/ needed).

A long target asks for more bars than one section holds, so the cut has to run across sections: it must still be
one continuous passage of whole bars that starts on a downbeat, is not longer than the target and, when the song is
long enough, fills at least 80 % of it."""
from __future__ import annotations

import time

import numpy as np
import pytest

from cutter.cut import choose_cut

POP = [("intro", 8), ("verse", 16), ("chorus", 8), ("verse", 16), ("chorus", 8), ("bridge", 8), ("chorus", 8),
       ("outro", 8)]
SHORT = [("intro", 4), ("verse", 8), ("chorus", 8), ("outro", 4)]


def made_up_song(tempo: float, layout: list[tuple[str, int]], song_id: str = "made-up") -> dict:
    """A SongAnalysis with phrases of four bars, sections as in `layout` (label, bars) and a steady tempo."""
    beat = 60.0 / tempo
    bar = 4 * beat
    t = 0.5
    downbeats, phrases, sections = [], [], []
    for label, bars in layout:
        start = t
        for p in range(0, bars, 4):
            n = min(4, bars - p)
            phrases.append({"index": len(phrases), "start": round(t, 4), "end": round(t + n * bar, 4), "bars": n,
                            "energy": 0.8 if label == "chorus" else 0.5, "section": label})
            downbeats += [round(t + b * bar, 4) for b in range(n)]
            t += n * bar
        sections.append({"label": label, "start": round(start, 4), "end": round(t, 4)})
    beats = [round(0.5 + i * beat, 4) for i in range(int(round((t - 0.5) / beat)))]
    return {"song_id": song_id, "title": song_id, "artist": "Test", "duration": round(t + 1.0, 3),
            "tempo_bpm": tempo, "beats": beats, "downbeats": downbeats, "phrases": phrases, "sections": sections,
            "words": [], "features": {"energy": 0.6, "moods": ["bright"]}}


SONGS = {"pop-84": made_up_song(84.0, POP), "pop-100": made_up_song(100.0, POP), "pop-128": made_up_song(128.0, POP),
         "pop-140": made_up_song(140.0, POP)}


def check_passage(song: dict, cut: dict, target: float) -> None:
    bar = float(np.median(np.diff(song["downbeats"])))
    lines = song["downbeats"] + [song["phrases"][-1]["end"]]
    assert cut["length"] <= target + 1e-6, cut
    assert any(abs(cut["start"] - d) < 1e-3 for d in song["downbeats"]), "starts on a downbeat"
    assert any(abs(cut["end"] - x) < 1e-3 for x in lines), "ends on a bar line"
    assert abs(cut["end"] - cut["start"] - cut["length"]) < 1e-3, "one continuous passage"
    bars = cut["length"] / bar
    assert abs(bars - round(bars)) < 0.01, "whole bars"
    assert cut["downbeats"][0] == 0.0 and cut["beats"][0] == 0.0
    steps = np.diff(cut["downbeats"])
    assert np.allclose(steps, bar, atol=0.01), "no bar left out in the middle"
    assert cut["downbeats"][-1] < cut["length"]


@pytest.mark.parametrize("name", sorted(SONGS))
@pytest.mark.parametrize("target", [15.0, 30.0, 60.0])
def test_a_cut_at_15_30_and_60_seconds_is_one_passage_of_whole_bars(name, target):
    song = SONGS[name]
    cut = choose_cut(song, target)
    check_passage(song, cut, target)
    assert cut["length"] >= 0.8 * target, (name, target, cut["length"])  # every song here lasts over 2 minutes


def test_a_long_cut_runs_across_sections():
    cut = choose_cut(SONGS["pop-100"], 60.0)
    labels = {s["label"] for s in SONGS["pop-100"]["sections"]
              if s["start"] < cut["end"] - 1e-3 and s["end"] > cut["start"] + 1e-3}
    assert len(labels) >= 2 and ", apoi " in cut["reason"]  # the reason names the sections it runs through


def test_a_song_shorter_than_the_target_gives_what_it_has_in_whole_bars():
    song = made_up_song(128.0, SHORT)  # 24 bars at 128 BPM: about 45 s
    cut = choose_cut(song, 60.0)
    check_passage(song, cut, 60.0)
    assert cut["length"] <= song["phrases"][-1]["end"] - song["downbeats"][0] + 1e-3


@pytest.mark.parametrize("target", [30.0, 60.0])
def test_choosing_a_long_cut_is_quick(target):
    slowest = 0.0
    for song in SONGS.values():
        t0 = time.perf_counter()
        choose_cut(song, target)
        slowest = max(slowest, time.perf_counter() - t0)
    assert slowest < 0.5, slowest  # a few milliseconds on the demo laptop
