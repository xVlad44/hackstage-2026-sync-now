"""Pins: a saved pick for one exact scenario, replayed by the server instead of asking the model (docs/demo-pins.md).

A pin is one file, data/pins/<key>.json:

    {"key", "brief", "clip_sha1" | null, "clip_path" | null, "category_sent" | null, "created_at", "label",
     "picked_by", "logged_at", "candidates": [{"song_id", "score", "reason"}], "clip_summary" | null,
     "saw_frames", "detected_category": {...} | null}

The key hashes the brief normalised (`normalise_brief`), the sha1 of the clip file's bytes (null without a clip) and
the category the request sent (null without one); the customer kind is not part of it. `run_match` looks a request's
key up before calling the matcher (`lookup`) and, on a hit, builds the result from the pin (`replay`).
SYNC_NOW_PINS=off turns the lookup off. Pins are written by tools/demo_pin.py from lines of data/logs/match.jsonl.

A pin for a product (a rehearsed object filmed live, so the clip's bytes differ every time) also carries
`"product": {"category": "<category id>", "words": ["cola", "doza"]}`. When no pin matches the exact clip, the
API's live look at the clip may still find it (`lookup_product`): the look read that category itself (source
"model", confidence PRODUCT_CONFIDENCE or more) and one of the words is in the look's own text. The pin's songs and
reasons are then replayed for the new clip, like an exact pin. SYNC_NOW_PRODUCT_PINS=off turns this off.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

from common.paths import data_dir, to_abs

log = logging.getLogger("sync_now.pins")

PINS_ENV = "SYNC_NOW_PINS"
PRODUCT_ENV = "SYNC_NOW_PRODUCT_PINS"
OFF_VALUES = {"off", "0", "false", "no"}
PRODUCT_CONFIDENCE = 0.75  # the look must be at least this sure of the category to replay a product pin
MAX_PRODUCT_WORDS = 12
WORD_ENDING = 4  # letters a word may have after a product word and still match it: "ceas" in "ceasul"
MAX_CANDIDATES = 3
# The reason on a song that fills the place of a pinned song no longer on offer (chosen now, by features).
FILL_REASON = "Completează lista după tempo și energie."
NO_DETECTION = {"id": None, "label": None, "source": None, "confidence": None, "why": None}

_PUNCT_RE = re.compile(r"[^\w\s]|_")


def enabled() -> bool:
    return os.environ.get(PINS_ENV, "").strip().lower() not in OFF_VALUES


def product_enabled() -> bool:
    """Product pins are on unless SYNC_NOW_PRODUCT_PINS (or SYNC_NOW_PINS) is off."""
    return enabled() and os.environ.get(PRODUCT_ENV, "").strip().lower() not in OFF_VALUES


def pins_dir() -> Path:
    return data_dir() / "pins"


# ---------------------------------------------------------------------------------------------------------------- key

def normalise_brief(text: str | None) -> str:
    """Casefolded, accents stripped, punctuation turned into spaces, spaces collapsed; "" for no brief."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()
    return " ".join(_PUNCT_RE.sub(" ", plain).split())


def pin_key(brief: str | None, clip_sha1: str | None, category: str | None) -> str:
    payload = json.dumps([normalise_brief(brief), clip_sha1 or None, (category or "").strip() or None])
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


_sha_cache: dict[tuple[str, int, int], str] = {}
_sha_lock = threading.Lock()
SHA_CACHE_MAX = 256


def clip_sha1(path: str | os.PathLike) -> str | None:
    """sha1 of the file's bytes, cached by (path, size, mtime); None when the file cannot be read."""
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return None
    key = (str(p.resolve()), st.st_size, st.st_mtime_ns)
    with _sha_lock:
        if key in _sha_cache:
            return _sha_cache[key]
    h = hashlib.sha1()
    try:
        with open(p, "rb") as fh:
            while chunk := fh.read(1024 * 1024):
                h.update(chunk)
    except OSError:
        return None
    digest = h.hexdigest()
    with _sha_lock:
        if len(_sha_cache) >= SHA_CACHE_MAX:
            _sha_cache.clear()
        _sha_cache[key] = digest
    return digest


# -------------------------------------------------------------------------------------------------------------- store

_cache: dict[str, Any] = {"sig": None, "pins": {}}
_cache_lock = threading.Lock()


def load_all() -> dict[str, dict]:
    """Every readable pin by key. Kept in memory and read again only when the folder's mtime changes (the tool
    writes by rename, so adding, replacing and removing a pin all change it)."""
    folder = pins_dir()
    try:
        sig = (str(folder.resolve()), folder.stat().st_mtime_ns)
    except OSError:
        return {}
    with _cache_lock:
        if _cache["sig"] == sig:
            return _cache["pins"]
    pins: dict[str, dict] = {}
    for f in sorted(folder.glob("*.json")):
        if f.name.startswith("."):
            continue
        try:
            pin = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("skipping unreadable pin %s: %s", f.name, exc)
            continue
        if isinstance(pin, dict) and isinstance(pin.get("candidates"), list) and pin.get("key") == f.stem:
            pins[f.stem] = pin
        else:
            log.warning("skipping pin %s: not a pin, or its key is not its file name", f.name)
    with _cache_lock:
        _cache["sig"], _cache["pins"] = sig, pins
    return pins


def save(pin: dict) -> Path:
    """Write a pin atomically (temp file, then rename) as data/pins/<key>.json."""
    folder = pins_dir()
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{pin['key']}.json"
    tmp = folder / f".{pin['key']}.json.tmp"
    tmp.write_text(json.dumps(pin, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, dest)
    return dest


def delete(key: str) -> bool:
    if not re.fullmatch(r"[0-9a-f]{1,64}", key or ""):
        return False
    target = pins_dir() / f"{key}.json"
    if not target.is_file():
        return False
    target.unlink()
    return True


def lookup(brief: str | None, clip_path: str | None, category: str | None) -> dict | None:
    """The pin for this request, or None (pins off, none saved, no match). The clip is hashed only when some pin
    has a clip."""
    if not enabled():
        return None
    pins = load_all()
    if not pins:
        return None
    sha = None
    if clip_path:
        if not any(p.get("clip_sha1") for p in pins.values()):
            return None
        sha = clip_sha1(to_abs(clip_path))
        if sha is None:
            return None
    return pins.get(pin_key(brief, sha, category))


# ------------------------------------------------------------------------------------------------------------ product

def clean_words(raw: Any) -> list[str]:
    """"cola, Doză" or ["cola", "Doză"] -> ["cola", "doza"]: each word as normalise_brief writes it, each once, at
    most MAX_PRODUCT_WORDS."""
    items = raw.split(",") if isinstance(raw, str) else (raw if isinstance(raw, list) else [])
    out: list[str] = []
    for item in items:
        word = normalise_brief(item) if isinstance(item, str) else ""
        if word and word not in out:
            out.append(word)
    return out[:MAX_PRODUCT_WORDS]


def product_of(pin: dict) -> dict | None:
    """{"category", "words"} when the pin can match by product (a category and at least one word), else None."""
    block = pin.get("product") if isinstance(pin, dict) else None
    if not isinstance(block, dict):
        return None
    category = str(block.get("category") or "").strip()
    words = clean_words(block.get("words"))
    return {"category": category, "words": words} if category and words else None


def words_found(words: list[str], texts: list[str | None] | tuple) -> list[str]:
    """The product words that occur in `texts`, compared as normalise_brief writes them (no case, no diacritics):
    a word matches at the start of a word of the text, which may go on for up to WORD_ENDING letters ("ceas" in
    "ceasul", "cola" in "coca-cola"). Stems that change ("doza", "dozele") need both forms listed."""
    text = normalise_brief(" ".join(t for t in texts or () if isinstance(t, str)))
    return [w for w in words if re.search(rf"(?<!\w){re.escape(w)}\w{{0,{WORD_ENDING}}}(?!\w)", text)]


def has_product_pins() -> bool:
    return product_enabled() and any(product_of(p) for p in load_all().values())


def lookup_product(detected: dict | None, texts: list[str | None] | tuple) -> tuple[dict, list[str]] | None:
    """(the pin, the words found) for a clip whose live look read `detected` and said `texts` (its why and its
    summary); None when product pins are off, the detection is not the model's own, its confidence is under
    PRODUCT_CONFIDENCE, or no pin's product has that category and one of its words in the texts. With several, the
    one with the most words found, then the newest."""
    if not product_enabled():
        return None
    det = detected if isinstance(detected, dict) else {}
    confidence = det.get("confidence")
    if (det.get("source") != "model" or not det.get("id") or not isinstance(confidence, (int, float))
            or confidence < PRODUCT_CONFIDENCE):
        return None
    best: tuple[tuple, dict, list[str]] | None = None
    for pin in load_all().values():
        product = product_of(pin)
        if not product or product["category"] != det["id"]:
            continue
        found = words_found(product["words"], texts)
        rank = (len(found), pin.get("created_at") or "")
        if found and (best is None or rank > best[0]):
            best = (rank, pin, found)
    return (best[1], best[2]) if best else None


# ------------------------------------------------------------------------------------------------------------- replay

def replay(pin: dict, brief: str | None, clip_path: str | None, clip_length: float | None,
           categories: list[dict] | None) -> dict | None:
    """The Match result for a pin, built by songbrain.match.candidates_from_picks the way a model pick is built,
    with an "explain" record (source "pin") ready at once. None when no pinned song is still on offer."""
    from api.jobs import call_seat  # lazy: tools/demo_pin.py imports this module without the API

    picks = [{"song_id": c.get("song_id"), "fit": c.get("score"), "reason": c.get("reason")}
             for c in pin.get("candidates") or [] if isinstance(c, dict) and c.get("song_id")][:MAX_CANDIDATES]
    detected = pin.get("detected_category") if isinstance(pin.get("detected_category"), dict) else dict(NO_DETECTION)
    category = pin.get("category_sent")
    kwargs: dict[str, Any] = {"brief": brief, "clip_path": clip_path, "clip_length": clip_length,
                              "category": category, "categories": categories,
                              "detected_category": detected.get("id"), "fill_reason": FILL_REASON}
    built = call_seat("songbrain.match", "candidates_from_picks", picks, **kwargs)
    kept = built.get("kept") or []
    if not kept:
        return None
    explain = {"status": "done", "source": "pin", "backend": None, "model": None,
               "saw_frames": bool(pin.get("saw_frames")), "clip_summary": pin.get("clip_summary"),
               "songs": [{"song_id": p["song_id"], "fit": round(float(p.get("fit") or 0.0), 2),
                          "reason": p.get("reason")} for p in kept],
               "note": None, "elapsed_s": None, "pin_key": pin.get("key"), "pinned_at": pin.get("created_at")}
    return {"candidates": built["candidates"], "explain": explain, "detected_category": dict(detected),
            "category_used": category or detected.get("id"), "pinned": True}


# --------------------------------------------------------------------------------------------------------- from a log

def from_log_line(line: dict, label: str = "", line_no: int | None = None) -> dict:
    """A pin from one line of data/logs/match.jsonl (see api.routes_media.log_match). Raises ValueError when the line
    has no songs or its clip is missing."""
    cands = [{"song_id": c.get("song_id"), "score": c.get("score"), "reason": c.get("reason")}
             for c in line.get("candidates") or [] if isinstance(c, dict) and c.get("song_id")]
    if not cands:
        raise ValueError("the log line has no songs")
    clip_path = line.get("clip_path")
    sha = None
    if clip_path:
        sha = clip_sha1(to_abs(clip_path))
        if sha is None:
            raise ValueError(f"the clip {clip_path} is not readable under {data_dir()}")
    brief = line.get("brief")
    category = line.get("category_sent")
    detected = line.get("detected_category")
    return {
        "key": pin_key(brief, sha, category), "brief": brief, "clip_sha1": sha, "clip_path": clip_path,
        "category_sent": category, "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "label": label or "",
        "picked_by": line.get("picked_by"), "logged_at": line.get("at"), "log_line": line_no,
        "candidates": cands[:MAX_CANDIDATES], "clip_summary": line.get("clip_summary"),
        "saw_frames": bool(line.get("saw_frames")),
        "detected_category": detected if isinstance(detected, dict) else None,
        "category_used": line.get("category_used"),
    }
