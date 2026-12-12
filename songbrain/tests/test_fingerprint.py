"""songbrain/fingerprint.py on generated sound only: seeded note sequences, indexed in a temporary data directory."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth_songs as S  # noqa: E402

from songbrain import fingerprint as F  # noqa: E402

pytestmark = pytest.mark.skipif(S.FFMPEG is None, reason="ffmpeg not on PATH")

SEEDS = {"synth-1": 11, "synth-2": 22, "synth-3": 33, "synth-4": 44}
LENGTHS = {"synth-1": 45.0, "synth-2": 52.0, "synth-3": 60.0, "synth-4": 40.0}


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    """Four songs (one stored as AAC in .m4a) indexed under a temporary data directory."""
    data = tmp_path_factory.mktemp("fp") / "data"
    mp = pytest.MonkeyPatch()
    mp.setenv("SYNC_NOW_DATA", str(data))
    for i, (song_id, seed) in enumerate(SEEDS.items()):
        S.write_song_folder(data / "songs", song_id, S.song(seed, LENGTHS[song_id]), f"Piesa {i + 1}",
                            ext=".m4a" if song_id == "synth-2" else ".wav")
    (data / "songs" / "fara-master").mkdir()  # a folder without a master file is not a song
    F.build_index()
    yield data
    mp.undo()


def excerpt(song_id: str, start: float, seconds: float) -> np.ndarray:
    y = S.song(SEEDS[song_id], LENGTHS[song_id])
    return y[int(start * S.SR): int((start + seconds) * S.SR)]


@pytest.mark.parametrize("song_id,start,snr", [("synth-3", 17.37, 10.0), ("synth-1", 3.0, 5.0),
                                               ("synth-4", 22.5, 20.0)])
def test_excerpt_in_a_video_is_found_with_its_offset(lib, tmp_path, song_id, start, snr):
    clip = S.to_mp4(S.add_noise(excerpt(song_id, start, 15.0), snr, seed=7), tmp_path / "clip.mp4")
    F.get_index()  # in memory before timing, as on the server
    t0 = time.perf_counter()
    r = F.match_file(clip)
    took = time.perf_counter() - t0
    assert r["found"] is True
    best = r["matches"][0]
    assert best["song_id"] == song_id and best["found"] is True
    assert abs(best["offset_s"] - start) < 0.5
    assert abs(best["song_start_s"] - (start + best["clip_start_s"])) < 0.5
    assert best["clip_end_s"] <= r["clip_seconds"] + 0.01 and best["song_end_s"] > best["song_start_s"]
    assert best["title"].startswith("Piesa ") and best["artist"] == "Artist Exemplu"
    assert 0.5 <= best["confidence"] <= 1.0
    assert best["hits"] >= F.MIN_HITS
    assert all(m["found"] is False for m in r["matches"][1:])
    assert took < 2.0


def test_song_stored_as_m4a_and_clip_at_low_bitrate(lib, tmp_path):
    clip = S.to_mp4(excerpt("synth-2", 31.0, 12.0), tmp_path / "low.mp4", bitrate="64k")
    r = F.match_file(clip)
    assert r["found"] and r["matches"][0]["song_id"] == "synth-2"
    assert abs(r["matches"][0]["offset_s"] - 31.0) < 0.5


def test_audio_only_file_matches(lib, tmp_path):
    wav = tmp_path / "clip.wav"
    import soundfile as sf
    sf.write(wav, excerpt("synth-4", 8.0, 10.0), S.SR)
    r = F.match_file(wav)
    assert r["found"] and r["matches"][0]["song_id"] == "synth-4"
    assert abs(r["matches"][0]["offset_s"] - 8.0) < 0.5


@pytest.mark.parametrize("seed", [99, 123, 456])
def test_unrelated_sound_is_not_found(lib, tmp_path, seed):
    """A song that is not in the index (same generator, other seed), with noise on top."""
    clip = S.to_mp4(S.add_noise(S.song(seed, 15.0), 10.0, seed=seed), tmp_path / "other.mp4")
    r = F.match_file(clip)
    assert r["found"] is False
    assert all(m["found"] is False for m in r["matches"])


def test_plain_noise_is_not_found(lib, tmp_path):
    rng = np.random.default_rng(3)
    clip = S.to_mp4((0.3 * rng.standard_normal(12 * S.SR)).astype(np.float32), tmp_path / "noise.mp4")
    assert F.match_file(clip)["found"] is False


def test_video_without_audio_stream(lib, tmp_path):
    clip = S.to_mp4(None, tmp_path / "mut.mp4", seconds=5)
    with pytest.raises(F.DetectError) as err:
        F.match_file(clip)
    assert err.value.code == "no_audio"
    assert "sunet" in err.value.message


def test_clip_under_three_seconds(lib, tmp_path):
    clip = S.to_mp4(excerpt("synth-1", 5.0, 2.0), tmp_path / "scurt.mp4")
    with pytest.raises(F.DetectError) as err:
        F.match_file(clip)
    assert err.value.code == "too_short"
    assert "3 secunde" in err.value.message


def test_silence(lib, tmp_path):
    clip = S.to_mp4(np.zeros(6 * S.SR, np.float32), tmp_path / "liniste.mp4")
    with pytest.raises(F.DetectError) as err:
        F.match_file(clip)
    assert err.value.code == "silent"


def test_unreadable_file(lib, tmp_path):
    bad = tmp_path / "nu-e-video.mp4"
    bad.write_bytes(b"not a media file at all" * 100)
    with pytest.raises(F.DetectError) as err:
        F.match_file(bad)
    assert err.value.code == "unreadable"


@pytest.mark.parametrize("step", ["probe", "decode"])
def test_a_hung_ffprobe_or_ffmpeg_is_unreadable(lib, tmp_path, monkeypatch, step):
    """subprocess.TimeoutExpired never escapes: it is DetectError("unreadable") with a Romanian message."""
    clip = S.to_mp4(excerpt("synth-1", 3.0, 6.0), tmp_path / "lent.mp4")
    real = subprocess.run

    def run(cmd, *args, **kwargs):
        if (cmd[0] == "ffprobe") == (step == "probe"):
            raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout"))
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(F.subprocess, "run", run)
    with pytest.raises(F.DetectError) as err:
        F.match_file(clip)
    assert err.value.code == "unreadable"
    assert "la timp" in err.value.message and "!" not in err.value.message
    with pytest.raises(F.DetectError):
        F.has_audio_stream(clip) if step == "probe" else F.decode(clip)


def test_status_reads_the_manifest(lib):
    st = F.status()
    assert st["songs_indexed"] == 4 and st["songs_available"] == 4
    assert st["building"] is False and st["built_at"]
    assert (lib / "fingerprints" / "manifest.json").is_file()


def test_rebuild_only_redoes_changed_songs(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("SYNC_NOW_DATA", str(data))
    for song_id, seed in (("a", 1), ("b", 2), ("c", 3)):
        S.write_song_folder(data / "songs", song_id, S.song(seed, 20.0), song_id.upper())
    done: list[str] = []
    idx = F.build_index(log=done.append)
    assert len(done) == 3 and len(idx.songs) == 3
    done.clear()
    F.build_index(log=done.append)
    assert done == []  # nothing changed
    master = data / "songs" / "b" / "master.wav"
    S.write_song_folder(data / "songs", "b", S.song(22, 20.0), "B")
    os.utime(master, ns=(time.time_ns(), time.time_ns() + 10**9))
    idx = F.get_index()  # a changed master is picked up by the next match
    assert [x["song_id"] for x in idx.songs] == ["a", "b", "c"]
    done.clear()
    import shutil
    shutil.rmtree(data / "songs" / "c")
    idx = F.build_index(log=done.append)
    assert done == [] and [x["song_id"] for x in idx.songs] == ["a", "b"]
    assert not (data / "fingerprints" / "c.npz").exists()
    done.clear()
    F.build_index(force=True, log=done.append)
    assert len(done) == 2


def test_nothing_is_built_at_import(tmp_path):
    data = tmp_path / "data"
    env = {**os.environ, "SYNC_NOW_DATA": str(data)}
    root = Path(__file__).resolve().parents[2]
    subprocess.run([sys.executable, "-c", "import songbrain.fingerprint"], cwd=root, env=env, check=True)
    assert not (data / "fingerprints").exists()


def test_an_empty_library_finds_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path / "data"))
    clip = S.to_mp4(S.song(5, 6.0), tmp_path / "x.mp4")
    r = F.match_file(clip)
    assert r["found"] is False and r["matches"] == [] and r["songs_indexed"] == 0


def test_found_exactly_when_confidence_reaches_half():
    for hits in range(0, 200, 3):
        for other in range(0, 80, 4):
            found = hits >= F.MIN_HITS and hits >= F.MIN_RATIO * max(other, 1)
            c = F.confidence(hits, other)
            assert 0.0 <= c <= 1.0
            assert found == (F.confidence(hits, other) >= 0.5) or abs(c - 0.5) < 0.002
