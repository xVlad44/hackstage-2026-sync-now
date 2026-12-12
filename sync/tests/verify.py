"""Checks on a rendered file, measured from the file itself: format by ffprobe, picture cuts by frame differences."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np

FRAME = 1 / 30


def ffprobe(path: str | Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def frame_diffs(path: str | Path, width: int = 64) -> np.ndarray:
    """Mean absolute difference between consecutive frames (downscaled RGB), index i = change into frame i."""
    info = ffprobe(path)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    w, h = int(v["width"]), int(v["height"])
    sh = max(2, int(round(width * h / w / 2)) * 2)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0",
                          "-vf", f"scale={width}:{sh}:flags=area,format=rgb24", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, dtype=np.uint8)
    n = fr.size // (width * sh * 3)
    fr = fr[: n * width * sh * 3].reshape(n, sh, width, 3).astype(np.float32)
    d = np.zeros(n, dtype=np.float32)
    d[1:] = np.abs(fr[1:] - fr[:-1]).mean(axis=(1, 2, 3))
    return d


def picture_cuts(path: str | Path) -> list[float]:
    """Times (s) of picture cuts in the output: frame-difference spikes far above the clip's normal motion."""
    d = frame_diffs(path)
    if d.size < 3:
        return []
    base = float(np.median(d[1:]))
    thr = max(10.0, 4.0 * base + 4.0)
    idx = [i for i in range(1, len(d)) if d[i] > thr]
    return [i * FRAME for i in idx]


def nearest(x: float, grid: list[float]) -> float:
    return min(abs(x - g) for g in grid) if grid else float("inf")
