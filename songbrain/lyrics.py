"""Word timing for lyrics through ElevenLabs forced alignment.

Endpoint and fields as documented by ElevenLabs (read 2026-12-12):
  https://elevenlabs.io/docs/api-reference/forced-alignment/create
    POST https://api.elevenlabs.io/v1/forced-alignment, multipart/form-data, fields `file` (audio) and `text`.
    Response: {"characters": [...], "words": [{"text", "start", "end", "loss"}], "loss"}; times in seconds.
  https://elevenlabs.io/docs/api-reference/authentication
    The key goes in the `xi-api-key` header.

Without ELEVENLABS_API_KEY (environment, or the repo's .env) `align` returns [] and makes no call.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

URL = "https://api.elevenlabs.io/v1/forced-alignment"
REPO_ROOT = Path(__file__).resolve().parents[1]


def _api_key() -> str | None:
    key = os.environ.get("ELEVENLABS_API_KEY")
    if key:
        return key.strip() or None
    env = REPO_ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == "ELEVENLABS_API_KEY":
                value = value.strip().strip('"').strip("'")
                return value or None
    return None


def _compressed(audio_path: str, tmp: Path) -> Path:
    """A small mono mp3 of the audio (a 3-minute wav is ~30 MB; the mp3 is ~1.5 MB). Falls back to the original."""
    if not shutil.which("ffmpeg"):
        return Path(audio_path)
    out = tmp / "align.mp3"
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(audio_path),
                           "-vn", "-ac", "1", "-ar", "22050", "-b:a", "64k", str(out)], capture_output=True)
    return out if proc.returncode == 0 and out.exists() else Path(audio_path)


def align(audio_path, lyrics_text) -> list:
    """[{text, start, end}] for each lyric word, or [] without a key, without lyrics, or on any failure."""
    key = _api_key()
    if not key or not lyrics_text or not str(lyrics_text).strip():
        return []
    try:
        with tempfile.TemporaryDirectory() as d:
            f = _compressed(str(audio_path), Path(d))
            with open(f, "rb") as fh:
                resp = httpx.post(URL, headers={"xi-api-key": key},
                                  files={"file": (f.name, fh, "audio/mpeg" if f.suffix == ".mp3" else
                                                  "application/octet-stream")},
                                  data={"text": str(lyrics_text)}, timeout=180.0)
        if resp.status_code != 200:
            print(f"lyrics.align: ElevenLabs answered HTTP {resp.status_code}", file=sys.stderr)
            return []
        words = resp.json().get("words", [])
    except (httpx.HTTPError, OSError, ValueError) as e:
        print(f"lyrics.align: failed ({type(e).__name__})", file=sys.stderr)
        return []
    out = []
    for w in words:
        try:
            text = str(w["text"]).strip()
            if text:
                out.append({"text": text, "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)})
        except (KeyError, TypeError, ValueError):
            continue
    # An alignment that puts the words on top of each other (seen on audio with no singing) is worse than none:
    # the cutter would treat those spots as words. Drop it.
    if len(out) >= 3:
        lengths = sorted(w["end"] - w["start"] for w in out)
        if lengths[len(lengths) // 2] < 0.03:
            print("lyrics.align: timings are degenerate (no sung words found?), ignored", file=sys.stderr)
            return []
    return out
