"""The musical cut: a window of whole bars that a listener does not hear as a cut, and its rendered WAV.

Entry points (CONTRACTS.md section 8):
    choose_cut(analysis, target_length=15.0, prefer="chorus") -> CutSpec without audio_path
    render_cut(cut) -> CutSpec with audio_path (44.1 kHz stereo WAV under cuts/)
    alternatives(analysis, target_length, n=3) -> distinct good CutSpecs from different sections

CLI: python -m cutter.cut --song demo-01 --length 15 [--prefer chorus] [--render] [--alternatives 3]

How a window is picked (all windows start on a downbeat and are a whole number of bars):
    1. Length: the most bars that are not longer than target_length (at least two bars when two bars fit;
       one bar when the target is shorter than two bars). Nothing is stretched.
    2. Never start inside a word. An end inside a word is allowed only when the word finishes within
       0.5 s after the bar line; the fade-out then grows to 0.5 s and the reason says so.
    3. Ranking, in order: does not start in the song's first eight bars (songs of 24 bars or more); stays out
       of the song's first and last phrase; lies wholly inside the preferred section (such a window may be one
       bar shorter than the most that fit); more bars; share of the window inside the preferred section; a clean
       end (no word running over it); then phrase energy plus phrase-shape
       bonuses (whole phrases, ends on a phrase end, starts on a phrase start or its half, stays inside
       one phrase when shorter than a phrase).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import numpy as np

from common.paths import data_dir, to_abs, to_rel

SR = 44100
FADE_IN = 0.02
FADE_OUT_MIN = 0.25
FADE_OUT_MAX = 0.4
WORD_TAIL_FADE = 0.5  # longest fade a word that runs over the end may finish inside
EDGE_TOL = 0.01  # a word must cross an edge by more than this to count as "inside"
LEN_TOL = 1e-6
EARLY_BARS = 8  # a cut never starts in a song's first eight bars (when the song has at least 24)

SECTION_RO = {
    "intro": "intro",
    "verse": "strofă",
    "chorus": "refren",
    "bridge": "punte",
    "outro": "outro",
    "unknown": "fragment",
}


# --------------------------------------------------------------------------------------------- grid


def _num_ro(n: int, one: str, many: str, fem: bool = True) -> str:
    """Romanian count: 'o măsură', '6 măsuri', '20 de măsuri'."""
    if n == 1:
        return f"{'o' if fem else 'un'} {one}"
    tail = n % 100
    de = " de" if (tail == 0 and n > 0) or tail >= 20 else ""
    return f"{n}{de} {many}"


def _grid(analysis: dict, prefer: str) -> dict:
    """Bar lines plus per-bar section, energy and phrase position, all in bar-index space."""
    beats = sorted(float(b) for b in (analysis.get("beats") or []))
    downbeats = sorted(float(d) for d in (analysis.get("downbeats") or []))
    if len(downbeats) < 2 and len(beats) >= 8:
        downbeats = beats[::4]
    if len(downbeats) < 2:
        raise ValueError(f"{analysis.get('song_id')}: analysis has fewer than two downbeats; cannot cut on bars")
    # drop near-duplicates a tracker may emit
    clean = [downbeats[0]]
    for d in downbeats[1:]:
        if d - clean[-1] > 0.05:
            clean.append(d)
    downbeats = clean
    bar = float(np.median(np.diff(downbeats)))
    beat = float(np.median(np.diff(beats))) if len(beats) >= 2 else bar / 4.0

    phrases_in = sorted(analysis.get("phrases") or [], key=lambda p: float(p.get("start", 0.0)))
    duration = float(analysis.get("duration") or 0.0)

    # close the last bar: a phrase end one bar after the last downbeat, else last downbeat + bar if the audio lasts
    lines = list(downbeats)
    last_end = None
    for p in phrases_in:
        pe = float(p.get("end", 0.0))
        if abs(pe - (lines[-1] + bar)) < 0.25 * bar:
            last_end = pe
    if last_end is None and (duration <= 0 or lines[-1] + bar <= duration + 0.01):
        last_end = lines[-1] + bar
    n_real = len(lines)
    if last_end is not None:
        lines.append(last_end)
    L = np.asarray(lines)
    nbars = len(L) - 1

    def nearest(t: float):
        j = int(np.argmin(np.abs(L - t)))
        return j if abs(L[j] - t) < 0.25 * bar else None

    # phrases as [s, e) bar ranges
    phr = []
    for p in phrases_in:
        s, e = nearest(float(p.get("start", 0.0))), nearest(float(p.get("end", 0.0)))
        if s is None or e is None or e <= s:
            continue
        phr.append({"s": s, "e": e, "energy": float(p.get("energy", 0.5)), "section": p.get("section") or "unknown"})
    if not phr:  # no usable phrases: 4-bar groups, neutral energy
        en = float((analysis.get("features") or {}).get("energy", 0.5))
        phr = [{"s": s, "e": min(s + 4, nbars), "energy": en, "section": "unknown"} for s in range(0, nbars, 4)]

    bar_phrase = np.full(nbars, -1)
    for k, p in enumerate(phr):
        bar_phrase[p["s"]:p["e"]] = k
    mids = (L[:-1] + L[1:]) / 2.0

    # section label and section instance per bar: sections[] when present, else runs of phrase sections
    sections = [s for s in (analysis.get("sections") or []) if float(s.get("end", 0)) > float(s.get("start", 0))]
    bar_section = ["unknown"] * nbars
    bar_inst = np.full(nbars, -1)
    if sections:
        for j, m in enumerate(mids):
            for si, s in enumerate(sections):
                if float(s["start"]) <= m < float(s["end"]):
                    bar_section[j], bar_inst[j] = s.get("label") or "unknown", si
                    break
    else:
        inst, prev = -1, None
        for j in range(nbars):
            k = bar_phrase[j]
            lab = phr[k]["section"] if k >= 0 else "unknown"
            if lab != prev:
                inst, prev = inst + 1, lab
            bar_section[j], bar_inst[j] = lab, inst

    bar_energy = np.array([phr[k]["energy"] if k >= 0 else 0.0 for k in bar_phrase])
    first_p, last_p = 0, len(phr) - 1
    bar_edge = np.array([k < 0 or k in (first_p, last_p) for k in bar_phrase])
    if len(phr) <= 2:  # nothing to avoid when the song is that short
        bar_edge[:] = False

    return {
        "L": L, "nbars": nbars, "bar": bar, "beat": beat, "beats": beats, "downbeats": downbeats[:n_real],
        "phr": phr, "bar_phrase": bar_phrase, "bar_section": bar_section, "bar_inst": bar_inst,
        "bar_pref": np.array([s == prefer for s in bar_section], dtype=float),
        "bar_energy": bar_energy, "bar_edge": bar_edge,
        "phrase_starts": {p["s"] for p in phr}, "phrase_ends": {p["e"] for p in phr},
    }


def _word_edges(analysis: dict, L: np.ndarray):
    """Per bar line: is it inside a word, and by how much does the latest such word run past it."""
    inside = np.zeros(len(L), dtype=bool)
    overrun = np.zeros(len(L))
    for w in analysis.get("words") or []:
        ws, we = float(w.get("start", 0.0)), float(w.get("end", 0.0))
        hit = (L > ws + EDGE_TOL) & (L < we - EDGE_TOL)
        if hit.any():
            inside |= hit
            overrun = np.where(hit, np.maximum(overrun, we - L), overrun)
    return inside, overrun


# ---------------------------------------------------------------------------------------- windows


def _windows(g: dict, k: int, target: float, inside, overrun, relaxed: bool = False) -> list:
    L, out = g["L"], []
    for i in range(0, g["nbars"] - k + 1):
        start, end = float(L[i]), float(L[i + k])
        if end - start > target + LEN_TOL:
            continue
        if not relaxed and (inside[i] or overrun[i + k] > WORD_TAIL_FADE):
            continue
        bars = slice(i, i + k)
        # phrase shape
        p0 = g["bar_phrase"][i]
        p_last = g["bar_phrase"][i + k - 1]
        ph0 = g["phr"][p0] if p0 >= 0 else None
        phl = g["phr"][p_last] if p_last >= 0 else None
        starts_phrase = i in g["phrase_starts"]
        ends_phrase = (i + k) in g["phrase_ends"]
        whole = starts_phrase and ends_phrase
        start_half = bool(ph0) and (ph0["e"] - ph0["s"]) % 2 == 0 and i - ph0["s"] == (ph0["e"] - ph0["s"]) // 2 \
            and (ph0["e"] - ph0["s"]) >= 2
        end_half = bool(phl) and (phl["e"] - phl["s"]) % 2 == 0 and (i + k) - phl["s"] == (phl["e"] - phl["s"]) // 2 \
            and (phl["e"] - phl["s"]) >= 2
        start_even = bool(ph0) and (i - ph0["s"]) % 2 == 0
        one_phrase = p0 >= 0 and p0 == p_last and ph0 is not None and k < (ph0["e"] - ph0["s"])
        energy = float(np.mean(g["bar_energy"][bars]))
        soft = (energy + 0.3 * whole + 0.2 * ends_phrase + 0.1 * starts_phrase + 0.05 * start_half
                + 0.05 * end_half + 0.03 * start_even + 0.1 * one_phrase)
        cover = float(np.mean(g["bar_pref"][bars]))
        touch = bool(g["bar_edge"][bars].any())
        early = i < EARLY_BARS and g["nbars"] >= 3 * EARLY_BARS  # a real song: never start in its first 8 bars
        tail = float(overrun[i + k])
        insts = g["bar_inst"][bars]
        vals, counts = np.unique(insts, return_counts=True)
        out.append({
            "i": i, "k": k, "start": start, "end": end, "cover": cover, "energy": energy, "touch": touch,
            "tail": tail, "start_in_word": bool(inside[i]), "whole": whole, "starts_phrase": starts_phrase,
            "ends_phrase": ends_phrase, "start_half": start_half, "end_half": end_half,
            "inst": int(vals[int(np.argmax(counts))]),
            # a window wholly inside the preferred section beats one more bar; otherwise more bars win
            "key": (not early, not touch, cover > 1 - 1e-6, k, round(cover, 2), tail == 0.0, round(soft, 4), -start),
        })
    out.sort(key=lambda c: c["key"], reverse=True)
    return out


def _rank(analysis: dict, target_length, prefer: str):
    target = float(target_length) if target_length and float(target_length) > 0 else 15.0
    g = _grid(analysis, prefer)
    L = g["L"]
    inside, overrun = _word_edges(analysis, L)
    # the most bars any downbeat-started window can hold without passing the target
    k_fit = 0
    for k in range(g["nbars"], 0, -1):
        if any(L[i + k] - L[i] <= target + LEN_TOL for i in range(0, g["nbars"] - k + 1)):
            k_fit = k
            break
    note = None
    if k_fit == 0:
        k_fit, note = 1, "over"  # even one bar is longer than the target: one bar is the floor
    elif k_fit == 1 and g["nbars"] >= 2:
        note = "short"  # two bars do not fit the target
    lim = target if note != "over" else math.inf
    for k in range(k_fit, 0, -1):
        cands = _windows(g, k, lim, inside, overrun)
        if k >= 3:
            # one bar fewer competes too: with slightly uneven bars the extra bar may fit only outside the chorus
            # (or only in the song's first bars), and a whole chorus window is worth more than that bar
            cands = sorted(cands + _windows(g, k - 1, lim, inside, overrun), key=lambda c: c["key"], reverse=True)
        if cands:
            return cands, g, note, False
    return _windows(g, k_fit, target if note != "over" else math.inf, inside, overrun, relaxed=True), g, note, True


# --------------------------------------------------------------------------------------- CutSpec


def _reason(c: dict, g: dict, prefer: str, note, relaxed: bool) -> str:
    labels = []
    for s in g["bar_section"][c["i"]:c["i"] + c["k"]]:
        lab = SECTION_RO.get(s, "fragment")
        if not labels or labels[-1] != lab:
            labels.append(lab)
    where = ", apoi ".join(labels[:3])
    if c["whole"]:
        n_ph = sum(1 for p in g["phr"] if p["s"] >= c["i"] and p["e"] <= c["i"] + c["k"])
        size = _num_ro(n_ph, "frază întreagă", "fraze întregi")
    else:
        size = _num_ro(c["k"], "măsură", "măsuri")
    parts = [f"{where}, {size}"]
    if c["start_in_word"]:
        parts.append("începe pe timpul unu, dar într-un cuvânt")
    elif c["starts_phrase"]:
        parts.append("începe pe timpul unu, la început de frază")
    elif c["start_half"]:
        parts.append("începe pe timpul unu, la jumătatea frazei")
    else:
        parts.append("începe pe timpul unu")
    if c["ends_phrase"]:
        parts.append("se termină la capăt de frază")
    elif c["end_half"]:
        parts.append("se termină la jumătatea frazei")
    else:
        parts.append("se termină la capăt de măsură")
    if c["tail"] > 0:
        parts.append(f"ultimul cuvânt se stinge în fade-out-ul de {WORD_TAIL_FADE:.1f} s".replace(".", ","))
    if note == "short":
        parts.append("clipul e prea scurt pentru două măsuri")
    elif note == "over":
        parts.append("o măsură e mai lungă decât clipul")
    return "; ".join(parts)


def _spec(analysis: dict, c: dict, g: dict, prefer: str, note, relaxed: bool) -> dict:
    start, end = c["start"], c["end"]
    rel = lambda xs: [round(x - start, 4) for x in xs if start - 1e-6 <= x < end - 1e-6]  # noqa: E731
    if c["tail"] > 0:
        fade_out = WORD_TAIL_FADE
    else:
        fade_out = round(min(FADE_OUT_MAX, max(FADE_OUT_MIN, 0.6 * g["beat"])), 2)
    fade_out = min(fade_out, round((end - start) / 2, 2))
    return {
        "song_id": analysis.get("song_id"),
        "start": start,
        "end": end,
        "length": round(end - start, 4),
        "fade_in": FADE_IN,
        "fade_out": fade_out,
        "beats": [abs(b) for b in rel(g["beats"])] or [0.0],
        "downbeats": [abs(d) for d in rel(g["downbeats"])] or [0.0],
        "reason": _reason(c, g, prefer, note, relaxed),
    }


def choose_cut(analysis: dict, target_length: float = 15.0, prefer: str = "chorus") -> dict:
    """The best window of whole bars not longer than target_length, as a CutSpec without audio_path."""
    cands, g, note, relaxed = _rank(analysis, target_length, prefer)
    return _spec(analysis, cands[0], g, prefer, note, relaxed)


def alternatives(analysis: dict, target_length: float = 15.0, n: int = 3, prefer: str = "chorus") -> list:
    """Up to n good, non-overlapping CutSpecs from different sections; the first equals choose_cut()."""
    cands, g, note, relaxed = _rank(analysis, target_length, prefer)
    picked: list = []

    def free(c):
        return all(c["end"] <= p["start"] + 1e-6 or c["start"] >= p["end"] - 1e-6 for p in picked)

    for c in cands:
        if len(picked) >= n:
            break
        if free(c) and all(c["inst"] != p["inst"] for p in picked):
            picked.append(c)
    for c in cands:  # not enough sections: fill with any non-overlapping window
        if len(picked) >= n:
            break
        if free(c):
            picked.append(c)
    return [_spec(analysis, c, g, prefer, note, relaxed) for c in picked]


# ----------------------------------------------------------------------------------------- render

_SF_SUFFIXES = {".wav", ".flac", ".aif", ".aiff"}


def _song_audio(song_id: str) -> Path:
    song_dir = data_dir() / "songs" / song_id
    ana = song_dir / "analysis.json"
    if ana.exists():
        rel = json.loads(ana.read_text(encoding="utf-8")).get("audio_path")
        if rel and to_abs(rel).exists():
            return to_abs(rel)
    for ext in ("wav", "flac", "mp3", "m4a", "aac", "ogg"):
        p = song_dir / f"master.{ext}"
        if p.exists():
            return p
    raise FileNotFoundError(f"no audio for song {song_id!r} under {song_dir}")


def _read_soundfile(src: Path, start: float, n: int):
    import soundfile as sf

    with sf.SoundFile(str(src)) as f:
        if f.samplerate != SR:
            return None
        f.seek(max(0, int(round(start * SR))))
        return f.read(n, dtype="float32", always_2d=True)


def _read_ffmpeg(src: Path, start: float, n: int) -> np.ndarray:
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.6f}", "-i", str(src),
           "-t", f"{n / SR + 0.05:.6f}", "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-acodec", "pcm_f32le", "-"]
    res = subprocess.run(cmd, capture_output=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg could not decode {src.name}: {res.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(res.stdout, dtype="<f4").reshape(-1, 2)


def _read_segment(src: Path, start: float, n: int) -> np.ndarray:
    """n stereo float32 frames at 44.1 kHz from start (seconds); zero-padded past the end of the song."""
    x = None
    if src.suffix.lower() in _SF_SUFFIXES:
        try:
            x = _read_soundfile(src, start, n)
        except Exception:  # unreadable by libsndfile: ffmpeg decodes it
            x = None
    if x is None:
        x = _read_ffmpeg(src, start, n)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    elif x.shape[1] > 2:
        x = x[:, :2]
    out = np.zeros((n, 2), dtype=np.float32)
    m = min(n, len(x))
    out[:m] = x[:m]
    return out


def _apply_fades(x: np.ndarray, fade_in: float, fade_out: float) -> None:
    n = len(x)
    fi = min(n, max(2, int(round(fade_in * SR))))
    fo = min(n, max(2, int(round(fade_out * SR))))
    ramp_in = 0.5 - 0.5 * np.cos(np.pi * np.linspace(0.0, 1.0, fi))  # 0 -> 1, raised cosine
    x[:fi] *= ramp_in[:, None]
    ramp_out = 0.5 + 0.5 * np.cos(np.pi * np.linspace(0.0, 1.0, fo))  # 1 -> 0
    x[n - fo:] *= ramp_out[:, None]


def cut_filename(cut: dict) -> str:
    sid = re.sub(r"[^A-Za-z0-9_-]", "_", str(cut["song_id"]))
    return f"{sid}_{float(cut['start']):.2f}_{float(cut['end']):.2f}.wav"


def render_cut(cut: dict) -> dict:
    """Write the cut as a 44.1 kHz stereo 16-bit WAV under cuts/ (reused if present); return it with audio_path."""
    import soundfile as sf

    out = data_dir() / "cuts" / cut_filename(cut)
    if not (out.exists() and out.stat().st_size > 44):
        out.parent.mkdir(parents=True, exist_ok=True)
        start, end = float(cut["start"]), float(cut["end"])
        n = int(round((end - start) * SR))
        x = _read_segment(_song_audio(str(cut["song_id"])), start, n)
        _apply_fades(x, float(cut.get("fade_in", FADE_IN)), float(cut.get("fade_out", FADE_OUT_MIN)))
        tmp = out.with_name(f".{out.stem}.{uuid.uuid4().hex}.tmp.wav")
        try:
            sf.write(str(tmp), x, SR, subtype="PCM_16")
            os.replace(tmp, out)  # atomic: parallel renders of the same cut never see a half file
        finally:
            if tmp.exists():
                tmp.unlink()
    res = dict(cut)
    res["audio_path"] = to_rel(out)
    return res


# -------------------------------------------------------------------------------------------- CLI


def load_analysis(song_id: str) -> dict:
    return json.loads((data_dir() / "songs" / song_id / "analysis.json").read_text(encoding="utf-8"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cutter.cut", description="Pick (and render) the musical cut.")
    ap.add_argument("--song", required=True, help="song_id under data/songs/")
    ap.add_argument("--length", type=float, default=15.0, help="target length in seconds (the clip's length)")
    ap.add_argument("--prefer", default="chorus", help="section to prefer (intro, verse, chorus, bridge, outro)")
    ap.add_argument("--render", action="store_true", help="also write the WAV under data/cuts/")
    ap.add_argument("--alternatives", type=int, default=0, metavar="N", help="print N alternatives instead")
    a = ap.parse_args(argv)
    analysis = load_analysis(a.song)
    if a.alternatives:
        cuts = alternatives(analysis, a.length, n=a.alternatives, prefer=a.prefer)
        if a.render:
            cuts = [render_cut(c) for c in cuts]
        print(json.dumps(cuts, ensure_ascii=False, indent=2))
    else:
        cut = choose_cut(analysis, a.length, prefer=a.prefer)
        if a.render:
            cut = render_cut(cut)
        print(json.dumps(cut, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
