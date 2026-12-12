"""Measure a clip locally: size, fps, shots, motion, brightness, warmth. No model, well under two seconds.

`describe(clip_path)` is the public entry point (CONTRACTS section 8). `analyze(clip_path)` also returns the
per-frame motion curve the renderer uses to find the liveliest parts of a one-take clip.

Frames are decoded once by ffmpeg (rotation honoured, resampled to a 30 fps grid, downscaled to 64 px wide) and
piped to numpy. Shot changes come from our own frame-difference detector: a cut needs both a jump in the colour
histogram and a pixel difference far above the local level, which keeps pans and handheld shake from counting.

A clip made by `sync.join` has a sidecar `<clip>.parts.json` with its part boundaries. They are added as certain
cuts (two similar-looking parts can join without a visible jump), when the sidecar's size matches the clip's.
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import threading
from pathlib import Path

import numpy as np

from sync.probe import probe, resolve

GRID_FPS = 30  # analysis grid: frame i sits at i / 30 s from the first frame
SMALL_W = 64
MIN_SHOT = 0.4  # seconds; shorter "shots" are flashes, merged into their neighbour

_cache: dict[tuple, dict] = {}
_cache_lock = threading.Lock()
_key_locks: dict[tuple, threading.Lock] = {}  # one decode per clip even when three renders ask at once


def _small_dims(w: int, h: int) -> tuple[int, int]:
    sw = SMALL_W
    sh = max(2, int(round(SMALL_W * h / max(w, 1) / 2)) * 2)
    return sw, sh


def _read_frames(path: Path, info: dict) -> np.ndarray:
    sw, sh = _small_dims(info["width"], info["height"])
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-hwaccel", "videotoolbox",
        "-i", str(path), "-map", "0:v:0", "-an",
        "-vf", f"setpts=PTS-STARTPTS,fps={GRID_FPS},scale={sw}:{sh}:flags=area,format=rgb24",
        "-f", "rawvideo", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        # hardware decode can refuse odd files; retry in software
        cmd.remove("-hwaccel")
        cmd.remove("videotoolbox")
        proc = subprocess.run(cmd, capture_output=True, check=True)
    buf = np.frombuffer(proc.stdout, dtype=np.uint8)
    n = buf.size // (sw * sh * 3)
    return buf[: n * sw * sh * 3].reshape(n, sh, sw, 3)


def _hist(frames: np.ndarray, bins: int = 16) -> np.ndarray:
    """Per-frame normalised histograms of R, G, B, concatenated: shape (n, 3*bins)."""
    n = frames.shape[0]
    q = (frames.reshape(n, -1, 3).astype(np.int32) * bins) // 256  # (n, px, 3)
    out = np.zeros((n, 3 * bins), dtype=np.float32)
    px = q.shape[1]
    for c in range(3):
        idx = q[:, :, c] + c * bins + (np.arange(n)[:, None] * 3 * bins)
        counts = np.bincount(idx.ravel(), minlength=n * 3 * bins).reshape(n, 3 * bins)
        out += counts
    return out / px


def _detect_cuts(frames: np.ndarray) -> tuple[list[int], np.ndarray]:
    """Frame indices where a new shot starts, and the per-frame pixel difference (0..255)."""
    n = frames.shape[0]
    if n < 2:
        return [], np.zeros(n, dtype=np.float32)
    f = frames.astype(np.float32)
    pix = np.zeros(n, dtype=np.float32)
    pix[1:] = np.abs(f[1:] - f[:-1]).mean(axis=(1, 2, 3))
    h = _hist(frames)
    hd = np.zeros(n, dtype=np.float32)
    hd[1:] = np.abs(h[1:] - h[:-1]).sum(axis=1) / 6.0  # 0..1 (three channels, L1/2 each)

    cand = []
    for i in range(1, n):
        lo, hi = max(1, i - 12), min(n, i + 13)
        neigh = np.concatenate([pix[lo:max(lo, i - 1)], pix[min(hi, i + 2):hi]])
        local = float(np.median(neigh)) if neigh.size else 0.0
        strong_pix = pix[i] > max(18.0, 3.0 * local + 6.0)
        if (strong_pix and hd[i] > 0.15) or (pix[i] > max(45.0, 5.0 * local + 10.0)):
            cand.append(i)

    # keep cuts at least MIN_SHOT apart (the stronger one wins), and not within MIN_SHOT of either end
    min_gap = int(round(MIN_SHOT * GRID_FPS))
    cuts: list[int] = []
    for i in cand:
        if i < min_gap or i > n - min_gap:
            continue
        if cuts and i - cuts[-1] < min_gap:
            if pix[i] > pix[cuts[-1]]:
                cuts[-1] = i
            continue
        cuts.append(i)
    return cuts, pix


def parts_sidecar(clip_path: str | os.PathLike) -> Path:
    """Where `sync.join` writes the part boundaries of a joined clip: `<clip>.parts.json` beside it."""
    p = Path(clip_path)
    return p.with_name(p.name + ".parts.json")


def _forced_cuts(path: Path, size: int, n: int) -> list[int]:
    """Frame indices of the joins recorded in the clip's sidecar, if it belongs to this very file."""
    side = parts_sidecar(path)
    try:
        data = json.loads(side.read_text())
        if int(data.get("size") or -1) != size:
            return []  # left over from another file at this path
        starts = [float(p["start"]) for p in data.get("parts") or []][1:]
    except (OSError, ValueError, TypeError, KeyError):
        return []
    return sorted({f for f in (int(round(s * GRID_FPS)) for s in starts) if 0 < f < n})


def _merge_cuts(detected: list[int], forced: list[int]) -> list[int]:
    """Forced cuts always count; a detected cut closer than MIN_SHOT to one of them is the same change."""
    if not forced:
        return detected
    min_gap = int(round(MIN_SHOT * GRID_FPS))
    keep = [c for c in detected if all(abs(c - f) >= min_gap for f in forced)]
    return sorted(set(keep) | set(forced))


def analyze(clip_path: str | os.PathLike) -> dict:
    """describe() plus internals: {"describe": {...}, "motion_curve": np.ndarray (per 1/30 s), "probe": {...}}."""
    path = resolve(clip_path)
    st = path.stat()
    try:
        side_mtime = parts_sidecar(path).stat().st_mtime_ns
    except OSError:
        side_mtime = 0
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size, side_mtime)
    with _cache_lock:
        hit = _cache.get(key)
        key_lock = _key_locks.setdefault(key, threading.Lock())
    if hit is not None:
        return copy.deepcopy(hit)
    with key_lock:
        with _cache_lock:
            hit = _cache.get(key)
        if hit is not None:
            return copy.deepcopy(hit)
        return copy.deepcopy(_analyze(path, key))


def _analyze(path: Path, key: tuple) -> dict:
    info = probe(path)
    frames = _read_frames(path, info)
    n = frames.shape[0]
    cuts, pix = _detect_cuts(frames)
    cuts = _merge_cuts(cuts, _forced_cuts(path, key[2], n))

    duration = info["duration"] or (n / GRID_FPS)
    bounds = [0.0] + [c / GRID_FPS for c in cuts] + [duration]
    shots = [{"start": round(a, 3), "end": round(b, 3)} for a, b in zip(bounds[:-1], bounds[1:]) if b > a]

    motion_curve = pix.copy()
    for c in cuts:
        motion_curve[c] = 0.0
    if n > 1:
        motion_curve[0] = motion_curve[1]
    body = motion_curve[1:] if n > 1 else motion_curve
    motion = float(np.clip(np.mean(body) / 12.0, 0.0, 1.0)) if body.size else 0.0

    if n:
        rgb = frames.reshape(-1, 3).astype(np.float32).mean(axis=0)
        r, g, b = (float(x) for x in rgb)
        brightness = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0
        warmth = float(np.clip(0.5 + (r - b) / 160.0, 0.0, 1.0))
    else:
        brightness, warmth = 0.0, 0.5

    desc = {
        "duration": round(float(duration), 3),
        "width": int(info["width"]),
        "height": int(info["height"]),
        "fps": round(float(info["fps"]), 3),
        "shots": shots,
        "motion": round(motion, 3),
        "brightness": round(float(np.clip(brightness, 0, 1)), 3),
        "warmth": round(warmth, 3),
    }
    result = {"describe": desc, "motion_curve": motion_curve, "probe": info}
    with _cache_lock:
        if len(_cache) > 32:
            _cache.clear()
            _key_locks.clear()
        _cache[key] = result
    return result


def describe(clip_path: str | os.PathLike) -> dict:
    """{"duration", "width", "height", "fps", "shots": [{"start", "end"}], "motion", "brightness", "warmth"}."""
    return analyze(clip_path)["describe"]


if __name__ == "__main__":
    import json
    import sys
    import time

    for p in sys.argv[1:]:
        t0 = time.perf_counter()
        d = describe(p)
        print(json.dumps(d), f"({time.perf_counter() - t0:.2f}s)")
