"""Put the demo's sales back to the rehearsed start: back up data/sales.db, clear the sales and their trail, seed the
console's example rows again.

    .venv/bin/python tools/demo_reset.py --dry-run        say what it would do, change nothing
    .venv/bin/python tools/demo_reset.py --yes            back up, clear the sales, seed again
    .venv/bin/python tools/demo_reset.py --rules --yes    also clear rule overrides, artist prices and every brand
                                                          row, then put back the brand row the seed needs

The backup is data/backups/sales-<YYYYmmdd-HHMMSS>.db (a consistent copy made through SQLite, safe while the server
runs). The last draft number is kept, so numbers never repeat and a QR code scanned before the reset never opens
another brand's draft. Without --rules the brand list stays as it is, and the brand rows of the "Casă de pariuri"
account are named at the end (a row left from a rehearsal changes what its scenes show). The data folder is
$SYNC_NOW_DATA, else <repo>/data. Nothing leaves this machine.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import accounts  # noqa: E402
from api.commerce import controls, seed, store  # noqa: E402
from common.paths import data_dir  # noqa: E402


def backup_path(now: datetime | None = None) -> Path:
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    path = data_dir() / "backups" / f"sales-{stamp}.db"
    n = 1
    while path.exists():  # two resets in the same second keep both copies
        n += 1
        path = path.with_name(f"sales-{stamp}-{n}.db")
    return path


def backup(dest: Path) -> None:
    """A consistent copy of sales.db through SQLite's backup API (the server may be writing)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{store.db_path()}?mode=ro", uri=True, timeout=15)
    try:
        out = sqlite3.connect(dest)
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()


def _counts() -> dict:
    with store._connect() as conn:
        return {"sales": conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0],
                "events": conn.execute("SELECT COUNT(*) FROM sale_events").fetchone()[0],
                "rule_overrides": conn.execute("SELECT COUNT(*) FROM rule_overrides").fetchone()[0],
                "price_overrides": conn.execute("SELECT COUNT(*) FROM price_overrides").fetchone()[0],
                "brands": conn.execute("SELECT COUNT(*) FROM brands").fetchone()[0]}


def scene_brand_notes() -> list[str]:
    """The brand rows of the accounts the rehearsed scenes run as, other than the seed's own row: a row left from a
    rehearsal makes the first betting request pass or be refused instead of waiting."""
    scene_accounts = {s["account_id"] for s in accounts.DEFAULT_SCENES if s.get("needs_no_brand_entry")
                      or s.get("needs_validated_brand")}
    out = []
    for row in controls.list_brands():
        if not row.get("legacy") and row["account_id"] in scene_accounts:
            state = "validat" if row["status"] == "approved" else "blocat"
            out.append(f"brand row left: {row['brand']} {state} pentru piesele lui {row['artist']} "
                       f"(use --rules to clear it)")
    return out


def drop_blank_waiting() -> list[str]:
    """Remove the seeded requests that wait for approval and have no montage, with their trail. The consoles show
    such a request as a card with an empty clip frame (Vlad, 12 Dec 19:42: "this is blank"). The seed itself is
    unchanged; only the reset drops them."""
    import json
    import sqlite3

    gone: list[str] = []
    conn = sqlite3.connect(store.db_path(), timeout=15)
    try:
        rows = conn.execute("SELECT sale_id, data FROM sales WHERE status = 'pending_approval'").fetchall()
        for sale_id, data in rows:
            try:
                d = json.loads(data or "{}")
            except ValueError:
                continue
            if d.get("seed") and not d.get("video_path"):
                conn.execute("DELETE FROM sale_events WHERE sale_id = ?", (sale_id,))
                conn.execute("DELETE FROM sales WHERE sale_id = ?", (sale_id,))
                gone.append(sale_id)
        conn.commit()
    finally:
        conn.close()
    return gone


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tools/demo_reset.py", description=__doc__.splitlines()[0])
    ap.add_argument("--yes", action="store_true", help="really do it (required unless --dry-run)")
    ap.add_argument("--dry-run", action="store_true", help="print what would happen, change nothing")
    ap.add_argument("--rules", action="store_true",
                    help="also clear rule overrides, artist prices and brands, then put back what the seed needs")
    args = ap.parse_args(argv)

    db = store.db_path()
    exists = db.is_file()
    dest = backup_path()
    before = _counts() if exists else None
    if not args.dry_run and not args.yes:
        print("Refusing to reset without --yes (try --dry-run to see what it would do).", file=sys.stderr)
        return 2

    prefix = "[dry run] would " if args.dry_run else ""
    print(f"Data folder: {data_dir()}")
    if exists:
        print(f"{prefix}back up {db} -> {dest}")
        print(f"{prefix}clear {before['sales']} sales and {before['events']} trail events")
    else:
        print(f"No {db.name} yet: nothing to back up or clear.")
    if args.rules:
        if exists:
            print(f"{prefix}clear {before['rule_overrides']} rule overrides, {before['price_overrides']} artist "
                  f"prices and {before['brands']} brand entries")
        print(f"{prefix}put back the brand row the seed needs")
    print(f"{prefix}seed the example sales again")
    if args.dry_run:
        if exists and not args.rules:
            for line in scene_brand_notes():
                print(f"note: {line}")
        return 0

    if exists:
        backup(dest)
        print(f"Backed up to {dest}")
    last = store.last_licence_number() if exists else 0
    store.reset()
    print(f"Cleared the sales and their trail (the next draft number stays after {last}).")
    if args.rules:
        controls.reset_controls()
        print("Cleared rule overrides, artist prices and brands.")
    made = seed.seed(force=True)
    for s in made:
        print(f"seeded {s['sale_id']}  {s['status']:<16} {s['licence_id'] or '-':<14} "
              f"{s['price']['amount']:>5} EUR (example)  {s['customer_name']} / {s['song_id']}")
    for sale_id in drop_blank_waiting():
        print(f"removed {sale_id}: a waiting request with no montage shows as an empty card in both consoles; "
              "run the betting scene for a waiting request with its montage")
    if not args.rules:
        for line in scene_brand_notes():
            print(f"note: {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
