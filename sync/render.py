"""Render a clip against a musical cut: every picture cut lands on a beat of the cut.

`render(job)` takes a RenderJob request (CONTRACTS section 3) and returns the result. It is blocking and
thread-safe: no module state, unique temp names, the output is written to a temp file and moved into place.

How the picture is made (one ffmpeg run):
  normalise   rotation by hand (-noautorotate + transpose), HDR (HLG/PQ) to SDR bt709 on the GPU via scale_vt,
              timestamps from zero, a 30 fps grid
  edit        `select` keeps the source frames of each piece, `setpts` moves them to their place on the output
              timeline (a piecewise-linear map, exact integer ticks), `fps=30:round=down` fills the grid
  framing     a centre crop that fills 1080x1920; one-take edits alternate full and ~115% punch-in framings
              (two crops of the same stream, overlaid for the punched pieces)
  end card    optional (`job["end_card"]`): over the last 1.0 to 3.0 s the picture is dimmed to about a third and
              the brand and the song's credit stand on it; a PNG drawn by Pillow, laid on with `overlay`, alpha
              faded in. The length and the music do not change. The result says `"end_card": true | false`.
  encode      h264_videotoolbox (libx264 veryfast as fallback), yuv420p, AAC 160 kb/s, +faststart

sync/join.py uses the same normalise helpers and encoders to join several clips into one source clip.

The edit decision list:
  three or more shots  keep their order, move each shot change onto a beat (downbeats preferred) by trimming
                       shot tails, or slowing a shot down to 0.8x when it is too short for its slot
  fewer than three     cut on the beat grid (every two beats, at least ~0.8 s; first and last bar held when the
                       cut has three or more bars), alternate full and punched framing with small shifts of the
                       crop centre, and draw the pieces from the liveliest parts of the take in their order
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import numpy as np

from common.paths import data_dir, to_abs, to_rel
from sync.clipinfo import analyze
from sync.probe import resolve

FPS = 30
TICKS = 90000  # setpts runs on a 1/90000 time base so every output frame time is an exact integer
PUNCH = 1.15
MIN_PIECE = 0.8  # one-take pieces are never shorter than this (seconds)
MIN_SHOT_PIECE = 0.4  # multi-shot pieces
SPEED_MIN, SPEED_MAX = 0.8, 1.25
GUARD = 1  # frames kept away from a detected shot change, so no stray frame of the neighbour shot shows
SHIFTS = [(0.0, -0.35), (0.4, 0.15), (-0.4, 0.2), (0.25, -0.3), (-0.3, -0.1)]  # punched crop-centre offsets


# --------------------------------------------------------------------------------------------- cut helpers
def _cut_length(cut: dict) -> float:
    if cut.get("length"):
        return float(cut["length"])
    return float(cut["end"]) - float(cut["start"])


def _beat_period(beats: list[float]) -> float:
    if len(beats) >= 2:
        return float(np.median(np.diff(beats)))
    return 0.5


def _bar_period(cut: dict) -> float:
    db = sorted(float(x) for x in cut.get("downbeats") or [])
    if len(db) >= 2:
        return float(np.median(np.diff(db)))
    return 4 * _beat_period(sorted(float(x) for x in cut.get("beats") or []))


def _fit_length(cut: dict, clip_dur: float) -> tuple[float, str | None]:
    """The output length: the cut's length, or the most whole bars that fit when the clip is shorter."""
    length = _cut_length(cut)
    if clip_dur + 0.5 / FPS >= length:
        return length, None
    bar = _bar_period(cut)
    bounds = sorted({float(d) for d in cut.get("downbeats") or [] if 0 < float(d) <= length} | {length})
    if not bounds:
        bounds = [k * bar for k in range(1, int(length / bar) + 1)]
    fit = [b for b in bounds if b <= clip_dur + 0.5 / FPS]
    if not fit:
        raise ValueError(f"clip is {clip_dur:.2f} s, shorter than one bar ({bar:.2f} s) of the cut")
    new_len = max(fit)
    bars = int(round(new_len / bar)) if bar > 0 else 0
    note = (f"clip is {clip_dur:.2f} s, shorter than the {length:.2f} s cut: "
            f"used {bars} whole bars ({new_len:.2f} s)")
    return new_len, note


# ------------------------------------------------------------------------------------------- edit planning
def _piece_bounds_onetake(cut: dict, length: float) -> list[float]:
    """Output cut times (seconds, from 0 to length) on the beat grid, each piece at least MIN_PIECE long."""
    beats = sorted(float(b) for b in cut.get("beats") or [] if -1e-6 <= float(b) < length)
    downs = sorted(float(d) for d in cut.get("downbeats") or [] if -1e-6 <= float(d) < length)
    if len(beats) < 2:
        n = max(1, int(length // 1.2))
        return [length * k / n for k in range(n + 1)]
    period = _beat_period(beats)
    bar = _bar_period(cut)
    per_bar = max(1, int(round(bar / period)))
    step = 2
    while step * period < MIN_PIECE and step < 4 * per_bar:
        step *= 2
    # index of the first downbeat in the beat list: count steps from there so cuts sit on downbeats/half-bars
    first_down = downs[0] if downs else beats[0]
    i0 = int(np.argmin([abs(b - first_down) for b in beats]))
    cands = [b for i, b in enumerate(beats) if (i - i0) % step == 0 and b > 1e-3]
    n_bars = length / bar if bar > 0 else 0
    if n_bars >= 2.9 and step < per_bar:
        # hold the first and the last bar: an establishing piece and a resolve
        cands = [c for c in cands if c >= bar - 1e-3 and c <= length - bar + 1e-3]
    bounds = [0.0]
    for c in cands:
        if c - bounds[-1] >= MIN_PIECE - 1e-3 and length - c >= MIN_PIECE - 1e-3:
            bounds.append(c)
    bounds.append(length)
    return bounds


def _to_frames(bounds: list[float]) -> list[int]:
    fr = [int(round(b * FPS)) for b in bounds]
    out = [fr[0]]
    for f in fr[1:]:
        if f > out[-1]:
            out.append(f)
    return out


def _shot_ranges(shots: list[dict], n_src: int) -> list[tuple[int, int]]:
    """Usable source frame ranges per shot, [a, b) on the 30 fps grid, with a guard frame at inner cuts."""
    out = []
    for k, s in enumerate(shots):
        a = int(round(float(s["start"]) * FPS))
        b = min(n_src, int(round(float(s["end"]) * FPS)))
        if k > 0:
            a += GUARD
        if k < len(shots) - 1:
            b -= GUARD
        if b > a:
            out.append((a, b))
    return out


def _place_windows(sizes: list[int], ranges: list[tuple[int, int]], motion: np.ndarray) -> list[int] | None:
    """Source start frame per piece, in order, not overlapping, each inside one shot, most motion in total."""
    n_src = len(motion)
    m = len(sizes)
    pref = np.concatenate([[0.0], np.cumsum(motion)])
    valid_any = np.zeros(n_src + 1, dtype=bool)
    shot_end = np.full(n_src + 1, -1, dtype=np.int64)
    for a, b in ranges:
        shot_end[a:b] = b
        valid_any[a:b] = True
    neg = -1e18
    best = np.full((m, n_src + 1), neg)
    back = np.zeros((m, n_src + 1), dtype=np.int64)
    pos = np.arange(n_src + 1)
    for j, f in enumerate(sizes):
        ends = pos + f
        ok = valid_any & (ends <= shot_end) & (ends <= n_src)
        score = np.full(n_src + 1, neg)
        idx = np.nonzero(ok)[0]
        score[idx] = pref[idx + f] - pref[idx]
        if j == 0:
            best[0] = np.where(ok, score, neg)
            continue
        prev = best[j - 1]
        # running max of prev over q, then shift by the previous piece's size: q + sizes[j-1] <= p
        run = np.maximum.accumulate(prev)
        arg = np.zeros(n_src + 1, dtype=np.int64)
        cur, cur_i = neg, 0
        for q in range(n_src + 1):
            if prev[q] > cur:
                cur, cur_i = prev[q], q
            arg[q] = cur_i
        f_prev = sizes[j - 1]
        lim = pos - f_prev
        has = lim >= 0
        cand = np.full(n_src + 1, neg)
        cand[has] = run[lim[has]]
        best[j] = np.where(ok & (cand > neg / 2), score + cand, neg)
        back[j, has] = arg[lim[has]]
    last = int(np.argmax(best[m - 1]))
    if best[m - 1, last] <= neg / 2:
        return None
    starts = [0] * m
    starts[m - 1] = last
    for j in range(m - 1, 0, -1):
        starts[j - 1] = int(back[j, starts[j]])
    return starts


def _plan_onetake(cut: dict, length: float, desc: dict, motion: np.ndarray) -> list[dict]:
    frames = _to_frames(_piece_bounds_onetake(cut, length))
    sizes = [b - a for a, b in zip(frames[:-1], frames[1:])]
    n_src = len(motion)
    ranges = _shot_ranges(desc["shots"], n_src)
    mot = motion.astype(np.float64)
    if mot.size:
        mot = mot / (np.percentile(mot, 95) + 1e-6)
        mot = np.clip(mot, 0, 1.5) + 0.05  # a little credit for any footage, so still takes spread out evenly
    speed = 1.0
    starts = _place_windows(sizes, ranges, mot)
    if starts is None:  # not enough footage inside the shots at normal speed: slow down to 0.8x at most
        speed = SPEED_MIN
        src_sizes = [max(1, int(math.ceil(s * speed))) for s in sizes]
        starts = _place_windows(src_sizes, ranges, mot)
        if starts is None:
            raise ValueError("not enough footage in the clip for the cut")
    pieces = []
    k_punch = 0
    for j, (f0, f1) in enumerate(zip(frames[:-1], frames[1:])):
        src_len = max(1, int(math.ceil((f1 - f0) * speed)))
        punched = j % 2 == 1
        dx, dy = (0.0, 0.0)
        if punched:
            dx, dy = SHIFTS[k_punch % len(SHIFTS)]
            k_punch += 1
        pieces.append({"src0": starts[j], "src1": starts[j] + src_len, "dst0": f0, "dst1": f1,
                       "zoom": PUNCH if punched else 1.0, "dx": dx, "dy": dy})
    return pieces


def _plan_multishot(cut: dict, length: float, desc: dict, n_src: int) -> list[dict] | None:
    """Shots in order, each shot change moved onto a beat. None when no plan fits (caller falls back)."""
    ranges = _shot_ranges(desc["shots"], n_src)
    if len(ranges) < 2:
        return None
    beats = sorted({float(b) for b in cut.get("beats") or [] if 0.0 < float(b) < length - 1e-3})
    downs = {int(round(float(d) * FPS)) for d in cut.get("downbeats") or []}
    grid = _to_frames([0.0] + beats + [length])
    N = grid[-1]
    m = len(grid) - 1
    lens = [(b - a) for a, b in ranges]
    total = float(sum(lens))
    ideal = [ln * N / total for ln in lens]
    INF = float("inf")
    n = len(ranges)
    # dp[k][i]: best cost with the first k shots handled and the output filled up to grid[i]
    dp = [[INF] * (m + 1) for _ in range(n + 1)]
    bk: list[list[tuple | None]] = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    min_f = int(round(MIN_SHOT_PIECE * FPS))
    for k in range(n):
        for i in range(m + 1):
            c0 = dp[k][i]
            if c0 == INF:
                continue
            # drop this shot (only when it cannot be placed well)
            skip = c0 + 4.0
            if skip < dp[k + 1][i]:
                dp[k + 1][i], bk[k + 1][i] = skip, (i, None)
            for j in range(i + 1, m + 1):
                d = grid[j] - grid[i]
                if d < min_f:
                    continue
                if d > lens[k] / SPEED_MIN + 1e-9:
                    break
                cost = c0 + ((d - ideal[k]) / ideal[k]) ** 2
                if j < m and grid[j] not in downs:
                    cost += 0.35
                if cost < dp[k + 1][j]:
                    dp[k + 1][j], bk[k + 1][j] = cost, (i, j)
    if dp[n][m] == INF:
        return None
    # walk back
    used: list[tuple[int, int, int]] = []  # (shot index, grid i, grid j)
    k, i = n, m
    while k > 0:
        prev_i, j = bk[k][i]
        if j is not None:
            used.append((k - 1, prev_i, j))
        i = prev_i
        k -= 1
    used.reverse()
    if len(used) < 2:
        return None
    pieces = []
    for k, gi, gj in used:
        a, b = ranges[k]
        d = grid[gj] - grid[gi]
        if d <= b - a:
            src0, src1 = a, a + d  # trim the tail, normal speed
        else:
            src0, src1 = a, b  # slow down, at most to 0.8x
        pieces.append({"src0": src0, "src1": src1, "dst0": grid[gi], "dst1": grid[gj], "zoom": 1.0,
                       "dx": 0.0, "dy": 0.0})
    return pieces


# ----------------------------------------------------------------------------------------------- filters
def _even(x: float) -> int:
    return max(2, int(round(x / 2.0)) * 2)


def _nested_if(cases: list[tuple[str, str]], default: str) -> str:
    expr = default
    for cond, val in reversed(cases):
        expr = f"if({cond},{val},{expr})"
    return expr


def _hdr_modes(hdr: bool) -> list[str]:
    """The HDR paths to try in order: on the GPU first, then in software; SDR needs none."""
    return ["vt", "sw"] if hdr else ["none"]


def _hw_input_args(hdr_mode: str) -> list[str]:
    """Decoder options for one input; "vt" keeps the frames on the GPU for scale_vt."""
    if hdr_mode == "vt":
        return ["-hwaccel", "videotoolbox", "-hwaccel_output_format", "videotoolbox_vld"]
    return ["-hwaccel", "videotoolbox"]


def _normalise_steps(info: dict, rw: int, rh: int, hdr_mode: str) -> list[str]:
    """Filter steps that scale a source to rw x rh (raw, unrotated orientation), bring HDR to SDR bt709 and then
    turn it upright by hand. The input must be opened with -noautorotate and `_hw_input_args(hdr_mode)`."""
    rot = info["rotation"]
    chain = []
    if hdr_mode == "vt":
        chain.append(f"scale_vt=w={rw}:h={rh}:color_matrix=bt709:color_primaries=bt709:color_transfer=bt709")
        chain.append("hwdownload")
        chain.append("format=p010le")
    elif hdr_mode == "sw":
        chain.append("format=yuv420p10le")
        chain.append("colorspace=all=bt709:iall=bt2020:itrc=bt2020-10:fast=1:format=yuv420p")
        if (rw, rh) != (info["raw_width"], info["raw_height"]):
            chain.append(f"scale={rw}:{rh}:flags=bicubic")
    else:
        if (rw, rh) != (info["raw_width"], info["raw_height"]):
            chain.append(f"scale={rw}:{rh}:flags=bicubic")
    if rot == 270:  # ffprobe -90: shown turned a quarter clockwise
        chain.append("transpose=clock")
    elif rot == 90:
        chain.append("transpose=cclock")
    elif rot == 180:
        chain.append("hflip,vflip")
    return chain


def _video_graph(pieces: list[dict], info: dict, out_w: int, out_h: int, n_out: int, hdr_mode: str) -> str:
    """The filter chain from [0:v] to [vout]."""
    rot = info["rotation"]
    W, H = info["width"], info["height"]
    # pre-scale so the punched framing is about native output resolution; never upscale here
    cover = max(out_w / W, out_h / H)
    s = min(1.0, cover * PUNCH)
    sw, sh = _even(W * s), _even(H * s)
    # sizes in the raw (unrotated) orientation, for the scaler that runs before the transpose
    rw, rh = (sh, sw) if rot in (90, 270) else (sw, sh)

    chain = _normalise_steps(info, rw, rh, hdr_mode)
    chain.append("setpts=PTS-STARTPTS")
    chain.append(f"fps={FPS}")
    sel = "+".join(f"between(n,{p['src0']},{p['src1'] - 1})" for p in pieces)
    chain.append(f"select='{sel}'")
    chain.append(f"settb=1/{TICKS}")
    step = TICKS // FPS
    cases = []
    for p in pieces:
        span_src = p["src1"] - p["src0"]
        span_dst = p["dst1"] - p["dst0"]
        ratio = span_dst / span_src  # output frames per source frame (1/speed)
        cond = f"between(PTS,{p['src0'] * step},{(p['src1'] - 1) * step})"
        val = f"{p['dst0'] * step}+(PTS-{p['src0'] * step})*{ratio:.6f}"
        cases.append((cond, val))
    chain.append(f"setpts='floor({_nested_if(cases, 'PTS')}+0.5)'")
    chain.append(f"fps={FPS}:round=down")
    chain.append(f"tpad=stop_mode=clone:stop=3")
    chain.append(f"trim=end_frame={n_out}")
    chain.append("setsar=1")

    # framing: full crop and punched crop in the pre-scaled frame
    if sw / sh > out_w / out_h:
        cw, ch = _even(sh * out_w / out_h), sh
    else:
        cw, ch = sw, _even(sw * out_h / out_w)
    cw, ch = min(cw, sw), min(ch, sh)
    full = f"crop={cw}:{ch}:{(sw - cw) // 2}:{(sh - ch) // 2},scale={out_w}:{out_h}:flags=bicubic"
    punched = [p for p in pieces if p["zoom"] > 1.0]
    base = ",".join(chain)
    if not punched:
        return f"[0:v]{base},{full},format=yuv420p[vout]"
    zw, zh = _even(cw / PUNCH), _even(ch / PUNCH)
    xs, ys = [], []
    for p in punched:
        x = (sw - zw) / 2 + p["dx"] * (cw - zw) / 2
        y = (sh - zh) / 2 + p["dy"] * (ch - zh) / 2
        x = int(min(max(0, x), sw - zw))
        y = int(min(max(0, y), sh - zh))
        cond = f"between(n,{p['dst0']},{p['dst1'] - 1})"
        xs.append((cond, str(x)))
        ys.append((cond, str(y)))
    xe = _nested_if(xs, str((sw - zw) // 2))
    ye = _nested_if(ys, str((sh - zh) // 2))
    enable = "+".join(f"between(n,{p['dst0']},{p['dst1'] - 1})" for p in punched)
    return (
        f"[0:v]{base},split=2[va][vb];"
        f"[va]{full}[vfull];"
        f"[vb]crop={zw}:{zh}:x='{xe}':y='{ye}',scale={out_w}:{out_h}:flags=bicubic[vzoom];"
        f"[vfull][vzoom]overlay=0:0:enable='{enable}':eof_action=pass,format=yuv420p[vout]"
    )


def _audio_input(cut: dict, length: float) -> tuple[list[str], str, str | None]:
    """ffmpeg input args for the cut's audio, the audio filter chain, and a note."""
    note = None
    audio_path = cut.get("audio_path")
    if not audio_path:
        try:
            from cutter.cut import render_cut  # another builder's module; imported late on purpose

            cut2 = render_cut(dict(cut))
            audio_path = cut2.get("audio_path")
        except Exception as exc:  # noqa: BLE001 - fall back to cutting from the master ourselves
            note = f"audio cut from the master by sync ({type(exc).__name__})"
            audio_path = None
    fade_in = float(cut.get("fade_in") or 0.0)
    fade_out = float(cut.get("fade_out") or 0.0)
    full_len = _cut_length(cut)
    if audio_path and to_abs(audio_path).exists():
        args = ["-i", str(to_abs(audio_path))]
        af = [f"atrim=0:{length:.6f}", "asetpts=PTS-STARTPTS"]
        if length < full_len - 1e-3 and fade_out > 0:  # we shortened it: fade out at the new end
            af.append(f"afade=t=out:st={max(0.0, length - fade_out):.6f}:d={fade_out:.6f}")
        return args, ",".join(af), note
    # cut from the song's master directly
    song_id = cut.get("song_id")
    master = None
    ana = to_abs(f"songs/{song_id}/analysis.json")
    if ana.exists():
        a = json.loads(ana.read_text())
        if a.get("audio_path"):
            master = to_abs(a["audio_path"])
    if master is None or not master.exists():
        master = to_abs(f"songs/{song_id}/master.wav")
    if not master.exists():
        raise FileNotFoundError(f"no audio for song {song_id}")
    args = ["-ss", f"{float(cut['start']):.6f}", "-t", f"{length + 0.1:.6f}", "-i", str(master)]
    af = [f"atrim=0:{length:.6f}", "asetpts=PTS-STARTPTS"]
    if fade_in > 0:
        af.append(f"afade=t=in:st=0:d={fade_in:.6f}")
    if fade_out > 0:
        af.append(f"afade=t=out:st={max(0.0, length - fade_out):.6f}:d={fade_out:.6f}")
    return args, ",".join(af), note


def _encoders(intermediate: bool = False) -> list[list[str]]:
    """h264_videotoolbox first, libx264 as the fallback. `intermediate` (a joined source that is rendered again)
    spends more bits so the second encode starts from a clean picture."""
    if intermediate:
        vt = ["-c:v", "h264_videotoolbox", "-b:v", "14M", "-maxrate", "20M", "-bufsize", "28M",
              "-profile:v", "high", "-allow_sw", "1"]
        x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-profile:v", "high"]
        return [vt, x264]
    vt = ["-c:v", "h264_videotoolbox", "-b:v", "6M", "-maxrate", "9M", "-bufsize", "12M",
          "-profile:v", "high", "-allow_sw", "1"]
    x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high"]
    return [vt, x264]


# ---------------------------------------------------------------------------------------------- end card
# The card lies over the last seconds of the montage: the picture dimmed to about a third, the brand large and the
# song's credit smaller, white, centred. ffmpeg here has no drawtext, so Pillow draws a transparent PNG at the output
# size and `overlay` lays it on, its alpha faded in. Nothing is appended: the length and the music stay as they are.
CARD_SECONDS, CARD_MIN, CARD_MAX = 1.6, 1.0, 3.0
CARD_DIM_ALPHA = 170  # black at 170/255 over the picture keeps a third of its brightness
CARD_FADE_FRAMES = 8
RO_GLYPHS = "ăâîșțĂÂÎȘȚ"
_FONT_DIRS_LINUX = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "/usr/share/fonts/TTF"]
CARD_FONTS: list[tuple[str, str]] = [  # (brand, credit); the first that exists and draws Romanian wins
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"),
    ("/Library/Fonts/Arial Bold.ttf", "/Library/Fonts/Arial.ttf"),
    ("/System/Library/Fonts/SFNS.ttf", "/System/Library/Fonts/SFNS.ttf"),
    *[(f"{d}/DejaVuSans-Bold.ttf", f"{d}/DejaVuSans.ttf") for d in _FONT_DIRS_LINUX],
    ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
     "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    ("/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
     "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
    ("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
    ("/usr/share/fonts/noto/NotoSans-Bold.ttf", "/usr/share/fonts/noto/NotoSans-Regular.ttf"),
]


def _card_request(job: dict) -> tuple[list[str], float] | None:
    """The job's end card as (one or two lines, seconds clamped to 1.0..3.0), or None when it asks for none."""
    spec = job.get("end_card")
    if not isinstance(spec, dict):
        return None
    raw = spec.get("lines")
    if isinstance(raw, str):
        raw = [raw]
    lines = [" ".join(str(x).split()) for x in (raw or []) if x is not None]
    lines = [x for x in lines if x][:2]
    try:
        seconds = float(spec.get("seconds") if spec.get("seconds") is not None else CARD_SECONDS)
    except (TypeError, ValueError):
        seconds = CARD_SECONDS
    if not math.isfinite(seconds):
        seconds = CARD_SECONDS
    return lines, min(CARD_MAX, max(CARD_MIN, seconds))


def _glyphs_ok(font, text: str) -> bool:
    """Every visible character of `text` is drawn by the font itself: measured against its missing-glyph box."""
    missing = font.getmask("\U0010FFFD")
    missing_key = (missing.size, bytes(missing))
    for ch in sorted(set(text)):
        if ch.isspace():
            continue
        m = font.getmask(ch)
        if m.size[0] * m.size[1] == 0 or (m.size, bytes(m)) == missing_key or not any(bytes(m)):
            return False
    # the comma below of ș and ț: the glyph must reach below the plain letter's baseline
    if "ș" in text and font.getbbox("ș")[3] <= font.getbbox("s")[3]:
        return False
    return True


def card_fonts(lines: list[str] | None = None) -> tuple[str, str] | None:
    """(brand font, credit font) paths: $SYNC_NOW_CARD_FONT when it is usable, else the first system font that
    draws Romanian diacritics (and every character of `lines`). None when there is none."""
    try:
        from PIL import ImageFont
    except ImportError:
        return None
    need = RO_GLYPHS + "".join(lines or [])
    env = os.environ.get("SYNC_NOW_CARD_FONT")
    cands = ([(env, env)] if env else []) + CARD_FONTS
    for bold, regular in cands:
        if not Path(bold).is_file():
            continue
        if not Path(regular).is_file():
            regular = bold
        try:
            if all(_glyphs_ok(ImageFont.truetype(p, 48), need) for p in {bold, regular}):
                return bold, regular
        except OSError:
            continue
    return None


def _wrap(text: str, font, max_w: float) -> tuple[list[str], bool]:
    """Greedy word wrap; a word wider than the row is broken by characters (second value True)."""
    rows: list[str] = []
    cur = ""
    broke = False
    for word in text.split():
        trial = f"{cur} {word}" if cur else word
        if font.getlength(trial) <= max_w:
            cur = trial
            continue
        if cur:
            rows.append(cur)
            cur = ""
        while font.getlength(word) > max_w and len(word) > 1:
            k = len(word) - 1
            while k > 1 and font.getlength(word[:k]) > max_w:
                k -= 1
            rows.append(word[:k])
            word = word[k:]
            broke = True
        cur = word
    if cur:
        rows.append(cur)
    if len(rows) == 2 and not broke:  # balance two rows: the split that makes the wider row narrowest
        words = text.split()
        best = None
        for i in range(1, len(words)):
            a, b = " ".join(words[:i]), " ".join(words[i:])
            wa, wb = font.getlength(a), font.getlength(b)
            if max(wa, wb) <= max_w and (best is None or max(wa, wb) < best[0]):
                best = (max(wa, wb), [a, b])
        if best:
            rows = best[1]
    return rows, broke


def _fit_line(text: str, path: str, size: int, min_size: int, max_w: float):
    """The largest font size from `size` down that sets `text` in at most two rows without breaking a word."""
    from PIL import ImageFont

    s = size
    while True:
        font = ImageFont.truetype(path, s)
        rows, broke = _wrap(text, font, max_w)
        if (len(rows) <= 2 and not broke) or s <= min_size:
            return font, rows
        s = max(min_size, int(s * 0.92))


def draw_end_card(lines: list[str], width: int, height: int, fonts: tuple[str, str] | None = None):
    """The card as an RGBA Pillow image at the output size: black at CARD_DIM_ALPHA over the whole frame, the first
    line large (the brand), the second smaller (the credit), white, centred, wrapped inside the side margins.
    None when no usable font exists."""
    from PIL import Image, ImageDraw

    fonts = fonts or card_fonts(lines)
    if fonts is None:
        return None
    unit = min(width, height)
    margin = int(round(width * 0.09))
    max_w = width - 2 * margin
    specs = [(fonts[0], int(unit * 0.085), int(unit * 0.05))]  # brand
    if len(lines) > 1:
        specs.append((fonts[1], int(unit * 0.040), int(unit * 0.028)))  # credit
    blocks = []
    for text, (path, size, min_size) in zip(lines, specs):
        font, rows = _fit_line(text, path, size, min_size, max_w)
        asc, desc = font.getmetrics()
        blocks.append((font, rows, int(round((asc + desc) * 1.08))))
    gap = int(unit * 0.045) if len(blocks) > 1 else 0
    total = sum(len(rows) * lh for _, rows, lh in blocks) + gap
    y = int(round(height * 0.48 - total / 2))
    text_layer = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    draw = ImageDraw.Draw(text_layer)
    for k, (font, rows, lh) in enumerate(blocks):
        for row in rows:
            draw.text((width / 2, y), row, font=font, fill=(255, 255, 255, 255), anchor="ma")
            y += lh
        if k == 0:
            y += gap
    card = Image.new("RGBA", (width, height), (0, 0, 0, CARD_DIM_ALPHA))
    return Image.alpha_composite(card, text_layer)


def _card_graph(graph: str, card_input: int, n_out: int, n_card: int) -> str:
    """Lay the card (input `card_input`, a looped PNG) over the last `n_card` frames of [vout]."""
    assert graph.endswith("[vout]")
    k0 = n_out - n_card
    fade = min(CARD_FADE_FRAMES, max(1, n_card - 1))
    return (
        f"{graph[:-len('[vout]')]}[vbase];"
        f"[{card_input}:v]format=rgba,trim=end_frame={n_card},fade=t=in:s=0:n={fade}:alpha=1,"
        f"settb=1/{FPS},setpts=N+{k0}[card];"
        f"[vbase][card]overlay=0:0:eof_action=pass,format=yuv420p[vout]"
    )


# ------------------------------------------------------------------------------------------------ render
def render(job: dict) -> dict:
    """A RenderJob request in, the result out (CONTRACTS section 3)."""
    t0 = time.perf_counter()
    job_id = str(job.get("job_id") or f"r_{uuid.uuid4().hex[:8]}")
    result = {"job_id": job_id, "status": "failed", "video_path": None, "duration": None, "shots": [],
              "elapsed_s": None, "error": None, "end_card": False}
    tmp = None
    card_png = None
    try:
        cut = job["cut"]
        output = job.get("output") or {}
        out_w = int(output.get("width") or 1080)
        out_h = int(output.get("height") or 1920)
        if int(output.get("fps") or FPS) != FPS:
            result["note"] = f"output fps fixed at {FPS}"
        clip = resolve(job["clip_path"])
        if not clip.exists():
            raise FileNotFoundError(f"clip not found: {job['clip_path']}")
        ana = analyze(clip)
        desc, info, motion = ana["describe"], ana["probe"], ana["motion_curve"]
        n_src = len(motion)
        clip_dur = min(desc["duration"], n_src / FPS) if n_src else desc["duration"]

        length, note = _fit_length(cut, clip_dur)
        n_out = int(round(length * FPS))
        pieces = None
        mode = "onetake"
        if len(desc["shots"]) >= 3:
            pieces = _plan_multishot(cut, length, desc, n_src)
            mode = "multishot" if pieces else "onetake"
        if pieces is None:
            pieces = _plan_onetake(cut, length, desc, motion)

        out_rel = output.get("path") or job.get("output_path") or f"renders/{job_id}.mp4"
        out_abs = to_abs(out_rel)
        out_abs.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_abs.with_name(f".{out_abs.stem}.{uuid.uuid4().hex}.tmp.mp4")

        a_args, a_filter, a_note = _audio_input(cut, length)

        # the end card, when the job asks for one: drawn now, laid on in the same ffmpeg run
        card_note = None
        n_card = 0
        card_req = _card_request(job)
        if card_req is not None:
            card_lines, card_secs = card_req
            img = None
            if not card_lines:
                card_note = "end card skipped: no lines"
            else:
                try:
                    img = draw_end_card(card_lines, out_w, out_h)
                    if img is None:
                        card_note = ("end card skipped: no font with Romanian diacritics found "
                                     "(set SYNC_NOW_CARD_FONT)")
                except Exception as exc:  # noqa: BLE001 - a card problem never fails the render
                    card_note = f"end card skipped: {type(exc).__name__}: {exc}"
            if img is not None:
                card_png = out_abs.with_name(f".{out_abs.stem}.{uuid.uuid4().hex}.card.png")
                img.save(card_png, compress_level=1)
                n_card = min(n_out, int(round(card_secs * FPS)))

        last_err = ""
        done = False
        used_card = False
        for with_card in ([True, False] if card_png else [False]):
            for hdr_mode in _hdr_modes(info["hdr"]):
                graph = _video_graph(pieces, info, out_w, out_h, n_out, hdr_mode)
                c_args: list[str] = []
                if with_card:
                    graph = _card_graph(graph, 2, n_out, n_card)
                    c_args = ["-loop", "1", "-framerate", str(FPS), "-t", f"{(n_card + 3) / FPS:.6f}",
                              "-i", str(card_png)]
                graph += f";[1:a]{a_filter}[aout]"
                v_in = _hw_input_args(hdr_mode)
                for enc in _encoders():
                    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                           "-noautorotate", *v_in, "-i", str(clip), *a_args, *c_args,
                           "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
                           *enc, "-pix_fmt", "yuv420p", "-r", str(FPS),
                           "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                           "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
                           "-t", f"{n_out / FPS:.6f}", "-movflags", "+faststart", str(tmp)]
                    proc = subprocess.run(cmd, capture_output=True, text=True)
                    if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
                        done = True
                        used_card = with_card
                        result["pipeline"] = f"{hdr_mode}/{enc[1]}"
                        break
                    last_err = (proc.stderr or "").strip()[-600:]
                if done:
                    break
            if done:
                break
            if with_card:
                card_note = f"end card skipped: ffmpeg could not lay it on ({last_err[-200:]})"
        if not done:
            raise RuntimeError(f"ffmpeg failed: {last_err}")
        os.replace(tmp, out_abs)
        tmp = None
        result["end_card"] = used_card

        dur = _probe_duration(out_abs)
        notes = [x for x in (note, a_note, result.get("note"), card_note) if x]
        result.update({
            "status": "done",
            "video_path": to_rel(out_abs),
            "duration": round(dur if dur else n_out / FPS, 3),
            "shots": [{"src_start": round(p["src0"] / FPS, 3), "src_end": round(p["src1"] / FPS, 3),
                       "dst_start": round(p["dst0"] / FPS, 3), "dst_end": round(p["dst1"] / FPS, 3)}
                      for p in pieces],
            "mode": mode,
            "note": "; ".join(notes) if notes else None,
        })
    except Exception as exc:  # noqa: BLE001 - the API shows the error; it must not take the server down
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        for leftover in (tmp, card_png):
            if leftover is not None and leftover.exists():
                try:
                    leftover.unlink()
                except OSError:
                    pass
        result["elapsed_s"] = round(time.perf_counter() - t0, 3)
    return result


def _probe_duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


# ---------------------------------------------------------------------------------------------------- CLI
def _fallback_choose_cut(analysis: dict, target_length: float) -> dict:
    """Only used when cutter.cut is not there yet: the longest whole-bar window from the first chorus."""
    downs = [float(d) for d in analysis["downbeats"]]
    beats = [float(b) for b in analysis["beats"]]
    start = downs[0]
    for sec in analysis.get("sections") or []:
        if sec.get("label") == "chorus":
            start = min(downs, key=lambda d: abs(d - float(sec["start"])))
            break
    after = [d for d in downs if d > start + 1e-6]
    bar = float(np.median(np.diff(downs))) if len(downs) > 1 else 2.0
    ends = [d for d in after if d - start <= target_length + 1e-6]
    end = ends[-1] if ends else start + bar * max(1, int(target_length // bar))
    return {
        "song_id": analysis["song_id"], "start": round(start, 4), "end": round(end, 4),
        "length": round(end - start, 4), "fade_in": 0.02, "fade_out": 0.35,
        "beats": [round(b - start, 4) for b in beats if start - 1e-6 <= b < end - 1e-6],
        "downbeats": [round(d - start, 4) for d in downs if start - 1e-6 <= d < end - 1e-6],
        "reason": "fallback cut by sync (cutter not available)",
    }


def build_cut(song_id: str, target_length: float) -> dict:
    analysis = json.loads(to_abs(f"songs/{song_id}/analysis.json").read_text())
    try:
        from cutter.cut import choose_cut
    except ImportError:
        return _fallback_choose_cut(analysis, target_length)
    return choose_cut(analysis, target_length=target_length)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m sync.render", description="Render a clip to a song's cut.")
    ap.add_argument("--clip", required=True)
    ap.add_argument("--song", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--job-id", default=None)
    args = ap.parse_args(argv)
    clip = resolve(args.clip)
    desc = analyze(clip)["describe"]
    cut = build_cut(args.song, desc["duration"])
    job_id = args.job_id or f"cli_{Path(args.clip).stem}_{args.song}"
    out = args.out  # like every JSON path: relative to data/ (renders/x.mp4), or absolute
    job = {"job_id": job_id, "clip_path": str(clip), "cut": cut,
           "output": {"width": 1080, "height": 1920, "fps": 30, **({"path": out} if out else {})}}
    res = render(job)
    print(json.dumps(res, indent=1))
    return 0 if res["status"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
