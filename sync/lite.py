"""A light copy of a montage for slow connections: `<name>.lite.mp4` beside the file (`r_abc.mp4` ->
`r_abc.lite.mp4`), about 400 kbit/s in all.

One ffmpeg pass over the finished file: the longer side scaled to 768 px (aspect kept, even sizes: 9:16 gives
432x768, 4:5 614x768, 1:1 768x768; never upscaled), the same frame rate, libx264 veryfast CRF 30 capped at 330 kbit/s,
AAC 64 kbit/s 44.1 kHz stereo, +faststart. Written to a temp file and moved into place; thread-safe, no module state.
A phone's HDR clip (the customer's own, for the "original sound" playback) is brought to SDR bt709 the way the render
does it. A failed pass returns None, logs why and leaves no light file behind (an older one at that name is removed),
so the API's light address is null and the full file is used.
"""
from __future__ import annotations

import logging
import os
import subprocess
import uuid
from pathlib import Path

LITE_SUFFIX = ".lite.mp4"
LITE_SIDE = 768
TIMEOUT_S = 120

log = logging.getLogger("sync_now.lite")


def lite_path(path: str | os.PathLike) -> Path:
    """`renders/r_abc.mp4` -> `renders/r_abc.lite.mp4` (the API's `video_lite_url` uses the same rule)."""
    p = Path(path)
    return p.with_name(p.stem + LITE_SUFFIX)


def lite_size(width: int, height: int) -> tuple[int, int]:
    """The light frame: the longer side LITE_SIDE (never larger than the source), both sides even."""
    s = min(1.0, LITE_SIDE / max(width, height, 1))
    return max(2, int(round(width * s / 2)) * 2), max(2, int(round(height * s / 2)) * 2)


def make_lite(src: str | os.PathLike, dst: str | os.PathLike | None = None) -> Path | None:
    """Write the light copy of `src` to `dst` (default: beside it, `lite_path(src)`). Returns its path, or None when
    the pass failed (logged)."""
    from sync.probe import probe

    src = Path(src)
    dst = Path(dst) if dst is not None else lite_path(src)
    tmp = dst.with_name(f".{dst.stem}.{uuid.uuid4().hex}.tmp.mp4")
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        info = probe(src)  # the size as shown
        w, h = lite_size(int(info["width"]), int(info["height"]))
        out_args = ["-map", "0:v:0", "-map", "0:a:0?",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-maxrate", "330k", "-bufsize", "660k",
                    "-profile:v", "main", "-pix_fmt", "yuv420p",
                    "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                    "-c:a", "aac", "-b:a", "64k", "-ar", "44100", "-ac", "2",
                    "-movflags", "+faststart", str(tmp)]
        attempts = []
        if info["hdr"]:
            # a phone's HLG/PQ clip: the render's own HDR-to-SDR steps (GPU first, then software), turned by hand
            from sync.render import _hdr_modes, _hw_input_args, _normalise_steps

            rw, rh = (h, w) if info["rotation"] in (90, 270) else (w, h)
            for mode in _hdr_modes(True):
                steps = _normalise_steps(info, rw, rh, mode) + ["setsar=1", "format=yuv420p"]
                attempts.append(["-noautorotate", *_hw_input_args(mode), "-i", str(src), "-vf", ",".join(steps)])
        else:  # ffmpeg turns a rotated file upright itself
            attempts.append(["-i", str(src), "-vf", f"scale={w}:{h}:flags=bicubic,setsar=1,format=yuv420p"])
        err = ""
        for args in attempts:
            cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *args, *out_args]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S)
            if proc.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 0:
                os.replace(tmp, dst)
                return dst
            err = (proc.stderr or "").strip()[-300:] or f"ffmpeg exit {proc.returncode}"
        raise RuntimeError(err)
    except Exception as exc:  # noqa: BLE001 - the light copy is optional; the full file always stands
        log.warning("light copy of %s failed: %s: %s", src.name, type(exc).__name__, exc)
        try:
            dst.unlink(missing_ok=True)  # never leave an older light copy that no longer matches the file
        except OSError:
            pass
        return None
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
