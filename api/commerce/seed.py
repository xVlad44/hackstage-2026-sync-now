"""Example sales so the console is not empty. Fictional brand names only.

    python -m api.commerce.seed           # writes five example sales when the table is empty
    python -m api.commerce.seed --force   # writes them even when sales exist
    python -m api.commerce.seed --reset   # clears the sales table and stops
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from . import store
from .catalogue import load_catalogue

# (minutes ago, customer kind, brand, category, song preference, use)
EXAMPLES = [
    (42, "festival_sponsor", "Cafeneaua Boabe Lente", "coffee", "hit",
     {"platforms": ["tiktok", "instagram"], "paid": False, "territory": "RO", "videos": 1, "months": 12}),
    (31, "creator_brand_deal", "Atelierul Fir Verde", "fashion", "new_release",
     {"platforms": ["instagram"], "paid": False, "territory": "RO", "videos": 2, "months": 3, "mode": "promo"}),
    (23, "agency", "Agenția Pătrat Mov", "food", "hit",
     {"platforms": ["tiktok", "instagram", "youtube_shorts"], "paid": True, "territory": "CEE", "videos": 3,
      "months": 6}),
    (14, "festival_sponsor", "Miza Rapidă Demo", "betting", "hit",
     {"platforms": ["tiktok"], "paid": True, "territory": "RO", "videos": 1, "months": 3}),
    (6, "creator_brand_deal", "Sala Puls Nouă", "fitness", "catalogue",
     {"platforms": ["tiktok"], "paid": False, "territory": "RO", "videos": 1, "months": 1}),
]


def _pick(songs: list[dict], tier: str, refusing: str | None = None) -> dict:
    for s in songs:
        if s["tier"] == tier and (refusing is None or refusing in s["rules"]["refused_categories"]):
            return s
    return songs[0]


def seed(force: bool = False) -> list[dict]:
    if store.count() and not force:
        return []
    songs = load_catalogue()
    if not songs:
        raise SystemExit("catalogue.json has no songs; nothing to seed.")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    made = []
    for minutes, kind, name, category, tier, use in EXAMPLES:
        song = _pick(songs, tier, refusing=category if category == "betting" else None)
        created = (now - timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")
        made.append(store.create_sale(customer_kind=kind, customer_name=name, category=category, song=song,
                                      use=use, created_at=created))
    return made


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m api.commerce.seed", description=__doc__.splitlines()[0])
    ap.add_argument("--reset", action="store_true", help="clear the sales table and stop")
    ap.add_argument("--force", action="store_true", help="seed even when sales already exist")
    args = ap.parse_args(argv)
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
