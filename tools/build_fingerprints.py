"""Build or refresh the song index that POST /api/detect compares files with (songbrain/fingerprint.py).

    .venv/bin/python tools/build_fingerprints.py              # only songs whose master changed
    .venv/bin/python tools/build_fingerprints.py --force      # every song again
    .venv/bin/python tools/build_fingerprints.py --match FILE # compare one local file, print the result as JSON

Reads data/songs/*/master.*, writes data/fingerprints/. Everything stays on this machine.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from songbrain import fingerprint as F  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--force", action="store_true", help="redo every song, ignoring the manifest")
    ap.add_argument("--match", metavar="FILE", help="compare this local file with the index and print the result")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    t0 = time.perf_counter()
    idx = F.build_index(force=args.force, log=None if args.quiet else print)
    took = time.perf_counter() - t0
    st = F.status()
    print(f"{st['songs_indexed']} songs indexed of {st['songs_available']} with a master, "
          f"{len(idx.hashes):,} landmarks, {F.index_bytes() / 1e6:.1f} MB under data/fingerprints, "
          f"built_at {st['built_at']}, {took:.1f} s")
    if args.match:
        try:
            result = F.match_file(args.match)
        except F.DetectError as exc:
            print(json.dumps({"error": exc.code, "detail": exc.message}, ensure_ascii=False))
            return 2
        print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
