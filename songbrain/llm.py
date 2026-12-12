"""The optional model call behind the matcher.

One request: the brief, a short summary of each song (title, tempo, moods, frequent lyric words) and up to four small
JPEG frames from the clip. The model answers, per song, a fit from 0 to 1 and one Romanian sentence. Everything here
raises on failure; `songbrain.match` owns the five-second budget and the fallback to audio features.

Nothing personal may reach the model (event rule): the caller strips frames that show a face before calling.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = "claude-opus-5-5"

# Models that take `output_config.effort` (older ones reject it).
_EFFORT_PREFIXES = (
    "claude-opus-5", "claude-fable", "claude-mythos", "claude-sonnet-5", "claude-haiku-5",
    "claude-opus-4-6", "claude-opus-4-7", "claude-opus-4-8", "claude-sonnet-4-6",
)
# Models that take the server-side refusal fallback (`fallbacks: "default"`).
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM_PROMPT = (
    "You help a music label match songs from its catalogue to a brand's ten-second product video. "
    "You get the brand's brief (Romanian or English), sometimes a few frames of the clip, and a list of songs with "
    "title, tempo, moods and frequent lyric words. For every song, give a fit from 0 to 1 (how well it suits this "
    "brief and clip) and one short reason in Romanian with correct diacritics (ă, â, î, ș, ț). The reason must be "
    "concrete and only use facts given here, for example the tempo, a mood or a lyric word. Return every song id "
    "you were given, exactly once."
)

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "songs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "song_id": {"type": "string"},
                    "fit": {"type": "number"},
                    "reason": {"type": "string"},
                },
                "required": ["song_id", "fit", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["songs"],
    "additionalProperties": False,
}


class ModelError(RuntimeError):
    """The model call did not give a usable answer."""


def load_env() -> None:
    """Load `.env` from the repo root into the environment (never overrides what is already set)."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover - python-dotenv is in the shared env
        return
    load_dotenv(REPO_ROOT / ".env", override=False)


def available() -> bool:
    """True when a key is configured; the model path runs only then."""
    load_env()
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def model_id() -> str:
    load_env()
    return os.environ.get("SYNC_NOW_MODEL", "").strip() or DEFAULT_MODEL


def make_client(timeout: float):
    """The official SDK client. No retries: the matcher has one shot inside its budget."""
    import anthropic

    return anthropic.Anthropic(timeout=max(0.5, timeout), max_retries=0)


def build_user_content(brief: str | None, customer_kind: str, clip: dict | None, songs: list[dict],
                       frames: list[bytes]) -> list[dict]:
    content: list[dict] = []
    for jpeg in frames[:4]:
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg",
                       "data": base64.standard_b64encode(jpeg).decode("ascii")},
        })
    lines = [f"Customer kind: {customer_kind}.", f"Brief: {brief.strip() if brief else '(none, match the clip)'}"]
    if clip:
        lines.append(
            "Clip (measured locally): duration {d:.1f} s, {n} shot(s), motion {m:.2f}, brightness {b:.2f}, "
            "warmth {w:.2f} (all 0..1).".format(d=clip.get("duration", 0.0), n=len(clip.get("shots") or []) or 1,
                                               m=clip.get("motion", 0.5), b=clip.get("brightness", 0.5),
                                               w=clip.get("warmth", 0.5)))
    if clip and not frames:
        lines.append("No frames are attached.")
    elif frames:
        lines.append(f"{len(frames[:4])} frame(s) of the clip are attached above.")
    lines.append("Songs:")
    lines.append(json.dumps(songs, ensure_ascii=False, sort_keys=True))
    content.append({"type": "text", "text": "\n".join(lines)})
    return content


def _text_of(response: Any) -> str:
    for block in getattr(response, "content", None) or []:
        if getattr(block, "type", None) == "text":
            return block.text
    raise ModelError("no text block in the answer")


def parse_answer(text: str, song_ids: set[str]) -> dict[str, dict]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ModelError(f"answer is not JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("songs"), list):
        raise ModelError("answer has no song list")
    out: dict[str, dict] = {}
    for item in data["songs"]:
        if not isinstance(item, dict):
            continue
        sid = item.get("song_id")
        if sid not in song_ids or sid in out:
            continue
        try:
            fit = float(item.get("fit"))
        except (TypeError, ValueError):
            continue
        reason = " ".join(str(item.get("reason") or "").split())[:200]
        out[sid] = {"fit": min(1.0, max(0.0, fit)), "reason": reason}
    if not out:
        raise ModelError("answer rated none of the songs")
    return out


def rate_songs(brief: str | None, songs: list[dict], frames: list[bytes], *, customer_kind: str = "agency",
               clip: dict | None = None, client: Any = None, timeout: float = 5.0) -> dict[str, dict]:
    """Ask the model once. Returns {song_id: {"fit": 0..1, "reason": str}}; raises on any failure."""
    model = model_id()
    client = client if client is not None else make_client(timeout)
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": 4000,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": build_user_content(brief, customer_kind, clip, songs, frames)}],
        "output_config": {"format": {"type": "json_schema", "schema": RESPONSE_SCHEMA}},
    }
    if model.startswith(_EFFORT_PREFIXES):
        params["output_config"]["effort"] = "low"  # a short rating; keep it inside the five seconds
    if model in _FALLBACK_MODELS:
        response = client.beta.messages.create(betas=[_FALLBACK_BETA], fallbacks="default", **params)
    else:
        response = client.messages.create(**params)
    if getattr(response, "stop_reason", None) == "refusal":
        raise ModelError("the model declined")
    if getattr(response, "stop_reason", None) == "max_tokens":
        raise ModelError("the answer was cut off")
    return parse_answer(_text_of(response), {s["song_id"] for s in songs})
