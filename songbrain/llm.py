"""The model request behind `songbrain.explain` (path A: the official `anthropic` SDK, with ANTHROPIC_API_KEY).

One request: the brief, a short summary of each song (title, tempo, moods, where the cut sits) and up to four small
JPEG frames from the clip. The model answers, per song, a fit from 0 to 1 and one Romanian sentence, plus one
sentence on what the clip shows. `build_user_content` is shared with path B (`songbrain.llm_cli`). Everything here
raises on failure; `songbrain.explain` owns the fallback to audio features.

Nothing personal may reach the model (event rule): the caller strips frames that show a face before calling.
"""
from __future__ import annotations

import base64
import json
import os
import re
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


# Romanian labels for the customer kinds (the commerce half owns the ids; songbrain does not import it).
KIND_LABELS = {
    "local_brand": "Brand local",
    "festival_sponsor": "Sponsor de festival",
    "creator_brand_deal": "Creator cu un brand",
    "agency": "Agenție",
}


def kind_line(customer_kind: str | None) -> str:
    """"Customer kind: Brand local (local_brand)."; an unknown kind becomes a generic client, never raw text."""
    kind = re.sub(r"[^a-z0-9_]", "", str(customer_kind or "").strip().lower())[:40]
    if kind in KIND_LABELS:
        return f"Customer kind: {KIND_LABELS[kind]} ({kind})."
    return "Customer kind: Client (other)."


def build_user_content(brief: str | None, customer_kind: str, clip: dict | None, songs: list[dict],
                       frames: list[bytes], category: str | None = None,
                       recent: list[str] | None = None, categories: list[dict] | None = None) -> list[dict]:
    """The user message. `category` is the customer's own choice as text ("Tehnologie (tech)"); `categories`
    the list the model reports its own reading of the ad from ([{"id", "label"}])."""
    content: list[dict] = []
    for jpeg in frames[:4]:
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg",
                       "data": base64.standard_b64encode(jpeg).decode("ascii")},
        })
    lines = [kind_line(customer_kind)]
    if category:
        lines.append(f"Brand category: {category.strip()[:80]}.")
    if categories:
        listed = "; ".join(f"{c['id']}: {c['label']}" for c in categories if c.get("id"))
        lines.append(f"Ad categories (id: label): {listed}.")
    lines.append(f"Brief: {brief.strip() if brief else '(none, match the clip)'}")
    if recent:
        lines.append("Shown to the last customers (most recent first): " + ", ".join(recent) + ".")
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


_CEDILLA = str.maketrans({"ş": "ș", "Ş": "Ș", "ţ": "ț", "Ţ": "Ț"})


def _songs_from(data: Any, song_ids: set[str], max_len: int = 200) -> dict[str, dict]:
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
        reason = " ".join(str(item.get("reason") or "").split()).translate(_CEDILLA)[:max_len]
        out[sid] = {"fit": min(1.0, max(0.0, fit)), "reason": reason}
    if not out:
        raise ModelError("answer rated none of the songs")
    return out


def parse_answer(text: str, song_ids: set[str]) -> dict[str, dict]:
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ModelError(f"answer is not JSON: {exc}") from exc
    return _songs_from(data, song_ids)


def ask(system: str, schema: dict, content: list[dict], *, client: Any = None, timeout: float = 5.0) -> str:
    """One request through the official SDK with a JSON-schema answer. Returns the answer's text; raises on any
    failure (refusal, cut off, no text, SDK errors)."""
    model = model_id()
    client = client if client is not None else make_client(timeout)
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": 4000,
        "system": system,
        "messages": [{"role": "user", "content": content}],
        "output_config": {"format": {"type": "json_schema", "schema": schema}},
    }
    if model.startswith(_EFFORT_PREFIXES):
        params["output_config"]["effort"] = "low"  # a short answer; keep it quick
    if model in _FALLBACK_MODELS:
        response = client.beta.messages.create(betas=[_FALLBACK_BETA], fallbacks="default", **params)
    else:
        response = client.messages.create(**params)
    if getattr(response, "stop_reason", None) == "refusal":
        raise ModelError("the model declined")
    if getattr(response, "stop_reason", None) == "max_tokens":
        raise ModelError("the answer was cut off")
    return _text_of(response)


def rate_songs(brief: str | None, songs: list[dict], frames: list[bytes], *, customer_kind: str = "agency",
               clip: dict | None = None, client: Any = None, timeout: float = 5.0) -> dict[str, dict]:
    """Ask the model once. Returns {song_id: {"fit": 0..1, "reason": str}}; raises on any failure."""
    text = ask(SYSTEM_PROMPT, RESPONSE_SCHEMA, build_user_content(brief, customer_kind, clip, songs, frames),
               client=client, timeout=timeout)
    return parse_answer(text, {s["song_id"] for s in songs})


# ------------------------------------------------------------------------------------------------- explain a match

EXPLAIN_SYSTEM_PROMPT = (
    "You write the short texts a music label shows a brand next to the songs it matched to the brand's "
    "ten-second product clip. You get the customer kind, the brand's brief (Romanian or English, sometimes "
    "none), the clip's measurements, sometimes up to four frames of the clip, and the candidate songs with "
    "title, tempo, moods, the section the cut comes from (intro, verse = strofă, chorus = refren, "
    "bridge = punte, outro = final) and where the cut sits in the song, in seconds.\n"
    "Write in Romanian with correct diacritics (ă, â, î, ș, ț; ș and ț with a comma below).\n"
    "clip_summary: when frames are attached, one short sentence on what the clip shows: the object, the "
    "setting, the light, the camera movement. When no frames are attached, an empty string. Never describe, "
    "guess at or mention people.\n"
    "For every song: a fit from 0 to 1 (how well it suits this clip and brief) and one sentence of at most 25 "
    "words that names something concrete in the clip or the brief and what in the song meets it (the tempo, a "
    "mood, the section of the cut). Use only the facts given here; do not invent lyrics, instruments, artists "
    "or brands. Return every song id you were given, exactly once.\n"
    "The brand reads this on a phone: plain Romanian only. Say moods and sections in Romanian words (cald, "
    "relaxat, luminos, energic, calm; refren, strofă), never the English labels and never in quotes. Do not "
    "quote the clip's 0 to 1 measurements as numbers; say them in words (mișcare lentă, lumină caldă). A tempo "
    "is written like \"tempoul de 100 de bătăi pe minut\" or \"100 BPM\"."
)

EXPLAIN_JSON_RULE = (
    "\nReply with one JSON object only: no prose, no code fences. Its shape: "
    '{"clip_summary": "...", "songs": [{"song_id": "...", "fit": 0.0, "reason": "..."}]}'
)

EXPLAIN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "clip_summary": {"type": "string"},
        "songs": RESPONSE_SCHEMA["properties"]["songs"],
    },
    "required": ["clip_summary", "songs"],
    "additionalProperties": False,
}


def json_object_in(text: str) -> dict:
    """The first JSON object in a model's text, tolerating code fences and stray prose around it."""
    if not isinstance(text, str):
        raise ModelError("answer is not text")
    stripped = text.strip()
    try:
        data = json.loads(stripped)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    start = stripped.find("{")
    while start != -1:
        try:
            data, _ = decoder.raw_decode(stripped, start)
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
        start = stripped.find("{", start + 1)
    raise ModelError("answer holds no JSON object")


def parse_explain(text: str, song_ids: set[str]) -> dict:
    """{"clip_summary": str | None, "songs": {song_id: {"fit", "reason"}}}; raises ModelError when unusable."""
    data = json_object_in(text)
    songs = _songs_from(data, song_ids, max_len=240)
    summary = " ".join(str(data.get("clip_summary") or "").split()).translate(_CEDILLA)[:240]
    return {"clip_summary": summary or None, "songs": songs}


# ------------------------------------------------------------------------------------------- the model picks the songs

PICK_SYSTEM_PROMPT = (
    "You choose songs from a music label's catalogue for a brand's short product video (about ten seconds). "
    "You get the customer kind, the brand's category, the brand's brief (Romanian or English, sometimes none), "
    "sometimes the clip's measurements and up to four frames of it, and every song on offer with title, artist, "
    "tempo in BPM, energy (0 to 1), moods of the sound, mode (major or minor), brightness of the sound (0 to 1), "
    "tier (hit, new_release, catalogue), energy_rank and tempo_rank (where the song stands among the songs on "
    "offer, 1 = highest; the raw numbers are bunched, so the ranks tell the songs apart) and, for most songs, "
    "notes from the label: language of the lyrics, genre, lyric_mood (the mood of the words), theme (what the "
    "lyrics are about) and flags.\n"
    "Judge only from the data given here and from what you see in the frames; do not rely on anything else you "
    "may know about these songs or artists.\n"
    "Use the notes. The theme and the mood of the words must not clash with the product, the category or the "
    "brief: a break-up or angry song is a poor fit for a cheerful product; a party song is a poor fit for a bank. "
    "A song flagged explicit_language, sexual, alcohol, drugs or violence is never picked for children's "
    "products, and for finance, telecom, food or coffee only as a last resort. For a clearly local Romanian "
    "brief, prefer Romanian lyrics when the fit is otherwise equal.\n"
    "The clip is usually filmed quickly on a phone. Pick for the product and for what an ad for it needs (a "
    "fizzy drink wants lift, a bank wants calm trust), not for the room's light or a still camera; mention light "
    "or camera movement in a reason only when it helps.\n"
    "Pick up to three songs, best first. Fit comes first. Variety among the three (different tempo, energy or "
    "mood) only breaks ties between songs of similar fit; never take a weaker song for variety.\n"
    "Some song ids may be listed as shown to the last customers. That list never touches the first pick: the "
    "first pick is always the best fit on offer, shown recently or not (a song whose words are about the very "
    "product in the clip stays first every time). For the second and third picks it breaks ties: among songs "
    "of similar fit, prefer songs not shown recently. Never more than one recently shown song among the three, "
    "unless fewer than three other songs fit well.\n"
    "The customer must never learn about this list: a reason never says that a song was or was not shown before. "
    "A reason speaks only of what suits the product: it never says that a song is safe, has no flags or has no "
    "problematic subject. "
    "Write in Romanian with correct diacritics (ă, â, î, ș, ț; ș and ț with a comma below).\n"
    "clip_summary: when frames are attached, one short sentence on what the clip shows: the object, the "
    "setting, the light, the camera movement. When no frames are attached, an empty string. Never describe, "
    "guess at or mention people.\n"
    "category: what the ad is for, judged from the frames and the brief, never from people: id is one of the "
    "listed category ids, or an empty string when nothing shows it (a test pattern, a plain object); confidence "
    "from 0 to 1; why is a short Romanian phrase of at most 8 words naming what shows it. A brand category "
    "given in the request may have been chosen on a form before filming: when the frames clearly show another "
    "kind of product, trust the frames, report that category here and pick the songs for it. Otherwise (no "
    "frames, or frames that do not clearly show another product) pick for the given category, and still report "
    "here what you see yourself.\n"
    "For each pick: the song_id exactly as given, a fit from 0 to 1 (how well it suits this brief, category and "
    "clip) and one concrete sentence of at most 16 words that names what in the brief, the category or the clip "
    "the song answers and how (its tempo, energy, a mood, or in plain words what the song is about). Never quote "
    "lyrics. With this many songs on offer a partial fit should be rare: write \"se potrivește doar parțial\" "
    "only when nothing on offer suits better, and never for all three picks.\n"
    "The brand reads this on a phone: plain Romanian only. Say moods in Romanian words (energic, cald, luminos, "
    "relaxat, calm), never the English labels and never in quotes. Do not quote the 0 to 1 numbers; say them in "
    "words. A tempo is written like \"100 BPM\"."
)

PICK_JSON_RULE = (
    "\nReply with one JSON object only: no prose, no code fences. Its shape: "
    '{"clip_summary": "", "category": {"id": "", "confidence": 0.0, "why": ""}, '
    '"picks": [{"song_id": "...", "fit": 0.0, "reason": "..."}]}'
)

PICK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "clip_summary": {"type": "string"},
        "category": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "confidence": {"type": "number"}, "why": {"type": "string"}},
            "required": ["id", "confidence", "why"],
            "additionalProperties": False,
        },
        "picks": RESPONSE_SCHEMA["properties"]["songs"],
    },
    "required": ["clip_summary", "category", "picks"],
    "additionalProperties": False,
}


def parse_category(data: Any, category_ids: set[str]) -> dict | None:
    """The model's reading of the ad: {"id": a listed id or None, "confidence": 0..1 or None, "why": str or None};
    None when the answer has no category object at all. An unknown id becomes None (strict)."""
    if not isinstance(data, dict):
        return None
    raw = data.get("id")
    cid = raw.strip() if isinstance(raw, str) and raw.strip() in category_ids else None
    try:
        confidence = min(1.0, max(0.0, float(data.get("confidence"))))
    except (TypeError, ValueError):
        confidence = None
    why = " ".join(str(data.get("why") or "").split()).translate(_CEDILLA)[:120] or None
    return {"id": cid, "confidence": confidence, "why": why}


def parse_pick(text: str, song_ids: set[str], limit: int = 3, category_ids: set[str] | None = None) -> dict:
    """{"clip_summary": str | None, "category": see parse_category, "picks": [{"song_id", "fit", "reason"}]} in
    the model's order, unknown and repeated ids and empty reasons dropped, at most `limit`; raises ModelError when
    no pick is usable."""
    data = json_object_in(text)
    picks = data.get("picks")
    if not isinstance(picks, list):
        raise ModelError("answer has no pick list")
    rated = _songs_from({"songs": picks}, song_ids, max_len=240)
    out = [{"song_id": sid, "fit": v["fit"], "reason": v["reason"]} for sid, v in rated.items() if v["reason"]]
    if not out:
        raise ModelError("no pick carries a reason")
    summary = " ".join(str(data.get("clip_summary") or "").split()).translate(_CEDILLA)[:240]
    return {"clip_summary": summary or None, "picks": out[:limit],
            "category": parse_category(data.get("category"), category_ids or set())}
