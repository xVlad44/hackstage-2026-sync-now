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
    onset_fine: np.ndarray | None = None  # broadband onset strength at FINE_HOP (5.8 ms), for beat phase

    def frame_times(self) -> np.ndarray:
        return librosa.frames_to_time(np.arange(self.n_frames), sr=self.sr, hop_length=self.hop)


FINE_HOP = 128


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
    # the same onset measure sampled every 5.8 ms (places a beat grid to a few ms): the hop-512 envelope computed
    # on the signal shifted by 0, 128, 256 and 384 samples, interleaved. Same window, so the same latency as `onset`
    ref = float(np.max(mel)) or 1.0
    passes = [onset]
    for k in range(1, HOP // FINE_HOP):
        s = np.abs(librosa.stft(y[k * FINE_HOP:], n_fft=N_FFT, hop_length=HOP)) ** 2
        m = librosa.power_to_db(librosa.feature.melspectrogram(S=s, sr=sr, n_mels=128), ref=ref)
        passes.append(librosa.onset.onset_strength(S=m, sr=sr, hop_length=HOP, center=False))
    n = min(len(p) for p in passes)
    onset_fine = np.stack([p[:n] for p in passes], axis=1).reshape(-1)
    return Spectra(sr=sr, hop=HOP, n_frames=t, duration=len(y) / sr, mel_db=mel_db[:, :t], onset=onset[:t],
                   onset_low=onset_low[:t], chroma=chroma[:, :t], mfcc=mfcc[:, :t], rms=rms[:t],
                   centroid=centroid[:t], onset_fine=onset_fine)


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
# Steady grid: studio pop runs to a click, so where the tracked beats scatter around a straight line, the line is the
# truth and the scatter is tracker error. Lines are fitted in blocks of tracked beats and blocks are joined into one
# line only while that line still fits every block (a slow drift or a tempo change starts a new line). The line's
# phase and period are then fine-tuned on the onset envelope at 5.8 ms resolution. Where no line fits, or the line
# lands on weaker onsets than the tracked beats, the tracked beats stay.

GRID_BLOCK = 16          # tracked beats per block (4 bars of 4/4)
GRID_MIN_BEATS = 32      # a steady stretch is at least this many beats
GRID_SPREAD = 0.022      # median |residual| of the tracked beats around a steady line, at most (s)
GRID_DRIFT = 0.016       # median residual of any one block, at most (s): more means the tempo moved
GRID_SAL_WIN = 0.015     # half width of the window in which a beat "sits on" an onset (s)
GRID_SAL_TOL = 0.05      # the grid may score this much below the tracked beats (they are snapped to onset peaks,
                         # which favours them by construction); any more and the tracked beats stay


def _beat_indices(times: np.ndarray, period: float) -> np.ndarray:
    """Beat numbers for tracked beats: a gap of about two periods is a missed beat, not a slow beat."""
    steps = np.maximum(1, np.round(np.diff(times) / period)).astype(int)
    return np.concatenate([[0], np.cumsum(steps)])


def _robust_line(n: np.ndarray, t: np.ndarray, iters: int = 4) -> tuple[float, float]:
    """(t0, period) of t = t0 + period * n, refitted on the beats within max(35 ms, 3 x median |residual|)."""
    w = np.ones(len(t), dtype=bool)
    c = np.array([t[0], (t[-1] - t[0]) / max(1, n[-1] - n[0])])
    for _ in range(iters):
        if w.sum() < 2:
            break
        c, *_ = np.linalg.lstsq(np.vstack([np.ones(w.sum()), n[w]]).T, t[w], rcond=None)
        r = t - (c[0] + c[1] * n)
        w = np.abs(r) < max(0.035, 3.0 * float(np.median(np.abs(r[w]))))
    return float(c[0]), float(c[1])


def _line_fits(n: np.ndarray, t: np.ndarray, blocks: list[tuple[int, int]]):
    """(t0, period) when one line fits all `blocks` (index ranges into n and t), else None."""
    lo, hi = blocks[0][0], blocks[-1][1]
    t0, p = _robust_line(n[lo:hi], t[lo:hi])
    r = t[lo:hi] - (t0 + p * n[lo:hi])
    if float(np.median(np.abs(r))) > GRID_SPREAD:
        return None
    if any(abs(float(np.median(r[a - lo:b - lo]))) > GRID_DRIFT for a, b in blocks):
        return None
    return t0, p


def env_at(env: np.ndarray, times: np.ndarray, hop: int, sr: int = SR, half: float = GRID_SAL_WIN) -> np.ndarray:
    """Per time: the largest envelope value within +-half seconds (at least the nearest frame)."""
    times = np.asarray(times, dtype=float)
    a = np.clip(np.floor((times - half) * sr / hop).astype(int), 0, len(env) - 1)
    b = np.clip(np.ceil((times + half) * sr / hop).astype(int), 0, len(env) - 1)
    width = int((b - a).max()) + 1 if len(times) else 1
    idx = np.clip(a[:, None] + np.arange(width)[None, :], 0, len(env) - 1)
    vals = env[idx]
    vals[idx > b[:, None]] = -np.inf
    return vals.max(axis=1)


def _refine_line(env: np.ndarray, hop: int, t0: float, p: float, n: np.ndarray) -> tuple[float, float]:
    """Shift (+-40 ms) and stretch (+-0.05%) the line to the best mean onset strength at its beats.

    The envelope is smoothed (about 7 ms) and read at the nearest frame, so the best fit is one peak, not a plateau.
    """
    mid = float(n[len(n) // 2])
    k = np.exp(-0.5 * (np.arange(-4, 5) * hop / SR / 0.007) ** 2)
    smooth = np.convolve(env, k / k.sum(), mode="same")
    best, best_v = (t0, p), -np.inf
    for s in np.linspace(-5e-4, 5e-4, 21):
        pp = p * (1.0 + s)
        base = t0 + p * mid + pp * (n - mid)
        for dl in np.arange(-0.040, 0.0401, 0.001):
            v = float(env_at(smooth, base + dl, hop, half=0.0).mean())
            if v > best_v + 1e-9:
                best_v, best = v, (t0 + p * mid - pp * mid + dl, pp)
    return best


def fit_grid(sp: Spectra, beats: np.ndarray) -> tuple[np.ndarray, dict]:
    """(beats on a steady grid where the song is steady, else the tracked beats; info for features.beat_grid)."""
    t = np.asarray(beats, dtype=float)
    info: dict = {"steady_share": 0.0, "segments": []}
    if len(t) < GRID_MIN_BEATS:
        return t, info
    d = np.diff(t)
    med = float(np.median(d))
    p0 = float(d[np.abs(d - med) < 0.2 * med].mean())
    n = _beat_indices(t, p0)
    nb = max(1, int(round(len(t) / GRID_BLOCK)))
    edges = [int(round(i * len(t) / nb)) for i in range(nb + 1)]
    blocks = list(zip(edges[:-1], edges[1:]))
    env = sp.onset_fine if sp.onset_fine is not None else sp.onset
    hop = FINE_HOP if sp.onset_fine is not None else sp.hop

    out: list[np.ndarray] = []
    j = 0
    while j < nb:
        fit, k = None, j + 1
        while k <= nb:  # grow the line block by block while it still fits every block
            f = _line_fits(n, t, blocks[j:k])
            if f is None:
                break
            fit, k = f, k + 1
        k_end = k - 1 if fit is not None else j + 1
        lo, hi = blocks[j][0], blocks[k_end - 1][1]
        seg_n = np.arange(n[lo], n[hi - 1] + 1)
        if fit is not None and hi - lo >= GRID_MIN_BEATS:
            t0, p = _refine_line(env, hop, fit[0], fit[1], seg_n)
            grid = t0 + p * seg_n
            sal_grid = float(env_at(env, grid, hop).mean())
            sal_trk = float(env_at(env, t[lo:hi], hop).mean())
            r = t[lo:hi] - (fit[0] + fit[1] * n[lo:hi])
            seg = {"start": round(float(grid[0]), 3), "end": round(float(grid[-1]), 3), "bpm": round(60.0 / p, 2),
                   "beats": len(grid), "residual_ms": round(float(np.median(np.abs(r))) * 1000, 1),
                   "salience_grid": round(sal_grid, 3), "salience_tracked": round(sal_trk, 3)}
            if sal_grid >= (1.0 - GRID_SAL_TOL) * sal_trk:
                seg["used"] = "grid"
                out.append(grid)
            else:  # the line sits on weaker onsets than the tracker did: keep the tracker
                seg["used"] = "tracked"
                out.append(t[lo:hi])
            info["segments"].append(seg)
        else:
            out.append(t[lo:hi])
        j = k_end

    res = np.concatenate(out) if out else t
    res = np.sort(res)
    keep = [0]  # where two lines meet, never two beats closer than half a period
    for i in range(1, len(res)):
        if res[i] - res[keep[-1]] >= 0.5 * p0:
            keep.append(i)
    res = res[keep]
    used = sum(s["beats"] for s in info["segments"] if s["used"] == "grid")
    info["steady_share"] = round(used / max(1, len(res)), 3)  # share of the beats now on a grid
    info["line_share"] = round(sum(s["beats"] for s in info["segments"]) / max(1, len(res)), 3)  # a line fits
    return res, info


def grid_tempo(beats: np.ndarray, info: dict) -> float:
    """Tempo of the steady lines (weighted by their length) when they cover most of the song, else of the beats."""
    segs = [s for s in info.get("segments", []) if s.get("used") == "grid"]
    if segs and info.get("steady_share", 0.0) >= 0.5:
        w = np.array([s["beats"] for s in segs], dtype=float)
        return float(np.sum(w * np.array([s["bpm"] for s in segs])) / w.sum())
    period = _beat_period(np.asarray(beats))
    return 60.0 / period if period > 0 else 120.0


# ---------------------------------------------------------------------------------------------------------------------
# Double tempo: a tracker that locks onto eighth notes reads a 77 bpm song as 155. In 4/4 pop the snare (backbeat)
# hits beats 2 and 4, so at the right tempo the snare-like accents fall on every second detected beat; at double
# tempo they fall on every fourth. Two tests on the percussive part of the sound, both must say "fourth":
#   correlation of the snare-band accent at the beats (local loudness removed) at a lag of 4 beats against a lag
#   of 2: about equal when the backbeat comes every second beat, lag 4 far above lag 2 when every fourth;
#   the pattern folded over four beats: one phase standing clearly above all three others (every fourth) rather
#   than two alternating phases (every second). Folding needs beats without slips, so it runs only on a steady grid.
# The broadband autocorrelation at the period and at twice the period is reported, not used: on these songs it
# pointed at double tempo for a 100 bpm song with a clean 2-and-4 backbeat.

HALVE_LAG = 0.15         # snare correlation at lag 4 minus lag 2, at least this: the accent repeats every 4th beat
HALVE_TOP = 0.12         # the strongest of the four folded snare phases leads the next one by at least this


def _band_onset(mel_db: np.ndarray, lo_hz: float, hi_hz: float, sr: int, hop: int) -> np.ndarray:
    mf = librosa.mel_frequencies(n_mels=mel_db.shape[0], fmax=sr / 2)
    a, b = int(np.searchsorted(mf, lo_hz)), int(np.searchsorted(mf, hi_hz))
    return librosa.onset.onset_strength(S=mel_db[a:max(b, a + 2)], sr=sr, hop_length=hop, center=False)


def _lag_corr(v: np.ndarray, k: int) -> float:
    x = v / (np.convolve(v, np.ones(16) / 16, mode="same") + 1e-9) - 1.0  # accent relative to the local level
    if len(x) <= k + 2 or x[:-k].std() < 1e-9 or x[k:].std() < 1e-9:
        return 0.0
    return float(np.corrcoef(x[:-k], x[k:])[0, 1])


def tempo_evidence(sp: Spectra, beats: np.ndarray, steady: bool = True) -> dict:
    """Backbeat evidence on whether `beats` run at double the musical tempo (see the comment above)."""
    out = {"snare_lag2": 0.0, "snare_lag4": 0.0, "snare_by_phase": [], "kick_by_phase": [], "top_lead": 0.0,
           "acf_p": 0.0, "acf_2p": 0.0, "steady": bool(steady), "halve": False, "parity": 0,
           "snare_test": "not run: fewer than 64 beats"}
    beats = np.asarray(beats, dtype=float)
    if len(beats) < 64:
        return out
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        _, perc = librosa.decompose.hpss(librosa.db_to_power(sp.mel_db), kernel_size=31)
    perc_db = librosa.power_to_db(perc + 1e-12, ref=np.max)
    snare = _band_onset(perc_db, 1000.0, 5000.0, sp.sr, sp.hop)
    kick = _band_onset(perc_db, 30.0, 150.0, sp.sr, sp.hop)
    frames = np.clip(librosa.time_to_frames(beats, sr=sp.sr, hop_length=sp.hop), 0, len(snare) - 1)
    sv, kv = _value_at(snare, frames), _value_at(kick, frames)
    m = np.array([sv[p::4].mean() for p in range(4)])
    m = m / (m.max() + 1e-12)
    srt = np.sort(m)
    lag2, lag4 = _lag_corr(sv, 2), _lag_corr(sv, 4)
    # broadband onset autocorrelation at one detected period and at two
    period = float(np.median(np.diff(beats)))
    env = sp.onset - sp.onset.mean()
    ac = librosa.autocorrelate(env)
    ac = ac / (ac[0] + 1e-12)
    lag = period * sp.sr / sp.hop

    def acf(x: float) -> float:
        i = int(round(x))
        return float(ac[max(0, i - 1):min(len(ac), i + 2)].max()) if i + 1 < len(ac) else 0.0

    parity = int(np.argmax([np.sum((sv / (sv.max() + 1e-9) + kv / (kv.max() + 1e-9))[q::2]) for q in (0, 1)]))
    top_lead = float(srt[-1] - srt[-2])
    km = np.array([kv[p::4].mean() for p in range(4)])
    out["kick_by_phase"] = [round(float(x), 2) for x in km / (km.max() + 1e-12)]
    out["snare_test"] = (f"lag4-lag2 {lag4 - lag2:+.3f} (halve needs >= {HALVE_LAG}), top phase lead {top_lead:.3f} "
                         f"(needs >= {HALVE_TOP}), steady {bool(steady)}")
    out.update(snare_lag2=round(lag2, 3), snare_lag4=round(lag4, 3), snare_by_phase=[round(float(x), 2) for x in m],
               top_lead=round(top_lead, 3), acf_p=round(acf(lag), 3), acf_2p=round(acf(2 * lag), 3), parity=parity,
               halve=bool(steady and lag4 - lag2 >= HALVE_LAG and top_lead >= HALVE_TOP))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# Octave: which of x0.5, x1, x2 of the detected tempo the song gets. A tempo hint (a published bpm) only picks the
# octave; the tempo itself always comes from the audio. Without a hint the tempo is kept in [OCTAVE_MIN, OCTAVE_MAX):
# at or above OCTAVE_MAX it is halved, below OCTAVE_MIN doubled, and the snare test may halve only when the result
# stays at or above OCTAVE_MIN. (The snare test is weak evidence on four-on-the-floor dance tracks: there it read
# 100-138 bpm songs as double tempo; the floor is what stops those.)
OCTAVE_MIN = 70.0
OCTAVE_MAX = 160.0


def choose_octave(detected: float, halve_test: bool, hint: float | None = None) -> tuple[float, str]:
    """(factor 0.5 | 1.0 | 2.0, what decided it) for the detected tempo."""
    if hint is not None and hint > 0 and detected > 0:
        factor = min((0.5, 1.0, 2.0), key=lambda f: abs(np.log2(detected * f / hint)))
        return factor, f"hint {hint:g} bpm"
    if detected >= OCTAVE_MAX:
        return 0.5, f"at or above {OCTAVE_MAX:g} bpm"
    if 0 < detected < OCTAVE_MIN:
        return 2.0, f"below {OCTAVE_MIN:g} bpm"
    if halve_test:
        if detected / 2.0 >= OCTAVE_MIN:
            return 0.5, "snare on every fourth beat"
        return 1.0, f"snare test said halve, but that would be below {OCTAVE_MIN:g} bpm"
    return 1.0, "detected"


def double_beats(beats: np.ndarray) -> np.ndarray:
    """A beat between every two beats (several where the tracker missed one), so steady grids stay steady."""
    b = np.asarray(beats, dtype=float)
    if len(b) < 2:
        return b
    d = np.diff(b)
    med = float(np.median(d))
    out = [b[:1]]
    for a, gap in zip(b[:-1], d):
        parts = max(2, int(round(2.0 * gap / med)))  # a missed beat leaves a gap of two periods: four halves
        out.append(a + gap * np.arange(1, parts + 1) / parts)
    return np.concatenate(out)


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
