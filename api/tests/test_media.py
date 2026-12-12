"""Tests for the media half of the API. Seats are replaced by stand-ins, so these pass whether or not the real
songbrain, cutter and sync exist yet. Media is generated here with ffmpeg; nothing is downloaded."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.jobs import recent_songs
from api.main import app

FFMPEG = shutil.which("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not on PATH")


@pytest.fixture(scope="session")
def tiny_video(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("media") / "tiny.mp4"
    subprocess.run(
        [FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x288:rate=30:duration=1",
         "-pix_fmt", "yuv420p", "-y", str(out)],
        check=True,
    )
    return out


@pytest.fixture()
def data(tmp_path, monkeypatch, tiny_video) -> Path:
    d = tmp_path / "data"
    for sub in ("clips/preloaded", "renders", "cuts", "songs/demo-01"):
        (d / sub).mkdir(parents=True)
    (d / "songs/demo-01/analysis.json").write_text("{}")
    shutil.copy(tiny_video, d / "clips/preloaded/a_first.mp4")
    shutil.copy(tiny_video, d / "clips/preloaded/b_second.mp4")
    monkeypatch.setenv("SYNC_NOW_DATA", str(d))
    monkeypatch.setenv("SYNC_NOW_WEB_DIST", str(tmp_path / "no-dist"))
    monkeypatch.delenv("SYNC_NOW_ACCESS_KEY", raising=False)  # the laptop's .env may switch the demo gate on
    return d


@pytest.fixture()
def client(data) -> TestClient:
    recent_songs.clear()  # the memory of recently shown songs is process-wide
    yield TestClient(app)
    recent_songs.clear()


def make_cut(song_id: str, with_audio: bool = False) -> dict:
    cut = {"song_id": song_id, "start": 48.5, "end": 56.5, "length": 8.0, "fade_in": 0.02, "fade_out": 0.35,
           "beats": [0.0, 0.6], "downbeats": [0.0], "reason": "chorus"}
    if with_audio:
        cut["audio_path"] = f"cuts/{song_id}.wav"
    return cut


class Seats:
    """Stand-in seats installed into sys.modules; records calls."""

    def __init__(self, monkeypatch, data: Path, tiny_video: Path):
        self.calls: dict[str, list] = {"match": [], "render": [], "render_cut": [], "explain": []}
        self.render_hook = None
        self.data = data
        self.explain_backend: str | None = None  # the stand-in explainer is off unless a test turns it on
        self.explain_hook = None
        self.match_explain: dict | None = None  # what the stand-in matcher returns as its model pick, if any
        self.next_ids: list[list[str]] = []  # song ids the stand-in matcher returns, one list per call
        self.categories_seen: list = []  # the `categories` list of each match call
        self.match_extra: dict = {}  # extra fields the stand-in matcher returns (detected_category, ...)

        def select_backend():
            return self.explain_backend, None if self.explain_backend else "niciun model nu este pornit"

        def explain(brief=None, clip_path=None, customer_kind="agency", candidates=None):
            self.calls["explain"].append({"brief": brief, "clip_path": clip_path, "customer_kind": customer_kind,
                                          "candidates": candidates})
            if self.explain_hook:
                self.explain_hook()
            return {"source": "model", "backend": self.explain_backend, "model": "stand-in", "saw_frames": True,
                    "clip_summary": "O cană pe o masă.", "note": None, "elapsed_s": 0.01,
                    "songs": [{"song_id": c["song_id"], "fit": 0.8, "reason": f"Motiv pentru {c['song_id']}."}
                              for c in candidates or []]}

        def match(brief=None, clip_path=None, customer_kind="agency", clip_length=None, category=None, recent=None,
                  categories=None):
            self.categories_seen.append(categories)
            call = {"brief": brief, "clip_path": clip_path, "customer_kind": customer_kind, "clip_length": clip_length}
            if category is not None:
                call["category"] = category
            if recent is not None:
                call["recent"] = recent
            self.calls["match"].append(call)
            ids = self.next_ids.pop(0) if self.next_ids else [f"demo-0{i}" for i in (1, 2, 3)]
            result = {"candidates": [
                {"song_id": sid, "score": 0.9 - i / 10, "reasons": ["test"], "cut": make_cut(sid)}
                for i, sid in enumerate(ids, 1)
            ]}
            if self.match_explain is not None:
                result["explain"] = dict(self.match_explain)
            result.update(self.match_extra)
            return result

        def render_cut(cut):
            self.calls["render_cut"].append(cut)
            wav = data / "cuts" / f"{cut['song_id']}.wav"
            wav.write_bytes(b"RIFF" + b"\0" * 200)
            return {**cut, "audio_path": f"cuts/{wav.name}"}

        def render(job):
            self.calls["render"].append(job)
            if self.render_hook:
                self.render_hook(job)
            out = data / "renders" / f"{job['job_id']}.mp4"
            shutil.copy(tiny_video, out)
            return {"job_id": job["job_id"], "status": "done", "video_path": f"renders/{out.name}",
                    "duration": 1.0, "shots": [{"src_start": 0, "src_end": 1, "dst_start": 0, "dst_end": 1}],
                    "elapsed_s": 0.01, "error": None}

        for name, attrs in {
            "songbrain.match": {"match": match},
            "cutter.cut": {"render_cut": render_cut, "choose_cut": lambda a, **k: make_cut("x")},
            "sync.render": {"render": render},
            "sync.clipinfo": {"describe": lambda p: {}},
            "songbrain.explain": {"explain": explain, "select_backend": select_backend},
        }.items():
            mod = types.ModuleType(name)
            for k, v in attrs.items():
                setattr(mod, k, v)
            monkeypatch.setitem(sys.modules, name, mod)


@pytest.fixture()
def seats(monkeypatch, data, tiny_video) -> Seats:
    return Seats(monkeypatch, data, tiny_video)


def wait_job(client: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    t_end = time.time() + timeout
    while time.time() < t_end:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish")


def upload(client: TestClient, path: Path, name: str = "clip.mp4", ctype: str = "video/mp4"):
    with open(path, "rb") as fh:
        return client.post("/api/clips", files={"file": (name, fh, ctype)})


# ---------------------------------------------------------------- upload


def test_upload_clip(client, data, tiny_video):
    r = upload(client, tiny_video)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["clip_id"].startswith("c_")
    assert body["clip_path"] == f"clips/{body['clip_id']}.mp4"
    assert abs(body["duration"] - 1.0) < 0.1
    assert (data / body["clip_path"]).stat().st_size == tiny_video.stat().st_size
    assert body["url"] == f"/media/{body['clip_path']}"


def test_upload_keeps_iphone_mov_suffix(client, tiny_video):
    r = upload(client, tiny_video, name="IMG_0001.MOV", ctype="video/quicktime")
    assert r.status_code == 200, r.text
    assert r.json()["clip_path"].endswith(".mov")


def test_upload_rejects_non_video_and_missing_field(client, data, tmp_path):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video at all")
    r = upload(client, junk)
    assert r.status_code == 422
    assert not any(p.name.startswith("c_") for p in (data / "clips").iterdir())
    r = client.post("/api/clips", files={"other": ("a.mp4", b"x", "video/mp4")})
    assert r.status_code == 422


def test_preloaded_clips(client):
    clips = client.get("/api/preloaded-clips").json()["clips"]
    assert [c["file"] for c in clips] == ["a_first.mp4", "b_second.mp4"]
    assert clips[0]["url"] == "/media/clips/preloaded/a_first.mp4"
    assert clips[0]["clip_path"] == "clips/preloaded/a_first.mp4"
    assert abs(clips[0]["duration"] - 1.0) < 0.1


# ---------------------------------------------------------------- media ranges


@pytest.mark.parametrize("rel,ctype", [
    ("renders/r_x.mp4", "video/mp4"),
    ("clips/c_x.mov", "video/quicktime"),
    ("cuts/demo.wav", "audio/wav"),
])
def test_media_range(client, data, rel, ctype):
    payload = bytes(range(256)) * 40
    (data / rel).write_bytes(payload)
    full = client.get(f"/media/{rel}")
    assert full.status_code == 200
    assert full.headers["content-type"].startswith(ctype)
    assert full.headers["accept-ranges"] == "bytes"
    assert full.content == payload

    r = client.get(f"/media/{rel}", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206
    assert r.headers["content-range"] == f"bytes 0-99/{len(payload)}"
    assert r.headers["content-length"] == "100"
    assert r.headers["content-type"].startswith(ctype)
    assert r.content == payload[:100]

    # Safari's probe and a mid-file seek
    r = client.get(f"/media/{rel}", headers={"Range": "bytes=0-1"})
    assert r.status_code == 206 and r.content == payload[:2]
    r = client.get(f"/media/{rel}", headers={"Range": "bytes=5000-"})
    assert r.status_code == 206
    assert r.headers["content-range"] == f"bytes 5000-{len(payload) - 1}/{len(payload)}"
    assert r.content == payload[5000:]

    h = client.head(f"/media/{rel}")
    assert h.status_code == 200 and h.headers["content-length"] == str(len(payload))


def test_media_unknown_and_outside(client, data):
    assert client.get("/media/songs/demo-01/analysis.json").status_code == 404
    assert client.get("/media/renders/nope.mp4").status_code == 404
    assert client.get("/media/renders/%2e%2e/songs/demo-01/analysis.json").status_code == 404


# ---------------------------------------------------------------- match


def test_match_with_brief(client, seats):
    r = client.post("/api/match", json={"brief": "promo de toamnă", "customer_kind": "agency"})  # no recent yet
    assert r.status_code == 200, r.text
    assert len(r.json()["candidates"]) == 3
    assert seats.calls["match"][-1] == {"brief": "promo de toamnă", "clip_path": None,
                                        "customer_kind": "agency", "clip_length": None}


def test_match_with_clip(client, seats, tiny_video):
    clip = upload(client, tiny_video).json()
    r = client.post("/api/match", json={"clip_id": clip["clip_id"], "customer_kind": "festival_sponsor"})
    assert r.status_code == 200, r.text
    call = seats.calls["match"][-1]
    assert call["clip_path"] == clip["clip_path"] and abs(call["clip_length"] - 1.0) < 0.1
    assert call["brief"] is None and call["customer_kind"] == "festival_sponsor"


def test_match_needs_brief_or_clip(client, seats):
    assert client.post("/api/match", json={"customer_kind": "agency"}).status_code == 422
    assert client.post("/api/match", json={"clip_id": "c_missing", "customer_kind": "agency"}).status_code == 404
    assert client.post("/api/match", json={"clip_path": "../etc/passwd", "customer_kind": "agency"}).status_code == 400


# ---------------------------------------------------------------- render jobs


def test_render_job_lifecycle(client, seats):
    r = client.post("/api/render", json={"clip_path": "clips/preloaded/a_first.mp4",
                                         "cut": make_cut("demo-01", with_audio=False)})
    assert r.status_code == 200, r.text
    job_id = r.json()["job_id"]
    job = wait_job(client, job_id)
    assert job["status"] == "done", job
    assert job["video_url"] == f"/media/renders/{job_id}.mp4"
    assert job["error"] is None and job["duration"] == 1.0
    # the cut had no wav, so the job asked cutter.cut.render_cut for it first
    assert seats.calls["render_cut"] and seats.calls["render"][-1]["cut"]["audio_path"] == "cuts/demo-01.wav"
    assert seats.calls["render"][-1]["output"] == {"width": 1080, "height": 1920, "fps": 30}
    v = client.get(job["video_url"], headers={"Range": "bytes=0-99"})
    assert v.status_code == 206 and v.headers["content-type"] == "video/mp4"


def test_render_job_error_lands_in_job(client, seats):
    def boom(job):
        raise RuntimeError("encoder exploded")

    seats.render_hook = boom
    job_id = client.post("/api/render", json={"clip_path": "clips/preloaded/a_first.mp4",
                                              "cut": make_cut("demo-02")}).json()["job_id"]
    job = wait_job(client, job_id)
    assert job["status"] == "failed"
    assert job["error"] == "render_failed"  # a stable code
    assert job["message"] == ("Nu am putut face montajul cu această piesă. Încearcă altă piesă sau alege un clip "
                              "pregătit.")
    assert "sync.render.render" in job["detail"] and "encoder exploded" in job["detail"]  # technical: detail only
    assert job["video_url"] is None


def test_unknown_job_404(client):
    assert client.get("/api/jobs/r_nope").status_code == 404


def test_match_and_render_fans_out_at_once(client, seats):
    barrier = threading.Barrier(3, timeout=5)
    seats.render_hook = lambda job: barrier.wait()  # passes only if all three renders run together
    r = client.post("/api/match-and-render", json={"brief": "cafenea", "customer_kind": "agency"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["preloaded"] is True and body["clip_path"] == "clips/preloaded/a_first.mp4"
    assert body["clip_url"] == "/media/clips/preloaded/a_first.mp4"
    ids = [c["job_id"] for c in body["candidates"]]
    assert len(set(ids)) == 3
    jobs = [wait_job(client, i) for i in ids]
    assert all(j["status"] == "done" for j in jobs), jobs
    assert [j["song_id"] for j in jobs] == ["demo-01", "demo-02", "demo-03"]
    # brief only: the matcher gets no clip, but the length of the clip it will play over
    call = seats.calls["match"][-1]
    assert call["clip_path"] is None and abs(call["clip_length"] - 1.0) < 0.1


def test_match_and_render_named_preloaded_and_own_clip(client, seats, tiny_video):
    r = client.post("/api/match-and-render", json={"brief": "x", "preloaded": "b_second", "customer_kind": "agency"})
    assert r.status_code == 200 and r.json()["clip_path"] == "clips/preloaded/b_second.mp4"
    clip = upload(client, tiny_video).json()
    r = client.post("/api/match-and-render", json={"clip_id": clip["clip_id"], "customer_kind": "agency"})
    body = r.json()
    assert body["preloaded"] is False and body["clip_path"] == clip["clip_path"]
    assert seats.calls["match"][-1]["clip_path"] == clip["clip_path"]
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


# ---------------------------------------------------------------- explain (the model's reasons, later)


def wait_explain(client: TestClient, explain_id: str, timeout: float = 5.0) -> dict:
    t_end = time.time() + timeout
    while time.time() < t_end:
        rec = client.get(f"/api/explain/{explain_id}").json()
        if rec["status"] != "running":
            return rec
        time.sleep(0.02)
    raise AssertionError(f"explain {explain_id} did not finish")


def test_explain_off_answers_at_once(client, seats):
    body = client.post("/api/match-and-render", json={"brief": "cafea", "customer_kind": "agency"}).json()
    assert body["explain_id"]
    rec = client.get(f"/api/explain/{body['explain_id']}").json()
    assert rec["status"] == "off" and rec["note"]
    assert seats.calls["explain"] == []  # no thread, no call
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_explain_runs_in_background_and_does_not_hold_the_match(client, seats):
    seats.explain_backend = "cli"
    gate = threading.Event()
    seats.explain_hook = lambda: gate.wait(5)
    t0 = time.perf_counter()
    r = client.post("/api/match-and-render", json={"brief": "cafea", "customer_kind": "festival_sponsor"})
    assert r.status_code == 200 and time.perf_counter() - t0 < 2.0
    body = r.json()
    assert client.get(f"/api/explain/{body['explain_id']}").json()["status"] == "running"
    gate.set()
    rec = wait_explain(client, body["explain_id"])
    assert rec["status"] == "done" and rec["source"] == "model" and rec["backend"] == "cli"
    assert rec["clip_summary"] == "O cană pe o masă."
    assert [s["song_id"] for s in rec["songs"]] == ["demo-01", "demo-02", "demo-03"]
    call = seats.calls["explain"][-1]
    assert call["brief"] == "cafea" and call["customer_kind"] == "festival_sponsor"
    assert call["clip_path"] == "clips/preloaded/a_first.mp4"  # the clip the video plays over
    assert all("job_id" not in c and "cut" in c for c in call["candidates"])
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_explain_failure_is_reported_not_raised(client, seats):
    seats.explain_backend = "api"

    def boom():
        raise RuntimeError("model down")

    seats.explain_hook = boom
    body = client.post("/api/match-and-render", json={"brief": "x", "customer_kind": "agency"}).json()
    rec = wait_explain(client, body["explain_id"])
    assert rec["status"] == "failed" and rec["error"] == "explain_failed" and "model down" in rec["detail"]
    assert "model down" not in rec["message"] and "RuntimeError" not in rec["message"]
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_explain_missing_module_is_off(client, seats, monkeypatch):
    monkeypatch.setitem(sys.modules, "songbrain.explain", None)
    body = client.post("/api/match-and-render", json={"brief": "x", "customer_kind": "agency"}).json()
    assert client.get(f"/api/explain/{body['explain_id']}").json()["status"] == "off"
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_category_id_and_the_list_reach_the_matcher(client, seats):
    r = client.post("/api/match", json={"brief": "black friday", "customer_kind": "agency", "category": "tech"})
    assert r.status_code == 200, r.text
    assert seats.calls["match"][-1]["category"] == "tech"
    listed = seats.categories_seen[-1]
    assert {"id": "coffee", "label": "Cafea"} in listed and {"id": "tech", "label": "Tehnologie"} in listed
    assert all(set(c) == {"id", "label"} for c in listed)
    body = client.post("/api/match-and-render", json={"brief": "x", "customer_kind": "agency",
                                                      "category": "coffee"}).json()
    assert seats.calls["match"][-1]["category"] == "coffee"
    client.post("/api/match", json={"brief": "x", "customer_kind": "agency", "category": "no-such-id"})
    assert "category" not in seats.calls["match"][-1]  # unknown ids are not passed on
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


DETECTED = {"id": "coffee", "label": "Cafea", "source": "model", "confidence": 0.8, "why": "o ceașcă de espresso"}


def test_responses_carry_the_detected_category(client, seats):
    seats.match_extra = {"detected_category": DETECTED, "category_used": "coffee"}
    r = client.post("/api/match", json={"brief": "espresso", "customer_kind": "agency"}).json()
    assert r["detected_category"] == DETECTED and r["category_used"] == "coffee"
    body = client.post("/api/match-and-render", json={"brief": "espresso", "customer_kind": "agency"}).json()
    assert body["detected_category"] == DETECTED and body["category_used"] == "coffee"
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_category_conflict_reaches_both_responses_and_the_log(client, seats, data):
    conflict = {"sent": "coffee", "detected": "soft_drinks"}
    seats.match_extra = {"category_used": "soft_drinks", "category_conflict": conflict}
    r = client.post("/api/match", json={"brief": "x", "customer_kind": "agency", "category": "coffee"}).json()
    assert r["category_conflict"] == conflict and r["category_used"] == "soft_drinks"
    body = client.post("/api/match-and-render", json={"brief": "x", "customer_kind": "agency",
                                                      "category": "coffee"}).json()
    assert body["category_conflict"] == conflict
    last = json.loads((data / "logs" / "match.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert last["category_conflict"] == conflict
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_log_line_carries_the_two_calls(client, seats, data):
    seats.match_explain = {**PICKED, "look": "ok", "look_elapsed_s": 2.4, "pick_elapsed_s": 5.1}
    body = client.post("/api/match-and-render", json={"brief": "x", "customer_kind": "agency"}).json()
    last = json.loads((data / "logs" / "match.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert (last["look"], last["look_elapsed_s"], last["pick_elapsed_s"]) == ("ok", 2.4, 5.1)
    seats.match_explain = None
    client.post("/api/match", json={"brief": "x", "customer_kind": "agency"})
    last = json.loads((data / "logs" / "match.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert last["look"] == "none" and last["look_elapsed_s"] is None and last["pick_elapsed_s"] is None
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_category_list_order(client, seats):
    client.post("/api/match", json={"brief": "x", "customer_kind": "agency"})
    from api.commerce.labels import CATEGORIES

    # The matcher gets every category, in the labels' own order (their grouping is checked by their own tests).
    sent = seats.categories_seen[-1]
    assert [c["id"] for c in sent] == list(CATEGORIES)
    assert all(c["label"] == CATEGORIES[c["id"]][0] for c in sent)


def test_fields_exist_even_when_the_matcher_gives_none(client, seats):
    r = client.post("/api/match", json={"brief": "x", "customer_kind": "agency"}).json()
    assert r["detected_category"] == {"id": None, "label": None, "source": None, "confidence": None, "why": None}
    assert r["category_used"] == "other" and r["category_conflict"] is None  # never null: nothing told, ask
    assert r["category_confirm"] == {"needed": True, "reason": "no_signal", "suggestions": [], "basis": "none"}
    assert r["picked_by"] == "features" and r["picked_by_label"] == "Piese alese după măsurători audio"
    assert r["pinned_label"] is None and r["clip_trimmed_to_s"] is None
    assert [(c["reason_main"], c["reasons_more"]) for c in r["candidates"]] == [("test", [])] * 3
    r = client.post("/api/match", json={"brief": "x", "customer_kind": "agency", "category": "tech"}).json()
    assert r["category_used"] == "tech"  # the request's category
    assert r["category_confirm"] == {"needed": False, "reason": None, "suggestions": [],
                                     "basis": "none"}  # the customer chose it


@pytest.mark.parametrize("kind, passed", [("local_brand", "local_brand"), ("pirate", "pirate"),
                                          ("Brand Local!", "brandlocal"), ("", "agency")])
def test_any_customer_kind_is_accepted(client, seats, kind, passed):
    r = client.post("/api/match", json={"brief": "x", "customer_kind": kind})
    assert r.status_code == 200, r.text
    assert seats.calls["match"][-1]["customer_kind"] == passed
    body = client.post("/api/match-and-render", json={"brief": "x", "customer_kind": kind}).json()
    assert seats.calls["match"][-1]["customer_kind"] == passed
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


PICKED = {"status": "done", "source": "model", "backend": "cli", "model": "claude-x", "saw_frames": False,
          "clip_summary": None, "note": None, "elapsed_s": 3.2,
          "songs": [{"song_id": "demo-02", "fit": 0.9, "reason": "Alesă de model."}]}


def test_model_pick_becomes_the_explanation_without_a_second_call(client, seats):
    seats.explain_backend = "cli"
    seats.match_explain = PICKED
    body = client.post("/api/match-and-render", json={"brief": "cafea", "customer_kind": "agency"}).json()
    assert "explain" not in body  # moved into the explain record
    rec = client.get(f"/api/explain/{body['explain_id']}").json()  # finished at once: no polling needed
    assert rec["status"] == "done" and rec["source"] == "model" and rec["model"] == "claude-x"
    assert rec["songs"] == PICKED["songs"] and rec["elapsed_s"] == 3.2
    time.sleep(0.1)
    assert seats.calls["explain"] == []  # the model is not asked again
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_failed_model_pick_is_a_failed_explanation(client, seats):
    seats.explain_backend = "cli"
    seats.match_explain = {**PICKED, "status": "failed", "source": "features", "note": "Modelul nu a răspuns.",
                           "error": "the model pick fell back to features (timeout)"}
    body = client.post("/api/match-and-render", json={"brief": "cafea", "customer_kind": "agency"}).json()
    rec = client.get(f"/api/explain/{body['explain_id']}").json()
    assert rec["status"] == "failed" and rec["note"] == "Modelul nu a răspuns."
    time.sleep(0.1)
    assert seats.calls["explain"] == []  # no second attempt
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_recent_songs_keep_the_last_six_calls_and_feed_the_next(client, seats):
    seats.next_ids = [[f"c{n}-a", f"c{n}-b", f"c{n}-c"] for n in range(1, 8)] + [["x-a"]]
    for _ in range(7):
        assert client.post("/api/match", json={"brief": "x", "customer_kind": "agency"}).status_code == 200
    assert "recent" not in seats.calls["match"][0]  # nothing shown yet
    assert seats.calls["match"][1]["recent"] == ["c1-a", "c1-b", "c1-c"]
    body = client.post("/api/match-and-render", json={"brief": "x", "customer_kind": "agency"}).json()
    recent = seats.calls["match"][-1]["recent"]
    assert recent == [f"c{n}-{k}" for n in range(7, 1, -1) for k in "abc"]  # calls 7..2, most recent first
    assert not any(r.startswith("c1-") for r in recent)  # call 1 has dropped out
    assert recent_songs.ids()[0] == "x-a"  # match-and-render feeds the memory too
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


def test_unknown_explain_404(client):
    assert client.get("/api/explain/x_nope").status_code == 404


# ---------------------------------------------------------------- 503 when a seat is missing or raises


def test_503_when_seat_missing(client, seats, monkeypatch):
    monkeypatch.setitem(sys.modules, "songbrain.match", None)
    r = client.post("/api/match", json={"brief": "x", "customer_kind": "agency"})
    assert r.status_code == 503
    body = r.json()
    assert body["error"] == "seat_unavailable" and body["seat"] == "songbrain.match.match"
    assert "Traceback" not in r.text

    monkeypatch.setitem(sys.modules, "sync.render", None)
    r = client.post("/api/render", json={"clip_path": "clips/preloaded/a_first.mp4", "cut": make_cut("d")})
    assert r.status_code == 503 and r.json()["seat"] == "sync.render.render"
    r = client.post("/api/match-and-render", json={"brief": "x", "customer_kind": "agency"})
    assert r.status_code == 503 and r.json()["seat"] == "sync.render.render"


def test_503_when_seat_raises(client, seats, monkeypatch):
    def broken(**kwargs):
        raise ValueError("no songs analysed")

    monkeypatch.setattr(sys.modules["songbrain.match"], "match", broken)
    r = client.post("/api/match-and-render", json={"brief": "x", "customer_kind": "agency"})
    assert r.status_code == 503
    assert r.json()["seat"] == "songbrain.match.match" and "no songs analysed" in r.json()["detail"]


# ---------------------------------------------------------------- health, CORS, web


def test_health(client, seats):
    h = client.get("/api/health").json()
    assert h["seats"]["songbrain.match.match"]["ok"] is True
    assert h["seats"]["sync.render.render"]["ok"] is True
    assert "api.routes_commerce.router" in h["seats"]
    assert h["ffmpeg"] is True and h["songs"] == 1 and h["preloaded_clips"] == 2
    assert h["web_dist"] is False


def test_health_reports_the_extra_routers(client, monkeypatch):
    h = client.get("/api/health").json()
    named = ("routes_account", "routes_insights", "routes_detect")  # others may be added by their owners
    assert all(h["extras"][k] == {"ok": True, "error": None} for k in named)
    monkeypatch.setitem(app.state.extras, "routes_detect", {"ok": False, "error": "ImportError: scipy"})
    h = client.get("/api/health").json()
    assert h["extras"]["routes_detect"] == {"ok": False, "error": "ImportError: scipy"}


def test_health_reports_missing_seat(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "sync.render", None)
    h = client.get("/api/health").json()
    assert h["seats"]["sync.render.render"]["ok"] is False and h["ok"] is False


def test_cors_for_vite(client):
    r = client.options("/api/match", headers={"Origin": "http://localhost:5173",
                                              "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_web_not_built_message(client):
    r = client.get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "not built" in r.text


def test_spa_fallback(client, tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><div id=root></div>")
    (dist / "assets/app.js").write_text("console.log(1)")
    monkeypatch.setenv("SYNC_NOW_WEB_DIST", str(dist))
    for path in ("/", "/console", "/console/sales/s_1"):
        r = client.get(path)
        assert r.status_code == 200 and "id=root" in r.text, path
    js = client.get("/assets/app.js")
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert client.get("/assets/missing.js").status_code == 404
    # never shadow the API or media
    r = client.get("/api/does-not-exist")
    assert r.status_code == 404 and "id=root" not in r.text
    assert client.get("/media/renders/none.mp4").status_code == 404


def test_a_named_preloaded_clip_of_real_footage_is_shown_to_the_picker_and_a_test_pattern_is_not():
    from api import routes_media as rm

    assert "un_singur_cadru.mp4" in rm.STAND_IN_CLIPS and "trei_cadre.mp4" in rm.STAND_IN_CLIPS
    assert "doza_de_suc.mp4" not in rm.STAND_IN_CLIPS


# ---------------------------------------------------------------- judges, 12 Dec: errors a person reads


def _romanian_error(body: dict, code: str) -> None:
    assert body["error"] == code and isinstance(body["message"], str) and body["message"].endswith(".")
    for english in ("the ", " is ", "not ", "send ", "Error", "ffprobe", "Traceback", "!"):
        assert english not in body["message"], body["message"]
    assert "detail" in body


def test_an_unreadable_upload_says_what_to_do_in_romanian(client, data, tmp_path):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"not a video at all")
    r = upload(client, junk)
    assert r.status_code == 422
    body = r.json()
    _romanian_error(body, "unreadable_video")
    assert body["message"] == "Nu am putut citi fișierul. Filmează din nou sau alege un clip pregătit."
    assert "ffprobe" in body["detail"]  # the technical text is kept, apart
    body = client.post("/api/clips", files={"other": ("a.mp4", b"x", "video/mp4")}).json()
    _romanian_error(body, "no_file")
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    _romanian_error(upload(client, empty).json(), "empty_file")


def test_every_media_error_carries_a_code_a_romanian_message_and_the_detail(client, seats):
    cases = [
        (client.post("/api/match", json={"customer_kind": "agency"}), 422, "nothing_to_match"),
        (client.post("/api/match", json={"clip_id": "c_missing"}), 404, "clip_not_found"),
        (client.post("/api/match", json={"clip_id": "../x"}), 400, "bad_clip_id"),
        (client.post("/api/match", json={"clip_path": "../etc/passwd"}), 400, "bad_clip_path"),
        (client.post("/api/match-and-render", json={"brief": "x", "preloaded": "nu-exista"}), 404,
         "preloaded_not_found"),
        (client.post("/api/render", json={"cut": make_cut("d")}), 422, "no_clip"),
        (client.get("/api/jobs/r_nope"), 404, "job_not_found"),
        (client.get("/api/explain/x_nope"), 404, "explain_not_found"),
        (client.get("/media/renders/none.mp4"), 404, "not_found"),
    ]
    for r, status, code in cases:
        assert r.status_code == status, (code, r.text)
        _romanian_error(r.json(), code)


def test_a_missing_seat_answers_in_romanian(client, seats, monkeypatch):
    def broken(**kwargs):
        raise ValueError("no songs analysed")

    monkeypatch.setattr(sys.modules["songbrain.match"], "match", broken)
    body = client.post("/api/match", json={"brief": "x"}).json()
    _romanian_error(body, "seat_unavailable")
    assert body["message"] == "Nu am putut alege piesele acum. Încearcă din nou peste câteva secunde."
    assert "no songs analysed" in body["detail"] and body["seat"] == "songbrain.match.match"


def test_render_failures_get_a_code_and_never_show_the_exception(client, seats):
    import subprocess as sp

    def short(job):
        return {"job_id": job["job_id"], "status": "failed", "video_path": None, "duration": None, "shots": [],
                "elapsed_s": 0.1, "error": "ValueError: clip is 1.00 s, shorter than one bar (2.40 s) of the cut"}

    seats.render_hook = None
    sys.modules["sync.render"].render = short
    job = wait_job(client, client.post("/api/render", json={"clip_path": "clips/preloaded/a_first.mp4",
                                                            "cut": make_cut("demo-01")}).json()["job_id"])
    assert job["error"] == "clip_too_short" and "shorter than one bar" in job["detail"]
    assert job["message"].startswith("Clipul e prea scurt")

    def cut_breaks(cut):
        raise sp.CalledProcessError(1, ["ffmpeg", "-i", "x"])

    sys.modules["cutter.cut"].render_cut = cut_breaks
    job = wait_job(client, client.post("/api/render", json={"clip_path": "clips/preloaded/a_first.mp4",
                                                            "cut": make_cut("demo-02")}).json()["job_id"])
    assert job["status"] == "failed" and job["error"] == "cut_failed"
    assert "CalledProcessError" in job["detail"] and "CalledProcessError" not in job["message"]
    assert job["message"] == "Nu am putut tăia piesa pentru montaj. Alege altă piesă din listă."


# ---------------------------------------------------------------- pre-loaded clips: real footage first


def test_preloaded_clips_say_which_are_stand_ins_and_list_real_footage_first(client, data, tiny_video):
    shutil.copy(tiny_video, data / "clips/preloaded/trei_cadre.mp4")  # named as the generator names it
    shutil.copy(tiny_video, data / "clips/preloaded/0_copie.mp4")  # same bytes as a generated test clip
    shutil.copy(tiny_video, data / "clips/test_short_portrait.mp4")
    real = data / "clips/preloaded/doza.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x288:rate=30:duration=1",
                    "-pix_fmt", "yuv420p", "-y", str(real)], check=True)  # other bytes: counts as footage
    clips = client.get("/api/preloaded-clips").json()["clips"]
    # a_first and b_second hold the same bytes as data/clips/test_short_portrait.mp4 here: stand-ins too
    assert [(c["file"], c["stand_in"]) for c in clips] == [
        ("doza.mp4", False), ("0_copie.mp4", True), ("a_first.mp4", True), ("b_second.mp4", True),
        ("trei_cadre.mp4", True)]


def test_a_named_stand_in_is_not_shown_to_the_picker(client, seats, data, tiny_video):
    shutil.copy(tiny_video, data / "clips/preloaded/un_singur_cadru.mp4")
    body = client.post("/api/match-and-render", json={"brief": "x", "preloaded": "un_singur_cadru"}).json()
    assert seats.calls["match"][-1]["clip_path"] is None and body["clip_path"].endswith("un_singur_cadru.mp4")
    for c in body["candidates"]:
        wait_job(client, c["job_id"])


# ---------------------------------------------------------------- the first 15 s of a long clip


@pytest.fixture(scope="session")
def long_video(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("long") / "long.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=96x160:rate=10:duration=22",
                    "-pix_fmt", "yuv420p", "-g", "10", "-y", str(out)], check=True)
    return out


def test_a_clip_over_the_limit_is_cut_to_its_first_seconds_and_says_so(client, seats, data, long_video, monkeypatch):
    from api import routes_media as rm

    monkeypatch.setattr(rm, "MAX_CLIP_S", 15.0)  # as SYNC_NOW_MAX_CLIP_S=15 would set it
    up = upload(client, long_video).json()
    assert up["duration"] > 20 and up["clip_trimmed_to_s"] == 15.0
    assert up["clip_length_s"] == 15.0 and up["max_clip_s"] == 15.0
    body = client.post("/api/match", json={"clip_id": up["clip_id"]}).json()
    assert body["clip_trimmed_to_s"] == 15.0 and body["max_clip_s"] == 15.0 and body["clip_length_s"] <= 15.05
    call = seats.calls["match"][-1]
    assert call["clip_path"].startswith("clips/trimmed/") and call["clip_length"] <= 15.05
    assert rm.probe_duration(data / call["clip_path"]) <= 15.5
    body = client.post("/api/match-and-render", json={"clip_id": up["clip_id"]}).json()
    assert body["clip_trimmed_to_s"] == 15.0 and body["clip_path"] == up["clip_path"]  # the clip as sent
    jobs = [wait_job(client, c["job_id"]) for c in body["candidates"]]
    assert {j["clip_path"] for j in jobs} == {call["clip_path"]}  # the renders use the first 15 s
    assert len(list((data / "clips/trimmed").iterdir())) == 1  # made once, reused
    r = client.post("/api/render", json={"clip_id": up["clip_id"], "cut": make_cut("demo-01")}).json()
    assert r["clip_trimmed_to_s"] == 15.0 and r["max_clip_s"] == 15.0
    wait_job(client, r["job_id"])
    short = upload(client, data / "clips/preloaded/a_first.mp4").json()
    assert short["clip_trimmed_to_s"] is None
    assert client.post("/api/match", json={"clip_id": short["clip_id"]}).json()["clip_trimmed_to_s"] is None


def test_the_clip_limit_is_a_minute_unless_the_environment_says_otherwise(caplog):
    from api import routes_media as rm

    assert rm.DEFAULT_MAX_CLIP_S == 60.0 and rm.MAX_CLIP_S == rm.clip_limit_from_env()  # read once, one value
    assert rm.clip_limit_from_env("") == 60.0 and rm.clip_limit_from_env("30") == 30.0
    assert rm.clip_limit_from_env("5") == 5.0 and rm.clip_limit_from_env("120") == 120.0
    with caplog.at_level("WARNING", logger="sync_now.api"):
        for bad in ("abc", "4", "500", "nan", "-10"):
            assert rm.clip_limit_from_env(bad) == 60.0, bad
    assert sum("SYNC_NOW_MAX_CLIP_S" in r.getMessage() for r in caplog.records) == 5


def test_a_22_second_clip_is_used_whole_and_its_first_montage_renders_first(client, seats, data, long_video,
                                                                            monkeypatch):
    from api import routes_media as rm

    monkeypatch.setattr(rm, "MAX_CLIP_S", rm.DEFAULT_MAX_CLIP_S)  # whatever a local .env says
    events: list[tuple[str, str]] = []
    lock = threading.Lock()

    def hook(job):
        with lock:
            events.append(("start", job["job_id"]))
        time.sleep(0.15)
        with lock:
            events.append(("end", job["job_id"]))

    seats.render_hook = hook
    up = upload(client, long_video).json()
    assert up["clip_trimmed_to_s"] is None and up["max_clip_s"] == 60.0 and up["clip_length_s"] > 20
    body = client.post("/api/match-and-render", json={"clip_id": up["clip_id"]}).json()
    assert body["clip_trimmed_to_s"] is None and body["max_clip_s"] == 60.0 and body["clip_length_s"] > 20
    assert seats.calls["match"][-1]["clip_path"] == up["clip_path"]  # not trimmed
    first, *rest = [c["job_id"] for c in body["candidates"]]
    jobs = {j: wait_job(client, j) for j in [first, *rest]}
    assert all(jobs[j]["status"] == "done" for j in jobs)
    assert jobs[first]["waits_for"] is None and all(jobs[j]["waits_for"] == first for j in rest)
    assert events[:2] == [("start", first), ("end", first)]  # the first montage had the machine to itself


def test_short_clips_still_render_side_by_side(client, seats, monkeypatch):
    from api import routes_media as rm

    monkeypatch.setattr(rm, "MAX_CLIP_S", rm.DEFAULT_MAX_CLIP_S)
    barrier = threading.Barrier(3, timeout=5)
    seats.render_hook = lambda job: barrier.wait()  # passes only if all three renders run together
    body = client.post("/api/match-and-render", json={"brief": "x", "preloaded": "a_first"}).json()
    jobs = [wait_job(client, c["job_id"]) for c in body["candidates"]]
    assert all(j["status"] == "done" and j["waits_for"] is None for j in jobs)
    assert body["clip_length_s"] < 2 and body["max_clip_s"] == 60.0


# ---------------------------------------------------------------- montage length (target_length_s)


def test_a_15_second_montage_from_a_longer_clip_keeps_the_clip_whole(client, seats, data, long_video, monkeypatch):
    from api import routes_media as rm

    monkeypatch.setattr(rm, "MAX_CLIP_S", rm.DEFAULT_MAX_CLIP_S)
    up = upload(client, long_video).json()
    body = client.post("/api/match", json={"clip_id": up["clip_id"], "target_length_s": 15}).json()
    call = seats.calls["match"][-1]
    assert call["clip_length"] == 15.0 and call["clip_path"] == up["clip_path"]  # the clip is not trimmed for it
    assert body["target_length_s"] == 15.0 and body["clip_length_s"] > 20 and body["clip_trimmed_to_s"] is None
    body = client.post("/api/match", json={"clip_id": up["clip_id"], "target_length_s": 30}).json()
    assert body["target_length_s"] is None and seats.calls["match"][-1]["clip_length"] > 20  # 22 s: the whole clip
    for none in ({}, {"target_length_s": None}):
        body = client.post("/api/match", json={"clip_id": up["clip_id"], **none}).json()
        assert body["target_length_s"] is None and seats.calls["match"][-1]["clip_length"] > 20
    body = client.post("/api/match-and-render", json={"clip_id": up["clip_id"], "target_length_s": 15.0}).json()
    jobs = [wait_job(client, c["job_id"]) for c in body["candidates"]]
    assert body["target_length_s"] == 15.0 and {j["clip_path"] for j in jobs} == {up["clip_path"]}
    assert seats.calls["match"][-1]["clip_length"] == 15.0
    body = client.post("/api/match", json={"brief": "cafea", "target_length_s": 30}).json()  # no clip
    assert body["target_length_s"] == 30.0 and seats.calls["match"][-1]["clip_length"] == 30.0


@pytest.mark.parametrize("bad", [20, 0, "lung", True, [15]])
def test_a_montage_length_other_than_15_or_30_is_refused_in_romanian(client, seats, bad):
    for route in ("/api/match", "/api/match-and-render"):
        r = client.post(route, json={"brief": "cafea", "target_length_s": bad})
        assert r.status_code == 422 and r.json()["error"] == "bad_target_length"
        assert r.json()["message"] == "Alege un montaj de 15 sau 30 de secunde, sau tot clipul."
    assert seats.calls["match"] == []


# ---------------------------------------------------------------- several clips in, one montage out


class Joiner:
    """Stands in for sync.join (another seat): records the parts, writes the first one as the joined clip."""

    def __init__(self, monkeypatch, fail_at: int | None = None):
        self.calls: list[list[str]] = []
        joiner = self

        class JoinError(Exception):
            def __init__(self, index: int, reason: str):
                super().__init__(index, reason)
                self.index, self.reason = index, reason

        def join_clips(paths, out):
            joiner.calls.append([p.name for p in paths])
            if fail_at is not None:
                raise JoinError(fail_at, "no video stream")
            shutil.copy(paths[0], out)
            return {"duration": 1.0 * len(paths), "width": 160, "height": 288,
                    "parts": [{"start": float(i), "end": i + 0.96} for i in range(len(paths))]}

        mod = types.ModuleType("sync.join")
        mod.join_clips, mod.JoinError = join_clips, JoinError
        monkeypatch.setitem(sys.modules, "sync.join", mod)


def parts(*blobs: tuple[str, bytes]) -> list:
    return [("file", (name, blob, "video/mp4")) for name, blob in blobs]


def test_two_clips_are_joined_in_the_order_sent(client, data, tiny_video, monkeypatch):
    joiner = Joiner(monkeypatch)
    blob = tiny_video.read_bytes()
    r = client.post("/api/clips", files=parts(("b.mp4", blob), ("a.MOV", blob), ("c.mp4", blob)))
    assert r.status_code == 200, r.text
    body = r.json()
    assert joiner.calls == [["01.mp4", "02.mov", "03.mp4"]]  # the order sent, not by name
    assert body["parts"] == 3 and body["part_lengths_s"] == [0.96, 0.96, 0.96]
    assert body["clip_path"] == f"clips/{body['clip_id']}.mp4" and (data / body["clip_path"]).is_file()
    assert body["bytes"] == 3 * len(blob) and body["max_clip_s"] > 0 and body["clip_trimmed_to_s"] is None
    assert not any((data / "clips" / "parts").iterdir())  # the parts are removed once joined
    one = upload(client, tiny_video).json()
    assert one["parts"] == 1 and one["part_lengths_s"] == [one["duration"]] and joiner.calls[1:] == []


def test_an_unreadable_part_is_named_and_nothing_is_kept(client, data, tiny_video, monkeypatch):
    joiner = Joiner(monkeypatch)
    blob = tiny_video.read_bytes()
    r = client.post("/api/clips", files=parts(("a.mp4", blob), ("b.mp4", b"not a video")))
    assert r.status_code == 422 and r.json()["error"] == "unreadable_part"
    assert r.json()["message"] == "Al doilea clip nu a putut fi citit. Alege altul sau încarcă-le pe rând."
    assert joiner.calls == [] and not any(p.name.startswith("c_") for p in (data / "clips").iterdir())
    r = client.post("/api/clips", files=parts(("a.mp4", b""), ("b.mp4", blob)))
    assert r.status_code == 422 and r.json()["message"].startswith("Primul clip e gol.")
    Joiner(monkeypatch, fail_at=2)  # the joiner itself cannot read the third part
    r = client.post("/api/clips", files=parts(("a.mp4", blob), ("b.mp4", blob), ("c.mp4", blob)))
    assert r.status_code == 422 and r.json()["error"] == "unreadable_part"
    assert r.json()["message"] == "Al treilea clip nu a putut fi citit. Alege altul sau încarcă-le pe rând."
    assert not any(p.name.startswith("c_") for p in (data / "clips").iterdir())
    assert not any((data / "clips" / "parts").iterdir())


def test_at_most_six_parts_and_200_mb_for_the_whole_request(client, data, tiny_video, monkeypatch):
    from api import routes_media as rm

    Joiner(monkeypatch)
    blob = tiny_video.read_bytes()
    r = client.post("/api/clips", files=parts(*[(f"{i}.mp4", blob) for i in range(7)]))
    assert r.status_code == 422 and r.json() == {**r.json(), "error": "too_many_parts",
                                                 "message": "Cel mult 6 clipuri la un montaj."}
    assert client.post("/api/clips", files=parts(*[(f"{i}.mp4", blob) for i in range(6)])).json()["parts"] == 6
    monkeypatch.setattr(rm, "MAX_UPLOAD_BYTES", int(len(blob) * 1.5))  # one part fits, two do not
    r = client.post("/api/clips", files=parts(("a.mp4", blob), ("b.mp4", blob)))
    assert r.status_code == 413 and r.json()["error"] == "file_too_large"
    assert r.json()["message"].startswith("Clipurile au împreună peste 200 MB.")


def test_without_the_joiner_several_parts_answer_503_and_keep_nothing(client, data, tiny_video, monkeypatch):
    monkeypatch.setitem(sys.modules, "sync.join", None)
    blob = tiny_video.read_bytes()
    r = client.post("/api/clips", files=parts(("a.mp4", blob), ("b.mp4", blob)))
    assert r.status_code == 503 and r.json()["seat"] == "sync.join.join_clips"
    assert not any(p.name.startswith("c_") for p in (data / "clips").iterdir())


# ---------------------------------------------------------------- end card (account_id, end_card)


def test_an_account_closes_each_montage_with_its_name_and_the_credit(client, seats, data, monkeypatch):
    from api import accounts

    name = accounts.find_account("bauturi_exemplu")["name"]
    (data / "songs/demo-02").mkdir(parents=True, exist_ok=True)
    (data / "songs/demo-02/analysis.json").write_text(json.dumps({"artist": "Ana Exemplu", "title": "Vara"}))
    plain = sys.modules["sync.render"].render
    monkeypatch.setattr(sys.modules["sync.render"], "render",
                        lambda job: {**plain(job), "end_card": bool(job.get("end_card"))})
    body = client.post("/api/match-and-render", json={"brief": "x", "account_id": "bauturi_exemplu", "end_card": True}).json()
    lines = {c["song_id"]: c["end_card_lines"] for c in body["candidates"]}
    assert lines["demo-02"] == [name, "Muzică: Ana Exemplu, Vara"] and lines["demo-01"] == [name]  # no credit
    jobs = {c["song_id"]: wait_job(client, c["job_id"]) for c in body["candidates"]}
    sent = {j["cut"]["song_id"]: j.get("end_card") for j in seats.calls["render"]}
    assert sent["demo-02"] == {"lines": [name, "Muzică: Ana Exemplu, Vara"], "seconds": 1.6}
    assert all(j["end_card"] is True for j in jobs.values())  # the renderer said it drew the card
    match = client.post("/api/match", json={"brief": "x", "account_id": "bauturi_exemplu", "end_card": True}).json()
    assert match["candidates"][1]["end_card_lines"] == [name, "Muzică: Ana Exemplu, Vara"]


def test_no_account_or_end_card_false_means_no_card(client, seats):
    # off by default: an account alone draws no card, only `end_card: true` does
    for ask in ({"brief": "x"}, {"brief": "x", "account_id": "bauturi_exemplu"},
                {"brief": "x", "account_id": "bauturi_exemplu", "end_card": False},
                {"brief": "x", "account_id": "nu-exista"}):
        before = len(seats.calls["render"])
        body = client.post("/api/match-and-render", json=ask).json()
        assert all(c["end_card_lines"] is None for c in body["candidates"]), ask
        jobs = [wait_job(client, c["job_id"]) for c in body["candidates"]]
        assert all(j["end_card"] is False for j in jobs)
        assert all("end_card" not in job for job in seats.calls["render"][before:])


def test_render_passes_an_end_card_through_unchanged(client, seats):
    card = {"lines": ["Brand Exemplu", "Muzică: Ana Exemplu, Vara"], "seconds": 2.0, "extra": 1}
    r = client.post("/api/render", json={"clip_path": "clips/preloaded/a_first.mp4", "cut": make_cut("demo-01"),
                                         "end_card": card}).json()
    job = wait_job(client, r["job_id"])
    assert seats.calls["render"][-1]["end_card"] == card and job["end_card"] is False  # the stand-in drew none


# ---------------------------------------------------------------- montage style (style)

STYLE_IN = {"pace": "FAST", "zoom": "wild", "look": "mono", "format": "4:5", "extra": 1,
            "title": {"text": "  Ofertă   de toamnă la cafeneaua noastră din centru  ", "seconds": 1.6, "x": 2}}
STYLE_OUT = {"pace": "fast", "look": "mono", "format": "4:5",
             "title": {"text": "Ofertă de toamnă la cafeneaua noastră di", "seconds": 1.6}}


def test_a_style_is_cleaned_echoed_and_reaches_every_job(client, seats, monkeypatch):
    plain = sys.modules["sync.render"].render
    applied = {"pace": "fast", "look": "mono", "zoom": "off"}
    monkeypatch.setattr(sys.modules["sync.render"], "render",
                        lambda job: {**plain(job), "style": applied, "output": {"width": 1080, "height": 1350}})
    client.post("/api/match-and-render", json={"brief": "x"})
    without = seats.calls["match"][-1]
    body = client.post("/api/match-and-render", json={"brief": "x", "style": STYLE_IN}).json()
    assert body["style"] == STYLE_OUT and len(STYLE_OUT["title"]["text"]) == 40
    same = {k: v for k, v in seats.calls["match"][-1].items() if k != "recent"}  # recent: the first call's songs
    assert same == {k: v for k, v in without.items() if k != "recent"}  # the pick never sees the style
    jobs = [wait_job(client, c["job_id"]) for c in body["candidates"]]
    assert all(job["style"] == STYLE_OUT for job in seats.calls["render"][-3:])
    assert all(j["style"] == applied and j["output"] == {"width": 1080, "height": 1350} for j in jobs)
    r = client.post("/api/render", json={"clip_path": "clips/preloaded/a_first.mp4", "cut": make_cut("demo-01"),
                                         "style": {"zoom": "soft", "title": "Toamnă"}}).json()
    assert r["style"] == {"zoom": "soft", "title": {"text": "Toamnă"}}
    wait_job(client, r["job_id"])
    assert seats.calls["render"][-1]["style"] == r["style"]


@pytest.mark.parametrize("raw", [None, "fast", [], {"pace": "rapid"}, {"title": {"text": "   "}},
                                 {"title": {"seconds": 2}}, {"format": "16:9", "look": 3}])
def test_a_style_with_nothing_usable_is_null_and_reaches_no_job(client, seats, raw):
    body = client.post("/api/match-and-render", json={"brief": "x", "style": raw}).json()
    assert body["style"] is None
    [wait_job(client, c["job_id"]) for c in body["candidates"]]
    assert all("style" not in job for job in seats.calls["render"])


def test_title_seconds_out_of_range_are_dropped():
    from api import routes_media as rm

    assert rm.clean_style({"title": {"text": "Vara", "seconds": 30}}) == {"title": {"text": "Vara"}}
    assert rm.clean_style({"title": {"text": "Vara", "seconds": True}}) == {"title": {"text": "Vara"}}
