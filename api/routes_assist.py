"""Model-backed proposals for the artist, the brand and the label (docs/api-notes/assist.md). `main.py` includes
`router` as an optional router (app.state.extras["routes_assist"]).

    POST /api/assist/rules                 the artist's rules in their own words -> proposed changes
    POST /api/assist/caption               the post's text for the brand, ready to copy
    POST /api/assist/lead-brief/{sale_id}  a summary of a big campaign for the partnerships team
    POST /api/assist/screen/{sale_id}      what the ad visibly shows, for the person who decides
    POST /api/assist/edits                 up to three style edits the renderer can apply to a montage

This module gathers the facts from the commerce half (catalogue, rules, accounts, sales, pricing) and hands them to
songbrain.assist, which owns the prompts, the one model call and the validation. Nothing here saves, sends or applies
anything: every answer is a proposal ("applied": false for the rules; the console applies them itself with
PUT /api/rules). Errors are {"error", "message"} at the top level; 503 model_unavailable when no model answers.
"""
from __future__ import annotations

import functools
import time
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from api.commerce import credits, labels, pricing, store
from api.commerce import handoff as handoff_policy
from api.commerce.catalogue import get_song, load_catalogue
from common.paths import data_dir
from songbrain import assist

router = APIRouter(tags=["assist"])

MODEL_DOWN = "Modelul nu răspunde acum."
INSTEAD_RULES = "Poți alege modul fiecărei categorii direct în tabel, categorie cu categorie."
INSTEAD_CAPTION = "Poți scrie textul postării singur; adaugă la final creditul: {credit}."
INSTEAD_LEAD = "Motivele și detaliile cererii sunt în fișa ei; echipa le poate citi de acolo."
INSTEAD_SCREEN = "Urmărește montajul din cerere înainte să decizi."
LEAD_NOTE = "Rezumat pregătit pentru echipa de parteneriate. Nimic nu a fost trimis."

# Restricted categories when the matcher's own list cannot be read (songbrain.match.RESTRICTED_CATEGORIES).
DEFAULT_RESTRICTED = frozenset({"alcohol", "tobacco", "betting", "politics"})
VIDEO_FOLDERS = ("renders", "clips")


class Fail(Exception):
    """An answer other than 200: {"error", "message", **extra} at the top level."""

    def __init__(self, status: int, error: str, message: str, **extra: Any):
        super().__init__(message)
        self.status, self.body = status, {"error": error, "message": message, **extra}


def answers(fn):
    """Route decorator: Fail becomes its JSON answer."""
    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Fail as exc:
            return JSONResponse(status_code=exc.status, content=exc.body)
    return run


def _unavailable(exc: assist.AssistUnavailable, instead: str, **extra: Any) -> Fail:
    return Fail(503, "model_unavailable", f"{MODEL_DOWN} {instead}", reason=exc.reason, **extra)


def _text_field(value: Any, limit: int, too_long: str, *, required: str | None = None) -> str:
    """A person's text: trimmed; 422 when it is required and empty, or longer than `limit`."""
    if value is not None and not isinstance(value, str):
        raise Fail(422, "bad_request", "Câmpul trebuie să fie text.")
    text = " ".join((value or "").split())
    if required and not text:
        raise Fail(422, "bad_request", required)
    if len(text) > limit:
        raise Fail(422, "too_long", too_long)
    return text


def _short(value: Any) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= 64 else text[:61] + "..."


def find_account(account_id: str) -> dict | None:
    """The demo account with this id, None for an unknown one (api.accounts, imported late: it pulls in api.pins,
    which another seat edits)."""
    from api import accounts

    wanted = (account_id or "").strip()
    return next((a for a in accounts.load_accounts()["accounts"] if a["account_id"] == wanted), None) if wanted \
        else None


def _categories() -> list[dict]:
    return [{"id": cid, "label": entry[0]} for cid, entry in labels.CATEGORIES.items()]


def _sale_or_404(sale_id: str) -> dict:
    sale = store.get_sale(sale_id)
    if sale is None:
        raise Fail(404, "unknown_sale", f"Cererea {_short(sale_id)} nu există.")
    return sale


def _done(started: float, body: dict) -> dict:
    return {**body, "written_by": assist.WRITTEN_BY, "elapsed_s": round(time.monotonic() - started, 2)}


# --------------------------------------------------------------------------------------------- 1. rules in words

class RulesIn(BaseModel):
    artist: Any = None
    text: Any = None


@router.post("/api/assist/rules")
@answers
def assist_rules(body: RulesIn) -> dict:
    """The artist says their rules in their own words; the answer proposes the real, valid changes only."""
    started = time.monotonic()
    artist = _text_field(body.artist, assist.NAME_MAX, "Numele artistului are cel mult 80 de caractere.",
                         required="Alege artistul.")
    text = _text_field(body.text, assist.RULES_TEXT_MAX,
                       f"Textul are cel mult {assist.RULES_TEXT_MAX} de caractere. Scurtează-l și încearcă din nou.",
                       required="Scrie regulile tale în câteva cuvinte.")
    songs = [s for s in load_catalogue() if credits.credit_matches(artist, s["artist"])]
    if not songs:
        raise Fail(404, "unknown_artist", f"Artistul „{_short(artist)}” nu are piese în catalog. "
                                          f"Verifică numele.")
    name = credits.display_name(artist, [s["artist"] for s in songs])
    categories = _categories()
    song_modes = [dict(s["rules"].get("categories") or {}) for s in songs]
    current = assist.current_modes(song_modes, categories)
    prompt = assist.rules_prompt(name, len(songs), categories, current, text)
    try:
        answer = assist.ask(assist.RULES_SYSTEM, assist.RULES_JSON_RULE, assist.RULES_SCHEMA,
                            assist.content_text(prompt))
        parsed = assist.parse_rules(answer["text"], categories, song_modes)
    except assist.AssistUnavailable as exc:
        raise _unavailable(exc, INSTEAD_RULES) from None
    return _done(started, {**parsed, "applied": False, "artist": name})


# ------------------------------------------------------------------------------------------------ 2. the caption

class CaptionIn(BaseModel):
    account_id: Any = None
    song_id: Any = None
    category: Any = None
    clip_summary: Any = None
    words: Any = None


def credit_line(song: dict) -> str:
    """Written from the catalogue, never by the model."""
    return f"Muzică: {song.get('artist') or 'artistul piesei'}, {song.get('title') or song['song_id']}"


@router.post("/api/assist/caption")
@answers
def assist_caption(body: CaptionIn) -> dict:
    """Three short captions with hashtags for the brand's post, and the credit line."""
    started = time.monotonic()
    account_id = _text_field(body.account_id, 64, "Contul nu există.", required="Alege contul.")
    song_id = _text_field(body.song_id, 128, "Piesa nu este în catalog.", required="Alege piesa.")
    category = _text_field(body.category, 64, "Categorie necunoscută.") or None
    clip_summary = _text_field(body.clip_summary, assist.CLIP_SUMMARY_MAX,
                               f"Descrierea clipului are cel mult {assist.CLIP_SUMMARY_MAX} de caractere.")
    words = _text_field(body.words, assist.CAPTION_WORDS_MAX,
                        f"Cuvintele tale au cel mult {assist.CAPTION_WORDS_MAX} de caractere. Scurtează-le.")
    if category is not None and category not in labels.CATEGORIES:
        raise Fail(422, "bad_request", f"Categorie necunoscută: {_short(category)}.")
    account = find_account(account_id)
    if account is None:
        raise Fail(404, "unknown_account", f"Contul „{_short(account_id)}” nu există. Alege un cont din "
                                           f"listă.")
    song = get_song(song_id)
    if song is None:
        raise Fail(404, "unknown_song", f"Piesa {_short(song_id)} nu este în catalog.")
    credit = credit_line(song)
    tags = song.get("tags") or {}
    facts = {"brand": account["name"],
             "brand_kind": account.get("kind_label") or labels.kind_label(account["customer_kind"]),
             "brand_about": account.get("about"),
             "category_label": labels.category_label(category) if category else None,
             "title": song.get("title"), "artist": song.get("artist"),
             "moods": list(song.get("moods") or tags.get("moods") or [])}  # never the lyrics' mood
    prompt = assist.caption_prompt(facts, clip_summary or None, words or None)
    try:
        answer = assist.ask(assist.CAPTION_SYSTEM, assist.CAPTION_JSON_RULE, assist.CAPTION_SCHEMA,
                            assist.content_text(prompt))
        captions = assist.parse_captions(answer["text"], {"title": song.get("title"), "artist": song.get("artist")})
    except assist.AssistUnavailable as exc:
        raise _unavailable(exc, INSTEAD_CAPTION.format(credit=credit), credit=credit) from None
    return _done(started, {"captions": captions, "credit": credit})


# ---------------------------------------------------------------------------------------------- 3. the lead brief

MODE_WORDS = {"auto": "Automat", "approval": "Doar cu acord", "refused": "Niciodată"}


def _videos(n: int) -> str:
    return labels.count_ro(n, "clip", "clipuri")


def use_lines(use: dict) -> list[str]:
    """The sale's use as short lines for the model (Romanian labels from the commerce half)."""
    platforms = ", ".join(labels.PLATFORMS.get(p, p) for p in use.get("platforms") or []) or "nespecificat"
    lines = [f"platforms: {platforms}"]
    if use.get("paid"):
        budget = handoff_policy.budget_label(use.get("paid_budget"))
        lines.append("paid promotion" + (f", media budget tier: {budget}" if budget else ", budget tier not given"))
    else:
        lines.append("organic, no paid promotion")
    lines.append(f"territory: {labels.TERRITORIES.get(use.get('territory'), use.get('territory') or 'nespecificat')}")
    lines.append(f"clips: {_videos(int(use.get('videos') or 1))}")
    lines.append(f"period: {pricing.months_label(int(use.get('months') or 12))}")
    lines.append("the artist appears in the ad: " + ("yes" if use.get("artist_appears") else "no"))
    if use.get("mode") == "promo":
        lines.append("asks for the launch offer")
    return lines


def nearest_self_service(use: dict, policy: dict | None = None) -> tuple[dict, list[str]]:
    """The use brought just inside the self-service limits (handoff.py), and what was changed, in Romanian."""
    policy = policy or handoff_policy.load_policy()
    limits = policy["limits"]
    near, changed = dict(use), []
    if near.get("territory") == "worldwide":
        near["territory"] = "CEE"
        changed.append(f"{labels.TERRITORIES['CEE']} în loc de {labels.TERRITORIES['worldwide']}")
    most = limits.get("videos_over_max") or pricing.VIDEOS_MAX
    if int(near.get("videos") or 1) > most:
        changed.append(f"{_videos(most)} în loc de {_videos(int(near['videos']))}")
        near["videos"] = most
    cap = limits.get("paid_budget_over_limit")
    if near.get("paid") and cap and handoff_policy.budget_floor(near.get("paid_budget")) >= cap:
        lower = [t for t in handoff_policy.BUDGET_TIERS if t[2] < cap]
        if lower:
            changed.append(f"buget de promovare {lower[-1][1]} în loc de "
                           f"{handoff_policy.budget_label(near.get('paid_budget'))}")
            near["paid_budget"] = lower[-1][0]
    if near.get("artist_appears"):
        near["artist_appears"] = False
        changed.append("fără artist în reclamă")
    return near, changed


def example_line(sale: dict, song: dict | None) -> str | None:
    """"480 EUR (exemplu), pentru aceeași folosire cu ..." when pricing can price the nearest self-service use;
    None otherwise."""
    if song is None:
        return None
    near, changed = nearest_self_service(sale.get("use") or {})
    if not changed:
        return None
    try:
        q = pricing.quote(sale.get("customer_kind") or "", song, near)
    except pricing.QuoteError:
        return None
    if not q.get("priced") or not q.get("amount"):
        return None
    return f"{pricing.eur(int(q['amount']))} (exemplu), pentru aceeași folosire cu {', '.join(changed)}"


def lead_facts(sale: dict) -> dict:
    song = get_song(sale.get("song_id") or "")
    category = sale.get("category") or ""
    account = find_account(sale["account_id"]) if sale.get("account_id") else None
    rule_now = (song["rules"].get("categories") or {}).get(category) if song else None
    rule_then = (sale.get("rules_applied") or {}).get("category_mode")
    credit = (song or {}).get("artist") or sale.get("artist")
    return {
        "brand": sale.get("customer_name"),
        "brand_kind": sale.get("customer_kind_label") or labels.kind_label(sale.get("customer_kind") or ""),
        "brand_about": (account or {}).get("about"),
        "category": f"{labels.category_label(category)} ({category})",
        "rule_now": MODE_WORDS.get(rule_now or ""),
        "rule_then": MODE_WORDS.get(rule_then or "") if rule_then and rule_then != rule_now else None,
        "title": (song or {}).get("title") or sale.get("song_title") or sale.get("song_id"),
        "artists": credits.credit_names(credit),
        "tier": labels.TIERS.get((song or {}).get("tier") or sale.get("tier") or ""),
        "use_lines": use_lines(sale.get("use") or {}),
        "reasons": [r for r in sale.get("lead_reasons") or [] if isinstance(r, str)],
        "example": example_line(sale, song),
    }


@router.post("/api/assist/lead-brief/{sale_id}")
@answers
def assist_lead_brief(sale_id: str) -> dict:
    """A prepared summary of a request handed to the partnerships team (status lead). Nothing is sent."""
    started = time.monotonic()
    sale = _sale_or_404(sale_id)
    if sale.get("status") != "lead":
        status = labels.STATUSES.get(sale.get("status") or "", sale.get("status"))
        raise Fail(409, "not_a_lead", f"Rezumatul se pregătește doar pentru cererile mari, pregătite pentru echipa "
                                      f"de parteneriate. Cererea {sale['sale_id']} are starea: {status}.")
    prompt = assist.lead_prompt(lead_facts(sale))
    try:
        answer = assist.ask(assist.LEAD_SYSTEM, assist.LEAD_JSON_RULE, assist.LEAD_SCHEMA,
                            assist.content_text(prompt))
        brief = assist.parse_lead(answer["text"], assist.amounts_in(prompt))
    except assist.AssistUnavailable as exc:
        raise _unavailable(exc, INSTEAD_LEAD) from None
    return _done(started, {"brief": brief, "note": LEAD_NOTE})


# ------------------------------------------------------------------------------------------------- 4. the screen

def restricted_categories() -> list[dict]:
    """The categories the engine treats as restricted (songbrain.match.restricted_categories: alcohol, tobacco,
    betting, politics and whatever the catalogue holds back), in the form's order."""
    try:
        from songbrain.match import restricted_categories as engine_list  # lazy: the matcher is edited by others
        ids = set(engine_list()) | DEFAULT_RESTRICTED
    except Exception:  # noqa: BLE001 - the fixed list still applies
        ids = set(DEFAULT_RESTRICTED)
    return [c for c in _categories() if c["id"] in ids]


def sale_video(sale: dict) -> tuple[str | None, str | None]:
    """(the video's path relative to data/, None) or (None, "none" | "missing"). Only files under data/renders and
    data/clips count: the path comes from the phone and is never followed outside them."""
    raw = sale.get("video_path")
    if not isinstance(raw, str) or not raw.strip():
        return None, "none"
    base = data_dir().resolve()
    target = (base / raw.strip()).resolve()
    if not target.is_relative_to(base):
        return None, "none"
    rel = target.relative_to(base)
    if not rel.parts or rel.parts[0] not in VIDEO_FOLDERS:
        return None, "none"
    if not target.is_file():
        return None, "missing"
    return rel.as_posix(), None


@router.post("/api/assist/screen/{sale_id}")
@answers
def assist_screen(sale_id: str) -> dict:
    """A look at the request's montage or clip: what it shows, which restricted categories are visible, and whether
    the picture fits the declared category. Frames with a face (or a face check that could not run) are never
    sent: then 200 with "checked": false and the engine's note."""
    started = time.monotonic()
    sale = _sale_or_404(sale_id)
    rel, problem = sale_video(sale)
    if rel is None:
        message = (f"Montajul cererii {sale['sale_id']} nu mai există pe acest laptop." if problem == "missing"
                   else f"Cererea {sale['sale_id']} nu are un montaj sau un clip de verificat.")
        raise Fail(409, "no_video", message)
    category = sale.get("category") or "other"
    declared = {"id": category, "label": labels.category_label(category)}
    if assist.backend() is None:
        raise _unavailable(assist.AssistUnavailable("off"), INSTEAD_SCREEN)
    try:
        from songbrain.explain import clip_inputs  # the engine's frames and face guard
        _info, frames, note = clip_inputs(rel)
    except Exception:  # noqa: BLE001 - no frames could be taken: nothing is sent
        raise _unavailable(assist.AssistUnavailable("error"), INSTEAD_SCREEN) from None
    if not frames:
        return {"checked": False, "note": note, "summary": None, "seen_categories": [],
                "declared_category": declared, "fits_declared": None, "warning": None, "written_by": None,
                "elapsed_s": round(time.monotonic() - started, 2)}
    restricted = restricted_categories()
    try:
        answer = assist.ask(assist.SCREEN_SYSTEM, assist.SCREEN_JSON_RULE, assist.SCREEN_SCHEMA,
                            assist.screen_content(frames, declared, restricted))
        seen = assist.parse_screen(answer["text"], restricted)
    except assist.AssistUnavailable as exc:
        raise _unavailable(exc, INSTEAD_SCREEN) from None
    return _done(started, {"checked": True, "note": None, **seen, "declared_category": declared,
                           "warning": assist.screen_warning(seen["seen_categories"], declared)})


# -------------------------------------------------------------------------------------------------- 5. the edits

INSTEAD_EDITS = "Poți ajusta montajul de mână, din controalele de stil."
EDITS_NONE = ("Modelul nu a găsit o schimbare care să îmbunătățească montajul. Îl poți ajusta oricând de mână, din "
              "controalele de stil.")
CLIP_FOLDER = "clips"


class EditsIn(BaseModel):
    clip_path: Any = None
    song_id: Any = None
    account_id: Any = None
    category: Any = None
    target_length_s: Any = None
    current_style: Any = None
    words: Any = None  # the customer's own words: a title may use them (optional, at most 200 characters)


def clip_file(raw: Any) -> tuple[str | None, str]:
    """(the clip's path relative to data/, "") when it is a file under data/clips; else (None, why) with why "none",
    "outside" or "missing". The path comes from the phone and is never followed outside data/clips."""
    if not isinstance(raw, str) or not raw.strip():
        return None, "none"
    base = data_dir().resolve()
    target = (base / raw.strip()).resolve()
    if not target.is_relative_to(base):
        return None, "outside"
    rel = target.relative_to(base)
    if len(rel.parts) < 2 or rel.parts[0] != CLIP_FOLDER:
        return None, "outside"
    if not target.is_file():
        return None, "missing"
    return rel.as_posix(), ""


def _target_length(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value not in assist.TARGET_LENGTHS:
        raise Fail(422, "bad_request", "Lungimea montajului poate fi 15 sau 30 de secunde, sau nesetată.")
    return int(value)


@router.post("/api/assist/edits")
@answers
def assist_edits(body: EditsIn) -> dict:
    """Up to three style edits (pace, zoom, look, title, format) that would make the montage better. Frames go
    through the engine's face guard; without frames the model gets the clip's measurements only. Nothing is
    rendered or applied: the phone applies a chosen edit with the renderer's own controls."""
    started = time.monotonic()
    song_id = _text_field(body.song_id, 128, "Piesa nu este în catalog.", required="Alege piesa.")
    account_id = _text_field(body.account_id, 64, "Contul nu există.") or None
    category = _text_field(body.category, 64, "Categorie necunoscută.") or None
    words = _text_field(body.words, assist.EDITS_WORDS_MAX,
                        f"Cuvintele tale au cel mult {assist.EDITS_WORDS_MAX} de caractere. Scurtează-le.")
    target = _target_length(body.target_length_s)
    try:
        current = assist.check_style(body.current_style)
    except assist.StyleError as err:
        raise Fail(422, "bad_request", str(err)) from None
    if category is not None and category not in labels.CATEGORIES:
        raise Fail(422, "bad_request", f"Categorie necunoscută: {_short(category)}.")
    song = get_song(song_id)
    if song is None:
        raise Fail(404, "unknown_song", f"Piesa {_short(song_id)} nu este în catalog.")
    account = None
    if account_id is not None:
        account = find_account(account_id)
        if account is None:
            raise Fail(404, "unknown_account", f"Contul „{_short(account_id)}” nu există. Alege un cont din listă.")
    rel, why = clip_file(body.clip_path)
    if rel is None:
        message = {"none": "Alege clipul montajului.",
                   "missing": "Clipul nu mai există pe acest laptop. Încarcă-l din nou."}.get(
            why, "Clipul trebuie să fie unul încărcat în aplicație.")
        raise Fail(409, "no_clip", message)
    if assist.backend() is None:
        raise _unavailable(assist.AssistUnavailable("off"), INSTEAD_EDITS)
    try:
        from songbrain.explain import clip_inputs  # the engine's measurements, frames and face guard
        measured, frames, note = clip_inputs(rel)
    except Exception:  # noqa: BLE001 - nothing could be read from the clip: nothing is sent
        raise _unavailable(assist.AssistUnavailable("error"), INSTEAD_EDITS) from None
    current_title = (current.get("title") or {}).get("text")
    allowed = assist.title_words(account["name"] if account else None, words, current_title)
    facts = {"clip": measured, "target_length_s": target, "title": song.get("title"), "artist": song.get("artist"),
             "tempo_bpm": song.get("tempo_bpm"),
             "moods": list(song.get("moods") or (song.get("tags") or {}).get("moods") or []),
             "brand": account["name"] if account else None,
             "brand_kind": (account.get("kind_label") or labels.kind_label(account["customer_kind"])) if account
             else None,
             "category_label": labels.category_label(category) if category else None,
             "current_style": current, "words": words or None, "title_allowed": bool(allowed)}
    try:
        answer = assist.ask(assist.EDITS_SYSTEM, assist.EDITS_JSON_RULE, assist.EDITS_SCHEMA,
                            assist.edits_content(frames, facts))
        edits = assist.parse_edits(answer["text"], current, allowed)
    except assist.AssistUnavailable as exc:
        raise _unavailable(exc, INSTEAD_EDITS) from None
    return _done(started, {"edits": edits, "frames_used": bool(frames), "note": None if frames else note,
                           "message": None if edits else EDITS_NONE})
