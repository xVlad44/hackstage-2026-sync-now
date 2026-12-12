"""Which of our songs is in this file? The label drops a video or audio file into its console; the laptop compares its
sound with the songs under data/songs (songbrain/fingerprint.py) and says which song, which seconds of it, and
whether a draft licence exists for that song.

Only the uploaded file is read. It is saved under data/detect/ while it is compared and deleted right after.

    POST /api/detect           multipart field "file" (one file, up to 200 MB; a request without Content-Length is 411)
    GET  /api/detect/status    {"songs_indexed", "built_at", "building", "songs_available"}
    POST /api/detect/rebuild   refresh the index (?wait=true to wait for it, ?force=true to redo every song)

Request and response examples: docs/api-notes/detect.md.
"""
from __future__ import annotations

import logging
import re
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from common.paths import data_dir
from songbrain import fingerprint

router = APIRouter()
log = logging.getLogger("sync_now.detect")

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
CHUNK = 1024 * 1024
NOTE = "Verificăm doar fișierul încărcat."
LENGTH_REQUIRED = ("Cererea nu spune cât de mare este fișierul (lipsește Content-Length). Trimite fișierul dintr-un "
                   "formular obișnuit.")
OFFER_KIND = "local_brand"
SUFFIX_RE = re.compile(r"^\.[a-z0-9]{1,8}$")

_start_lock = threading.Lock()
_bg_thread: threading.Thread | None = None


def detect_dir() -> Path:
    d = data_dir() / "detect"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": message, "code": code, "note": NOTE})


# ---------------------------------------------------------------- drafts and the example offer


def drafts_for(song_id: str) -> list[dict] | None:
    """Active drafts for the song (issued, not withdrawn, term not over), newest first:
    [{"sale_id", "licence_id", "customer_name", "created_at"}]. [] when there is no sales file yet; None when the
    sales could not be read."""
    try:
        from api.commerce import store
    except Exception:  # noqa: BLE001  the commerce half may be missing or mid-edit
        log.warning("api.commerce.store did not import; drafts unknown", exc_info=True)
        return None
    try:
        if not store.db_path().is_file():
            return []
        sales = store.list_sales(limit=100000, status="draft_issued")
    except Exception:  # noqa: BLE001
        log.warning("could not read the sales; drafts unknown", exc_info=True)
        return None
    out = []
    for s in sales:
        if s.get("song_id") != song_id or s.get("status") != "draft_issued":
            continue
        try:
            active = store.licence_status(s)["status"] == "active"
        except Exception:  # noqa: BLE001  a row whose term cannot be read is not claimed as a draft
            log.warning("could not read the term of %s; left out", s.get("sale_id"), exc_info=True)
            active = False
        if active:
            out.append({"sale_id": s.get("sale_id"), "licence_id": s.get("licence_id"),
                        "customer_name": s.get("customer_name"), "created_at": s.get("created_at")})
    return out


# The song's rights state when it is not one of the catalogue's own ("clear", "to_check", "excluded").
RIGHTS_NOT_IN_CATALOGUE = "not_in_catalogue"
RIGHTS_UNKNOWN = "unknown"
RIGHTS_LABELS = {RIGHTS_NOT_IN_CATALOGUE: "Nu este în catalogul casei de discuri",
                 RIGHTS_UNKNOWN: "Drepturi neverificate: catalogul nu a putut fi citit"}


def catalogue_song(song_id: str) -> tuple[dict | None, str]:
    """(the catalogue's view of the song, its rights state). The song is None when it is not in the catalogue or
    the catalogue could not be read; the state then says which."""
    try:
        from api.commerce import catalogue
        song = catalogue.get_song(song_id)
    except Exception:  # noqa: BLE001  the commerce half may be missing or mid-edit
        log.warning("catalogue unavailable; %s has no rights state", song_id, exc_info=True)
        return None, RIGHTS_UNKNOWN
    if song is None:
        return None, RIGHTS_NOT_IN_CATALOGUE
    return song, song.get("rights") or "to_check"


def rights_view(song: dict | None, rights: str) -> dict:
    """{"offerable", "rights", "rights_label"}: offerable only for a catalogue song whose rights are "clear"."""
    label = (song or {}).get("rights_label") or RIGHTS_LABELS.get(rights)
    if not label:
        try:
            from api.commerce import labels
            label = labels.RIGHTS.get(rights)
        except Exception:  # noqa: BLE001
            label = None
    return {"offerable": song is not None and rights == "clear", "rights": rights, "rights_label": label or rights}


def offer_for(match: dict, song: dict | None) -> dict | None:
    """The example price for a local brand on the default use. None when the song is not in the catalogue, its
    rights are not "clear", or pricing is missing or fails."""
    if song is None or song.get("rights") != "clear":
        return None
    try:
        from api.commerce import pricing
    except Exception:  # noqa: BLE001
        log.warning("api.commerce.pricing did not import; no offer", exc_info=True)
        return None
    try:
        q = pricing.quote(OFFER_KIND, song, None)
        if q.get("priced") is False:  # above the self-service threshold: no instant price
            return None
        return {"song_id": match["song_id"], "customer_kind": OFFER_KIND, "total": int(q["amount"]),
                "currency": q.get("currency", "EUR"), "example": True,
                "label": q.get("label") or f"{q['amount']} {q.get('currency', 'EUR')}, exemplu"}
    except Exception:  # noqa: BLE001
        log.warning("pricing failed for %s; no offer", match["song_id"], exc_info=True)
        return None


def answer(result: dict) -> dict:
    """The response body for a finished comparison."""
    best = result["matches"][0] if result.get("found") and result.get("matches") else None
    drafts = drafts_for(best["song_id"]) if best else []
    if best:
        song, rights = catalogue_song(best["song_id"])
        state = rights_view(song, rights)
    else:
        song, state = None, {"offerable": False, "rights": None, "rights_label": None}
    return {
        "found": bool(best),
        "matches": result.get("matches", []),
        "song": best,
        "drafts": drafts or [],
        "has_draft": bool(drafts),
        "drafts_checked": drafts is not None,
        "offer": offer_for(best, song) if best else None,
        **state,
        "note": NOTE,
        "clip_seconds": result.get("clip_seconds"),
        "songs_indexed": result.get("songs_indexed"),
        "elapsed_s": result.get("elapsed_s"),
    }


# ---------------------------------------------------------------- routes


@router.post("/api/detect")
async def detect(request: Request):
    # Checked before the body is read: without a length the 200 MB cap could only be checked after reading it all.
    length = (request.headers.get("content-length") or "").strip()
    if not (length.isascii() and length.isdigit()):
        return _error(411, "length_required", LENGTH_REQUIRED)
    if int(length) > MAX_UPLOAD_BYTES + CHUNK:
        return _error(413, "too_large", "Fișierul este mai mare de 200 MB.")
    form = await request.form(max_files=1, max_fields=5)
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        return _error(422, "no_file", "Trimite fișierul în câmpul „file”.")

    suffix = Path(upload.filename or "").suffix.lower()
    if not SUFFIX_RE.match(suffix):
        suffix = ".bin"
    dest = detect_dir() / f"d_{uuid.uuid4().hex[:12]}{suffix}"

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
        try:
            written = await run_in_threadpool(_save)
        finally:
            await upload.close()
        if written > MAX_UPLOAD_BYTES:
            return _error(413, "too_large", "Fișierul este mai mare de 200 MB.")
        if written == 0:
            return _error(422, "empty", "Fișierul încărcat este gol.")
        try:
            result = await run_in_threadpool(fingerprint.match_file, dest)
        except fingerprint.DetectError as exc:
            status = 503 if exc.code == "no_ffmpeg" else 422
            return _error(status, exc.code, exc.message)
    finally:
        dest.unlink(missing_ok=True)
    return answer(result)


@router.get("/api/detect/status")
def detect_status() -> dict:
    return fingerprint.status()


def _build_in_background(force: bool) -> None:
    try:
        fingerprint.build_index(force=force)
    except Exception:  # noqa: BLE001
        log.exception("the song index build failed")


@router.post("/api/detect/rebuild")
async def detect_rebuild(wait: bool = False, force: bool = False) -> dict:
    """Refresh the index. By default it starts in the background and answers at once; poll /api/detect/status.
    With ?wait=true it answers when the index is ready. `started` is false when a build was already running."""
    global _bg_thread
    with _start_lock:
        if fingerprint.is_building() or (_bg_thread is not None and _bg_thread.is_alive()):
            return {**fingerprint.status(), "building": True, "started": False}
        if not wait:
            _bg_thread = threading.Thread(target=_build_in_background, args=(force,), daemon=True,
                                          name="detect-index-build")
            _bg_thread.start()
            return {**fingerprint.status(), "building": True, "started": True}
    try:
        await run_in_threadpool(fingerprint.build_index, force)
    except Exception as exc:  # noqa: BLE001
        log.exception("the song index build failed")
        raise HTTPException(500, "Indexul pieselor nu a putut fi construit.") from exc
    return {**fingerprint.status(), "started": True}
