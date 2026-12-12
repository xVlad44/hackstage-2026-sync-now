"""Low-level audio features for song analysis: decoding, spectra, beats, bar phase, per-bar features, key, moods.

Everything here is deterministic and local (no model, no network). `analyze.py` builds the SongAnalysis from it.
"""
from __future__ import annotations

import shutil
import subprocess
import warnings
from dataclasses import dataclass

import librosa
import numpy as np
import soundfile as sf

SR = 22050
HOP = 512
N_FFT = 2048
TEMPO_MIN = 70.0
TEMPO_MAX = 180.0


# ---------------------------------------------------------------------------------------------------------------------
# Decoding


def load_audio(path: str, sr: int = SR) -> np.ndarray:
    """Mono float32 samples at `sr`. Uses ffmpeg (any format, fast resampling), falls back to soundfile + librosa."""
    if shutil.which("ffmpeg"):
        proc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path),
             "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
            capture_output=True, check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return np.frombuffer(proc.stdout, dtype=np.float32).copy()
    data, file_sr = sf.read(str(path), dtype="float32", always_2d=True)
    y = data.mean(axis=1)
    if file_sr != sr:
        y = librosa.resample(y, orig_sr=file_sr, target_sr=sr)
    return y.astype(np.float32)


# ---------------------------------------------------------------------------------------------------------------------
# Spectral features, computed once


@dataclass
class Spectra:
    sr: int
    hop: int
    n_frames: int
    duration: float
    mel_db: np.ndarray        # (n_mels, T)
    onset: np.ndarray         # (T,) broadband onset strength
    onset_low: np.ndarray     # (T,) onset strength of the bands under ~200 Hz (kick, bass)
    chroma: np.ndarray        # (12, T)
    mfcc: np.ndarray          # (13, T)
    rms: np.ndarray           # (T,) linear RMS
    centroid: np.ndarray      # (T,) spectral centroid in Hz

    def frame_times(self) -> np.ndarray:
        return librosa.frames_to_time(np.arange(self.n_frames), sr=self.sr, hop_length=self.hop)


def compute_spectra(y: np.ndarray, sr: int = SR) -> Spectra:
    stft = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP))
    power = stft ** 2
    mel = librosa.feature.melspectrogram(S=power, sr=sr, n_mels=128)
    mel_db = librosa.power_to_db(mel, ref=np.max)
    # center=False: the STFT is already centred; the default would shift the envelope two more frames late
    onset = librosa.onset.onset_strength(S=mel_db, sr=sr, hop_length=HOP, center=False)
    mel_f = librosa.mel_frequencies(n_mels=128, fmax=sr / 2)
    low = int(max(4, np.searchsorted(mel_f, 200.0)))
    onset_low = librosa.onset.onset_strength(S=mel_db[:low], sr=sr, hop_length=HOP, center=False)
    with warnings.catch_warnings():  # silence or noise: tuning estimate on an empty pitch set
        warnings.simplefilter("ignore")
        chroma = librosa.feature.chroma_stft(S=power, sr=sr, n_fft=N_FFT, hop_length=HOP)
    mfcc = librosa.feature.mfcc(S=mel_db, sr=sr, n_mfcc=13)
    rms = librosa.feature.rms(S=stft, frame_length=N_FFT, hop_length=HOP)[0]
    centroid = librosa.feature.spectral_centroid(S=stft, sr=sr, n_fft=N_FFT, hop_length=HOP)[0]
    t = min(mel_db.shape[1], len(onset), chroma.shape[1], len(rms))
    return Spectra(sr=sr, hop=HOP, n_frames=t, duration=len(y) / sr, mel_db=mel_db[:, :t], onset=onset[:t],
                   onset_low=onset_low[:t], chroma=chroma[:, :t], mfcc=mfcc[:, :t], rms=rms[:t],
                   centroid=centroid[:t])


# ---------------------------------------------------------------------------------------------------------------------
# Tempo and beats


def fold_tempo(bpm: float) -> float:
    """Halve or double into [TEMPO_MIN, TEMPO_MAX]."""
    if not np.isfinite(bpm) or bpm <= 0:
        return 120.0
    while bpm < TEMPO_MIN:
        bpm *= 2
    while bpm > TEMPO_MAX:
        bpm /= 2
    return float(bpm)


def track_beats(sp: Spectra) -> tuple[float, np.ndarray]:
    """(tempo_bpm, beat times in seconds). Tempo is kept in 70-180 bpm and measured from the tracked beats."""
    est = librosa.feature.tempo(onset_envelope=sp.onset, sr=sp.sr, hop_length=sp.hop, aggregate=np.median)
    bpm = fold_tempo(float(np.atleast_1d(est)[0]))
    _, frames = librosa.beat.beat_track(onset_envelope=sp.onset, sr=sp.sr, hop_length=sp.hop, bpm=bpm,
                                        tightness=200, trim=False, units="frames")
    frames = np.asarray(frames, dtype=int)
    if len(frames) < 8:
        return round(bpm, 2), librosa.frames_to_time(frames, sr=sp.sr, hop_length=sp.hop)
    frames = _snap_to_peaks(sp.onset, frames, radius=2)
    times = librosa.frames_to_time(frames, sr=sp.sr, hop_length=sp.hop)
    times = _drop_silent_edges(sp, times)
    period = _beat_period(times)
    tempo = fold_tempo(60.0 / period) if period > 0 else bpm
    return round(tempo, 2), times


def _snap_to_peaks(env: np.ndarray, frames: np.ndarray, radius: int) -> np.ndarray:
    out = frames.copy()
    for i, f in enumerate(frames):
        lo, hi = max(0, f - radius), min(len(env), f + radius + 1)
        if hi > lo:
            out[i] = lo + int(np.argmax(env[lo:hi]))
    return out


def _drop_silent_edges(sp: Spectra, times: np.ndarray) -> np.ndarray:
    """Remove beats placed in leading or trailing silence (the tracker runs to the ends when trim is off)."""
    if len(times) == 0:
        return times
    rms_db = librosa.amplitude_to_db(sp.rms, ref=np.max(sp.rms) + 1e-12)
    loud = np.where(rms_db > -45.0)[0]
    if len(loud) == 0:
        return times
    t = sp.frame_times()
    start, end = t[loud[0]] - 0.07, t[loud[-1]]
    return times[(times >= start) & (times <= end)]


def _beat_period(times: np.ndarray) -> float:
    """Mean inter-beat interval over the steady part (diffs within 20% of the median)."""
    d = np.diff(times)
    if len(d) == 0:
        return 0.0
    med = float(np.median(d))
    steady = d[np.abs(d - med) < 0.2 * med]
    return float(steady.mean()) if len(steady) else med


# ---------------------------------------------------------------------------------------------------------------------
# Bar phase (downbeats)


def _value_at(env: np.ndarray, frames: np.ndarray, radius: int = 2) -> np.ndarray:
    out = np.zeros(len(frames))
    for i, f in enumerate(frames):
        lo, hi = max(0, f - radius), min(len(env), f + radius + 1)
        out[i] = env[lo:hi].max() if hi > lo else 0.0
    return out


def downbeat_phase(sp: Spectra, beats: np.ndarray, beats_per_bar: int = 4) -> int:
    """The index (0..3) of the first downbeat in `beats`, 4/4 assumed.

    Each phase is scored by the low-frequency onset (kick, bass), the broadband onset and the harmonic change
    (chords move on bar lines) of the beats it would make downbeats. Each cue is normalised across the phases so
    no single one dominates by scale.
    """
    n = len(beats)
    if n < 2 * beats_per_bar:
        return 0
    frames = librosa.time_to_frames(beats, sr=sp.sr, hop_length=sp.hop)
    frames = np.clip(frames, 0, sp.n_frames - 1)
    low = _value_at(sp.onset_low, frames)
    broad = _value_at(sp.onset, frames)
    bounds = np.concatenate([frames, [sp.n_frames]])
    chroma_b = librosa.util.sync(sp.chroma, list(bounds), aggregate=np.mean, pad=False)
    chroma_b = chroma_b[:, :n]
    norm = np.linalg.norm(chroma_b, axis=0) + 1e-9
    unit = chroma_b / norm
    change = np.zeros(n)
    change[1:] = 1.0 - np.sum(unit[:, 1:] * unit[:, :-1], axis=0)
    # bass energy right after the beat (a bass note held from the downbeat)
    mel_low = sp.mel_db[:12]
    bass = np.array([mel_low[:, f:min(sp.n_frames, f + 6)].mean() if f < sp.n_frames else -80.0 for f in frames])
    bass = bass - bass.min()

    def per_phase(v: np.ndarray) -> np.ndarray:
        m = np.array([v[p::beats_per_bar].mean() for p in range(beats_per_bar)])
        s = m.sum()
        return m / s if s > 0 else np.full(beats_per_bar, 1.0 / beats_per_bar)

    score = 1.0 * per_phase(low) + 0.6 * per_phase(broad) + 1.0 * per_phase(change) + 0.5 * per_phase(bass)
    return int(np.argmax(score))


# ---------------------------------------------------------------------------------------------------------------------
# Per-bar features for segmentation


def bar_features(sp: Spectra, downbeats: np.ndarray, end_time: float) -> tuple[np.ndarray, np.ndarray]:
    """(features per bar, standardised: (n_bars, d); linear RMS per bar)."""
    edges = np.concatenate([downbeats, [end_time]])
    frames = np.clip(librosa.time_to_frames(edges, sr=sp.sr, hop_length=sp.hop), 0, sp.n_frames)
    rows, rms = [], []
    for a, b in zip(frames[:-1], frames[1:]):
        b = max(b, a + 1)
        mf = sp.mfcc[1:, a:b].mean(axis=1)
        ch = sp.chroma[:, a:b].mean(axis=1)
        ch = ch / (ch.sum() + 1e-9)
        r = float(sp.rms[a:b].mean()) if b <= sp.n_frames else 0.0
        on = float(sp.onset[a:b].mean())
        cen = float(np.log(sp.centroid[a:b].mean() + 1.0))
        rows.append(np.concatenate([mf, ch * 4.0, [20 * np.log10(r + 1e-6), on, cen]]))
        rms.append(r)
    x = np.array(rows, dtype=float)
    if len(x) > 1:
        x = (x - x.mean(axis=0)) / (x.std(axis=0) + 1e-6)
    # weight groups: timbre 12 dims, harmony 12 dims, loudness/onset/brightness 3 dims (given more weight each)
    w = np.concatenate([np.full(12, 1.0), np.full(12, 0.7), np.full(3, 2.5)])
    return x * w, np.array(rms)


def novelty(x: np.ndarray, half: int = 4) -> np.ndarray:
    """Foote-style novelty at each bar line i (between bar i-1 and bar i), on a cosine self-similarity matrix.

    Near the edges the window shrinks, and the score is a normalised mean so short windows stay comparable.
    """
    n = len(x)
    nov = np.zeros(n)
    if n < 4:
        return nov
    unit = x / (np.linalg.norm(x, axis=1, keepdims=True) + 1e-9)
    s = unit @ unit.T
    for i in range(2, n - 1):
        w = min(half, i, n - i)
        if w < 2:
            continue
        a = s[i - w:i, i - w:i]
        b = s[i:i + w, i:i + w]
        c = s[i - w:i, i:i + w]
        nov[i] = 0.5 * (a.mean() + b.mean()) - c.mean()
    return np.maximum(nov, 0.0)


def pick_boundaries(nov: np.ndarray, min_gap: int = 4) -> list[int]:
    """Bar indices where a new section starts (0 is always one).

    Candidates are local maxima (within 2 bars) scored by prominence over the lowest novelty within 4 bars on both
    sides. Peaks with 25% of the largest prominence are taken first; peaks with 6% only when they sit a multiple of
    4 bars from a neighbouring boundary. Strongest first, at least `min_gap` bars apart, at most one per 4 bars.
    """
    n = len(nov)
    if n < 2 * min_gap or nov.max() <= 0:
        return [0]
    prom = np.zeros(n)
    for i in range(1, n):
        if nov[i] <= 0 or nov[i] < nov[max(0, i - 2):min(n, i + 3)].max():
            continue
        left = nov[max(0, i - 4):i].min() if i > 0 else 0.0
        right = nov[i + 1:min(n, i + 5)].min() if i + 1 < n else 0.0
        prom[i] = nov[i] - max(left, right)
    max_sections = max(1, n // 4)
    chosen: list[int] = []

    def take(cands: list[int]) -> None:
        for i in sorted(cands, key=lambda k: -prom[k]):
            if len(chosen) >= max_sections - 1:
                return
            if i < 2 or n - i < 2:  # a short opening or closing part (a 2-3 bar intro) is still a section
                continue
            if all(abs(i - c) >= min_gap for c in chosen):
                chosen.append(i)

    # Pass 1: clear boundaries. Pass 2: weaker ones that sit a multiple of 4 bars from a neighbouring boundary
    # (sections in pop music mostly last 4, 8 or 16 bars; the grid is taken locally, so an odd bar elsewhere in the
    # song does not shift it).
    strong, weak = 0.25 * prom.max(), 0.06 * prom.max()
    take([i for i in range(1, n) if prom[i] > 0.02 and prom[i] >= strong])
    anchors = sorted([0, n] + chosen)
    on_grid = []
    for i in range(1, n):
        if prom[i] <= 0.02 or prom[i] < weak or prom[i] >= strong:
            continue
        before = max(a for a in anchors if a <= i)
        after = min(a for a in anchors if a >= i)
        if (i - before) % 4 == 0 or (after - i) % 4 == 0:
            on_grid.append(i)
    take(on_grid)
    return [0] + sorted(chosen)


# ---------------------------------------------------------------------------------------------------------------------
# Key, energy, moods

_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


def estimate_mode(sp: Spectra) -> tuple[str, float]:
    """('major'|'minor', confidence) from the mean chroma against Krumhansl-Kessler key profiles."""
    c = sp.chroma.mean(axis=1)
    if not np.isfinite(c).all() or c.std() < 1e-9:
        return "major", 0.0
    best_major = max(np.corrcoef(np.roll(_MAJOR, k), c)[0, 1] for k in range(12))
    best_minor = max(np.corrcoef(np.roll(_MINOR, k), c)[0, 1] for k in range(12))
    mode = "major" if best_major >= best_minor else "minor"
    return mode, float(abs(best_major - best_minor))


def _ramp(v: float, lo: float, hi: float) -> float:
    return float(np.clip((v - lo) / (hi - lo), 0.0, 1.0))


def song_features(sp: Spectra, tempo: float) -> dict:
    """{'energy': 0..1, 'moods': [...]} from loudness, onset density, tempo, brightness and mode. Deterministic."""
    voiced = sp.rms > (sp.rms.max() * 0.05 if sp.rms.size else 0)
    rms = sp.rms[voiced] if voiced.any() else sp.rms
    loud_db = 20 * np.log10(float(np.sqrt(np.mean(rms ** 2))) + 1e-9)
    onset_rate = float(np.mean(sp.onset[voiced])) if voiced.any() else 0.0
    centroid = float(np.median(sp.centroid[voiced])) if voiced.any() else 0.0
    loud_n = _ramp(loud_db, -30.0, -8.0)
    tempo_n = _ramp(tempo, 70.0, 150.0)
    onset_n = _ramp(onset_rate, 0.3, 2.0)
    energy = round(0.4 * loud_n + 0.3 * tempo_n + 0.3 * onset_n, 3)
    mode, conf = estimate_mode(sp)

    moods: list[str] = []
    if tempo < 92 and energy < 0.6:
        moods.append("calm")
    elif tempo > 115 or energy > 0.7:
        moods.append("energetic")
    else:
        moods.append("easy")
    moods.append("bright" if centroid > 2200 else "warm")
    if energy < 0.4:
        moods.append("soft")
    elif energy > 0.75:
        moods.append("punchy")
    if conf > 0.05:
        moods.append("uplifting" if mode == "major" else "moody")
    return {"energy": float(energy), "moods": moods, "mode": mode,
            "brightness": round(_ramp(np.log(centroid + 1), np.log(800), np.log(4000)), 3)}
