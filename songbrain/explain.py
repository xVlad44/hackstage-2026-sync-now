"""Explain a match: what the model saw in the clip and why each song fits; and `pick()`, the model choosing.

When a backend is configured, `match()` calls `pick()` once, before any render: the model chooses up to three songs
from all songs on offer and its reasons double as the explanation (no second call). SYNC_NOW_PICK=features turns
that off; then, as before, `match()` ranks by audio features and the API runs `explain()` on a background thread,
whose text replaces the feature reasons on the results screen a few seconds later. There are two ways to the
model, behind this one function (`select_backend`):

    SYNC_NOW_LLM unset    -> path A (the SDK in songbrain.llm) when ANTHROPIC_API_KEY is set, otherwise no model
    SYNC_NOW_LLM=api      -> path A (no model when the key is missing)
    SYNC_NOW_LLM=cli      -> path B (songbrain.llm_cli, the Claude Code command line); no model when `claude` is
                             not on PATH
    SYNC_NOW_LLM=off      -> no model

What is sent: the brief, the customer kind, the clip's measurements (sync.clipinfo), up to four small JPEG frames
(only when the face check finds no face) and, per candidate, title, tempo, moods, the cut's section and times. Never
the customer's name. Any failure gives source "features" with a Romanian note, never an exception.

CLI: python -m songbrain.explain --brief "..." [--clip clips/x.mp4] [--customer-kind agency]
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import threading
import time
from pathlib import Path
from typing import Any

if __package__ in (None, ""):  # allow `python songbrain/explain.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.paths import data_dir, to_abs  # noqa: E402
from songbrain import llm, llm_cli  # noqa: E402
from songbrain import match as _match  # noqa: E402

log = logging.getLogger("songbrain.explain")

API_TIMEOUT_S = 20.0
FRAME_TIMEOUT_S = 3.0

OFF_NOTE = "Motivele vin din tempo și energie: niciun model nu este pornit."
API_KEY_NOTE = "Motivele vin din tempo și energie: lipsește cheia pentru model."
CLI_MISSING_NOTE = "Motivele vin din tempo și energie: linia de comandă Claude nu este instalată."
TIMEOUT_NOTE = "Modelul nu a răspuns la timp: motivele vin din tempo și energie."
ERROR_NOTE = "Modelul nu a fost disponibil: motivele vin din tempo și energie."
BAD_ANSWER_NOTE = "Răspunsul modelului nu a putut fi citit: motivele vin din tempo și energie."
NO_SONGS_NOTE = "Nu există piese de explicat."
NO_FRAMES_NOTE = "Nu am putut extrage cadre din clip: modelul a primit doar măsurătorile."
FACE_NOTE = _match.FACE_NOTE
FACE_UNCHECKED_NOTE = _match.FACE_UNCHECKED_NOTE


# ---------------------------------------------------------------------------------------------------------- backend

def select_backend() -> tuple[str | None, str | None]:
    """("api" | "cli" | None, a Romanian note when there is no backend)."""
    llm.load_env()
    mode = os.environ.get("SYNC_NOW_LLM", "").strip().lower()
    has_key = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
    if mode == "off":
        return None, OFF_NOTE
    if mode == "cli":
        return ("cli", None) if llm_cli.available() else (None, CLI_MISSING_NOTE)
    if mode == "api":
        return ("api", None) if has_key else (None, API_KEY_NOTE)
    return ("api", None) if has_key else (None, OFF_NOTE)


def backend() -> str | None:
    return select_backend()[0]


# ------------------------------------------------------------------------------------------------------------ songs

def _analysis(song_id: str) -> dict:
    try:
        with open(data_dir() / "songs" / song_id / "analysis.json", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def cut_section(analysis: dict, start: float, end: float) -> str:
    """The section label that overlaps the cut most (sections first, then phrases), or "unknown"."""
    spans = [(s.get("label"), s.get("start"), s.get("end")) for s in analysis.get("sections") or []]
    if not spans:
        spans = [(p.get("section"), p.get("start"), p.get("end")) for p in analysis.get("phrases") or []]
    best, best_overlap = "unknown", 0.0
    for label, s0, s1 in spans:
        try:
            overlap = min(end, float(s1)) - max(start, float(s0))
        except (TypeError, ValueError):
            continue
        if label and overlap > best_overlap:
            best, best_overlap = str(label), overlap
    return best


def song_facts(candidate: dict) -> dict:
    """What the model gets about one candidate: no artist, no lyrics, nothing about the customer."""
    sid = candidate["song_id"]
    analysis = _analysis(sid)
    cut = candidate.get("cut") or {}
    start = float(cut.get("start") or 0.0)
    end = float(cut.get("end") or start)
    return {
        "song_id": sid,
        "title": analysis.get("title") or candidate.get("title") or sid,
        "tempo_bpm": round(float(analysis.get("tempo_bpm") or 0.0), 1),
        "moods": list((analysis.get("features") or {}).get("moods") or []),
        "cut_section": cut_section(analysis, start, end),
        "cut_start_s": round(start, 2),
        "cut_end_s": round(end, 2),
        # As a person reads them (the prompt asks the model to write them so): "0:29–0:39", "9,6 s".
        "cut_time": _match.span_text(start, end),
        "cut_length": _match.length_text(end - start),
    }


def feature_songs(candidates: list[dict]) -> list[dict]:
    """The feature-based fit and reason per candidate (what the screen already shows)."""
    out = []
    for c in candidates:
        reasons = [r for r in c.get("reasons") or [] if isinstance(r, str)]
        out.append({"song_id": c.get("song_id"), "fit": round(float(c.get("score") or 0.0), 2),
                    "reason": reasons[1] if len(reasons) > 1 else (reasons[0] if reasons else "")})
    return out


# ------------------------------------------------------------------------------------------------------------- clip

def clip_inputs(clip_path: str | None) -> tuple[dict | None, list[bytes], str | None]:
    """(measurements or None, frames that may be sent, note when no frames go)."""
    if not clip_path:
        return None, [], None
    clip_abs = to_abs(clip_path)
    if not clip_abs.exists():
        return None, [], NO_FRAMES_NOTE
    info = _match.clip_info(clip_abs)
    measured = info if info.get("measured") else None
    frames = _match.sample_frames(clip_abs, float(info.get("duration") or 0.0) or 10.0, timeout=FRAME_TIMEOUT_S)
    if not frames:
        return measured, [], NO_FRAMES_NOTE
    face = _match.frames_have_face(frames)
    if face is not False:  # True, or None when the check could not run: fail closed
        return measured, [], FACE_NOTE if face else FACE_UNCHECKED_NOTE
    return measured, frames, None


# ---------------------------------------------------------------------------------------------------------- explain

def _failure_note(exc: BaseException) -> str:
    if isinstance(exc, llm_cli.CliTimeout) or "timeout" in type(exc).__name__.lower():
        return TIMEOUT_NOTE
    if isinstance(exc, llm.ModelError):
        return BAD_ANSWER_NOTE
    return ERROR_NOTE


def explain(brief: str | None = None, clip_path: str | None = None, customer_kind: str = "agency",
            candidates: list[dict] | None = None) -> dict:
    """{"source", "backend", "model", "saw_frames", "clip_summary", "songs", "note", "elapsed_s"}; never raises."""
    t0 = time.monotonic()
    brief = (brief or "").strip() or None
    out: dict[str, Any] = {"source": "features", "backend": None, "model": None, "saw_frames": False,
                           "clip_summary": None, "songs": [], "note": None, "elapsed_s": 0.0}

    def finish(**fields: Any) -> dict:
        out.update(fields)
        out["elapsed_s"] = round(time.monotonic() - t0, 2)
        return out

    chosen = None
    try:
        chosen, why = select_backend()
        out["backend"] = chosen
        if candidates is None:  # features only: the model is asked once, here
            candidates = _match.match(brief=brief, clip_path=clip_path, customer_kind=customer_kind,
                                      model_pick=False)["candidates"]
        candidates = [c for c in candidates or [] if isinstance(c, dict) and c.get("song_id")]
        out["songs"] = feature_songs(candidates)
        if chosen is None:
            return finish(note=why)
        if not candidates:
            return finish(note=NO_SONGS_NOTE)
        facts = [song_facts(c) for c in candidates]
        info, frames, frame_note = clip_inputs(clip_path)
        content = llm.build_user_content(brief, customer_kind, info, facts, frames)
        if chosen == "cli":
            answer = llm_cli.ask(llm.EXPLAIN_SYSTEM_PROMPT + llm.EXPLAIN_JSON_RULE, content)
            text, model = answer["text"], answer.get("model") or llm_cli.model_alias()
        else:
            model = llm.model_id()
            text = llm.ask(llm.EXPLAIN_SYSTEM_PROMPT, llm.EXPLAIN_SCHEMA, content, timeout=API_TIMEOUT_S)
        parsed = llm.parse_explain(text, {f["song_id"] for f in facts})
    except Exception as exc:  # noqa: BLE001 - every failure keeps the feature reasons
        mine = isinstance(exc, (llm.ModelError, llm_cli.CliError))
        log.warning("explain via %s fell back to features: %s%s", chosen, type(exc).__name__,
                    f" ({exc})" if mine else "")
        return finish(note=_failure_note(exc))

    songs = [{"song_id": c["song_id"], "fit": round(parsed["songs"][c["song_id"]]["fit"], 2),
              "reason": parsed["songs"][c["song_id"]]["reason"]}
             for c in candidates if c["song_id"] in parsed["songs"]]
    return finish(source="model", model=model, saw_frames=bool(frames),
                  clip_summary=parsed["clip_summary"] if frames else None, songs=songs, note=frame_note)


# ------------------------------------------------------------------------------------------- the model picks the songs

PICK_DEFAULT_TIMEOUT_S = 8.0


class PickTimeout(RuntimeError):
    """The pick ran out of its wall-clock budget."""


def pick_mode() -> str:
    """"features" when SYNC_NOW_PICK=features forces the feature ranking, otherwise "model"."""
    llm.load_env()
    return "features" if os.environ.get("SYNC_NOW_PICK", "").strip().lower() == "features" else "model"


def pick_timeout_s() -> float:
    llm.load_env()
    raw = os.environ.get("SYNC_NOW_PICK_TIMEOUT", "").strip()
    try:
        value = float(raw) if raw else PICK_DEFAULT_TIMEOUT_S
    except ValueError:
        return PICK_DEFAULT_TIMEOUT_S
    return value if value > 0 else PICK_DEFAULT_TIMEOUT_S


def pick_backend() -> str | None:
    """The backend the match asks to choose songs, or None (no backend, or SYNC_NOW_PICK=features)."""
    if pick_mode() == "features":
        return None
    return select_backend()[0]


def song_offer(entry: dict, analysis: dict) -> dict:
    """What the model gets about one song on offer. Never the catalogue's rules (refusals happen at the licence)."""
    feats = analysis.get("features") or {}
    energy = feats.get("energy")
    brightness = feats.get("brightness")
    return {
        "song_id": analysis["song_id"],
        "title": analysis.get("title") or analysis["song_id"],
        "artist": analysis.get("artist") or "",
        "tempo_bpm": round(float(analysis.get("tempo_bpm") or 0.0), 1),
        "energy": round(float(energy if energy is not None else _match.song_energy(analysis)), 2),
        "moods": list(feats.get("moods") or []),
        "mode": feats.get("mode"),
        "brightness": round(float(brightness), 2) if brightness is not None else None,
        "tier": entry.get("tier"),
        **(analysis.get("_notes") or {}),  # language, genre, lyric_mood, theme, flags: only the ones present
    }


def add_ranks(offers: list[dict]) -> None:
    """energy_rank and tempo_rank as "n of N" (1 = highest) over the songs on offer: the raw values are bunched."""
    total = len(offers)
    for key, field in (("energy", "energy_rank"), ("tempo_bpm", "tempo_rank")):
        for o in offers:
            o[field] = f"{1 + sum(1 for other in offers if other[key] > o[key])} of {total}"


def _pick_frames(clip_path: str | None, info: dict | None, deadline: float,
                 count: int = _match.FRAME_COUNT) -> tuple[list[bytes], str | None]:
    """Frames that may be sent (face guard: a face, or a check that could not run, sends none) and a note."""
    if not clip_path:
        return [], None
    clip_abs = to_abs(clip_path)
    if not clip_abs.exists():
        return [], NO_FRAMES_NOTE
    budget = min(FRAME_TIMEOUT_S, deadline - time.monotonic() - 1.0)
    if budget <= 0.2:
        return [], NO_FRAMES_NOTE
    frames = _match.sample_frames(clip_abs, float((info or {}).get("duration") or 0.0) or 10.0, count=count,
                                  timeout=budget)
    if not frames:
        return [], NO_FRAMES_NOTE
    face = _match.frames_have_face(frames)
    if face is not False:
        return [], FACE_NOTE if face else FACE_UNCHECKED_NOTE
    return frames, None


def _capped(work, cap_s: float, deadline: float) -> tuple[Any, BaseException | None]:
    """Run `work()` on a daemon thread; (its value, None), or (None, the exception), or (None, a timeout) when it is
    still running at `deadline`. The model calls inside get the same deadline, so a child is killed on time."""
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            box["value"] = work()
        except BaseException as exc:  # noqa: BLE001 - reported to the caller
            box["error"] = exc

    worker = threading.Thread(target=run, name="model-call", daemon=True)
    worker.start()
    worker.join(max(0.0, deadline - time.monotonic()))
    if worker.is_alive() or ("value" not in box and "error" not in box):
        return None, PickTimeout(f"no answer within {cap_s:.1f} s")
    return box.get("value"), box.get("error")


# ------------------------------------------------------------------------------------------- the look at the clip

LOOK_DEFAULT_TIMEOUT_S = 6.0
LOOK_FRAMES = 2


def look_timeout_s() -> float:
    llm.load_env()
    raw = os.environ.get("SYNC_NOW_LOOK_TIMEOUT", "").strip()
    try:
        value = float(raw) if raw else LOOK_DEFAULT_TIMEOUT_S
    except ValueError:
        return LOOK_DEFAULT_TIMEOUT_S
    return value if value > 0 else LOOK_DEFAULT_TIMEOUT_S


def look_model() -> str:
    """The command line's model for the look: SYNC_NOW_LOOK_MODEL, else the pick's (SYNC_NOW_CLI_MODEL)."""
    llm.load_env()
    return os.environ.get("SYNC_NOW_LOOK_MODEL", "").strip() or llm_cli.model_alias()


def look(backend: str, clip_path: str | None, info: dict | None = None, categories: list[dict] | None = None,
         *, timeout: float | None = None) -> dict:
    """One small model call with LOOK_FRAMES frames of the clip and the category list: what it shows, the product,
    what an ad for it needs, its category. Never raises. Returns {"status": "ok" | "timeout" | "error" |
    "skipped_face" | "none", "elapsed_s", "model", "saw_frames", "clip_summary", "category", "product",
    "ad_needs", "note"}; "none" when there is no clip, "skipped_face" when a face (or a face check that could not
    run) kept the frames back, so no call was made. Cap: `timeout` or SYNC_NOW_LOOK_TIMEOUT (default 6 s).
    On the command line the model is look_model(); the API path uses the configured SYNC_NOW_MODEL."""
    t0 = time.monotonic()
    out: dict[str, Any] = {"status": "none", "elapsed_s": 0.0, "model": None, "saw_frames": False,
                           "clip_summary": None, "category": None, "product": None, "ad_needs": None, "note": None}
    if not clip_path:
        return out
    cap = look_timeout_s() if timeout is None else float(timeout)
    deadline = t0 + cap
    ids = {c["id"] for c in categories or [] if c.get("id")}

    def work() -> dict:
        frames, note = _pick_frames(clip_path, info, deadline, count=LOOK_FRAMES)
        if not frames:
            return {"status": "skipped_face" if note in (FACE_NOTE, FACE_UNCHECKED_NOTE) else "error", "note": note}
        content = llm.build_look_content(frames, categories)
        remaining = deadline - time.monotonic()
        if remaining < 0.5:
            raise PickTimeout("no time left for the look")
        if backend == "cli":
            model = look_model()
            answer = llm_cli.ask(llm.LOOK_SYSTEM_PROMPT + llm.LOOK_JSON_RULE, content, timeout=remaining, model=model)
            text, model = answer["text"], answer.get("model") or model
        else:
            model = llm.model_id()
            text = llm.ask(llm.LOOK_SYSTEM_PROMPT, llm.LOOK_SCHEMA, content, timeout=remaining)
        return {"status": "ok", "model": model, "saw_frames": True, **llm.parse_look(text, ids)}

    value, exc = _capped(work, cap, deadline)
    if exc is None:
        out.update(value)
    else:
        mine = isinstance(exc, (llm.ModelError, llm_cli.CliError, PickTimeout))
        log.warning("look via %s failed: %s%s", backend, type(exc).__name__, f" ({exc})" if mine else "")
        out.update(status="timeout" if _failure_note(exc) == TIMEOUT_NOTE else "error")
    out["elapsed_s"] = round(time.monotonic() - t0, 2)
    return out


# ------------------------------------------------------------------------------------------- the pick (text only)

def _pick_once(backend: str, brief: str | None, customer_kind: str, category: str | None, info: dict | None,
               offers: list[dict], deadline: float, recent: list[str], categories: list[dict] | None,
               seen: dict | None, declined: list[str] | None = None, nudge: str | None = None) -> dict:
    measured = info if info and info.get("measured") else None
    content = llm.build_user_content(brief, customer_kind, measured, offers, [], category=category,
                                     recent=recent, categories=None if seen else categories, seen=seen,
                                     declined=declined, nudge=nudge)
    remaining = deadline - time.monotonic()
    if remaining < 0.5:
        raise PickTimeout("no time left for the model")
    system, rule, schema = ((llm.PICK_SEEN_SYSTEM_PROMPT, llm.PICK_SEEN_JSON_RULE, llm.PICK_SEEN_SCHEMA) if seen
                            else (llm.PICK_SYSTEM_PROMPT, llm.PICK_JSON_RULE, llm.PICK_SCHEMA))
    if backend == "cli":
        answer = llm_cli.ask(system + rule, content, timeout=remaining)
        text, model = answer["text"], answer.get("model") or llm_cli.model_alias()
    else:
        model = llm.model_id()
        text = llm.ask(system, schema, content, timeout=remaining)
    parsed = llm.parse_pick(text, {o["song_id"] for o in offers},
                            category_ids={c["id"] for c in categories or [] if c.get("id")})
    return {"model": model, "picks": parsed["picks"], "category": None if seen else parsed["category"],
            "directions": parsed.get("directions") or []}


def pick(backend: str, offered: list[tuple[dict, dict]], *, brief: str | None = None, customer_kind: str = "agency",
         category: str | None = None, info: dict | None = None, timeout: float | None = None,
         recent: list[str] | None = None, categories: list[dict] | None = None, seen: dict | None = None,
         declined: list[str] | None = None, nudge: str | None = None) -> dict:
    """Ask the model once, text only, to choose up to three of `offered` ((catalogue entry, analysis) pairs).

    Other songs: `declined` are the titles the customer turned down (not in `offered`); `nudge` their words about
    what they want instead. Both go to the model as text (llm.build_user_content).

    Hard wall-clock cap: `timeout` or SYNC_NOW_PICK_TIMEOUT (default 8 s). Returns {"ok", "picks", "backend",
    "model", "category", "directions", "note", "failure", "elapsed_s"}; never raises. "failure" is None, "timeout"
    or "error"; on failure "picks" and "directions" are empty and "note" says why. "directions" are up to three
    short Romanian directions for other songs, written in the same answer (llm.parse_directions).
    `seen` is what look() found ({"clip_summary", "product", "ad_needs", "category": text}); it goes to the model as
    text and the reply is the picks only ("category" None). Without it the model also reports the category from
    the brief, out of `categories` ([{"id", "label"}]; see llm.parse_category). `recent`: song ids shown to the
    last customers, most recent first. The songs go to the model in a fresh random order on every call.
    """
    t0 = time.monotonic()
    cap = pick_timeout_s() if timeout is None else float(timeout)
    deadline = t0 + cap
    offers = [song_offer(entry, analysis) for entry, analysis in offered]
    add_ranks(offers)
    random.shuffle(offers)
    offered_ids = {o["song_id"] for o in offers}
    recent_ids = [sid for sid in dict.fromkeys(recent or []) if sid in offered_ids]

    value, exc = _capped(lambda: _pick_once(backend, brief, customer_kind, category, info, offers, deadline,
                                            recent_ids, categories, seen, declined, nudge), cap, deadline)
    out: dict[str, Any] = {"ok": False, "picks": [], "backend": backend, "model": None, "note": None,
                           "failure": None, "category": None, "directions": []}
    if exc is None:
        out.update(value, ok=True)
    else:
        mine = isinstance(exc, (llm.ModelError, llm_cli.CliError, PickTimeout))
        log.warning("pick via %s fell back to features: %s%s", backend, type(exc).__name__,
                    f" ({exc})" if mine else "")
        note = _failure_note(exc)
        out.update(failure="timeout" if note == TIMEOUT_NOTE else "error", note=note)
    out["elapsed_s"] = round(time.monotonic() - t0, 2)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m songbrain.explain", description=__doc__.splitlines()[0])
    parser.add_argument("--brief")
    parser.add_argument("--clip", help="a clip path, relative to data/ or absolute")
    parser.add_argument("--customer-kind", default="agency",
                        choices=["agency", "festival_sponsor", "creator_brand_deal"])
    args = parser.parse_args(argv)
    if not args.brief and not args.clip:
        parser.error("give --brief or --clip")
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    print(json.dumps(explain(brief=args.brief, clip_path=args.clip, customer_kind=args.customer_kind),
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
