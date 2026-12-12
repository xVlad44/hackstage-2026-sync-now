"""The media half of the API: clips, match, render jobs, media files with HTTP ranges, health.

Shapes are in CONTRACTS.md (sections 3, 4, 7). Seats are imported lazily through `api.jobs.load_seat`, so a
missing seat answers 503 naming it instead of stopping the server.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.datastructures import UploadFile

from api import pins
from api.jobs import SeatUnavailable, call_seat, explains, load_seat, media_url, recent_songs, store
from common.paths import data_dir, to_abs, to_rel

router = APIRouter()

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
CHUNK = 1024 * 1024
MEDIA_KINDS = ("renders", "cuts", "clips")
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".3gp", ".3g2", ".webm", ".mkv", ".avi", ".hevc"}
EXT_BY_TYPE = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/x-m4v": ".m4v",
    "video/3gpp": ".3gp",
    "video/3gpp2": ".3g2",
    "video/webm": ".webm",
    "video/x-matroska": ".mkv",
    "video/x-msvideo": ".avi",
}
CONTENT_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/x-m4v",
    ".mov": "video/quicktime",
    ".3gp": "video/3gpp",
    ".3g2": "video/3gpp2",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".json": "application/json",
}
CLIP_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
KIND_RE = re.compile(r"[^a-z0-9_]")


# ---------------------------------------------------------------- helpers

_duration_cache: dict[tuple[str, float], float] = {}
_duration_lock = threading.Lock()


def probe_duration(path: Path) -> float | None:
    """Container duration in seconds via ffprobe, cached by path and mtime; None when unreadable."""
    try:
        key = (str(path), path.stat().st_mtime)
    except OSError:
        return None
    with _duration_lock:
        if key in _duration_cache:
            return _duration_cache[key]
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        dur = float(json.loads(out.stdout or "{}").get("format", {}).get("duration"))
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        return None
    dur = round(dur, 3)
    with _duration_lock:
        _duration_cache[key] = dur
    return dur


def clips_dir() -> Path:
    d = data_dir() / "clips"
    d.mkdir(parents=True, exist_ok=True)
    return d


def preloaded_dir() -> Path:
    return clips_dir() / "preloaded"


def list_preloaded() -> list[Path]:
    d = preloaded_dir()
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS)


def resolve_clip(clip_id: str | None = None, clip_path: str | None = None) -> str | None:
    """The clip's path relative to data/, or None when neither is given. 404 when it does not exist."""
    if clip_id:
        if not CLIP_ID_RE.match(clip_id):
            raise HTTPException(400, f"bad clip_id: {clip_id!r}")
        hits = sorted(p for p in clips_dir().glob(f"{clip_id}.*") if p.is_file())
        if not hits:
            raise HTTPException(404, f"no clip with id {clip_id!r}")
        return to_rel(hits[0])
    if clip_path:
        base = clips_dir().resolve()
        target = to_abs(clip_path).resolve()
        if not target.is_relative_to(base):
            raise HTTPException(400, "clip_path must point inside data/clips")
        if not target.is_file():
            raise HTTPException(404, f"no clip at {clip_path!r}")
        return to_rel(target)
    return None


def pick_preloaded(name: str | None) -> str:
    clips = list_preloaded()
    if not clips:
        raise HTTPException(409, "no pre-loaded clips in data/clips/preloaded")
    if name:
        wanted = Path(name).name
        for p in clips:
            if wanted in (p.name, p.stem):
                return to_rel(p)
        raise HTTPException(404, f"no pre-loaded clip named {name!r}")
    return to_rel(clips[0])


def all_categories() -> list[dict]:
    """[{"id", "label"}] from api.commerce.labels.CATEGORIES (id -> (label, noun)); [] when it does not import.

    songbrain never imports api.commerce, so the list is read here and handed to the matcher."""
    try:
        from api.commerce.labels import CATEGORIES
    except Exception:  # noqa: BLE001 - the commerce half may be missing; the match works without categories
        return []
    return [{"id": cid, "label": entry[0]} for cid, entry in CATEGORIES.items()]


def known_category(category: str | None, categories: list[dict]) -> str | None:
    """The request's category id when it is one of `categories`; unknown ids are dropped."""
    cid = (category or "").strip()
    return cid if cid and any(c["id"] == cid for c in categories) else None


def customer_kind_id(kind: str | None) -> str:
    """Any kind is accepted (local_brand and kinds added later): lower-case letters, digits and _; else agency."""
    return KIND_RE.sub("", str(kind or "").strip().lower())[:40] or "agency"


NO_DETECTION = {"id": None, "label": None, "source": None, "confidence": None, "why": None}
# songbrain.match's values, repeated here for answers built without it (a pin, an older matcher).
OTHER_CATEGORY = "other"
CONFLICT_CONFIDENCE = 0.6

# Who chose the songs (the explain record's "source"; the match log's "picked_by") and how the phone says it.
PICKED_BY_LABELS = {
    "model": "Ales de model",
    "features": "Ales după măsurători audio",
    "pin": "O rulare salvată din repetiție",
}


def picked_by(result: dict) -> str:
    """"model", "features" or "pin": the source of the match's explain record; "features" when it has none."""
    explain = result.get("explain") if isinstance(result.get("explain"), dict) else {}
    source = explain.get("source")
    return source if source in PICKED_BY_LABELS else "features"


def _confirm_without_matcher(detected: dict, sent: str | None, confirmed: bool, used: str | None) -> dict:
    """category_confirm when songbrain.match cannot give it: the same rule, the detected category as the only
    suggestion."""
    if sent and (confirmed or used == sent):
        return {"needed": False, "reason": None, "suggestions": []}
    cid, confidence = detected.get("id"), detected.get("confidence")
    if cid and isinstance(confidence, (int, float)) and confidence >= CONFLICT_CONFIDENCE:
        return {"needed": False, "reason": None, "suggestions": []}
    return {"needed": True, "reason": "low_confidence" if cid else "no_signal",
            "suggestions": [{"id": cid, "label": detected.get("label") or cid}] if cid else []}


def complete_category_fields(result: dict, brief: str | None, category: str | None, confirmed: bool,
                             categories: list[dict], texts: tuple = ()) -> None:
    """Make sure the answer holds detected_category, category_used (never null: "other" when nothing was sent or
    told), category_conflict and category_confirm, whatever built it (the matcher, a pin saved before these
    fields existed, a stand-in). What is already there is kept."""
    if not isinstance(result.get("detected_category"), dict):
        result["detected_category"] = dict(NO_DETECTION)
    detected = result["detected_category"]
    if not result.get("category_used"):
        result["category_used"] = category or detected.get("id") or OTHER_CATEGORY
    result.setdefault("category_conflict", None)  # {"sent", "detected"} when the clip showed another product
    if isinstance(result.get("category_confirm"), dict):
        return
    try:
        rule = load_seat("songbrain.match", "category_confirm")
        result["category_confirm"] = rule(detected, sent=category, confirmed=confirmed,
                                          used=result["category_used"], texts=[brief, *texts],
                                          categories=categories)
    except Exception:  # noqa: BLE001  the question is a help for the phone; never fail a match over it
        logging.getLogger("sync_now.api").info("category_confirm from the API's own rule", exc_info=True)
        result["category_confirm"] = _confirm_without_matcher(detected, category, confirmed,
                                                              result["category_used"])


def _pin_picked_for_another(pin: dict, category: str | None) -> bool:
    """True when the pinned run's clip most likely beat the category sent (the look saw frames and read another
    category with confidence CONFLICT_CONFIDENCE or more): its songs were picked for that other category."""
    det = pin.get("detected_category") if isinstance(pin.get("detected_category"), dict) else {}
    confidence = det.get("confidence")
    return bool(pin.get("saw_frames") and det.get("source") == "model" and det.get("id") and category
                and det.get("id") != category and isinstance(confidence, (int, float))
                and confidence >= CONFLICT_CONFIDENCE)


def pinned_match(brief: str | None, clip_path: str | None, clip_length: float | None, category: str | None,
                 categories: list[dict], confirmed: bool = False) -> dict | None:
    """The replayed result when this exact scenario has a pin (api/pins.py), else None. Never fails a request: any
    error while reading or replaying a pin means the live pick answers. With `confirmed` (the customer corrected
    the category), a pin whose songs were picked for the category its clip showed is not replayed."""
    try:
        pin = pins.lookup(brief, clip_path, category)
        if pin is None:
            return None
        if confirmed and _pin_picked_for_another(pin, category):
            logging.getLogger("sync_now.api").info("pin %s skipped: picked for another category than the one "
                                                   "the customer confirmed", pin.get("key"))
            return None
        result = pins.replay(pin, brief, clip_path, clip_length, categories)
        if result is None:
            logging.getLogger("sync_now.api").warning("pin %s ignored: none of its songs is still on offer",
                                                      pin.get("key"))
        return result
    except Exception:  # noqa: BLE001  a pin is a shortcut; the live pick is always there behind it
        logging.getLogger("sync_now.api").warning("pin lookup failed; picking live", exc_info=True)
        return None


def run_match(brief: str | None, clip_path: str | None, customer_kind: str, clip_length: float | None,
              category: str | None = None, category_confirmed: bool = False) -> dict:
    """Call the matcher with the category list and the songs shown by the last calls (`recent`), then remember
    this call's songs. The result always holds "detected_category", "category_used" (never null),
    "category_conflict", "category_confirm", "picked_by", "picked_by_label" and "pinned".

    No category is the normal case: the matcher detects it. `category_confirmed` with a known category (the
    customer corrected it): that category is used whatever the clip shows.

    When the request's scenario has a pin (same brief normalised, same clip bytes, same category sent), the pin is
    replayed instead: no model call, no `recent` in or out; "picked_by" is "pin"."""
    started = time.time()
    categories = all_categories()
    category = known_category(category, categories)
    confirmed = bool(category_confirmed and category)
    replayed = pinned_match(brief, clip_path, clip_length, category, categories, confirmed)
    if replayed is not None:
        # Pins saved before these fields existed replay too: everything new is filled here, at replay time.
        explain = replayed.get("explain") if isinstance(replayed.get("explain"), dict) else {}
        complete_category_fields(replayed, brief, category, confirmed, categories,
                                 texts=(explain.get("clip_summary"),))
        if confirmed:
            replayed["category_conflict"] = None
        replayed["picked_by"] = picked_by(replayed)
        replayed["picked_by_label"] = PICKED_BY_LABELS[replayed["picked_by"]]
        log_match(brief, clip_path, customer_kind, category, [], replayed, time.time() - started,
                  pin_key=explain.get("pin_key"), category_confirmed=confirmed)
        return replayed
    kwargs: dict[str, Any] = {"brief": brief, "clip_path": clip_path, "customer_kind": customer_kind,
                              "clip_length": clip_length}
    if category:
        kwargs["category"] = category  # only when set, so a matcher without the parameter keeps working
    if confirmed:
        kwargs["category_confirmed"] = True  # the same: only when set
    if categories:
        kwargs["categories"] = categories
    recent = recent_songs.ids()
    if recent:
        kwargs["recent"] = recent
    result = call_seat("songbrain.match", "match", **kwargs)
    if not isinstance(result, dict) or not isinstance(result.get("candidates"), list):
        raise SeatUnavailable("songbrain.match.match", "returned no 'candidates' list")
    recent_songs.add([c.get("song_id") for c in result["candidates"] if isinstance(c, dict)])
    complete_category_fields(result, brief, category, confirmed, categories)
    result["picked_by"] = picked_by(result)
    result["picked_by_label"] = PICKED_BY_LABELS[result["picked_by"]]
    result["pinned"] = False
    log_match(brief, clip_path, customer_kind, category, recent, result, time.time() - started,
              category_confirmed=confirmed)
    return result


def log_match(brief: str | None, clip_path: str | None, customer_kind: str, category: str | None,
              recent: list[str], result: dict, elapsed: float, pin_key: str | None = None,
              category_confirmed: bool = False) -> None:
    """One line per pick in data/logs/match.jsonl (local only, like everything under data/), so a pick someone
    calls wrong can be traced: what was asked, who picked, what came back. Never fails a request.
    `picked_by` is "model", "features" or "pin" (then `pin_key` names the pin): the answer's own value.
    tools/demo_pin.py pins a line."""
    try:
        explain = result.get("explain") if isinstance(result.get("explain"), dict) else {}
        line = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "elapsed_s": round(elapsed, 2),
            "brief": brief, "clip_path": clip_path, "customer_kind": customer_kind, "category_sent": category,
            "category_confirmed": category_confirmed,
            "category_used": result.get("category_used"), "detected_category": result.get("detected_category"),
            "category_conflict": result.get("category_conflict"),
            "category_confirm_needed": (result.get("category_confirm") or {}).get("needed"),
            "picked_by": result.get("picked_by") or picked_by(result), "backend": explain.get("backend"),
            "saw_frames": explain.get("saw_frames"), "clip_summary": explain.get("clip_summary"),
            "note": explain.get("note"), "recent": recent, "pin_key": pin_key,
            # The two model calls: the look at the clip's frames, then the text-only pick.
            "look": result.get("look") or explain.get("look") or "none",
            "look_elapsed_s": result.get("look_elapsed_s", explain.get("look_elapsed_s")),
            "pick_elapsed_s": result.get("pick_elapsed_s", explain.get("pick_elapsed_s")),
            "candidates":[{"song_id": c.get("song_id"), "score": c.get("score"),
                            "reason": (c.get("reasons") or [None])[0]}
                           for c in result["candidates"] if isinstance(c, dict)],
        }
        folder = data_dir() / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / "match.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001  a log line must never break a pick
        logging.getLogger("sync_now.api").warning("could not write the match log", exc_info=True)


# ---------------------------------------------------------------- clips


@router.post("/api/clips")
async def upload_clip(request: Request) -> dict:
    """Store a clip from the multipart field `file` (up to 200 MB). Returns clip_id, clip_path, duration."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_UPLOAD_BYTES + CHUNK:
        raise HTTPException(413, "the clip is larger than 200 MB")
    form = await request.form(max_files=1, max_fields=10)
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        raise HTTPException(422, "send the video in the multipart field 'file'")

    suffix = Path(upload.filename or "").suffix.lower()
    if suffix not in VIDEO_EXTS:
        suffix = EXT_BY_TYPE.get((upload.content_type or "").split(";")[0].strip().lower(), ".mp4")
    clip_id = "c_" + uuid.uuid4().hex[:10]
    dest = clips_dir() / f"{clip_id}{suffix}"

    def _save() -> int:
        written = 0
        upload.file.seek(0)
        with open(dest, "wb") as out:
            while chunk := upload.file.read(CHUNK):
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    break
                out.write(chunk)
        return written

    try:
        written = await run_in_threadpool(_save)
    finally:
        await upload.close()
    if written > MAX_UPLOAD_BYTES:
        dest.unlink(missing_ok=True)
        raise HTTPException(413, "the clip is larger than 200 MB")
    if written == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(422, "the uploaded file is empty")
    duration = await run_in_threadpool(probe_duration, dest)
    if duration is None:
        dest.unlink(missing_ok=True)
        raise HTTPException(422, "the file is not a video ffprobe can read")
    rel = to_rel(dest)
    return {"clip_id": clip_id, "clip_path": rel, "duration": duration, "url": media_url(rel), "bytes": written}


@router.get("/api/preloaded-clips")
def preloaded_clips() -> dict:
    out = []
    for p in list_preloaded():
        rel = to_rel(p)
        out.append({"name": p.stem, "file": p.name, "clip_path": rel, "url": media_url(rel),
                    "duration": probe_duration(p)})
    return {"clips": out}


# ---------------------------------------------------------------- match and render


class MatchBody(BaseModel):
    brief: str | None = None
    clip_id: str | None = None
    clip_path: str | None = None
    customer_kind: str = "agency"  # any kind: local_brand, festival_sponsor, creator_brand_deal, agency, ...
    # Normally absent: the industry is detected from the clip or the brief. A category id when the customer chose
    # or corrected one, e.g. "tech" (api/commerce/labels.py).
    category: str | None = None
    # True when the customer corrected the category on the results screen: then `category` wins over the clip.
    category_confirmed: bool | None = None


class RenderBody(BaseModel):
    clip_id: str | None = None
    clip_path: str | None = None
    cut: dict[str, Any]
    output: dict[str, Any] | None = None


class MatchAndRenderBody(MatchBody):
    preloaded: str | None = None
    output: dict[str, Any] | None = None


# Pre-loaded clips made by tools/make_test_media.py: test patterns, never shown to the picker.
STAND_IN_CLIPS = {"un_singur_cadru.mp4", "trei_cadre.mp4"}


def _brief(text: str | None) -> str | None:
    text = (text or "").strip()
    return text or None


@router.post("/api/match")
def match(body: MatchBody) -> dict:
    brief = _brief(body.brief)
    clip = resolve_clip(body.clip_id, body.clip_path)
    if not brief and not clip:
        raise HTTPException(422, "send a brief, a clip_id or a clip_path")
    clip_length = probe_duration(to_abs(clip)) if clip else None
    t0 = time.perf_counter()
    result = run_match(brief, clip, customer_kind_id(body.customer_kind), clip_length, body.category,
                       bool(body.category_confirmed))
    result.setdefault("elapsed_s", round(time.perf_counter() - t0, 3))
    return result


@router.post("/api/render")
def render(body: RenderBody) -> dict:
    clip = resolve_clip(body.clip_id, body.clip_path)
    if not clip:
        raise HTTPException(422, "send a clip_id or a clip_path")
    job_id = store.submit(clip, body.cut, body.output)
    return {"job_id": job_id}


@router.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = store.get(job_id)
    if job is None:
        raise HTTPException(404, f"no job {job_id!r}")
    return job


@router.post("/api/match-and-render")
def match_and_render(body: MatchAndRenderBody) -> dict:
    """One call for the phone: match, then start a render for every candidate at once (decision 3)."""
    brief = _brief(body.brief)
    clip = resolve_clip(body.clip_id, body.clip_path)
    if not brief and not clip and not (body.preloaded or "").strip():
        raise HTTPException(422, "send a brief, a clip_id, a clip_path or a pre-loaded clip's name")
    used_preloaded = clip is None  # a pre-loaded clip named in the request also works with no brief
    if used_preloaded:
        clip = pick_preloaded(body.preloaded)  # decision 7: a typed brief plays over a pre-loaded clip
    load_seat("sync.render", "render")  # fail fast, before the match, when the renderer is missing
    clip_length = probe_duration(to_abs(clip))
    t0 = time.perf_counter()
    # With a model configured the matcher asks it once, here, before any render starts (SYNC_NOW_PICK).
    kind = customer_kind_id(body.customer_kind)
    # The picker sees the customer's own clip. A pre-loaded clip is shown to it only when the request names one
    # that is real footage; the generated test patterns are stand-ins for a typed brief and tell it nothing.
    named = (body.preloaded or "").strip()
    show_clip = not used_preloaded or (bool(named) and Path(clip).name not in STAND_IN_CLIPS)
    result = run_match(brief, clip if show_clip else None, kind, clip_length, body.category,
                       bool(body.category_confirmed))
    picked = result.pop("explain", None)
    match_s = round(time.perf_counter() - t0, 3)
    for cand in result["candidates"]:
        cut = cand.get("cut")
        if not isinstance(cut, dict):
            raise SeatUnavailable("songbrain.match.match", f"candidate {cand.get('song_id')!r} has no cut")
        cand["job_id"] = store.submit(clip, cut, body.output)
    # When the model chose, its pick is the explanation: stored as finished at once ("done", or "failed" when the
    # pick fell back to features), no second call. Otherwise, as before, explain() runs on its own thread after the
    # renders have been queued, reading the clip the video plays over; the phone polls GET /api/explain/{id}.
    result["explain_id"] = None
    if isinstance(picked, dict):
        result["explain_id"] = explains.put_finished(picked)
    elif result["candidates"]:
        for_model = [{k: v for k, v in c.items() if k != "job_id"} for c in result["candidates"]]
        result["explain_id"] = explains.start(brief, clip, kind, for_model)
    result["clip_path"] = clip
    result["clip_url"] = media_url(clip)
    result["preloaded"] = used_preloaded
    result["match_elapsed_s"] = match_s
    return result


@router.get("/api/explain/{explain_id}")
def get_explain(explain_id: str) -> dict:
    rec = explains.get(explain_id)
    if rec is None:
        raise HTTPException(404, f"no explanation {explain_id!r}")
    return rec


# ---------------------------------------------------------------- media files


@router.api_route("/media/{kind}/{rel:path}", methods=["GET", "HEAD"])
def media(kind: str, rel: str) -> FileResponse:
    """data/renders, data/cuts and data/clips. Starlette's FileResponse answers Range with 206."""
    if kind not in MEDIA_KINDS:
        raise HTTPException(404, "not found")
    base = (data_dir() / kind).resolve()
    target = (base / rel).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise HTTPException(404, "not found")
    ctype = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
    return FileResponse(target, media_type=ctype, headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- health

HEALTH_SEATS = [
    ("songbrain.match", "match"),
    ("cutter.cut", "choose_cut"),
    ("cutter.cut", "render_cut"),
    ("sync.render", "render"),
    ("sync.clipinfo", "describe"),
]


@router.get("/api/health")
def health(request: Request) -> dict:
    seats: dict[str, dict] = {}
    for module, attr in HEALTH_SEATS:
        try:
            load_seat(module, attr)
            seats[f"{module}.{attr}"] = {"ok": True, "error": None}
        except SeatUnavailable as exc:
            seats[f"{module}.{attr}"] = {"ok": False, "error": exc.detail}
    commerce = getattr(request.app.state, "commerce", {"ok": False, "error": "not loaded"})
    seats["api.routes_commerce.router"] = commerce
    # The routers api/main.py adds when they import (accounts, insights, detect): name -> {ok, error}. Reported
    # only; they do not change "ok".
    extras = {name: {"ok": bool(v.get("ok")), "error": v.get("error")}
              for name, v in (getattr(request.app.state, "extras", None) or {}).items()}
    songs_dir = data_dir() / "songs"
    songs = len(list(songs_dir.glob("*/analysis.json"))) if songs_dir.is_dir() else 0
    clips = [p for p in clips_dir().iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS]
    web_dist = getattr(request.app.state, "web_dist", None)
    return {
        "ok": all(s["ok"] for s in seats.values()) and bool(shutil.which("ffmpeg")),
        "seats": seats,
        "extras": extras,
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "ffprobe": bool(shutil.which("ffprobe")),
        "songs": songs,
        "clips": len(clips),
        "preloaded_clips": len(list_preloaded()),
        "jobs": store.counts(),
        "web_dist": bool(web_dist and Path(web_dist()).joinpath("index.html").is_file()),
    }
