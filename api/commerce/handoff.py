"""The hand-off policy: which requests get no instant draft and are prepared for the label's partnerships team.

One declared table of named triggers (TRIGGERS: id, Romanian label, limit, the test, the reason line), with a
`version`, evaluated by one function (`evaluate`) that both the quote and the sale call, and shown read-only in
GET /api/options (`handoff_policy`, `paid_budgets`) so no screen hard-codes a limit.

The pattern follows established music-licensing services: they cap the use (paid media spend, territory, how
many videos, the artist in the ad) rather than the licence price, and send anything above the cap to a person.
Every limit here is an example for the demo ("limită exemplu"), not a label's real policy. `amount_ceiling`
comes last: it is a guard on what a self-service draft may carry, not the main rule.

Limits can be changed without code in data/handoff_policy.json, read on every call:

    {"limits": {"amount_ceiling": 3000, "paid_budget_over_limit": 1000, "videos_over_max": 5}}

A file that cannot be used is ignored (the defaults apply) and `problems` says why. Nothing is ever sent to
anyone: the wording is always "pregătită", never "trimisă"."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from common.paths import data_dir

from . import labels

POLICY_VERSION = "2026-12-12.2"
POLICY_FILE = "handoff_policy.json"
TEAM_LABEL = "echipa de parteneriate a casei de discuri"
NOTE = "prag exemplu"
POLICY_NOTE = ("Limite exemplu pentru demo. Ca la serviciile de licențiere existente, limitele privesc folosirea "
               "(bugetul de promovare, teritoriul, numărul de clipuri, artistul în reclamă); plafonul de preț de "
               "la final doar păzește ce poate purta un draft emis pe loc.")

# Paid media budget tiers: (id, label, the lowest amount in the tier, EUR). The first is the default.
BUDGET_TIERS: list[tuple[str, str, int]] = [
    ("under_1000", "Până la 1.000 EUR", 0),
    ("1000_5000", "1.000–5.000 EUR", 1000),
    ("over_5000", "Peste 5.000 EUR", 5000),
]
BUDGET_IDS = tuple(t[0] for t in BUDGET_TIERS)
DEFAULT_BUDGET = BUDGET_IDS[0]


def _eur(amount: int) -> str:
    return f"{amount:,}".replace(",", ".") + " EUR"


def budget_floor(budget_id: str | None) -> int:
    return next((t[2] for t in BUDGET_TIERS if t[0] == budget_id), 0)


def budget_label(budget_id: str | None) -> str | None:
    return next((t[1] for t in BUDGET_TIERS if t[0] == budget_id), None)


@dataclass(frozen=True)
class Context:
    """What a trigger looks at: the normalised use and the standard price (after the artist's price, before any
    launch offer), or None when no price is known (then the price trigger does not apply)."""
    use: dict
    standard: int | None


@dataclass(frozen=True)
class Trigger:
    id: str
    label: str
    limit: int | None
    unit: str | None
    test: Callable[[Context, Any], bool]
    reason: Callable[[Context, Any], str]
    allowed_limits: tuple[int, ...] | None = None  # when only some values make sense (the budget tiers)


TRIGGERS: tuple[Trigger, ...] = (
    Trigger("territory_worldwide", "Folosire în toată lumea", None, None,
            lambda c, lim: c.use.get("territory") == "worldwide",
            lambda c, lim: "Folosire în toată lumea"),
    Trigger("paid_budget_over_limit", "Buget de promovare peste limită", 5000, "EUR",
            lambda c, lim: bool(c.use.get("paid")) and budget_floor(c.use.get("paid_budget")) >= lim,
            lambda c, lim: f"Buget de promovare peste {_eur(lim)} (limită exemplu)",
            allowed_limits=tuple(t[2] for t in BUDGET_TIERS[1:])),
    Trigger("videos_over_max", "Mai multe clipuri decât într-o cerere directă", 5, "clipuri",
            lambda c, lim: int(c.use.get("videos") or 1) > lim,
            lambda c, lim: f"{labels.count_ro(int(c.use['videos']), 'clip', 'clipuri')}, peste maximul de {lim} "
                           f"pentru o cerere directă"),
    Trigger("artist_appears", "Artistul apare în reclamă", None, None,
            lambda c, lim: bool(c.use.get("artist_appears")),
            lambda c, lim: "Artistul apare în campanie"),
    Trigger("amount_ceiling", "Preț standard peste limită", 2000, "EUR",
            lambda c, lim: c.standard is not None and c.standard > lim,
            lambda c, lim: f"Prețul standard trece de {_eur(lim)} (limită exemplu)"),
)
BY_ID = {t.id: t for t in TRIGGERS}


class PolicyProblem(ValueError):
    """A policy file that cannot be used. The message is plain Romanian, for the team."""


def _limits_from(data: Any) -> dict[str, int]:
    if not isinstance(data, dict) or not isinstance(data.get("limits"), dict):
        raise PolicyProblem("trebuie să fie un obiect cu „limits”")
    out = {}
    for key, value in data["limits"].items():
        trigger = BY_ID.get(key)
        if trigger is None:
            raise PolicyProblem(f"regula „{key}” nu există; reguli: {', '.join(BY_ID)}")
        if trigger.limit is None:
            raise PolicyProblem(f"regula „{key}” nu are o limită")
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise PolicyProblem(f"limita pentru „{key}” trebuie să fie un număr întreg pozitiv")
        if trigger.allowed_limits and value not in trigger.allowed_limits:
            allowed = ", ".join(_eur(v) for v in trigger.allowed_limits)
            raise PolicyProblem(f"limita pentru „{key}” trebuie să fie una dintre: {allowed}")
        out[key] = value
    return out


def load_policy() -> dict:
    """{"version", "source": "file" | "defaults", "problems": [str], "limits": {id: limit}}."""
    limits = {t.id: t.limit for t in TRIGGERS}
    path = data_dir() / POLICY_FILE
    if not path.exists():
        return {"version": POLICY_VERSION, "source": "defaults", "problems": [], "limits": limits}
    try:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            raise PolicyProblem(f"nu poate fi citit ({type(exc).__name__})") from exc
        except ValueError as exc:
            raise PolicyProblem("nu e JSON valid") from exc
        limits.update(_limits_from(data))
    except PolicyProblem as exc:
        line = f"Fișierul data/{POLICY_FILE} nu poate fi folosit: {exc}. Se folosesc limitele implicite."
        return {"version": POLICY_VERSION, "source": "defaults", "problems": [line],
                "limits": {t.id: t.limit for t in TRIGGERS}}
    return {"version": f"{POLICY_VERSION}+local", "source": "file", "problems": [], "limits": limits}


def limit(trigger_id: str, policy: dict | None = None) -> int | None:
    return (policy or load_policy())["limits"].get(trigger_id)


def public(policy: dict | None = None) -> dict:
    """The read-only view for GET /api/options (`handoff_policy`)."""
    policy = policy or load_policy()
    return {"version": policy["version"], "note": NOTE, "notes": POLICY_NOTE, "team": TEAM_LABEL,
            "source": policy["source"], "problems": policy["problems"],
            "triggers": [{"id": t.id, "label": t.label, "limit": policy["limits"][t.id], "unit": t.unit}
                         for t in TRIGGERS]}


def paid_budgets() -> list[dict]:
    return [{"id": i, "label": label} for i, label, _ in BUDGET_TIERS]


def evaluate(use: dict, standard: int | None = None, policy: dict | None = None) -> dict:
    """The one evaluation: {"required", "reasons", "reason_ids", "policy_version", "note", "team"}. `use` is a
    normalised use (pricing.normalise_use); `standard` the standard price, or None when not known."""
    policy = policy or load_policy()
    ctx = Context(use=use, standard=standard)
    hits = [(t.id, t.reason(ctx, policy["limits"][t.id])) for t in TRIGGERS if t.test(ctx, policy["limits"][t.id])]
    return {"required": bool(hits), "reasons": [line for _, line in hits], "reason_ids": [i for i, _ in hits],
            "policy_version": policy["version"], "note": NOTE, "team": TEAM_LABEL}
