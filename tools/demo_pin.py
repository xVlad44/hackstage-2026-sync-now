"""Pin a rehearsed pick so the server replays it for that exact scenario (docs/demo-pins.md).

    .venv/bin/python tools/demo_pin.py recent [n]                 the last n picks in data/logs/match.jsonl (10)
    .venv/bin/python tools/demo_pin.py pin <number> [--label ".."] pin that log line
    .venv/bin/python tools/demo_pin.py list                       the pins
    .venv/bin/python tools/demo_pin.py unpin <key> | --all        remove one pin, or all
    .venv/bin/python tools/demo_pin.py check                      clips and songs of every pin still good?

The data folder is $SYNC_NOW_DATA, else <repo>/data. The server reads new pins without a restart.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import pins  # noqa: E402
from common.paths import data_dir, to_abs  # noqa: E402


def log_path() -> Path:
    return data_dir() / "logs" / "match.jsonl"


def read_log() -> list[tuple[int, dict | None]]:
    """(line number from 1, parsed line or None when unreadable) for every line of the match log."""
    path = log_path()
    if not path.is_file():
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for n, raw in enumerate(fh, 1):
            try:
                line = json.loads(raw)
            except ValueError:
                line = None
            out.append((n, line if isinstance(line, dict) else None))
    return out


def _clip_name(clip_path: str | None) -> str:
    return Path(clip_path).name if clip_path else "-"


def _songs(cands: list) -> str:
    parts = []
    for i, c in enumerate(cands or [], 1):
        if isinstance(c, dict):
            score = c.get("score")
            parts.append(f"{i}. {c.get('song_id')} {score:.2f}" if isinstance(score, (int, float))
                         else f"{i}. {c.get('song_id')}")
    return "   ".join(parts) or "(no songs)"


def _brief(text: str | None) -> str:
    return json.dumps(text, ensure_ascii=False) if text else "(no brief)"


def cmd_recent(n: int) -> int:
    lines = read_log()
    if not lines:
        print(f"no picks logged yet ({log_path()})")
        return 0
    for num, line in lines[-max(1, n):]:
        if line is None:
            print(f"{num:>4}  (unreadable line)")
            continue
        who = line.get("picked_by") or "?"
        if who == "pin":
            who = f"pin {line.get('pin_key')}"
        print(f"{num:>4}  {line.get('at')}  picked by {who}  brief {_brief(line.get('brief'))}")
        print(f"      clip {_clip_name(line.get('clip_path'))}  category sent {line.get('category_sent') or '-'}"
              f", used {line.get('category_used') or '-'}")
        print(f"      {_songs(line.get('candidates'))}")
    return 0


def cmd_pin(number: int, label: str) -> int:
    found = dict(read_log()).get(number)
    if found is None:
        print(f"no readable line {number} in {log_path()}; see `recent`", file=sys.stderr)
        return 1
    try:
        pin = pins.from_log_line(found, label=label, line_no=number)
    except ValueError as exc:
        print(f"cannot pin line {number}: {exc}", file=sys.stderr)
        return 1
    replaced = (pins.pins_dir() / f"{pin['key']}.json").is_file()
    pins.save(pin)
    print(f"{'replaced' if replaced else 'pinned'} {pin['key']}  {pin['label'] or ''}".rstrip())
    print(f"      brief {_brief(pin['brief'])}  clip {_clip_name(pin['clip_path'])}"
          f"  category sent {pin['category_sent'] or '-'}")
    print(f"      {_songs(pin['candidates'])}")
    if found.get("picked_by") != "model":
        print(f"      note: this line was picked by {found.get('picked_by')}, not by the model")
    return 0


def cmd_list() -> int:
    all_pins = pins.load_all()
    if not all_pins:
        print(f"no pins in {pins.pins_dir()}")
        return 0
    for key, pin in sorted(all_pins.items(), key=lambda kv: kv[1].get("created_at") or ""):
        print(f"{key}  {pin.get('label') or '(no label)'}  pinned {pin.get('created_at')}")
        print(f"      brief {_brief(pin.get('brief'))}  clip {_clip_name(pin.get('clip_path'))}"
              f"  category sent {pin.get('category_sent') or '-'}")
        print(f"      {_songs(pin.get('candidates'))}")
    return 0


def cmd_unpin(key: str | None, everything: bool) -> int:
    if everything:
        keys = list(pins.load_all())
        for k in keys:
            pins.delete(k)
        print(f"removed {len(keys)} pin(s)")
        return 0
    if not key:
        print("give a key, or --all", file=sys.stderr)
        return 1
    if pins.delete(key):
        print(f"removed {key}")
        return 0
    print(f"no pin {key}", file=sys.stderr)
    return 1


def _offer() -> tuple[set[str], dict[str, str]]:
    """(song ids on offer, why each catalogue song that is not)."""
    from songbrain.match import load_clear_songs

    on_offer = {a["song_id"] for _, a in load_clear_songs()}
    why: dict[str, str] = {}
    try:
        catalogue = json.loads((data_dir() / "catalogue.json").read_text(encoding="utf-8"))
        for entry in catalogue.get("songs") or []:
            sid = entry.get("song_id")
            if sid and sid not in on_offer:
                rights = entry.get("rights")
                why[sid] = f"rights {rights}" if rights != "clear" else "no readable analysis"
    except (OSError, ValueError):
        pass
    return on_offer, why


def cmd_check() -> int:
    all_pins = pins.load_all()
    if not all_pins:
        print(f"no pins in {pins.pins_dir()}")
        return 0
    on_offer, why = _offer()
    bad = 0
    for key, pin in sorted(all_pins.items(), key=lambda kv: kv[1].get("created_at") or ""):
        problems = []
        clip = pin.get("clip_path")
        if not pin.get("clip_sha1"):
            clip_txt = "no clip (typed brief)"
        elif not clip or not to_abs(clip).is_file():
            clip_txt = f"MISSING {clip}"
            problems.append("clip")
        elif pins.clip_sha1(to_abs(clip)) != pin["clip_sha1"]:
            clip_txt = f"CHANGED {clip} (other bytes than when pinned: the key no longer matches it)"
            problems.append("clip")
        else:
            clip_txt = f"ok {clip}"
        if pins.pin_key(pin.get("brief"), pin.get("clip_sha1"), pin.get("category_sent")) != key:
            problems.append("key")
        song_txt = []
        alive = 0
        for c in pin.get("candidates") or []:
            sid = c.get("song_id")
            if sid in on_offer:
                alive += 1
                song_txt.append(f"{sid} ok")
            else:
                song_txt.append(f"{sid} NOT ON OFFER ({why.get(sid, 'not in the catalogue')})")
                problems.append("song")
        n = len(pin.get("candidates") or [])
        if alive == 0:
            verdict = "IGNORED: no pinned song is on offer, the live pick answers"
        elif alive < n:
            verdict = f"replays {alive} of {n} pinned songs; the rest filled by tempo and energy"
        else:
            verdict = "replays as pinned"
        if "clip" in problems:
            verdict = "will NOT match: the clip is not the pinned one"
        if "key" in problems:
            verdict = "will NOT match: the key no longer matches the pin's brief, clip and category"
        bad += bool(problems)
        print(f"{key}  {pin.get('label') or '(no label)'}  {'OK' if not problems else 'PROBLEM'}")
        print(f"      clip {clip_txt}")
        print(f"      songs {', '.join(song_txt) or '(none)'}")
        print(f"      {verdict}")
    if not pins.enabled():
        print(f"note: {pins.PINS_ENV}=off in this shell; a server started with it ignores pins")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools/demo_pin.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("recent", help="the last picks in data/logs/match.jsonl, numbered")
    p.add_argument("n", nargs="?", type=int, default=10)
    p = sub.add_parser("pin", help="pin one log line by its number")
    p.add_argument("number", type=int)
    p.add_argument("--label", default="", help="free text to tell pins apart")
    sub.add_parser("list", help="the pins")
    p = sub.add_parser("unpin", help="remove a pin by key, or all with --all")
    p.add_argument("key", nargs="?")
    p.add_argument("--all", action="store_true", dest="everything")
    sub.add_parser("check", help="is each pin's clip still the same file, are its songs still on offer")
    args = parser.parse_args(argv)
    if args.command == "recent":
        return cmd_recent(args.n)
    if args.command == "pin":
        return cmd_pin(args.number, args.label)
    if args.command == "list":
        return cmd_list()
    if args.command == "unpin":
        return cmd_unpin(args.key, args.everything)
    return cmd_check()


if __name__ == "__main__":
    raise SystemExit(main())
