"""The light copy of a montage (sync/lite.py): <name>.lite.mp4 beside the render, about 400 kbit/s. Synthetic media in
temporary folders; nothing under data/ is read.

Run: .venv/bin/python -m pytest sync -q
"""
from __future__ import annotations

import time

import pytest

import sync.probe
from sync.lite import lite_path, lite_size, make_lite
from sync.render import render
from sync.tests.test_join_card import BRAND, CREDIT, _clip, _cut, _streams

FRAME = 1 / 30


def test_lite_names_and_sizes(tmp_path):
    assert lite_path(tmp_path / "r_abc.mp4") == tmp_path / "r_abc.lite.mp4"
    assert lite_path("clips/c_1.mov").as_posix() == "clips/c_1.lite.mp4"
    assert lite_size(1080, 1920) == (432, 768)
    assert lite_size(1080, 1350) == (614, 768)
    assert lite_size(1080, 1080) == (768, 768)
    assert lite_size(1920, 1080) == (768, 432)
    assert lite_size(540, 640) == (540, 640)  # never upscaled


def test_render_writes_a_light_copy(tmp_path):
    clip = _clip(tmp_path / "take.mp4", (1080, 1920), 15.5)
    cut = _cut(tmp_path, length=15.0)
    out = tmp_path / "r_abc.mp4"
    res = render({"job_id": "r_abc", "clip_path": str(clip), "cut": cut, "output": {"path": str(out)},
                  "end_card": {"lines": [BRAND, CREDIT]}})
    assert res["status"] == "done", res["error"]
    lite = tmp_path / "r_abc.lite.mp4"
    assert lite.is_file() and lite.stat().st_mtime_ns >= out.stat().st_mtime_ns
    info, v, a = _streams(lite)
    _, fv, _ = _streams(out)
    assert (int(v["width"]), int(v["height"])) == (432, 768)
    assert v["codec_name"] == "h264" and v["profile"] == "Main" and v["pix_fmt"] == "yuv420p"
    assert v["r_frame_rate"] == fv["r_frame_rate"] == "30/1"
    assert a["codec_name"] == "aac" and a["sample_rate"] == "44100" and int(a["channels"]) == 2
    assert float(v["duration"]) == pytest.approx(float(fv["duration"]), abs=FRAME + 1e-6)
    kbps = lite.stat().st_size * 8 / float(info["format"]["duration"]) / 1000
    full_kbps = out.stat().st_size * 8 / float(info["format"]["duration"]) / 1000
    assert kbps < 500
    head = lite.read_bytes()[:200_000]
    assert 0 <= head.find(b"moov") < head.find(b"mdat") or head.find(b"mdat") == -1  # faststart: index first
    t = time.perf_counter()
    assert make_lite(out) == lite  # the pass on its own, timed
    took = time.perf_counter() - t
    print(f"light copy of a 15 s 1080x1920 montage: {lite.stat().st_size / 1e6:.2f} MB, {kbps:.0f} kbit/s "
          f"(full {out.stat().st_size / 1e6:.2f} MB, {full_kbps:.0f} kbit/s); pass {took:.2f} s")
    assert took < 10.0


def test_failed_light_pass_leaves_the_render_done(tmp_path, monkeypatch):
    clip = _clip(tmp_path / "take.mp4", (720, 1280), 4.3)
    cut = _cut(tmp_path, length=4.0)
    out = tmp_path / "r_fail.mp4"
    stale = tmp_path / "r_fail.lite.mp4"
    stale.write_bytes(b"an older light copy")

    def broken(path):
        raise RuntimeError("probe failed on purpose")

    monkeypatch.setattr(sync.probe, "probe", broken)  # only the light pass looks it up at call time
    res = render({"job_id": "r_fail", "clip_path": str(clip), "cut": cut,
                  "output": {"width": 540, "height": 960, "path": str(out)}})
    assert res["status"] == "done" and res["error"] is None and out.is_file()
    assert not stale.exists()  # no light copy, and no older one left behind: the API's address is null
    assert not list(tmp_path.glob(".*tmp*"))
    monkeypatch.undo()
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video" * 50)
    assert make_lite(junk) is None and not lite_path(junk).exists()


def test_light_copy_of_a_rotated_hdr_phone_clip(tmp_path):
    import subprocess

    import numpy as np

    clip = _clip(tmp_path / "c_phone.mov", (1280, 720), 3.0, rotate=90, hdr=True)
    lite = make_lite(clip, tmp_path / "lite" / "c_phone.lite.mp4")
    assert lite == tmp_path / "lite" / "c_phone.lite.mp4" and lite.is_file()
    _, v, a = _streams(lite)
    assert (int(v["width"]), int(v["height"])) == (432, 768)  # upright, the longer side 768
    assert v.get("color_transfer") == "bt709" and v["pix_fmt"] == "yuv420p"
    assert float(v["duration"]) == pytest.approx(3.0, abs=FRAME + 1e-6)

    def gray(path, extra):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1.0", "-i", str(path), "-frames:v", "1", *extra,
                              "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).astype(np.float32).reshape(64, 36)

    got = gray(lite, ["-vf", "scale=36:64,format=gray"])
    src = gray(clip, ["-vf", "scale=36:64,format=gray"])  # ffmpeg's own upright frame
    assert np.abs(got - src).mean() < np.abs(got - src[::-1, ::-1]).mean() / 2
