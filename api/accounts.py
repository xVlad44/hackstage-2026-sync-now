"""Demo accounts and the team's rehearsed scenes (docs/api-notes/accounts-scenes.md).

Accounts replace the phone's "who are you" question: the app opens as one demo account and keeps its account_id
itself. There is no sign-in, no password and no session. The defaults below are replaced by data/accounts.json when
that file exists; a file that cannot be used falls back to the defaults and the response says why.

Scenes are the runs the team rehearses, listed on a page only the team opens. The defaults are replaced by
data/scenes.json the same way. A scene is "pinned" when a saved rehearsal run exists for exactly its input
(api/pins.py, looked up read-only; this module never writes or deletes a pin), and "ready" when its account and its
pre-loaded clip exist, its "use" passes the pricing rules, and the account's brand is in the state the scene needs:
validated for every song ("needs_validated_brand", the "Brand validat" scene), or with no entry at all in the brand
list ("needs_no_brand_entry", the "Casă de pariuri" scene, which must wait for the artist's agreement).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from api import pins
from common.paths import data_dir, to_rel

ACCOUNTS_FILE = "accounts.json"
SCENES_FILE = "scenes.json"
ACCOUNTS_NOTE = "Conturi demonstrative, fără parolă."
SCENES_NOTE = "O scenă fixată redă o rulare salvată din repetiție."
# In a scene's preloaded_clip: the first stand-in clip (api.routes_media.STAND_IN_CLIPS) the pre-loaded folder has.
STAND_IN = "@stand_in"
ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
MAX_TEXT = 300

# account_id, name, customer kind, about (what the business is, nothing else)
DEFAULT_ACCOUNTS: list[tuple[str, str, str, str]] = [
    ("bauturi_exemplu", "Băuturi Exemplu", "local_brand", "Băuturi răcoritoare"),
    ("pariuri_exemplu", "Pariuri Exemplu", "local_brand", "Casă de pariuri sportive"),
    ("festival_exemplu", "Festival Exemplu", "festival_sponsor", "Festival de muzică"),
]
DEFAULT_ACCOUNT_ID = "bauturi_exemplu"

# "use": a partial sale use (the fields of `use` in POST /api/quote and /api/sales) the phone pre-fills on the use
# screen; null for none. It is never part of "request" (that is the match-and-render body).
# Brand readiness is per (account, artist): the brand list holds one row per account and artist (controls.py).
# "brand_artist": the artist whose row matters: set in the scenes file, else the first credited artist of the first
# song of the scene's saved run (its pin).
# "needs_no_brand_entry": ready only while there is no row for (account, brand_artist): the first request must
# wait for the artist's agreement.
# "needs_validated_brand": ready only once the row for (account, brand_artist) is approved: the second request
# passes on its own. "after": the scene that must run first.
# A scenes file that leaves a flag out gets the default below for that scene id (FLAG_DEFAULTS).
DERBY_BRIEF = "Pariuri sportive pentru derby, cote live"
SECOND_EXPECT = "Cererea trece pe loc: brandul {brand} e validat pentru piesele lui {artist}."
DEFAULT_SCENES: list[dict[str, Any]] = [
    {"scene_id": "doza_de_suc", "label": "Doza de suc", "account_id": "bauturi_exemplu",
     "preloaded_clip": "doza_de_suc.mp4", "brief": None, "category": None, "use": None,
     "needs_validated_brand": False, "needs_no_brand_entry": False, "after": None, "brand_artist": None,
     "expect": "Clipul e recunoscut ca băutură răcoritoare și draftul se emite pe loc."},
    {"scene_id": "pariuri_prima_cerere", "label": "Casă de pariuri, prima cerere", "account_id": "pariuri_exemplu",
     "preloaded_clip": STAND_IN, "brief": DERBY_BRIEF, "category": None, "use": None,
     "needs_validated_brand": False, "needs_no_brand_entry": True, "after": None, "brand_artist": None,
     "expect": "Cererea așteaptă acordul artistului. Aprob-o din consolă cu „Aprobă și validează brandul”."},
    {"scene_id": "pariuri_a_doua_cerere", "label": "Casă de pariuri, a doua cerere", "account_id": "pariuri_exemplu",
     "preloaded_clip": STAND_IN, "brief": DERBY_BRIEF, "category": None, "use": None,
     "needs_validated_brand": True, "needs_no_brand_entry": False, "after": "pariuri_prima_cerere",
     "brand_artist": None, "expect": SECOND_EXPECT},
    {"scene_id": "campanie_mare", "label": "Campanie mare", "account_id": "festival_exemplu",
     "preloaded_clip": "doza_de_suc.mp4", "brief": "Campanie plătită, internațională", "category": None,
     "use": {"paid": True, "territory": "worldwide"}, "needs_validated_brand": False, "needs_no_brand_entry": False,
     "after": None, "brand_artist": None,
     "expect": "Fără preț pe loc: cererea e pregătită pentru echipa de parteneriate a casei de discuri."},
]
FLAGS = ("needs_validated_brand", "needs_no_brand_entry")
FLAG_DEFAULTS: dict[str, dict[str, Any]] = {
    "pariuri_prima_cerere": {"needs_no_brand_entry": True},
    "pariuri_a_doua_cerere": {"needs_validated_brand": True, "after": "pariuri_prima_cerere"},
}

# The fields of a sale's use and the JSON type each must have in a scene (pricing.normalise_use checks the values).
USE_FIELDS: dict[str, type] = {"platforms": list, "paid": bool, "territory": str, "videos": int, "months": int,
                               "mode": str, "artist_appears": bool, "paid_budget": str}


class FileProblem(ValueError):
    """An override file that cannot be used. The message is plain Romanian, for the team."""


def _customer_kinds() -> dict[str, dict[str, str]]:
    from api.commerce.labels import CUSTOMER_KINDS  # lazy: the commerce half is edited by others

    return CUSTOMER_KINDS


def _short(value: Any) -> str:
    text = str(value)
    return text if len(text) <= 64 else text[:61] + "..."


def _text(raw: dict, field: str, where: str, required: bool = True) -> str | None:
    value = raw.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise FileProblem(f"{where} nu are „{field}”")
        return None
    if not isinstance(value, str):
        raise FileProblem(f"{where}: „{field}” trebuie să fie text")
    value = value.strip()
    if len(value) > MAX_TEXT:
        raise FileProblem(f"{where}: „{field}” e prea lung")
    return value


def _ident(raw: dict, field: str, where: str) -> str:
    value = _text(raw, field, where)
    if not ID_RE.match(value):
        raise FileProblem(f"{where}: „{field}” poate avea doar litere fără diacritice, cifre, _ și -")
    return value


def _read_override(name: str) -> tuple[Any, bool]:
    """(parsed JSON, True) when data/<name> exists; (None, False) when it does not. Raises FileProblem."""
    path = data_dir() / name
    if not path.exists():
        return None, False
    try:
        return json.loads(path.read_text(encoding="utf-8")), True
    except (OSError, UnicodeDecodeError) as exc:
        raise FileProblem(f"nu poate fi citit ({type(exc).__name__})") from exc
    except ValueError as exc:
        raise FileProblem("nu e JSON valid") from exc


def _fallback_line(name: str, problem: str, what: str) -> str:
    return f"Fișierul data/{name} nu poate fi folosit: {problem}. Se folosesc {what} implicite."


# ------------------------------------------------------------------------------------------------------------ accounts

def make_account(account_id: str, name: str, kind: str, about: str | None) -> dict:
    kinds = _customer_kinds()
    if kind not in kinds:
        raise FileProblem(f"contul „{_short(account_id)}” are un tip de client necunoscut: „{_short(kind)}”")
    return {"account_id": account_id, "name": name, "customer_kind": kind, "kind_label": kinds[kind]["label"],
            "about": about or "", "demo": True}


def _defaults() -> tuple[list[dict], str]:
    return [make_account(*row) for row in DEFAULT_ACCOUNTS], DEFAULT_ACCOUNT_ID


def _accounts_from(data: Any) -> tuple[list[dict], str]:
    default_id = None
    if isinstance(data, dict):
        default_id = data.get("default_account_id")
        data = data.get("accounts")
    if not isinstance(data, list):
        raise FileProblem("lipsește lista de conturi")
    if not data:
        raise FileProblem("lista de conturi e goală")
    accounts: list[dict] = []
    seen: set[str] = set()
    for i, raw in enumerate(data, start=1):
        where = f"contul {i}"
        if not isinstance(raw, dict):
            raise FileProblem(f"{where} nu e un obiect")
        account_id = _ident(raw, "account_id", where)
        if account_id in seen:
            raise FileProblem(f"„{account_id}” apare de două ori")
        seen.add(account_id)
        accounts.append(make_account(account_id, _text(raw, "name", where), _text(raw, "customer_kind", where),
                                     _text(raw, "about", where, required=False)))
    if default_id is None:
        default_id = accounts[0]["account_id"]
    elif not isinstance(default_id, str) or default_id not in seen:
        raise FileProblem(f"default_account_id „{_short(default_id)}” nu e în listă")
    return accounts, default_id


def load_accounts() -> dict:
    """{"accounts", "default_account_id", "source": "file" | "defaults", "problems": [str]}."""
    try:
        data, found = _read_override(ACCOUNTS_FILE)
        if found:
            accounts, default_id = _accounts_from(data)
            return {"accounts": accounts, "default_account_id": default_id, "source": "file", "problems": []}
    except FileProblem as exc:
        accounts, default_id = _defaults()
        return {"accounts": accounts, "default_account_id": default_id, "source": "defaults",
                "problems": [_fallback_line(ACCOUNTS_FILE, str(exc), "conturile")]}
    accounts, default_id = _defaults()
    return {"accounts": accounts, "default_account_id": default_id, "source": "defaults", "problems": []}


def find_account(account_id: str | None, loaded: dict | None = None) -> dict | None:
    """The account with this id, the default one when no id is given, None for an unknown id."""
    loaded = loaded or load_accounts()
    wanted = (account_id or "").strip() or loaded["default_account_id"]
    return next((a for a in loaded["accounts"] if a["account_id"] == wanted), None)


# -------------------------------------------------------------------------------------------------------------- scenes

def _scene_input(raw: Any, i: int) -> dict:
    where = f"scena {i}"
    if not isinstance(raw, dict):
        raise FileProblem(f"{where} nu e un obiect")
    use = raw.get("use")
    if use is not None and not isinstance(use, dict):
        raise FileProblem(f"{where}: „use” trebuie să fie un obiect sau null")
    scene_id = _ident(raw, "scene_id", where)
    flags = {}
    for flag in FLAGS:
        value = raw.get(flag)
        if value is None:  # not set in the file: the default for this scene id
            value = FLAG_DEFAULTS.get(scene_id, {}).get(flag, False)
        if not isinstance(value, bool):
            raise FileProblem(f"{where}: „{flag}” trebuie să fie true sau false")
        flags[flag] = value
    after = _text(raw, "after", where, required=False) or FLAG_DEFAULTS.get(scene_id, {}).get("after")
    return {"scene_id": scene_id, "label": _text(raw, "label", where),
            "account_id": _ident(raw, "account_id", where),
            "preloaded_clip": _text(raw, "preloaded_clip", where, required=False),
            "brief": _text(raw, "brief", where, required=False),
            "category": _text(raw, "category", where, required=False),
            "use": dict(use) if use else None, **flags, "after": after,
            "brand_artist": _text(raw, "brand_artist", where, required=False),
            "expect": _text(raw, "expect", where)}


def check_use(use: dict | None) -> tuple[dict | None, str | None]:
    """A scene's partial use, checked against the rules pricing applies to a sale's use: (the use as given, None)
    or (None, a Romanian line for the team). No use is (None, None)."""
    if not use:
        return None, None
    unknown = [k for k in use if k not in USE_FIELDS]
    if unknown:
        return None, f"„use” are câmpuri necunoscute: {_short(', '.join(map(str, unknown)))}."
    for field, kind in USE_FIELDS.items():
        if field not in use:
            continue
        value = use[field]
        wrong = (isinstance(value, bool) or not isinstance(value, int)) if kind is int else not isinstance(value, kind)
        if field == "platforms" and not wrong:
            wrong = not all(isinstance(p, str) for p in value)
        if wrong:
            return None, f"„use.{field}” are un tip greșit."
    try:
        from api.commerce import pricing  # lazy: the commerce half is edited by others
    except Exception:  # noqa: BLE001
        return None, "„use” nu a putut fi verificat: prețurile nu sunt disponibile."
    try:
        pricing.normalise_use(use)
    except pricing.QuoteError as exc:
        return None, f"„use” nu e valid. {exc}"
    return dict(use), None


def brand_row(account_id: str, artist: str) -> dict | None | bool:
    """The brand list's row for (account, artist), read-only: the row, None when there is none (or no sales.db
    yet: nothing was validated and the file is not created), False when the rows cannot be read."""
    try:
        from api.commerce import controls, credits, store  # lazy, see _customer_kinds
        if not store.db_path().is_file():
            return None
        key = credits.name_key(artist)
        return next((r for r in controls.list_brands() if not r.get("legacy") and r["account_id"] == account_id
                     and credits.name_key(r["artist"]) == key), None)
    except Exception:  # noqa: BLE001  a scene list must still answer
        return False


def _song_artist(song_id: str) -> str | None:
    """The credit of a song as its analysis writes it (the catalogue reads the same field). Read-only, and it never
    opens sales.db."""
    try:
        data = json.loads((data_dir() / "songs" / song_id / "analysis.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    artist = data.get("artist") if isinstance(data, dict) else None
    return artist if isinstance(artist, str) and artist.strip() else None


def scene_artist(raw: dict, pin: dict | None) -> str | None:
    """The scene's artist: the scenes file's `brand_artist`, else the first credited artist of the first song of
    its saved run."""
    if raw.get("brand_artist"):
        return " ".join(raw["brand_artist"].split())
    candidates = (pin or {}).get("candidates") or []
    song_id = candidates[0].get("song_id") if candidates and isinstance(candidates[0], dict) else None
    if not song_id:
        return None
    from api.commerce import credits  # lazy, see _customer_kinds
    names = credits.credit_names(_song_artist(song_id))
    return names[0] if names else None


NO_ARTIST = "Scena nu are o rulare salvată din care să se ia artistul (sau „brand_artist” în fișierul de scene)."
REMOVE_HINT = "Scoate-l din „Branduri validate și blocate”."


def first_request_problem(account: dict, artist: str) -> str | None:
    """None while (account, artist) has no row; else why the first request will not wait."""
    row = brand_row(account["account_id"], artist)
    if row is False:
        return "Brandurile validate nu au putut fi citite."
    if row is None:
        return None
    name = _short(account["name"])
    if row["status"] == "approved":
        return (f"Brandul {name} e deja validat pentru piesele lui {artist}: prima cerere nu va mai aștepta. "
                f"{REMOVE_HINT}")
    return f"Brandul {name} e blocat pentru piesele lui {artist}: prima cerere va fi refuzată. {REMOVE_HINT}"


def second_request_problem(account: dict, artist: str) -> str | None:
    """None once (account, artist) has an approved row; else why the second request is not ready."""
    row = brand_row(account["account_id"], artist)
    if row is False:
        return "Brandurile validate nu au putut fi citite."
    if row is None:
        return "Devine gata după prima cerere, aprobată cu „Aprobă și validează brandul”."
    if row["status"] != "approved":
        return (f"Brandul {_short(account['name'])} e blocat pentru piesele lui {artist}: cererea va fi refuzată. "
                f"{REMOVE_HINT}")
    return None


def _scenes_from(data: Any) -> list[dict]:
    if isinstance(data, dict):
        data = data.get("scenes")
    if not isinstance(data, list):
        raise FileProblem("lipsește lista de scene")
    if not data:
        raise FileProblem("lista de scene e goală")
    scenes = [_scene_input(raw, i) for i, raw in enumerate(data, start=1)]
    ids = [s["scene_id"] for s in scenes]
    dup = next((s for s in ids if ids.count(s) > 1), None)
    if dup:
        raise FileProblem(f"„{dup}” apare de două ori")
    return scenes


def _find_preloaded(name: str, clips: list[Path]) -> Path | None:
    """The pre-loaded clip by file name or stem, the way POST /api/match-and-render finds `preloaded`."""
    wanted = Path(name).name
    return next((p for p in clips if wanted in (p.name, p.stem)), None)


def build_scene(raw: dict, accounts: dict[str, dict], clips: list[Path], stand_ins: set[str],
                categories: list[dict]) -> dict:
    from api.routes_media import known_category  # lazy: the media half is edited by others

    problems: list[str] = []
    account = accounts.get(raw["account_id"])
    if account is None:
        problems.append(f"Contul „{_short(raw['account_id'])}” nu există.")

    clip: Path | None = None
    clip_name = raw.get("preloaded_clip")
    if clip_name == STAND_IN:
        clip = next((p for p in clips if p.name in stand_ins), None)
        if clip is None:
            problems.append("Nu e niciun clip de rezervă în data/clips/preloaded.")
    elif clip_name:
        clip = _find_preloaded(clip_name, clips)
        if clip is None:
            problems.append(f"Clipul „{_short(clip_name)}” nu e în data/clips/preloaded.")

    brief = (raw.get("brief") or "").strip() or None
    if not brief and not clip_name:
        problems.append("Scena nu are nici clip, nici brief.")

    category_raw = (raw.get("category") or "").strip() or None
    category = known_category(category_raw, categories) if category_raw else None
    if category_raw and category is None:
        problems.append(f"Categoria „{_short(category_raw)}” nu există.")

    use, use_problem = check_use(raw.get("use"))
    if use_problem:
        problems.append(use_problem)

    pin = None
    clip_ok = clip is not None or not clip_name
    if clip_ok:
        # The key sees the clip only when POST /api/match-and-render shows it to the picker: a named pre-loaded
        # clip that is real footage. A stand-in clip counts as no clip (api/routes_media.py, show_clip).
        key_clip = to_rel(clip) if clip is not None and clip.name not in stand_ins else None
        try:
            pin = pins.lookup(brief, key_clip, category)  # read-only
        except Exception:  # noqa: BLE001  a scene list must still answer
            problems.append("Rularea salvată nu a putut fi căutată.")

    needs_brand = bool(raw.get("needs_validated_brand"))
    needs_no_entry = bool(raw.get("needs_no_brand_entry"))
    artist = None
    try:
        artist = scene_artist(raw, pin)
    except Exception:  # noqa: BLE001  a scene list must still answer
        artist = None
    if (needs_brand or needs_no_entry) and account is not None:
        if not artist:
            problems.append(NO_ARTIST)
        else:
            check = first_request_problem if needs_no_entry else second_request_problem
            problem = check(account, artist)
            if problem:
                problems.append(problem)
            if needs_brand and needs_no_entry:  # both set by hand in a file: both must hold, which cannot be
                problem = second_request_problem(account, artist)
                if problem and problem not in problems:
                    problems.append(problem)
    expect = raw["expect"]
    if "{artist}" in expect or "{brand}" in expect:
        expect = expect.replace("{artist}", artist or "artistul piesei").replace(
            "{brand}", account["name"] if account else "brandul")

    request = {"customer_kind": account["customer_kind"] if account else None,
               "preloaded": clip.name if clip is not None else None, "brief": brief, "category": category}
    return {"scene_id": raw["scene_id"], "label": raw["label"], "account_id": raw["account_id"],
            "brand_name": account["name"] if account else None,
            "customer_kind": account["customer_kind"] if account else None,
            "preloaded_clip": clip.name if clip is not None else clip_name if clip_name != STAND_IN else None,
            "brief": brief, "category": category_raw, "use": use, "needs_validated_brand": needs_brand,
            "needs_no_brand_entry": needs_no_entry, "after": raw.get("after"), "brand_artist": artist,
            "expect": expect,
            "pinned": pin is not None, "pin_key": pin.get("key") if pin else None,
            "ready": not problems, "problems": problems, "request": request}


def load_scenes() -> dict:
    """{"scenes", "note", "source": "file" | "defaults", "problems": [str], "pins_on": bool}."""
    from api.routes_media import STAND_IN_CLIPS, all_categories, list_preloaded  # lazy, see build_scene

    loaded = load_accounts()
    problems = list(loaded["problems"])
    source = "defaults"
    raw_scenes = [dict(s) for s in DEFAULT_SCENES]
    try:
        data, found = _read_override(SCENES_FILE)
        if found:
            raw_scenes, source = _scenes_from(data), "file"
    except FileProblem as exc:
        problems.append(_fallback_line(SCENES_FILE, str(exc), "scenele"))
    accounts = {a["account_id"]: a for a in loaded["accounts"]}
    clips = list_preloaded()
    categories = all_categories()
    scenes = [build_scene(raw, accounts, clips, set(STAND_IN_CLIPS), categories) for raw in raw_scenes]
    return {"scenes": scenes, "note": SCENES_NOTE, "source": source, "problems": problems,
            "pins_on": pins.enabled()}
