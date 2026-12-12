"""Song analysis: a real recording in, a SongAnalysis (CONTRACTS.md section 1) out.

    python -m songbrain.analyze <audio> --song-id <id> [--title T --artist A --lyrics lyrics.txt]
    python -m songbrain.analyze --all        # every data/songs/*/master.* that has no analysis.json yet
    python -m songbrain.analyze --all --force-real   # re-analyse every song except generated ground truth
    (--all reads "tempo_hint" from each song's meta.json; a single file takes --tempo-hint <bpm>)

Pipeline: decode -> spectra -> beats and tempo -> bar phase (downbeats) -> per-bar features -> section boundaries
(novelty on bar lines) -> section labels -> 4-bar phrases inside sections -> energy, moods, words.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

if __package__ in (None, ""):  # run as a file: make the repo root importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from common.paths import data_dir, to_abs, to_rel
except ImportError:  # imported from outside the repo root
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.paths import data_dir, to_abs, to_rel
from songbrain import features as F
from songbrain import lyrics as L

LABELS = ("intro", "verse", "chorus", "bridge", "outro", "unknown")


def analyze(audio_path, song_id, title="", artist="", lyrics=None, tempo_hint=None) -> dict:
    """The SongAnalysis dict for one recording. `lyrics` is the lyric text (not a path), used only for alignment.

    `tempo_hint` (bpm, e.g. the published tempo) picks the octave of the detected tempo (x0.5, x1 or x2, whichever
    is nearest the hint); the tempo itself still comes from the audio.
    """
    path = to_abs(audio_path)
    y = F.load_audio(str(path))
    sp = F.compute_spectra(y)
    duration = round(len(y) / F.SR, 4)

    tempo, tracked = F.track_beats(sp)
    # steady grid where the song runs to a click; downbeats, phrases and sections below are built on these beats
    beats, grid = F.fit_grid(sp, tracked)
    if grid["steady_share"] >= 0.5:
        tempo = round(F.grid_tempo(beats, grid), 2)
    check = F.tempo_evidence(sp, beats, steady=grid.get("line_share", 0.0) >= 0.5)
    hint = float(tempo_hint) if tempo_hint else None
    factor, why = F.choose_octave(tempo, check["halve"], hint)
    check.update(detected_bpm=tempo, tempo_hint=hint, octave=factor, reason=why,
                 action={0.5: "halved", 1.0: "kept", 2.0: "doubled"}[factor])
    if factor == 0.5:  # every other beat; the phase that carries the kick and snare stays
        beats = beats[check["parity"]::2]
        tempo = round(tempo / 2.0, 2)
    elif factor == 2.0:  # midpoints between beats (on the fitted grid, they are its half-period grid)
        beats = F.double_beats(beats)
        tempo = round(tempo * 2.0, 2)
    phase = F.downbeat_phase(sp, beats)
    downbeats = beats[phase::4] if len(beats) else beats

    bar_len = 4 * 60.0 / tempo
    bar_starts = downbeats
    end_time = min(duration, float(downbeats[-1]) + bar_len) if len(downbeats) else duration
    if len(downbeats) >= 3 and end_time - downbeats[-1] < 0.75 * bar_len:
        # the audio ends inside the last bar (a decaying tail): the music's last full bar ends on that downbeat
        bar_starts, end_time = downbeats[:-1], float(downbeats[-1])
    sections, phrases = [], []
    if len(bar_starts) >= 2:
        x, bar_rms = F.bar_features(sp, bar_starts, end_time)
        nov = F.novelty(x, half=4)
        starts = F.pick_boundaries(nov, min_gap=4)
        labels = label_sections(x, bar_rms, starts)
        sections = build_sections(bar_starts, end_time, starts, labels)
        phrases = build_phrases(bar_starts, end_time, starts, labels, sp)

    words = load_words(path)
    if not words and lyrics:
        words = L.align(str(path), lyrics)

    return {
        "song_id": song_id,
        "title": title,
        "artist": artist,
        "audio_path": to_rel(path),
        "duration": duration,
        "tempo_bpm": tempo,
        "beats": [round(float(t), 3) for t in beats],
        "downbeats": [round(float(t), 3) for t in downbeats],
        "phrases": phrases,
        "sections": sections,
        "words": words,
        "features": {**F.song_features(sp, tempo), "beat_grid": grid, "tempo_check": check},
    }


# ---------------------------------------------------------------------------------------------------------------------
# Sections


def label_sections(x: np.ndarray, bar_rms: np.ndarray, starts: list[int]) -> list[str]:
    """One label per section. Chorus = the loudest group of sections that repeat; intro = a quiet opening;
    outro = the last section unless it is a full-strength chorus; verse = repeated non-chorus parts or the parts
    before the first chorus; bridge = a one-off between or after choruses; anything else 'unknown'."""
    n_bars = len(x)
    bounds = starts + [n_bars]
    segs = [(a, b) for a, b in zip(bounds[:-1], bounds[1:])]
    k = len(segs)
    if k == 0:
        return []
    peak = float(bar_rms.max()) or 1.0
    energy = np.array([bar_rms[a:b].mean() / peak for a, b in segs])
    means = np.array([x[a:b].mean(axis=0) for a, b in segs])
    unit = means / (np.linalg.norm(means, axis=1, keepdims=True) + 1e-9)
    sim = unit @ unit.T
    labels = ["unknown"] * k
    if k == 1:
        return labels

    # groups of similar sections (single link on cosine similarity of their mean features)
    group = list(range(k))
    for i in range(k):
        for j in range(i + 1, k):
            if sim[i, j] > 0.6:
                gi, gj = group[i], group[j]
                group = [gi if g == gj else g for g in group]
    members: dict[int, list[int]] = {}
    for i, g in enumerate(group):
        members.setdefault(g, []).append(i)

    def is_edge_quiet(i: int) -> bool:
        return energy[i] < 0.75 * energy.max() and (segs[i][1] - segs[i][0]) <= 8

    repeated = [m for m in members.values() if len(m) >= 2
                and not all((i == 0 or i == k - 1) and is_edge_quiet(i) for i in m)]
    chorus_set: set[int] = set()
    if repeated:
        best = max(repeated, key=lambda m: float(np.mean(energy[m])))
        if float(np.mean(energy[best])) >= float(np.median(energy)):
            chorus_set = set(best)
    else:
        # nothing repeats: call the loudest section a chorus only if it clearly stands out
        order = np.argsort(-energy)
        if energy[order[0]] - energy[order[1]] > 0.2:
            chorus_set = {int(order[0])}
    # drop quiet members from the chorus group (a soft intro that sounds like the chorus is not the chorus)
    if chorus_set:
        top = max(energy[i] for i in chorus_set)
        chorus_set = {i for i in chorus_set if energy[i] >= 0.8 * top}
    for i in chorus_set:
        labels[i] = "chorus"

    if 0 not in chorus_set and energy[0] < np.mean(energy):
        labels[0] = "intro"
    last = k - 1
    if last not in chorus_set:
        labels[last] = "outro"
    elif chorus_set and energy[last] < 0.6 * max(energy[i] for i in chorus_set):
        labels[last] = "outro"

    first_chorus = min(chorus_set) if chorus_set else None
    chorus_starts = sorted(chorus_set)
    for i in range(k):
        if labels[i] != "unknown":
            continue
        partners = [j for j in members[group[i]] if j != i and labels[j] not in ("chorus", "intro", "outro")]
        if partners:
            labels[i] = "verse"
        elif first_chorus is not None and i < first_chorus:
            labels[i] = "verse"
        elif len(chorus_starts) >= 2 and i > chorus_starts[0] and i < chorus_starts[-1] and \
                not any(labels[j] == "verse" for j in members[group[i]]):
            # a one-off that sits between choruses and sounds unlike the verses
            verse_like = [j for j in range(k) if labels[j] == "verse"]
            if not verse_like or max(sim[i, j] for j in verse_like) < 0.3:
                labels[i] = "bridge"
        elif len(chorus_starts) >= 1 and i > chorus_starts[-1]:
            labels[i] = "bridge" if energy[i] < max(energy[j] for j in chorus_set) else "unknown"
    return labels


def build_sections(downbeats: np.ndarray, end_time: float, starts: list[int], labels: list[str]) -> list[dict]:
    edges = list(downbeats) + [end_time]
    bounds = starts + [len(downbeats)]
    return [{"label": lab, "start": round(float(edges[a]), 3), "end": round(float(edges[b]), 3)}
            for lab, a, b in zip(labels, bounds[:-1], bounds[1:])]


# ---------------------------------------------------------------------------------------------------------------------
# Phrases


def build_phrases(downbeats: np.ndarray, end_time: float, starts: list[int], labels: list[str],
                  sp: F.Spectra) -> list[dict]:
    """Groups of 4 bars from each section start; a 1-bar leftover joins the phrase before it in the same section."""
    edges = list(downbeats) + [end_time]
    bounds = starts + [len(downbeats)]
    groups: list[tuple[int, int, str]] = []
    for lab, a, b in zip(labels, bounds[:-1], bounds[1:]):
        cur = a
        sec: list[list[int]] = []
        while cur < b:
            nxt = min(cur + 4, b)
            sec.append([cur, nxt])
            cur = nxt
        if len(sec) >= 2 and sec[-1][1] - sec[-1][0] == 1:
            sec[-2][1] = sec[-1][1]
            sec.pop()
        groups += [(s, e, lab) for s, e in sec]

    t = sp.frame_times()
    rms = []
    for s, e, _ in groups:
        m = (t >= edges[s]) & (t < edges[e])
        rms.append(float(np.sqrt(np.mean(sp.rms[m] ** 2))) if m.any() else 0.0)
    peak = max(rms) if rms and max(rms) > 0 else 1.0
    return [{"index": i, "start": round(float(edges[s]), 3), "end": round(float(edges[e]), 3), "bars": e - s,
             "energy": round(r / peak, 3), "section": lab}
            for i, ((s, e, lab), r) in enumerate(zip(groups, rms))]


# ---------------------------------------------------------------------------------------------------------------------
# Words


def load_words(audio_path: Path) -> list:
    """words.json beside the audio: a list of {text, start, end} (or {"words": [...]}). Else []."""
    f = Path(audio_path).with_name("words.json")
    if not f.exists():
        return []
    try:
        data = json.loads(f.read_text())
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("words", [])
    out = []
    for w in data if isinstance(data, list) else []:
        try:
            out.append({"text": str(w["text"]), "start": float(w["start"]), "end": float(w["end"])})
        except (KeyError, TypeError, ValueError):
            continue
    return out


# ---------------------------------------------------------------------------------------------------------------------
# CLI


def write_analysis(analysis: dict, out_path: Path, force: bool = False) -> Path:
    """Write analysis.json. Refuses to overwrite a ground-truth file (tools/make_test_media.py) unless forced."""
    out_path = Path(out_path)
    if out_path.exists() and not force:
        try:
            if json.loads(out_path.read_text()).get("ground_truth"):
                raise SystemExit(f"refusing to overwrite ground truth {out_path} (use --force)")
        except ValueError:
            pass
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(analysis, indent=1, ensure_ascii=False))
    return out_path


def _run_one(audio: Path, song_id: str, title: str, artist: str, lyrics: str | None, force: bool,
             tempo_hint: float | None = None) -> None:
    t0 = time.perf_counter()
    a = analyze(audio, song_id, title=title, artist=artist, lyrics=lyrics, tempo_hint=tempo_hint)
    out = write_analysis(a, data_dir() / "songs" / song_id / "analysis.json", force=force)
    chorus = [f"{s['start']:.1f}-{s['end']:.1f}" for s in a["sections"] if s["label"] == "chorus"]
    tc = a["features"].get("tempo_check", {})
    print(f"{song_id}: {a['tempo_bpm']} bpm ({tc.get('action')} from {tc.get('detected_bpm')}: {tc.get('reason')}; "
          f"snare test {'halve' if tc.get('halve') else 'keep'}: {tc.get('snare_test')}), "
          f"{len(a['beats'])} beats, {len(a['phrases'])} phrases, "
          f"sections {[s['label'] for s in a['sections']]}, chorus {chorus}, {len(a['words'])} words, "
          f"{time.perf_counter() - t0:.1f} s -> {to_rel(out)}")


def _hint(value) -> float | None:
    """A usable tempo hint (a positive number, also as a string in meta.json), else None."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) and v > 0 else None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m songbrain.analyze", description=__doc__.split("\n\n")[0])
    p.add_argument("audio", nargs="?", help="audio file (any format ffmpeg reads)")
    p.add_argument("--song-id")
    p.add_argument("--title", default="")
    p.add_argument("--artist", default="")
    p.add_argument("--lyrics", help="a text file with the lyrics (used for word timing when ELEVENLABS_API_KEY is set)")
    p.add_argument("--all", action="store_true", help="analyse every data/songs/*/master.* without analysis.json")
    p.add_argument("--force-real", action="store_true",
                   help="with --all: re-analyse every song whose analysis.json is not ground truth")
    p.add_argument("--force", action="store_true", help="overwrite even a ground-truth analysis.json")
    p.add_argument("--tempo-hint", type=float, help="published tempo in bpm: picks the octave (x0.5, x1, x2)")
    args = p.parse_args(argv)
    if args.force_real and not args.all:
        p.error("--force-real goes with --all")

    if args.all:
        for song_dir in sorted((data_dir() / "songs").glob("*/")):
            masters = sorted(song_dir.glob("master.*"))
            existing = song_dir / "analysis.json"
            if not masters:
                continue
            if existing.exists():
                if not args.force_real:
                    continue
                try:
                    if json.loads(existing.read_text()).get("ground_truth"):
                        continue  # generated ground truth: never re-analysed
                except ValueError:
                    print(f"{song_dir.name}: analysis.json unreadable, left alone")
                    continue
            meta = {}
            if (song_dir / "meta.json").exists():
                try:
                    meta = json.loads((song_dir / "meta.json").read_text())
                except ValueError:
                    meta = {}
            lyr = song_dir / "lyrics.txt"
            _run_one(masters[0], song_dir.name, meta.get("title", ""), meta.get("artist", ""),
                     lyr.read_text() if lyr.exists() else None, args.force and not args.force_real,
                     _hint(meta.get("tempo_hint")))
        return 0

    if not args.audio or not args.song_id:
        p.error("give <audio> and --song-id, or --all")
    lyrics = Path(args.lyrics).read_text() if args.lyrics else None
    _run_one(Path(args.audio).resolve(), args.song_id, args.title, args.artist, lyrics, args.force,
             _hint(args.tempo_hint))
    return 0


if __name__ == "__main__":
    sys.exit(main())
