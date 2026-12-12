"""Fetch the demo's songs from the official Global Records channel into data/songs/, and write the catalogue.

Why this is allowed: the rules (Art. 9.1) let teams use material published on the official channels of Global
Records artists, for the event only, and the organiser told the team on 12 Dec 2026 to take the songs from there
(no files were handed out). Every file's channel id is checked against the allow-list before it is kept.
The audio stays under data/ (never in git) and is deleted after the event (Art. 9.3).

Run:  .venv/bin/python tools/fetch_official_audio.py            # fetch what is missing, write data/catalogue.json
      .venv/bin/python -m songbrain.analyze --all               # then analyse them
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yt_dlp

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.paths import data_dir  # noqa: E402

SPEC = json.loads((Path(__file__).with_name("official_songs.json")).read_text(encoding="utf-8"))
ALLOWED = set(SPEC["allowed_channel_ids"])


def split_title(raw: str) -> tuple[str, str]:
    """'Artist x Artist - Title | Official Video' -> (artist, title)."""
    head = raw.split(" | ")[0].strip()
    artist, sep, title = head.partition(" - ")
    if not sep:
        return "", head
    title = re.sub(r"\s*\((Official[^)]*|Lyric[^)]*)\)\s*$", "", title.strip(), flags=re.I)
    return artist.strip(), title


def fetch(song: dict) -> dict | None:
    song_dir = data_dir() / "songs" / song["song_id"]
    meta_path = song_dir / "meta.json"
    if meta_path.exists() and any(song_dir.glob("master.*")):
        return json.loads(meta_path.read_text(encoding="utf-8"))
    url = f"https://www.youtube.com/watch?v={song['video_id']}"
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        print(f"FAIL {song['song_id']}: {str(e)[-80:]}")
        return None
    if info.get("channel_id") not in ALLOWED:
        print(f"SKIP {song['song_id']}: channel {info.get('channel')!r} ({info.get('channel_id')}) is not on the allow-list")
        return None
    song_dir.mkdir(parents=True, exist_ok=True)
    # YouTube sometimes answers 403 for one format or one moment: try the audio-only formats first, then a small
    # video file (ffmpeg reads its audio), with a short pause between tries.
    for attempt, fmt in enumerate(("bestaudio[ext=m4a]", "bestaudio", "bestaudio[ext=m4a]", "worst[height>=144]")):
        opts = {"quiet": True, "no_warnings": True, "format": fmt, "noplaylist": True, "retries": 2,
                "outtmpl": str(song_dir / "master.%(ext)s")}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
        except yt_dlp.utils.DownloadError as e:
            print(f"     {song['song_id']}: try {attempt + 1} ({fmt}) failed: {str(e)[-60:]}")
            for leftover in song_dir.glob("master.*"):
                leftover.unlink()
            time.sleep(4)
            continue
        break
    for leftover in song_dir.glob("*.part"):
        leftover.unlink()
    if not any(song_dir.glob("master.*")):
        shutil.rmtree(song_dir, ignore_errors=True)
        print(f"FAIL {song['song_id']}: nothing was written")
        return None
    artist, title = split_title(info.get("title") or song["song_id"])
    meta = {"song_id": song["song_id"], "title": title, "artist": artist, "source_url": url,
            "channel": info.get("channel"), "channel_id": info.get("channel_id"),
            "channel_verified": info.get("channel_is_verified"),
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "basis": "HACKSTAGE rules Art. 9.1, official channel; event use only; delete after the event"}
    if song.get("tempo_hint"):
        meta["tempo_hint"] = song["tempo_hint"]
    if song.get("notes"):
        meta["notes"] = song["notes"]
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return meta


def main() -> int:
    kept = []
    for song in SPEC["songs"]:
        meta = fetch(song)
        if meta:
            kept.append(song)
            print(f"ok   {song['song_id']:<18} {meta['artist']} - {meta['title']}  [{meta['channel']}]")
    catalogue = {"rules_example": True, "songs": [
        {"song_id": s["song_id"], "rights": s["rights"], "tier": s["tier"], "rules": dict(SPEC["example_rules"])}
        for s in kept]}
    (data_dir() / "catalogue.json").write_text(json.dumps(catalogue, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(kept)} of {len(SPEC['songs'])} songs in data/catalogue.json")
    return 0 if kept else 1


if __name__ == "__main__":
    raise SystemExit(main())
