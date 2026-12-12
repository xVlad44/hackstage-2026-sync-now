"""Insights for the label console (docs/api-notes/insights.md): demand by industry, today's counters, the console
seen as one artist. Runs against a temporary data directory; the app holds only the insights router."""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FORBIDDEN = ["venit", "venituri", "revenue", "câștig", "licență validă"]

CATALOGUE = {"songs": [
    {"song_id": "t-hit", "rights": "clear", "tier": "hit",
     "rules": {"approval_categories": ["betting", "alcohol"], "refused_categories": ["politics"],
               "artist_share": 0.2}},
    {"song_id": "t-new", "rights": "clear", "tier": "new_release",
     "rules": {"refused_categories": ["politics"], "artist_share": 0.25}},
    {"song_id": "t-duo", "rights": "to_check", "tier": "catalogue", "rules": {"artist_share": 0.2}},
    {"song_id": "t-anon", "rights": "clear", "tier": "catalogue", "rules": {"artist_share": 0.2}},
]}
ARTISTS = {"t-hit": "Șerban Probă", "t-new": "Șerban Probă", "t-duo": "Ana Test & Ion Demo", "t-anon": ""}

# A fixed local clock: 12 Dec 2026, 16:00 at UTC+2.
LOCAL = timezone(timedelta(hours=2))
NOW = datetime(2026, 12, 12, 16, 0, tzinfo=LOCAL)


def z(d: datetime) -> str:
    return d.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path))
    (tmp_path / "catalogue.json").write_text(json.dumps(CATALOGUE), encoding="utf-8")
    for i, song in enumerate(CATALOGUE["songs"]):
        d = tmp_path / "songs" / song["song_id"]
        d.mkdir(parents=True)
        (d / "analysis.json").write_text(json.dumps({
            "song_id": song["song_id"], "title": f"Piesa de test {i}", "artist": ARTISTS[song["song_id"]],
            "tempo_bpm": 100.0 + i, "duration": 90.0, "features": {"energy": 0.7, "moods": ["warm"]},
        }), encoding="utf-8")
    from api.commerce import insights
    monkeypatch.setattr(insights, "_local_now", lambda: NOW)
    return tmp_path


@pytest.fixture()
def client(data):
    from api.routes_insights import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


_n = {"i": 0}


def put(**fields) -> dict:
    """Write one sale row straight into the temporary sales.db, with whatever fields a test needs (the new ones
    included), the way store.create_sale lays a row out."""
    from api.commerce import store
    _n["i"] += 1
    sale = {
        "sale_id": f"s_{_n['i']:03d}", "licence_id": None, "created_at": z(NOW - timedelta(hours=1)),
        "customer_kind": "local_brand", "customer_name": "Cafeneaua Exemplu", "category": "coffee",
        "song_id": "t-hit", "song_title": "Piesa de test 0", "artist": "Șerban Probă",
        "use": {"platforms": ["tiktok"], "paid": False, "territory": "RO", "videos": 1, "months": 3,
                "mode": "standard"},
        "price": {"amount": 100, "currency": "EUR", "example": True},
        "split": {"master": 0.5, "composition": 0.3, "artist": 0.2},
        "status": "draft_issued", "refusal_reason": None, "pending_reason": None,
        "decision": {"by": "rules", "rule": "auto", "at": None},
        **fields,
    }
    conn = sqlite3.connect(store.db_path())
    try:
        conn.executescript(store.SCHEMA)
        conn.execute("INSERT INTO sales (sale_id, licence_id, created_at, customer_kind, song_id, status, amount, data)"
                     " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (sale["sale_id"], sale["licence_id"], sale["created_at"], sale["customer_kind"],
                      sale["song_id"], sale["status"], sale["price"]["amount"], json.dumps(sale, ensure_ascii=False)))
        conn.commit()
    finally:
        conn.close()
    return sale


def no_forbidden(body) -> None:
    text = json.dumps(body, ensure_ascii=False).lower()
    for word in FORBIDDEN:
        assert word not in text, word


# ---------- demand ----------

def test_demand_by_industry_sorted_and_seed_left_out(client):
    put(category="coffee")
    put(category="coffee", status="pending_approval")
    put(category="coffee", status="refused", decision={"by": "label", "rule": "approval", "at": None})
    put(category="betting", status="revoked")
    put(category="fashion", status="lead")
    put(category="fashion")
    put(category="food", seed=True)  # an example row from the seed script

    body = client.get("/api/insights/demand").json()
    no_forbidden(body)
    assert body["note"] == "Cereri la masa noastră, nu cererea din piață."
    assert body["generated_at"].endswith("Z")
    assert body["include_seed"] is False
    cats = body["categories"]
    assert [c["id"] for c in cats] == ["coffee", "fashion", "betting"]  # by total; ties in the form's order
    coffee = cats[0]
    assert coffee == {"id": "coffee", "label": "Cafea", "issued": 1, "waiting": 1, "refused": 1, "revoked": 0,
                      "lead": 0, "total": 3, "group": "food_drink"}
    assert cats[1]["label"] == "Modă" and cats[1]["lead"] == 1 and cats[1]["issued"] == 1
    assert cats[2]["revoked"] == 1
    assert body["totals"] == {"issued": 2, "waiting": 1, "refused": 1, "revoked": 1, "lead": 1, "total": 6}

    with_seed = client.get("/api/insights/demand?include_seed=1").json()
    assert with_seed["include_seed"] is True
    assert "food" in [c["id"] for c in with_seed["categories"]]
    assert with_seed["totals"]["total"] == 7


def test_demand_empty(client):
    body = client.get("/api/insights/demand").json()
    assert body["categories"] == []
    assert body["totals"] == {"issued": 0, "waiting": 0, "refused": 0, "revoked": 0, "lead": 0, "total": 0}


# ---------- today ----------

def test_today_counters(client):
    today = NOW - timedelta(hours=2)
    # measured only from the phone's flow_started_at: the sale's own value, or issued_at - flow_started_at
    put(created_at=z(today), flow_started_at=z(today - timedelta(seconds=30)), issued_at=z(today),
        seconds_to_draft=30)
    put(created_at=z(today), flow_started_at=z(today - timedelta(seconds=100)), issued_at=z(today))
    put(created_at=z(today), flow_started_at=z(today), issued_at=z(today + timedelta(seconds=50)))
    # an automatic draft without flow_started_at: issued_at == created_at, an old row stored 0. Not a measurement
    put(created_at=z(today), issued_at=z(today), seconds_to_draft=0)
    # approved by hand in the console: its time includes the label's wait, so it stays out of the median
    put(created_at=z(today), flow_started_at=z(today - timedelta(seconds=20)), issued_at=z(today + timedelta(
        seconds=600)), decision={"by": "label", "rule": "approval", "at": z(today + timedelta(seconds=600))})
    put(created_at=z(today), status="pending_approval")
    put(created_at=z(today), status="refused", decision={"by": "rules", "rule": "refused", "at": None})
    put(created_at=z(today), status="refused", decision={"by": "label", "rule": "approval", "at": None})
    put(created_at=z(today), status="refused", decision=None)  # an old row: refused by the rules
    put(created_at=z(today), status="revoked")
    put(created_at=z(today), status="lead")
    put(created_at=z(today), song_id="t-new", song_title="Piesa de test 1",
        use={"mode": "promo", "platforms": ["tiktok"]})
    put(created_at=z(today + timedelta(minutes=5)), song_id="t-new", song_title="Piesa de test 1",
        use={"mode": "promo"})
    put(created_at=z(today), song_id="t-hit", use={"mode": "promo"})
    put(created_at=z(today), status="pending_approval", use={"mode": "promo"})  # not a draft
    put(created_at=z(today), seed=True, flow_started_at=z(today - timedelta(seconds=1)), issued_at=z(today),
        seconds_to_draft=1)  # example row
    # yesterday in local time (23:30 on 11 Dec at UTC+2): left out
    put(created_at=z(datetime(2026, 12, 11, 23, 30, tzinfo=LOCAL)))

    body = client.get("/api/insights/today").json()
    no_forbidden(body)
    assert body["date"] == "2026-12-12"
    assert body["since"] == "2026-12-12T00:00:00+02:00"
    assert body["requests"] == 15
    assert body["issued"] == 8
    assert body["waiting"] == 2
    assert body["refused_by_rules"] == 2
    assert body["revoked"] == 1
    assert body["leads"] == 1
    assert body["measured_drafts"] == 3
    assert body["median_seconds_to_draft"] == 50
    assert body["approved_by_label"] == {"median_seconds_to_draft": 620, "measured_drafts": 1}
    assert body["launch_offer_drafts"] == [{"song_id": "t-new", "title": "Piesa de test 1", "count": 2},
                                           {"song_id": "t-hit", "title": "Piesa de test 0", "count": 1}]
    assert body["last_request_at"] == z(today + timedelta(minutes=5))

    seeded = client.get("/api/insights/today?include_seed=1").json()
    assert seeded["requests"] == 16 and seeded["measured_drafts"] == 4


def test_today_empty_and_unmeasured(client):
    body = client.get("/api/insights/today").json()
    assert body["requests"] == 0
    assert body["median_seconds_to_draft"] is None and body["measured_drafts"] == 0
    assert body["approved_by_label"] == {"median_seconds_to_draft": None, "measured_drafts": 0}
    assert body["launch_offer_drafts"] == [] and body["last_request_at"] is None
    # seconds_to_draft present but null: the view computes it, and a bad or negative difference is no measurement
    start = z(NOW - timedelta(minutes=1))
    put(created_at=start, flow_started_at=start, issued_at="not a date", seconds_to_draft=None)
    put(created_at=start, flow_started_at=start, issued_at=z(NOW - timedelta(minutes=2)), seconds_to_draft=None)
    body = client.get("/api/insights/today").json()
    assert body["requests"] == 2 and body["median_seconds_to_draft"] is None and body["measured_drafts"] == 0
    # without flow_started_at nothing is measured, whatever the row stored
    put(created_at=start, issued_at=z(NOW), seconds_to_draft=12)
    body = client.get("/api/insights/today").json()
    assert body["median_seconds_to_draft"] is None and body["measured_drafts"] == 0
    # with it, the sale's own value wins over the times
    put(created_at=start, flow_started_at=start, issued_at=z(NOW), seconds_to_draft=12)
    body = client.get("/api/insights/today").json()
    assert body["median_seconds_to_draft"] == 12 and body["measured_drafts"] == 1


def test_today_automatic_drafts_from_the_store(client):
    """Through store.create_sale: an automatic draft without flow_started_at is not measured (it used to read 0 s and
    pull the median to 0); with it, it is."""
    from api.commerce import catalogue, store
    song = catalogue.get_song("t-new")
    made = z(NOW - timedelta(minutes=3))
    plain = store.create_sale(customer_kind="local_brand", customer_name="Cote Exemplu", category="coffee",
                              song=song, use={}, created_at=made)
    assert plain["status"] == "draft_issued" and plain["seconds_to_draft"] is None
    timed = store.create_sale(customer_kind="local_brand", customer_name="Cote Exemplu", category="coffee",
                              song=song, use={}, created_at=made,
                              flow_started_at=z(NOW - timedelta(minutes=3, seconds=45)))
    assert timed["seconds_to_draft"] == 45
    body = client.get("/api/insights/today").json()
    assert body["issued"] == 2 and body["measured_drafts"] == 1 and body["median_seconds_to_draft"] == 45


def test_today_since(client):
    put(created_at=z(datetime(2026, 12, 11, 10, 0, tzinfo=LOCAL)))
    put(created_at=z(datetime(2026, 12, 12, 9, 0, tzinfo=LOCAL)))
    put(created_at=z(datetime(2026, 12, 12, 15, 0, tzinfo=LOCAL)))
    assert client.get("/api/insights/today", params={"since": "2026-12-11"}).json()["requests"] == 3
    body = client.get("/api/insights/today", params={"since": "2026-12-12T12:00:00+02:00"}).json()
    assert body["requests"] == 1 and body["date"] == "2026-12-12"
    assert client.get("/api/insights/today", params={"since": "2026-12-12T10:00:00Z"}).json()["requests"] == 1
    # an unescaped "+" arrives as a space
    assert client.get("/api/insights/today?since=2026-12-12T12:00:00+02:00").json()["requests"] == 1
    r = client.get("/api/insights/today", params={"since": "ieri"})
    assert r.status_code == 422
    assert "since" in r.json()["detail"]["message"]


def test_today_reads_promo_from_a_real_stored_sale(client):
    """store.create_sale writes use.mode; the counter reads it from there."""
    from api.commerce import catalogue, store
    song = catalogue.get_song("t-new")
    store.create_sale(customer_kind="local_brand", customer_name="Cote Exemplu", category="coffee", song=song,
                      use={"mode": "promo"}, created_at=z(NOW - timedelta(minutes=3)))
    body = client.get("/api/insights/today").json()
    assert body["requests"] == 1 and body["issued"] == 1
    assert body["launch_offer_drafts"] == [{"song_id": "t-new", "title": "Piesa de test 1", "count": 1}]


# ---------- artists ----------

def test_artists_list(client):
    put(song_id="t-hit", price={"amount": 200, "currency": "EUR", "example": True},
        split={"master": 0.5, "composition": 0.3, "artist": 0.2})
    put(song_id="t-new", price={"amount": 100, "currency": "EUR", "example": True},
        split={"master": 0.47, "composition": 0.28, "artist": 0.25})
    put(song_id="t-new", status="pending_approval")
    put(song_id="t-hit", status="refused")
    put(song_id="t-duo", status="pending_approval", seed=True)

    body = client.get("/api/insights/artists").json()
    no_forbidden(body)
    assert [a["artist"] for a in body] == ["Șerban Probă", "Ana Test & Ion Demo"]  # by requests; no empty artist
    serban = body[0]
    assert serban["songs"] == [{"song_id": "t-hit", "title": "Piesa de test 0"},
                               {"song_id": "t-new", "title": "Piesa de test 1"}]
    assert (serban["requests"], serban["issued"], serban["waiting"], serban["refused"]) == (4, 2, 1, 1)
    assert serban["example_total"] == 300
    assert serban["artist_share_total"] == 65.0
    assert serban["example"] is True and serban["currency"] == "EUR"
    assert body[1]["requests"] == 1  # seed rows count here unless include_seed=0
    assert client.get("/api/insights/artists?include_seed=0").json()[1]["requests"] == 0


def test_artist_detail(client):
    put(song_id="t-hit", created_at=z(NOW - timedelta(hours=3)), category="betting", status="pending_approval",
        price={"amount": 140, "currency": "EUR", "example": True})
    put(song_id="t-new", created_at=z(NOW - timedelta(hours=1)), category="fashion", status="revoked",
        customer_name="Atelierul Exemplu")
    put(song_id="t-duo")

    r = client.get("/api/insights/artists/serban proba")  # case and accents do not matter
    assert r.status_code == 200, r.text
    body = r.json()
    no_forbidden(body)
    assert body["artist"] == "Șerban Probă" and body["example"] is True
    songs = {s["song_id"]: s for s in body["songs"]}
    assert set(songs) == {"t-hit", "t-new"}
    assert songs["t-hit"]["categories"]["betting"] == "approval"
    assert songs["t-hit"]["categories"]["politics"] == "refused"
    assert songs["t-hit"]["categories"]["coffee"] == "auto"
    assert songs["t-hit"]["artist_price"] is None and songs["t-hit"]["price"]["source"] == "grid"
    assert [m["id"] for m in body["modes"]] == ["auto", "approval", "refused"]

    reqs = body["requests"]
    assert [q["song_id"] for q in reqs] == ["t-new", "t-hit"]  # newest first
    assert reqs[0]["status"] == "revoked" and reqs[0]["status_label"]
    assert reqs[0]["category_label"] == "Modă" and reqs[0]["customer_name"] == "Atelierul Exemplu"
    assert reqs[1]["status_label"] == "Așteaptă acordul"
    assert reqs[1]["amount"] == 140 and reqs[1]["artist_share_amount"] == 28.0 and reqs[1]["example"] is True
    assert body["totals"]["requests"] == 2 and body["totals"]["waiting"] == 1 and body["totals"]["revoked"] == 1
    assert body["totals"]["example_total"] == 0  # only issued drafts count

    assert client.get("/api/insights/artists/ana test & ion demo").json()["artist"] == "Ana Test & Ion Demo"
    # a whole name inside the credit finds the duo's songs; a part of a name does not
    ana = client.get("/api/insights/artists/ana TEST").json()
    assert ana["artist"] == "Ana Test" and [x["song_id"] for x in ana["songs"]] == ["t-duo"]
    assert client.get("/api/insights/artists/Ana").status_code == 404


def test_artist_detail_with_artist_price(client):
    from api.commerce import controls
    controls.set_price("t-new", 300)
    body = client.get("/api/insights/artists/ȘERBAN PROBĂ").json()
    songs = {s["song_id"]: s for s in body["songs"]}
    assert songs["t-new"]["artist_price"] == 300 and songs["t-new"]["price"]["source"] == "artist"


def test_unknown_artist_404(client):
    r = client.get("/api/insights/artists/Nimeni Exemplu")
    assert r.status_code == 404
    detail = r.json()["detail"]
    assert detail["error"] == "unknown_artist"
    assert "Nimeni Exemplu" in detail["message"] and "catalog" in detail["message"]


def test_insights_never_write(client, data):
    put()
    before = (data / "sales.db").read_bytes()
    for url in ("/api/insights/demand", "/api/insights/today", "/api/insights/artists",
                "/api/insights/artists/Șerban Probă"):
        assert client.get(url).status_code == 200
    assert (data / "sales.db").read_bytes() == before
