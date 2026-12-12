#!/bin/sh
# Generates the two test-pattern "renders" the mock mode plays (web/mock-public/mock/demo-{1,2}.mp4).
# Generated media only: an ffmpeg test pattern and a sine tone. The folder is git-ignored.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
out="$here/mock-public/mock"
mkdir -p "$out"
make() {
  ffmpeg -hide_banner -loglevel error -y \
    -f lavfi -i "testsrc2=size=360x640:rate=30:duration=$2" \
    -f lavfi -i "sine=frequency=$3:sample_rate=44100:duration=$2" \
    -c:v libx264 -preset veryfast -crf 30 -pix_fmt yuv420p -c:a aac -b:a 96k -shortest -movflags +faststart \
    "$out/$1"
}
make demo-1.mp4 9.6 440
make demo-2.mp4 7.74 523.25
ls -l "$out"
