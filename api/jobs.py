"""Render jobs kept in memory, run on a pool of three worker threads.

A job holds the RenderJob request and, once a worker has run `sync.render.render`, its result (CONTRACTS.md
section 3). The seats are imported lazily, inside the call, so the API starts while they are still being written.
"""
from __future__ import annotations

import copy
import importlib
import logging
import threading
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from pathlib import PurePosixPath

from common.paths import data_dir, to_abs

DEFAULT_OUTPUT = {"width": 1080, "height": 1920, "fps": 30}
MAX_WORKERS = 3

log = logging.getLogger("sync_now.jobs")

# ------------------------------------------------------------------------------------- errors a person may read
#
# Every failure that can reach a screen carries a stable "error" code, a Romanian "message" that says what to do
# next, and "detail": the technical text (also written to the log), which is never put into "message".

MESSAGES: dict[str, str] = {
    "clip_too_short": "Clipul e prea scurt pentru această piesă. Filmează cel puțin 5 secunde sau alege un clip "
                      "pregătit.",
    "clip_missing": "Nu mai găsim clipul. Încarcă-l din nou sau alege un clip pregătit.",
    "cut_failed": "Nu am putut tăia piesa pentru montaj. Alege altă piesă din listă.",
    "render_failed": "Nu am putut face montajul cu această piesă. Încearcă altă piesă sau alege un clip pregătit.",
    "explain_failed": "Explicațiile modelului nu au venit; rămân motivele din măsurători.",
    "seat_match": "Nu am putut alege piesele acum. Încearcă din nou peste câteva secunde.",
    "seat_render": "Nu putem face montajul acum. Încearcă din nou peste câteva secunde.",
    "seat_other": "Serverul nu este gata acum. Încearcă din nou peste câteva secunde.",
}


def seat_message(seat: str) -> str:
    """The Romanian message for a seat that is missing or failed (the 503 answer)."""
    if seat.startswith("songbrain."):
        return MESSAGES["seat_match"]
    if seat.startswith(("sync.", "cutter.")):
        return MESSAGES["seat_render"]
    return MESSAGES["seat_other"]


def render_failure(stage: str, technical: str) -> dict[str, str]:
    """{"error", "message", "detail"} for a render job that failed at `stage` ("cut" or "render")."""
    low = technical.lower()
    if "shorter than one bar" in low or "not enough footage" in low:
        code = "clip_too_short"
    elif "clip not found" in low:
        code = "clip_missing"
    elif stage == "cut":
        code = "cut_failed"
    else:
        code = "render_failed"
    return {"error": code, "message": MESSAGES[code], "detail": technical[:600]}


class SeatUnavailable(Exception):
    """A seat (another builder's module) is missing, does not import, or raised. The API answers 503."""

    def __init__(self, seat: str, cause: BaseException | str):
        self.seat = seat
        self.detail = cause if isinstance(cause, str) else f"{type(cause).__name__}: {cause}"
        super().__init__(f"{seat} is unavailable: {self.detail}")


def load_seat(module: str, attr: str) -> Callable[..., Any]:
    """`module.attr` from another seat, or SeatUnavailable naming it."""
    seat = f"{module}.{attr}"
    try:
        try:
            mod = importlib.import_module(module)
        except ModuleNotFoundError:
            importlib.invalidate_caches()  # the seat's file may have appeared after the server started
            mod = importlib.import_module(module)
    except Exception as exc:  # noqa: BLE001 - any import failure means the seat is not ready
        raise SeatUnavailable(seat, exc) from exc
    fn = getattr(mod, attr, None)
    if not callable(fn):
        raise SeatUnavailable(seat, f"{module} has no callable {attr}")
    return fn


def call_seat(module: str, attr: str, *args: Any, **kwargs: Any) -> Any:
    """Load and call a seat function; any exception it raises becomes SeatUnavailable naming it."""
    fn = load_seat(module, attr)
    try:
        return fn(*args, **kwargs)
    except SeatUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SeatUnavailable(f"{module}.{attr}", exc) from exc


def media_url(rel_path: str | None) -> str | None:
    """`renders/r_1.mp4` -> `/media/renders/r_1.mp4` (only for the served folders)."""
    if not rel_path:
        return None
    rel = str(rel_path).lstrip("/")
    if rel.split("/", 1)[0] in ("renders", "cuts", "clips"):
        return f"/media/{rel}"
    return None


LITE_SUFFIX = ".lite.mp4"  # sync/lite.py writes the light copies as <name>.lite.mp4


def lite_rel_path(rel_path: str | None) -> str | None:
    """Where a served file's light copy lives, relative to data/: beside a montage (`renders/r_1.mp4` ->
    `renders/r_1.lite.mp4`); for a clip in `clips/lite/` (`clips/c_1.mov` -> `clips/lite/c_1.lite.mp4`), so nothing
    that finds a clip by its id or lists the clips folder ever sees it. None for a path outside the served folders."""
    if not media_url(rel_path):
        return None
    rel = PurePosixPath(str(rel_path).lstrip("/"))
    name = rel.stem + LITE_SUFFIX
    return (PurePosixPath("clips", "lite", name) if rel.parts[0] == "clips" else rel.with_name(name)).as_posix()


def lite_url(rel_path: str | None) -> str | None:
    """The `/media/...` address of a served file's light copy (`renders/r_1.mp4` -> `/media/renders/r_1.lite.mp4`)
    when that copy is on disk and not older than the file itself; None otherwise. Used for every `video_lite_url`
    and `clip_lite_url`."""
    lite_rel_s = lite_rel_path(rel_path)
    if lite_rel_s is None:
        return None
    rel = PurePosixPath(str(rel_path).lstrip("/"))
    lite_rel = PurePosixPath(lite_rel_s)
    try:
        base = data_dir().resolve()
        full, lite = (base / rel).resolve(), (base / lite_rel).resolve()
        if not lite.is_relative_to(base) or not lite.is_file() or not full.is_file():
            return None
        if lite.stat().st_mtime_ns < full.stat().st_mtime_ns:
            return None  # left from an earlier file at that name
    except (OSError, ValueError):
        return None
    return media_url(lite_rel.as_posix())


class JobStore:
    def __init__(self, max_workers: int = MAX_WORKERS):
        self._jobs: dict[str, dict[str, Any]] = {}
        self._waiting: dict[str, list[dict]] = {}  # job id -> requests held until that job has finished
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="render")

    def submit(self, clip_path: str, cut: dict, output: dict | None = None, after: str | None = None,
               end_card: dict | None = None, style: dict | None = None) -> str:
        """Queue a render. Raises SeatUnavailable at once if sync.render does not import. With `after` (a job id
        that has not finished yet), the render waits, "queued" with "waits_for", and starts once that job is done or
        failed: the first montage over a long clip then has the machine to itself. `end_card` ({"lines",
        "seconds"}) goes into the RenderJob as it is; the job's "end_card" is then what the renderer reports (true
        when it drew the card), false otherwise. `style` (the cleaned montage style) goes into the RenderJob as it
        is; the job result carries the renderer's own "style" (what it applied) and "output" untouched."""
        load_seat("sync.render", "render")
        job_id = "r_" + uuid.uuid4().hex[:10]
        request = {
            "job_id": job_id,
            "clip_path": clip_path,
            "cut": copy.deepcopy(cut),
            "output": {**DEFAULT_OUTPUT, **(output or {})},
        }
        if isinstance(end_card, dict):
            request["end_card"] = copy.deepcopy(end_card)
        if isinstance(style, dict):
            request["style"] = copy.deepcopy(style)
        record = {
            "job_id": job_id,
            "status": "queued",
            "video_path": None,
            "duration": None,
            "shots": [],
            "elapsed_s": None,
            "error": None,  # on failure: a stable code (render_failure); "message" is what the phone shows
            "message": None,
            "detail": None,
            "clip_path": clip_path,
            "song_id": cut.get("song_id"),
            "submitted_at": time.time(),
            "waits_for": None,
            "end_card": False,  # true once the renderer says it drew the closing card
        }
        with self._lock:
            self._jobs[job_id] = record
            lead = self._jobs.get(after) if after else None
            if lead is not None and lead.get("finished_at") is None:
                record["waits_for"] = after
                self._waiting.setdefault(after, []).append(request)
                return job_id
        self._pool.submit(self._run, request)
        return job_id

    def _update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            self._jobs[job_id].update(fields)

    def _run(self, request: dict) -> None:
        job_id = request["job_id"]
        t0 = time.perf_counter()
        self._update(job_id, status="running", started_at=time.time())
        stage = "cut"
        try:
            cut = request["cut"]
            audio = cut.get("audio_path")
            if not audio or not to_abs(audio).exists():
                # Match returns CutSpecs from choose_cut, which carry no wav yet.
                request["cut"] = call_seat("cutter.cut", "render_cut", cut)
            stage = "render"
            result = call_seat("sync.render", "render", request)
            if not isinstance(result, dict):
                raise SeatUnavailable("sync.render.render", f"returned {type(result).__name__}, not a dict")
            status = result.get("status") or ("done" if result.get("video_path") else "failed")
            fields = {k: v for k, v in result.items() if k != "job_id"}
            fields["status"] = status
            fields["end_card"] = bool(result.get("end_card")) and "end_card" in request
            fields.setdefault("elapsed_s", round(time.perf_counter() - t0, 3))
            if status == "failed":
                technical = str(fields.get("error") or "sync.render.render reported failed without an error")
                log.warning("render %s failed: %s", job_id, technical)
                fields.update(render_failure("render", technical))
            self._update(job_id, **fields)
        except Exception as exc:  # noqa: BLE001 - a job never takes the server down
            technical = str(exc) if isinstance(exc, SeatUnavailable) else f"{type(exc).__name__}: {exc}"
            log.warning("render %s failed at the %s: %s", job_id, stage, technical)
            self._update(job_id, status="failed", elapsed_s=round(time.perf_counter() - t0, 3),
                         **render_failure(stage, technical))
        finally:
            with self._lock:
                self._jobs[job_id]["finished_at"] = time.time()
                held = self._waiting.pop(job_id, [])
            for later in held:  # the renders that waited for this one start now
                self._pool.submit(self._run, later)

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            rec = self._jobs.get(job_id)
            rec = copy.deepcopy(rec) if rec is not None else None
        if rec is None:
            return None
        done = rec.get("status") == "done"
        rec["video_url"] = media_url(rec.get("video_path")) if done else None
        rec["video_lite_url"] = lite_url(rec.get("video_path")) if done else None
        return rec

    def counts(self) -> dict[str, int]:
        out = {"queued": 0, "running": 0, "done": 0, "failed": 0}
        with self._lock:
            for rec in self._jobs.values():
                out[rec["status"]] = out.get(rec["status"], 0) + 1
        return out


store = JobStore()


class ExplainStore:
    """`songbrain.explain.explain` runs, one background thread each, kept in memory (the newest MAX_KEEP).

    A record is {"explain_id", "status": "running" | "done" | "off" | "failed", ...}; when done it also holds the
    explain result. "off" (no backend configured, or songbrain.explain missing) is answered at once, no thread.
    """

    MAX_KEEP = 200

    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _backend() -> tuple[str | None, str | None]:
        try:
            chosen = load_seat("songbrain.explain", "select_backend")()
        except Exception:  # noqa: BLE001 - no explainer means no model text, never an error
            return None, None
        if isinstance(chosen, tuple):
            return (chosen[0] if chosen else None), (chosen[1] if len(chosen) > 1 else None)
        return chosen, None

    def _put(self, record: dict[str, Any]) -> None:
        with self._lock:
            self._items[record["explain_id"]] = record
            while len(self._items) > self.MAX_KEEP:
                self._items.pop(next(iter(self._items)))

    def start(self, brief: str | None, clip_path: str | None, customer_kind: str, candidates: list[dict]) -> str:
        explain_id = "x_" + uuid.uuid4().hex[:10]
        backend, note = self._backend()
        record: dict[str, Any] = {"explain_id": explain_id, "status": "off" if backend is None else "running",
                                  "backend": backend, "note": note, "started_at": time.time()}
        self._put(record)
        if backend is not None:
            kwargs = {"brief": brief, "clip_path": clip_path, "customer_kind": customer_kind,
                      "candidates": copy.deepcopy(candidates)}
            threading.Thread(target=self._run, args=(explain_id, kwargs), name=f"explain-{explain_id}",
                             daemon=True).start()
        return explain_id

    def put_finished(self, result: dict[str, Any]) -> str:
        """Store an explanation that is already finished (the match's model pick, or a replayed pin with source
        "pin": shape 4b plus "status")."""
        explain_id = "x_" + uuid.uuid4().hex[:10]
        now = time.time()
        fields = {k: v for k, v in result.items() if k != "explain_id"}
        status = fields.get("status")
        if status not in ("done", "failed"):
            status = "done" if fields.get("source") in ("model", "pin") else "failed"
        fields["status"] = status
        self._put({"explain_id": explain_id, **fields, "started_at": now, "finished_at": now})
        return explain_id

    def _run(self, explain_id: str, kwargs: dict[str, Any]) -> None:
        try:
            result = call_seat("songbrain.explain", "explain", **kwargs)
            if not isinstance(result, dict):
                raise SeatUnavailable("songbrain.explain.explain", f"returned {type(result).__name__}, not a dict")
            fields = {k: v for k, v in result.items() if k not in ("explain_id", "status")}
            fields["status"] = "done"
        except Exception as exc:  # noqa: BLE001 - an explanation never takes the server down
            technical = f"{type(exc).__name__}: {exc}"[:300]
            log.warning("explanation %s failed: %s", explain_id, technical)
            fields = {"status": "failed", "error": "explain_failed", "message": MESSAGES["explain_failed"],
                      "detail": technical}
        with self._lock:
            if explain_id in self._items:
                self._items[explain_id].update(fields, finished_at=time.time())

    def get(self, explain_id: str) -> dict | None:
        with self._lock:
            rec = self._items.get(explain_id)
            return copy.deepcopy(rec) if rec is not None else None


explains = ExplainStore()


class RecentSongs:
    """The songs shown by the last MAX_CALLS match calls, kept in memory, so the next pick can avoid repeating
    them (a demo table where every visitor hears the same two songs is the failure this prevents)."""

    MAX_CALLS = 6

    def __init__(self) -> None:
        self._calls: deque[list[str]] = deque(maxlen=self.MAX_CALLS)
        self._lock = threading.Lock()

    def add(self, song_ids: list[str]) -> None:
        ids = [str(s) for s in song_ids if s]
        if ids:
            with self._lock:
                self._calls.appendleft(ids)

    def ids(self) -> list[str]:
        """Song ids of the last calls, most recent first, each once."""
        with self._lock:
            calls = list(self._calls)
        return list(dict.fromkeys(sid for call in calls for sid in call))

    def clear(self) -> None:
        with self._lock:
            self._calls.clear()


recent_songs = RecentSongs()
