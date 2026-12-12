"""Render jobs kept in memory, run on a pool of three worker threads.

A job holds the RenderJob request and, once a worker has run `sync.render.render`, its result (CONTRACTS.md
section 3). The seats are imported lazily, inside the call, so the API starts while they are still being written.
"""
from __future__ import annotations

import copy
import importlib
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from common.paths import to_abs

DEFAULT_OUTPUT = {"width": 1080, "height": 1920, "fps": 30}
MAX_WORKERS = 3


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


class JobStore:
    def __init__(self, max_workers: int = MAX_WORKERS):
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="render")

    def submit(self, clip_path: str, cut: dict, output: dict | None = None) -> str:
        """Queue a render. Raises SeatUnavailable at once if sync.render does not import."""
        load_seat("sync.render", "render")
        job_id = "r_" + uuid.uuid4().hex[:10]
        request = {
            "job_id": job_id,
            "clip_path": clip_path,
            "cut": copy.deepcopy(cut),
            "output": {**DEFAULT_OUTPUT, **(output or {})},
        }
        record = {
            "job_id": job_id,
            "status": "queued",
            "video_path": None,
            "duration": None,
            "shots": [],
            "elapsed_s": None,
            "error": None,
            "clip_path": clip_path,
            "song_id": cut.get("song_id"),
            "submitted_at": time.time(),
        }
        with self._lock:
            self._jobs[job_id] = record
        self._pool.submit(self._run, request)
        return job_id

    def _update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            self._jobs[job_id].update(fields)

    def _run(self, request: dict) -> None:
        job_id = request["job_id"]
        t0 = time.perf_counter()
        self._update(job_id, status="running", started_at=time.time())
        try:
            cut = request["cut"]
            audio = cut.get("audio_path")
            if not audio or not to_abs(audio).exists():
                # Match returns CutSpecs from choose_cut, which carry no wav yet.
                request["cut"] = call_seat("cutter.cut", "render_cut", cut)
            result = call_seat("sync.render", "render", request)
            if not isinstance(result, dict):
                raise SeatUnavailable("sync.render.render", f"returned {type(result).__name__}, not a dict")
            status = result.get("status") or ("done" if result.get("video_path") else "failed")
            fields = {k: v for k, v in result.items() if k != "job_id"}
            fields["status"] = status
            fields.setdefault("elapsed_s", round(time.perf_counter() - t0, 3))
            if status == "failed" and not fields.get("error"):
                fields["error"] = "sync.render.render reported failed without an error"
            self._update(job_id, **fields)
        except SeatUnavailable as exc:
            self._update(job_id, status="failed", error=str(exc), elapsed_s=round(time.perf_counter() - t0, 3))
        except Exception as exc:  # noqa: BLE001 - a job never takes the server down
            self._update(
                job_id,
                status="failed",
                error=f"{type(exc).__name__}: {exc}",
                elapsed_s=round(time.perf_counter() - t0, 3),
            )
        finally:
            self._update(job_id, finished_at=time.time())

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            rec = self._jobs.get(job_id)
            rec = copy.deepcopy(rec) if rec is not None else None
        if rec is None:
            return None
        rec["video_url"] = media_url(rec.get("video_path")) if rec.get("status") == "done" else None
        return rec

    def counts(self) -> dict[str, int]:
        out = {"queued": 0, "running": 0, "done": 0, "failed": 0}
        with self._lock:
            for rec in self._jobs.values():
                out[rec["status"]] = out.get(rec["status"], 0) + 1
        return out


store = JobStore()
