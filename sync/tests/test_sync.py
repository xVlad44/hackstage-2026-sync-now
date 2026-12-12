"""sync/ tests: describe() on the test clips, and renders checked from the output file itself.

Run: .venv/bin/python -m pytest sync -q
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from common.paths import REPO_ROOT, to_abs
from sync.clipinfo import describe
from sync.render import build_cut, render
from sync.tests.verify import ffprobe, nearest, picture_cuts

FRAME = 1 / 30
CLIPS = ["clips/test_multishot_landscape.mp4", "clips/test_onetake_portrait.mp4", "clips/test_short_portrait.mp4"]
SONGS = ["demo-01", "demo-02", "demo-03"]

pytestmark = pytest.mark.skipif(not to_abs(CLIPS[0]).exists(), reason="run tools/make_test_media.py first")


def _video(info: dict) -> dict:
    return next(s for s in info["streams"] if s["codec_type"] == "video")


def _check_output(res: dict, cut: dict, length: float) -> list[float]:
    assert res["status"] == "done", res["error"]
    path = to_abs(res["video_path"])
    info = ffprobe(path)
    v = _video(info)
    assert (int(v["width"]), int(v["height"])) == (1080, 1920)
    assert v["pix_fmt"] == "yuv420p"
    assert v["r_frame_rate"] == "30/1"
    assert any(s["codec_type"] == "audio" and s["codec_name"] == "aac" for s in info["streams"])
    assert abs(float(info["format"]["duration"]) - length) <= FRAME + 1e-6
    beats = [float(b) for b in cut["beats"]]
    # every planned piece boundary sits on a beat, speeds stay in range, source order is kept
    for a, b in zip(res["shots"][:-1], res["shots"][1:]):
        assert nearest(b["dst_start"], beats) <= FRAME + 1e-6
        assert b["src_start"] >= a["src_end"] - 1e-6
    for s in res["shots"]:
        speed = (s["src_end"] - s["src_start"]) / (s["dst_end"] - s["dst_start"])
        assert 0.8 - 1e-3 <= speed <= 1.25 + 1e-3
    assert res["shots"][-1]["dst_end"] == pytest.approx(length, abs=FRAME)
    # measured: every picture cut in the output file is within one frame of a beat of the cut
    cuts = picture_cuts(path)
    for c in cuts:
        assert nearest(c, beats) <= FRAME + 1e-6, f"cut at {c:.3f}s is off the beat grid"
    # and every planned boundary shows up as a real cut (the detector is not blind)
    for s in res["shots"][1:]:
        assert nearest(s["dst_start"], cuts) <= FRAME + 1e-6, f"planned cut at {s['dst_start']} not visible"
    return cuts


# ------------------------------------------------------------------------------------------------ describe
def test_describe_finds_five_shots():
    d = describe(CLIPS[0])
    assert (d["width"], d["height"]) == (1920, 1080)
    assert d["fps"] == pytest.approx(30)
    assert d["duration"] == pytest.approx(10.0, abs=0.05)
    starts = [s["start"] for s in d["shots"]]
    assert len(starts) == 5
    for got, want in zip(starts[1:], [1.7, 4.0, 5.1, 8.0]):
        assert abs(got - want) <= FRAME + 1e-6
    for k in ("motion", "brightness", "warmth"):
        assert 0.0 <= d[k] <= 1.0


def test_describe_one_take_is_one_shot():
    d = describe(CLIPS[1])
    assert (d["width"], d["height"]) == (1080, 1920)
    assert len(d["shots"]) == 1
    assert d["shots"][0]["start"] == 0.0 and d["shots"][0]["end"] == pytest.approx(10.0, abs=0.05)


def test_describe_short_three_shots_and_fast():
    t = time.perf_counter()
    d = describe(to_abs(CLIPS[2]).as_posix() + "")  # absolute path works too
    assert len(d["shots"]) == 3
    t0 = time.perf_counter()
    import sync.clipinfo as ci

    ci._cache.clear()
    describe(CLIPS[0])
    assert time.perf_counter() - t0 < 2.0
    assert time.perf_counter() - t < 4.0


def test_describe_honours_rotation(tmp_path):
    rot = tmp_path / "rot.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", "90", "-i", str(to_abs(CLIPS[0])),
                    "-c", "copy", str(rot)], check=True)
    d = describe(rot)
    assert (d["width"], d["height"]) == (1080, 1920)
    assert len(d["shots"]) == 5


# -------------------------------------------------------------------------------------------------- render
@pytest.mark.parametrize("clip", CLIPS)
@pytest.mark.parametrize("song", SONGS)
def test_render_lands_cuts_on_beats(clip, song, tmp_path):
    d = describe(clip)
    cut = build_cut(song, d["duration"])
    assert cut["length"] <= d["duration"] + 1e-6
    out = tmp_path / f"{Path(clip).stem}_{song}.mp4"
    res = render({"job_id": f"t_{song}", "clip_path": clip, "cut": cut,
                  "output": {"width": 1080, "height": 1920, "fps": 30, "path": str(out)}})
    cuts = _check_output(res, cut, float(cut["length"]))
    if len(d["shots"]) >= 3:
        assert res["mode"] == "multishot"
    else:
        assert res["mode"] == "onetake"
        assert len(cuts) >= 2  # the one-take edit actually cuts
        pieces = [s["dst_end"] - s["dst_start"] for s in res["shots"]]
        assert min(pieces) >= 0.75
    assert res["elapsed_s"] < 8.0


def test_clip_shorter_than_cut_keeps_the_cut_length(tmp_path):
    from sync.tests.test_fill import _check_fill

    analysis = json.loads(to_abs("songs/demo-01/analysis.json").read_text())
    cut = build_cut("demo-01", 10.0)  # 9.6 s, four bars of 2.4 s
    assert cut["length"] > 6.5
    out = tmp_path / "short.mp4"
    res = render({"job_id": "t_short", "clip_path": CLIPS[2], "cut": cut, "output": {"path": str(out)}})
    assert res["duration"] == pytest.approx(float(cut["length"]), abs=FRAME)  # the whole cut, not whole bars
    assert (res.get("note") or "").startswith(f"clip is 6.50 s, shorter than the {float(cut['length']):.2f} s cut: ")
    assert "whole bars" not in res["note"]
    _check_fill(res, cut, out, min_piece=0.4)
    assert analysis["tempo_bpm"] == pytest.approx(100.0)


def test_rotated_hlg_is_upright_sdr(tmp_path):
    raw = tmp_path / "hlg_raw.mov"
    clip = tmp_path / "hlg_rot.mov"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=1280x720:rate=30,format=yuv420p10le", "-t", "6",
                    "-c:v", "libx265", "-preset", "ultrafast",
                    "-x265-params", "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc",
                    "-tag:v", "hvc1", "-color_primaries", "bt2020", "-color_trc", "arib-std-b67",
                    "-colorspace", "bt2020nc", str(raw)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", "90", "-i", str(raw), "-c", "copy",
                    str(clip)], check=True)
    d = describe(clip)
    assert (d["width"], d["height"]) == (720, 1280)
    cut = build_cut("demo-01", d["duration"])
    res = render({"job_id": "t_hlg", "clip_path": str(clip), "cut": cut,
                  "output": {"path": str(tmp_path / "hlg_out.mp4")}})
    _check_output(res, cut, float(cut["length"]))
    v = _video(ffprobe(tmp_path / "hlg_out.mp4"))
    assert v.get("color_transfer") == "bt709"
    assert res["pipeline"].split("/")[0] in ("vt", "sw")

    # upright: the first output frame matches ffmpeg's own auto-rotated source frame, not a turned one
    def gray(path: Path, t: float, extra: list[str]) -> np.ndarray:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1",
                              *extra, "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).astype(np.float32)

    s0 = res["shots"][0]["src_start"]
    out = gray(tmp_path / "hlg_out.mp4", 0.0, ["-vf", "scale=36:64,format=gray"])
    # the source frame cropped to 9:16 like the full framing (720x1280 is already 9:16)
    src = gray(clip, s0, ["-vf", "scale=36:64,format=gray"])
    assert np.abs(out - src).mean() < np.abs(out - src[::-1]).mean() / 3


def test_three_renders_at_once(tmp_path):
    clip = CLIPS[1]
    d = describe(clip)
    cuts = {s: build_cut(s, d["duration"]) for s in SONGS}
    t = time.perf_counter()
    with ThreadPoolExecutor(3) as ex:
        results = list(ex.map(lambda s: render({"job_id": f"par_{s}", "clip_path": clip, "cut": cuts[s],
                                                "output": {"path": str(tmp_path / f"par_{s}.mp4")}}), SONGS))
    wall = time.perf_counter() - t
    paths = set()
    for s, res in zip(SONGS, results):
        _check_output(res, cuts[s], float(cuts[s]["length"]))
        paths.add(res["video_path"])
    assert len(paths) == 3
    assert wall < 15.0
    print(f"three at once: wall {wall:.2f}s, each {[r['elapsed_s'] for r in results]}")


def test_failed_job_reports_error():
    res = render({"job_id": "t_missing", "clip_path": "clips/does_not_exist.mp4", "cut": build_cut("demo-01", 10)})
    assert res["status"] == "failed" and res["error"]


def test_cli(tmp_path):
    out = tmp_path / "cli.mp4"
    proc = subprocess.run([sys.executable, "-m", "sync.render", "--clip", "data/clips/test_onetake_portrait.mp4",
                           "--song", "demo-02", "--out", str(out)], cwd=REPO_ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    res = json.loads(proc.stdout)
    assert res["status"] == "done" and out.exists()
