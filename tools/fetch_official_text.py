"""Fetch what each official video says about its song (title, description, tags), no audio.

Same allow-list and same basis as fetch_official_audio.py (rules Art. 9.1: material on the official channels of
Global Records roster artists, for the event only). The text goes to data/songs/<song_id>/video_text.json, which
is local only and deleted after the event; only our own short notes about a song go into the repo.

Run:  .venv/bin/python tools/fetch_official_text.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import yt_dlp

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.paths import data_dir  # noqa: E402

SPEC = json.loads((Path(__file__).parent / "official_songs.json").read_text(encoding="utf-8"))


def main() -> int:
    allowed = set(SPEC["allowed_channel_ids"])
    done = failed = 0
    with yt_dlp.YoutubeDL({"skip_download": True, "quiet": True, "no_warnings": True}) as ydl:
        for song in SPEC["songs"]:
            out = data_dir() / "songs" / song["song_id"] / "video_text.json"
            if out.exists():
                done += 1
                continue
            try:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={song['video_id']}", download=False)
            except Exception as exc:  # noqa: BLE001
                print(f"FAIL {song['song_id']}: {str(exc)[:100]}")
                failed += 1
                continue
            if info.get("channel_id") not in allowed:
                print(f"SKIP {song['song_id']}: not on the official channel")
                failed += 1
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps({
                "song_id": song["song_id"], "title": info.get("title"), "description": info.get("description"),
                "tags": info.get("tags"), "categories": info.get("categories"),
                "upload_date": info.get("upload_date"), "channel_id": info.get("channel_id"),
            }, ensure_ascii=False, indent=1), encoding="utf-8")
            done += 1
            time.sleep(1.0)
    print(f"{done} of {len(SPEC['songs'])} songs have video_text.json; {failed} failed")
    return 0 if not failed else 1


def captions() -> int:
    """The video's automatic captions (original language first) as plain text, to data/songs/<id>/captions.txt.
    Local only, like video_text.json. Songs whose captions are missing or empty are reported, not failed."""
    got = none = 0
    with yt_dlp.YoutubeDL({"skip_download": True, "quiet": True, "no_warnings": True}) as ydl:
        for song in SPEC["songs"]:
            out = data_dir() / "songs" / song["song_id"] / "captions.txt"
            if out.exists():
                got += 1
                continue
            try:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={song['video_id']}", download=False)
                if info.get("channel_id") not in set(SPEC["allowed_channel_ids"]):
                    continue
                tracks = {**(info.get("automatic_captions") or {}), **(info.get("subtitles") or {})}
                lang = next((k for k in tracks if k.endswith("-orig")), None) or next(
                    (k for k in ("ro", "en", "es") if k in tracks), None)
                fmt = next((f for f in tracks.get(lang, []) if f.get("ext") == "json3"), None) if lang else None
                if not fmt:
                    none += 1
                    continue
                data = json.loads(ydl.urlopen(fmt["url"]).read().decode("utf-8"))
                lines = []
                for event in data.get("events", []):
                    text = "".join(seg.get("utf8", "") for seg in event.get("segs") or []).strip()
                    if text and text not in ("[Music]", "[Muzică]", "[Música]") and (not lines or lines[-1] != text):
                        lines.append(text)
                if len(" ".join(lines).split()) < 25:
                    none += 1
                    continue
                out.write_text(f"# automatic captions, {lang}\n" + "\n".join(lines) + "\n", encoding="utf-8")
                got += 1
            except Exception as exc:  # noqa: BLE001
                print(f"captions FAIL {song['song_id']}: {str(exc)[:90]}")
                none += 1
            time.sleep(1.0)
    print(f"captions: {got} songs have text, {none} have none")
    return 0


if __name__ == "__main__":
    if "--captions" in sys.argv:
        raise SystemExit(captions())
    raise SystemExit(main())
