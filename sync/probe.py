"""ffprobe helpers: the facts about a clip that the rest of sync/ needs (size after rotation, fps, HDR or not)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

HDR_TRANSFERS = {"arib-std-b67", "smpte2084"}  # HLG, PQ


def resolve(path: str | Path) -> Path:
    """A path from a JSON shape (relative to data/), or a path that exists as given (CLI use from the repo root)."""
    from common.paths import to_abs

    p = Path(path)
    if p.is_absolute():
        return p
    a = to_abs(p)
    if a.exists() or not p.exists():
        return a
    return p.resolve()


def _ratio(s: str | None) -> float:
    if not s or s in ("0/0", "N/A"):
        return 0.0
    if "/" in s:
        a, b = s.split("/", 1)
        try:
            return float(a) / float(b) if float(b) else 0.0
        except ValueError:
            return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _rotation(stream: dict) -> int:
    rot = 0
    for sd in stream.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                rot = int(round(float(sd["rotation"])))
            except (TypeError, ValueError):
                pass
    tag = (stream.get("tags") or {}).get("rotate")
    if tag and not rot:
        try:
            rot = int(tag)
        except ValueError:
            pass
    return rot % 360


def probe(path: str | Path) -> dict:
    """Video facts: width/height after rotation, raw size, fps, duration, rotation, colour info, has_audio."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    info = json.loads(out)
    streams = info.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise ValueError(f"no video stream in {path}")
    raw_w, raw_h = int(video.get("width") or 0), int(video.get("height") or 0)
    rot = _rotation(video)
    w, h = (raw_h, raw_w) if rot in (90, 270) else (raw_w, raw_h)
    fps = _ratio(video.get("avg_frame_rate")) or _ratio(video.get("r_frame_rate")) or 30.0
    if fps > 240 or fps < 1:
        fps = _ratio(video.get("r_frame_rate")) or 30.0
    dur = _ratio((info.get("format") or {}).get("duration")) or _ratio(video.get("duration"))
    transfer = (video.get("color_transfer") or "").lower()
    return {
        "width": w,
        "height": h,
        "raw_width": raw_w,
        "raw_height": raw_h,
        "rotation": rot,
        "fps": fps,
        "duration": dur,
        "codec": video.get("codec_name"),
        "pix_fmt": video.get("pix_fmt"),
        "color_transfer": transfer,
        "color_primaries": (video.get("color_primaries") or "").lower(),
        "color_space": (video.get("color_space") or "").lower(),
        "hdr": transfer in HDR_TRANSFERS,
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }
