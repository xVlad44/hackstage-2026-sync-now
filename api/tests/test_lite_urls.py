"""`video_lite_url`: the light copy of a montage (<name>.lite.mp4, written by sync/lite.py) beside every `video_url`
and every sale's `video_path`. One helper, api.jobs.lite_url; the address is set only when the copy is on disk."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.jobs import lite_rel_path, lite_url
from test_commerce import CATALOGUE, sale
from test_media import Seats, make_cut, wait_job

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not on PATH")


@pytest.fixture()
def lite_data(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "data"
    for sub in ("clips/preloaded", "renders", "cuts"):
        (d / sub).mkdir(parents=True)
    monkeypatch.setenv("SYNC_NOW_DATA", str(d))
    monkeypatch.setenv("SYNC_NOW_WEB_DIST", str(tmp_path / "no-dist"))
    monkeypatch.delenv("SYNC_NOW_ACCESS_KEY", raising=False)
    monkeypatch.delenv("SYNC_NOW_PUBLIC_BASE", raising=False)
    return d


@pytest.fixture(scope="module")
def small_video(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("lite") / "small.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x288:rate=30:duration=1",
                    "-pix_fmt", "yuv420p", "-y", str(out)], check=True)
    return out


def _older(path: Path, than: Path) -> None:
    t = than.stat().st_mtime_ns - 5_000_000_000
    os.utime(path, ns=(t, t))


def test_lite_url_helper(lite_data):
    full = lite_data / "renders" / "r_abc.mp4"
    full.write_bytes(b"full")
    assert lite_url("renders/r_abc.mp4") is None  # no light copy yet
    lite = lite_data / "renders" / "r_abc.lite.mp4"
    lite.write_bytes(b"lite")
    assert lite_url("renders/r_abc.mp4") == "/media/renders/r_abc.lite.mp4"
    assert lite_url("/renders/r_abc.mp4") == "/media/renders/r_abc.lite.mp4"
    _older(lite, full)  # left from an earlier file at that name
    assert lite_url("renders/r_abc.mp4") is None
    (lite_data / "clips" / "c_1.mov").write_bytes(b"clip")
    assert lite_rel_path("clips/c_1.mov") == "clips/lite/c_1.lite.mp4"  # out of the clips folder's own listing
    assert lite_rel_path("renders/r_abc.mp4") == "renders/r_abc.lite.mp4"
    (lite_data / "clips" / "lite").mkdir()
    (lite_data / "clips" / "lite" / "c_1.lite.mp4").write_bytes(b"lite")
    assert lite_url("clips/c_1.mov") == "/media/clips/lite/c_1.lite.mp4"
    for bad in (None, "", "songs/x/master.wav", "renders/missing.mp4", "renders/../../outside.mp4"):
        assert lite_url(bad) is None


def _render_client(lite_data, monkeypatch, small_video):
    seats = Seats(monkeypatch, lite_data, small_video)
    shutil.copy(small_video, lite_data / "clips/preloaded/a_first.mp4")
    from api.main import app

    return TestClient(app), seats


def _start(client) -> str:
    r = client.post("/api/render", json={"clip_path": "clips/preloaded/a_first.mp4", "cut": make_cut("demo-01")})
    assert r.status_code == 200, r.text
    return r.json()["job_id"]


def test_render_job_carries_video_lite_url(lite_data, monkeypatch, small_video):
    client, seats = _render_client(lite_data, monkeypatch, small_video)
    job_id = _start(client)
    job = wait_job(client, job_id)
    assert job["status"] == "done" and job["video_url"] == f"/media/renders/{job_id}.mp4"
    assert job["video_lite_url"] is None  # the stand-in renderer wrote no light copy
    shutil.copy(small_video, lite_data / "renders" / f"{job_id}.lite.mp4")
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["video_lite_url"] == f"/media/renders/{job_id}.lite.mp4"
    r = client.get(job["video_lite_url"], headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and r.headers["content-type"] == "video/mp4"
    assert seats.calls["render"]


def test_failed_job_has_no_lite_url(lite_data, monkeypatch, small_video):
    client, seats = _render_client(lite_data, monkeypatch, small_video)

    def boom(job):
        raise RuntimeError("encoder exploded")

    seats.render_hook = boom
    job = wait_job(client, _start(client))
    assert job["status"] == "failed" and job["video_url"] is None and job["video_lite_url"] is None


@pytest.fixture()
def commerce(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path))
    monkeypatch.delenv("SYNC_NOW_PUBLIC_BASE", raising=False)
    (tmp_path / "catalogue.json").write_text(json.dumps(CATALOGUE), encoding="utf-8")
    for i, song in enumerate(CATALOGUE["songs"]):
        d = tmp_path / "songs" / song["song_id"]
        d.mkdir(parents=True)
        (d / "analysis.json").write_text(json.dumps({
            "song_id": song["song_id"], "title": f"Piesa de test {i}", "artist": "Ton de probă",
            "tempo_bpm": 100.0 + i, "duration": 90.0, "features": {"energy": 0.5, "moods": ["warm"]},
        }), encoding="utf-8")
    (tmp_path / "renders").mkdir()
    from api.routes_commerce import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app, base_url="http://192.168.43.10:8000"), tmp_path


def test_sales_carry_video_lite_url(commerce):
    client, data = commerce
    s = sale(client)  # video_path renders/r_001.mp4, not on disk
    assert s["video_path"] == "renders/r_001.mp4" and s["video_lite_url"] is None
    (data / "renders" / "r_001.mp4").write_bytes(b"full")
    (data / "renders" / "r_001.lite.mp4").write_bytes(b"lite")
    want = "/media/renders/r_001.lite.mp4"
    assert client.get(f"/api/sales/{s['sale_id']}").json()["video_lite_url"] == want
    listed = {r["sale_id"]: r for r in client.get("/api/sales").json()}
    assert listed[s["sale_id"]]["video_lite_url"] == want
    pending = sale(client, category="alcohol", song="t-new")  # waits for the label: the consoles' pending list
    for r in client.get("/api/sales", params={"status": pending["status"]}).json():
        assert r["video_lite_url"] == want


def test_uploaded_clip_gets_a_light_copy(lite_data, monkeypatch, small_video):
    client, seats = _render_client(lite_data, monkeypatch, small_video)
    with open(small_video, "rb") as fh:
        up = client.post("/api/clips", files={"file": ("clip.mov", fh, "video/quicktime")}).json()
    assert up["clip_path"].startswith("clips/c_") and up["url"] == f"/media/{up['clip_path']}"
    assert "clip_lite_url" in up  # null at once: the copy is made on its own thread
    lite = lite_data / "clips" / "lite" / f"{up['clip_id']}.lite.mp4"
    t_end = time.time() + 20
    while not lite.is_file() and time.time() < t_end:
        time.sleep(0.05)
    assert lite.is_file()
    time.sleep(0.2)
    res = client.post("/api/match-and-render", json={"brief": "o cană", "clip_id": up["clip_id"]}).json()
    assert res["clip_url"] == up["url"] and res["clip_lite_url"] == f"/media/clips/lite/{up['clip_id']}.lite.mp4"
    assert res["clip_path"] == up["clip_path"]  # the clip id still finds the clip itself, never its light copy
    assert all(r["clip_path"] == up["clip_path"] for r in seats.calls["render"])
    r = client.get(res["clip_lite_url"], headers={"Range": "bytes=0-99"})
    assert r.status_code == 206
    assert client.get("/api/health").json()["clips"] == 1  # the light copy is not counted as a clip
