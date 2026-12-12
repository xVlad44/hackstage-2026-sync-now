"""Example sales so the console is not empty. Fictional brand names only.

    python -m api.commerce.seed                 # writes the example sales when the table is empty
    python -m api.commerce.seed --force         # writes them even when sales exist
    python -m api.commerce.seed --reset         # clears the sales table and stops
    python -m api.commerce.seed --reset-rules   # clears the console's rule overrides and brands, and stops

Every example goes through store.create_sale, the same pricing, rules and hand-off as a real request (a paid
worldwide request becomes a lead, an industry set to "doar cu acord" waits), and no example is ever a 0 EUR draft:
the examples are checked before anything is written. Besides the sales the rules decide at once (issued, and one
refused in a category set to "niciodată"), it validates the festival account for the songs of one artist (its
request in a category set to "doar cu acord" goes through) and leaves one request waiting for the artist's
agreement, so the console has a queue to show. It never writes a brand row for the betting account: the
"Casă de pariuri" scenes need it without one. Every row it writes carries "seed": true.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from . import clearance, controls, credits, pricing, store
from .catalogue import load_catalogue

# The account the seed validates for the songs of one artist (api/accounts.py). Not the betting account: its
# scenes need it with no brand row.
VALIDATED_ACCOUNT_ID = "festival_exemplu"
VALIDATED_BRAND = "Festival Exemplu"

# (minutes ago, customer kind, brand, category, song preference, the mode the example needs, use, account id or
# None for a typed name)
EXAMPLES = [
    (42, "festival_sponsor", "Cafeneaua Boabe Lente", "coffee", "hit", None,
     {"platforms": ["tiktok", "instagram"], "paid": False, "territory": "RO", "videos": 1, "months": 12}, None),
    # the launch offer on a new release, paid: -75%, never free
    (31, "creator_brand_deal", "Atelierul Fir Verde", "fashion", "new_release", None,
     {"platforms": ["instagram"], "paid": True, "territory": "RO", "videos": 2, "months": 3, "mode": "promo"},
     None),
    (23, "agency", "Agenția Pătrat Mov", "food", "hit", None,
     {"platforms": ["tiktok", "instagram", "youtube_shorts"], "paid": True, "territory": "CEE", "videos": 3,
      "months": 6}, None),
    # refused at once: the category is set to "niciodată"
    (18, "local_brand", "Campania Vocea Demo", "politics", "hit", controls.REFUSED,
     {"platforms": ["facebook"], "paid": True, "territory": "RO", "videos": 1, "months": 1}, None),
    (6, "creator_brand_deal", "Sala Puls Nouă", "fitness", "catalogue", None,
     {"platforms": ["tiktok"], "paid": False, "territory": "RO", "videos": 1, "months": 1}, None),
    # a validated account in a category set to "doar cu acord": issued at once
    (4, "festival_sponsor", VALIDATED_BRAND, "alcohol", "hit", controls.APPROVAL,
     {"platforms": ["instagram"], "paid": False, "territory": "RO", "videos": 1, "months": 6},
     VALIDATED_ACCOUNT_ID),
    # waits in the console's queue for the artist's agreement
    (2, "festival_sponsor", "Miza Rapidă Demo", "betting", "hit", controls.APPROVAL,
     {"platforms": ["tiktok"], "paid": True, "territory": "RO", "videos": 1, "months": 3}, None),
]

# Example platform accounts (fictional handles) on two of the issued drafts, so the console's platform checklist has
# something to show; on the first, the label has marked one step done (clearance.py). Nothing is sent anywhere.
EXAMPLE_ACCOUNTS: dict[str, dict[str, str]] = {
    "Cafeneaua Boabe Lente": {"instagram": "@cafeneauaboabelente", "tiktok": "@cafeneauaboabelente"},
    "Atelierul Fir Verde": {"instagram": "@atelierulfirverde"},
}
EXAMPLE_DONE: dict[str, str] = {"Cafeneaua Boabe Lente": "instagram"}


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


def _account(account_id: str | None) -> dict | None:
    if account_id is None:
        return None
    from api import accounts  # the demo accounts; the defaults when data/accounts.json does not have this one
    found = accounts.find_account(account_id)
    if found is None:
        row = next(r for r in accounts.DEFAULT_ACCOUNTS if r[0] == account_id)
        found = accounts.make_account(*row)
    return found


def plan(songs: list[dict]) -> list[dict]:
    """The examples as they will be written: song, use and account, each checked like a real request first. The
    launch offer is used only where the song allows it (else the standard price), and an example that would be a
    0 EUR draft stops the seed before anything is written."""
    out = []
    for minutes, kind, name, category, tier, mode, use, account_id in EXAMPLES:
        song = _pick(songs, tier, category, mode)
        use = dict(use)
        if use.get("mode") == "promo" and song["tier"] not in pricing.PROMO_TIERS:
            use["mode"] = "standard"
        account = _account(account_id)
        q = pricing.quote(account["customer_kind"] if account else kind, song, use)
        if q["priced"] and q["amount"] <= 0:
            raise ValueError(f"The example {name} would be a 0 EUR draft.")
        out.append({"minutes": minutes, "kind": kind, "name": name, "category": category, "song": song,
                    "use": use, "account": account})
    return out


def seed(force: bool = False) -> list[dict]:
    if store.count() and not force:
        return []
    songs = load_catalogue()
    if not songs:
        raise SystemExit("catalogue.json has no songs; nothing to seed.")
    rows = plan(songs)
    validated = _account(VALIDATED_ACCOUNT_ID)
    for r in rows:  # the row for the first credited artist of the validated example's song
        if r["account"] and r["account"]["account_id"] == VALIDATED_ACCOUNT_ID:
            names = credits.credit_names(r["song"].get("artist"))
            if names:
                controls.set_brand_row(validated["account_id"], validated["name"], names[0], controls.APPROVED,
                                       by="label")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    made = []
    for r in rows:
        created = (now - timedelta(minutes=r["minutes"])).isoformat().replace("+00:00", "Z")
        made.append(store.create_sale(customer_kind=r["kind"], customer_name=r["name"], category=r["category"],
                                      song=r["song"], use=r["use"], created_at=created, seed=True,
                                      account=r["account"], accounts=EXAMPLE_ACCOUNTS.get(r["name"])))
    for i, sale in enumerate(made):  # the label's example mark, on an issued draft only
        platform = EXAMPLE_DONE.get(sale["customer_name"])
        if platform and sale["status"] == "draft_issued" and (sale.get("accounts") or {}).get(platform):
            made[i] = clearance.mark(sale["sale_id"], platform, clearance.DONE)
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
