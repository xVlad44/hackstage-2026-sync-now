"""Commerce half: quote grid, rules, sales, summary, licence page, QR. Runs against a temporary data directory."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FORBIDDEN = ["licență validă", "licenta valida", "venit", "venituri", "revenue", "câștig"]

CATALOGUE = {"songs": [
    {"song_id": "t-hit", "rights": "clear", "tier": "hit",
     "rules": {"refused_categories": ["betting", "alcohol"], "artist_share": 0.2}},
    {"song_id": "t-new", "rights": "clear", "tier": "new_release",
     "rules": {"refused_categories": ["betting"], "artist_share": 0.25}},
    {"song_id": "t-cat", "rights": "to_check", "tier": "catalogue",
     "rules": {"refused_categories": [], "artist_share": 0.2}},
    {"song_id": "t-cat-clear", "rights": "clear", "tier": "catalogue",
     "rules": {"refused_categories": [], "artist_share": 0.15}},
    {"song_id": "t-out", "rights": "excluded", "tier": "hit",
     "rules": {"refused_categories": [], "artist_share": 0.2}},
]}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path))
    # Another test file may have imported api.main, which loads the laptop's .env: the public address set there
    # would replace the request's own address in every QR and licence link.
    monkeypatch.delenv("SYNC_NOW_PUBLIC_BASE", raising=False)
    (tmp_path / "catalogue.json").write_text(json.dumps(CATALOGUE), encoding="utf-8")
    for i, song in enumerate(CATALOGUE["songs"]):
        d = tmp_path / "songs" / song["song_id"]
        d.mkdir(parents=True)
        (d / "analysis.json").write_text(json.dumps({
            "song_id": song["song_id"], "title": f"Piesa de test {i}", "artist": "Ton de probă",
            "tempo_bpm": 100.0 + i, "duration": 90.0, "features": {"energy": 0.5, "moods": ["warm"]},
        }), encoding="utf-8")
    from api.routes_commerce import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, base_url="http://192.168.43.10:8000")


def q(client, kind="festival_sponsor", song="t-new", **use):
    r = client.post("/api/quote", json={"customer_kind": kind, "song_id": song, "use": use})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["example"] is True and body["price"]["example"] is True
    return body["amount"]


def sale(client, kind="festival_sponsor", name="Cafeneaua de Test", category="coffee", song="t-hit", **use):
    r = client.post("/api/sales", json={"customer_kind": kind, "customer_name": name, "category": category,
                                        "song_id": song, "use": use, "video_path": "renders/r_001.mp4"})
    assert r.status_code == 200, r.text
    return r.json()


# ---------- catalogue and options ----------

def test_catalogue_joins_analysis(client):
    songs = {s["song_id"]: s for s in client.get("/api/catalogue").json()["songs"]}
    assert songs["t-hit"]["title"] == "Piesa de test 0"
    assert songs["t-hit"]["artist"] == "Ton de probă"
    assert songs["t-hit"]["tempo_bpm"] == 100.0
    assert songs["t-hit"]["rights"] == "clear" and songs["t-hit"]["offered"] is True
    assert songs["t-cat"]["rights"] == "to_check" and songs["t-cat"]["offered"] is False
    # the catalogue's list first, then the categories added on 12 Dec that start refused (labels.DEFAULT_MODES)
    assert songs["t-hit"]["rules"]["refused_categories"] == ["betting", "alcohol", "adult", "weapons"]
    assert songs["t-hit"]["tier"] == "hit"


def test_options(client):
    o = client.get("/api/options").json()
    assert [k["id"] for k in o["customer_kinds"]] == ["local_brand", "festival_sponsor", "creator_brand_deal",
                                                      "agency"]
    assert o["customer_kinds"][0]["label"] == "Brand local"
    cats = {c["id"]: c["label"] for c in o["categories"]}
    for c in ["coffee", "food", "fashion", "fitness", "automotive", "tech", "kids", "alcohol", "betting"]:
        assert c in cats
    assert cats["betting"] == "Pariuri și jocuri de noroc"
    assert {t["id"] for t in o["territories"]} == {"RO", "CEE", "worldwide"}
    assert o["videos"] == [1, 2, 3, 4, 5]


# ---------- the quote grid ----------

def test_quote_moves_with_each_input(client):
    base = dict(platforms=["tiktok"], paid=False, territory="RO", videos=1, months=3)
    b = q(client, **base)
    assert q(client, **{**base, "paid": True}) > b
    assert q(client, **{**base, "territory": "CEE"}) > b
    assert q(client, **{**base, "territory": "worldwide"}) > q(client, **{**base, "territory": "CEE"})
    assert q(client, **{**base, "videos": 2}) > b
    assert q(client, **{**base, "videos": 5}) > q(client, **{**base, "videos": 2})
    assert q(client, **{**base, "months": 12}) > q(client, **{**base, "months": 6}) > b
    assert q(client, **{**base, "months": 1}) < b
    assert q(client, **{**base, "platforms": ["tiktok", "instagram"]}) > b
    # tier: hit > new release > catalogue
    assert q(client, song="t-hit", **base) > b > q(client, song="t-cat", **base)
    # customer kind: agency > festival sponsor > creator
    assert q(client, kind="agency", **base) > b > q(client, kind="creator_brand_deal", **base)


def test_quote_range_and_breakdown(client):
    low = q(client, kind="creator_brand_deal", song="t-cat", platforms=["tiktok"], months=1)
    high = q(client, kind="agency", song="t-hit", platforms=["tiktok", "instagram", "youtube_shorts", "facebook"],
             paid=True, territory="worldwide", videos=5, months=12)
    assert 80 <= low < 200
    assert 1000 < high < 5000
    r = client.post("/api/quote", json={"customer_kind": "agency", "song_id": "t-hit", "use": {}}).json()
    assert r["currency"] == "EUR" and r["label"].endswith(" EUR") and "exemplu" not in r["label"]
    assert [s["key"] for s in r["breakdown"]][:3] == ["base", "tier", "paid"]
    assert r["credit_required"] is False and r["credit_text"] is None


def test_quote_promo(client):
    base = dict(platforms=["tiktok"], paid=False, territory="RO", videos=1, months=3)
    free = client.post("/api/quote", json={"customer_kind": "festival_sponsor", "song_id": "t-new",
                                           "use": {**base, "mode": "promo"}}).json()
    assert free["amount"] == 0 and free["example"] is True
    assert free["credit_required"] is True
    assert free["credit_text"] == "Muzica: Ton de probă – „Piesa de test 1”"
    paid_promo = q(client, **{**base, "paid": True, "mode": "promo"})
    assert 0 < paid_promo <= 0.3 * q(client, **{**base, "paid": True})
    # the launch offer exists for new releases only, as on the phone
    r = client.post("/api/quote", json={"customer_kind": "festival_sponsor", "song_id": "t-hit",
                                        "use": {**base, "mode": "promo"}})
    assert r.status_code == 422 and "lansare" in r.json()["detail"]["message"]


def test_quote_rejects_bad_input(client):
    # more than 5 videos is a hand-off to the label's team (test_sale_lifecycle.py), more than 50 is an error
    for use in [{"videos": 51}, {"videos": 0}, {"months": 0}, {"territory": "mars"}, {"platforms": ["fax"]},
                {"mode": "x"}]:
        r = client.post("/api/quote", json={"customer_kind": "agency", "song_id": "t-hit", "use": use})
        assert r.status_code == 422, use
    assert client.post("/api/quote", json={"customer_kind": "agency", "song_id": "nope", "use": {}}).status_code == 404
    assert client.post("/api/quote", json={"customer_kind": "pirate", "song_id": "t-hit",
                                           "use": {}}).status_code == 422


# ---------- sales and rules ----------

def test_betting_refused_by_rule(client):
    s = sale(client, category="betting", name="Miza Test")
    assert s["status"] == "refused"
    assert s["refusal_reason"] == "Refuzat: artistul nu acceptă pariuri"
    assert s["licence_id"] is None
    alc = sale(client, category="alcohol")
    assert alc["refusal_reason"] == "Refuzat: artistul nu acceptă alcool"


def test_rules_before_rights_and_pending(client):
    p = sale(client, song="t-cat", category="fitness")
    assert p["status"] == "pending_approval" and p["licence_id"] is None and p["refusal_reason"] is None
    out = sale(client, song="t-out")
    assert out["status"] == "refused"


def test_licence_ids_increase_and_shape(client):
    a = sale(client)
    sale(client, category="betting")  # refused: takes no licence number
    b = sale(client, song="t-new", category="fashion", kind="creator_brand_deal")
    assert a["licence_id"].endswith("-0001") and b["licence_id"].endswith("-0002")
    assert a["licence_id"].startswith("SN-") and a["status"] == "draft_issued"
    for key in ["sale_id", "licence_id", "created_at", "customer_kind", "customer_name", "category", "song_id",
                "use", "price", "split", "status", "refusal_reason", "video_path"]:
        assert key in a
    assert a["price"] == {"amount": a["price"]["amount"], "currency": "EUR", "example": True}
    assert a["created_at"].endswith("Z")
    listed = client.get("/api/sales").json()
    assert [x["sale_id"] for x in listed] == [b["sale_id"], listed[1]["sale_id"], a["sale_id"]]


SPLIT_NOTE = "Artistul este plătit din partea de master, după contractul lui cu casa de discuri."


def test_split_rows_on_the_page_add_up_to_the_price():
    from api.routes_commerce import _split_amounts
    half = {"master": 0.5, "composition": 0.5}
    assert _split_amounts(295, half) == [148, 147]  # half up for the master, the rest for the composition
    assert _split_amounts(125, half) == [63, 62]
    assert _split_amounts(0, half) == [0, 0]
    for amount in range(0, 400):
        assert sum(_split_amounts(amount, {"master": 0.6, "composition": 0.4})) == amount
        assert sum(_split_amounts(amount, {"master": 0.4, "composition": 0.4, "artist": 0.2})) == amount


def test_split_is_master_and_composition_half_and_half_by_default(client):
    # the artist is not a third slice: artist_share on a song's rules (0.2, 0.25, 0.15 here) is ignored
    for song in ["t-hit", "t-new", "t-cat-clear"]:
        s = sale(client, song=song)
        assert s["split"] == {"master": 0.5, "composition": 0.5}
        assert s["split_note"] == SPLIT_NOTE
    from api.commerce import labels
    assert labels.SPLIT_PARTS == {"master": "Master (casa de discuri)",
                                  "composition": "Compoziție (editori și autori)"}


def test_split_from_the_songs_own_shares(client, tmp_path):
    from api.commerce import rules
    own = {"rules": {"master_share": 3, "composition_share": 1, "artist_share": 0.4}}
    assert rules.split(own) == {"master": 0.75, "composition": 0.25}
    assert rules.split({"rules": {"master_share": 0.6, "composition_share": 0.4}}) == {"master": 0.6,
                                                                                       "composition": 0.4}
    for odd in ({"master_share": 0.7}, {"master_share": "x", "composition_share": 1},
                {"master_share": 0, "composition_share": 0}, {"master_share": -1, "composition_share": 1}, {}):
        assert rules.split({"rules": odd}) == {"master": 0.5, "composition": 0.5}, odd
    assert rules.split({}) == {"master": 0.5, "composition": 0.5}
    cat = json.loads((tmp_path / "catalogue.json").read_text(encoding="utf-8"))
    cat["songs"][0]["rules"].update({"master_share": 0.6, "composition_share": 0.4})
    (tmp_path / "catalogue.json").write_text(json.dumps(cat), encoding="utf-8")
    s = sale(client, song="t-hit")
    assert s["split"] == {"master": 0.6, "composition": 0.4}
    assert client.get(f"/api/sales/{s['sale_id']}").json()["split"] == {"master": 0.6, "composition": 0.4}


def test_the_split_note_is_on_the_quote_the_sale_and_the_summary(client):
    r = client.post("/api/quote", json={"customer_kind": "local_brand", "song_id": "t-hit", "use": {}})
    assert r.status_code == 200
    assert r.json()["split"] == {"master": 0.5, "composition": 0.5} and r.json()["split_note"] == SPLIT_NOTE
    s = sale(client)
    assert s["split_note"] == SPLIT_NOTE
    assert client.get(f"/api/sales/{s['sale_id']}").json()["split_note"] == SPLIT_NOTE
    assert all(x["split_note"] == SPLIT_NOTE for x in client.get("/api/sales").json())
    summary = client.get("/api/summary").json()
    assert summary["split_note"] == SPLIT_NOTE
    half = s["price"]["amount"] / 2
    assert summary["split_amounts"] == {"master": round(half, 2), "composition": round(half, 2)}  # no artist part


def test_old_three_part_sales_and_new_sales_add_up_in_the_summary(client):
    import sqlite3

    from api.commerce import store
    new = sale(client)  # two parts
    old = {**new, "sale_id": "s_old", "licence_id": "SN-2025-0999",  # saved before the two-part split
           "price": {"amount": 100, "currency": "EUR", "example": True},
           "split": {"master": 0.5, "composition": 0.3, "artist": 0.2}}
    old.pop("split_note")  # an API field, never stored
    with sqlite3.connect(store.db_path()) as conn:
        conn.execute("INSERT INTO sales (sale_id, licence_id, created_at, customer_kind, song_id, status, amount, "
                     "data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (old["sale_id"], old["licence_id"], old["created_at"], old["customer_kind"], old["song_id"],
                      old["status"], 100, json.dumps(old, ensure_ascii=False)))
    s = client.get("/api/summary").json()
    amounts = s["split_amounts"]
    assert list(amounts) == ["master", "composition", "artist"]
    half = new["price"]["amount"] / 2
    assert amounts == {"master": round(half + 50, 2), "composition": round(half + 30, 2), "artist": 20.0}
    assert abs(sum(amounts.values()) - s["example_total"]["amount"]) < 0.05
    assert client.get("/api/sales/s_old").json()["split"] == {"master": 0.5, "composition": 0.3, "artist": 0.2}
    html = client.get("/licence/SN-2025-0999").text  # the old draft keeps its three parts on its page
    assert "Artist</td>" in html and "Cota artistului: 20%." in html


def test_sale_validation(client):
    r = client.post("/api/sales", json={"customer_kind": "agency", "customer_name": "  ", "category": "coffee",
                                        "song_id": "t-hit", "use": {}})
    assert r.status_code == 422
    r = client.post("/api/sales", json={"customer_kind": "agency", "customer_name": "X", "category": "fireworks",
                                        "song_id": "t-hit", "use": {}})
    assert r.status_code == 422


def test_summary_numbers(client):
    a = sale(client, kind="festival_sponsor")
    b = sale(client, kind="agency", song="t-new", category="tech")
    sale(client, kind="agency", category="betting")
    sale(client, kind="creator_brand_deal", song="t-cat")
    s = client.get("/api/summary").json()
    assert s["example"] is True
    assert s["counts"] == {"total": 4, "draft_issued": 2, "refused": 1, "pending_approval": 1, "revoked": 0,
                           "lead": 0}
    assert s["refused_count"] == 1
    assert s["example_total"] == {"amount": a["price"]["amount"] + b["price"]["amount"], "currency": "EUR",
                                  "example": True}
    kinds = {k["customer_kind"]: k for k in s["by_customer_kind"]}
    assert kinds["agency"]["count"] == 2 and kinds["agency"]["refused"] == 1
    assert kinds["agency"]["example_amount"] == b["price"]["amount"]
    songs = {x["song_id"]: x for x in s["by_song"]}
    assert songs["t-hit"]["count"] == 2 and songs["t-hit"]["title"] == "Piesa de test 0"
    assert abs(sum(s["split_amounts"].values()) - s["example_total"]["amount"]) < 0.05
    assert s["refusals"][0]["refusal_reason"] == "Refuzat: artistul nu acceptă pariuri"


def test_empty_summary(client):
    s = client.get("/api/summary").json()
    assert s["counts"]["total"] == 0 and s["example_total"]["amount"] == 0
    assert client.get("/api/sales").json() == []


# ---------- licence page and QR ----------

def test_licence_page(client):
    s = sale(client, name="Cafeneaua <Test>", category="coffee")
    r = client.get(f"/licence/{s['licence_id']}")
    assert r.status_code == 200
    html = r.text
    low = html.lower()
    assert "draft" in low and "exemplu" not in low and "demo" not in low
    assert "licență validă" not in low and "!" not in html.split("<script>")[0].split("</style>")[1]
    assert "url('/fonts/syne-latin-wght-normal.woff2')" in html and "font-display: swap" in html
    assert "url('/fonts/schibsted-grotesk-latin-ext-wght-normal.woff2')" in html
    assert "text-transform: uppercase" not in html and "letter-spacing" not in html
    assert "--muted: rgba(18, 18, 18, 0.72)" in html and "Tip de preț" not in html
    assert "Cafeneaua &lt;Test&gt;" in html  # escaped
    assert "Piesa de test 0" in html and "Ton de probă" in html
    assert "Împărțire" in html and "50%" in html and "20%" not in html
    assert "Master (casa de discuri)" in html and "Compoziție (editori și autori)" in html
    assert "Artistul este plătit din partea de master" in html and "Cota artistului" not in html
    assert "pariuri" in low  # the rule that applied
    assert "@media print" in html
    for word in FORBIDDEN:
        assert word not in low, word


def test_licence_page_promo_credit(client):
    s = sale(client, song="t-new", category="fashion", mode="promo")
    html = client.get(f"/licence/{s['licence_id']}").text
    assert "Muzica: Ton de probă – „Piesa de test 1”" in html
    assert "Gratuit" in html


def test_licence_missing(client):
    r = client.get("/licence/SN-2026-9999")
    assert r.status_code == 404
    assert "Nu am găsit" in r.text and "SN-2026-9999" in r.text


def test_qr_points_at_licence_url(client):
    s = sale(client)
    r = client.get(f"/api/licences/{s['licence_id']}/qr.svg")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in r.text
    assert f"http://192.168.43.10:8000/licence/{s['licence_id']}" in r.text  # segno writes the URL as <title>
    assert client.get("/api/licences/SN-2026-9999/qr.svg").status_code == 404


def test_qr_decodes_to_url(client):
    s = sale(client)
    import segno
    url = f"http://192.168.43.10:8000/licence/{s['licence_id']}"
    expected = segno.make(url, error="m")
    svg = client.get(f"/api/licences/{s['licence_id']}/qr.svg").text
    buf = __import__("io").BytesIO()
    expected.save(buf, kind="svg", scale=8, border=2, dark="#141614", light="#ffffff", xmldecl=False, title=url)
    assert svg == buf.getvalue().decode()


# ---------- seed ----------

def test_seed_and_reset(client):
    from api.commerce import seed, store
    made = seed.seed()
    assert len(made) == 7  # what each example shows is checked in test_commerce_controls.py
    statuses = [m["status"] for m in made]
    assert "refused" in statuses and "pending_approval" in statuses and "draft_issued" in statuses
    assert all(m["split"] == {"master": 0.5, "composition": 0.5} for m in made)  # the two-part split
    assert seed.seed() == []  # not twice
    summary = client.get("/api/summary").json()
    assert summary["counts"]["total"] == 7 and "artist" not in summary["split_amounts"]
    seed.main(["--reset"])
    assert store.count() == 0


def test_parallel_sales_get_unique_licence_ids(client):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda i: sale(client, name=f"Brand {i}"), range(16)))
    ids = sorted(r["licence_id"] for r in results)
    assert len(set(ids)) == 16
    assert ids[0].endswith("-0001") and ids[-1].endswith("-0016")
