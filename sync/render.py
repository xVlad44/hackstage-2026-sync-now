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

Style (`job["style"]`, every key optional; without it the graph and the command are exactly as before):
  pace     calm (every four beats, pieces >= 1.6 s) | normal | fast (every beat, >= 0.4 s); on the customer's own
           shots, fast splits the long ones every two beats with punch-ins
  zoom     off (full frame; one-take pieces leave a small jump in the take) | soft (115%) | strong (zoompan from
           124% to 136% through each punched piece)
  look     natural | warm | cool (colortemperature) | contrast (eq) | mono (hue s=0 + eq), over the montage
  title    {"text" <= 40 chars, "seconds" 1.0..2.5}: a Pillow PNG over the first seconds, light dim, fades out;
           skipped when it would overlap the end card
  format   9:16 | 4:5 | 1:1: the output frame at the job's width (1080), a centred crop
The result carries "style" (what was applied) and "output" (the frame); a skipped request is named in "note".

After the render, sync/lite.py writes a light copy beside it (`<name>.lite.mp4`, ~400 kbit/s) for slow
connections; a failed light pass leaves only the full file.

sync/join.py uses the same normalise helpers and encoders to join several clips into one source clip.

The edit decision list:
  three or more shots  keep their order, move each shot change onto a beat (downbeats preferred) by trimming
                       shot tails, or slowing a shot down to 0.8x when it is too short for its slot
  fewer than three     cut on the beat grid (every two beats, at least ~0.8 s; first and last bar held when the
                       cut has three or more bars), alternate full and punched framing with small shifts of the
                       crop centre, and draw the pieces from the liveliest parts of the take in their order
  shorter than the cut the montage keeps the cut's length: first 0.8x where that is enough, else the take is
                       used again, pass after pass on the same beat grid (each pass reads the clip as its own
                       input, joined with concat), later passes framed differently: the full/punched alternation
                       flips, deeper punch-ins or pulls out, the crop anchor moves, footage already shown counts
                       less; several shots are cycled through in order. The note says how many times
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
from sync.lite import make_lite
from sync.probe import resolve

FPS = 30
TICKS = 90000  # setpts runs on a 1/90000 time base so every output frame time is an exact integer
PUNCH = 1.15
MIN_PIECE = 0.8  # one-take pieces are never shorter than this (seconds)
MIN_SHOT_PIECE = 0.4  # multi-shot pieces
SPEED_MIN, SPEED_MAX = 0.8, 1.25
GUARD = 1  # frames kept away from a detected shot change, so no stray frame of the neighbour shot shows
SHIFTS = [(0.0, -0.35), (0.4, 0.15), (-0.4, 0.2), (0.25, -0.3), (-0.3, -0.1)]  # punched crop-centre offsets

# style (job["style"]): every key optional; a job without one renders exactly as before
PACES = {"calm": (4, 1.6), "normal": (2, MIN_PIECE), "fast": (1, MIN_SHOT_PIECE)}  # first step (beats), shortest
ZOOM_STRONG = (1.24, 1.36)  # the strong punch-in pushes slowly inward from 124% to 136% during its piece
ZOOMS = ("off", "soft", "strong")
LOOKS = {  # one treatment over the whole montage, before the title and the end card are laid on
    "natural": "",
    "warm": "colortemperature=temperature=5800:mix=0.8:pl=1",
    "cool": "colortemperature=temperature=7400:mix=0.8:pl=1",
    "contrast": "eq=contrast=1.08:saturation=1.12",
    "mono": "hue=s=0,eq=contrast=1.1",
}
FORMATS = {"9:16": (9, 16), "4:5": (4, 5), "1:1": (1, 1)}
JUMP = 6  # frames skipped between one-take pieces when no punch-in marks the cut (zoom "off")
SUB_MIN = MIN_PIECE  # fast pace on the customer's own shots: long shots split every two beats, never shorter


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


# ------------------------------------------------------------------------------------------- edit planning
def _piece_bounds_onetake(cut: dict, length: float, pace: str = "normal") -> list[float]:
    """Output cut times (seconds, from 0 to length) on the beat grid, each piece at least the pace's shortest
    (normal: every two beats and MIN_PIECE; calm: every four beats, 1.6 s; fast: every beat, 0.4 s)."""
    first_step, min_piece = PACES.get(pace, PACES["normal"])
    beats = sorted(float(b) for b in cut.get("beats") or [] if -1e-6 <= float(b) < length)
    downs = sorted(float(d) for d in cut.get("downbeats") or [] if -1e-6 <= float(d) < length)
    if len(beats) < 2:
        n = max(1, int(length // {"calm": 2.4, "fast": 0.6}.get(pace, 1.2)))
        return [length * k / n for k in range(n + 1)]
    period = _beat_period(beats)
    bar = _bar_period(cut)
    per_bar = max(1, int(round(bar / period)))
    step = first_step
    while step * period < min_piece and step < 4 * per_bar:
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
        if c - bounds[-1] >= min_piece - 1e-3 and length - c >= min_piece - 1e-3:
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


def _place_windows(sizes: list[int], ranges: list[tuple[int, int]], motion: np.ndarray,
                   gap: int = 0) -> list[int] | None:
    """Source start frame per piece, in order, not overlapping (at least `gap` frames apart), each inside one shot,
    most motion in total."""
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
        lim = pos - f_prev - gap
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


def _punch(zoom: str, dx: float, dy: float) -> dict:
    """The framing fields of a punched piece for a zoom style."""
    if zoom == "strong":
        return {"zoom": ZOOM_STRONG[0], "push": ZOOM_STRONG, "dx": dx, "dy": dy}
    return {"zoom": PUNCH, "dx": dx, "dy": dy}


def _plan_onetake(cut: dict, length: float, desc: dict, motion: np.ndarray, pace: str = "normal",
                  zoom: str = "soft") -> list[dict]:
    frames = _to_frames(_piece_bounds_onetake(cut, length, pace))
    sizes = [b - a for a, b in zip(frames[:-1], frames[1:])]
    n_src = len(motion)
    ranges = _shot_ranges(desc["shots"], n_src)
    mot = motion.astype(np.float64)
    if mot.size:
        mot = mot / (np.percentile(mot, 95) + 1e-6)
        mot = np.clip(mot, 0, 1.5) + 0.05  # a little credit for any footage, so still takes spread out evenly
    speed = 1.0
    starts = None
    if zoom == "off" and len(sizes) > 1:  # no punch-in marks the cut: a small jump in the take does, if it fits
        starts = _place_windows(sizes, ranges, mot, gap=JUMP)
    if starts is None:
        starts = _place_windows(sizes, ranges, mot)
    if starts is None:  # not enough footage inside the shots at normal speed: slow down to 0.8x at most
        speed = SPEED_MIN
        src_sizes = [max(1, int(math.ceil(s * speed))) for s in sizes]
        starts = _place_windows(src_sizes, ranges, mot)
        if starts is None:  # a take shorter than the cut: use it again, pass after pass, framed differently
            return _plan_fill(cut, frames, ranges, mot, pace, zoom)
    pieces = []
    k_punch = 0
    for j, (f0, f1) in enumerate(zip(frames[:-1], frames[1:])):
        src_len = max(1, int(math.ceil((f1 - f0) * speed)))
        punched = j % 2 == 1 and zoom != "off"
        piece = {"src0": starts[j], "src1": starts[j] + src_len, "dst0": f0, "dst1": f1, "zoom": 1.0,
                 "dx": 0.0, "dy": 0.0}
        if punched:
            piece.update(_punch(zoom, *SHIFTS[k_punch % len(SHIFTS)]))
            k_punch += 1
        pieces.append(piece)
    return pieces


FILL_PUNCH = 1.28  # the deeper static punch-in of the odd fill passes (soft zoom)
FILL_REUSE = 0.55  # motion credit kept by footage an earlier pass already showed, so the next pass looks elsewhere


def _fill_framing(piece: dict, k: int, j: int, zoom: str, k_punch: int) -> bool:
    """The framing of piece j of fill pass k (k >= 1): the full/punched alternation flips from pass to pass, odd
    passes punch deeper (soft) or pull out instead of pushing in (strong), and the crop anchor moves on. True when
    the piece was punched."""
    if zoom == "off" or (j + k) % 2 == 0:
        return False
    dx, dy = SHIFTS[(k_punch + 2 * k) % len(SHIFTS)]
    if zoom == "strong":
        za, zb = ZOOM_STRONG if k % 2 == 0 else (ZOOM_STRONG[1], ZOOM_STRONG[0])
        piece.update({"zoom": min(za, zb), "push": (za, zb), "dx": dx, "dy": dy})
    elif k % 2 == 1:
        piece.update({"zoom": FILL_PUNCH, "push": (FILL_PUNCH, FILL_PUNCH), "dx": dx, "dy": dy})
    else:
        piece.update({"zoom": PUNCH, "dx": dx, "dy": dy})
    return True


def _plan_fill(cut: dict, frames: list[int], ranges: list[tuple[int, int]], mot: np.ndarray, pace: str,
               zoom: str) -> list[dict]:
    """A take shorter than the cut: the cut keeps its length and the take is used again. Pieces stay on the beat
    grid; they are grouped into passes, each pass laid over the take in order (most motion, footage an earlier pass
    showed counting less), and every pass after the first is framed differently (`_fill_framing`). A piece longer
    than the take can hold even at 0.8x is split on a beat first. Each piece carries its "pass"; the graph opens the
    clip once per pass."""
    if not ranges:
        raise ValueError("not enough footage in the clip for the cut")
    min_f = int(round(PACES.get(pace, PACES["normal"])[1] * FPS))
    cap = max(b - a for a, b in ranges)
    cap_dst = int(cap / SPEED_MIN)  # the longest piece the longest stretch of footage can fill at 0.8x
    beat_f = sorted({int(round(float(b) * FPS)) for b in cut.get("beats") or []})
    bounds = [frames[0]]
    for a, b in zip(frames[:-1], frames[1:]):
        cur = a
        while b - cur > cap_dst:
            cands = [x for x in beat_f if cur + min_f <= x <= min(cur + cap_dst, b - min_f)]
            if not cands:
                raise ValueError("not enough footage in the clip for the cut")
            cur = max(cands)
            bounds.append(cur)
        bounds.append(b)
    sizes = [b - a for a, b in zip(bounds[:-1], bounds[1:])]
    total = sum(b - a for a, b in ranges)
    uses = np.zeros(len(mot))
    pieces: list[dict] = []
    i, k, k_punch = 0, 0, 0
    while i < len(sizes):
        eff = mot * (FILL_REUSE ** uses)
        placed = None
        for j in range(len(sizes), i, -1):  # the most pieces that fit the take in one pass
            if sum(sizes[i:j]) <= total:
                starts = _place_windows(sizes[i:j], ranges, eff)
                if starts is not None:
                    placed = (j, starts, 1.0)
                    break
        if placed is None:
            src = [max(1, int(math.ceil(sizes[i] * SPEED_MIN)))]
            starts = _place_windows(src, ranges, eff)
            if starts is None:
                raise ValueError("not enough footage in the clip for the cut")
            placed = (i + 1, starts, SPEED_MIN)
        j_end, starts, speed = placed
        for jj, s0 in zip(range(i, j_end), starts):
            f0, f1 = bounds[jj], bounds[jj + 1]
            src_len = max(1, int(math.ceil((f1 - f0) * speed)))
            piece = {"src0": s0, "src1": s0 + src_len, "dst0": f0, "dst1": f1, "zoom": 1.0, "dx": 0.0, "dy": 0.0,
                     "pass": k}
            if k == 0:
                if jj % 2 == 1 and zoom != "off":
                    piece.update(_punch(zoom, *SHIFTS[k_punch % len(SHIFTS)]))
                    k_punch += 1
            elif _fill_framing(piece, k, jj - i, zoom, k_punch):
                k_punch += 1
            uses[s0:s0 + src_len] += 1
            pieces.append(piece)
        i, k = j_end, k + 1
    return pieces


def _plan_multishot_fill(cut: dict, length: float, desc: dict, n_src: int, zoom: str) -> list[dict] | None:
    """Several shots, all together shorter than the cut: the cut is split on downbeats into as many parts as it
    takes, and each part goes through the shots again in order (`_plan_multishot`), later passes with punch-ins on
    every other piece. None when a part cannot be planned (the caller fills it as one take)."""
    ranges = _shot_ranges(desc["shots"], n_src)
    footage = sum(b - a for a, b in ranges)
    n_out = int(round(length * FPS))
    if len(ranges) < 2 or footage <= 0:
        return None
    downs = sorted({int(round(float(d) * FPS)) for d in cut.get("downbeats") or []})
    beats = sorted({int(round(float(b) * FPS)) for b in cut.get("beats") or []})
    edges = [0]
    while n_out - edges[-1] > footage:  # each part no longer than the shots at normal speed, ending on a downbeat
        lo, hi = edges[-1] + FPS, min(edges[-1] + footage, n_out - FPS)
        cands = [d for d in downs if lo <= d <= hi] or [b for b in beats if lo <= b <= hi]
        if not cands:
            return None
        edges.append(max(cands))
    edges.append(n_out)
    pieces: list[dict] = []
    k_punch = 0
    for k, (a, b) in enumerate(zip(edges[:-1], edges[1:])):
        t0, seg = a / FPS, (b - a) / FPS
        sub = {**cut, "length": seg,
               "beats": [float(x) - t0 for x in cut.get("beats") or [] if t0 - 1e-6 <= float(x) < t0 + seg],
               "downbeats": [float(x) - t0 for x in cut.get("downbeats") or [] if t0 - 1e-6 <= float(x) < t0 + seg]}
        part = _plan_multishot(sub, seg, desc, n_src)
        if part is None:
            return None
        for j, p in enumerate(part):
            p = {**p, "dst0": p["dst0"] + a, "dst1": p["dst1"] + a, "pass": k}
            if k > 0 and _fill_framing(p, k, j, zoom, k_punch):
                k_punch += 1
            pieces.append(p)
    return pieces


def _subdivide(pieces: list[dict], cut: dict, length: float, zoom: str) -> list[dict]:
    """Fast pace on the customer's own shots: a long shot is split every two beats (no piece under SUB_MIN), the
    parts alternating full and punched framing so each new cut shows. Shot changes stay where they were."""
    beats = sorted({int(round(float(b) * FPS)) for b in cut.get("beats") or [] if 0.0 < float(b) < length})
    min_f = int(round(SUB_MIN * FPS))
    out: list[dict] = []
    k_punch = 0
    for p in pieces:
        inner = [b for b in beats if p["dst0"] < b < p["dst1"]]
        cuts, last = [], p["dst0"]
        for i, b in enumerate(inner):
            if i % 2 == 1 and b - last >= min_f and p["dst1"] - b >= min_f:
                cuts.append(b)
                last = b
        if not cuts:
            out.append(p)
            continue
        bounds = [p["dst0"], *cuts, p["dst1"]]
        ratio = (p["src1"] - p["src0"]) / (p["dst1"] - p["dst0"])
        src = [p["src0"] + int(round((b - p["dst0"]) * ratio)) for b in bounds[:-1]] + [p["src1"]]
        for j in range(len(bounds) - 1):
            sub = {**p, "src0": src[j], "src1": src[j + 1], "dst0": bounds[j], "dst1": bounds[j + 1]}
            if j % 2 == 1:
                sub.update(_punch(zoom, *SHIFTS[k_punch % len(SHIFTS)]))
                k_punch += 1
            out.append(sub)
    return out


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


# VideoToolbox is the Mac's decoder and encoder. On any other machine ffmpeg stops at "-hwaccel videotoolbox"
# ("Device creation failed"), so there the clip is decoded in software and encoded with libx264.
_VT = sys.platform == "darwin"


def _hdr_modes(hdr: bool) -> list[str]:
    """The HDR paths to try in order: on the GPU first (a Mac only), then in software; SDR needs none."""
    if not hdr:
        return ["none"]
    return ["vt", "sw"] if _VT else ["sw"]


def _hw_input_args(hdr_mode: str) -> list[str]:
    """Decoder options for one input; "vt" keeps the frames on the GPU for scale_vt. None off a Mac."""
    if not _VT:
        return []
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


def _edit_steps(pieces: list[dict], offset: int, n_frames: int) -> list[str]:
    """From the normalised source to `n_frames` output frames: `select` keeps each piece's source frames, `setpts`
    puts them at their place (dst minus `offset`), `fps` fills the grid."""
    chain = ["setpts=PTS-STARTPTS", f"fps={FPS}"]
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
        val = f"{(p['dst0'] - offset) * step}+(PTS-{p['src0'] * step})*{ratio:.6f}"
        cases.append((cond, val))
    chain.append(f"setpts='floor({_nested_if(cases, 'PTS')}+0.5)'")
    chain.append(f"fps={FPS}:round=down")
    chain.append(f"tpad=stop_mode=clone:stop=3")
    chain.append(f"trim=end_frame={n_frames}")
    chain.append("setsar=1")
    return chain


def fill_passes(pieces: list[dict]) -> int:
    """How many times the clip is read: 1, or more when a short take fills a longer cut."""
    return 1 + max((int(p.get("pass", 0)) for p in pieces), default=0)


def _video_graph(pieces: list[dict], info: dict, out_w: int, out_h: int, n_out: int, hdr_mode: str,
                 look: str = "", push: bool = True, pass_inputs: list[int] | None = None) -> str:
    """The filter chain from [0:v] to [vout]. `look` is a filter chain laid over the finished montage; pieces with
    a "push" (strong zoom) move inward during the piece when `push` is on, and stand at their start zoom if not.
    Pieces of a fill (a take shorter than the cut) carry a "pass": pass k reads the clip from input
    `pass_inputs[k]` (the same file opened again), and the passes are joined with `concat` before the framing."""
    rot = info["rotation"]
    W, H = info["width"], info["height"]
    # pre-scale so the punched framing is about native output resolution; never upscale here
    cover = max(out_w / W, out_h / H)
    zmax = max([PUNCH] + [p.get("push", (0.0, p["zoom"]))[1] for p in pieces])
    s = min(1.0, cover * zmax)
    sw, sh = _even(W * s), _even(H * s)
    # sizes in the raw (unrotated) orientation, for the scaler that runs before the transpose
    rw, rh = (sh, sw) if rot in (90, 270) else (sw, sh)

    norm = _normalise_steps(info, rw, rh, hdr_mode)
    n_pass = fill_passes(pieces)
    if n_pass == 1:  # every clip at least as long as the cut
        head = "[0:v]" + ",".join(norm + _edit_steps(pieces, 0, n_out))
    else:
        inputs = pass_inputs or []
        if len(inputs) < n_pass:
            raise ValueError(f"{n_pass} passes over the clip need {n_pass} inputs, got {len(inputs)}")
        groups = [[p for p in pieces if int(p.get("pass", 0)) == k] for k in range(n_pass)]
        edges = [0] + [min(p["dst0"] for p in g) for g in groups[1:]] + [n_out]
        segs = [f"[{inputs[k]}:v]{','.join(norm + _edit_steps(g, edges[k], edges[k + 1] - edges[k]))}[s{k}]"
                for k, g in enumerate(groups)]
        head = ";".join(segs) + ";" + "".join(f"[s{k}]" for k in range(n_pass)) + f"concat=n={n_pass}:v=1:a=0"

    # framing: full crop and punched crop in the pre-scaled frame
    if sw / sh > out_w / out_h:
        cw, ch = _even(sh * out_w / out_h), sh
    else:
        cw, ch = sw, _even(sw * out_h / out_w)
    cw, ch = min(cw, sw), min(ch, sh)
    full_crop = f"crop={cw}:{ch}:{(sw - cw) // 2}:{(sh - ch) // 2}"
    full = f"{full_crop},scale={out_w}:{out_h}:flags=bicubic"
    punched = [p for p in pieces if p["zoom"] > 1.0]
    tail = f"{look},format=yuv420p[vout]" if look else "format=yuv420p[vout]"
    if not punched:
        return f"{head},{full},{tail}"
    enable = "+".join(f"between(n,{p['dst0']},{p['dst1'] - 1})" for p in punched)
    if push and any("push" in p for p in punched):
        # zoompan inside the full framing: the zoom grows linearly through each punched piece (`in` is the output
        # frame number here), the window's centre is shifted like the static punch-in
        zs, xs = [], []
        for p in punched:
            za, zb = p.get("push", (p["zoom"], p["zoom"]))
            span = max(1, p["dst1"] - p["dst0"] - 1)
            cond = f"between(in,{p['dst0']},{p['dst1'] - 1})"
            zs.append((cond, f"{za:.4f}+{zb - za:.4f}*(in-{p['dst0']})/{span}"))
            xs.append((cond, f"{1 + p['dx']:.4f}"))
        ys = [(c, f"{1 + p['dy']:.4f}") for (c, _), p in zip(xs, punched)]
        ze = _nested_if(zs, f"{ZOOM_STRONG[0]:.4f}")
        xe = f"(iw-iw/zoom)/2*{_nested_if(xs, '1')}"
        ye = f"(ih-ih/zoom)/2*{_nested_if(ys, '1')}"
        return (
            f"{head},split=2[va][vb];"
            f"[va]{full}[vfull];"
            f"[vb]{full_crop},zoompan=z='{ze}':x='{xe}':y='{ye}':d=1:s={out_w}x{out_h}:fps={FPS},"
            f"setsar=1[vzoom];"
            f"[vfull][vzoom]overlay=0:0:enable='{enable}':eof_action=pass,{tail}"
        )
    zf = max(p["zoom"] for p in punched)  # PUNCH for the soft zoom
    zw, zh = _even(cw / zf), _even(ch / zf)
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
    return (
        f"{head},split=2[va][vb];"
        f"[va]{full}[vfull];"
        f"[vb]crop={zw}:{zh}:x='{xe}':y='{ye}',scale={out_w}:{out_h}:flags=bicubic[vzoom];"
        f"[vfull][vzoom]overlay=0:0:enable='{enable}':eof_action=pass,{tail}"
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
        return [vt, x264] if _VT else [x264]
    vt = ["-c:v", "h264_videotoolbox", "-b:v", "6M", "-maxrate", "9M", "-bufsize", "12M",
          "-profile:v", "high", "-allow_sw", "1"]
    x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high"]
    return [vt, x264] if _VT else [x264]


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


# ------------------------------------------------------------------------------------------------- style
TITLE_SECONDS, TITLE_MIN, TITLE_MAX = 1.6, 1.0, 2.5
TITLE_MAX_CHARS = 40
TITLE_DIM_ALPHA = 80  # a light dim: the picture keeps about two thirds of its brightness under the title


def _seconds(value, default: float, lo: float, hi: float) -> float:
    try:
        x = float(value if value is not None else default)
    except (TypeError, ValueError):
        x = default
    if not math.isfinite(x):
        x = default
    return min(hi, max(lo, x))


def _title_text(raw) -> tuple[str, bool]:
    """The title trimmed to at most TITLE_MAX_CHARS, shortened at a word with an ellipsis (second value True)."""
    text = " ".join(str(raw or "").split())
    if len(text) <= TITLE_MAX_CHARS:
        return text, False
    words, kept = text.split(" "), ""
    for w in words:
        if len(f"{kept} {w}".strip()) > TITLE_MAX_CHARS - 1:
            break
        kept = f"{kept} {w}".strip()
    if not kept:
        kept = text[: TITLE_MAX_CHARS - 1]
    return kept.rstrip(" ,.;:-") + "…", True


def _style_request(job: dict) -> tuple[dict, list[str]]:
    """The job's style with unknown keys and values dropped, and notes for what was adjusted."""
    raw = job.get("style")
    style: dict = {}
    notes: list[str] = []
    if not isinstance(raw, dict):
        return style, notes
    if raw.get("pace") in PACES:
        style["pace"] = raw["pace"]
    if raw.get("zoom") in ZOOMS:
        style["zoom"] = raw["zoom"]
    if raw.get("look") in LOOKS:
        style["look"] = raw["look"]
    if raw.get("format") in FORMATS:
        style["format"] = raw["format"]
    title = raw.get("title")
    if isinstance(title, str):
        title = {"text": title}
    if isinstance(title, dict):
        text, shortened = _title_text(title.get("text"))
        if text:
            style["title"] = {"text": text,
                              "seconds": _seconds(title.get("seconds"), TITLE_SECONDS, TITLE_MIN, TITLE_MAX)}
            if shortened:
                notes.append(f"title shortened to {TITLE_MAX_CHARS} characters")
    return style, notes


def _output_size(output: dict, fmt: str | None) -> tuple[int, int]:
    """The output frame: the job's width (1080 by default) at the format's shape, or the job's size as before."""
    out_w = int(output.get("width") or 1080)
    if fmt in FORMATS:
        fw, fh = FORMATS[fmt]
        return out_w, _even(out_w * fh / fw)
    return out_w, int(output.get("height") or 1920)


def draw_title(text: str, width: int, height: int, fonts: tuple[str, str] | None = None):
    """The opening title as an RGBA image at the output size: a light dim over the frame and the text large, white,
    centred in the upper middle, wrapped inside the side margins. None when no usable font exists."""
    from PIL import Image, ImageDraw

    fonts = fonts or card_fonts([text])
    if fonts is None:
        return None
    unit = min(width, height)
    margin = int(round(width * 0.09))
    font, rows = _fit_line(text, fonts[0], int(unit * 0.1), int(unit * 0.055), width - 2 * margin)
    asc, desc = font.getmetrics()
    lh = int(round((asc + desc) * 1.08))
    y = int(round(height * 0.36 - len(rows) * lh / 2))
    layer = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    draw = ImageDraw.Draw(layer)
    for row in rows:
        draw.text((width / 2, y), row, font=font, fill=(255, 255, 255, 255), anchor="ma")
        y += lh
    return Image.alpha_composite(Image.new("RGBA", (width, height), (0, 0, 0, TITLE_DIM_ALPHA)), layer)


def _title_graph(graph: str, title_input: int, n_title: int) -> str:
    """Lay the title (input `title_input`, a looped PNG) over the first `n_title` frames of [vout], fading out."""
    assert graph.endswith("[vout]")
    fade = min(CARD_FADE_FRAMES, max(1, n_title - 1))
    return (
        f"{graph[:-len('[vout]')]}[vtbase];"
        f"[{title_input}:v]format=rgba,trim=end_frame={n_title},"
        f"fade=t=out:s={n_title - fade}:n={fade}:alpha=1,settb=1/{FPS},setpts=N[title];"
        f"[vtbase][title]overlay=0:0:eof_action=pass,format=yuv420p[vout]"
    )


# ------------------------------------------------------------------------------------------------ render
def render(job: dict) -> dict:
    """A RenderJob request in, the result out (CONTRACTS section 3)."""
    t0 = time.perf_counter()
    job_id = str(job.get("job_id") or f"r_{uuid.uuid4().hex[:8]}")
    result = {"job_id": job_id, "status": "failed", "video_path": None, "duration": None, "shots": [],
              "elapsed_s": None, "error": None, "end_card": False, "style": {}}
    tmp = None
    card_png = None
    title_png = None
    try:
        cut = job["cut"]
        output = job.get("output") or {}
        style, style_notes = _style_request(job)
        out_w, out_h = _output_size(output, style.get("format"))
        result["output"] = {"width": out_w, "height": out_h, "fps": FPS}
        if int(output.get("fps") or FPS) != FPS:
            result["note"] = f"output fps fixed at {FPS}"
        clip = resolve(job["clip_path"])
        if not clip.exists():
            raise FileNotFoundError(f"clip not found: {job['clip_path']}")
        ana = analyze(clip)
        desc, info, motion = ana["describe"], ana["probe"], ana["motion_curve"]
        n_src = len(motion)
        clip_dur = min(desc["duration"], n_src / FPS) if n_src else desc["duration"]

        # the montage is always as long as the cut; a shorter take is used again to fill it (_plan_fill)
        length = _cut_length(cut)
        short = clip_dur + 0.5 / FPS < length
        n_out = int(round(length * FPS))
        pace, zoom = style.get("pace", "normal"), style.get("zoom", "soft")
        pieces = None
        mode = "onetake"
        if len(desc["shots"]) >= 3:
            pieces = _plan_multishot(cut, length, desc, n_src)
            if pieces is None and short:
                pieces = _plan_multishot_fill(cut, length, desc, n_src, zoom)
            mode = "multishot" if pieces else "onetake"
            if pieces and pace == "fast":
                if zoom == "off":  # a split inside one shot would not show without a punch-in
                    style.pop("pace")
                    style_notes.append("fast pace skipped: the customer's shots stay whole with zoom off")
                else:
                    pieces = _subdivide(pieces, cut, length, zoom)
        if pieces is None:
            pieces = _plan_onetake(cut, length, desc, motion, pace, zoom)
        n_pass = fill_passes(pieces)
        note = None
        if short:
            what = "the shots are" if mode == "multishot" else "the take is"
            note = (f"clip is {clip_dur:.2f} s, shorter than the {length:.2f} s cut: "
                    + (f"{what} used {n_pass} times with different framing" if n_pass > 1
                       else "slowed down a little to fill it"))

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

        # the opening title: over the first seconds, never over the end card
        title_note = None
        n_title = 0
        if "title" in style:
            n_title = min(n_out, int(round(style["title"]["seconds"] * FPS)))
            img = None
            if card_png is not None and n_title > n_out - n_card:
                title_note = f"title skipped: it would overlap the end card on a {n_out / FPS:.1f} s montage"
            else:
                try:
                    img = draw_title(style["title"]["text"], out_w, out_h)
                    if img is None:
                        title_note = "title skipped: no font with Romanian diacritics found (set SYNC_NOW_CARD_FONT)"
                except Exception as exc:  # noqa: BLE001 - a title problem never fails the render
                    title_note = f"title skipped: {type(exc).__name__}: {exc}"
            if img is not None:
                title_png = out_abs.with_name(f".{out_abs.stem}.{uuid.uuid4().hex}.title.png")
                img.save(title_png, compress_level=1)
            else:
                style.pop("title")

        # what to try, in order: everything; without the overlays; the plain picture (look and push-in dropped)
        look = LOOKS.get(style.get("look", "natural"), "")
        has_push = any("push" in p for p in pieces)
        variants = [(True, look, True)]
        if card_png or title_png:
            variants.append((False, look, True))
        if look or has_push:
            variants.append((False, "", False))
        last_err = ""
        done = False
        used = variants[0]
        for overlays, v_look, v_push in variants:
            for hdr_mode in _hdr_modes(info["hdr"]):
                n_over = sum(1 for png in (title_png, card_png) if overlays and png is not None)
                pass_inputs = [0] + [2 + n_over + k for k in range(n_pass - 1)]  # the clip again, after the PNGs
                graph = _video_graph(pieces, info, out_w, out_h, n_out, hdr_mode, v_look, v_push, pass_inputs)
                o_args: list[str] = []
                next_in = 2
                for png, n_frames, kind in ((title_png, n_title, "title"), (card_png, n_card, "card")):
                    if not overlays or png is None:
                        continue
                    if kind == "title":
                        graph = _title_graph(graph, next_in, n_frames)
                    else:
                        graph = _card_graph(graph, next_in, n_out, n_frames)
                    o_args += ["-loop", "1", "-framerate", str(FPS), "-t", f"{(n_frames + 3) / FPS:.6f}",
                               "-i", str(png)]
                    next_in += 1
                graph += f";[1:a]{a_filter}[aout]"
                v_in = _hw_input_args(hdr_mode)
                again = [a for _ in range(n_pass - 1) for a in ("-noautorotate", *v_in, "-i", str(clip))]
                for enc in _encoders():
                    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                           "-noautorotate", *v_in, "-i", str(clip), *a_args, *o_args, *again,
                           "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
                           *enc, "-pix_fmt", "yuv420p", "-r", str(FPS),
                           "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                           "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
                           "-t", f"{n_out / FPS:.6f}", "-movflags", "+faststart", str(tmp)]
                    proc = subprocess.run(cmd, capture_output=True, text=True)
                    if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
                        done = True
                        used = (overlays, v_look, v_push)
                        result["pipeline"] = f"{hdr_mode}/{enc[1]}"
                        break
                    last_err = (proc.stderr or "").strip()[-600:]
                if done:
                    break
            if done:
                break
        if not done:
            raise RuntimeError(f"ffmpeg failed: {last_err}")
        os.replace(tmp, out_abs)
        tmp = None
        # the light copy for slow connections (<name>.lite.mp4); a failed pass is logged and the render stands
        make_lite(out_abs)

        overlays, v_look, v_push = used
        if not overlays:
            why = f"ffmpeg could not lay it on ({last_err[-200:]})"
            if card_png is not None:
                card_note = f"end card skipped: {why}"
            if title_png is not None:
                title_note = f"title skipped: {why}"
                style.pop("title", None)
        if look and not v_look:
            style.pop("look", None)
            style_notes.append("look skipped: ffmpeg could not apply it")
        if has_push and not v_push:
            style_notes.append("strong zoom held still: the push-in could not be drawn")
        result["end_card"] = bool(overlays and card_png is not None)
        result["style"] = style

        dur = _probe_duration(out_abs)
        notes = [x for x in (note, a_note, result.get("note"), *style_notes, title_note, card_note) if x]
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
        for leftover in (tmp, card_png, title_png):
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
