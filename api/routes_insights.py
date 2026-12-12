"""Insights for the label console: requests by industry, today's counters, the console seen as one artist.
Read-only. `main.py` includes `router` (no prefix). Notes for the UI: docs/api-notes/insights.md."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from api.commerce import insights, labels

router = APIRouter(tags=["insights"])


@router.get("/api/insights/demand")
def demand(include_seed: bool = Query(False)) -> dict:
    """Requests by category; each row also names its category's group ("group", null for `other` or an old id)."""
    out = insights.demand(include_seed=include_seed)
    for row in out.get("categories") or []:
        row["group"] = labels.category_group(row.get("id"))
    return out


@router.get("/api/insights/today")
def today(include_seed: bool = Query(False), since: str | None = None, artist: str | None = None) -> dict:
    """Today's counters; `artist` keeps the requests for songs credited to that artist (whole names)."""
    start = None
    if since is not None and since.strip():
        try:
            start = insights.parse_since(since)
        except insights.BadSince as err:
            raise HTTPException(422, detail={"error": "bad_request", "message": str(err)}) from None
    return insights.today(include_seed=include_seed, since=start, artist=artist)


@router.get("/api/insights/artists")
def artists(include_seed: bool = Query(True)) -> list[dict]:
    return insights.artists(include_seed=include_seed)


@router.get("/api/insights/artists/{artist:path}")
def artist(artist: str, include_seed: bool = Query(True)) -> dict:
    found = insights.artist_detail(artist, include_seed=include_seed)
    if found is None:
        raise HTTPException(404, detail={"error": "unknown_artist",
                                         "message": f"Artistul {artist.strip()} nu are piese în catalog."})
    return found
