"""Join two to six phone clips, in order, into one source clip for the render.

`join_clips(paths, out)` writes one H.264 mp4 and returns {"duration", "parts": [{"start", "end"}], "width",
"height"}. Blocking and thread-safe: no module state, unique temp names, written to a temp file and moved into place.

Every part is normalised the way sync/render.py normalises its source, with the render's own helpers: rotation by
hand (-noautorotate + transpose, so the joined file carries no rotation), HDR (HLG/PQ) to SDR bt709 (scale_vt on the
GPU, colorspace in software as the fallback), timestamps from zero, a 30 fps grid, square pixels, yuv420p. The frame
takes the orientation of the first part (1080x1920 or 1920x1080); other parts are scaled to fill and centre-cropped.
Each part keeps its own sound; a part without sound gets silence for its length. One ffmpeg run, `concat` at the end.

The part boundaries are also written to `<out>.parts.json` (with the file's size), and sync/clipinfo.py adds them as
certain cuts: two similar-looking parts can join without a jump the shot detector would see.
"""
from __future__ import annotations

import json
import os
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common.paths import to_abs
from sync.clipinfo import parts_sidecar
from sync.probe import probe, resolve
from sync.render import FPS, _encoders, _even, _hdr_modes, _hw_input_args, _normalise_steps

MIN_PARTS, MAX_PARTS = 2, 6
PORTRAIT, LANDSCAPE = (1080, 1920), (1920, 1080)


class JoinError(Exception):
    """A part that cannot be joined: `index` is the 0-based part, `reason` a short English line for the log."""

    def __init__(self, index: int, reason: str):
        super().__init__(f"part {index + 1}: {reason}")
        self.index = index
        self.reason = reason


def _sar(s: str | None) -> float:
    """ffprobe's sample_aspect_ratio ("1:1", "4:3", "0:1" when unknown) as a number; 1.0 when unknown."""
    try:
        a, b = (float(x) for x in (s or "").replace("/", ":").split(":"))
    except ValueError:
        return 1.0
    return a / b if a > 0 and b > 0 else 1.0


def _part_facts(index: int, path: Path) -> dict:
    """probe() plus the video stream's own length and pixel aspect; JoinError when it is not a usable video."""
    if not path.is_file():
        raise JoinError(index, "file not found")
    try:
        info = probe(path)
    except ValueError:
        raise JoinError(index, "no video stream") from None
    except (subprocess.CalledProcessError, json.JSONDecodeError, OSError):
        raise JoinError(index, "cannot be read") from None
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=duration,sample_aspect_ratio", "-of", "json", str(path)],
                         capture_output=True, text=True)
    stream = {}
    try:
        stream = (json.loads(out.stdout or "{}").get("streams") or [{}])[0]
    except ValueError:
        pass
    try:
        vdur = float(stream.get("duration") or 0.0)
    except ValueError:
        vdur = 0.0
    vdur = vdur or float(info["duration"] or 0.0)  # the container's length when the stream has none
    if vdur <= 0 or info["raw_width"] <= 0 or info["raw_height"] <= 0:
        raise JoinError(index, "no video frames")
    sar = _sar(stream.get("sample_aspect_ratio"))
    shown_w = info["raw_width"] * sar  # displayed size, before rotation
    w, h = (info["raw_height"], shown_w) if info["rotation"] in (90, 270) else (shown_w, info["raw_height"])
    return {**info, "sar": sar, "shown_w": w, "shown_h": h, "frames": max(1, int(round(vdur * FPS)))}


def _part_graph(i: int, f: dict, tw: int, th: int, hdr_mode: str) -> str:
    """[i:v] (and [i:a]) to [v{i}][a{i}]: upright, SDR, filling tw x th, 30 fps, exactly f["frames"] frames."""
    mode = hdr_mode if f["hdr"] else "none"
    n = f["frames"]
    timing = ["setpts=PTS-STARTPTS", f"fps={FPS}", "tpad=stop_mode=clone:stop=3", f"trim=end_frame={n}"]
    if mode == "vt" or abs(f["sar"] - 1.0) > 1e-3:
        # scale to cover first (on the GPU for HDR; non-square pixels need it too), then the centre crop
        s = max(tw / f["shown_w"], th / f["shown_h"])
        sw, sh = max(tw, _even(f["shown_w"] * s)), max(th, _even(f["shown_h"] * s))
        rw, rh = (sh, sw) if f["rotation"] in (90, 270) else (sw, sh)
        steps = _normalise_steps(f, rw, rh, mode)
        if mode != "vt" and (rw, rh) == (f["raw_width"], f["raw_height"]):
            steps.insert(0, f"scale={rw}:{rh}:flags=bicubic")  # non-square pixels at the same storage size
        steps += timing + [f"crop={tw}:{th}:{(sw - tw) // 2}:{(sh - th) // 2}"]
    else:
        # square pixels: upright at the stored size, crop to the frame's shape, then one scale to tw x th
        steps = _normalise_steps(f, f["raw_width"], f["raw_height"], mode) + timing
        W, H = int(round(f["shown_w"])), int(round(f["shown_h"]))
        if W * th > H * tw:
            cw, ch = min(W, _even(H * tw / th)), H
        else:
            cw, ch = W, min(H, _even(W * th / tw))
        if (cw, ch) != (W, H):
            steps.append(f"crop={cw}:{ch}:{(W - cw) // 2}:{(H - ch) // 2}")
        if (cw, ch) != (tw, th):
            steps.append(f"scale={tw}:{th}:flags=bicubic")
    steps += ["setsar=1", "format=yuv420p", "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"]
    d = n / FPS
    if f["has_audio"]:
        audio = (f"[{i}:a:0]asetpts=PTS-STARTPTS,aresample=48000,"
                 f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                 f"atrim=end={d:.6f},apad=whole_dur={d:.6f}[a{i}]")
    else:
        audio = f"anullsrc=r=48000:cl=stereo,atrim=end={d:.6f}[a{i}]"
    return f"[{i}:v:0]{','.join(steps)}[v{i}];{audio}"


def _first_bad_part(paths: list[Path]) -> int | None:
    """The first part whose video does not decode, when the joint run failed."""
    for i, p in enumerate(paths):
        proc = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(p), "-map", "0:v:0", "-frames:v", "5",
                               "-f", "null", "-"], capture_output=True, text=True)
        if proc.returncode != 0:
            return i
    return None


def join_clips(paths: list[Path], out: Path) -> dict:
    """Join 2 to 6 clips in the given order into one H.264 mp4 at `out`.

    Returns {"duration": float, "parts": [{"start": float, "end": float}], "width": int, "height": int}.
    Raises JoinError(index, reason) for a part that cannot be read or has no video, ValueError for a wrong count.
    """
    paths = [resolve(p) for p in paths]
    if not MIN_PARTS <= len(paths) <= MAX_PARTS:
        raise ValueError(f"join takes {MIN_PARTS} to {MAX_PARTS} clips, got {len(paths)}")
    with ThreadPoolExecutor(min(len(paths), 6)) as ex:
        facts = list(ex.map(lambda ip: _part_facts(*ip), enumerate(paths)))  # raises the first JoinError
    first = facts[0]
    tw, th = LANDSCAPE if first["shown_w"] > first["shown_h"] else PORTRAIT

    frames = [f["frames"] for f in facts]
    bounds = [0]
    for n in frames:
        bounds.append(bounds[-1] + n)
    parts = [{"start": round(a / FPS, 3), "end": round(b / FPS, 3)} for a, b in zip(bounds[:-1], bounds[1:])]
    total = bounds[-1] / FPS

    out = to_abs(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    tmp = out.with_name(f".{out.stem}.{token}.tmp.mp4")
    side_tmp = out.with_name(f".{out.stem}.{token}.parts.tmp")
    try:
        last_err = ""
        done = False
        for hdr_mode in _hdr_modes(any(f["hdr"] for f in facts)):
            inputs: list[str] = []
            for f, p in zip(facts, paths):
                inputs += ["-noautorotate", *_hw_input_args(hdr_mode if f["hdr"] else "none"), "-i", str(p)]
            graph = ";".join(_part_graph(i, f, tw, th, hdr_mode) for i, f in enumerate(facts))
            graph += ";" + "".join(f"[v{i}][a{i}]" for i in range(len(facts)))
            graph += f"concat=n={len(facts)}:v=1:a=1[vout][aout]"
            for enc in _encoders(intermediate=True):
                cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *inputs,
                       "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
                       *enc, "-pix_fmt", "yuv420p", "-r", str(FPS),
                       "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                       "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                       "-t", f"{total:.6f}", "-movflags", "+faststart", str(tmp)]
                proc = subprocess.run(cmd, capture_output=True, text=True)
                if proc.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
                    done = True
                    break
                last_err = (proc.stderr or "").strip()[-600:]
            if done:
                break
        if not done:
            bad = _first_bad_part(paths)
            if bad is not None:
                raise JoinError(bad, "video cannot be decoded")
            raise RuntimeError(f"ffmpeg join failed: {last_err}")

        result = {"duration": round(total, 3), "parts": parts, "width": tw, "height": th}
        # the sidecar first, so an analysis of the new file always finds its parts; its size ties it to the file
        side_tmp.write_text(json.dumps({**result, "size": tmp.stat().st_size}))
        os.replace(side_tmp, parts_sidecar(out))
        os.replace(tmp, out)
        return result
    finally:
        for leftover in (tmp, side_tmp):
            if leftover.exists():
                try:
                    leftover.unlink()
                except OSError:
                    pass
