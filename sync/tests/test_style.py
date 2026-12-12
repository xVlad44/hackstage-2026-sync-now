"""sync/ tests for the render's style (pace, zoom, look, title, format). Synthetic clips and cuts made here in
temporary folders; nothing under data/ is read.

Run: .venv/bin/python -m pytest sync -q
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

import sync.render as sr
from sync.clipinfo import analyze
from sync.join import join_clips
from sync.render import (TITLE_DIM_ALPHA, _fit_length, _output_size, _plan_onetake, _style_request, _video_graph,
                         draw_end_card, draw_title, render)
from sync.tests.test_join_card import BRAND, CREDIT, _clip, _cut, _gray_frames, _streams
from sync.tests.verify import nearest, picture_cuts

FRAME = 1 / 30
TITLE = "Ștampila de toamnă"


def _job(clip: Path, cut: dict, out: Path, style=None, card=None, size=(540, 960)) -> dict:
    job = {"job_id": out.stem, "clip_path": str(clip), "cut": cut,
           "output": {"width": size[0], "height": size[1], "fps": 30, "path": str(out)}}
    if style is not None:
        job["style"] = style
    if card is not None:
        job["end_card"] = card
    return job


def _run(job: dict) -> dict:
    res = render(job)
    assert res["status"] == "done", res["error"]
    return res


def _spy(monkeypatch) -> list[list[str]]:
    calls: list[list[str]] = []
    real = sr.subprocess.run

    def spy(cmd, *a, **kw):
        if cmd[0] == "ffmpeg" and "-filter_complex" in cmd:
            calls.append(list(cmd))
        return real(cmd, *a, **kw)

    monkeypatch.setattr(sr.subprocess, "run", spy)
    return calls


def _graph(cmd: list[str]) -> str:
    return cmd[cmd.index("-filter_complex") + 1]


@pytest.fixture
def take(tmp_path):
    return _clip(tmp_path / "take.mp4", (720, 1280), 8.5), _cut(tmp_path, length=8.0)


@pytest.fixture
def still(tmp_path):
    """A still picture (bars that never move): any change between frames comes from the edit itself."""
    return _clip(tmp_path / "still.mp4", (720, 1280), 6.5, src="smptehdbars"), _cut(tmp_path, length=6.0)


# --------------------------------------------------------------------------------------------- no style
def test_no_style_renders_as_before(take, tmp_path, monkeypatch):
    clip, cut = take
    calls = _spy(monkeypatch)
    results = [_run(_job(clip, cut, tmp_path / f"o{k}.mp4", style))
               for k, style in enumerate([None, {}, {"pace": "turbo", "zoom": 3, "look": "sepia", "format": "16:9",
                                                     "title": {"text": "   "}, "colour": "red"}, "fast"])]
    graphs = [_graph(c) for c in calls]
    assert len(graphs) == 4 and len(set(graphs)) == 1
    for c in calls:  # same inputs and options apart from the temporary output name
        assert c[:-1] == calls[0][:-1] and c.count("-i") == 2
    for r in results:
        assert r["style"] == {} and r["note"] is None and r["end_card"] is False
        assert r["output"] == {"width": 540, "height": 960, "fps": 30}
        assert r["shots"] == results[0]["shots"]
    # and the graph is the one the render built before styles existed: default plan, default graph
    a = analyze(clip)
    length, _ = _fit_length(cut, a["describe"]["duration"])
    pieces = _plan_onetake(cut, length, a["describe"], a["motion_curve"])
    want = _video_graph(pieces, a["probe"], 540, 960, int(round(length * 30)), "none")
    assert graphs[0].startswith(want + ";[1:a]")
    # the defaults spelled out are today's picture too
    _run(_job(clip, cut, tmp_path / "defaults.mp4", {"pace": "normal", "zoom": "soft", "look": "natural",
                                                     "format": "9:16"}))
    assert _graph(calls[-1]) == graphs[0]


def test_style_request_drops_unknown_and_clamps():
    st, notes = _style_request({"style": {"pace": "calm", "zoom": "strong", "look": "mono", "format": "4:5",
                                          "title": {"text": f"  {TITLE}  ", "seconds": 9}, "x": 1}})
    assert st == {"pace": "calm", "zoom": "strong", "look": "mono", "format": "4:5",
                  "title": {"text": TITLE, "seconds": 2.5}} and notes == []
    assert _style_request({"style": {"title": {"text": TITLE, "seconds": 0.1}}})[0]["title"]["seconds"] == 1.0
    assert _style_request({"style": {"title": TITLE}})[0]["title"] == {"text": TITLE, "seconds": 1.6}
    long_st, long_notes = _style_request({"style": {"title": {"text": "Cafeneaua Exemplu " * 5}}})
    assert len(long_st["title"]["text"]) <= 40 and long_st["title"]["text"].endswith("…")
    assert long_notes and "40" in long_notes[0]
    for bad in (None, "fast", [], {"pace": None, "look": 1, "title": {"text": ""}, "format": "9x16"}):
        assert _style_request({"style": bad}) == ({}, [])
    assert _output_size({}, "9:16") == (1080, 1920)
    assert _output_size({}, "4:5") == (1080, 1350)
    assert _output_size({}, "1:1") == (1080, 1080)
    assert _output_size({"width": 720, "height": 720}, None) == (720, 720)


# -------------------------------------------------------------------------------------------------- pace
def test_pace_changes_how_often_the_picture_cuts(take, tmp_path):
    clip, cut = take
    beats = cut["beats"]
    counts = {}
    for pace in ("calm", "normal", "fast"):
        res = _run(_job(clip, cut, tmp_path / f"{pace}.mp4", {"pace": pace}))
        assert res["style"] == {"pace": pace} and res["duration"] == pytest.approx(8.0, abs=FRAME)
        for s in res["shots"][1:]:
            assert nearest(s["dst_start"], beats) <= FRAME + 1e-6
        assert min(s["dst_end"] - s["dst_start"] for s in res["shots"]) >= 0.4 - 1e-6
        seen = picture_cuts(tmp_path / f"{pace}.mp4")
        for c in seen:
            assert nearest(c, beats) <= FRAME + 1e-6, f"{pace}: cut at {c:.3f}s is off the beat grid"
        counts[pace] = (len(res["shots"]) - 1, len(seen))
    assert counts["calm"][0] < counts["normal"][0] < counts["fast"][0]
    assert counts["calm"][1] < counts["normal"][1] < counts["fast"][1]
    assert counts["fast"][0] >= 1.6 * counts["normal"][0]  # about twice as many


def test_fast_pace_splits_the_customers_long_shots(tmp_path):
    parts = [_clip(tmp_path / f"p{i}.mp4", (720, 1280), 2.8, src=src)
             for i, src in enumerate(["testsrc2", "testsrc", "smptehdbars"])]  # detailed: a punch-in shows
    joined = tmp_path / "joined.mp4"
    join_clips(parts, joined)
    cut = _cut(tmp_path, length=8.0)
    normal = _run(_job(joined, cut, tmp_path / "n.mp4", {"pace": "normal"}))
    fast = _run(_job(joined, cut, tmp_path / "f.mp4", {"pace": "fast"}))
    assert normal["mode"] == fast["mode"] == "multishot"
    assert len(fast["shots"]) > len(normal["shots"]) == 3
    # the customer's shot changes stay where they were; every new cut sits on a beat and shows
    assert {s["dst_start"] for s in normal["shots"]} <= {s["dst_start"] for s in fast["shots"]}
    seen = picture_cuts(tmp_path / "f.mp4")
    for s in fast["shots"][1:]:
        assert nearest(s["dst_start"], cut["beats"]) <= FRAME + 1e-6
        assert nearest(s["dst_start"], seen) <= FRAME + 1e-6
    off = _run(_job(joined, cut, tmp_path / "o.mp4", {"pace": "fast", "zoom": "off"}))
    assert off["shots"] == normal["shots"] and "pace" not in off["style"] and "fast pace skipped" in off["note"]


# -------------------------------------------------------------------------------------------------- zoom
def test_zoom_off_soft_strong(still, tmp_path):
    clip, cut = still
    diffs = {}
    for zoom in ("off", "soft", "strong"):
        out = tmp_path / f"{zoom}.mp4"
        res = _run(_job(clip, cut, out, {"zoom": zoom}))
        assert res["style"] == {"zoom": zoom}
        fr = _gray_frames(out)
        diffs[zoom] = (np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2)), res)
    off, _ = diffs["off"]
    assert off.max() < 1.0  # the full frame throughout: a still stays still
    soft, soft_res = diffs["soft"]
    assert soft.max() > 5.0  # the punch-ins show
    strong, strong_res = diffs["strong"]
    assert strong_res["shots"] == soft_res["shots"]
    # inside a punched piece the strong zoom keeps moving inward; the soft one stands still
    p = strong_res["shots"][1]
    a, b = int(round(p["dst_start"] * 30)) + 2, int(round(p["dst_end"] * 30)) - 1
    assert strong[a:b].mean() > 0.3 and soft[a:b].max() < 0.3
    # and it goes further in than the soft punch-in: the bars at the frame's edge are wider
    s_fr = _gray_frames(tmp_path / "strong.mp4")[b - 1]
    f_fr = _gray_frames(tmp_path / "soft.mp4")[b - 1]
    assert np.abs(s_fr - f_fr).mean() > 2.0


# -------------------------------------------------------------------------------------------------- look
def _chroma(path: Path, w=540, h=960) -> float:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "rawvideo",
                          "-pix_fmt", "yuv420p", "-"], capture_output=True, check=True).stdout
    fs = w * h * 3 // 2
    fr = np.frombuffer(raw, np.uint8)[: len(raw) // fs * fs].reshape(-1, fs)
    uv = fr[:, w * h:].astype(np.float32)
    return float(np.abs(uv - 128).mean())


def test_looks(take, tmp_path):
    clip, cut = take
    means = {}
    for look in ("natural", "warm", "cool", "contrast", "mono"):
        out = tmp_path / f"{look}.mp4"
        res = _run(_job(clip, cut, out, {"look": look}))
        assert res["style"] == {"look": look} and res["duration"] == pytest.approx(8.0, abs=FRAME)
        rgb = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", "scale=54:96,format=rgb24",
                              "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        means[look] = np.frombuffer(rgb, np.uint8).reshape(-1, 3).astype(np.float32).mean(axis=0)
        if look in ("natural", "mono"):
            means[look + "_chroma"] = _chroma(out)
    assert means["mono_chroma"] < 1.0 < 10 * 1.0 < means["natural_chroma"]  # black and white
    r_b = {k: means[k][0] - means[k][2] for k in ("natural", "warm", "cool")}
    assert r_b["cool"] < r_b["natural"] < r_b["warm"]
    assert 3 < r_b["warm"] - r_b["natural"] < 25 and 3 < r_b["natural"] - r_b["cool"] < 25  # a little
    assert np.abs(means["contrast"] - means["natural"]).max() < 20


# ------------------------------------------------------------------------------------------------ format
def test_formats_give_their_frame(tmp_path):
    clip = _clip(tmp_path / "take.mp4", (1080, 1920), 4.3)
    cut = _cut(tmp_path, length=4.0)
    for fmt, size in (("9:16", (1080, 1920)), ("4:5", (1080, 1350)), ("1:1", (1080, 1080))):
        out = tmp_path / f"f{fmt.replace(':', '_')}.mp4"
        job = _job(clip, cut, out, {"format": fmt, "title": TITLE}, {"lines": [BRAND, CREDIT]}, size=(1080, 1920))
        res = _run(job)
        _, v, _ = _streams(out)
        assert (int(v["width"]), int(v["height"])) == size
        assert res["output"] == {"width": size[0], "height": size[1], "fps": 30}
        assert res["style"]["format"] == fmt and res["style"]["title"]["text"] == TITLE and res["end_card"] is True
        assert res["duration"] == pytest.approx(4.0, abs=FRAME)
        # title and card drawn for the chosen frame, inside its margins
        for img in (draw_title(TITLE, *size), draw_end_card([BRAND, CREDIT], *size)):
            assert img.size == size
            arr = np.asarray(img)
            xs = np.nonzero((arr[:, :, 3] > 200) & (arr[:, :, :3].min(axis=2) > 128))[1]
            assert xs.min() >= int(size[0] * 0.09) - 2 and xs.max() <= size[0] - int(size[0] * 0.09) + 2


# ------------------------------------------------------------------------------------------------- title
def test_title_drawn_with_diacritics_and_fades_out(still, tmp_path):
    img = draw_title(TITLE, 1080, 1920)
    arr = np.asarray(img)
    assert img.size == (1080, 1920) and tuple(arr[5, 5]) == (0, 0, 0, TITLE_DIM_ALPHA)
    ys, xs = np.nonzero((arr[:, :, 3] > 200) & (arr[:, :, :3].min(axis=2) > 128))
    assert xs.size > 3000 and 0.22 * 1920 < ys.mean() < 0.45 * 1920  # upper middle
    assert abs((xs.min() + xs.max()) / 2 - 540) < 12

    clip, cut = still
    plain = tmp_path / "plain.mp4"
    titled = tmp_path / "titled.mp4"
    _run(_job(clip, cut, plain))
    res = _run(_job(clip, cut, titled, {"title": {"text": TITLE, "seconds": 1.6}}))
    assert res["style"] == {"title": {"text": TITLE, "seconds": 1.6}} and res["note"] is None
    fp, ft = _gray_frames(plain), _gray_frames(titled)
    assert len(fp) == len(ft) == 180
    n = 48
    d = np.abs(ft - fp).mean(axis=(1, 2))
    assert d[5] > 8.0  # dimmed, text on it
    assert d[n - 8] > d[n - 4] > d[n - 1]  # fading out
    assert d[n + 1:].max() < 1.0  # gone, the montage untouched


def test_title_and_end_card_never_overlap(still, tmp_path):
    clip, _ = still
    cut3 = _cut(tmp_path, length=3.0)
    card = {"lines": [BRAND], "seconds": 1.6}
    res = _run(_job(clip, cut3, tmp_path / "skip.mp4", {"title": {"text": TITLE, "seconds": 2.5}}, card))
    assert res["duration"] == pytest.approx(3.0, abs=FRAME)
    assert "title" not in res["style"] and "title skipped" in res["note"] and res["end_card"] is True

    both = tmp_path / "both.mp4"
    plain = tmp_path / "plain3.mp4"
    _run(_job(clip, cut3, plain))
    res = _run(_job(clip, cut3, both, {"title": {"text": TITLE, "seconds": 1.0}}, card))
    assert res["style"]["title"]["seconds"] == 1.0 and res["end_card"] is True and res["note"] is None
    d = np.abs(_gray_frames(both) - _gray_frames(plain)).mean(axis=(1, 2))
    title_frames = np.nonzero(d[:36] > 1.0)[0]
    card_frames = np.nonzero(d[36:] > 1.0)[0] + 36
    assert title_frames.min() == 0 and title_frames.max() < 30  # the 1.0 s title
    assert card_frames.min() >= 90 - 48 and card_frames.max() == 89  # the 1.6 s card
    assert d[30:42].max() < 1.0  # apart


# ---------------------------------------------------------------------------------------------- heaviest
def test_heaviest_style_15s_1080p(tmp_path):
    clip = _clip(tmp_path / "take.mp4", (1080, 1920), 15.5)
    cut = _cut(tmp_path, length=15.0)
    style = {"pace": "fast", "zoom": "strong", "look": "warm", "format": "9:16",
             "title": {"text": "Toamna la Cafeneaua Exemplu", "seconds": 2.0}}
    render(_job(clip, cut, tmp_path / "warmup.mp4", size=(1080, 1920)))  # the clip analysis is cached
    plain = _run(_job(clip, cut, tmp_path / "plain.mp4", size=(1080, 1920)))
    t = time.perf_counter()
    res = _run(_job(clip, cut, tmp_path / "heavy.mp4", style, {"lines": [BRAND, CREDIT]}, size=(1080, 1920)))
    took = time.perf_counter() - t
    print(f"15 s 1080x1920: plain {plain['elapsed_s']} s, heaviest style + card {took:.2f} s")
    assert res["style"] == style and res["end_card"] is True and res["note"] is None
    assert res["duration"] == pytest.approx(15.0, abs=FRAME)
    assert took < 40.0
