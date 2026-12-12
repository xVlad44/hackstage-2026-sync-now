"""Example sales so the console is not empty. Fictional brand names only.

    python -m api.commerce.seed                 # writes the example sales when the table is empty
    python -m api.commerce.seed --force         # writes them even when sales exist
    python -m api.commerce.seed --reset         # clears the sales table and stops
    python -m api.commerce.seed --reset-rules   # clears the console's rule overrides and brands, and stops

Besides the sales the rules decide at once (issued, and one refused in an industry set to "niciodată"), it
validates one fictional brand (its request in an industry set to "doar cu acord" goes through) and leaves one
request waiting for the artist's agreement, so the console has a queue to show. Every row it writes carries
"seed": true.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from . import controls, store
from .catalogue import load_catalogue

VALIDATED_BRAND = "Crama Vie Imaginară"

# (minutes ago, customer kind, brand, category, song preference, the mode the example needs, use)
EXAMPLES = [
    (42, "festival_sponsor", "Cafeneaua Boabe Lente", "coffee", "hit", None,
     {"platforms": ["tiktok", "instagram"], "paid": False, "territory": "RO", "videos": 1, "months": 12}),
    (31, "creator_brand_deal", "Atelierul Fir Verde", "fashion", "new_release", None,
     {"platforms": ["instagram"], "paid": False, "territory": "RO", "videos": 2, "months": 3, "mode": "promo"}),
    (23, "agency", "Agenția Pătrat Mov", "food", "hit", None,
     {"platforms": ["tiktok", "instagram", "youtube_shorts"], "paid": True, "territory": "CEE", "videos": 3,
      "months": 6}),
    # refused at once: the industry is set to "niciodată"
    (18, "local_brand", "Campania Vocea Demo", "politics", "hit", controls.REFUSED,
     {"platforms": ["facebook"], "paid": True, "territory": "RO", "videos": 1, "months": 1}),
    (6, "creator_brand_deal", "Sala Puls Nouă", "fitness", "catalogue", None,
     {"platforms": ["tiktok"], "paid": False, "territory": "RO", "videos": 1, "months": 1}),
    # a validated brand in an industry set to "doar cu acord": issued at once
    (4, "local_brand", VALIDATED_BRAND, "alcohol", "hit", controls.APPROVAL,
     {"platforms": ["instagram"], "paid": False, "territory": "RO", "videos": 1, "months": 6}),
    # waits in the console's queue for the artist's agreement
    (2, "festival_sponsor", "Miza Rapidă Demo", "betting", "hit", controls.APPROVAL,
     {"platforms": ["tiktok"], "paid": True, "territory": "RO", "videos": 1, "months": 3}),
]


def _pick(songs: list[dict], tier: str, category: str, mode: str | None) -> dict:
    """A song of that tier where the category has the mode the example needs (a clear song for "doar cu acord",
    so the request reaches that step); any song of the tier when no mode is needed."""
    def ok(s: dict) -> bool:
        if mode is None:
            return True
        if mode == controls.APPROVAL and s["rights"] != "clear":
            return False
        return s["rules"]["categories"].get(category) == mode

    for s in songs:
        if s["tier"] == tier and ok(s):
            return s
    return next((s for s in songs if ok(s)), next((s for s in songs if s["tier"] == tier), songs[0]))


def seed(force: bool = False) -> list[dict]:
    if store.count() and not force:
        return []
    songs = load_catalogue()
    if not songs:
        raise SystemExit("catalogue.json has no songs; nothing to seed.")
    controls.set_brand(VALIDATED_BRAND, controls.APPROVED, controls.SCOPE_ALL)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    made = []
    for minutes, kind, name, category, tier, mode, use in EXAMPLES:
        song = _pick(songs, tier, category, mode)
        created = (now - timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")
        made.append(store.create_sale(customer_kind=kind, customer_name=name, category=category, song=song,
                                      use=use, created_at=created, seed=True))
    return made


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m api.commerce.seed", description=__doc__.splitlines()[0])
    ap.add_argument("--reset", action="store_true", help="clear the sales table and stop")
    ap.add_argument("--force", action="store_true", help="seed even when sales already exist")
    ap.add_argument("--reset-rules", action="store_true", help="clear the rule overrides and brands, and stop")
    args = ap.parse_args(argv)
    if args.reset_rules:
        controls.reset_controls()
        print(f"Cleared rule overrides and brands in {store.db_path()}")
        return 0
    if args.reset:
        store.reset()
        print(f"Cleared all sales in {store.db_path()}")
        return 0
    made = seed(force=args.force)
    if not made:
        print(f"{store.count()} sales already in {store.db_path()}; nothing written (use --force or --reset).")
        return 0
    for s in made:
        print(f"{s['sale_id']}  {s['status']:<16} {s['licence_id'] or '-':<14} {s['price']['amount']:>5} EUR (example)"
              f"  {s['customer_name']} / {s['song_id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
