"""Match songs from the label's catalogue to a brief or a clip (CONTRACTS.md, shape 4).

Path 1, always available: what is wanted (tempo, energy, moods) comes from a small Romanian/English keyword lexicon
for the brief and from `sync.clipinfo.describe` for a clip; each clear song's analysis is scored against it.
Path 2, only with ANTHROPIC_API_KEY: one model call rates the songs too, inside a hard five-second budget, and its fit
is blended with the feature score. Frames go to the model only when no face is found in any of them.

CLI: python -m songbrain.match --brief "..." | --clip clips/x.mp4 [--customer-kind agency] [--clip-length 10]
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

if __package__ in (None, ""):  # allow `python songbrain/match.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.paths import data_dir, to_abs  # noqa: E402
from songbrain import llm  # noqa: E402

log = logging.getLogger("songbrain.match")

MODEL_BUDGET_S = 5.0
MAX_CANDIDATES = 3
DEFAULT_LENGTH = 15.0
FRAME_COUNT = 4
FRAME_WIDTH = 320
MODEL_WEIGHT = 0.5

NO_MODEL = "Potrivire după tempo și energie, fără model."
TIMEOUT_NOTE = "Modelul nu a răspuns în 5 secunde: potrivire după tempo și energie, fără model."
ERROR_NOTE = "Modelul nu a fost disponibil: potrivire după tempo și energie, fără model."
FACE_NOTE = "Cadrele clipului nu au fost trimise modelului: în ele apare o față."
UNRATED_NOTE = "Modelul nu a evaluat această piesă: potrivire după tempo și energie, fără model."
FACE_UNCHECKED_NOTE ="Cadrele clipului nu au fost trimise modelului: verificarea fețelor nu a putut rula."

TIER_RANK = {"hit": 0, "new_release": 1, "catalogue": 2}

# Brief lexicon: stems without diacritics. A word matches a stem when equal to it, or, for stems of four letters or
# more, when it starts with it ("cald" matches "caldă", "calde", "căldură").
_LEXICON_GROUPS: list[tuple[tuple[str, ...], dict]] = [
    (("cald", "warm", "cozy", "confort"), {"moods": ["warm"]}),
    (("energ", "dinamic", "dynamic", "alert"), {"tempo": 124, "energy": 0.8, "moods": ["energetic"]}),
    (("calm", "linist", "relax", "chill", "senin"), {"tempo": 82, "energy": 0.35, "moods": ["calm", "soft"]}),
    (("dimine", "morning", "rasarit", "sunrise"), {"tempo": 96, "energy": 0.5, "moods": ["bright", "warm"]}),
    (("toamn", "autumn"), {"tempo": 88, "energy": 0.4, "moods": ["warm", "calm"]}),
    (("vara", "summer"), {"tempo": 116, "energy": 0.7, "moods": ["bright", "energetic"]}),
    (("iarn", "winter", "craciun", "christmas"), {"tempo": 90, "energy": 0.4, "moods": ["warm", "calm"]}),
    (("sport", "fitness", "alerg", "running", "gym", "antrenament", "workout"),
     {"tempo": 128, "energy": 0.85, "moods": ["energetic"]}),
    (("cafe", "coffee", "espresso"), {"tempo": 92, "energy": 0.45, "moods": ["warm", "easy"]}),
    (("festival", "party", "petrecer", "concert", "dans", "dance", "club"),
     {"tempo": 124, "energy": 0.85, "moods": ["energetic", "bright"]}),
    (("lux", "luxos", "luxury", "premium", "elegan"), {"tempo": 88, "energy": 0.45, "moods": ["calm", "soft"]}),
    (("copi", "kids", "child", "familie", "family", "jucari"),
     {"tempo": 108, "energy": 0.6, "moods": ["bright", "happy"]}),
    (("lent", "slow", "incet"), {"tempo": 80, "energy": 0.35, "moods": ["calm"]}),
    (("rapid", "fast", "repede"), {"tempo": 128, "energy": 0.8, "moods": ["energetic"]}),
    (("vesel", "happy", "fericit", "bucur", "fun", "distract"),
     {"tempo": 112, "energy": 0.65, "moods": ["bright", "happy"]}),
    (("romantic", "dragost", "love", "iubir"), {"tempo": 84, "energy": 0.4, "moods": ["warm", "soft", "romantic"]}),
    (("noapte", "night", "seara", "evening"), {"tempo": 96, "energy": 0.45, "moods": ["calm", "dark"]}),
    (("lumin", "bright", "soare", "sunny", "sun", "insorit"), {"moods": ["bright"]}),
    (("natur", "munte", "mountain", "padure", "forest"), {"tempo": 90, "energy": 0.45, "moods": ["calm", "warm"]}),
    (("tech", "tehnolog", "gadget"), {"tempo": 118, "energy": 0.7, "moods": ["bright", "energetic"]}),
]
LEXICON: dict[str, dict] = {stem: hint for stems, hint in _LEXICON_GROUPS for stem in stems}

# How well a song mood answers a wanted mood (wanted -> {song mood: weight}).
AFFINITY: dict[str, dict[str, float]] = {
    "warm": {"warm": 1.0, "easy": 0.6, "romantic": 0.6, "soft": 0.5, "calm": 0.4},
    "calm": {"calm": 1.0, "soft": 0.8, "easy": 0.6, "warm": 0.4, "dreamy": 0.6},
    "soft": {"soft": 1.0, "calm": 0.8, "warm": 0.5, "easy": 0.5},
    "easy": {"easy": 1.0, "warm": 0.6, "calm": 0.5, "soft": 0.5},
    "bright": {"bright": 1.0, "happy": 0.8, "uplifting": 0.8, "energetic": 0.5, "easy": 0.3},
    "happy": {"happy": 1.0, "bright": 0.8, "uplifting": 0.8, "energetic": 0.5},
    "energetic": {"energetic": 1.0, "epic": 0.6, "bright": 0.5, "happy": 0.4, "uplifting": 0.5},
    "romantic": {"romantic": 1.0, "warm": 0.6, "soft": 0.6},
    "dark": {"dark": 1.0, "calm": 0.3, "tense": 0.5},
}

# Feminine forms, to agree with "atmosferă".
MOOD_RO = {
    "warm": "caldă", "easy": "relaxată", "bright": "luminoasă", "energetic": "energică", "calm": "calmă",
    "soft": "blândă", "dark": "întunecată", "happy": "veselă", "romantic": "romantică", "elegant": "elegantă",
    "epic": "amplă", "sad": "melancolică", "dreamy": "visătoare", "uplifting": "înălțătoare", "tense": "tensionată",
    "chill": "relaxată", "playful": "jucăușă", "groovy": "ritmată",
}

_STOPWORDS = {
    "the", "and", "you", "your", "for", "that", "this", "with", "are", "was", "but", "not", "all", "can", "its",
    "care", "pentru", "este", "sunt", "cum", "din", "mai", "cel", "cea", "ale", "lui", "nu", "eu", "tu", "noi",
    "voi", "ei", "ele", "un", "una", "unei", "unui", "dar", "sau", "iar", "fie", "pe", "la", "de", "si", "ca", "se",
}


# ---------------------------------------------------------------------------------------------------------------- data

def _read_json(path: Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_clear_songs() -> list[tuple[dict, dict]]:
    """(catalogue entry, analysis) for every song whose rights are "clear" and that has an analysis.json."""
    root = data_dir()
    try:
        catalogue = _read_json(root / "catalogue.json")
    except (OSError, ValueError) as exc:
        log.warning("no readable catalogue: %s", exc)
        return []
    out = []
    for entry in catalogue.get("songs") or []:
        sid = entry.get("song_id")
        if not sid or entry.get("rights") != "clear":
            continue
        path = root / "songs" / sid / "analysis.json"
        if not path.exists():
            continue
        try:
            analysis = _read_json(path)
        except (OSError, ValueError) as exc:
            log.warning("skipping %s: unreadable analysis (%s)", sid, exc)
            continue
        analysis.setdefault("song_id", sid)
        out.append((entry, analysis))
    return out


# ------------------------------------------------------------------------------------------------------------- wanted

def _plain(word: str) -> str:
    decomposed = unicodedata.normalize("NFKD", word.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _lexicon_hit(token: str) -> str | None:
    if token in LEXICON:
        return token
    for stem in LEXICON:
        if len(stem) >= 4 and token.startswith(stem):
            return stem
    return None


def wanted_from_brief(brief: str | None) -> dict:
    """What the brief asks for: {"tempo", "energy", "moods", "hits": [(word as typed, stem)]}."""
    hits: list[tuple[str, str]] = []
    for word in re.findall(r"[^\W\d_]+", (brief or "").lower()):
        stem = _lexicon_hit(_plain(word))
        if stem and stem not in {s for _, s in hits}:
            hits.append((word, stem))
    tempos = [LEXICON[s]["tempo"] for _, s in hits if "tempo" in LEXICON[s]]
    energies = [LEXICON[s]["energy"] for _, s in hits if "energy" in LEXICON[s]]
    moods: list[str] = []
    for _, s in hits:
        for m in LEXICON[s].get("moods", []):
            if m not in moods:
                moods.append(m)
    return {
        "tempo": sum(tempos) / len(tempos) if tempos else None,
        "energy": sum(energies) / len(energies) if energies else None,
        "moods": moods,
        "hits": hits,
    }


def _ffprobe_duration(path: Path) -> float | None:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout.strip()
        return float(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def clip_info(clip_abs: Path) -> dict:
    """`sync.clipinfo.describe`, or ffprobe's duration with neutral features when that is missing or fails."""
    try:
        from sync.clipinfo import describe

        info = dict(describe(str(clip_abs)))
        info["measured"] = True
        return info
    except Exception as exc:  # noqa: BLE001 - another seat's module; any failure means "fall back"
        log.info("sync.clipinfo unavailable (%s); using ffprobe", exc)
    dur = _ffprobe_duration(clip_abs) or 0.0
    return {"duration": dur, "shots": [{"start": 0.0, "end": dur}], "motion": 0.5, "brightness": 0.5,
            "warmth": 0.5, "measured": False}


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def clip_pace(info: dict) -> float:
    dur = max(float(info.get("duration") or 0.0), 0.1)
    shots = max(len(info.get("shots") or []), 1)
    cuts_per_10s = (shots - 1) / dur * 10.0
    return _clamp(0.5 * min(1.0, cuts_per_10s / 4.0) + 0.5 * float(info.get("motion", 0.5)))


def wanted_from_clip(info: dict) -> dict:
    if not info.get("measured"):
        return {"tempo": None, "energy": None, "moods": []}
    pace = clip_pace(info)
    motion = float(info.get("motion", 0.5))
    warmth = float(info.get("warmth", 0.5))
    brightness = float(info.get("brightness", 0.5))
    moods: list[str] = []
    if warmth >= 0.58:
        moods.append("warm")
    if brightness >= 0.62:
        moods.append("bright")
    if motion >= 0.6:
        moods.append("energetic")
    if (motion <= 0.2 or warmth <= 0.42 or brightness <= 0.35) and "energetic" not in moods:
        moods.append("calm")
    return {"tempo": 80.0 + 50.0 * pace, "energy": _clamp(0.25 + 0.6 * pace), "moods": moods}


def combine(from_brief: dict, from_clip: dict | None) -> dict:
    want = {"tempo": from_brief["tempo"], "energy": from_brief["energy"], "moods": list(from_brief["moods"]),
            "hits": from_brief["hits"], "clip_tempo": None}
    if from_clip:
        want["clip_tempo"] = from_clip["tempo"]
        for key in ("tempo", "energy"):
            b, c = want[key], from_clip[key]
            want[key] = c if b is None else (b if c is None else 0.6 * b + 0.4 * c)
        for m in from_clip["moods"]:
            if m not in want["moods"]:
                want["moods"].append(m)
    return want


# ------------------------------------------------------------------------------------------------------------ scoring

def song_energy(analysis: dict) -> float:
    feats = analysis.get("features") or {}
    phrase_e = [float(p.get("energy", 0.0)) for p in analysis.get("phrases") or [] if p.get("energy") is not None]
    base = feats.get("energy")
    if base is None:
        return sum(phrase_e) / len(phrase_e) if phrase_e else 0.5
    return 0.6 * float(base) + 0.4 * max(phrase_e) if phrase_e else float(base)


def mood_fit(wanted: list[str], song_moods: list[str]) -> float:
    if not wanted:
        return 0.0
    total = 0.0
    for w in wanted:
        table = AFFINITY.get(w, {w: 1.0})
        total += max((table.get(m, 0.0) for m in song_moods), default=0.0)
    return total / len(wanted)


def score_song(analysis: dict, want: dict) -> float:
    """0..1: how well the song's tempo, energy and moods answer what is wanted (0.5 when nothing is wanted)."""
    parts: list[tuple[float, float]] = []
    bpm = float(analysis.get("tempo_bpm") or 0.0)
    if want.get("tempo") is not None and bpm > 0:
        parts.append((0.4, _clamp(1.0 - abs(bpm - want["tempo"]) / 45.0)))
    if want.get("moods"):
        parts.append((0.4, mood_fit(want["moods"], (analysis.get("features") or {}).get("moods") or [])))
    if want.get("energy") is not None:
        parts.append((0.2, _clamp(1.0 - abs(song_energy(analysis) - want["energy"]) / 0.6)))
    if not parts:
        return 0.5
    return sum(w * s for w, s in parts) / sum(w for w, _ in parts)


# ------------------------------------------------------------------------------------------------------------ reasons

def _num(x: float) -> str:
    s = f"{x:.1f}".replace(".", ",")
    return s[:-2] if s.endswith(",0") else s


def _tempo_band(bpm: float) -> int:
    return 0 if bpm < 92 else (1 if bpm <= 112 else 2)


def tempo_reason(analysis: dict, want: dict, info: dict | None) -> str:
    bpm = float(analysis.get("tempo_bpm") or 0.0)
    song_band = _tempo_band(bpm)
    head = f"Tempo {bpm:.0f}"
    if info and info.get("measured") and want.get("clip_tempo") is not None:
        shots = max(len(info.get("shots") or []), 1)
        dur = _num(float(info.get("duration") or 0.0))
        motion = float(info.get("motion", 0.5))
        moving = "mișcare lentă" if motion < 0.3 else ("mișcare moderată" if motion < 0.6 else "mișcare rapidă")
        desc = (f"un singur cadru de {dur} s" if shots == 1 else f"{shots} cadre în {dur} s") + f", {moving}"
        clip_band = _tempo_band(want["clip_tempo"])
        if song_band == clip_band:
            kind = ("cadre lente", "cadre cu ritm mediu", "cadre rapide")[clip_band]
            return f"{head}, potrivit pentru {kind} ({desc})."
        rel = "mai alert" if song_band > clip_band else "mai lent"
        return f"{head}, {rel} decât clipul ({desc})."
    if want.get("tempo") is not None:
        want_band = _tempo_band(want["tempo"])
        if song_band == want_band:
            return f"{head}, potrivit pentru ritmul {('lent', 'mediu', 'alert')[want_band]} cerut."
        rel = "mai alert" if song_band > want_band else "mai lent"
        return f"{head}, {rel} decât ritmul cerut."
    return f"{head}, ritm {('lent', 'mediu', 'alert')[song_band]}."


def mood_reason(analysis: dict, want: dict) -> str:
    moods = [m for m in (analysis.get("features") or {}).get("moods") or [] if m in MOOD_RO]
    adjs = list(dict.fromkeys(MOOD_RO[m] for m in moods))
    overall = (analysis.get("features") or {}).get("energy")
    energy = float(overall) if overall is not None else song_energy(analysis)
    energy_txt = "energie scăzută" if energy < 0.4 else ("energie medie" if energy < 0.7 else "energie ridicată")
    if not adjs:
        text = energy_txt[0].upper() + energy_txt[1:]
    else:
        joined = adjs[0] if len(adjs) == 1 else ", ".join(adjs[:-1]) + " și " + adjs[-1]
        text = f"Atmosferă {joined}, {energy_txt}"
    song_moods = (analysis.get("features") or {}).get("moods") or []
    for word, stem in want.get("hits") or []:
        if mood_fit(LEXICON[stem].get("moods", []), song_moods) >= 0.8:
            return f"{text}, cum cere brieful („{word}”)."
    return f"{text}."


# ------------------------------------------------------------------------------------------------------------- frames

def sample_frames(clip_abs: Path, duration: float, count: int = FRAME_COUNT, timeout: float = 2.0) -> list[bytes]:
    """Up to `count` small JPEG frames spread over the clip (ffmpeg, local)."""
    rate = count / max(duration, 0.5)
    with tempfile.TemporaryDirectory(prefix="sn_frames_") as tmp:
        try:
            subprocess.run(
                ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(clip_abs), "-vf",
                 f"fps={rate:.6f},scale={FRAME_WIDTH}:-2", "-frames:v", str(count), "-q:v", "6",
                 str(Path(tmp) / "f_%02d.jpg")],
                capture_output=True, timeout=max(0.2, timeout), check=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log.info("no frames sampled: %s", exc)
            return []
        return [p.read_bytes() for p in sorted(Path(tmp).glob("f_*.jpg"))][:count]


_DETECTOR: Any = None


def _face_detector():
    """OpenCV's bundled Haar cascade when the installed OpenCV ships one; OpenCV 5 wheels do not, so otherwise
    scikit-image's bundled LBP frontal-face cascade. Returns detect(gray uint8 array) -> bool."""
    global _DETECTOR
    if _DETECTOR is not None:
        return _DETECTOR
    import cv2

    cascade_dir = getattr(getattr(cv2, "data", None), "haarcascades", "") or ""
    haar = Path(cascade_dir) / "haarcascade_frontalface_default.xml"
    if hasattr(cv2, "CascadeClassifier") and haar.exists():
        clf = cv2.CascadeClassifier(str(haar))

        def detect(gray) -> bool:
            return len(clf.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(24, 24))) > 0
    else:
        from skimage.data import lbp_frontal_face_cascade_filename
        from skimage.feature import Cascade

        lbp = Cascade(lbp_frontal_face_cascade_filename())

        def detect(gray) -> bool:
            h, w = gray.shape[:2]
            found = lbp.detect_multi_scale(img=gray, scale_factor=1.2, step_ratio=1, min_size=(24, 24),
                                           max_size=(max(w, 24), max(h, 24)))
            return len(found) > 0
    _DETECTOR = detect
    return detect


def frames_have_face(frames: list[bytes]) -> bool | None:
    """True if any frame shows a face, False if none does, None if the check could not run."""
    try:
        import cv2
        import numpy as np

        detect = _face_detector()
        for jpeg in frames:
            gray = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
            if gray is None:
                return None
            if detect(gray):
                return True
        return False
    except Exception as exc:  # noqa: BLE001 - fail closed: the caller sends no frames
        log.warning("face check failed: %s", exc)
        return None


# -------------------------------------------------------------------------------------------------------------- model

def lyric_words(analysis: dict, top: int = 8) -> list[str]:
    counts = Counter()
    for w in analysis.get("words") or []:
        token = re.sub(r"[^\w]", "", str(w.get("text", "")).lower())
        if len(token) >= 3 and token.isalpha() and _plain(token) not in _STOPWORDS:
            counts[token] += 1
    return [w for w, _ in counts.most_common(top)]


def song_summary(analysis: dict) -> dict:
    feats = analysis.get("features") or {}
    return {
        "song_id": analysis["song_id"],
        "title": analysis.get("title", ""),
        "artist": analysis.get("artist", ""),
        "tempo_bpm": round(float(analysis.get("tempo_bpm") or 0.0), 1),
        "energy": round(song_energy(analysis), 2),
        "moods": list(feats.get("moods") or []),
        "frequent_lyric_words": lyric_words(analysis),
    }


def model_pass(brief: str | None, customer_kind: str, clip_abs: Path | None, info: dict | None,
               analyses: list[dict]) -> dict:
    """Run the model inside MODEL_BUDGET_S. Returns {"ratings": {...} | None, "note": str | None}."""
    deadline = time.monotonic() + MODEL_BUDGET_S
    frames: list[bytes] = []
    face_note = None
    if clip_abs is not None:
        frames = sample_frames(clip_abs, float((info or {}).get("duration") or 0.0) or 10.0,
                               timeout=min(2.0, MODEL_BUDGET_S / 2))
        if frames:
            face = frames_have_face(frames)
            if face is not False:
                frames = []
                face_note = FACE_NOTE if face else FACE_UNCHECKED_NOTE
    songs = [song_summary(a) for a in analyses]
    box: dict[str, Any] = {}

    def call() -> None:
        try:
            remaining = max(0.5, deadline - time.monotonic())
            client = llm.make_client(remaining)
            box["ratings"] = llm.rate_songs(brief, songs, frames, customer_kind=customer_kind, clip=info,
                                            client=client, timeout=remaining)
        except Exception as exc:  # noqa: BLE001 - every failure falls back to path 1
            box["error"] = exc

    worker = threading.Thread(target=call, name="songbrain-model", daemon=True)
    worker.start()
    worker.join(max(0.0, deadline - time.monotonic()))
    if worker.is_alive():
        log.warning("model call over budget (%.1f s); using features", MODEL_BUDGET_S)
        return {"ratings": None, "note": TIMEOUT_NOTE, "face_note": face_note}
    if "error" in box:
        log.warning("model call failed (%s); using features", box["error"])
        return {"ratings": None, "note": ERROR_NOTE, "face_note": face_note}
    return {"ratings": box.get("ratings") or None, "note": None, "face_note": face_note}


# ---------------------------------------------------------------------------------------------------------------- cut

def _fallback_cut(analysis: dict, target: float) -> dict:
    """A plain phrase-aligned window, used only when cutter.cut is missing or fails."""
    phrases = sorted(analysis.get("phrases") or [], key=lambda p: p["start"])
    downbeats = sorted(analysis.get("downbeats") or [])
    duration = float(analysis.get("duration") or 0.0)
    if phrases:
        first = next((i for i, p in enumerate(phrases) if p.get("section") == "chorus"),
                     max(range(len(phrases)), key=lambda i: phrases[i].get("energy", 0.0)))
        start = float(phrases[first]["start"])
        end = float(phrases[first]["end"])
        for p in phrases[first + 1:]:
            if float(p["end"]) - start > target:
                break
            end = float(p["end"])
        if end - start > target:
            inside = [d for d in downbeats if start < d <= start + target]
            end = inside[-1] if inside else start + target
    else:
        start, end = 0.0, min(target, duration or target)
    beats = [round(b - start, 4) for b in analysis.get("beats") or [] if start <= b < end]
    bars = [round(d - start, 4) for d in downbeats if start <= d < end]
    return {"song_id": analysis["song_id"], "start": round(start, 4), "end": round(end, 4),
            "length": round(end - start, 4), "fade_in": 0.02, "fade_out": 0.35, "beats": beats,
            "downbeats": bars, "reason": "fallback window from songbrain (cutter not available)"}


def cut_for(analysis: dict, target: float) -> dict:
    try:
        from cutter.cut import choose_cut
    except Exception as exc:  # noqa: BLE001
        log.info("cutter.cut unavailable (%s); using a plain phrase window", exc)
        return _fallback_cut(analysis, target)
    try:
        return choose_cut(analysis, target_length=target)
    except Exception as exc:  # noqa: BLE001 - one bad cut must not sink the match
        log.warning("choose_cut failed for %s: %s", analysis.get("song_id"), exc)
        return _fallback_cut(analysis, target)


# -------------------------------------------------------------------------------------------------------------- match

def match(brief: str | None = None, clip_path: str | None = None, customer_kind: str = "agency",
          clip_length: float | None = None) -> dict:
    """The Match result (CONTRACTS.md shape 4): up to three clear songs, best first, each with a CutSpec."""
    brief = (brief or "").strip() or None
    clip_abs = None
    info = None
    if clip_path:
        clip_abs = to_abs(clip_path)
        if not clip_abs.exists():
            raise FileNotFoundError(f"clip not found: {clip_path}")
        info = clip_info(clip_abs)

    want = combine(wanted_from_brief(brief), wanted_from_clip(info) if info else None)
    songs = load_clear_songs()
    if not songs:
        return {"candidates": []}

    scored = []
    for entry, analysis in songs:
        scored.append({"entry": entry, "analysis": analysis, "feature": score_song(analysis, want)})

    model = {"ratings": None, "note": None, "face_note": None, "used": False}
    if llm.available():
        model.update(model_pass(brief, customer_kind, clip_abs, info, [s["analysis"] for s in scored]))
        model["used"] = True

    ratings = model["ratings"] or {}
    for s in scored:
        rated = ratings.get(s["analysis"]["song_id"])
        s["score"] = s["feature"] if rated is None else \
            (1 - MODEL_WEIGHT) * s["feature"] + MODEL_WEIGHT * rated["fit"]
        s["model_reason"] = (rated or {}).get("reason") or None

    scored.sort(key=lambda s: (-s["score"], TIER_RANK.get(s["entry"].get("tier"), 9), s["analysis"]["song_id"]))

    if clip_length:
        target = float(clip_length)
    elif info and info.get("duration"):
        target = float(info["duration"])
    else:
        target = DEFAULT_LENGTH

    candidates = []
    for s in scored[:MAX_CANDIDATES]:
        a = s["analysis"]
        reasons = [tempo_reason(a, want, info)]
        if ratings and s["model_reason"]:
            reasons.append(s["model_reason"])
            reasons.append(model["face_note"] or mood_reason(a, want))
        elif ratings:
            reasons.append(mood_reason(a, want))
            reasons.append(UNRATED_NOTE)
        else:
            reasons.append(mood_reason(a, want))
            reasons.append(model["note"] or (ERROR_NOTE if model["used"] else NO_MODEL))
        candidates.append({"song_id": a["song_id"], "score": round(_clamp(s["score"]), 2),
                           "reasons": reasons, "cut": cut_for(a, target)})
    return {"candidates": candidates}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m songbrain.match", description=__doc__.splitlines()[0])
    parser.add_argument("--brief", help="the brief, Romanian or English")
    parser.add_argument("--clip", help="a clip path, relative to data/ or absolute")
    parser.add_argument("--customer-kind", default="agency",
                        choices=["agency", "festival_sponsor", "creator_brand_deal"])
    parser.add_argument("--clip-length", type=float, default=None)
    args = parser.parse_args(argv)
    if not args.brief and not args.clip:
        parser.error("give --brief or --clip")
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    t0 = time.monotonic()
    result = match(brief=args.brief, clip_path=args.clip, customer_kind=args.customer_kind,
                   clip_length=args.clip_length)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"match took {time.monotonic() - t0:.2f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
