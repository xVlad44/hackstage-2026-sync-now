"""Explain a match: what the model saw in the clip and why each song fits.

`match()` answers in well under a second from audio features alone. The API then runs `explain()` on a background
thread; its text replaces the feature reasons on the results screen a few seconds later. There are two ways to the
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
import sys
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
        if candidates is None:
            candidates = _match.match(brief=brief, clip_path=clip_path, customer_kind=customer_kind)["candidates"]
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
