"""Generated sound for the fingerprint tests: seeded note sequences with noise bursts, written as song folders.

No recorded music is used. Shared by songbrain/tests/test_fingerprint.py and api/tests/test_routes_detect.py."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 22050
FFMPEG = shutil.which("ffmpeg")


def song(seed: int, seconds: float = 50.0, sr: int = SR) -> np.ndarray:
    """A seeded 'song': a melody of harmonic notes, a bass line and short noise bursts on a pulse."""
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    y = np.zeros(n, np.float64)
    bpm = rng.uniform(80, 140)
    beat = 60.0 / bpm
    scale = np.array([0, 2, 3, 5, 7, 8, 10, 12, 14, 15])
    root = int(rng.integers(52, 64))
    t = 0.0
    while t < seconds:
        dur = beat * float(rng.choice([0.5, 0.5, 1.0, 1.0, 1.5, 2.0]))
        midi = root + int(rng.choice(scale)) + 12 * int(rng.integers(0, 2))
        _note(y, sr, t, dur, 440.0 * 2 ** ((midi - 69) / 12), 0.30, rng)
        t += dur
    t = 0.0
    while t < seconds:  # bass, two beats per note
        midi = root - 12 + int(rng.choice(scale[:5]))
        _note(y, sr, t, 2 * beat, 440.0 * 2 ** ((midi - 69) / 12), 0.25, rng, harmonics=2)
        t += 2 * beat
    t = beat / 2
    while t < seconds:  # noise bursts on off-beats, some skipped
        if rng.random() < 0.7:
            i0 = int(t * sr)
            m = min(int(0.06 * sr), n - i0)
            if m > 0:
                burst = rng.standard_normal(m) * np.exp(-np.arange(m) / (0.015 * sr))
                y[i0:i0 + m] += 0.25 * burst
        t += beat
    return (0.8 * y / np.max(np.abs(y))).astype(np.float32)


def _note(y, sr, start, dur, freq, amp, rng, harmonics=4):
    i0 = int(start * sr)
    m = min(int(dur * sr), len(y) - i0)
    if m <= 0:
        return
    tt = np.arange(m) / sr
    env = np.exp(-tt / max(dur * 0.6, 0.05)) * np.minimum(1.0, tt / 0.01)
    tone = sum((0.6 ** h) * np.sin(2 * np.pi * freq * (h + 1) * tt + rng.uniform(0, 6.28)) for h in range(harmonics))
    y[i0:i0 + m] += amp * env * tone


def write_song_folder(songs_dir: Path, song_id: str, y: np.ndarray, title: str, artist: str = "Artist Exemplu",
                      ext: str = ".wav") -> Path:
    folder = songs_dir / song_id
    folder.mkdir(parents=True, exist_ok=True)
    master = folder / f"master{ext}"
    if ext == ".wav":
        sf.write(master, y, SR, subtype="PCM_16")
    else:
        tmp = folder / "_tmp.wav"
        sf.write(tmp, y, SR, subtype="PCM_16")
        subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(tmp), "-c:a", "aac", "-b:a", "160k", str(master)],
                       check=True)
        tmp.unlink()
    (folder / "meta.json").write_text(json.dumps({"song_id": song_id, "title": title, "artist": artist}),
                                      encoding="utf-8")
    return master


def add_noise(y: np.ndarray, snr_db: float, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    rms = float(np.sqrt(np.mean(y.astype(np.float64) ** 2)))
    noise = rng.standard_normal(len(y)) * rms / (10 ** (snr_db / 20))
    out = y + noise
    return (out / max(1.0, float(np.max(np.abs(out))))).astype(np.float32)


def to_mp4(y: np.ndarray | None, out: Path, seconds: float | None = None, bitrate: str = "128k") -> Path:
    """An mp4 with a black picture and `y` as AAC audio; with y=None, the picture only (no audio stream)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if y is None:
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"color=c=black:s=160x288:r=25:d={seconds or 5}", "-pix_fmt", "yuv420p", str(out)], check=True)
        return out
    wav = out.with_suffix(".src.wav")
    sf.write(wav, y, SR, subtype="PCM_16")
    dur = len(y) / SR
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s=160x288:r=25:d={dur:.3f}",
                    "-i", str(wav), "-map", "0:v", "-map", "1:a", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a",
                    bitrate, "-shortest", str(out)], check=True)
    wav.unlink()
    return out
