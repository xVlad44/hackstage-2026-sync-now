"""sync/ tests for joining clips (sync.join) and the end card (sync.render). Every clip, song cut and card is made
here in a temporary folder; nothing under data/ is read.

Run: .venv/bin/python -m pytest sync -q
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

import sync.render as sr
from sync.clipinfo import describe, parts_sidecar
from sync.join import JoinError, join_clips
from sync.probe import probe
from sync.render import (CARD_DIM_ALPHA, RO_GLYPHS, _card_request, _glyphs_ok, card_fonts, draw_end_card,
                         render)
from sync.tests.verify import ffprobe, nearest

FRAME = 1 / 30
BRAND = "Băuturi Exemplu"
CREDIT = "Muzică: Inna, Cola Song (feat. J Balvin)"


# ------------------------------------------------------------------------------------------------ media
def _clip(path: Path, size=(640, 360), dur=2.0, src="testsrc2", audio=True, rotate=None, hdr=False,
          freq=440) -> Path:
    """A synthetic clip: a lavfi test picture, a sine tone, optional HLG and a display rotation."""
    w, h = size
    vsrc = f"{src}=size={w}x{h}:rate=30"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", vsrc + (",format=yuv420p10le" if hdr else "")]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000"]
    cmd += ["-t", f"{dur}"]
    if hdr:
        cmd += ["-c:v", "libx265", "-preset", "ultrafast",
                "-x265-params", "log-level=error:colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc",
                "-tag:v", "hvc1", "-color_primaries", "bt2020", "-color_trc", "arib-std-b67",
                "-colorspace", "bt2020nc"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "96k"]
    raw = path if rotate is None else path.with_name("raw_" + path.name)
    subprocess.run(cmd + [str(raw)], check=True)
    if rotate is not None:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-display_rotation", str(rotate), "-i", str(raw),
                        "-c", "copy", str(path)], check=True)
    return path


def _cut(tmp_path: Path, length=6.0, bpm=120.0) -> dict:
    """A CutSpec of a made-up song: a tone as the cut audio, beats every 60/bpm s, a downbeat every four."""
    wav = tmp_path / "cut.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000",
                    "-t", f"{length + 0.2}", "-ac", "2", str(wav)], check=True)
    beat = 60.0 / bpm
    beats = [round(k * beat, 4) for k in range(int(round(length / beat)))]
    return {"song_id": "test-song", "start": 0.0, "end": length, "length": length, "fade_in": 0.02,
            "fade_out": 0.3, "beats": beats, "downbeats": beats[::4], "audio_path": str(wav),
            "reason": "test"}


def _gray_frames(path: Path, w=36, h=64) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0",
                          "-vf", f"scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, np.uint8).astype(np.float32)
    return fr[: fr.size // (w * h) * w * h].reshape(-1, h, w)


def _audio(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "48000",
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def _streams(path: Path) -> tuple[dict, dict, dict]:
    info = ffprobe(path)
    v = [s for s in info["streams"] if s["codec_type"] == "video"]
    a = [s for s in info["streams"] if s["codec_type"] == "audio"]
    assert len(v) == 1 and len(a) == 1
    return info, v[0], a[0]


def _check_joined(out: Path, res: dict, size: tuple[int, int], lengths: list[float]):
    info, v, a = _streams(out)
    assert (res["width"], res["height"]) == size
    assert (int(v["width"]), int(v["height"])) == size
    assert v["codec_name"] == "h264" and v["pix_fmt"] == "yuv420p" and v["r_frame_rate"] == "30/1"
    assert v.get("sample_aspect_ratio", "1:1") in ("1:1", "0:1")
    assert v.get("color_transfer") == "bt709"
    assert probe(out)["rotation"] == 0  # rotation applied, none left in the file
    want = sum(lengths)
    assert res["duration"] == pytest.approx(want, abs=FRAME)
    assert float(v["duration"]) == pytest.approx(want, abs=FRAME)
    assert float(a["duration"]) == pytest.approx(want, abs=0.05)  # one sound track as long as the picture
    t = 0.0
    for part, ln in zip(res["parts"], lengths):
        assert part["start"] == pytest.approx(t, abs=1e-3)
        assert part["end"] == pytest.approx(t + ln, abs=FRAME)
        t = part["end"]
    assert res["parts"][-1]["end"] == pytest.approx(res["duration"], abs=1e-3)
    side = json.loads(parts_sidecar(out).read_text())
    assert side["parts"] == res["parts"] and side["size"] == out.stat().st_size


# --------------------------------------------------------------------------------------------------- join
def test_join_two_parts_takes_first_orientation(tmp_path):
    a = _clip(tmp_path / "a.mp4", (1280, 720), 2.0)
    b = _clip(tmp_path / "b.mp4", (720, 1280), 1.5, src="smptehdbars", freq=660)
    out = tmp_path / "joined.mp4"
    res = join_clips([a, b], out)
    assert set(res) == {"duration", "parts", "width", "height"}
    _check_joined(out, res, (1920, 1080), [2.0, 1.5])
    assert not list(tmp_path.glob(".*tmp*"))  # no temp file left behind


def test_join_three_parts_rotated_hdr_and_silent(tmp_path):
    a = _clip(tmp_path / "a.mp4", (1080, 1920), 2.0)
    # landscape storage turned a quarter by its rotation flag (a phone's portrait clip), and HLG
    b = _clip(tmp_path / "b.mov", (1280, 720), 2.0, src="testsrc2", rotate=90, hdr=True)
    c = _clip(tmp_path / "c.mp4", (640, 360), 1.5, src="testsrc2", audio=False, rotate=-90)  # turned the other way
    assert probe(b)["rotation"] in (90, 270) and probe(b)["hdr"]
    assert probe(c)["rotation"] in (90, 270) and probe(c)["rotation"] != probe(b)["rotation"]
    out = tmp_path / "joined.mp4"
    res = join_clips([a, b, c], out)
    _check_joined(out, res, (1080, 1920), [2.0, 2.0, 1.5])

    # the rotated parts are upright: each frame matches ffmpeg's own auto-rotated source frame (both fill 9:16)
    frames = _gray_frames(out)
    for part, t_out in ((b, 2.5), (c, 4.5)):
        got = frames[int(round(t_out * 30))]
        src = subprocess.run(["ffmpeg", "-v", "error", "-ss", "0.5", "-i", str(part), "-frames:v", "1",
                              "-vf", "scale=36:64:flags=area,format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, check=True).stdout
        src = np.frombuffer(src, np.uint8).astype(np.float32).reshape(64, 36)
        assert np.abs(got - src).mean() < np.abs(got - src[::-1, ::-1]).mean() / 2, part.name

    # sound: the tone in the first two parts, silence in the part that had none
    pcm = _audio(out)
    rms = lambda t0, t1: float(np.sqrt(np.mean(pcm[int(t0 * 48000):int(t1 * 48000)] ** 2)))  # noqa: E731
    assert rms(0.2, 1.8) > 0.05
    assert rms(4.2, 5.3) < 1e-3


def test_join_bad_parts_raise_with_index(tmp_path):
    good = _clip(tmp_path / "good.mp4", (320, 240), 1.0)
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"this is not a video" * 100)
    sound = tmp_path / "sound.m4a"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440", "-t", "1",
                    "-c:a", "aac", str(sound)], check=True)
    cases = [([good, junk, good], 1), ([sound, good], 0), ([good, good, tmp_path / "missing.mp4"], 2)]
    for paths, index in cases:
        with pytest.raises(JoinError) as e:
            join_clips(paths, tmp_path / "out.mp4")
        assert e.value.index == index
        assert e.value.reason and str(index + 1) in str(e.value)
    with pytest.raises(JoinError) as e:
        join_clips([good, sound], tmp_path / "out.mp4")
    assert e.value.index == 1 and "video" in e.value.reason
    with pytest.raises(ValueError):
        join_clips([good], tmp_path / "out.mp4")
    with pytest.raises(ValueError):
        join_clips([good] * 7, tmp_path / "out.mp4")
    assert not (tmp_path / "out.mp4").exists()


def test_join_analysis_reports_the_parts_as_shots(tmp_path):
    a = _clip(tmp_path / "a.mp4", (720, 1280), 2.0, src="testsrc2")
    b = _clip(tmp_path / "b.mp4", (1280, 720), 2.0, src="smptehdbars")
    c = _clip(tmp_path / "c.mp4", (720, 1280), 2.0, src="rgbtestsrc", audio=False)
    out = tmp_path / "three.mp4"
    res = join_clips([a, b, c], out)
    d = describe(out)
    assert len(d["shots"]) >= 3
    for p in res["parts"][1:]:
        assert nearest(p["start"], [s["start"] for s in d["shots"]]) <= 1e-3

    # the detector alone sees these joins too (a copy without the sidecar)
    bare = tmp_path / "bare.mp4"
    shutil.copy(out, bare)
    starts = [s["start"] for s in describe(bare)["shots"]]
    assert len(starts) >= 3
    for p in res["parts"][1:]:
        assert nearest(p["start"], starts) <= FRAME + 1e-6

    # two similar-looking parts (one take split in two files): invisible to the detector, kept by the sidecar
    whole = _clip(tmp_path / "whole.mp4", (720, 1280), 4.0)
    p1, p2 = tmp_path / "p1.mp4", tmp_path / "p2.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(whole), "-t", "2", "-c:v", "libx264", "-preset",
                    "ultrafast", "-c:a", "aac", str(p1)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "2", "-i", str(whole), "-c:v", "libx264", "-preset",
                    "ultrafast", "-c:a", "aac", str(p2)], check=True)
    same = tmp_path / "same.mp4"
    res2 = join_clips([p1, p2], same)
    shots = describe(same)["shots"]
    assert len(shots) == 2 and shots[1]["start"] == pytest.approx(res2["parts"][1]["start"], abs=1e-3)
    same_bare = tmp_path / "same_bare.mp4"
    shutil.copy(same, same_bare)
    assert len(describe(same_bare)["shots"]) == 1  # what the sidecar is for

    # a sidecar left over from another file at that path is ignored
    side = json.loads(parts_sidecar(same).read_text())
    parts_sidecar(same_bare).write_text(json.dumps({**side, "size": side["size"] + 1}))
    assert len(describe(same_bare)["shots"]) == 1


def test_render_of_a_join_keeps_the_parts_on_beats(tmp_path):
    a = _clip(tmp_path / "a.mp4", (720, 1280), 2.4, src="testsrc2")
    b = _clip(tmp_path / "b.mp4", (720, 1280), 2.4, src="smptehdbars")
    c = _clip(tmp_path / "c.mp4", (720, 1280), 2.4, src="rgbtestsrc")
    joined = tmp_path / "joined.mp4"
    join_clips([a, b, c], joined)
    cut = _cut(tmp_path, length=6.0)
    res = render({"job_id": "t_join", "clip_path": str(joined), "cut": cut,
                  "output": {"width": 540, "height": 960, "path": str(tmp_path / "r.mp4")}})
    assert res["status"] == "done", res["error"]
    assert res["mode"] == "multishot" and len(res["shots"]) == 3
    for s in res["shots"][1:]:
        assert nearest(s["dst_start"], cut["beats"]) <= FRAME + 1e-6


def test_join_three_1080p_parts_is_fast(tmp_path):
    parts = [_clip(tmp_path / f"p{i}.mp4", (1920, 1080) if i % 2 else (1080, 1920), 10.0, src=src)
             for i, src in enumerate(["testsrc2", "smptehdbars", "testsrc2"])]
    out = tmp_path / "joined.mp4"
    t = time.perf_counter()
    res = join_clips(parts, out)
    took = time.perf_counter() - t
    print(f"join of three 10 s 1080p parts: {took:.2f} s")
    _check_joined(out, res, (1080, 1920), [10.0, 10.0, 10.0])
    assert took < 15.0


def test_joins_in_parallel(tmp_path):
    a = _clip(tmp_path / "a.mp4", (640, 360), 1.0)
    b = _clip(tmp_path / "b.mp4", (360, 640), 1.2, src="smptehdbars")
    outs = [tmp_path / f"j{k}.mp4" for k in range(3)]
    with ThreadPoolExecutor(3) as ex:
        results = list(ex.map(lambda o: join_clips([a, b], o), outs))
    for o, r in zip(outs, results):
        _check_joined(o, r, (1920, 1080), [1.0, 1.2])


# ----------------------------------------------------------------------------------------------- end card
def _text_mask(img) -> np.ndarray:
    arr = np.asarray(img)
    return (arr[:, :, 3] > CARD_DIM_ALPHA + 20) & (arr[:, :, :3].min(axis=2) > 128)


def _bands(mask: np.ndarray) -> int:
    rows = mask.any(axis=1).astype(np.int8)
    return int(np.sum(np.diff(np.concatenate([[0], rows])) == 1))


def test_card_font_has_romanian_diacritics(monkeypatch):
    from PIL import ImageFont

    fonts = card_fonts([BRAND, CREDIT])
    assert fonts is not None, "no system font with Romanian diacritics"
    for p in fonts:
        assert _glyphs_ok(ImageFont.truetype(p, 48), RO_GLYPHS)
    # measured, not assumed: a font without the comma-below letters is refused
    no_ro = Path("/Library/Fonts/Arial Unicode.ttf")
    if no_ro.exists():
        assert not _glyphs_ok(ImageFont.truetype(str(no_ro), 48), "ș")
        monkeypatch.setenv("SYNC_NOW_CARD_FONT", str(no_ro))
        assert card_fonts([BRAND]) == fonts  # falls back to the list
    monkeypatch.setenv("SYNC_NOW_CARD_FONT", fonts[1])
    assert card_fonts([BRAND]) == (fonts[1], fonts[1])


def test_card_png_two_lines_with_diacritics():
    img = draw_end_card([BRAND, CREDIT], 1080, 1920)
    assert img.mode == "RGBA" and img.size == (1080, 1920)
    arr = np.asarray(img)
    assert tuple(arr[10, 10]) == (0, 0, 0, CARD_DIM_ALPHA)  # the dim layer: a third of the picture remains
    mask = _text_mask(img)
    ys, xs = np.nonzero(mask)
    assert xs.size > 2000
    margin = int(1080 * 0.09)
    assert xs.min() >= margin - 2 and xs.max() <= 1080 - margin + 2
    assert abs((xs.min() + xs.max()) / 2 - 540) < 12  # centred
    assert 0.35 * 1920 < ys.mean() < 0.6 * 1920
    assert _bands(mask) == 2  # brand and credit, each on one row
    # the brand is larger than the credit
    rows = np.nonzero(mask.any(axis=1))[0]
    gaps = np.nonzero(np.diff(rows) > 1)[0]
    brand_h = rows[gaps[0]] - rows[0]
    credit_h = rows[-1] - rows[gaps[0] + 1]
    assert brand_h > 1.4 * credit_h


def test_card_png_long_line_wraps_inside_margins():
    long = "Cafeneaua Exemplu de pe colțul străzii, cu prăjituri și cafea proaspătă în fiecare dimineață"
    for w, h in ((1080, 1920), (1920, 1080), (540, 960)):
        img = draw_end_card([long], w, h)
        mask = _text_mask(img)
        ys, xs = np.nonzero(mask)
        margin = int(w * 0.09)
        assert xs.min() >= margin - 2 and xs.max() <= w - margin + 2, (w, h)
        assert ys.min() > 0 and ys.max() < h - 1
        assert _bands(mask) >= 2  # wrapped onto more rows, nothing cut off
    one_word = "Supercalifragilisticexpialidocious" * 2
    mask = _text_mask(draw_end_card([one_word, CREDIT], 1080, 1920))
    xs = np.nonzero(mask)[1]
    assert xs.min() >= int(1080 * 0.09) - 2 and xs.max() <= 1080 - int(1080 * 0.09) + 2


def test_card_seconds_clamped():
    assert _card_request({}) is None
    assert _card_request({"end_card": None}) is None
    assert _card_request({"end_card": {"lines": [BRAND]}}) == ([BRAND], 1.6)
    assert _card_request({"end_card": {"lines": [BRAND], "seconds": 10}})[1] == 3.0
    assert _card_request({"end_card": {"lines": [BRAND], "seconds": 0.2}})[1] == 1.0
    assert _card_request({"end_card": {"lines": [BRAND], "seconds": "x"}})[1] == 1.6
    assert _card_request({"end_card": {"lines": [BRAND], "seconds": float("nan")}})[1] == 1.6
    assert _card_request({"end_card": {"lines": ["  ", BRAND, CREDIT, "extra"]}})[0] == [BRAND, CREDIT]


@pytest.fixture
def take(tmp_path):
    clip = _clip(tmp_path / "take.mp4", (1080, 1920), 6.5)
    return clip, _cut(tmp_path, length=6.0)


def _render(take, tmp_path, name, card=None, size=(1080, 1920)):
    clip, cut = take
    job = {"job_id": name, "clip_path": str(clip), "cut": cut,
           "output": {"width": size[0], "height": size[1], "fps": 30, "path": str(tmp_path / f"{name}.mp4")}}
    if card is not None:
        job["end_card"] = card
    res = render(job)
    assert res["status"] == "done", res["error"]
    return res, tmp_path / f"{name}.mp4"


def test_render_with_card_keeps_length_and_dims_the_end(take, tmp_path):
    plain, p_out = _render(take, tmp_path, "plain")
    carded, c_out = _render(take, tmp_path, "card", {"lines": [BRAND, CREDIT]})
    print(f"render 6 s 1080x1920 without card {plain['elapsed_s']} s, with card {carded['elapsed_s']} s")
    assert carded["end_card"] is True and plain["end_card"] is False
    assert carded["note"] is None
    assert carded["shots"] == plain["shots"] and carded["mode"] == plain["mode"]
    assert carded["duration"] == plain["duration"] == pytest.approx(6.0, abs=FRAME)
    _, pv, pa = _streams(p_out)
    _, cv, ca = _streams(c_out)
    assert pv["nb_frames"] == cv["nb_frames"] == "180"
    assert float(ca["duration"]) == pytest.approx(float(pa["duration"]), abs=1e-3)
    assert np.array_equal(_audio(c_out), _audio(p_out))  # the music is untouched
    fp, fc = _gray_frames(p_out), _gray_frames(c_out)
    top = slice(0, 14)  # above the text
    assert fc[-1][top].mean() < 0.45 * fp[-1][top].mean()  # the last frame is dimmed to about a third
    k0 = 180 - 48
    assert np.abs(fc[k0 - 2] - fp[k0 - 2]).mean() < 2.0  # before the card the picture is the same
    assert fc[k0 + 12][top].mean() < 0.45 * fp[k0 + 12][top].mean()  # faded in after a few frames
    assert not list(tmp_path.glob(".*card.png"))  # the PNG is cleaned up


def test_render_card_seconds_clamped_in_the_video(take, tmp_path):
    _, p_out = _render(take, tmp_path, "plain_s", size=(540, 960))
    res, c_out = _render(take, tmp_path, "long_s", {"lines": [BRAND], "seconds": 10}, size=(540, 960))
    assert res["end_card"] is True and res["duration"] == pytest.approx(6.0, abs=FRAME)
    fp, fc = _gray_frames(p_out), _gray_frames(c_out)
    k0 = 180 - 90  # clamped to 3.0 s
    assert np.abs(fc[k0 - 2] - fp[k0 - 2]).mean() < 2.0
    assert fc[k0 + 12][:14].mean() < 0.45 * fp[k0 + 12][:14].mean()


def test_job_without_card_renders_as_before(take, tmp_path, monkeypatch):
    calls = []
    real = sr.subprocess.run

    def spy(cmd, *a, **kw):
        calls.append(list(cmd))
        return real(cmd, *a, **kw)

    monkeypatch.setattr(sr.subprocess, "run", spy)
    res, _ = _render(take, tmp_path, "nocard", size=(540, 960))
    assert res["end_card"] is False and res["note"] is None
    ff = [c for c in calls if c[0] == "ffmpeg" and "-filter_complex" in c]
    assert len(ff) == 1
    cmd = ff[0]
    assert "-loop" not in cmd and cmd.count("-i") == 2
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "[card]" not in graph and "[vbase]" not in graph
    assert graph.endswith("[aout]") and "format=yuv420p[vout];[1:a]" in graph


def test_card_skipped_without_a_font(take, tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "CARD_FONTS", [])
    monkeypatch.setenv("SYNC_NOW_CARD_FONT", str(tmp_path / "no_such_font.ttf"))
    res, out = _render(take, tmp_path, "nofont", {"lines": [BRAND, CREDIT]}, size=(540, 960))
    assert res["end_card"] is False
    assert "end card skipped" in res["note"]
    assert res["duration"] == pytest.approx(6.0, abs=FRAME) and out.exists()
