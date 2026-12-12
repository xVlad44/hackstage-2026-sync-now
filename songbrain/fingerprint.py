"""Which of our songs is in this file? Landmark fingerprints over the songs under data/songs.

    python tools/build_fingerprints.py            # build or refresh the index (only changed songs)
    from songbrain.fingerprint import match_file   # match_file(path) -> {"found", "matches", ...}

How it works. A file's sound is decoded to mono at 11 025 Hz. Its spectrogram (1024-point frames every 256 samples,
23.2 ms) gives the loud spectral peaks: points that are the maximum of their neighbourhood. Each peak (the anchor) is
paired with the next few peaks a little later and close in pitch; one pair is a landmark, coded as one integer from
the anchor's frequency bin, the target's frequency bin and the frames between them. A song is indexed as its
landmarks with the anchor's time. A file is matched by looking up its landmarks and voting on (song, offset), where
offset = time in the song - time in the file: when the file holds that song, many landmarks agree on one offset.

Only the file handed to match_file is read. The index lives under data/fingerprints/ (a .npz per song and
manifest.json with each master's size and mtime), so a rebuild only redoes songs whose master changed. Nothing is
built at import time; the first match or an explicit build does it, one build at a time.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.ndimage import maximum_filter

try:
    from common.paths import data_dir
except ImportError:  # imported from outside the repo root
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.paths import data_dir

# ------------------------------------------------------------------------------------------------ parameters

SR = 11025                 # decode rate; the landmarks live under 5 kHz
N_FFT = 1024               # 93 ms window, 10.8 Hz bins
HOP = 256                  # 23.2 ms between frames: the time unit of every offset
FRAME_S = HOP / SR
BIN_LO, BIN_HI = 6, 465    # ~65 Hz .. ~5 kHz
PEAK_F, PEAK_T = 25, 13    # a peak is the loudest point in +-12 bins x +-6 frames
PEAK_RANGE_DB = 60.0       # ignore peaks more than 60 dB under the file's loudest point
FLOOR_DB = -100.0          # and anything under this absolute level (digital silence)
FANOUT = 8                 # targets per anchor
DT_MIN, DT_MAX = 1, 63     # target zone in frames after the anchor (23 ms .. 1.46 s)
DF_MAX = 127               # and within this many bins of it
MAX_BUCKET = 2000          # a landmark shared by more song positions than this says nothing; skipped

MIN_SECONDS = 3.0          # shortest sound a file may have
MAX_SECONDS = 600.0        # only the first 10 minutes of a file are compared
SILENT_RMS = 1e-4          # -80 dBFS: no sound at all
PROBE_TIMEOUT_S = 30       # ffprobe on one file
DECODE_TIMEOUT_S = 300     # ffmpeg decoding one file

# found: see docs/api-notes/detect.md for the measurements behind these
MIN_HITS = 20              # landmarks agreeing on one offset
MIN_RATIO = 3.0            # the best song has at least 3x the hits of the second best song
MAX_MATCHES = 5

AUDIO_EXTS = {".wav", ".m4a", ".mp3", ".webm", ".flac", ".ogg", ".opus", ".aac", ".mp4", ".aiff", ".aif"}
INDEX_VERSION = 1


class DetectError(Exception):
    """A file that cannot be compared. `code` is stable for the API, `message` is Romanian, for the console."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _sec(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


# ------------------------------------------------------------------------------------------------ decoding


def has_audio_stream(path: Path) -> bool:
    """True when ffprobe finds an audio stream. DetectError("unreadable") when ffprobe cannot read the file or
    takes longer than PROBE_TIMEOUT_S."""
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0",
             str(path)],
            capture_output=True, text=True, timeout=PROBE_TIMEOUT_S, check=False,
        )
    except subprocess.TimeoutExpired:
        raise DetectError("unreadable", "Fișierul nu a putut fi citit la timp. Încearcă un fișier mai mic.") from None
    if proc.returncode != 0:
        raise DetectError("unreadable", "Fișierul nu poate fi citit ca video sau audio.")
    return bool(proc.stdout.strip())


def decode(path: str | os.PathLike, max_seconds: float | None = MAX_SECONDS) -> np.ndarray:
    """Mono float32 samples at SR from any file ffmpeg reads (video or audio). DetectError("unreadable") when
    ffmpeg fails or takes longer than DECODE_TIMEOUT_S."""
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(path)]
    if max_seconds:
        cmd += ["-t", str(max_seconds)]
    cmd += ["-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=DECODE_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        raise DetectError("unreadable", "Sunetul din fișier nu a putut fi decodat la timp. Încearcă un fișier mai "
                                        "scurt.") from None
    if proc.returncode != 0:
        raise DetectError("unreadable", "Sunetul din fișier nu poate fi decodat.")
    return np.frombuffer(proc.stdout, dtype=np.float32).copy()


def load_for_match(path: str | os.PathLike) -> np.ndarray:
    """The file's sound, checked: DetectError for no audio stream, silence or under MIN_SECONDS of sound."""
    p = Path(path)
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise DetectError("no_ffmpeg", "Lipsește ffmpeg pe acest calculator.")
    if not has_audio_stream(p):
        raise DetectError("no_audio", "Fișierul nu are pistă de sunet. Încarcă un video cu sunet sau un fișier "
                                      "audio.")
    y = decode(p)
    seconds = len(y) / SR
    if seconds < MIN_SECONDS:
        raise DetectError("too_short", f"Sunetul din fișier are {_sec(seconds)} secunde. Avem nevoie de cel puțin "
                                       f"{int(MIN_SECONDS)} secunde.")
    if not np.isfinite(y).all() or float(np.sqrt(np.mean(y.astype(np.float64) ** 2))) < SILENT_RMS:
        raise DetectError("silent", "În fișier nu se aude nimic: pista de sunet este liniște.")
    return y


# ------------------------------------------------------------------------------------------------ landmarks


def spectrogram_db(y: np.ndarray) -> np.ndarray:
    """(bins BIN_LO..BIN_HI, frames) magnitude in dB, Hann window."""
    if len(y) < N_FFT:
        y = np.pad(y, (0, N_FFT - len(y)))
    n_frames = 1 + (len(y) - N_FFT) // HOP
    frames = np.lib.stride_tricks.as_strided(
        y, shape=(n_frames, N_FFT), strides=(y.strides[0] * HOP, y.strides[0]), writeable=False)
    win = np.hanning(N_FFT).astype(np.float32)
    out = np.empty((BIN_HI - BIN_LO, n_frames), np.float32)
    scale = np.float32(win.sum() / 2)
    for i in range(0, n_frames, 2048):  # in blocks, so a long song stays small in memory
        spec = np.fft.rfft(frames[i:i + 2048] * win, axis=1)[:, BIN_LO:BIN_HI]
        out[:, i:i + 2048] = (20.0 * np.log10(np.abs(spec) / scale + 1e-10)).T
    return out


def peaks(y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Spectral peaks as (frame index, bin index), sorted by time then bin."""
    s = spectrogram_db(y)
    if s.size == 0:
        return np.zeros(0, np.int32), np.zeros(0, np.int32)
    local = maximum_filter(s, size=(PEAK_F, PEAK_T), mode="constant", cval=-np.inf)
    floor = max(float(s.max()) - PEAK_RANGE_DB, FLOOR_DB)
    f, t = np.nonzero((s == local) & (s > floor))
    order = np.lexsort((f, t))
    return t[order].astype(np.int32), (f[order] + BIN_LO).astype(np.int32)


def landmarks(y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(hashes uint32, anchor frames int32). A hash packs anchor bin (9 bits), target bin (9 bits), gap (6 bits)."""
    t, f = peaks(y)
    n = len(t)
    if n < 2:
        return np.zeros(0, np.uint32), np.zeros(0, np.int32)
    hashes, anchors = [], []
    taken = np.zeros(n, np.int32)
    for k in range(1, 4 * FANOUT + 1):  # targets are the next peaks in time; look a little further than FANOUT
        if k >= n:
            break
        i = np.arange(n - k)
        j = i + k
        dt = t[j] - t[i]
        df = f[j] - f[i]
        ok = (dt >= DT_MIN) & (dt <= DT_MAX) & (np.abs(df) <= DF_MAX) & (taken[i] < FANOUT)
        if not ok.any():
            if (dt > DT_MAX).all():
                break
            continue
        ii, jj = i[ok], j[ok]
        taken[ii] += 1
        hashes.append((f[ii].astype(np.uint32) << 15) | (f[jj].astype(np.uint32) << 6) | dt[ok].astype(np.uint32))
        anchors.append(t[ii])
    if not hashes:
        return np.zeros(0, np.uint32), np.zeros(0, np.int32)
    return np.concatenate(hashes), np.concatenate(anchors).astype(np.int32)


# ------------------------------------------------------------------------------------------------ the index


@dataclass
class Index:
    root: str                   # the data directory it was built for
    built_at: str | None
    songs: list[dict]           # [{"song_id", "title", "artist", "duration"}], position = song number
    hashes: np.ndarray          # sorted uint32
    song_of: np.ndarray         # uint16, song number per entry
    time_of: np.ndarray         # int32, anchor frame in the song per entry
    signature: tuple            # (song_id, size, mtime) per song, to tell when it is out of date


_state_lock = threading.Lock()   # guards _INDEX and _BUILDING
_build_lock = threading.Lock()   # one build at a time in this process (plus a file lock across processes)
_INDEX: Index | None = None
_BUILDING = False


def fingerprints_dir() -> Path:
    d = data_dir() / "fingerprints"
    d.mkdir(parents=True, exist_ok=True)
    return d


def songs_dir() -> Path:
    return data_dir() / "songs"


def master_of(folder: Path) -> Path | None:
    """The song's master file: master.<audio ext>, the first by name when there are several."""
    hits = sorted(p for p in folder.glob("master.*") if p.is_file() and p.suffix.lower() in AUDIO_EXTS)
    return hits[0] if hits else None


def _read_json(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def song_names(folder: Path) -> tuple[str, str]:
    """Title and artist from the song's meta.json, else its analysis.json, else the folder name."""
    for name in ("meta.json", "analysis.json"):
        d = _read_json(folder / name)
        if d.get("title"):
            return str(d["title"]), str(d.get("artist") or "")
    return folder.name, ""


def available_songs() -> list[tuple[str, Path, int, int]]:
    """(song_id, master path, size, mtime_ns) for every folder under data/songs that has a master file."""
    base = songs_dir()
    if not base.is_dir():
        return []
    out = []
    for folder in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith(".")):
        master = master_of(folder)
        if master is None:
            continue
        try:
            st = master.stat()
        except OSError:
            continue
        out.append((folder.name, master, st.st_size, int(st.st_mtime_ns)))
    return out


def _signature(songs: list[tuple[str, Path, int, int]]) -> tuple:
    return tuple((song_id, master.name, size, mtime_ns) for song_id, master, size, mtime_ns in songs)


def read_manifest() -> dict:
    m = _read_json(data_dir() / "fingerprints" / "manifest.json")
    return m if m.get("version") == INDEX_VERSION else {}


def _atomic_write(path: Path, write) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        write(tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextlib.contextmanager
def _file_lock():
    """Across processes (the server and tools/build_fingerprints.py): one writer under data/fingerprints."""
    fh = open(fingerprints_dir() / ".lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


def _build_locked(force: bool = False, log=None) -> Index:
    """Refresh data/fingerprints for the songs on disk and return the assembled index. Call with _build_lock."""
    songs = available_songs()
    sig = _signature(songs)
    folder = fingerprints_dir()
    with _file_lock():
        manifest = {} if force else read_manifest()
        old = manifest.get("songs", {})
        entries: dict[str, dict] = {}
        changed = False
        for song_id, master, size, mtime_ns in songs:
            name = master.name
            npz = folder / f"{song_id}.npz"
            prev = old.get(song_id)
            title, artist = song_names(master.parent)
            same = bool(prev) and prev.get("master") == name and prev.get("size") == size \
                and prev.get("mtime_ns") == mtime_ns
            if same and (prev.get("failed") or npz.is_file()):  # a master that failed is retried once it changes
                entries[song_id] = {**prev, "title": title, "artist": artist}
                continue
            t0 = time.perf_counter()
            try:
                y = decode(master, max_seconds=None)
            except (DetectError, subprocess.TimeoutExpired, OSError) as exc:
                if log:
                    log(f"{song_id}: skipped, {exc}")
                entries[song_id] = {"master": name, "size": size, "mtime_ns": mtime_ns, "title": title,
                                    "artist": artist, "failed": True}
                npz.unlink(missing_ok=True)
                changed = True
                continue
            h, a = landmarks(y)

            def _save(path: Path, h=h, a=a) -> None:
                with open(path, "wb") as fh:
                    np.savez(fh, hashes=h, times=a)

            _atomic_write(npz, _save)
            entries[song_id] = {"master": name, "size": size, "mtime_ns": mtime_ns, "title": title, "artist": artist,
                                "duration": round(len(y) / SR, 3), "landmarks": int(len(h))}
            changed = True
            if log:
                log(f"{song_id}: {len(h)} landmarks, {len(y) / SR:.0f} s, {time.perf_counter() - t0:.2f} s")
        for gone in set(old) - set(entries):
            (folder / f"{gone}.npz").unlink(missing_ok=True)
            changed = True
        built_at = manifest.get("built_at") if not changed and manifest else time.strftime("%Y-%m-%dT%H:%M:%S")
        manifest = {"version": INDEX_VERSION, "built_at": built_at, "sr": SR, "hop": HOP, "songs": entries}
        if changed or not (folder / "manifest.json").is_file():
            _atomic_write(folder / "manifest.json",
                          lambda p: p.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8"))
        return _assemble(manifest, sig)


def _assemble(manifest: dict, sig: tuple) -> Index:
    folder = fingerprints_dir()
    songs, hashes, song_of, time_of = [], [], [], []
    for song_id, e in manifest.get("songs", {}).items():
        if e.get("failed"):
            continue
        try:
            with np.load(folder / f"{song_id}.npz") as z:
                h, a = z["hashes"], z["times"]
        except (OSError, ValueError, KeyError):
            continue
        n = len(songs)
        songs.append({"song_id": song_id, "title": e.get("title") or song_id, "artist": e.get("artist") or "",
                      "duration": e.get("duration")})
        hashes.append(h)
        time_of.append(a)
        song_of.append(np.full(len(h), n, np.uint16))
    if hashes:
        h = np.concatenate(hashes)
        order = np.argsort(h, kind="stable")
        h, s, t = h[order], np.concatenate(song_of)[order], np.concatenate(time_of)[order]
    else:
        h, s, t = np.zeros(0, np.uint32), np.zeros(0, np.uint16), np.zeros(0, np.int32)
    return Index(root=str(data_dir().resolve()), built_at=manifest.get("built_at"), songs=songs, hashes=h,
                 song_of=s, time_of=t, signature=sig)


def build_index(force: bool = False, log=None) -> Index:
    """Build or refresh the index now (waits for a build already running). `force` redoes every song."""
    global _INDEX, _BUILDING
    with _build_lock:
        with _state_lock:
            _BUILDING = True
        try:
            idx = _build_locked(force=force, log=log)
            with _state_lock:
                _INDEX = idx
            return idx
        finally:
            with _state_lock:
                _BUILDING = False


def get_index() -> Index:
    """The index for the current data directory, refreshed when a master was added, removed or changed. While
    another thread builds, the index already in memory answers instead of waiting."""
    root = str(data_dir().resolve())
    with _state_lock:
        idx = _INDEX if _INDEX is not None and _INDEX.root == root else None
        building = _BUILDING
    if idx is not None:
        if building:
            return idx
        if _signature(available_songs()) == idx.signature:
            return idx
    return build_index()


def status() -> dict:
    """{"songs_indexed", "built_at", "building", "songs_available"}; reads the manifest, never builds."""
    m = read_manifest()
    with _state_lock:
        building = _BUILDING
    indexed = [e for e in m.get("songs", {}).values() if not e.get("failed")]
    return {"songs_indexed": len(indexed), "built_at": m.get("built_at"), "building": building,
            "songs_available": len(available_songs())}


def is_building() -> bool:
    with _state_lock:
        return _BUILDING


def index_bytes() -> int:
    folder = data_dir() / "fingerprints"
    return sum(p.stat().st_size for p in folder.glob("*") if p.is_file()) if folder.is_dir() else 0


# ------------------------------------------------------------------------------------------------ matching


def vote(idx: Index, hashes: np.ndarray, times: np.ndarray, duration: float) -> dict:
    """Look the file's landmarks up and vote on (song, offset). The result of match_file without the file."""
    empty = {"found": False, "matches": [], "landmarks": int(len(hashes)), "clip_seconds": round(duration, 2)}
    if len(hashes) == 0 or len(idx.hashes) == 0:
        return empty
    lo = np.searchsorted(idx.hashes, hashes, side="left")
    hi = np.searchsorted(idx.hashes, hashes, side="right")
    counts = hi - lo
    keep = (counts > 0) & (counts <= MAX_BUCKET)
    lo, counts, q_times = lo[keep], counts[keep], times[keep]
    total = int(counts.sum())
    if total == 0:
        return empty
    # every (file landmark, index entry) pair with the same hash
    starts = np.repeat(lo - np.concatenate(([0], np.cumsum(counts)[:-1])), counts)
    entry = starts + np.arange(total)
    q_t = np.repeat(q_times, counts)
    song = idx.song_of[entry].astype(np.int64)
    offset = idx.time_of[entry].astype(np.int64) - q_t  # song frame - file frame
    shift = 1 << 22
    key = song * (1 << 24) + offset + shift
    uniq, n = np.unique(key, return_counts=True)
    # +-1 frame of jitter: a peak can move one frame when the file is cut off the song's frame grid
    left = np.searchsorted(uniq, uniq - 1)
    right = np.searchsorted(uniq, uniq + 1)
    smooth = n.copy()
    has_l = (left < len(uniq)) & (uniq[np.minimum(left, len(uniq) - 1)] == uniq - 1)
    has_r = (right < len(uniq)) & (uniq[np.minimum(right, len(uniq) - 1)] == uniq + 1)
    smooth[has_l] += n[left[has_l]]
    smooth[has_r] += n[right[has_r]]
    song_u = uniq >> 24
    # the best offset per song
    order = np.lexsort((-smooth, song_u))
    first = np.ones(len(order), bool)
    first[1:] = song_u[order][1:] != song_u[order][:-1]
    best_rows = order[first]
    best_rows = best_rows[np.argsort(-smooth[best_rows], kind="stable")][:MAX_MATCHES]

    matches = []
    for row in best_rows:
        s = int(song_u[row])
        off = int(uniq[row] & ((1 << 24) - 1)) - shift
        hits = int(smooth[row])
        near = (song == s) & (np.abs(offset - off) <= 1)
        qa = q_t[near]
        # refine the offset to the weighted mean of the three bins
        off_s = float(np.mean(offset[near])) * FRAME_S if near.any() else off * FRAME_S
        clip_start = max(0.0, float(qa.min()) * FRAME_S) if len(qa) else 0.0
        clip_end = min(duration, float(qa.max()) * FRAME_S + N_FFT / SR) if len(qa) else duration
        info = idx.songs[s]
        song_len = info.get("duration") or None
        song_start = off_s + clip_start
        song_end = off_s + clip_end
        if song_len:
            song_end = min(song_end, float(song_len))
        matches.append({
            "song_id": info["song_id"], "title": info["title"], "artist": info["artist"],
            "song_start_s": round(max(0.0, song_start), 2), "song_end_s": round(max(0.0, song_end), 2),
            "clip_start_s": round(clip_start, 2), "clip_end_s": round(clip_end, 2),
            "offset_s": round(off_s, 2), "hits": hits, "confidence": 0.0, "found": False,
        })
    best = matches[0]["hits"]
    second = matches[1]["hits"] if len(matches) > 1 else 0
    found = best >= MIN_HITS and best >= MIN_RATIO * max(second, 1)
    for i, m in enumerate(matches):
        other = second if i == 0 else best
        m["confidence"] = confidence(m["hits"], other)
    matches[0]["found"] = found
    return {"found": found, "matches": matches, "landmarks": int(len(hashes)), "clip_seconds": round(duration, 2)}


def confidence(hits: int, other: int) -> float:
    """0..1 from the hits at the best offset and the best other song's hits: the smaller of two scores that are
    each 0.5 exactly at their threshold, so found is true exactly when confidence >= 0.5.
    hits score: 1 - 0.5 ** (hits / MIN_HITS); lead score: 1 - 0.5 ** ((hits / other - 1) / (MIN_RATIO - 1))."""
    s_hits = 1.0 - 0.5 ** (max(0, hits) / MIN_HITS)
    ratio = hits / max(other, 1)
    s_lead = max(0.0, 1.0 - 0.5 ** ((ratio - 1.0) / (MIN_RATIO - 1.0)))
    return round(float(min(s_hits, s_lead)), 3)


def match_samples(y: np.ndarray, idx: Index | None = None) -> dict:
    """Match decoded samples (mono, SR) against the index."""
    idx = idx or get_index()
    h, a = landmarks(y)
    return vote(idx, h, a, len(y) / SR)


def match_file(path: str | os.PathLike) -> dict:
    """Which indexed song plays in this file, and where.

    {"found": bool, "matches": [{"song_id", "title", "artist", "song_start_s", "song_end_s", "clip_start_s",
    "clip_end_s", "offset_s", "hits", "confidence", "found"}, ...] best first, "landmarks", "clip_seconds",
    "elapsed_s"}. Raises DetectError (no audio stream, silence, under 3 s, unreadable)."""
    t0 = time.perf_counter()
    y = load_for_match(path)
    idx = get_index()
    result = match_samples(y, idx)
    result["songs_indexed"] = len(idx.songs)
    result["elapsed_s"] = round(time.perf_counter() - t0, 3)
    return result
