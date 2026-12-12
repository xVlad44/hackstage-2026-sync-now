"""Artist credits. A song's credit can name several artists ("Ana Exemplu x Ion Exemplu", "Ana Exemplu feat. Ion
Exemplu", "Ana Exemplu & Ion Exemplu", "Ana Exemplu, Ion Exemplu"). Every filter by artist in the engine (a rule
write, a brand list, a request, an insight) goes through `credit_matches`: whole names inside the credit, compared
without case and diacritics, never substrings ("Ana" does not match "Diana" or "Anastasia").

The separators are the ones the console's artist view splits on (web/src/console/data.ts, CREDIT_SPLIT), so the
engine and the console agree on who is credited."""
from __future__ import annotations

import re
import unicodedata

# " x ", " feat. ", " ft. ", " featuring ", " & ", " și ", " vs. ", and commas.
CREDIT_SPLIT = re.compile(r"\s+(?:x|feat\.?|ft\.?|featuring|&|și|si|vs\.?)\s+|\s*,\s*", re.IGNORECASE)


def name_key(name: str | None) -> str:
    """Casefold, strip diacritics, collapse whitespace: "  ȘERBAN   Probă " and "serban proba" are one name."""
    decomposed = unicodedata.normalize("NFKD", name or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


def credit_names(credit: str | None) -> list[str]:
    """The names in a credit, as written (spaces collapsed), in order, each once."""
    out: list[str] = []
    seen: set[str] = set()
    for part in CREDIT_SPLIT.split(" ".join((credit or "").split())):
        part = part.strip()
        key = name_key(part)
        if key and key not in seen:
            seen.add(key)
            out.append(part)
    return out


def _keys(text: str | None) -> set[str]:
    return {name_key(n) for n in credit_names(text)}


def credit_matches(name: str | None, credit: str | None) -> bool:
    """True when every name in `name` is a whole name in `credit`. "Ana Exemplu" matches "Ana Exemplu & Ion
    Exemplu"; the whole credit matches itself; "Ana" matches neither "Diana" nor "Anastasia". An empty name matches
    nothing (callers treat "no artist" as "every song" themselves)."""
    wanted = _keys(name)
    return bool(wanted) and wanted <= _keys(credit)


def display_name(name: str, credits: list[str]) -> str:
    """How to show the artist that `name` found: the whole credit when it is the whole credit, else that name as
    the first matching credit writes it, else `name` cleaned."""
    key = name_key(name)
    for credit in credits:
        if name_key(credit) == key:
            return " ".join(credit.split())
    wanted = _keys(name)
    if len(wanted) == 1:
        for credit in credits:
            for part in credit_names(credit):
                if name_key(part) in wanted:
                    return part
    return " ".join((name or "").split())
