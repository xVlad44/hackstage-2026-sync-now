"""A clip shorter than the cut: the montage keeps the cut's length and the take is used again, pass after pass, framed
differently. Synthetic media in temporary folders; nothing under data/ is read.

Run: .venv/bin/python -m pytest sync -q
"""
from __future__ import annotations

import re
import subprocess

import pytest

import sync.render as sr
from sync.clipinfo import analyze
from sync.join import join_clips
from sync.render import MIN_PIECE, fill_passes, render
from sync.tests.test_join_card import BRAND, CREDIT, _clip, _cut, _streams
from sync.tests.verify import nearest, picture_cuts

FRAME = 1 / 30


def _job(clip, cut, out, **extra) -> dict:
    return {"job_id": out.stem, "clip_path": str(clip), "cut": cut,
            "output": {"width": 540, "height": 960, "fps": 30, "path": str(out)}, **extra}


def _check_fill(res: dict, cut: dict, out, min_piece: float = MIN_PIECE) -> int:
    """Full length, sound as long, every piece on the beat grid and not too short; returns the passes seen."""
    assert res["status"] == "done", res["error"]
    length = float(cut["length"])
    assert res["duration"] == pytest.approx(length, abs=FRAME)
    info, v, a = _streams(out)
    assert int(v["nb_frames"]) == int(round(length * 30))
    assert float(a["duration"]) == pytest.approx(length, abs=FRAME)
    beats = [float(b) for b in cut["beats"]]
    shots = res["shots"]
    assert shots[0]["dst_start"] == 0.0 and shots[-1]["dst_end"] == pytest.approx(length, abs=FRAME)
    breaks = 0
    for x, y in zip(shots[:-1], shots[1:]):
        assert y["dst_start"] == pytest.approx(x["dst_end"], abs=1e-3)
        assert nearest(y["dst_start"], beats) <= FRAME + 1e-6
        if y["src_start"] < x["src_end"] - 1e-6:
            breaks += 1  # the take starts again: a new pass
    for s in shots:
        assert s["dst_end"] - s["dst_start"] >= min_piece - 1e-6
        speed = (s["src_end"] - s["src_start"]) / (s["dst_end"] - s["dst_start"])
        assert 0.8 - 1e-3 <= speed <= 1.25 + 1e-3
    for c in picture_cuts(out):
        assert nearest(c, beats) <= FRAME + 1e-6, f"cut at {c:.3f}s is off the beat grid"
    return breaks + 1


def test_short_take_fills_the_whole_cut(tmp_path):
    clip = _clip(tmp_path / "short.mp4", (720, 1280), 3.3)
    cut = _cut(tmp_path, length=9.6, bpm=100.0)  # four bars of 2.4 s
    out = tmp_path / "fill.mp4"
    res = render(_job(clip, cut, out))
    passes = _check_fill(res, cut, out)
    m = re.fullmatch(r"clip is 3\.30 s, shorter than the 9\.60 s cut: the take is used (\d) times with different "
                     r"framing", res["note"] or "")
    assert m and int(m.group(1)) == passes >= 3
    assert "whole bars" not in res["note"]
    assert res["mode"] == "onetake"


def test_short_take_with_card_title_and_strong_zoom(tmp_path):
    clip = _clip(tmp_path / "short.mp4", (720, 1280), 3.3)
    cut = _cut(tmp_path, length=9.6, bpm=100.0)
    out = tmp_path / "fill_styled.mp4"
    res = render(_job(clip, cut, out, end_card={"lines": [BRAND, CREDIT]},
                      style={"zoom": "strong", "title": "Ștampila de toamnă", "look": "warm"}))
    _check_fill(res, cut, out)
    assert res["end_card"] is True and res["style"]["title"]["text"] == "Ștampila de toamnă"
    assert res["style"]["zoom"] == "strong" and "used" in res["note"]


def test_short_shots_are_cycled_through(tmp_path):
    parts = [_clip(tmp_path / f"p{i}.mp4", (720, 1280), 1.4, src=src)
             for i, src in enumerate(["testsrc2", "testsrc", "smptehdbars"])]
    joined = tmp_path / "joined.mp4"
    join_clips(parts, joined)
    cut = _cut(tmp_path, length=9.6, bpm=100.0)
    out = tmp_path / "fill_shots.mp4"
    res = render(_job(joined, cut, out))
    passes = _check_fill(res, cut, out, min_piece=0.4)
    assert res["mode"] == "multishot" and passes >= 2
    assert re.fullmatch(r"clip is 4\.20 s, shorter than the 9\.60 s cut: the shots are used \d times with different "
                        r"framing", res["note"] or "")


def test_a_clip_as_long_as_the_cut_is_planned_as_before(tmp_path, monkeypatch):
    clip = _clip(tmp_path / "long.mp4", (720, 1280), 9.9)
    cut = _cut(tmp_path, length=9.6, bpm=100.0)
    a = analyze(clip)
    pieces = sr._plan_onetake(cut, 9.6, a["describe"], a["motion_curve"])
    assert fill_passes(pieces) == 1 and not any("pass" in p for p in pieces)
    calls = []
    real = sr.subprocess.run

    def spy(cmd, *x, **kw):
        if cmd[0] == "ffmpeg" and "-filter_complex" in cmd:
            calls.append(list(cmd))
        return real(cmd, *x, **kw)

    monkeypatch.setattr(sr.subprocess, "run", spy)
    res = render(_job(clip, cut, tmp_path / "long_out.mp4"))
    assert res["status"] == "done" and res["note"] is None
    assert res["duration"] == pytest.approx(9.6, abs=FRAME)
    cmd = calls[-1]
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert cmd.count("-i") == 2 and "concat" not in graph and graph.startswith("[0:v]")
    assert [(s["dst_start"], s["dst_end"]) for s in res["shots"]] == [
        (round(p["dst0"] / 30, 3), round(p["dst1"] / 30, 3)) for p in pieces]
    # a clip 0.8x can stretch over is slowed a little, not repeated
    near = _clip(tmp_path / "near.mp4", (720, 1280), 8.4)
    res = render(_job(near, cut, tmp_path / "near_out.mp4"))
    assert res["duration"] == pytest.approx(9.6, abs=FRAME) and "slowed down a little" in res["note"]


def test_a_take_too_short_for_any_piece_is_refused(tmp_path):
    clip = _clip(tmp_path / "blink.mp4", (720, 1280), 0.5)
    cut = _cut(tmp_path, length=9.6, bpm=100.0)
    res = render(_job(clip, cut, tmp_path / "blink_out.mp4"))
    assert res["status"] == "failed" and "not enough footage" in res["error"]
    assert not (tmp_path / "blink_out.mp4").exists()
    subprocess.run(["true"])
