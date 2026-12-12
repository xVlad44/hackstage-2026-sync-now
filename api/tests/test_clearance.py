"""Platform accounts on a request and the clearance checklist on the sale (CONTRACTS.md, "Clearance"): accounts kept
for the use's platforms, the fixed texts per platform, the label's marks and every refusal, the text for the
distributor, the licence page block, refused and old sales, the seed. Runs against a temporary data directory."""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

CATALOGUE = {"songs": [
    {"song_id": "t-hit", "rights": "clear", "tier": "hit",
     "rules": {"approval_categories": ["alcohol"], "refused_categories": ["betting"], "artist_share": 0.2}},
    {"song_id": "t-cat", "rights": "to_check", "tier": "catalogue", "rules": {"refused_categories": []}},
]}
NOTE = ("Pași pregătiți pentru casa de discuri și distribuitorul ei. Nimic nu a fost trimis și niciun cont nu a fost "
        "trecut pe vreo listă.")
YOUTUBE = {
    "kind": "allowlist", "title": "Lista albă Content ID",
    "what": "Canalul brandului se adaugă pe lista albă a celui care administrează Content ID pentru catalog. De "
            "atunci, clipurile urcate pe canal nu mai primesc revendicări automate.",
    "who": "Casa de discuri sau distribuitorul care ține contul de Content ID",
    "caution": "Lista e pe canal, nu pe piesă și nu pe perioadă: canalul se scoate de pe listă când expiră licența. "
               "Revendicările de dinainte nu se retrag singure. Dacă și editorul revendică piesa, adaugă canalul "
               "separat.",
    "source": "support.google.com/youtube/answer/6070344",
}
META = {
    "kind": "allowlist", "title": "Lista albă Meta",
    "what": "Pagina și contul brandului se trec pe lista albă a deținătorului de drepturi, ca sunetul să nu fie oprit "
            "automat.",
    "who": "Deținătorul de drepturi, de obicei prin distribuitor",
    "caution": "Decizia e a deținătorului de drepturi. Meta nu spune public că lista acoperă și reclamele sau "
               "postările promovate: de confirmat cu distribuitorul. Postările de dinainte rămân revendicate.",
    "source": "facebook.com/government-nonprofits/blog/music-for-videos-on-facebook-and-instagram",
}
TIKTOK = {
    "kind": "proof", "title": "Dovada licenței pentru TikTok",
    "what": "TikTok nu are o listă albă publică. Clipul se urcă cu sunetul inclus, iar brandul răspunde de drepturi; "
            "licența e dovada.",
    "who": "Brandul, cu licența de la casa de discuri",
    "caution": "TikTok poate opri sunetul dacă socotește folosirea neautorizată. La campaniile administrate cere "
               "documentul de autorizare.",
    "source": "ads.tiktok.com/help/article/ad-serving-policy",
}
ALL = ["youtube_shorts", "instagram", "facebook", "tiktok"]


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path))
    monkeypatch.delenv("SYNC_NOW_PUBLIC_BASE", raising=False)
    (tmp_path / "catalogue.json").write_text(json.dumps(CATALOGUE), encoding="utf-8")
    for i, song in enumerate(CATALOGUE["songs"]):
        d = tmp_path / "songs" / song["song_id"]
        d.mkdir(parents=True)
        (d / "analysis.json").write_text(json.dumps({
            "song_id": song["song_id"], "title": f"Piesa de test {i}", "artist": "Ton de Probă",
            "tempo_bpm": 100.0 + i, "duration": 90.0, "features": {"energy": 0.5, "moods": ["warm"]},
        }), encoding="utf-8")
    return tmp_path


@pytest.fixture()
def client(data):
    from api.routes_commerce import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, base_url="http://192.168.43.10:8000")


def sale(client, platforms=None, accounts=None, category="coffee", song="t-hit", months=3) -> dict:
    body = {"customer_kind": "local_brand", "customer_name": "Cafeneaua Boabe Lente", "category": category,
            "song_id": song, "use": {"platforms": platforms or ["instagram"], "months": months}}
    if accounts is not None:
        body["accounts"] = accounts
    r = client.post("/api/sales", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def mark(client, sale_id, platform, status="done", code=200) -> dict:
    r = client.post(f"/api/sales/{sale_id}/clearance", json={"platform": platform, "status": status})
    assert r.status_code == code, r.text
    return r.json()


def _items(s: dict) -> dict[str, dict]:
    return {i["platform"]: i for i in s["clearance"]["items"]}


# ---------- accounts ----------

def test_accounts_are_trimmed_and_kept_only_for_the_use(client):
    s = sale(client, platforms=["youtube_shorts", "instagram"],
             accounts={"youtube": "  Canal   Cafeneaua  ", "instagram": "@" + "c" * 100, "facebook": "@pagina",
                       "tiktok": "@cafeneaua", "myspace": "x"})
    assert s["accounts"] == {"youtube": "Canal Cafeneaua", "instagram": "@" + "c" * 79}
    assert client.get(f"/api/sales/{s['sale_id']}").json()["accounts"] == s["accounts"]
    empty = sale(client, platforms=["instagram", "facebook"], accounts={"instagram": "   ", "facebook": 12})
    assert empty["accounts"] == {}
    assert sale(client, accounts="@nu-e-un-dictionar")["accounts"] == {}
    # the quote ignores accounts
    r = client.post("/api/quote", json={"customer_kind": "local_brand", "song_id": "t-hit",
                                        "use": {"platforms": ["instagram"]}, "accounts": {"instagram": "@x"}})
    assert r.status_code == 200 and "accounts" not in r.json() and "clearance" not in r.json()


# ---------- the checklist ----------

def test_one_item_per_platform_with_the_fixed_texts(client):
    s = sale(client, platforms=ALL, months=6,
             accounts={"youtube": "Canal Boabe Lente", "instagram": "@cafeneauaboabelente",
                       "tiktok": "@cafeneauaboabelente"})
    c = s["clearance"]
    assert c["note"] == NOTE
    issued = date.fromisoformat(s["issued_at"][:10])
    assert c["window"]["from"] == issued.isoformat()
    to = date.fromisoformat(c["window"]["to"])
    assert (to.year * 12 + to.month) - (issued.year * 12 + issued.month) == 6
    assert [i["platform"] for i in c["items"]] == ["youtube", "instagram", "facebook", "tiktok"]
    items = _items(s)
    assert {k: items["youtube"][k] for k in YOUTUBE} == YOUTUBE
    assert {k: items["instagram"][k] for k in META} == META and {k: items["facebook"][k] for k in META} == META
    assert {k: items["tiktok"][k] for k in TIKTOK} == TIKTOK
    assert [items[p]["platform_label"] for p in ("youtube", "instagram", "facebook", "tiktok")] == [
        "YouTube", "Instagram", "Facebook", "TikTok"]
    for p in ("youtube", "instagram", "tiktok"):
        assert items[p]["status"] == "prepared" and items[p]["status_label"] == "Pregătit, de făcut"
        assert items[p]["done_at"] is None
    assert items["youtube"]["account"] == "Canal Boabe Lente"
    fb = items["facebook"]
    assert fb["account"] is None and fb["status"] == "missing_account"
    assert fb["status_label"] == "Brandul nu a dat contul"
    for item in c["items"]:
        assert set(item) == {"platform", "platform_label", "account", "kind", "title", "what", "who", "caution",
                             "status", "status_label", "done_at", "source"}
    # TikTok's proof is prepared without an account too
    bare = _items(sale(client, platforms=["tiktok"]))["tiktok"]
    assert bare["account"] is None and bare["status"] == "prepared"


def test_a_waiting_sale_has_no_window_yet_and_a_refused_sale_no_clearance(client):
    waiting = sale(client, song="t-cat", platforms=["instagram"], accounts={"instagram": "@x"})
    assert waiting["status"] == "pending_approval"
    assert waiting["clearance"]["window"] == {"from": None, "to": None}
    assert waiting["clearance"]["items"][0]["status"] == "prepared"
    refused = sale(client, category="betting", accounts={"instagram": "@x"})
    assert refused["status"] == "refused" and refused["clearance"] is None
    assert all("clearance" in s for s in client.get("/api/sales").json())


# ---------- the label marks a step ----------

def test_mark_done_and_take_it_back(client):
    s = sale(client, platforms=["youtube_shorts", "instagram"], accounts={"youtube": "Canal Boabe Lente"})
    out = mark(client, s["sale_id"], "youtube")
    yt = _items(out)["youtube"]
    assert yt["status"] == "done" and yt["done_at"]
    assert yt["status_label"].startswith("Marcat ca făcut de casa de discuri, ")
    kinds = [e["kind"] for e in out["events"]]
    assert kinds.count("clearance_done") == 1
    done_event = next(e for e in out["events"] if e["kind"] == "clearance_done")
    assert done_event["by"] == "label" and "Canal Boabe Lente" in done_event["detail"]["text"]
    again = mark(client, s["sale_id"], "youtube")  # already done: nothing new is written
    assert [e["kind"] for e in again["events"]].count("clearance_done") == 1
    back = mark(client, s["sale_id"], "youtube", "prepared")
    yt = _items(back)["youtube"]
    assert yt["status"] == "prepared" and yt["done_at"] is None and yt["status_label"] == "Pregătit, de făcut"
    assert [e["kind"] for e in back["events"]].count("clearance_undone") == 1
    assert _items(client.get(f"/api/sales/{s['sale_id']}").json())["youtube"]["status"] == "prepared"


def test_every_refusal_of_a_mark(client):
    s = sale(client, platforms=["youtube_shorts", "instagram"], accounts={"youtube": "Canal Boabe Lente"})
    sid = s["sale_id"]
    r = mark(client, "s_999", "youtube", code=404)
    assert r["detail"]["error"] == "unknown_sale"
    assert mark(client, sid, "facebook", code=404)["detail"]["error"] == "unknown_platform"  # not in the use
    assert mark(client, sid, "myspace", code=404)["detail"]["error"] == "unknown_platform"
    no_account = mark(client, sid, "instagram", code=409)["detail"]
    assert no_account["error"] == "missing_account" and "Instagram" in no_account["message"]
    assert mark(client, sid, "youtube", "maybe", code=422)["detail"]["error"] == "bad_request"
    waiting = sale(client, song="t-cat", platforms=["youtube_shorts"], accounts={"youtube": "Canal"})
    assert mark(client, waiting["sale_id"], "youtube", code=409)["detail"]["error"] == "not_issued"
    refused = sale(client, category="betting", platforms=["youtube_shorts"], accounts={"youtube": "Canal"})
    assert mark(client, refused["sale_id"], "youtube", code=409)["detail"]["error"] == "not_issued"
    assert client.post(f"/api/sales/{sid}/revoke", json={}).status_code == 200
    gone = mark(client, sid, "youtube", code=409)["detail"]
    assert gone["error"] == "not_issued" and "Draft retras" in gone["message"]
    assert not any(e["kind"].startswith("clearance") for e in client.get(f"/api/sales/{sid}").json()["events"])


# ---------- the text for the distributor ----------

def test_the_request_text_names_the_accounts_and_the_period_and_never_tiktok(client):
    s = sale(client, platforms=ALL, months=3,
             accounts={"youtube": "Canal Boabe Lente", "instagram": "@cafeneauaboabelente",
                       "facebook": "Cafeneaua Boabe Lente", "tiktok": "@cafeneauaboabelente"})
    r = client.get(f"/api/sales/{s['sale_id']}/clearance/request")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["note"] == "Text pregătit. Nimic nu a fost trimis."
    text = body["text"]
    from api.commerce import store
    from api.commerce.clearance import date_ro
    start, end = store.licence_term(s)
    assert f"Perioada: {date_ro(start)} – {date_ro(end)}" in text
    assert "Brand: Cafeneaua Boabe Lente" in text and f"Draft de licență: {s['licence_id']}" in text
    assert "Piesa: „Piesa de test 0”, Ton de Probă" in text
    assert "YouTube, canalul Canal Boabe Lente" in text and "Content ID" in text
    assert f"scoateți de pe listă pe {date_ro(end)}" in text
    assert "contul de Instagram @cafeneauaboabelente și pagina de Facebook Cafeneaua Boabe Lente" in text
    assert "postările promovate și reclamele" in text
    assert "TikTok" not in text and "tiktok" not in text.lower()
    assert "!" not in text and "licență validă" not in text.lower()
    # only Facebook: the page alone
    fb = sale(client, platforms=["facebook"], accounts={"facebook": "Pagina Boabe"})
    assert "pagina de Facebook Pagina Boabe: vă rugăm să o adăugați" in client.get(
        f"/api/sales/{fb['sale_id']}/clearance/request").json()["text"]


def test_the_request_text_is_refused_without_an_issued_draft_or_an_allowlist_account(client):
    only_tiktok = sale(client, platforms=["tiktok", "instagram"], accounts={"tiktok": "@cafeneaua"})
    r = client.get(f"/api/sales/{only_tiktok['sale_id']}/clearance/request")
    assert r.status_code == 409 and r.json()["detail"]["error"] == "no_accounts"
    waiting = sale(client, song="t-cat", platforms=["instagram"], accounts={"instagram": "@x"})
    r = client.get(f"/api/sales/{waiting['sale_id']}/clearance/request")
    assert r.status_code == 409 and r.json()["detail"]["error"] == "not_issued"
    assert client.get("/api/sales/s_999/clearance/request").status_code == 404


# ---------- the licence page ----------

def test_the_licence_page_lists_the_steps_and_says_done_only_when_marked(client):
    s = sale(client, platforms=["youtube_shorts", "facebook"], accounts={"youtube": "Canal Boabe Lente"})
    html = client.get(f"/licence/{s['licence_id']}").text
    assert 'id="h-platforme"' in html and ">Platforme</h2>" in html
    assert "YouTube, Canal Boabe Lente: Lista albă Content ID. <span class=\"muted\">Se ocupă casa de discuri</span>" in html
    assert "Facebook: Lista albă Meta. <span class=\"muted\">Nu ai adăugat contul</span>" in html
    assert "Casa de discuri face acești pași după licență. Încă nu s-a făcut nimic pe platforme." in html
    assert "Făcut de casa de discuri" not in html and NOTE not in html  # the console's words stay off the page
    assert "Pregătit, de făcut" not in html and "Brandul nu a dat contul" not in html
    mark(client, s["sale_id"], "youtube")
    html = client.get(f"/licence/{s['licence_id']}").text
    assert "Lista albă Content ID. <span class=\"muted\">Făcut de casa de discuri</span>" in html
    assert "Casa de discuri face acești pași după licență.</p>" in html and "Încă nu s-a făcut nimic" not in html
    api = client.get(f"/api/sales/{s['sale_id']}").json()["clearance"]  # the API keeps its own words
    assert api["note"] == NOTE and api["items"][0]["status_label"].startswith("Marcat ca făcut de casa de discuri, ")


# ---------- old sales and the seed ----------

def test_an_old_sale_without_accounts_still_reads(client, data):
    from api.commerce import store
    new = sale(client, platforms=["instagram", "tiktok"])
    old = {k: v for k, v in new.items() if k not in ("accounts", "clearance_marks", "clearance", "split_note",
                                                       "rule_now", "events")}
    old.update({"sale_id": "s_old", "licence_id": "SN-2025-0900"})
    with sqlite3.connect(store.db_path()) as conn:
        conn.execute("INSERT INTO sales (sale_id, licence_id, created_at, customer_kind, song_id, status, amount, "
                     "data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (old["sale_id"], old["licence_id"], old["created_at"], old["customer_kind"], old["song_id"],
                      old["status"], old["price"]["amount"], json.dumps(old, ensure_ascii=False)))
    got = client.get("/api/sales/s_old").json()
    assert got["accounts"] == {} and [i["status"] for i in got["clearance"]["items"]] == ["missing_account",
                                                                                            "prepared"]
    assert client.get("/licence/SN-2025-0900").status_code == 200
    assert mark(client, "s_old", "instagram", code=409)["detail"]["error"] == "missing_account"


def test_the_seed_gives_two_drafts_example_accounts_and_marks_one_step(client):
    from api.commerce import seed
    made = seed.seed(force=True)
    with_accounts = [s for s in made if s.get("accounts")]
    assert len(with_accounts) == 2 and all(s["status"] == "draft_issued" for s in with_accounts)
    assert any(s["accounts"].get("instagram") == "@cafeneauaboabelente" for s in with_accounts)
    listed = {s["sale_id"]: s for s in client.get("/api/sales").json()}
    done = [i for s in with_accounts for i in listed[s["sale_id"]]["clearance"]["items"] if i["status"] == "done"]
    assert len(done) == 1 and done[0]["platform"] == "instagram"
