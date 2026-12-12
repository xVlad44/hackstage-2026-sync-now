"""The media half of the API: clips, match, render jobs, media files with HTTP ranges, health.

Shapes are in CONTRACTS.md (sections 3, 4, 7). Seats are imported lazily through `api.jobs.load_seat`, so a
missing seat answers 503 naming it instead of stopping the server.
"""
from __future__ import annotations

import functools
import inspect
import json
import math
import logging
import os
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
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.datastructures import UploadFile

from api import pins
from api.jobs import (SeatUnavailable, call_seat, explains, load_seat, media_url, recent_songs, seat_message,
                      store)
from common.paths import data_dir, to_abs, to_rel

router = APIRouter()
log = logging.getLogger("sync_now.api")

# The longest stretch of a clip that is used, in seconds: 60 (the usual short-video lengths are 15, 30 and 60 s),
# or SYNC_NOW_MAX_CLIP_S when it is a number from 5 to 120 (read once; songbrain.match reads the same variable
# with the same rule for the longest cut). A longer clip is cut to its first MAX_CLIP_S seconds (a stream copy
# under data/clips/trimmed/) before it is matched and rendered; the answer says so in "clip_trimmed_to_s" and
# carries "clip_length_s" (the length used) and "max_clip_s" (this limit).
MAX_CLIP_ENV = "SYNC_NOW_MAX_CLIP_S"
DEFAULT_MAX_CLIP_S = 60.0
MAX_CLIP_RANGE = (5.0, 120.0)
# A montage over a clip longer than this renders its first candidate alone, before the other two (jobs.py `after`).
LEAD_FIRST_OVER_S = 20.0


def clip_limit_from_env(raw: str | None = None) -> float:
    """SYNC_NOW_MAX_CLIP_S when it is a number from 5 to 120, else DEFAULT_MAX_CLIP_S (logged). `raw` stands in for
    the environment in tests."""
    raw = os.environ.get(MAX_CLIP_ENV) if raw is None else raw
    if raw is None or not str(raw).strip():
        return DEFAULT_MAX_CLIP_S
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not (MAX_CLIP_RANGE[0] <= value <= MAX_CLIP_RANGE[1]):
        log.warning("%s=%r ignored: give a number of seconds from %g to %g; using %g", MAX_CLIP_ENV, raw,
                    *MAX_CLIP_RANGE, DEFAULT_MAX_CLIP_S)
        return DEFAULT_MAX_CLIP_S
    return value


MAX_CLIP_S = clip_limit_from_env()


# ---------------------------------------------------------------- errors a person may read


class MediaError(HTTPException):
    """An error the phone may show: a stable `code`, a Romanian `message` that says what to do next, and the
    technical text (`technical`), which goes to the log and to the answer's "detail", never into "message".

    Answered as {"error", "message", "detail"} by the routes here (see `friendly`). It is an HTTPException whose
    own detail is the Romanian message, so a caller outside these routes still shows a readable text."""

    def __init__(self, status: int, code: str, message: str, technical: str | None = None):
        super().__init__(status_code=status, detail=message)
        self.code, self.message, self.technical = code, message, technical


def error_response(exc: Exception) -> JSONResponse:
    if isinstance(exc, SeatUnavailable):
        log.warning("%s", exc)
        return JSONResponse(status_code=503, content={"error": "seat_unavailable", "seat": exc.seat,
                                                      "message": seat_message(exc.seat), "detail": exc.detail})
    assert isinstance(exc, MediaError)
    log.info("%s %s: %s", exc.status_code, exc.code, exc.technical or exc.message)
    return JSONResponse(status_code=exc.status_code,
                        content={"error": exc.code, "message": exc.message, "detail": exc.technical})


def friendly(fn):
    """Route decorator: MediaError and SeatUnavailable become {"error", "message", "detail"} answers."""
    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def run_async(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except (MediaError, SeatUnavailable) as exc:
                return error_response(exc)
        return run_async

    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (MediaError, SeatUnavailable) as exc:
            return error_response(exc)
    return run


CLIP_GONE = "Nu mai găsim clipul. Încarcă-l din nou sau alege un clip pregătit."
UNREADABLE = "Nu am putut citi fișierul. Filmează din nou sau alege un clip pregătit."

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
            raise MediaError(400, "bad_clip_id", CLIP_GONE, f"bad clip_id: {clip_id!r}")
        hits = sorted(p for p in clips_dir().glob(f"{clip_id}.*") if p.is_file())
        if not hits:
            raise MediaError(404, "clip_not_found", CLIP_GONE, f"no clip with id {clip_id!r}")
        return to_rel(hits[0])
    if clip_path:
        base = clips_dir().resolve()
        target = to_abs(clip_path).resolve()
        if not target.is_relative_to(base):
            raise MediaError(400, "bad_clip_path", CLIP_GONE, "clip_path must point inside data/clips")
        if not target.is_file():
            raise MediaError(404, "clip_not_found", CLIP_GONE, f"no clip at {clip_path!r}")
        return to_rel(target)
    return None


def pick_preloaded(name: str | None) -> str:
    clips = list_preloaded()
    if not clips:
        raise MediaError(409, "no_preloaded_clips",
                         "Nu avem clipuri pregătite pe acest server. Filmează un clip ca să continui.",
                         "no pre-loaded clips in data/clips/preloaded")
    if name:
        wanted = Path(name).name
        for p in clips:
            if wanted in (p.name, p.stem):
                return to_rel(p)
        raise MediaError(404, "preloaded_not_found", "Clipul pregătit ales nu mai există. Alege altul din listă.",
                         f"no pre-loaded clip named {name!r}")
    return to_rel(clips[0])


def is_stand_in(path: Path) -> bool:
    """True for a generated test pattern (tools/make_test_media.py), false for real footage. The generator writes
    its clips as data/clips/test_*.mp4 and copies two of them into the pre-loaded folder under the names in
    STAND_IN_CLIPS; a file with one of those names, a test_* name, or the same bytes as a data/clips/test_* file is
    a stand-in."""
    if path.name in STAND_IN_CLIPS or path.stem.startswith("test_"):
        return True
    try:
        size = path.stat().st_size
        sources = [p for p in clips_dir().glob("test_*") if p.is_file() and p.stat().st_size == size]
    except OSError:
        return False
    if not sources:
        return False
    mine = pins.clip_sha1(path)
    return mine is not None and any(pins.clip_sha1(p) == mine for p in sources)


def trimmed_dir() -> Path:
    return clips_dir() / "trimmed"


def _trim_first(src: Path, seconds: float) -> Path | None:
    """A stream copy of the first `seconds` of `src` under data/clips/trimmed/ (made once per source file and
    reused), or None when ffmpeg fails."""
    try:
        st = src.stat()
    except OSError:
        return None
    out = trimmed_dir() / f"{src.stem}.{st.st_size}.{st.st_mtime_ns}.first{seconds:g}s{src.suffix.lower()}"
    if out.is_file() and out.stat().st_size > 0:
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{uuid.uuid4().hex}{out.suffix}")
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(src), "-t", f"{seconds:.3f}",
           "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-map_metadata", "0", str(tmp)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size == 0:
            log.warning("could not trim %s to %g s: %s", src.name, seconds, (proc.stderr or "").strip()[-300:])
            return None
        os.replace(tmp, out)
        return out
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("could not trim %s to %g s: %s", src.name, seconds, exc)
        return None
    finally:
        tmp.unlink(missing_ok=True)


def capped_clip(rel: str) -> tuple[str, float | None, float | None]:
    """(the clip to match and render, the length to cut for, clip_trimmed_to_s). A clip longer than MAX_CLIP_S is
    replaced by its first MAX_CLIP_S seconds; clip_trimmed_to_s is then MAX_CLIP_S, else None. When the copy
    cannot be made the whole clip is used and the cut is still capped at MAX_CLIP_S."""
    duration = probe_duration(to_abs(rel))
    if duration is None or duration <= MAX_CLIP_S + 0.05:
        return rel, (min(duration, MAX_CLIP_S) if duration is not None else None), None
    trimmed = _trim_first(to_abs(rel), MAX_CLIP_S)
    if trimmed is None:
        return rel, MAX_CLIP_S, MAX_CLIP_S
    return to_rel(trimmed), min(probe_duration(trimmed) or MAX_CLIP_S, MAX_CLIP_S), MAX_CLIP_S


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
# A live model pick names what it read (picked_by_label); a saved run says it was picked at rehearsal and that the
# cut and the montage are made now (true: a pin replays the saved songs, the CutSpecs and renders are fresh).
MODEL_LABEL = "Piese alese de Claude"
MODEL_FROM_WORDS = "din cuvintele tale"
MODEL_FROM_FRAMES = "din cadrele clipului"
MODEL_FROM_MEASURES = "din măsurătorile clipului"
FEATURES_LABEL = "Piese alese după măsurători audio"
PINNED_LABEL = "Piese alese de Claude la repetiție. Tăierea și montajul se fac acum."
PINNED_FEATURES_LABEL = "Piese alese la repetiție, după măsurători audio. Tăierea și montajul se fac acum."
PICKED_BY_LABELS = {"model": MODEL_LABEL, "features": FEATURES_LABEL, "pin": PINNED_LABEL}


def picked_by(result: dict) -> str:
    """"model", "features" or "pin": the source of the match's explain record; "features" when it has none."""
    explain = result.get("explain") if isinstance(result.get("explain"), dict) else {}
    source = explain.get("source")
    return source if source in PICKED_BY_LABELS else "features"


def pinned_label(result: dict) -> str:
    """The saved run's label: PINNED_LABEL, or PINNED_FEATURES_LABEL when the rehearsal pick was the feature
    ranking (the pin's own "picked_by")."""
    explain = result.get("explain") if isinstance(result.get("explain"), dict) else {}
    return PINNED_FEATURES_LABEL if explain.get("rehearsal_picked_by") == "features" else PINNED_LABEL


def picked_by_label(result: dict, brief: str | None, clip_shown: bool) -> str:
    """The sentence for who picked. A live model pick says what it read: the customer's words (a brief), the
    clip's frames (the look saw them), both, or, with a clip but no frames and no words, its measurements."""
    who = result.get("picked_by") or picked_by(result)
    if who == "pin":
        return pinned_label(result)
    if who != "model":
        return FEATURES_LABEL
    explain = result.get("explain") if isinstance(result.get("explain"), dict) else {}
    parts = [MODEL_FROM_WORDS] if brief else []
    if explain.get("saw_frames"):
        parts.append(MODEL_FROM_FRAMES)
    elif clip_shown and not parts:
        parts.append(MODEL_FROM_MEASURES)
    return f"{MODEL_LABEL}, {' și '.join(parts)}" if parts else MODEL_LABEL


def _basis(detected: dict, from_clip: bool) -> str:
    """songbrain.match.confirm_basis, repeated for answers built without it."""
    if not detected.get("id"):
        return "none"
    return "clip" if from_clip and detected.get("source") == "model" else "words"


def _confirm_without_matcher(detected: dict, sent: str | None, confirmed: bool, used: str | None,
                             from_clip: bool = False) -> dict:
    """category_confirm when songbrain.match cannot give it: the same rule, the detected category as the only
    suggestion."""
    basis = _basis(detected, from_clip)
    if sent and (confirmed or used == sent):
        return {"needed": False, "reason": None, "suggestions": [], "basis": basis}
    cid, confidence = detected.get("id"), detected.get("confidence")
    if cid and isinstance(confidence, (int, float)) and confidence >= CONFLICT_CONFIDENCE:
        return {"needed": False, "reason": None, "suggestions": [], "basis": basis}
    return {"needed": True, "reason": "low_confidence" if cid else "no_signal",
            "suggestions": [{"id": cid, "label": detected.get("label") or cid}] if cid else [], "basis": basis}


def complete_category_fields(result: dict, brief: str | None, category: str | None, confirmed: bool,
                             categories: list[dict], texts: tuple = ()) -> None:
    """Make sure the answer holds detected_category, category_used (never null: "other" when nothing was sent or
    told), category_conflict and category_confirm (with "basis"), whatever built it (the matcher, a pin saved
    before these fields existed, a stand-in). What is already there is kept."""
    if not isinstance(result.get("detected_category"), dict):
        result["detected_category"] = dict(NO_DETECTION)
    detected = result["detected_category"]
    if not result.get("category_used"):
        result["category_used"] = category or detected.get("id") or OTHER_CATEGORY
    result.setdefault("category_conflict", None)  # {"sent", "detected"} when the clip showed another product
    explain = result.get("explain") if isinstance(result.get("explain"), dict) else {}
    from_clip = bool(explain.get("saw_frames"))  # a model reading with frames seen came from the look
    if not isinstance(result.get("category_confirm"), dict):
        try:
            rule = load_seat("songbrain.match", "category_confirm")
            result["category_confirm"] = rule(detected, sent=category, confirmed=confirmed,
                                              used=result["category_used"], texts=[brief, *texts],
                                              categories=categories, from_clip=from_clip)
        except Exception:  # noqa: BLE001  the question is a help for the phone; never fail a match over it
            log.info("category_confirm from the API's own rule", exc_info=True)
            result["category_confirm"] = _confirm_without_matcher(detected, category, confirmed,
                                                                  result["category_used"], from_clip)
    result["category_confirm"].setdefault("basis", _basis(detected, from_clip))


def complete_reason_fields(result: dict) -> None:
    """Every candidate holds "reason_main" (the picker's own reason for a model or pin pick) and "reasons_more"
    (the measured ones, secondary); answers built without them (an older matcher, a stand-in) get reasons[0] and
    the rest."""
    for cand in result.get("candidates") or []:
        if not isinstance(cand, dict) or "reason_main" in cand:
            continue
        reasons = [r for r in cand.get("reasons") or [] if isinstance(r, str) and r]
        cand["reason_main"] = reasons[0] if reasons else None
        cand["reasons_more"] = reasons[1:]


def _pin_picked_for_another(pin: dict, category: str | None) -> bool:
    """True when the pinned run's clip most likely beat the category sent (the look saw frames and read another
    category with confidence CONFLICT_CONFIDENCE or more): its songs were picked for that other category."""
    det = pin.get("detected_category") if isinstance(pin.get("detected_category"), dict) else {}
    confidence = det.get("confidence")
    return bool(pin.get("saw_frames") and det.get("source") == "model" and det.get("id") and category
                and det.get("id") != category and isinstance(confidence, (int, float))
                and confidence >= CONFLICT_CONFIDENCE)


def pinned_match(brief: str | None, clip_path: str | None, clip_length: float | None, category: str | None,
                 categories: list[dict], confirmed: bool = False, sent_clip: str | None = None) -> dict | None:
    """The replayed result when this exact scenario has a pin (api/pins.py), else None. Never fails a request: any
    error while reading or replaying a pin means the live pick answers. With `confirmed` (the customer corrected
    the category), a pin whose songs were picked for the category its clip showed is not replayed. The pin is
    looked up by `sent_clip` (the clip as the customer sent it; default `clip_path`) and replayed on `clip_path`
    (the clip that is used, perhaps its first MAX_CLIP_S seconds)."""
    try:
        pin = pins.lookup(brief, sent_clip or clip_path, category)
        if pin is None:
            return None
        if confirmed and _pin_picked_for_another(pin, category):
            log.info("pin %s skipped: picked for another category than the one the customer confirmed",
                     pin.get("key"))
            return None
        result = pins.replay(pin, brief, clip_path, clip_length, categories)
        if result is None:
            log.warning("pin %s ignored: none of its songs is still on offer", pin.get("key"))
        elif isinstance(result.get("explain"), dict):
            result["explain"]["rehearsal_picked_by"] = pin.get("picked_by")  # who picked at rehearsal
        return result
    except Exception:  # noqa: BLE001  a pin is a shortcut; the live pick is always there behind it
        log.warning("pin lookup failed; picking live", exc_info=True)
        return None


# ---------------------------------------------------------------- other songs (exclude_song_ids, nudge)

MAX_EXCLUDE = 30
MAX_NUDGE = 120
ALL_SEEN = "Ai văzut toate piesele potrivite din catalog pentru această categorie."
OTHER_MODEL_LABEL = "Alte piese alese de Claude, fără cele pe care le-ai dat la o parte"
OTHER_FEATURES_LABEL = "Alte piese, alese după măsurători audio"


def catalogue_song_ids() -> set[str] | None:
    """Every song id in data/catalogue.json, whatever its rights; None when the catalogue cannot be read."""
    try:
        catalogue = json.loads((data_dir() / "catalogue.json").read_text(encoding="utf-8"))
        return {str(s["song_id"]) for s in catalogue.get("songs") or [] if isinstance(s, dict) and s.get("song_id")}
    except (OSError, ValueError, AttributeError):
        return None


def clean_excludes(raw: list | None) -> list[str]:
    """The songs the customer turned down: strings, trimmed, each once, catalogue ids only (unknown ones are
    ignored), at most MAX_EXCLUDE."""
    known = catalogue_song_ids()
    out: list[str] = []
    for item in raw or []:
        sid = str(item).strip() if isinstance(item, (str, int)) else ""
        if sid and sid not in out and (known is None or sid in known):
            out.append(sid)
    return out[:MAX_EXCLUDE]


def clean_nudge(text: str | None) -> str | None:
    """The customer's words about other songs: spaces collapsed, at most MAX_NUDGE characters; None when empty."""
    return " ".join(str(text or "").split())[:MAX_NUDGE].strip() or None


def pick_round(exclude: list[str]) -> int:
    """1 for a first pick; for a later one 1 + the songs turned down / 3, rounded up."""
    return 1 + math.ceil(len(exclude) / 3) if exclude else 1


def finish_round(result: dict, exclude: list[str]) -> None:
    """"round", "more_available" and, when nothing is left, "message"."""
    result["round"] = pick_round(exclude)
    if not isinstance(result.get("more_available"), bool):  # a replayed pin or an older matcher
        try:
            more = load_seat("songbrain.match", "more_available")
            result["more_available"] = bool(more([c.get("song_id") for c in result["candidates"]],
                                                 result.get("category_used"), exclude))
        except Exception:  # noqa: BLE001  a hint for the phone; never fail a match over it
            result["more_available"] = len(result["candidates"]) >= 3
    if result["candidates"]:
        result["message"] = None
    else:
        result["more_available"] = False
        result["message"] = ALL_SEEN


def run_match(brief: str | None, clip_path: str | None, customer_kind: str, clip_length: float | None,
              category: str | None = None, category_confirmed: bool = False,
              sent_clip: str | None = None, exclude: list[str] | None = None, nudge: str | None = None) -> dict:
    """Call the matcher with the category list and the songs shown by the last calls (`recent`), then remember
    this call's songs. The result always holds "detected_category", "category_used" (never null),
    "category_conflict", "category_confirm" (with "basis"), "picked_by", "picked_by_label", "pinned",
    "pinned_label" and, per candidate, "reason_main" and "reasons_more".

    No category is the normal case: the matcher detects it. `category_confirmed` with a known category (the
    customer corrected it): that category is used whatever the clip shows.

    `clip_path` is the clip the matcher reads; `sent_clip` the clip as the customer sent it (default the same),
    which the pin lookup and the log use, so a pin keeps matching the customer's file when a long clip is trimmed.

    When the request's scenario has a pin (same brief normalised, same clip bytes, same category sent), the pin is
    replayed instead: no model call, no `recent` in or out; "picked_by" is "pin".

    Other songs: `exclude` (clean_excludes) and `nudge` (clean_nudge) make a fresh pick: no pin is replayed, the
    excluded songs never come back, the category question is not asked again, and the answer says "round",
    "more_available" and, when nothing is left, "message" (finish_round)."""
    started = time.time()
    categories = all_categories()
    category = known_category(category, categories)
    confirmed = bool(category_confirmed and category)
    sent_clip = sent_clip or clip_path
    exclude = list(exclude or [])
    fresh = bool(exclude or nudge)
    replayed = None if fresh else pinned_match(brief, clip_path, clip_length, category, categories, confirmed,
                                                sent_clip=sent_clip)
    if replayed is not None:
        # Pins saved before these fields existed replay too: everything new is filled here, at replay time.
        explain = replayed.get("explain") if isinstance(replayed.get("explain"), dict) else {}
        complete_category_fields(replayed, brief, category, confirmed, categories,
                                 texts=(explain.get("clip_summary"),))
        if confirmed:
            replayed["category_conflict"] = None
        complete_reason_fields(replayed)
        replayed["picked_by"] = picked_by(replayed)
        replayed["picked_by_label"] = picked_by_label(replayed, brief, clip_path is not None)
        replayed["pinned_label"] = pinned_label(replayed)
        if explain and not explain.get("note"):
            explain["note"] = replayed["pinned_label"]  # the explanation screen says it is a saved run too
        finish_round(replayed, [])
        log_match(brief, sent_clip, customer_kind, category, [], replayed, time.time() - started,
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
    if exclude:
        kwargs["exclude"] = exclude  # only when set, like category
    if nudge:
        kwargs["nudge"] = nudge
    result = call_seat("songbrain.match", "match", **kwargs)
    if not isinstance(result, dict) or not isinstance(result.get("candidates"), list):
        raise SeatUnavailable("songbrain.match.match", "returned no 'candidates' list")
    if exclude:  # whatever built the answer, a song the customer turned down never comes back
        result["candidates"] = [c for c in result["candidates"]
                                if not (isinstance(c, dict) and c.get("song_id") in set(exclude))]
    recent_songs.add([c.get("song_id") for c in result["candidates"] if isinstance(c, dict)])
    complete_category_fields(result, brief, category, confirmed, categories)
    if fresh:  # the customer is asking for other songs: the category in force stands, no question again
        result["category_confirm"].update(needed=False, reason=None, suggestions=[])
    complete_reason_fields(result)
    result["picked_by"] = picked_by(result)
    if exclude:
        result["picked_by_label"] = OTHER_MODEL_LABEL if result["picked_by"] == "model" else OTHER_FEATURES_LABEL
    else:
        result["picked_by_label"] = picked_by_label(result, brief, clip_path is not None)
    result["pinned"] = False
    result["pinned_label"] = None
    finish_round(result, exclude)
    log_match(brief, sent_clip, customer_kind, category, recent, result, time.time() - started,
              category_confirmed=confirmed, exclude=exclude, nudge=nudge)
    return result


def log_match(brief: str | None, clip_path: str | None, customer_kind: str, category: str | None,
              recent: list[str], result: dict, elapsed: float, pin_key: str | None = None,
              category_confirmed: bool = False, exclude: list[str] | None = None,
              nudge: str | None = None) -> None:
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
            # A request for other songs (never a scenario to pin): what was turned down, the customer's words.
            "exclude": exclude or [], "nudge": nudge, "round": result.get("round"),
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


TOO_LARGE = "Clipul are peste 200 MB. Filmează doar 10–15 secunde sau alege un clip pregătit."


@router.post("/api/clips")
@friendly
async def upload_clip(request: Request) -> dict:
    """Store a clip from the multipart field `file` (up to 200 MB). Returns clip_id, clip_path, duration.
    Errors: {"error", "message" (Romanian, says what to do), "detail" (technical)}."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_UPLOAD_BYTES + CHUNK:
        raise MediaError(413, "file_too_large", TOO_LARGE, f"content-length {length} is over 200 MB")
    form = await request.form(max_files=1, max_fields=10)
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        raise MediaError(422, "no_file", "Nu am primit niciun clip. Alege un clip și încearcă din nou.",
                         "send the video in the multipart field 'file'")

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
        raise MediaError(413, "file_too_large", TOO_LARGE, f"{written} bytes read, over 200 MB")
    if written == 0:
        dest.unlink(missing_ok=True)
        raise MediaError(422, "empty_file", "Fișierul primit este gol. Filmează din nou sau alege un clip pregătit.",
                         "the uploaded file is empty")
    duration = await run_in_threadpool(probe_duration, dest)
    if duration is None:
        dest.unlink(missing_ok=True)
        raise MediaError(422, "unreadable_video", UNREADABLE,
                         f"ffprobe read no duration from the upload ({upload.filename!r}, "
                         f"{upload.content_type!r}, {written} bytes)")
    rel = to_rel(dest)
    trimmed = duration > MAX_CLIP_S + 0.05
    return {"clip_id": clip_id, "clip_path": rel, "duration": duration, "url": media_url(rel), "bytes": written,
            "clip_trimmed_to_s": MAX_CLIP_S if trimmed else None, "clip_length_s": min(duration, MAX_CLIP_S),
            "max_clip_s": MAX_CLIP_S}


@router.get("/api/preloaded-clips")
def preloaded_clips() -> dict:
    """The pre-loaded clips, real footage first, then the generated test patterns; each says `stand_in`."""
    out = []
    for p in list_preloaded():
        rel = to_rel(p)
        out.append({"name": p.stem, "file": p.name, "clip_path": rel, "url": media_url(rel),
                    "duration": probe_duration(p), "stand_in": is_stand_in(p)})
    out.sort(key=lambda c: (c["stand_in"], c["file"]))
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
    # Other songs: the songs already shown and turned down (catalogue ids; unknown ones are ignored; at most 30)
    # and the customer's few words about what they want instead (at most 120 characters).
    exclude_song_ids: list[Any] | None = None
    nudge: str | None = None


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


NOTHING_TO_MATCH = "Scrie câteva cuvinte despre produs sau filmează un clip, apoi încearcă din nou."
START_AGAIN = "Nu mai găsim această potrivire. Pornește din nou de la clip."


@router.post("/api/match")
@friendly
def match(body: MatchBody) -> dict:
    brief = _brief(body.brief)
    sent = resolve_clip(body.clip_id, body.clip_path)
    if not brief and not sent:
        raise MediaError(422, "nothing_to_match", NOTHING_TO_MATCH, "send a brief, a clip_id or a clip_path")
    clip, clip_length, trimmed_to = capped_clip(sent) if sent else (None, None, None)
    t0 = time.perf_counter()
    result = run_match(brief, clip, customer_kind_id(body.customer_kind), clip_length, body.category,
                       bool(body.category_confirmed), sent_clip=sent, exclude=clean_excludes(body.exclude_song_ids),
                       nudge=clean_nudge(body.nudge))
    result.setdefault("elapsed_s", round(time.perf_counter() - t0, 3))
    result["clip_trimmed_to_s"] = trimmed_to
    result["clip_length_s"] = clip_length
    result["max_clip_s"] = MAX_CLIP_S
    return result


@router.post("/api/render")
@friendly
def render(body: RenderBody) -> dict:
    sent = resolve_clip(body.clip_id, body.clip_path)
    if not sent:
        raise MediaError(422, "no_clip", "Alege un clip ca să facem montajul.", "send a clip_id or a clip_path")
    clip, clip_length, trimmed_to = capped_clip(sent)
    job_id = store.submit(clip, body.cut, body.output)
    return {"job_id": job_id, "clip_trimmed_to_s": trimmed_to, "clip_length_s": clip_length,
            "max_clip_s": MAX_CLIP_S}


@router.get("/api/jobs/{job_id}")
@friendly
def get_job(job_id: str) -> dict:
    """A RenderJob result. A failed job carries "error" (a stable code), "message" (Romanian, for the phone) and
    "detail" (the technical text)."""
    job = store.get(job_id)
    if job is None:
        raise MediaError(404, "job_not_found", START_AGAIN, f"no job {job_id!r}")
    return job


@router.post("/api/match-and-render")
@friendly
def match_and_render(body: MatchAndRenderBody) -> dict:
    """One call for the phone: match, then start a render for every candidate at once (decision 3)."""
    brief = _brief(body.brief)
    sent = resolve_clip(body.clip_id, body.clip_path)
    if not brief and not sent and not (body.preloaded or "").strip():
        raise MediaError(422, "nothing_to_match", NOTHING_TO_MATCH,
                         "send a brief, a clip_id, a clip_path or a pre-loaded clip's name")
    used_preloaded = sent is None  # a pre-loaded clip named in the request also works with no brief
    if used_preloaded:
        sent = pick_preloaded(body.preloaded)  # decision 7: a typed brief plays over a pre-loaded clip
    load_seat("sync.render", "render")  # fail fast, before the match, when the renderer is missing
    clip, clip_length, trimmed_to = capped_clip(sent)  # a long clip: its first MAX_CLIP_S seconds
    t0 = time.perf_counter()
    # With a model configured the matcher asks it once, here, before any render starts (SYNC_NOW_PICK).
    kind = customer_kind_id(body.customer_kind)
    # The picker sees the customer's own clip. A pre-loaded clip is shown to it only when the request names one
    # that is real footage; the generated test patterns are stand-ins for a typed brief and tell it nothing.
    named = (body.preloaded or "").strip()
    show_clip = not used_preloaded or (bool(named) and not is_stand_in(to_abs(sent)))
    # Other songs (exclude_song_ids, nudge): a fresh pick; with nothing left, no render starts.
    result = run_match(brief, clip if show_clip else None, kind, clip_length, body.category,
                       bool(body.category_confirmed), sent_clip=sent if show_clip else None,
                       exclude=clean_excludes(body.exclude_song_ids), nudge=clean_nudge(body.nudge))
    picked = result.pop("explain", None)
    match_s = round(time.perf_counter() - t0, 3)
    # Three render workers run the three montages side by side. Over a long clip the first montage goes alone,
    # the other two wait for it (jobs.py `after`), so the first one is ready soonest.
    lead = None
    for cand in result["candidates"]:
        cut = cand.get("cut")
        if not isinstance(cut, dict):
            raise SeatUnavailable("songbrain.match.match", f"candidate {cand.get('song_id')!r} has no cut")
        cand["job_id"] = store.submit(clip, cut, body.output, after=lead)
        if lead is None and (clip_length or 0.0) > LEAD_FIRST_OVER_S:
            lead = cand["job_id"]
    # When the model chose, its pick is the explanation: stored as finished at once ("done", or "failed" when the
    # pick fell back to features), no second call. Otherwise, as before, explain() runs on its own thread after the
    # renders have been queued, reading the clip the video plays over; the phone polls GET /api/explain/{id}.
    result["explain_id"] = None
    if isinstance(picked, dict):
        result["explain_id"] = explains.put_finished(picked)
    elif result["candidates"]:
        for_model = [{k: v for k, v in c.items() if k != "job_id"} for c in result["candidates"]]
        result["explain_id"] = explains.start(brief, clip, kind, for_model)
    result["clip_path"] = sent  # the clip as sent; the renders use its first MAX_CLIP_S s (clip_trimmed_to_s)
    result["clip_url"] = media_url(sent)
    result["clip_trimmed_to_s"] = trimmed_to
    result["clip_length_s"] = clip_length
    result["max_clip_s"] = MAX_CLIP_S
    result["preloaded"] = used_preloaded
    result["match_elapsed_s"] = match_s
    return result


@router.get("/api/explain/{explain_id}")
@friendly
def get_explain(explain_id: str) -> dict:
    rec = explains.get(explain_id)
    if rec is None:
        raise MediaError(404, "explain_not_found", START_AGAIN, f"no explanation {explain_id!r}")
    return rec


# ---------------------------------------------------------------- media files


@router.api_route("/media/{kind}/{rel:path}", methods=["GET", "HEAD"])
@friendly
def media(kind: str, rel: str) -> FileResponse:
    """data/renders, data/cuts and data/clips. Starlette's FileResponse answers Range with 206."""
    gone = "Fișierul nu mai există. Pornește din nou de la clip."
    if kind not in MEDIA_KINDS:
        raise MediaError(404, "not_found", gone, f"no media folder {kind!r}")
    base = (data_dir() / kind).resolve()
    target = (base / rel).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise MediaError(404, "not_found", gone, f"no file {kind}/{rel}")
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
