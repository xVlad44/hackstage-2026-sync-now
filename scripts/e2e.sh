#!/usr/bin/env bash
# End-to-end check against a running server (scripts/dev.sh): upload a clip, match-and-render, poll the three
# jobs, fetch the first video with a Range request. Prints timings and URLs; exits non-zero when a step fails.
#   scripts/e2e.sh            BASE=http://192.168.1.5:8000 CLIP=data/clips/x.mp4 BRIEF="..." scripts/e2e.sh
set -euo pipefail
cd "$(dirname "$0")/.."

BASE="${BASE:-http://localhost:8000}"
CLIP="${CLIP:-data/clips/test_onetake_portrait.mp4}"
BRIEF="${BRIEF:-promo de toamnă pentru o cafenea}"
KIND="${KIND:-agency}"
TIMEOUT="${TIMEOUT:-120}"
PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

now() { "$PY" -c 'import time; print(f"{time.time():.3f}")'; }
since() { "$PY" -c "import sys, time; print(f'{time.time() - float(sys.argv[1]):.2f}')" "$1"; }
jget() { "$PY" -c "import json, sys; d = json.load(open(sys.argv[1])); v = eval(sys.argv[2], {}, {'d': d}); print('' if v is None else v)" "$1" "$2"; }
fail() { echo "FAIL: $*" >&2; exit 1; }

# curl that saves the body and returns the status code; never exits on HTTP errors by itself
req() { # req <out> <curl args...>
  local out="$1"; shift
  curl -sS -o "$out" -w '%{http_code}' "$@" || echo "000"
}

echo "== health  $BASE"
code="$(req "$TMP/health.json" "$BASE/api/health")"
[ "$code" = "200" ] || fail "health answered $code (is scripts/dev.sh running?)"
"$PY" -c "
import json, sys
h = json.load(open(sys.argv[1]))
for k, v in h['seats'].items():
    print(f\"  {'ok ' if v['ok'] else 'NO '} {k}\" + ('' if v['ok'] else f\"  ({v['error']})\"))
print(f\"  ffmpeg={h['ffmpeg']} songs={h['songs']} clips={h['clips']} preloaded={h['preloaded_clips']}\")
" "$TMP/health.json"

echo "== upload  $CLIP"
[ -f "$CLIP" ] || fail "no clip at $CLIP (run tools/make_test_media.py)"
t0="$(now)"
code="$(req "$TMP/clip.json" -F "file=@$CLIP;type=video/mp4" "$BASE/api/clips")"
[ "$code" = "200" ] || fail "upload answered $code: $(cat "$TMP/clip.json")"
CLIP_ID="$(jget "$TMP/clip.json" 'd["clip_id"]')"
echo "  clip_id=$CLIP_ID duration=$(jget "$TMP/clip.json" 'd["duration"]')s  upload=$(since "$t0")s"

echo "== match-and-render  brief=\"$BRIEF\" customer_kind=$KIND"
"$PY" -c "import json, sys; print(json.dumps({'clip_id': sys.argv[1], 'brief': sys.argv[2], 'customer_kind': sys.argv[3]}))" \
  "$CLIP_ID" "$BRIEF" "$KIND" > "$TMP/mr_body.json"
t_mr="$(now)"
code="$(req "$TMP/mr.json" -H 'Content-Type: application/json' --data-binary "@$TMP/mr_body.json" "$BASE/api/match-and-render")"
[ "$code" = "200" ] || fail "match-and-render answered $code: $(cat "$TMP/mr.json")"
echo "  answered in $(since "$t_mr")s (match $(jget "$TMP/mr.json" 'd.get("match_elapsed_s")')s)"
"$PY" -c "
import json, sys
for c in json.load(open(sys.argv[1]))['candidates']:
    cut = c.get('cut') or {}
    print(f\"  {c['job_id']}  {c['song_id']:<12} score={c.get('score')}  cut {cut.get('start')}-{cut.get('end')} ({cut.get('length')}s)\")
    for r in c.get('reasons') or []:
        print(f'      - {r}')
" "$TMP/mr.json"
JOBS="$(jget "$TMP/mr.json" '" ".join(c["job_id"] for c in d["candidates"])')"
[ -n "$JOBS" ] || fail "no candidates came back"

echo "== jobs (timeout ${TIMEOUT}s)"
pending="$JOBS"
failed=0
first_url=""
while [ -n "$pending" ]; do
  if [ "$("$PY" -c "import sys, time; print(int(time.time() - float(sys.argv[1]) > float(sys.argv[2])))" "$t_mr" "$TIMEOUT")" = "1" ]; then
    fail "jobs still running after ${TIMEOUT}s: $pending"
  fi
  next=""
  for j in $pending; do
    code="$(req "$TMP/$j.json" "$BASE/api/jobs/$j")"
    [ "$code" = "200" ] || fail "job $j answered $code"
    status="$(jget "$TMP/$j.json" 'd["status"]')"
    case "$status" in
      done)
        url="$(jget "$TMP/$j.json" 'd["video_url"]')"
        echo "  done    $j  $(jget "$TMP/$j.json" 'd["song_id"]')  after $(since "$t_mr")s  (render $(jget "$TMP/$j.json" 'd["elapsed_s"]')s, video $(jget "$TMP/$j.json" 'd["duration"]')s)  $BASE$url"
        [ -n "$first_url" ] || first_url="$url"
        ;;
      failed)
        echo "  FAILED  $j  $(jget "$TMP/$j.json" 'd["error"]')"
        failed=$((failed + 1))
        ;;
      *) next="$next $j" ;;
    esac
  done
  pending="$(echo "$next" | xargs)"
  if [ -n "$pending" ]; then sleep 0.5; fi
done

if [ -n "$first_url" ]; then
  echo "== range check  $first_url"
  hdr="$(curl -sS -o /dev/null -D - -H 'Range: bytes=0-99' "$BASE$first_url" | tr -d '\r')"
  echo "$hdr" | head -1 | grep -q ' 206' || fail "no 206 for a Range request: $(echo "$hdr" | head -1)"
  echo "  $(echo "$hdr" | grep -i '^content-range:')  $(echo "$hdr" | grep -i '^content-type:')"
fi

[ "$failed" = "0" ] || fail "$failed render job(s) failed"
echo "== OK  total $(since "$t0")s"
