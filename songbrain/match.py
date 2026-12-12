"""Match songs from the label's catalogue to a brief or a clip (CONTRACTS.md, shape 4).

When a model backend is configured (SYNC_NOW_LLM, see songbrain.explain) and SYNC_NOW_PICK is not "features", the
model chooses: `songbrain.explain.pick` is asked once, with all clear songs, the brief, the brand category and the
clip, under a hard cap (SYNC_NOW_PICK_TIMEOUT, default 8 s). The result then carries "explain" (shape 4b plus
"status"), so no second model call is needed. Otherwise, or when the pick fails, the feature ranking answers:
tempo, energy and moods from a Romanian/English keyword lexicon for the brief (and the category) and from
`sync.clipinfo.describe` for a clip, scored against each clear song's analysis, in well under a second. With no cue
at all the ranking falls back to a stated default (energy middle-high, hits first, tempos spread), never to ties.

CLI: python -m songbrain.match --brief "..." | --clip clips/x.mp4 [--customer-kind agency] [--clip-length 10]
     [--category Tehnologie]
"""
from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from typing import Any

if __package__ in (None, ""):  # allow `python songbrain/match.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common.paths import data_dir, to_abs  # noqa: E402

log = logging.getLogger("songbrain.match")

MAX_CANDIDATES = 3
MIN_PICK_FIT = 0.4  # a model pick it rates lower than this is not shown; the feature ranking fills the gap
DEFAULT_LENGTH = 15.0
MAX_CLIP_ENV = "SYNC_NOW_MAX_CLIP_S"
DEFAULT_MAX_CLIP_S = 60.0  # the usual short-video lengths: 15, 30 and 60 seconds
MAX_CLIP_RANGE = (5.0, 120.0)


def max_clip_from_env(raw: str | None = None) -> float:
    """The longest cut in seconds: SYNC_NOW_MAX_CLIP_S when it is a number from 5 to 120, else DEFAULT_MAX_CLIP_S
    (a value outside that is ignored with a log line). `raw` stands in for the environment in tests."""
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


# The longest cut, whatever the clip's length (read once). The API trims a longer clip itself to its first
# MAX_TARGET_LENGTH seconds (the same variable, api/routes_media.py MAX_CLIP_S).
MAX_TARGET_LENGTH = max_clip_from_env()
MAX_NUDGE = 120  # the customer's words about other songs ("mai lent", "ceva în română"), trimmed to this
FRAME_COUNT = 4
FRAME_WIDTH = 320

NO_MODEL = "Potrivire după tempo și energie, fără model."
NO_SIGNAL_REASON = "Cuvintele tale nu spun ce ritm vrei; am ales piese cu energie și tempo diferite."
PICK_TIMEOUT_REASON = "Modelul nu a răspuns la timp, așa că piesa e aleasă după tempo și energie."
PICK_ERROR_REASON = "Modelul nu a fost disponibil, așa că piesa e aleasă după tempo și energie."
FILL_REASON = "Modelul a ales mai puțin de trei piese; aceasta completează lista după tempo și energie."
FACE_NOTE = "Cadrele clipului nu au fost trimise modelului: în ele apare o față."
FACE_UNCHECKED_NOTE = "Cadrele clipului nu au fost trimise modelului: verificarea fețelor nu a putut rula."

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
    (("tech", "tehnolog", "gadget", "laptop", "macbook", "telefon", "telefoa", "phone", "smartphone", "iphone",
      "android", "tablet", "electronic", "computer", "calculator", "internet", "abonament"),
     {"tempo": 118, "energy": 0.7, "moods": ["bright", "energetic"]}),
    # Retail and sales: a push, bright and quick.
    (("black friday", "cyber monday", "reduce", "oferta", "oferte", "promo", "promoti", "discount", "shopping",
      "cumpar", "magazin", "lichidar", "pret", "preturi", "deals"),
     {"tempo": 122, "energy": 0.8, "moods": ["energetic", "bright"]}),
    (("gaming", "gamer", "game", "games", "esport", "consol", "playstation", "xbox", "jocuri video"),
     {"tempo": 132, "energy": 0.88, "moods": ["energetic", "punchy"]}),
    (("luxoas", "parfum", "perfume", "fragrance", "bijuter", "jewel", "diamant", "diamond", "ceas", "ceasuri"),
     {"tempo": 88, "energy": 0.45, "moods": ["calm", "soft", "warm"]}),
    (("moda", "fashion", "haine", "vestimenta", "imbracamint", "cosmetic", "machiaj", "makeup", "beauty",
      "frumuset"),
     {"tempo": 112, "energy": 0.65, "moods": ["bright", "happy"]}),
    (("masin", "auto", "automobil", "autoturism", "car", "cars", "sofat", "drive", "driving"),
     {"tempo": 120, "energy": 0.75, "moods": ["energetic", "bright"]}),
    (("vacant", "holiday", "vacation", "calator", "travel", "turism", "turist", "plaj", "beach", "excursi"),
     {"tempo": 112, "energy": 0.65, "moods": ["bright", "happy", "warm"]}),
    (("pizza", "burger", "fast food", "mancar", "food", "restaurant", "gust", "gustos", "delicios", "snack",
      "shaorma"),
     {"tempo": 108, "energy": 0.65, "moods": ["happy", "bright", "warm"]}),
    (("bere", "beer", "alcool", "alcohol", "wine", "vinur", "cocktail"),
     {"tempo": 112, "energy": 0.7, "moods": ["warm", "happy"]}),
    (("banca", "banci", "bank", "credit", "finant", "asigurar", "insurance", "investi"),
     {"tempo": 96, "energy": 0.5, "moods": ["calm", "bright"]}),
    (("pariu", "pariuri", "betting", "casino", "cazino"), {"tempo": 124, "energy": 0.8, "moods": ["energetic"]}),
    (("valentin", "dragobete"), {"tempo": 84, "energy": 0.4, "moods": ["warm", "soft", "romantic"]}),
    # Profiles of the categories added for whatever is on the table (their labels are read like a brief).
    (("racoritor", "soft drinks", "suc", "sucuri", "cola", "limonad", "carbogazo", "soda"),
     {"tempo": 118, "energy": 0.75, "moods": ["bright", "happy", "energetic"]}),
    (("dulciur", "snacks", "ciocolat", "chocolate", "biscuit", "chips", "bomboan", "candy", "inghetat"),
     {"tempo": 116, "energy": 0.72, "moods": ["bright", "happy"]}),
    (("eveniment", "event", "events"), {"tempo": 124, "energy": 0.85, "moods": ["energetic", "bright"]}),
    (("decor", "mobilier", "casa", "home", "interior", "canapea"), {"tempo": 98, "energy": 0.5, "moods": ["easy", "warm"]}),
    (("sanatat", "farmaci", "pharmacy", "health", "vitamin", "wellness", "medic"),
     {"tempo": 90, "energy": 0.45, "moods": ["calm", "warm"]}),
]
LEXICON: dict[str, dict] = {stem: hint for stems, hint in _LEXICON_GROUPS for stem in stems}
# Stems that name a tempo outright. Only when the brief itself uses one may a reason speak of the tempo "cerut".
TEMPO_STEMS = frozenset({"energ", "dinamic", "dynamic", "alert", "calm", "linist", "relax", "chill", "senin",
                         "lent", "slow", "incet", "rapid", "fast", "repede"})
# Entries matched only as the whole word (they start too many unrelated words: "autor", "modalitate", "carte").
EXACT_ONLY = {"auto", "car", "cars", "moda", "game", "games", "deals", "pret", "ceas", "gust", "food", "bere",
              "promo", "cola", "soda", "casa", "home", "event"}
# Categories that say nothing about the music: they give the feature ranking no cue.
NEUTRAL_CATEGORIES = {"retail", "other"}
# Entries of two words, matched on the plain brief before single words.
PHRASES = [stem for stem in LEXICON if " " in stem]


# Which ad category a brief names (ids as in the catalogue's rules; accents stripped; stems of four letters or more
# also match longer words unless listed in CATEGORY_EXACT; a word takes the longest stem it matches). Used when no
# model reports the category.
CATEGORY_WORDS: dict[str, tuple[str, ...]] = {
    "coffee": ("cafea", "cafele", "cafenea", "cafenel", "espresso", "cappuccino", "latte", "coffee", "barista",
               "cafe"),
    "food": ("mancare", "restaurant", "pizza", "pizzer", "burger", "shaorma", "food", "meniu", "bucatari", "patiser",
             "desert", "gustar", "delicios", "fast food", "sushi", "kebab", "bistro", "meal"),
    "snacks": ("dulciur", "snack", "ciocolat", "chocolate", "biscuit", "napolitan", "chips", "bomboan", "candy",
               "cookie", "baton", "croissant", "inghetat", "ice cream", "praline", "sweets"),
    "fashion": ("moda", "fashion", "haine", "rochi", "pantofi", "incaltamint", "imbracamint", "tricou", "sneakers",
                "geant", "outfit", "clothes", "clothing", "dress", "shoes"),
    "beauty": ("cosmetic", "machiaj", "makeup", "beauty", "frumuset", "parfum", "ruj", "crema", "skincare", "salon",
               "manichiur", "coafur", "perfume", "lipstick"),
    "fitness": ("sport", "fitness", "gym", "sala", "antrenament", "workout", "alergar", "alergat", "running", "yoga",
                "protein"),
    "automotive": ("masin", "auto", "automobil", "autoturism", "car", "cars", "dealer", "anvelop", "sofat",
                   "automotive", "vehicle"),
    "tech": ("tech", "tehnolog", "laptop", "macbook", "computer", "calculator", "gadget", "electronic", "gaming",
             "consol", "tablet", "smartwatch", "software", "aplicati", "app"),
    "telecom": ("telefon", "telefoa", "smartphone", "iphone", "android", "internet", "abonament", "retea", "retel",
                "roaming", "operator", "fibra", "phone", "phones"),
    "travel": ("vacant", "holiday", "vacation", "calator", "travel", "turism", "turist", "hotel", "zbor", "plaj",
               "beach", "excursi", "city break", "flight"),
    "finance": ("banca", "banci", "bank", "credit", "finant", "asigurar", "insurance", "investi", "card", "cont",
                "imprumut", "economii", "leasing", "loan", "savings"),
    "kids": ("copii", "copil", "kids", "child", "jucari", "bebe", "baby", "scutece", "gradinit", "toys"),
    "retail": ("magazin", "supermarket", "hipermarket", "market", "mall", "shop", "shopping", "cumparatur",
               "retail", "black friday", "cos de cumparaturi", "store", "groceries"),
    "home": ("casa", "decor", "mobila", "mobilier", "canapea", "dormitor", "living", "gradina", "covor", "lampa",
             "iluminat", "detergent", "curatenie", "home", "furniture", "interior", "renovare", "bricolaj", "sofa"),
    "health": ("farmaci", "pharmacy", "sanatat", "health", "vitamin", "supliment", "medicament", "pastil", "medic",
               "clinic", "doctor", "dentist", "stomatolog", "spital", "imunitat", "wellness", "medicine",
               "supplement"),
    "events": ("eveniment", "event", "events", "festival", "concert", "petrecere", "party", "nunta", "botez",
               "aniversar", "bilet", "ticket", "spectacol", "show", "conferint", "targ", "wedding", "conference"),
    "energy_drinks": ("energizant", "energy drink", "energy drinks", "red bull", "taurin"),
    "soft_drinks": ("cola", "suc", "sucuri", "limonad", "apa minerala", "apa plata", "racoritor", "soda", "carbogazo",
                    "ice tea", "ceai rece", "juice", "soft drink", "soft drinks", "doza", "lemonade"),
    "other": (),
    "alcohol": ("bere", "beer", "de vin", "vin rosu", "vin alb", "vin rose", "vin spumant", "vinul", "vinuri",
                "vinoteca", "crama", "wine", "whisky", "whiskey", "vodka", "gin", "alcool",
                "alcohol", "cocktail", "spirtoase", "tuica", "palinca"),
    "tobacco": ("tutun", "tigar", "vape", "vaping", "iqos", "nicotin", "tobacco", "cigarette", "narghilea",
                "hookah"),
    "betting": ("pariu", "pariuri", "casino", "cazino", "bet", "betting", "pacanele", "slot", "slotur", "poker",
                "ruleta", "loterie", "jackpot", "cote", "jocuri de noroc", "joc de noroc", "gambling"),
    "politics": ("politic", "partid", "alegeri", "vot", "votul", "votati", "candidat", "election", "primar",
                 "parlament", "electoral", "vote"),
    # The categories added on 12 Dec with the groups (api.commerce.labels.CATEGORY_GROUPS). Conservative words only;
    # a word that also means something else is weak (CATEGORY_WEAK), so alone it asks the customer.
    "pets": ("animale de companie", "pet shop", "petshop", "pet food", "hrana pentru caini", "hrana pentru pisici",
             "hrana pentru animale", "veterinar"),
    # "gaming" and "consol" also stay under tech: "laptopuri de gaming" is tech (two words), "gaming" alone is gaming
    # (CATEGORY_SPECIFICITY)
    "gaming": ("jocuri video", "joc video", "video games", "gaming", "gamer", "consol", "playstation", "xbox",
               "nintendo", "esport"),
    "education": ("curs", "cursuri", "scoal", "universit", "facultat", "educati"),
    "real_estate": ("imobiliar", "apartament", "garsonier", "ansamblu rezidential", "real estate"),
    "supplements": ("supliment", "suplimente", "supliment alimentar", "suplimente alimentare", "vitamin",
                    "multivitamin", "supplement"),
    "weight_loss": ("slabit", "slabire", "slabeste", "slabesti", "dieta", "diete", "weight loss"),
    "adult": ("pentru adulti", "continut pentru adulti", "erotic", "sex shop"),
    "weapons": ("arme", "armele", "arma", "munitie", "weapon", "firearm"),
    "religion": ("biseric", "parohi", "religi", "manastir", "church"),
    "social_causes": ("ong", "ngo", "donati", "campanie sociala", "fundati", "caritabil", "charity", "nonprofit"),
    "crypto": ("cripto", "crypto", "bitcoin", "ethereum", "blockchain", "trading", "nft"),
}
CATEGORY_EXACT = {"cola", "soda", "doza", "shop", "market", "mall", "casa", "home", "living", "mobila", "lampa",
                  "event", "show", "targ", "party", "baton", "medic",
                  "moda", "auto", "car", "cars", "sala", "yoga", "card", "cont", "slot", "food", "meniu", "bebe",
                  "zbor", "primar", "app", "gym", "ruj", "bet", "gin", "vot", "bere", "tech", "cafe", "pariu",
                  "cote", "meal", "dress", "shoes", "phone", "phones", "loan", "toys", "store", "sofa", "vote",
                  "sweets", "flight", "curs", "supliment", "arme", "arma"}
# Words that name a category only now and then ("o cafea delicioasă", "sala de concert", "pun pariu că", "rețea
# socială"). One of them alone is a guess the customer is asked to confirm; any other word of the list is sure.
CATEGORY_WEAK: dict[str, frozenset[str]] = {
    "food": frozenset({"meniu", "desert", "gustar", "delicios", "bucatari", "meal"}),
    "snacks": frozenset({"baton"}),
    "beauty": frozenset({"frumuset", "crema", "salon"}),
    "fitness": frozenset({"sala"}),
    "automotive": frozenset({"dealer"}),
    "tech": frozenset({"consol", "electronic", "aplicati", "tablet"}),
    "telecom": frozenset({"abonament", "retea", "retel", "operator", "fibra", "internet"}),
    "finance": frozenset({"card", "cont", "investi"}),
    "retail": frozenset({"magazin", "shop", "market", "store"}),
    "home": frozenset({"casa", "living", "home", "interior", "decor", "gradina", "iluminat"}),
    "health": frozenset({"sanatat", "wellness", "clinic"}),
    "events": frozenset({"show", "party", "bilet", "ticket", "targ", "aniversar"}),
    "soft_drinks": frozenset({"doza"}),
    "betting": frozenset({"pariu", "slot", "bet", "ruleta", "jackpot", "cote"}),
    "politics": frozenset({"politic", "candidat", "alegeri", "vot", "votul", "votati", "primar", "vote"}),
    "gaming": frozenset({"consol"}),
    "education": frozenset({"curs"}),  # "în curs de livrare"
    "weight_loss": frozenset({"dieta", "diete"}),  # "o dietă echilibrată" in a food brief
    "adult": frozenset({"pentru adulti"}),  # "cursuri pentru adulți"
    "weapons": frozenset({"arma"}),  # "arma secretă a bucătăriei"
    "social_causes": frozenset({"fundati"}),  # "fundația casei"
    "crypto": frozenset({"trading"}),  # also stocks and forex
}
# When the words name two categories: the more specific one first (a restricted one always wins, see
# detect_by_words); broad ones (food, sport, events, shops) last.
CATEGORY_SPECIFICITY = ("betting", "tobacco", "alcohol", "politics", "adult", "weapons", "crypto", "religion",
                        "social_causes", "energy_drinks", "soft_drinks", "coffee", "snacks", "supplements",
                        "weight_loss", "health", "beauty", "fashion", "automotive", "gaming", "telecom", "tech",
                        "finance", "real_estate", "education", "pets", "travel", "kids", "home", "food", "fitness",
                        "events", "retail", "other")

# How well a song mood answers a wanted mood (wanted -> {song mood: weight}).
AFFINITY: dict[str, dict[str, float]] = {
    "warm": {"warm": 1.0, "easy": 0.6, "romantic": 0.6, "soft": 0.5, "calm": 0.4},
    "calm": {"calm": 1.0, "soft": 0.8, "easy": 0.6, "warm": 0.4, "dreamy": 0.6},
    "soft": {"soft": 1.0, "calm": 0.8, "warm": 0.5, "easy": 0.5},
    "easy": {"easy": 1.0, "warm": 0.6, "calm": 0.5, "soft": 0.5},
    "bright": {"bright": 1.0, "happy": 0.8, "uplifting": 0.8, "energetic": 0.5, "easy": 0.3},
    "happy": {"happy": 1.0, "bright": 0.8, "uplifting": 0.8, "energetic": 0.5},
    "energetic": {"energetic": 1.0, "punchy": 0.8, "epic": 0.6, "bright": 0.5, "happy": 0.4, "uplifting": 0.5},
    "punchy": {"punchy": 1.0, "energetic": 0.8, "epic": 0.5},
    "romantic": {"romantic": 1.0, "warm": 0.6, "soft": 0.6},
    "dark": {"dark": 1.0, "moody": 0.7, "calm": 0.3, "tense": 0.5},
}

# Feminine forms, to agree with "atmosferă".
MOOD_RO = {
    "warm": "caldă", "easy": "relaxată", "bright": "luminoasă", "energetic": "energică", "calm": "calmă",
    "soft": "blândă", "dark": "întunecată", "happy": "veselă", "romantic": "romantică", "elegant": "elegantă",
    "epic": "amplă", "sad": "melancolică", "dreamy": "visătoare", "uplifting": "înălțătoare", "tense": "tensionată",
    "chill": "relaxată", "playful": "jucăușă", "groovy": "ritmată",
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
        analysis["_notes"] = load_notes(sid)
        out.append((entry, analysis))
    return out


# The label's notes on a song (songs/<id>/meta.json, "notes"), written from the official video's own text.
NOTE_FLAGS = ("explicit_language", "sexual", "alcohol", "drugs", "violence")
FLAG_EXCLUDED_CATEGORIES = {"kids"}  # a flagged song is never offered for these
FLAG_PENALTY_CATEGORIES = {"finance", "telecom", "food", "coffee"}  # ... and ranks lower for these
FLAG_PENALTY = 0.15


def _short(value: Any, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    return text[:limit] if text else None


def load_notes(song_id: str) -> dict:
    """{"language", "genre", "lyric_mood", "theme", "flags"} with the empty ones left out; {} when meta.json or its
    "notes" is missing or malformed. Only the notes are read; nothing else in meta.json is used."""
    try:
        meta = _read_json(data_dir() / "songs" / song_id / "meta.json")
    except (OSError, ValueError):
        return {}
    raw = meta.get("notes") if isinstance(meta, dict) else None
    if not isinstance(raw, dict):
        return {}
    moods = raw.get("lyric_mood")
    flags = raw.get("flags")
    notes = {
        "language": _short(raw.get("language"), 12),
        "genre": _short(raw.get("genre"), 30),
        "lyric_mood": [m for m in (_short(x, 30) for x in moods) if m][:5] if isinstance(moods, list) else [],
        "theme": _short(raw.get("theme"), 160),
        "flags": [f for f in dict.fromkeys(flags) if f in NOTE_FLAGS] if isinstance(flags, list) else [],
    }
    return {k: v for k, v in notes.items() if v}


def song_flags(analysis: dict) -> list[str]:
    return list((analysis.get("_notes") or {}).get("flags") or [])


# ------------------------------------------------------------------------------------------------------------- wanted

def _plain(word: str) -> str:
    decomposed = unicodedata.normalize("NFKD", word.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _lexicon_hit(token: str) -> str | None:
    if token in LEXICON:
        return token
    for stem in LEXICON:
        if len(stem) >= 4 and stem not in EXACT_ONLY and " " not in stem and token.startswith(stem):
            return stem
    return None


def wanted_from_brief(brief: str | None) -> dict:
    """What the brief asks for: {"tempo", "energy", "moods", "hits": [(word as typed, stem)]}."""
    hits: list[tuple[str, str]] = []
    text = (brief or "").lower()
    words = re.findall(r"[^\W\d_]+", text)
    plain_words = [_plain(w) for w in words]
    joined = " " + " ".join(plain_words) + " "
    in_phrase: set[int] = set()
    for phrase in PHRASES:
        if f" {phrase} " in joined:
            n = len(phrase.split())
            for i in range(len(plain_words) - n + 1):
                if " ".join(plain_words[i:i + n]) == phrase:
                    hits.append((" ".join(words[i:i + n]), phrase))
                    in_phrase.update(range(i, i + n))
                    break
    for i, word in enumerate(words):
        if i in in_phrase:
            continue
        stem = _lexicon_hit(plain_words[i])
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
        # The words (as typed) that name a tempo outright ("lent", "energic"); "cafea" or "toamnă" only hint at one.
        "tempo_words": [w for w, s in hits if s in TEMPO_STEMS],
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


def file_key(path: Path) -> tuple | None:
    """(resolved path, size, mtime) of a file: the same bytes under the same name; None when it cannot be read."""
    try:
        st = path.stat()
        return (str(path.resolve()), st.st_size, st.st_mtime_ns)
    except OSError:
        return None


# What was measured on a clip, and what the look at its frames said, kept per clip file. A request for other songs
# for the same clip ("other songs", exclude/nudge) reuses them: the clip is not measured or looked at again.
CACHE_MAX = 128
_CLIP_CACHE: dict[tuple, dict] = {}
_LOOK_CACHE: dict[tuple, dict] = {}


def _remember(cache: dict, key: tuple | None, value: dict) -> None:
    if key is None:
        return
    if len(cache) >= CACHE_MAX:
        cache.clear()
    cache[key] = dict(value)


def clip_info(clip_abs: Path, reuse: bool = False) -> dict:
    """`sync.clipinfo.describe`, or ffprobe's duration with neutral features when that is missing or fails. Every
    measured result is kept per clip file; with `reuse` a kept one is returned without measuring again."""
    key = file_key(clip_abs)
    if reuse and key in _CLIP_CACHE:
        return dict(_CLIP_CACHE[key])
    try:
        from sync.clipinfo import describe

        info = dict(describe(str(clip_abs)))
        info["measured"] = True
        _remember(_CLIP_CACHE, key, info)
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
    source = from_brief.get("source", "brief")
    want = {"tempo": from_brief["tempo"], "energy": from_brief["energy"], "moods": list(from_brief["moods"]),
            "hits": from_brief["hits"], "hit_source": source, "clip_tempo": None,
            # A tempo the customer's own words named: only then may a reason call a tempo "cerut".
            "tempo_named": list(from_brief.get("tempo_words") or []) if source == "brief" else []}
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


def time_text(seconds: float) -> str:
    """A time in a song as a person reads it: 104.2 -> "1:44"."""
    total = max(0, int(round(float(seconds))))
    return f"{total // 60}:{total % 60:02d}"


def span_text(start: float, end: float) -> str:
    """A stretch of a song: (104.2, 113.8) -> "1:44–1:54" (en dash)."""
    return f"{time_text(start)}–{time_text(end)}"


def length_text(seconds: float) -> str:
    """A length as a person reads it: 9.6 -> "9,6 s", 10.0 -> "10 s"."""
    return f"{_num(float(seconds))} s"


TEMPO_NAMES = ("lent", "mediu", "alert")


def tempo_reason(analysis: dict, want: dict, info: dict | None) -> str:
    """A measured fact about the song's tempo, never a drawback: it says how the tempo meets the clip or the words
    when it does, and otherwise only states the tempo (it may follow the reason the song was picked for). It calls
    a tempo "cerut" only when the customer's own words named one (want["tempo_named"])."""
    bpm = float(analysis.get("tempo_bpm") or 0.0)
    song_band = _tempo_band(bpm)
    head = f"Tempo {bpm:.0f}"
    plain = f"{head}, ritm {TEMPO_NAMES[song_band]}"
    if info and info.get("measured") and want.get("clip_tempo") is not None:
        shots = max(len(info.get("shots") or []), 1)
        dur = length_text(float(info.get("duration") or 0.0))
        motion = float(info.get("motion", 0.5))
        moving = "mișcare lentă" if motion < 0.3 else ("mișcare moderată" if motion < 0.6 else "mișcare rapidă")
        shots_txt = f"un singur cadru de {dur}" if shots == 1 else f"{shots} cadre în {dur}"
        clip_band = _tempo_band(want["clip_tempo"])
        if song_band == clip_band:
            kind = ("cadre lente", "cadre cu ritm mediu", "cadre rapide")[clip_band]
            return f"{head}, potrivit pentru {kind} ({shots_txt}, {moving})."
        return f"{plain}, peste {shots_txt} cu {moving}."
    if want.get("tempo") is not None and _tempo_band(want["tempo"]) == song_band:
        named = want.get("tempo_named") or []
        if named:
            return f"{head}, ritmul {TEMPO_NAMES[song_band]} cerut („{named[0]}”)."
        cue = next((w for w, s in want.get("hits") or [] if "tempo" in LEXICON.get(s, {})), None)
        if cue:
            return f"{plain}, potrivit pentru „{cue}”."
    return f"{plain}."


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
            if want.get("hit_source") == "category":
                return f"{text}, cum cere categoria („{word}”)."
            return f"{text}, cum cer cuvintele tale („{word}”)."
    return f"{text}."


# ------------------------------------------------------------------------------------------------------------- frames

def sample_frames(clip_abs: Path, duration: float, count: int = FRAME_COUNT, timeout: float = 2.0) -> list[bytes]:
    """Up to `count` small JPEG frames spread over the clip, at i * duration / count (ffmpeg, local).

    Each frame is reached by input seeking (-ss before -i), so only the frames wanted are decoded: on a 10 s
    1080p HEVC phone clip this takes a fraction of a second, where a fps filter over the whole clip took 1.6 s."""
    times = [i * max(duration, 0.5) / count for i in range(count)]
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-y"]
    for t in times:
        cmd += ["-ss", f"{t:.3f}", "-i", str(clip_abs)]
    with tempfile.TemporaryDirectory(prefix="sn_frames_") as tmp:
        for i in range(len(times)):
            cmd += ["-map", f"{i}:v:0", "-frames:v", "1", "-vf", f"scale={FRAME_WIDTH}:-2", "-q:v", "6",
                    str(Path(tmp) / f"f_{i:02d}.jpg")]
        try:
            subprocess.run(cmd, capture_output=True, timeout=max(0.2, timeout), check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            log.info("no frames sampled: %s", exc)
            return []
        return [p.read_bytes() for p in sorted(Path(tmp).glob("f_*.jpg")) if p.stat().st_size > 0][:count]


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

# The default when neither the brief nor the clip gives a cue: energy a little above the middle, hits first, and the
# three spread over different tempos.
DEFAULT_ENERGY = 0.72
DEFAULT_TIER = {"hit": 1.0, "new_release": 0.75, "catalogue": 0.5}
SPREAD_BPM = 15.0
# Songs shown to the last customers sink a little in the feature ranking, so the fallback rotates too. Only the
# order changes; the score shown stays the song's own.
RECENT_PENALTY = 0.1


def has_signal(want: dict) -> bool:
    return want.get("tempo") is not None or want.get("energy") is not None or bool(want.get("moods"))


def _overall_energy(analysis: dict) -> float:
    overall = (analysis.get("features") or {}).get("energy")
    return float(overall) if overall is not None else song_energy(analysis)


def default_score(entry: dict, analysis: dict) -> float:
    """0..1 with no cue: energy near DEFAULT_ENERGY (60 %) and the catalogue tier (40 %)."""
    energy_fit = _clamp(1.0 - abs(_overall_energy(analysis) - DEFAULT_ENERGY) / 0.4)
    return 0.6 * energy_fit + 0.4 * DEFAULT_TIER.get(entry.get("tier"), 0.4)


def _bpm(s: dict) -> float:
    return float(s["analysis"].get("tempo_bpm") or 0.0)


def _order_key(s: dict) -> tuple:
    return (-s.get("order", s["score"]), TIER_RANK.get(s["entry"].get("tier"), 9), s["analysis"]["song_id"])


def spread_by_tempo(scored: list[dict], k: int = MAX_CANDIDATES) -> list[dict]:
    """Greedy: the best song first, then the best whose tempo is at least SPREAD_BPM from every song taken."""
    rest = sorted(scored, key=_order_key)
    chosen: list[dict] = []
    while rest and len(chosen) < k:
        far = [s for s in rest if all(abs(_bpm(s) - _bpm(c)) >= SPREAD_BPM for c in chosen)]
        best = (far or rest)[0]
        chosen.append(best)
        rest.remove(best)
    return chosen + rest


def rank(songs: list[tuple[dict, dict]], want: dict, recent: list[str] | None = None,
         category: str | None = None) -> tuple[list[dict], bool]:
    """The feature ranking, best first, and whether it rests on a cue (False: the stated default). Songs in
    `recent` (shown to the last customers) are ordered as if they scored RECENT_PENALTY less. Songs the notes flag
    (explicit language, sex, alcohol, drugs, violence) are left out for `category` kids and score FLAG_PENALTY less
    for finance, telecom, food and coffee."""
    shown = set(recent or [])
    signal = has_signal(want)
    scored = []
    for e, a in songs:
        flagged = bool(song_flags(a))
        if flagged and category in FLAG_EXCLUDED_CATEGORIES:
            continue
        # No cue: report a modest score (0.3..0.7); the default says little about fit.
        score = score_song(a, want) if signal else 0.3 + 0.4 * default_score(e, a)
        if flagged and category in FLAG_PENALTY_CATEGORIES:
            score = max(0.0, score - FLAG_PENALTY)
        order = score - (RECENT_PENALTY if a["song_id"] in shown else 0.0)
        scored.append({"entry": e, "analysis": a, "score": score, "order": order})
    if signal:
        return sorted(scored, key=_order_key), True
    return spread_by_tempo(scored), False


def with_reason_fields(candidate: dict, main: int = 0) -> dict:
    """Add "reason_main" (reasons[main]) and "reasons_more" (the other reasons, in order) to a candidate; "reasons"
    stays as it is for older readers. For a model or pin pick the main reason is the picker's own and the measured
    ones are secondary."""
    reasons = [r for r in candidate.get("reasons") or [] if isinstance(r, str) and r]
    main = main if 0 <= main < len(reasons) else 0
    candidate["reason_main"] = reasons[main] if reasons else None
    candidate["reasons_more"] = [r for i, r in enumerate(reasons) if i != main]
    return candidate


def _feature_candidate(s: dict, want: dict, info: dict | None, target: float, signal: bool, source_line: str) -> dict:
    a = s["analysis"]
    mood = mood_reason(a, want)
    reasons = [tempo_reason(a, want, info), mood]
    if not signal:
        reasons.append(NO_SIGNAL_REASON)
    reasons.append(source_line)
    cand = {"song_id": a["song_id"], "score": round(_clamp(s["score"]), 2), "reasons": reasons,
            "cut": cut_for(a, target)}
    # The main reason: the mood when it answers the customer's words or category, else the tempo.
    return with_reason_fields(cand, main=1 if "„" in mood else 0)


def _brief_words(text: str | None) -> tuple[list[str], list[str]]:
    words = re.findall(r"[^\W\d_]+", (text or "").lower())
    return words, [_plain(w) for w in words]


def _stem_for(token: str, stems: tuple[str, ...]) -> str | None:
    """The stem of `stems` that `token` (accents stripped) matches: an equal one, else the longest it starts with
    (stems of four letters or more that are not in CATEGORY_EXACT). None when it matches none."""
    best = None
    for stem in stems:
        if " " in stem:
            continue
        if token == stem:
            return stem
        if len(stem) >= 4 and stem not in CATEGORY_EXACT and token.startswith(stem):
            if best is None or len(stem) > len(best):
                best = stem
    return best


def _category_matches(text: str | None) -> dict[str, list[tuple[str, str]]]:
    """Category id -> [(word as typed, the stem it matched)] for the words of `text` that name it, in CATEGORY_WORDS
    order. A phrase of the list (two words or more) counts as one hit, typed as the stem."""
    words, plain = _brief_words(text)
    joined = " " + " ".join(plain) + " "
    found: dict[str, list[tuple[str, str]]] = {}
    for cid, stems in CATEGORY_WORDS.items():
        for i, token in enumerate(plain):
            stem = _stem_for(token, stems)
            if stem:
                found.setdefault(cid, []).append((words[i], stem))
        for stem in stems:
            if " " in stem and f" {stem} " in joined:
                found.setdefault(cid, []).append((stem, stem))
    return found


def _category_hits(text: str | None) -> dict[str, list[str]]:
    """Category id -> the words of `text` that name it (as typed), in CATEGORY_WORDS order."""
    return {cid: [w for w, _ in hits] for cid, hits in _category_matches(text).items()}


def _is_sure(cid: str, hits: list[tuple[str, str]]) -> bool:
    """True when a hit is a word that names the category outright (not in CATEGORY_WEAK)."""
    weak = CATEGORY_WEAK.get(cid, frozenset())
    return any(stem not in weak for _, stem in hits)


def _specificity(cid: str) -> int:
    return CATEGORY_SPECIFICITY.index(cid) if cid in CATEGORY_SPECIFICITY else len(CATEGORY_SPECIFICITY)


# The confidence of a category read from words only. One sure word is enough to go on (no question); weak words
# alone are a guess, and so is a tie between two categories that no rule settles.
WORDS_SURE = 0.7
WORDS_GUESS = 0.5
WORDS_TIE = 0.55


def detect_by_words(brief: str | None) -> dict | None:
    """{"id", "words": [as typed], "sure": bool, "confidence"} for the category the brief's words name; None when
    they name none.

    When the words name several categories, the order is: a restricted one (RESTRICTED_CATEGORIES: the sensitive
    group, betting, alcohol, tobacco, politics, adult, weapons, religion, social causes, crypto) named by a sure
    word, whatever the counts ("Pariuri sportive", "sala de pariuri", "aplicație de pariuri" are betting, never
    sport or tech; "pariuri și jocuri video" is betting, never gaming); then any category named by a sure word;
    then a restricted one named only by weak words (CATEGORY_WEAK: "pun pariu că", "alegeri sănătoase"); then the rest.
    Within a rank: more words first, then the more specific category (CATEGORY_SPECIFICITY: coffee before food, a
    soft drink before sport).

    Confidence: a sure word gives WORDS_SURE (0.7), each further word 0.1 more, at most 0.9; weak words alone give
    WORDS_GUESS (0.5) plus 0.15 per further word. It is a guess (at most WORDS_TIE, so the customer is asked) when
    two restricted categories tie ("bere și pariuri": each has its own rules), or when a restricted category was
    named (by a weak word) but did not win: a betting or alcohol brand never passes without the question."""
    found = _category_matches(brief)
    if not found:
        return None

    def rank_key(cid: str) -> tuple:
        restricted, sure = cid in RESTRICTED_CATEGORIES, _is_sure(cid, found[cid])
        tier = 0 if restricted and sure else 1 if sure else 2 if restricted else 3
        return (tier, -len(found[cid]), _specificity(cid))

    order = sorted(found, key=rank_key)
    best = order[0]
    words = list(dict.fromkeys(w for w, _ in found[best]))
    sure = _is_sure(best, found[best])
    n = len(words)
    confidence = min(0.9, WORDS_SURE + 0.1 * (n - 1)) if sure else min(0.9, WORDS_GUESS + 0.15 * (n - 1))
    tie = len(order) > 1 and rank_key(best)[0] == 0 and rank_key(order[1])[:2] == rank_key(best)[:2]
    passed_over = best not in RESTRICTED_CATEGORIES and any(c in RESTRICTED_CATEGORIES for c in order[1:])
    if tie or passed_over:
        confidence = min(confidence, WORDS_TIE)
    return {"id": best, "words": words, "sure": sure, "confidence": round(confidence, 2)}


def rank_by_words(*texts: str | None) -> list[str]:
    """Every category id the texts' words name, most words first (first listed in CATEGORY_WORDS on a tie)."""
    counts: dict[str, int] = {}
    for text in texts:
        for cid, hits in _category_hits(text).items():
            counts[cid] = counts.get(cid, 0) + len(hits)
    order = list(CATEGORY_WORDS)
    return sorted(counts, key=lambda cid: (-counts[cid], order.index(cid)))


NO_CATEGORY = {"id": None, "label": None, "source": None, "confidence": None, "why": None}


def _labels(categories: list[dict] | None) -> dict[str, str]:
    return {str(c["id"]): str(c.get("label") or c["id"]) for c in categories or [] if isinstance(c, dict) and c.get("id")}


def resolve_category(category: str | None, categories: list[dict] | None) -> tuple[str | None, str | None]:
    """(id, text for the model and the ranking) of the customer's chosen category: an id or a label of
    `categories`, or one of the ids songbrain knows; other text is kept as text with no id."""
    if not category:
        return None, None
    labels = _labels(categories)
    if category in labels:
        return category, f"{labels[category]} ({category})"
    for cid, label in labels.items():
        if _plain(label) == _plain(category):
            return cid, f"{label} ({cid})"
    if category in CATEGORY_WORDS:
        return category, category
    return None, category[:80]


def _words_detection(brief: str | None, labels: dict[str, str]) -> dict:
    hit = detect_by_words(brief)
    if not hit:
        return dict(NO_CATEGORY)
    shown = ", ".join(f"„{w}”" for w in hit["words"][:3])
    return {"id": hit["id"], "label": labels.get(hit["id"]), "source": "words",
            "confidence": hit["confidence"], "why": f"în cuvintele tale: {shown}"}


def _model_detection(found: dict, labels: dict[str, str]) -> dict:
    cid = found.get("id")
    return {"id": cid, "label": labels.get(cid) if cid else None, "source": "model",
            "confidence": found.get("confidence"), "why": found.get("why")}


# The model may read another product in the frames than the category sent: it wins at this confidence or more.
# Under it, a detected category is a guess the customer is asked to confirm (category_confirm).
CONFLICT_CONFIDENCE = 0.6

# The category used when nothing was sent and nothing could be told: the customer is asked (category_confirm).
OTHER_CATEGORY = "other"
MAX_SUGGESTIONS = 3
# The sensitive group of categories (api.commerce.labels.CATEGORY_GROUPS, "Categorii sensibile"): they win a tie of
# words, a doubt about them is handed to the customer, and the look at the ad names them. songbrain never imports
# api, so the set is kept here; api/tests/test_category_groups.py fails when it differs from the sensitive group.
RESTRICTED_CATEGORIES = frozenset({"alcohol", "tobacco", "betting", "politics", "adult", "weapons", "religion",
                                   "social_causes", "crypto"})


def restricted_categories(entries: list[dict] | None = None) -> set[str]:
    """RESTRICTED_CATEGORIES plus every category the catalogue's starting rules put under approval or refusal
    (`entries` are catalogue entries; None reads catalogue.json). Later changes made in the console live in the
    commerce half and are not read here."""
    out = set(RESTRICTED_CATEGORIES)
    if entries is None:
        try:
            catalogue = _read_json(data_dir() / "catalogue.json")
            entries = catalogue.get("songs") if isinstance(catalogue, dict) else None
        except (OSError, ValueError):
            entries = None
    for entry in entries or []:
        rules = entry.get("rules") if isinstance(entry, dict) else None
        if not isinstance(rules, dict):
            continue
        for key in ("approval_categories", "refused_categories"):
            values = rules.get(key)
            if isinstance(values, list):
                out.update(str(v) for v in values if v)
    return out


def suggest_categories(detected: dict | None, texts: list[str | None] | tuple = (),
                       categories: list[dict] | None = None, restricted: set[str] | None = None) -> list[dict]:
    """Up to MAX_SUGGESTIONS [{"id", "label"}] to ask the customer with: restricted categories first (`restricted`,
    default restricted_categories(): the sensitive group and whatever the catalogue holds back),
    so a betting or alcohol brand cannot slip through under a lenient category; then the detected category; then
    the other categories the texts' words name (rank_by_words). Within each group the detected one comes first,
    then the order of rank_by_words. With a category list, ids outside it are left out."""
    labels = _labels(categories)
    held = restricted_categories() if restricted is None else restricted
    first = (detected or {}).get("id") if isinstance(detected, dict) else None
    pool = list(dict.fromkeys(([str(first)] if first else []) + rank_by_words(*texts)))
    ids = [c for c in pool if c in held] + [c for c in pool if c not in held]
    out = []
    for cid in ids:
        if labels and cid not in labels:
            continue
        out.append({"id": cid, "label": labels.get(cid) or cid})
        if len(out) >= MAX_SUGGESTIONS:
            break
    return out


BASES = ("words", "clip", "none")


def confirm_basis(detected: dict | None, from_clip: bool = False) -> str:
    """What the detected category rests on: "clip" (the look at the clip's frames), "words" (the customer's words,
    read by the word list or by the model) or "none" (nothing was detected)."""
    det = detected if isinstance(detected, dict) else {}
    if not det.get("id"):
        return "none"
    return "clip" if from_clip and det.get("source") == "model" else "words"


def category_confirm(detected: dict | None, sent: str | None = None, confirmed: bool = False,
                     used: str | None = None, texts: list[str | None] | tuple = (),
                     categories: list[dict] | None = None, restricted: set[str] | None = None,
                     from_clip: bool = False) -> dict:
    """{"needed", "reason", "suggestions", "basis"}: whether the phone should ask the customer for the category.

    Not needed when the customer gave the category (`sent`) and it is the one used, or `confirmed` it. Otherwise
    needed when the detection names no category ("no_signal") or names one with a confidence under
    CONFLICT_CONFIDENCE ("low_confidence"); then `suggestions` (suggest_categories over `texts`: the brief and what
    the look or the model said) lists up to three to choose from. "basis" (confirm_basis; `from_clip` when the
    detection came from the look at the frames) lets the phone say "not sure from your words" ("words") apart from
    "not sure from the clip" ("clip"); "none" when nothing was detected. Never raises on odd input."""
    det = detected if isinstance(detected, dict) else {}
    basis = confirm_basis(det, from_clip)
    not_needed = {"needed": False, "reason": None, "suggestions": [], "basis": basis}
    if sent and (confirmed or used == sent):
        return not_needed
    confidence = det.get("confidence")
    if not det.get("id"):
        reason = "no_signal"
    elif not isinstance(confidence, (int, float)) or confidence < CONFLICT_CONFIDENCE:
        reason = "low_confidence"
    else:
        return not_needed
    return {"needed": True, "reason": reason,
            "suggestions": suggest_categories(det, list(texts or ()), categories, restricted), "basis": basis}


def category_cue_text(cat_id: str | None, cat_text: str | None, labels: dict[str, str]) -> str | None:
    """The text the feature ranking reads for a category (its label and id words), None for a neutral one."""
    if cat_id in NEUTRAL_CATEGORIES:
        return None
    if cat_text:
        return cat_text
    if cat_id:
        return f"{labels.get(cat_id) or ''} {cat_id.replace('_', ' ')}".strip()
    return None


def wanted_for(brief: str | None, info: dict | None, cue_text: str | None, nudge: str | None = None) -> dict:
    """What is wanted: the brief's cues, else the category's (cue_text), combined with the clip's. The customer's
    `nudge` (their words about other songs: "mai lent", "ceva vesel") is read by the same word rules and wins
    where it says something: its tempo, energy and moods come first."""
    from_brief = wanted_from_brief(brief)
    if not from_brief["hits"] and cue_text:
        from_category = wanted_from_brief(cue_text)
        if from_category["hits"]:
            from_brief = {**from_category, "source": "category"}
    want = combine(from_brief, wanted_from_clip(info) if info else None)
    asked = wanted_from_brief(nudge) if nudge else None
    if asked and asked["hits"]:
        for key in ("tempo", "energy"):
            if asked[key] is not None:
                want[key] = asked[key]
        want["moods"] = list(dict.fromkeys(asked["moods"] + want["moods"]))
        want["hits"] = asked["hits"] + [h for h in want["hits"] if h not in asked["hits"]]
        want["tempo_named"] = asked["tempo_words"] + want["tempo_named"]
        want["hit_source"] = "brief"
    return want


# ------------------------------------------------------------------------------------- a song the customer chose

MAX_CHOSEN = 3
# The sections as the phone's cards name them (web/src/customer/results/read.ts), with the article.
SECTION_ARTICLED = {"intro": "introul", "verse": "strofa", "chorus": "refrenul", "bridge": "puntea",
                    "outro": "finalul"}
CHOSEN_REASON = "Aleasă de tine. Am tăiat {where} ({span}), cea mai potrivită parte pentru un clip de {length} s."
NOT_OFFERED_RIGHTS = "Drepturile piesei sunt de verificat"
NOT_OFFERED_GONE = "Piesa nu e în catalog"
NOT_OFFERED_UNREADY = "Piesa nu e încă pregătită pentru montaj"
NOT_OFFERED_KIDS = "Piesa nu e potrivită pentru reclame pentru copii"


def clean_song_ids(raw: list | tuple | None) -> list[str]:
    """The songs the customer chose: strings (or numbers), trimmed, each once, in their order, at most MAX_CHOSEN."""
    out: list[str] = []
    for item in raw or []:
        sid = str(item).strip() if isinstance(item, (str, int)) and not isinstance(item, bool) else ""
        if sid and sid not in out:
            out.append(sid)
    return out[:MAX_CHOSEN]


def catalogue_entries() -> dict[str, dict]:
    """Every catalogue entry by song id, whatever its rights; {} when catalogue.json cannot be read."""
    try:
        catalogue = _read_json(data_dir() / "catalogue.json")
    except (OSError, ValueError):
        return {}
    songs = catalogue.get("songs") if isinstance(catalogue, dict) else None
    return {str(e["song_id"]): e for e in songs or [] if isinstance(e, dict) and e.get("song_id")}


def cut_sections(analysis: dict, start: float, end: float) -> list[str]:
    """The section labels the cut runs through, in order (sections, else phrases), each once in a row, at most
    three; a stretch of under half a second is not counted."""
    spans = [(s.get("label"), s.get("start"), s.get("end")) for s in analysis.get("sections") or []]
    if not spans:
        spans = [(p.get("section"), p.get("start"), p.get("end")) for p in analysis.get("phrases") or []]
    labels: list[str] = []
    for label, s0, s1 in sorted(spans, key=lambda x: float(x[1] or 0.0)):
        try:
            overlap = min(end, float(s1)) - max(start, float(s0))
        except (TypeError, ValueError):
            continue
        name = str(label or "unknown")
        if overlap >= 0.5 and (not labels or labels[-1] != name):
            labels.append(name)
    return labels[:3]


def chosen_reason(analysis: dict, cut: dict, target: float) -> str:
    """What the engine did with a song the customer chose, from measured facts only."""
    start, end = float(cut.get("start") or 0.0), float(cut.get("end") or 0.0)
    words = [SECTION_ARTICLED.get(lab, "un fragment") for lab in cut_sections(analysis, start, end)]
    where = ", apoi ".join(dict.fromkeys(words)) or "un fragment"
    return CHOSEN_REASON.format(where=where, span=span_text(start, end), length=_num(target))


def _catalogue_title(sid: str, entry: dict | None) -> str | None:
    """A catalogue song's title (its entry's, else its analysis.json's); None for an id not in the catalogue (no
    file is read for it)."""
    if entry is None:
        return None
    title = entry.get("title")
    if not title:
        try:
            title = _read_json(data_dir() / "songs" / sid / "analysis.json").get("title")
        except (OSError, ValueError, AttributeError):
            title = None
    return str(title) if title else None


def chosen_candidates(song_ids: list[str], songs: list[tuple[dict, dict]], want: dict, info: dict | None,
                      target: float, category: str | None = None) -> tuple[list[dict], list[dict]]:
    """(candidates, not_offered) for the songs the customer chose, in their order. `songs` are the clear songs
    with an analysis (load_clear_songs). Each one on offer gets its best passage for `target` from the cutter
    (cut_for, chorus first, whole bars, as a picked song does), "score" None, reason_main CHOSEN_REASON and the
    measured tempo line in reasons_more. Any other comes back in not_offered as {"song_id", "title", "reason"}:
    rights to check, taken out of the catalogue or unknown, not analysed yet, or a song the notes flag while the
    category is kids (never offered there, chosen or not). No model is asked."""
    by_id = {a["song_id"]: a for _, a in songs}
    entries = catalogue_entries()
    candidates: list[dict] = []
    not_offered: list[dict] = []
    for sid in song_ids:
        a = by_id.get(sid)
        entry = entries.get(sid)
        if a is not None and not (song_flags(a) and category in FLAG_EXCLUDED_CATEGORIES):
            cut = cut_for(a, target)
            candidates.append(with_reason_fields({"song_id": sid, "score": None,
                                                  "reasons": [chosen_reason(a, cut, target),
                                                              tempo_reason(a, want, info)], "cut": cut}))
            continue
        if a is not None:
            reason, title = NOT_OFFERED_KIDS, a.get("title")
        elif entry is None or entry.get("rights") == "excluded":
            reason, title = NOT_OFFERED_GONE, _catalogue_title(sid, entry)
        elif entry.get("rights") != "clear":
            reason, title = NOT_OFFERED_RIGHTS, _catalogue_title(sid, entry)
        else:  # clear, but no readable analysis yet
            reason, title = NOT_OFFERED_UNREADY, _catalogue_title(sid, entry)
        not_offered.append({"song_id": sid, "title": title or None, "reason": reason})
    return candidates, not_offered


def more_available(shown: list[str] | tuple = (), category: str | None = None,
                   exclude: list[str] | tuple | set = (), songs: list[tuple[dict, dict]] | None = None) -> bool:
    """True when at least one song on offer for `category` is neither shown nor excluded: clear rights, an
    analysis, and not a flagged song while the category is kids. `songs` defaults to load_clear_songs()."""
    gone = set(shown) | set(exclude)
    for _, a in load_clear_songs() if songs is None else songs:
        if a["song_id"] in gone or (song_flags(a) and category in FLAG_EXCLUDED_CATEGORIES):
            continue
        return True
    return False


def target_length(clip_length: float | None, info: dict | None) -> float:
    """The cut's length: the clip's (`clip_length`, else the measured duration), else DEFAULT_LENGTH; never more
    than MAX_TARGET_LENGTH."""
    if clip_length:
        target = float(clip_length)
    elif info and info.get("duration"):
        target = float(info["duration"])
    else:
        target = DEFAULT_LENGTH
    return min(target, MAX_TARGET_LENGTH)


def _pick_backend() -> tuple[Any, str | None]:
    """(songbrain.explain, backend) when the model should choose, else (None, None). Never raises."""
    try:
        from songbrain import explain as explainer

        return explainer, explainer.pick_backend()
    except Exception as exc:  # noqa: BLE001 - no explainer means the feature ranking answers
        log.warning("no model pick: %s", exc)
        return None, None


def _with_id(first: dict | None, second: dict) -> dict:
    """`first` when it names a category; else `second` when that does; else `first` (or `second`) as it is."""
    if first and first.get("id"):
        return first
    if second.get("id"):
        return second
    return first or second


def match(brief: str | None = None, clip_path: str | None = None, customer_kind: str = "agency",
          clip_length: float | None = None, category: str | None = None, model_pick: bool = True,
          recent: list[str] | None = None, categories: list[dict] | None = None,
          category_confirmed: bool = False, exclude: list[str] | None = None, nudge: str | None = None,
          song_ids: list[str] | None = None, look_hook: Any = None) -> dict:
    """The Match result (CONTRACTS.md shape 4): up to three clear songs, best first, each with a CutSpec, plus
    "detected_category", "category_used", "category_conflict", "category_confirm", "more_available" (a song
    on offer for the category used would remain after this answer) and "nudge_suggestions" (up to three short
    Romanian directions for other songs, written by the model in the pick's own answer; [] for every answer the
    model did not pick).

    Songs the customer chose: `song_ids` (one to three catalogue ids, clean_song_ids) are the candidates, in that
    order, with no model and no ranking (chosen_candidates); `exclude` and `nudge` are ignored, the clip's
    measurements are reused when kept, and the answer adds "not_offered" (the chosen songs that cannot be offered,
    each with a Romanian reason). The category rules are the same as for any answer.

    `look_hook(detected, texts)`: called once after a successful look that read a category, with that detection
    (source "model") and the look's own words [its "why", the clip summary]. When it returns something other than
    None the pick is not made: the answer is {"candidates": [], "look_hit": <what it returned>,
    "detected_category": <the detection>, "look": {...}} (the API replays a pin saved for the same product).

    Other songs: `exclude` lists songs the customer already turned down; they are never offered, never picked and
    never returned (the model is told their titles). `nudge` is the customer's few words about what they want
    instead (at most 120 characters): the model reads them as the customer's words; the feature ranking reads them
    with the word rules (wanted_for). With either, a clip's measurements and the look at its frames are reused
    when an earlier request kept them (clip_info, _LOOK_CACHE). When nothing is left, "candidates" is [].

    No `category` is the normal case: the category is detected. "category_used" is never None: with nothing sent
    and nothing told it is OTHER_CATEGORY, and "category_confirm" ({"needed", "reason", "suggestions"}, see
    category_confirm) says when the phone should ask. `category_confirmed` (the customer corrected the category):
    the category sent is used whatever the clip shows; no conflict, no question; the detection is still reported.

    `category` is the customer's chosen category (an id such as "tech", or its label); `categories` the full list
    as [{"id", "label"}]. With `model_pick` and a backend configured the model chooses (see the module doc), also
    reports the ad's category (a separate small "look" call reads it from two frames of the clip; without one
    the pick reads it from the brief), and the result holds "explain": shape 4b plus "look", "look_elapsed_s",
    "pick_elapsed_s" and
    "status" ("done" when the model chose, "failed" when it fell back to features). Without a model there is no
    "explain" key, and the category comes from words in the brief (CATEGORY_WORDS).
    "detected_category" is {"id", "label", "source": "model" | "words" | None, "confidence", "why"}; "category_used"
    is the requested category's id, else the detected one, else None; except when frames were sent and the
    model reads another category with confidence CONFLICT_CONFIDENCE or more: then the songs are picked for the
    detected one, it is "category_used", and "category_conflict" is {"sent", "detected"} (None in every other
    case). The feature ranking reads the category used (retail and other give no cue), else one detected by
    words, like a brief when the brief itself has no cue.
    `recent` lists the song ids shown to the last customers, most recent first: the model is told to avoid them
    unless one is clearly the best fit, and the feature ranking orders them a little lower.
    """
    recent = [str(r) for r in recent or [] if r]
    brief = (brief or "").strip() or None
    chosen = clean_song_ids(song_ids)
    if chosen:  # the customer's own songs: nothing is turned down, nothing to nudge
        exclude, nudge = None, None
    excluded = {str(x).strip() for x in exclude or [] if str(x or "").strip()}
    nudge = " ".join(str(nudge or "").split())[:MAX_NUDGE] or None
    fresh = bool(excluded or nudge)  # a request for other songs
    labels = _labels(categories)
    req_id, req_text = resolve_category((category or "").strip() or None, categories)
    confirmed = bool(category_confirmed and req_id)
    by_words = _words_detection(brief, labels)
    restricted: set[str] | None = None
    hint_texts: list[str | None] = [brief]  # what the suggestions are read from: the brief, then the model's words
    songs: list[tuple[dict, dict]] = []  # the songs on offer for this request (the excluded ones taken out)

    def finish(result: dict, detected: dict, used: str | None = None, conflict: dict | None = None,
               from_clip: bool = False) -> dict:
        result["detected_category"] = detected
        result["category_used"] = used or req_id or detected.get("id") or OTHER_CATEGORY
        result["category_conflict"] = conflict
        result["category_confirm"] = category_confirm(detected, sent=req_id, confirmed=confirmed,
                                                      used=result["category_used"], texts=hint_texts,
                                                      categories=categories, restricted=restricted,
                                                      from_clip=from_clip)
        result["more_available"] = more_available([c["song_id"] for c in result["candidates"]],
                                                  result["category_used"], songs=songs)
        # Directions for other songs come only from a model pick (the same answer); every other answer has none.
        result.setdefault("nudge_suggestions", [])
        return result

    clip_abs = None
    info = None
    if clip_path:
        clip_abs = to_abs(clip_path)
        if not clip_abs.exists():
            raise FileNotFoundError(f"clip not found: {clip_path}")
        info = clip_info(clip_abs, reuse=fresh or bool(chosen))

    rule_category = req_id or by_words["id"]
    want = wanted_for(brief, info, category_cue_text(rule_category, req_text, labels), nudge)
    all_songs = load_clear_songs()
    restricted = restricted_categories([e for e, _ in all_songs]) if all_songs else None
    songs = [(e, a) for e, a in all_songs if a["song_id"] not in excluded]
    if chosen:
        target = target_length(clip_length, info)
        candidates, not_offered = chosen_candidates(chosen, all_songs, want, info, target, rule_category)
        return finish({"candidates": candidates, "not_offered": not_offered}, by_words)
    declined = [str(a.get("title") or a["song_id"]) for _, a in all_songs if a["song_id"] in excluded]
    if not songs:
        return finish({"candidates": []}, by_words)
    ranked, signal = rank(songs, want, recent, rule_category)

    target = target_length(clip_length, info)

    explainer, backend = _pick_backend() if model_pick else (None, None)
    if not backend:
        return finish({"candidates": [_feature_candidate(s, want, info, target, signal, NO_MODEL)
                                      for s in ranked[:MAX_CANDIDATES]]}, by_words)

    cat_list = [{"id": cid, "label": label} for cid, label in labels.items()] or None
    # 1. The look: a small call with two frames (none with a face) says what the clip shows. It never blocks the
    #    pick: when it fails or is skipped, the pick goes on with the brief and the category sent.
    #    A request for other songs reuses the look an earlier request kept for this clip file.
    look_key = file_key(clip_abs) if clip_abs is not None else None
    if not clip_path:
        seen = {"status": "none", "elapsed_s": 0.0}
    elif fresh and look_key in _LOOK_CACHE:
        seen = dict(_LOOK_CACHE[look_key], elapsed_s=0.0, reused=True)
    else:
        seen = explainer.look(backend, clip_path, info, cat_list)
        if seen.get("status") == "ok":
            _remember(_LOOK_CACHE, look_key, seen)
    look_ok = seen.get("status") == "ok"
    from_look = (_model_detection(seen["category"], labels)
                 if look_ok and isinstance(seen.get("category"), dict) else None)
    if look_ok:
        hint_texts += [seen.get("product"), (from_look or {}).get("why"), seen.get("clip_summary")]
    if look_hook is not None and from_look and from_look.get("id"):
        hit = look_hook(dict(from_look), [from_look.get("why"), seen.get("clip_summary")])
        if hit is not None:
            return {"candidates": [], "look_hit": hit, "detected_category": from_look,
                    "look": {"status": "ok", "model": seen.get("model"), "clip_summary": seen.get("clip_summary"),
                             "elapsed_s": round(float(seen.get("elapsed_s") or 0.0), 2),
                             "reused": bool(seen.get("reused"))}}
    # 2. The category to pick for. The clip beats the form: a category sent may have been chosen before filming;
    #    when the look reads another one with confidence CONFLICT_CONFIDENCE or more, the songs are for that one.
    #    Unless the customer confirmed the category sent (a correction on the results screen): then it stays.
    used, conflict = req_id, None
    look_id = (from_look or {}).get("id")
    if (look_id and req_id and not confirmed and look_id != req_id
            and (from_look.get("confidence") or 0.0) >= CONFLICT_CONFIDENCE):
        used, conflict = look_id, {"sent": req_id, "detected": look_id}
    elif look_id and not req_id:
        used = look_id
    if used and used != rule_category:
        want = wanted_for(brief, info, category_cue_text(used, req_text if used == req_id else None, labels), nudge)
        ranked, signal = rank(songs, want, recent, used)
    category_text = req_text
    if conflict:
        category_text = (f"{labels.get(used, used)} ({used}): the clip clearly shows it, although the form said "
                         f"{req_text}")
    elif used and not req_id:
        category_text = f"{labels.get(used, used)} ({used}), as seen in the clip"
    seen_text = None
    if look_ok:
        seen_text = {"clip_summary": seen.get("clip_summary"), "product": seen.get("product"),
                     "ad_needs": seen.get("ad_needs"),
                     "category": (f"{labels.get(look_id, look_id)} ({look_id}), confidence "
                                  f"{float(from_look.get('confidence') or 0.0):.2f}") if look_id else "none"}
    # 3. The pick, text only.
    other = {"declined": declined, "nudge": nudge} if fresh else {}  # only the songs on offer go to the model
    outcome = explainer.pick(backend, songs, brief=brief, customer_kind=customer_kind, category=category_text,
                             info=info, recent=recent, categories=cat_list, seen=seen_text, **other)
    look_s = float(seen.get("elapsed_s") or 0.0)
    pick_s = float(outcome.get("elapsed_s") or 0.0)
    explain_rec = {"source": "features", "backend": backend, "model": outcome.get("model"),
                   "saw_frames": look_ok, "clip_summary": seen.get("clip_summary") if look_ok else None,
                   "songs": [], "note": seen.get("note") or outcome.get("note"),
                   "elapsed_s": round(look_s + pick_s, 2), "look": seen.get("status") or "none",
                   "look_elapsed_s": round(look_s, 2), "pick_elapsed_s": round(pick_s, 2)}
    if look_ok:
        explain_rec["look_model"] = seen.get("model")
    if not outcome.get("ok"):
        line = PICK_TIMEOUT_REASON if outcome.get("failure") == "timeout" else PICK_ERROR_REASON
        candidates = [_feature_candidate(s, want, info, target, signal, line) for s in ranked[:MAX_CANDIDATES]]
        # error: a stable code; message: what a person may read; detail: the technical text, for the log.
        explain_rec.update(status="failed", error="pick_fallback", message=outcome.get("note") or line,
                           detail=f"the model pick fell back to features ({outcome.get('failure')})",
                           songs=explainer.feature_songs(candidates), note=outcome.get("note"))
        detected = _with_id(from_look, by_words)
        return finish({"candidates": candidates, "explain": explain_rec}, detected, used, conflict,
                      from_clip=from_look is not None and detected is from_look)

    by_id = {a["song_id"]: a for _, a in songs}
    # The category reported: the look's reading of the clip; else the pick's reading of the brief (only when
    # there is a brief to read); else the word list. A look that saw no product leaves it to the brief.
    found = outcome.get("category")
    if isinstance(found, dict) and brief:
        hint_texts.append(found.get("why"))
    detected = _with_id(from_look, _model_detection(found, labels) if isinstance(found, dict) and brief
                        else by_words)
    if not used and detected.get("id"):
        used = detected["id"]
    # Only songs on offer for this request (an excluded song is never one, whatever the answer says).
    picks = [p for p in outcome["picks"] if p.get("song_id") in by_id][:MAX_CANDIDATES]
    # Best first, and nothing the model itself rates as a poor fit (it sometimes lists one only to say so).
    picks = sorted((p for p in picks if float(p["fit"]) >= MIN_PICK_FIT), key=lambda p: -float(p["fit"]))
    if used in FLAG_EXCLUDED_CATEGORIES:  # the prompt says so too; this makes it certain
        picks = [p for p in picks if not song_flags(by_id[p["song_id"]])]
    candidates = []
    for p in picks:
        a = by_id[p["song_id"]]
        candidates.append(with_reason_fields(
            {"song_id": p["song_id"], "score": round(_clamp(float(p["fit"])), 2),
             "reasons": [p["reason"], tempo_reason(a, want, info)], "cut": cut_for(a, target)}))
    taken = {c["song_id"] for c in candidates}
    for s in ranked:
        if len(candidates) >= MAX_CANDIDATES:
            break
        if s["analysis"]["song_id"] not in taken:
            candidates.append(_feature_candidate(s, want, info, target, signal, FILL_REASON))
    explain_rec.update(status="done", source="model",
                       songs=[{"song_id": p["song_id"], "fit": round(float(p["fit"]), 2), "reason": p["reason"]}
                              for p in picks])
    suggestions = [d for d in outcome.get("directions") or [] if isinstance(d, str) and d.strip()][:3]
    return finish({"candidates": candidates, "explain": explain_rec, "nudge_suggestions": suggestions}, detected,
                  used, conflict, from_clip=from_look is not None and detected is from_look)


def candidates_from_picks(picks: list[dict], brief: str | None = None, clip_path: str | None = None,
                          clip_length: float | None = None, category: str | None = None,
                          categories: list[dict] | None = None, detected_category: str | None = None,
                          fill_reason: str = FILL_REASON) -> dict:
    """Candidates for picks chosen earlier (a saved pick replayed; no model is asked), built the way match() builds
    a model pick: score = the pick's fit, reasons = [its reason, the tempo reason], a CutSpec from cut_for for this
    clip's length. `picks` are [{"song_id", "fit", "reason"}], best first. A pick no longer on offer (not clear, no
    analysis, flagged while the category is kids, repeated) is dropped; the list is then filled from the feature
    ranking, with no `recent`, each filler ending with `fill_reason`. `detected_category` is the category id
    detected when the picks were made. Returns {"candidates", "kept": the picks used, as given}."""
    brief = (brief or "").strip() or None
    labels = _labels(categories)
    req_id, req_text = resolve_category((category or "").strip() or None, categories)
    by_words = _words_detection(brief, labels)
    info = None
    if clip_path:
        clip_abs = to_abs(clip_path)
        if not clip_abs.exists():
            raise FileNotFoundError(f"clip not found: {clip_path}")
        info = clip_info(clip_abs, reuse=True)  # the same bytes measured earlier measure the same
    # The same wanted tempo, energy and moods as match() computes for this request.
    want = wanted_for(brief, info, category_cue_text(req_id or by_words["id"], req_text, labels))
    songs = load_clear_songs()
    ranked, signal = rank(songs, want, None, req_id or by_words["id"])
    target = target_length(clip_length, info)
    by_id = {a["song_id"]: a for _, a in songs}
    kids = (req_id or detected_category) in FLAG_EXCLUDED_CATEGORIES
    kept: list[dict] = []
    candidates: list[dict] = []
    for p in picks:
        sid = p.get("song_id") if isinstance(p, dict) else None
        a = by_id.get(sid)
        if len(kept) >= MAX_CANDIDATES or a is None or sid in {c["song_id"] for c in candidates}:
            continue
        if kids and song_flags(a):
            continue
        reasons = [r for r in (p.get("reason"), tempo_reason(a, want, info)) if isinstance(r, str) and r]
        candidates.append(with_reason_fields(
            {"song_id": sid, "score": round(_clamp(float(p.get("fit") or 0.0)), 2),
             "reasons": list(dict.fromkeys(reasons)), "cut": cut_for(a, target)}))
        kept.append(p)
    taken = {c["song_id"] for c in candidates}
    for s in ranked:
        if len(candidates) >= MAX_CANDIDATES:
            break
        if s["analysis"]["song_id"] not in taken:
            candidates.append(_feature_candidate(s, want, info, target, signal, fill_reason))
    return {"candidates": candidates, "kept": kept}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m songbrain.match", description=__doc__.splitlines()[0])
    parser.add_argument("--brief", help="the brief, Romanian or English")
    parser.add_argument("--clip", help="a clip path, relative to data/ or absolute")
    parser.add_argument("--customer-kind", default="agency", help="agency, local_brand, festival_sponsor, ...")
    parser.add_argument("--clip-length", type=float, default=None)
    parser.add_argument("--category", help="the customer's category id, for example tech")
    args = parser.parse_args(argv)
    if not args.brief and not args.clip:
        parser.error("give --brief or --clip")
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    t0 = time.monotonic()
    result = match(brief=args.brief, clip_path=args.clip, customer_kind=args.customer_kind,
                   clip_length=args.clip_length, category=args.category)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"match took {time.monotonic() - t0:.2f} s", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
