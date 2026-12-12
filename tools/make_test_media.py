"""Make test media for SYNC NOW: three synthetic songs with exact ground truth, three test clips, a catalogue.

Everything here is generated (tones, noise, test patterns). No recorded music or footage is used, so the files are
safe to keep on a laptop; they still live under data/, which is never committed.

Run:  .venv/bin/python tools/make_test_media.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.paths import data_dir  # noqa: E402

SR = 44100
LEAD_IN = 0.52  # silence before the first downbeat, so beats never sit at t=0

# (label, bars, energy 0..1)
STRUCTURE = [
    ("intro", 4, 0.30),
    ("verse", 8, 0.50),
    ("chorus", 8, 0.90),
    ("verse", 8, 0.55),
    ("chorus", 8, 0.95),
    ("outro", 4, 0.25),
]

SONGS = [
    # song_id, title, bpm, root midi note, moods
    ("demo-01", "Demo 1 (warm, mid tempo)", 100.0, 45, ["warm", "easy"]),
    ("demo-02", "Demo 2 (bright, fast)", 124.0, 48, ["bright", "energetic"]),
    ("demo-03", "Demo 3 (calm, slow)", 84.0, 43, ["calm", "soft"]),
]

PROGRESSION = [0, 5, 7, 3]  # semitone offsets per bar, repeating


def midi_hz(note: float) -> float:
    return 440.0 * 2 ** ((note - 69) / 12)


def env(n: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / decay)


def add(buf: np.ndarray, start: float, sig: np.ndarray) -> None:
    i = int(round(start * SR))
    if i >= len(buf):
        return
    j = min(len(buf), i + len(sig))
    buf[i:j] += sig[: j - i]


def kick() -> np.ndarray:
    n = int(0.22 * SR)
    t = np.arange(n) / SR
    freq = 110 * np.exp(-t * 28) + 45
    return np.sin(2 * np.pi * np.cumsum(freq) / SR) * env(n, 0.001, 0.08)


def snare(rng: np.random.Generator) -> np.ndarray:
    n = int(0.18 * SR)
    t = np.arange(n) / SR
    return (rng.standard_normal(n) * 0.6 + np.sin(2 * np.pi * 190 * t) * 0.4) * env(n, 0.001, 0.05)


def hat(rng: np.random.Generator) -> np.ndarray:
    n = int(0.05 * SR)
    noise = rng.standard_normal(n)
    return np.diff(noise, prepend=0.0) * env(n, 0.0005, 0.012) * 0.5


def tone(freq: float, dur: float, harmonics: int, decay: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = sum(np.sin(2 * np.pi * freq * (h + 1) * t) / (h + 1) ** 1.5 for h in range(harmonics))
    return sig * env(n, 0.01, decay)


def make_song(song_id: str, title: str, bpm: float, root: int, moods: list[str]) -> dict:
    rng = np.random.default_rng(abs(hash(song_id)) % (2**32))
    beat = 60.0 / bpm
    bar = 4 * beat
    total_bars = sum(b for _, b, _ in STRUCTURE)
    duration = LEAD_IN + total_bars * bar + 1.5
    buf = np.zeros(int(duration * SR))

    beats, downbeats, phrases, sections, words = [], [], [], [], []
    bar_index = 0
    for label, bars, energy in STRUCTURE:
        sec_start = LEAD_IN + bar_index * bar
        sections.append({"label": label, "start": round(sec_start, 4), "end": round(sec_start + bars * bar, 4)})
        for p in range(bars // 4):
            p_start = sec_start + p * 4 * bar
            phrases.append({"index": len(phrases), "start": round(p_start, 4), "end": round(p_start + 4 * bar, 4),
                            "bars": 4, "energy": energy, "section": label})
        for b in range(bars):
            t0 = LEAD_IN + bar_index * bar
            downbeats.append(round(t0, 4))
            chord_root = root + PROGRESSION[bar_index % 4]
            # bass on the downbeat and the "and" of two; pad through the bar
            add(buf, t0, tone(midi_hz(chord_root - 12), beat * 1.6, 3, 0.35) * 0.5 * (0.5 + energy / 2))
            add(buf, t0 + 2.5 * beat, tone(midi_hz(chord_root - 12), beat * 1.0, 3, 0.25) * 0.4 * (0.5 + energy / 2))
            for interval in (0, 4, 7):
                add(buf, t0, tone(midi_hz(chord_root + 12 + interval), bar * 0.98, 2 + int(energy * 4), 1.2)
                    * 0.10 * (0.4 + energy))
            for k in range(4):
                tb = t0 + k * beat
                beats.append(round(tb, 4))
                if energy > 0.28 and k in (0, 2):
                    add(buf, tb, kick() * 0.9 * (0.5 + energy / 2))
                if energy > 0.45 and k in (1, 3):
                    add(buf, tb, snare(rng) * 0.5 * energy)
                if energy > 0.4:
                    add(buf, tb, hat(rng) * energy)
                    add(buf, tb + beat / 2, hat(rng) * energy * 0.7)
                # a sung-like lead: one "word" per beat in verse and chorus
                if label in ("verse", "chorus"):
                    step = [0, 2, 4, 7, 9, 7, 4, 2][(bar_index * 4 + k) % 8]
                    w_start = tb + 0.04
                    w_len = beat * (0.82 if k != 3 else 0.6)
                    # one long word per chorus phrase crosses the phrase line, to test "never cut inside a word"
                    if label == "chorus" and b % 4 == 3 and k == 3 and b != bars - 1:
                        w_len = beat * 1.5
                    add(buf, w_start, tone(midi_hz(chord_root + 24 + step), w_len, 5, 0.5) * 0.22 * energy)
                    words.append({"text": f"w{len(words) + 1}", "start": round(w_start, 4),
                                  "end": round(w_start + w_len, 4)})
            bar_index += 1

    peak = float(np.max(np.abs(buf))) or 1.0
    buf = (buf / peak * 0.89).astype(np.float32)
    stereo = np.stack([buf, np.roll(buf, 7)], axis=1)

    song_dir = data_dir() / "songs" / song_id
    song_dir.mkdir(parents=True, exist_ok=True)
    sf.write(song_dir / "master.wav", stereo, SR, subtype="PCM_16")
    analysis = {
        "song_id": song_id, "title": title, "artist": "Test tones",
        "audio_path": f"songs/{song_id}/master.wav", "duration": round(len(buf) / SR, 4),
        "tempo_bpm": bpm, "beats": beats, "downbeats": downbeats, "phrases": phrases, "sections": sections,
        "words": words,
        "features": {"energy": round(float(np.mean([p["energy"] for p in phrases])), 3), "moods": moods},
        "ground_truth": True,
    }
    (song_dir / "analysis.json").write_text(json.dumps(analysis, indent=1))
    return analysis


def ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def make_clips() -> None:
    clips = data_dir() / "clips"
    clips.mkdir(parents=True, exist_ok=True)
    enc = ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30", "-an"]

    # A: five shots of different pictures, landscape, with cuts at awkward times (never on a beat by luck)
    shots = [("testsrc2", 1.7), ("smptebars", 2.3), ("rgbtestsrc", 1.1), ("mandelbrot", 2.9), ("yuvtestsrc", 2.0)]
    inputs, labels = [], []
    for i, (src, dur) in enumerate(shots):
        inputs += ["-f", "lavfi", "-t", str(dur), "-i", f"{src}=size=1920x1080:rate=30"]
        labels.append(f"[{i}:v]")
    ffmpeg([*inputs, "-filter_complex", f"{''.join(labels)}concat=n={len(shots)}:v=1:a=0[v]", "-map", "[v]",
            *enc, str(clips / "test_multishot_landscape.mp4")])

    # B: one continuous take, portrait, something moving slowly (what a visitor filming a cup gives us)
    ffmpeg(["-f", "lavfi", "-t", "10", "-i", "testsrc2=size=1080x1920:rate=30",
            "-vf", "hue=h=t*18,zoompan=z='1+0.02*in/30':d=1:s=1080x1920:fps=30", *enc,
            str(clips / "test_onetake_portrait.mp4")])

    # C: short, three shots, portrait, shorter than any 15-second cut
    shots = [("testsrc2", 2.2), ("mandelbrot", 1.9), ("smptebars", 2.4)]
    inputs, labels = [], []
    for i, (src, dur) in enumerate(shots):
        inputs += ["-f", "lavfi", "-t", str(dur), "-i", f"{src}=size=1080x1920:rate=30"]
        labels.append(f"[{i}:v]")
    ffmpeg([*inputs, "-filter_complex", f"{''.join(labels)}concat=n={len(shots)}:v=1:a=0[v]", "-map", "[v]",
            *enc, str(clips / "test_short_portrait.mp4")])

    # Pre-loaded clips for the typed-brief path (CONTRACTS decision 7): copies of two test clips, named for the screen
    pre = clips / "preloaded"
    pre.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(clips / "test_onetake_portrait.mp4", pre / "un_singur_cadru.mp4")
    shutil.copyfile(clips / "test_short_portrait.mp4", pre / "trei_cadre.mp4")


def make_catalogue() -> None:
    catalogue = {"songs": [
        {"song_id": "demo-01", "rights": "clear", "tier": "hit",
         "rules": {"refused_categories": ["betting", "alcohol"], "artist_share": 0.2}},
        {"song_id": "demo-02", "rights": "clear", "tier": "new_release",
         "rules": {"refused_categories": ["betting"], "artist_share": 0.25}},
        {"song_id": "demo-03", "rights": "to_check", "tier": "catalogue",
         "rules": {"refused_categories": [], "artist_share": 0.2}},
    ]}
    (data_dir() / "catalogue.json").write_text(json.dumps(catalogue, indent=1))


if __name__ == "__main__":
    for song in SONGS:
        a = make_song(*song)
        print(f"song {a['song_id']}: {a['duration']} s, {a['tempo_bpm']} bpm, {len(a['phrases'])} phrases")
    make_clips()
    make_catalogue()
    print("clips and catalogue written under", data_dir())
