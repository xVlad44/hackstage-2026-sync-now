"""Artist controls (docs/artist-controls-api.md): modes per song and industry, brands, the decision order, the
approval queue. Runs against a temporary data directory."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FORBIDDEN = ["licență validă", "licenta valida"]

# The real catalogue's shape since 12 Dec: approval for betting, tobacco, alcohol; refused for politics.
LISTS = {"approval_categories": ["betting", "tobacco", "alcohol"], "refused_categories": ["politics"]}
CATALOGUE = {"songs": [
    {"song_id": "t-hit", "rights": "clear", "tier": "hit", "rules": {**LISTS, "artist_share": 0.2}},
    {"song_id": "t-new", "rights": "clear", "tier": "new_release", "rules": {**LISTS, "artist_share": 0.25}},
    {"song_id": "t-cat", "rights": "to_check", "tier": "catalogue", "rules": {**LISTS, "artist_share": 0.2}},
    # betting in both lists: refused wins
    {"song_id": "t-cat-clear", "rights": "clear", "tier": "catalogue",
     "rules": {"approval_categories": ["betting", "alcohol"], "refused_categories": ["betting", "politics"],
               "artist_share": 0.15}},
    # no lists at all: everything auto
    {"song_id": "t-out", "rights": "excluded", "tier": "hit", "rules": {"artist_share": 0.2}},
]}
ARTISTS = {"t-hit": "Șerban Probă", "t-new": "Ton de probă"}
# Demo accounts for this test (data/accounts.json in the temporary folder): the brand list applies to them only.
ACCOUNTS = [("brand_respins", "Brand Respins"), ("brand_validat", "Brand Validat"),
            ("cafeneaua_taraneasca", "Cafeneaua Țărănească"), ("crama_validata", "Crama Validată"),
            ("crama_tarii", "Crama Țării"), ("banca_rea", "Banca Rea"), ("banca_test", "Banca Test"),
            ("crama_test", "Crama Test")]
ACC = {name: aid for aid, name in ACCOUNTS}


def _app() -> TestClient:
    from api.routes_commerce import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, base_url="http://192.168.43.10:8000")


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path))
    monkeypatch.delenv("SYNC_NOW_PUBLIC_BASE", raising=False)
    (tmp_path / "catalogue.json").write_text(json.dumps(CATALOGUE), encoding="utf-8")
    (tmp_path / "accounts.json").write_text(json.dumps({"accounts": [
        {"account_id": aid, "name": name, "customer_kind": "festival_sponsor"} for aid, name in ACCOUNTS]}),
        encoding="utf-8")
    for i, song in enumerate(CATALOGUE["songs"]):
        d = tmp_path / "songs" / song["song_id"]
        d.mkdir(parents=True)
        (d / "analysis.json").write_text(json.dumps({
            "song_id": song["song_id"], "title": f"Piesa de test {i}",
            "artist": ARTISTS.get(song["song_id"], "Ton de probă"), "tempo_bpm": 100.0 + i, "duration": 90.0,
            "features": {"energy": 0.5, "moods": ["warm"]},
        }), encoding="utf-8")
    return tmp_path


@pytest.fixture()
def client(data):
    return _app()


def sale(client, name="Cafeneaua de Test", category="coffee", song="t-new", kind="festival_sponsor", account=None,
         use=None):
    """A request typed by hand, or with `account` (an account id) a request from that demo account."""
    body = {"customer_kind": kind, "customer_name": name, "category": category, "song_id": song, "use": use or {}}
    if account:
        body["account_id"] = account
    r = client.post("/api/sales", json=body)
    assert r.status_code == 200, r.text
    s = r.json()
    assert "pending_reason" in s and "decision" in s
    return s


def decide(client, sale_id, decision="approve", remember=False, status=200, by=None):
    body = {"decision": decision, "remember_brand": remember}
    if by:
        body["by"] = by
    r = client.post(f"/api/sales/{sale_id}/decision", json=body)
    assert r.status_code == status, r.text
    return r.json()


def brand(client, account, artist, status, code=200, by_who=None):
    """PUT /api/brands for (account id, artist)."""
    body = {"account_id": account, "artist": artist, "status": status}
    if by_who:
        body["by"] = by_who
    r = client.put("/api/brands", json=body)
    assert r.status_code == code, r.text
    return r.json()


HIT_ARTIST, NEW_ARTIST = "Șerban Probă", "Ton de probă"  # t-hit; every other test song


def songs_by_id(client):
    return {s["song_id"]: s for s in client.get("/api/rules").json()["songs"]}


# ---------- starting modes and GET /api/rules ----------

def test_starting_modes_from_catalogue(client):
    body = client.get("/api/rules").json()
    assert body["example"] is True
    assert body["modes"] == [{"id": "auto", "label": "Automat"}, {"id": "approval", "label": "Doar cu acord"},
                             {"id": "refused", "label": "Niciodată"}]
    cats = {c["id"]: c["label"] for c in body["categories"]}
    assert cats["alcohol"] == "Alcool" and cats["coffee"] == "Cafea" and len(cats) == 34
    assert cats["soft_drinks"] == "Băuturi răcoritoare" and cats["other"] == "Altele"
    assert body["brands"] == []
    songs = {s["song_id"]: s for s in body["songs"]}
    assert set(songs) == {s["song_id"] for s in CATALOGUE["songs"]}
    hit = songs["t-hit"]
    assert hit["title"] == "Piesa de test 0" and hit["artist"] == "Șerban Probă" and hit["rights"] == "clear"
    assert set(hit["categories"]) == set(cats)
    # the catalogue's lists, plus the categories added on 12 Dec that start otherwise (labels.DEFAULT_MODES)
    assert {c for c, m in hit["categories"].items() if m == "approval"} == {
        "betting", "tobacco", "alcohol", "religion", "social_causes", "crypto", "supplements", "weight_loss"}
    assert {c for c, m in hit["categories"].items() if m == "refused"} == {"politics", "adult", "weapons"}
    assert hit["categories"]["finance"] == "auto" and hit["categories"]["coffee"] == "auto"
    new = ("soft_drinks", "snacks", "retail", "home", "health", "events", "other")
    assert all(hit["categories"][c] == "auto" for c in new)  # added categories start automatic
    both = songs["t-cat-clear"]["categories"]
    assert both["betting"] == "refused" and both["alcohol"] == "approval" and both["tobacco"] == "auto"
    # no lists: every category automatic, except the ones added on 12 Dec that start otherwise (labels.DEFAULT_MODES)
    out_modes = songs["t-out"]["categories"]
    assert {c for c, m in out_modes.items() if m == "refused"} == {"adult", "weapons"}
    assert {c for c, m in out_modes.items() if m == "approval"} == {"religion", "social_causes", "crypto",
                                                                  "supplements", "weight_loss"}
    assert songs["t-cat"]["rights"] == "to_check"


def test_catalogue_carries_modes_and_derived_refusals(client):
    cat = {s["song_id"]: s for s in client.get("/api/catalogue").json()["songs"]}
    assert cat["t-hit"]["rules"]["refused_categories"] == ["politics", "adult", "weapons"]
    assert cat["t-hit"]["rules"]["approval_categories"] == ["supplements", "weight_loss", "alcohol", "tobacco",
                                                            "betting", "religion", "social_causes",
                                                            "crypto"]  # labels' order
    assert cat["t-hit"]["rules"]["categories"]["alcohol"] == "approval"
    assert cat["t-hit"]["price"] == {"base": 168, "currency": "EUR", "source": "grid"}
    client.put("/api/rules/t-hit", json={"categories": {"alcohol": "refused", "betting": "auto"}})
    rules = {s["song_id"]: s for s in client.get("/api/catalogue").json()["songs"]}["t-hit"]["rules"]
    assert rules["refused_categories"] == ["politics", "alcohol", "adult", "weapons"]
    assert rules["refused_labels"] == ["Politică", "Alcool", "Conținut pentru adulți", "Arme"]
    assert rules["approval_categories"] == ["supplements", "weight_loss", "tobacco", "religion", "social_causes",
                                            "crypto"]
    assert rules["categories"]["betting"] == "auto"


# ---------- PUT /api/rules ----------

def test_put_song_rules_changes_only_given_industries(client):
    before = songs_by_id(client)["t-new"]["categories"]
    r = client.put("/api/rules/t-new", json={"categories": {"alcohol": "auto", "coffee": "refused"}})
    assert r.status_code == 200, r.text
    entry = r.json()
    assert entry["song_id"] == "t-new" and entry["title"] == "Piesa de test 1" and entry["rights"] == "clear"
    assert entry["categories"]["alcohol"] == "auto" and entry["categories"]["coffee"] == "refused"
    assert {k: v for k, v in entry["categories"].items() if k not in ("alcohol", "coffee")} == \
        {k: v for k, v in before.items() if k not in ("alcohol", "coffee")}
    assert songs_by_id(client)["t-new"] == entry
    assert songs_by_id(client)["t-hit"]["categories"]["coffee"] == "auto"  # other songs untouched
    # the new modes decide requests
    assert sale(client, category="coffee")["status"] == "refused"
    assert sale(client, category="alcohol")["status"] == "draft_issued"


def test_put_rules_for_all_and_by_artist(client):
    r = client.put("/api/rules", json={"categories": {"tech": "approval"}})
    assert r.json() == {"changed": 5}
    assert all(s["categories"]["tech"] == "approval" for s in songs_by_id(client).values())
    # artist: a whole name in the credit, case and accents ignored; a part of a name changes nothing
    r = client.put("/api/rules", json={"categories": {"tech": "refused"}, "artist": "serban"})
    assert r.json() == {"changed": 0}
    r = client.put("/api/rules", json={"categories": {"tech": "refused", "kids": "refused"}, "artist": "SERBAN proba"})
    assert r.json() == {"changed": 1}
    songs = songs_by_id(client)
    assert songs["t-hit"]["categories"]["tech"] == "refused" and songs["t-hit"]["categories"]["kids"] == "refused"
    assert songs["t-new"]["categories"]["tech"] == "approval" and songs["t-new"]["categories"]["kids"] == "auto"
    assert client.put("/api/rules", json={"categories": {"tech": "auto"}, "artist": "Nimeni"}).json() == {"changed": 0}


def test_rules_validation(client):
    r = client.put("/api/rules/nope", json={"categories": {"coffee": "auto"}})
    assert r.status_code == 404
    r = client.put("/api/rules/t-new", json={"categories": {"fireworks": "auto"}})
    assert r.status_code == 422 and "Categorie necunoscută: fireworks" in r.json()["detail"]["message"]
    r = client.put("/api/rules/t-new", json={"categories": {"coffee": "maybe"}})
    assert r.status_code == 422 and "maybe" in r.json()["detail"]["message"]
    r = client.put("/api/rules", json={"categories": {"coffee": "auto", "alcohol": "sometimes"}})
    assert r.status_code == 422
    assert client.put("/api/rules/t-new", json={"categories": {}}).status_code == 422
    # nothing was written by the bad calls
    assert songs_by_id(client)["t-new"]["categories"]["coffee"] == "auto"
    assert songs_by_id(client)["t-new"]["categories"]["alcohol"] == "approval"


def test_overrides_survive_restart_and_catalogue_rewrite(data):
    import importlib

    c1 = _app()
    c1.put("/api/rules/t-new", json={"categories": {"alcohol": "auto", "fashion": "approval"}})
    c1.put("/api/rules/t-hit", json={"price_base": 300})
    brand(c1, ACC["Banca Test"], HIT_ARTIST, "approved")
    # the catalogue is rewritten (another seat) and the modules are loaded again (a restart)
    cat = json.loads(json.dumps(CATALOGUE))
    cat["songs"][1]["rules"]["refused_categories"] = ["politics", "food"]
    (data / "catalogue.json").write_text(json.dumps(cat), encoding="utf-8")
    from api.commerce import catalogue, controls, store
    for mod in (store, controls, catalogue):
        importlib.reload(mod)
    import api.routes_commerce
    importlib.reload(api.routes_commerce)
    c2 = _app()
    new = songs_by_id(c2)["t-new"]["categories"]
    assert new["alcohol"] == "auto" and new["fashion"] == "approval"   # overrides kept
    assert new["food"] == "refused"                                    # new starting value from the rewrite
    assert new["betting"] == "approval"
    assert songs_by_id(c2)["t-hit"]["price"] == {"base": 300, "currency": "EUR", "source": "artist"}
    assert [(b["brand"], b["artist"]) for b in c2.get("/api/rules").json()["brands"]] == [("Banca Test", HIT_ARTIST)]
    assert (data / "sales.db").exists()


# ---------- brands ----------

def test_brands_put_list_remove(client):
    out = brand(client, ACC["Brand Respins"], "  serban   PROBA ", "approved")
    [row] = out["brands"]
    assert {k: row[k] for k in ("brand", "account_id", "status", "artist", "by", "by_label", "from_sale_id",
                                "legacy")} == {
        "brand": "Brand Respins", "account_id": "brand_respins", "status": "approved", "artist": HIT_ARTIST,
        "by": "label", "by_label": "casa de discuri", "from_sale_id": None, "legacy": False}
    assert row["created_at"].endswith("Z") and row["updated_at"].endswith("Z")
    # one row per (account, artist): a write replaces it
    out = brand(client, ACC["Brand Respins"], HIT_ARTIST, "blocked", by_who="artist")
    assert [(b["status"], b["by"]) for b in out["brands"]] == [("blocked", "artist")]
    out = brand(client, ACC["Brand Respins"], NEW_ARTIST, "approved")
    assert {(b["artist"], b["status"]) for b in out["brands"]} == {(HIT_ARTIST, "blocked"), (NEW_ARTIST, "approved")}
    out = brand(client, ACC["Brand Respins"], HIT_ARTIST, "none")
    assert [(b["artist"], b["status"]) for b in out["brands"]] == [(NEW_ARTIST, "approved")]
    assert client.get("/api/rules").json()["brands"] == out["brands"]
    # GET /api/rules?artist= : that artist's songs and rows only
    only = client.get("/api/rules", params={"artist": "ton de proba"}).json()
    assert {s["song_id"] for s in only["songs"]} == {"t-new", "t-cat", "t-cat-clear", "t-out"}
    assert [b["artist"] for b in only["brands"]] == [NEW_ARTIST]
    assert client.get("/api/rules", params={"artist": "Serban Proba"}).json()["brands"] == []


def test_legacy_brand_rows_stay_untouched_and_have_no_effect(client, data):
    """Rows of the earlier model (a brand name with a song id or "all") are listed with legacy: true and their
    scope, decide nothing, and can still be removed with the old body."""
    with sqlite3.connect(data / "sales.db") as conn:
        from api.commerce import store
        conn.executescript(store.SCHEMA)
        conn.execute("INSERT INTO brands (brand_key, scope, brand, status, updated_at) VALUES (?, ?, ?, ?, ?)",
                     ("banca rea", "all", "Banca Rea", "blocked", "2026-12-12T10:00:00Z"))
    rows = client.get("/api/rules").json()["brands"]
    assert [(b["brand"], b["legacy"], b["scope"], b["artist"]) for b in rows] == [("Banca Rea", True, "all", None)]
    assert sale(client, account=ACC["Banca Rea"])["status"] == "draft_issued"  # no effect any more
    r = client.put("/api/brands", json={"brand": "Banca Rea", "status": "blocked", "scope": "all"})
    assert r.status_code == 422 and "account_id" in r.json()["detail"]["message"]
    r = client.put("/api/brands", json={"brand": "banca REA", "status": "none", "scope": "all"})
    assert r.status_code == 200 and r.json()["brands"] == []


def test_brand_validation(client):
    r = client.put("/api/brands", json={"account_id": "nimeni", "artist": HIT_ARTIST, "status": "approved"})
    assert r.status_code == 422 and "nimeni" in r.json()["detail"]["message"]
    r = client.put("/api/brands", json={"account_id": ACC["Brand Respins"], "artist": "Nimeni Probă",
                                        "status": "approved"})
    assert r.status_code == 422 and r.json()["detail"]["message"] == "Artistul „Nimeni Probă” nu este în catalog."
    r = client.put("/api/brands", json={"account_id": ACC["Brand Respins"], "artist": "Șerban",  # part of a name
                                        "status": "approved"})
    assert r.status_code == 422
    assert brand(client, ACC["Brand Respins"], HIT_ARTIST, "maybe", code=422)["detail"]["message"].startswith(
        "Stare necunoscută")
    assert brand(client, ACC["Brand Respins"], HIT_ARTIST, "approved", by_who="cineva", code=422)
    assert client.put("/api/brands", json={"status": "approved"}).status_code == 422
    assert client.get("/api/rules").json()["brands"] == []


def test_brand_list_applies_to_accounts_only(client):
    """A block or a validation is about an account, never about a typed name: typing the name of a blocked or
    validated account (any spelling) neither refuses nor passes a request."""
    brand(client, ACC["Cafeneaua Țărănească"], NEW_ARTIST, "blocked")
    s = sale(client, name="Cafeneaua Țărănească", account=ACC["Cafeneaua Țărănească"])
    assert s["status"] == "refused"
    assert s["refusal_reason"] == "Refuzat: brandul Cafeneaua Țărănească e blocat pentru piesele lui Ton de probă"
    assert s["identity"] == "account" and s["account_id"] == "cafeneaua_taraneasca"
    assert s["decision"]["customer_line"] == "Brandul Cafeneaua Țărănească e blocat pentru piesele lui Ton de probă"
    typed = sale(client, name="  cafeneaua   TARANEASCA ")
    assert typed["status"] == "draft_issued" and typed["identity"] == "typed" and typed["account_id"] is None
    assert typed["decision"]["customer_line"] is None
    brand(client, ACC["Crama Validată"], NEW_ARTIST, "approved")
    assert sale(client, name="  crama   VALIDATA ", category="alcohol")["status"] == "pending_approval"
    ok = sale(client, name="ignored", kind="agency", category="alcohol", account=ACC["Crama Validată"])
    assert ok["status"] == "draft_issued" and ok["customer_name"] == "Crama Validată"
    assert ok["customer_kind"] == "festival_sponsor"  # from the account, not from the request
    assert ok["decision"]["customer_line"] == "Emis pe loc: brandul Crama Validată e validat pentru piesele lui Ton de probă"


# ---------- the decision order ----------

def test_auto_issues_at_once(client):
    s = sale(client, category="coffee")
    assert s["status"] == "draft_issued" and s["licence_id"].endswith("-0001")
    assert s["pending_reason"] is None and s["refusal_reason"] is None
    assert s["decision"]["by"] == "rules" and s["decision"]["rule"] == "auto" and s["decision"]["at"].endswith("Z")


def test_blocked_brand_beats_auto(client):
    respins = ACC["Brand Respins"]
    brand(client, respins, NEW_ARTIST, "blocked")
    s = sale(client, name="Brand Respins", category="coffee", account=respins)
    assert s["status"] == "refused" and s["licence_id"] is None
    assert s["refusal_reason"] == "Refuzat: brandul Brand Respins e blocat pentru piesele lui Ton de probă"
    assert "oricărui client" not in json.dumps(s, ensure_ascii=False)
    assert s["decision"] == {"by": "rules", "by_label": "regulile artistului", "rule": "brand_blocked",
                             "at": s["created_at"],
                             "customer_line": "Brandul Brand Respins e blocat pentru piesele lui Ton de probă"}
    assert s["events"][1]["detail"]["text"] == \
        "Casa de discuri a blocat brandul Brand Respins pentru piesele lui Ton de probă."
    # blocked in every category, on every song of that artist
    assert sale(client, category="alcohol", song="t-cat-clear", account=respins)["status"] == "refused"
    # another artist's song still goes through
    assert sale(client, song="t-hit", account=respins)["status"] == "draft_issued"
    # a block wins over a validation by another credited artist; blocked by the artist names the artist
    brand(client, respins, HIT_ARTIST, "blocked", by_who="artist")
    b = sale(client, song="t-hit", account=respins)
    assert b["status"] == "refused" and b["events"][1]["detail"]["text"] == \
        "Șerban Probă a blocat brandul Brand Respins pentru toate piesele sale."


def test_refused_industry_beats_approved_brand(client):
    brand(client, ACC["Brand Validat"], NEW_ARTIST, "approved")
    s = sale(client, name="Brand Validat", category="politics", account=ACC["Brand Validat"])
    assert s["status"] == "refused" and s["refusal_reason"] == "Refuzat: artistul nu acceptă mesaje politice"
    assert s["decision"]["rule"] == "refused"
    # a validation never passes the hand-off either
    lead = sale(client, category="alcohol", account=ACC["Brand Validat"], use={"territory": "worldwide"})
    assert lead["status"] == "lead"


def test_approval_industry_waits(client):
    s = sale(client, name="Crama Test", category="alcohol")
    assert s["status"] == "pending_approval" and s["licence_id"] is None and s["refusal_reason"] is None
    assert s["pending_reason"] == "Așteaptă acordul artistului pentru categoria alcool"
    assert s["decision"]["rule"] == "approval" and s["decision"]["by"] == "rules"
    assert s["status_label"] == "Așteaptă acordul"
    b = sale(client, category="betting")
    assert b["pending_reason"] == "Așteaptă acordul artistului pentru categoria pariuri și jocuri de noroc"
    assert sale(client, category="finance")["status"] == "draft_issued"


def test_approved_brand_skips_approval(client):
    validata = ACC["Crama Validată"]
    brand(client, validata, NEW_ARTIST, "approved")
    s = sale(client, category="alcohol", account=validata)
    assert s["status"] == "draft_issued" and s["licence_id"] and s["decision"]["rule"] == "brand_approved"
    html = client.get(f"/licence/{s['licence_id']}").text
    assert ("Cum a fost emis: pe loc, pentru că brandul Crama Validată e validat pentru piesele lui Ton de probă; "
            "categoria alcool cere altfel acordul artistului.") in html
    assert "Reguli exemplu pentru demo" not in html
    assert s["events"][2]["detail"]["text"] == \
        "Casa de discuri a validat brandul Crama Validată pentru piesele lui Ton de probă."
    # validated for Ton de probă only: on Șerban Probă's song it waits
    assert sale(client, category="alcohol", song="t-hit", account=validata)["status"] == "pending_approval"
    # validated by the artist: the texts say so
    brand(client, validata, HIT_ARTIST, "approved", by_who="artist")
    a = sale(client, category="alcohol", song="t-hit", account=validata)
    assert a["decision"]["customer_line"] == "Emis pe loc: Șerban Probă a validat brandul Crama Validată"
    assert a["events"][2]["detail"]["text"] == "Șerban Probă a validat brandul Crama Validată pentru toate piesele sale."
    # a validation passes only "Doar cu acord": an automatic category is issued as before, rule auto
    assert sale(client, category="coffee", song="t-hit", account=validata)["decision"]["rule"] == "auto"


def test_rights_to_check_still_waits(client):
    brand(client, ACC["Brand Validat"], NEW_ARTIST, "approved")
    s = sale(client, song="t-cat", category="coffee", account=ACC["Brand Validat"])
    assert s["status"] == "pending_approval" and s["decision"]["rule"] == "rights"
    assert "drepturilor" in s["pending_reason"]
    a = sale(client, song="t-cat", category="alcohol", account=ACC["Brand Validat"])
    assert a["status"] == "pending_approval" and a["decision"]["rule"] == "rights"  # the brand covers the agreement
    out = sale(client, song="t-out")
    assert out["status"] == "refused" and out["decision"]["rule"] == "rights"
    # a refused industry on a to_check song is refused at once, not queued
    assert sale(client, song="t-cat", category="politics")["status"] == "refused"


# ---------- decisions ----------

def test_approve_issues_next_licence_id(client):
    a = sale(client, category="coffee")
    p = sale(client, name="Crama Test", category="alcohol")
    b = sale(client, category="fashion")
    assert (a["licence_id"], p["licence_id"], b["licence_id"]) == ("SN-2026-0001", None, "SN-2026-0002")
    out = decide(client, p["sale_id"], "approve")
    assert out["status"] == "draft_issued" and out["licence_id"] == "SN-2026-0003"
    assert out["licence_url"] == "/licence/SN-2026-0003"
    assert out["pending_reason"] is None and out["refusal_reason"] is None
    assert out["decision"]["by"] == "label" and out["decision"]["rule"] == "approval"
    assert out["decision"]["by_label"] == "casa de discuri"
    assert out["status_label"] == "Draft emis"
    assert client.get(f"/api/sales/{p['sale_id']}").json() == out
    assert client.get("/api/rules").json()["brands"] == []  # no remember_brand
    html = client.get("/licence/SN-2026-0003").text
    assert "după acordul dat de casa de discuri în numele artistului" in html
    assert "după acordul artistului" not in html and "Reguli exemplu pentru demo" not in html
    assert ("Doar cu acordul artistului: suplimente alimentare, slăbit și diete, alcool, tutun și vape, pariuri și "
            "jocuri de noroc, religie, cauze sociale și ONG-uri, criptomonede și investiții.") in html
    for word in FORBIDDEN:
        assert word not in html.lower()
    c = sale(client, category="tech")
    assert c["licence_id"] == "SN-2026-0004"


def test_approve_with_remember_brand(client):
    tarii = ACC["Crama Țării"]
    p = sale(client, category="alcohol", account=tarii)
    out = decide(client, p["sale_id"], "approve", remember=True, by="artist")
    assert out["brand_remembered"] is True and out["brand_note"] is None
    [row] = client.get("/api/rules").json()["brands"]
    assert {k: row[k] for k in ("brand", "account_id", "status", "artist", "by", "from_sale_id", "legacy")} == {
        "brand": "Crama Țării", "account_id": tarii, "status": "approved", "artist": NEW_ARTIST, "by": "artist",
        "from_sale_id": p["sale_id"], "legacy": False}
    assert row["created_at"].endswith("Z") and row["by_label"] == "artistul"
    assert out["events"][4]["detail"]["text"] == "Ton de probă a validat brandul Crama Țării pentru toate piesele sale."
    nxt = sale(client, category="alcohol", song="t-cat-clear", account=tarii)  # another song of the same artist
    assert nxt["status"] == "draft_issued" and nxt["decision"]["rule"] == "brand_approved"
    assert sale(client, category="alcohol", song="t-hit", account=tarii)["status"] == "pending_approval"
    # a typed name is never passed by the row
    assert sale(client, name="Crama Țării", category="alcohol")["status"] == "pending_approval"


def test_refuse_without_and_with_remember_brand(client):
    p = sale(client, category="tobacco", account=ACC["Banca Test"])
    out = decide(client, p["sale_id"], "refuse")
    assert out["status"] == "refused" and out["licence_id"] is None
    assert out["refusal_reason"] == "Refuzată de casa de discuri la acord"
    assert out["decision"]["by"] == "label" and out["pending_reason"] is None
    assert out["brand_remembered"] is False and out["brand_note"] is None
    assert client.get("/api/rules").json()["brands"] == []
    assert sale(client, category="coffee", account=ACC["Banca Test"])["status"] == "draft_issued"

    q = sale(client, category="tobacco", account=ACC["Banca Rea"])
    out = decide(client, q["sale_id"], "refuse", remember=True, by="artist")
    assert out["refusal_reason"] == "Refuzată de artist la acord" and out["decision"]["by"] == "artist"
    b = client.get("/api/rules").json()["brands"]
    assert [(x["brand"], x["status"], x["artist"], x["by"]) for x in b] == [
        ("Banca Rea", "blocked", NEW_ARTIST, "artist")]
    again = sale(client, category="coffee", account=ACC["Banca Rea"])
    assert again["status"] == "refused" and again["decision"]["rule"] == "brand_blocked"
    assert sale(client, category="coffee", song="t-hit", account=ACC["Banca Rea"])["status"] == "draft_issued"
    assert sale(client, name="Banca Rea", category="coffee")["status"] == "draft_issued"  # typed: not blocked


def test_refuse_rights_wait(client):
    p = sale(client, song="t-cat")
    out = decide(client, p["sale_id"], "refuse")
    assert out["status"] == "refused" and out["decision"]["rule"] == "rights"
    assert out["refusal_reason"].startswith("Refuzat")


def test_decision_errors(client):
    assert client.get("/api/sales/s_999").status_code == 404
    decide(client, "s_999", status=404)
    done = sale(client)
    r = decide(client, done["sale_id"], status=409)
    assert r["detail"]["error"] == "not_waiting"
    p = sale(client, category="alcohol")
    r = client.post(f"/api/sales/{p['sale_id']}/decision", json={"decision": "maybe"})
    assert r.status_code == 422 and "maybe" in r.json()["detail"]["message"]
    decide(client, p["sale_id"], "refuse")
    decide(client, p["sale_id"], "approve", status=409)  # already decided
    assert client.get(f"/api/sales/{p['sale_id']}").json()["status"] == "refused"


# ---------- console reads ----------

def test_summary_pending_and_status_filter(client):
    sale(client, category="coffee")
    p1 = sale(client, category="alcohol")
    p2 = sale(client, song="t-cat")
    sale(client, category="politics")
    s = client.get("/api/summary").json()
    assert s["pending"] == 2 and s["counts"]["pending_approval"] == 2
    waiting = client.get("/api/sales", params={"status": "pending_approval"}).json()
    assert [x["sale_id"] for x in waiting] == [p2["sale_id"], p1["sale_id"]]
    assert [x["status"] for x in client.get("/api/sales", params={"status": "refused"}).json()] == ["refused"]
    assert len(client.get("/api/sales").json()) == 4
    assert client.get("/api/sales", params={"status": "nope"}).status_code == 422
    decide(client, p1["sale_id"], "approve")
    assert client.get("/api/summary").json()["pending"] == 1
    assert len(client.get("/api/sales", params={"status": "pending_approval"}).json()) == 1


def test_old_rows_without_decision_fields(client, data):
    s = sale(client)
    old = {k: v for k, v in s.items() if k not in ("pending_reason", "decision")}
    with sqlite3.connect(data / "sales.db") as conn:
        conn.execute("UPDATE sales SET data = ? WHERE sale_id = ?", (json.dumps(old), s["sale_id"]))
    got = client.get(f"/api/sales/{s['sale_id']}").json()
    assert got["pending_reason"] is None and got["decision"] is None
    html = client.get(f"/licence/{s['licence_id']}").text
    assert "Cum a fost emis: automat" in html


def test_seed_has_queue_and_validated_brand(client):
    from api.commerce import seed
    made = seed.seed()
    by_name = {m["customer_name"]: m for m in made}
    validated = by_name[seed.VALIDATED_BRAND]
    assert validated["status"] == "draft_issued" and validated["decision"]["rule"] == "brand_approved"
    assert validated["category"] == "alcohol" and validated["customer_kind"] == "festival_sponsor"
    assert validated["identity"] == "account" and validated["account_id"] == seed.VALIDATED_ACCOUNT_ID
    waiting = [m for m in made if m["status"] == "pending_approval" and m["decision"]["rule"] == "approval"]
    assert len(waiting) == 1 and waiting[0]["category"] == "betting"
    assert waiting[0]["pending_reason"] == "Așteaptă acordul artistului pentru categoria pariuri și jocuri de noroc"
    refused = [m for m in made if m["status"] == "refused"]
    assert [m["category"] for m in refused] == ["politics"]
    assert {(b["brand"], b["status"], b["artist"], b["account_id"])
            for b in client.get("/api/rules").json()["brands"]} == \
        {(seed.VALIDATED_BRAND, "approved", HIT_ARTIST, seed.VALIDATED_ACCOUNT_ID)}  # never the betting account
    assert client.get("/api/summary").json()["pending"] >= 1
    seed.main(["--reset-rules"])
    assert client.get("/api/rules").json()["brands"] == []


# ---------- the artist's price and the local brand ----------

BASE_USE = {"platforms": ["tiktok"], "paid": False, "territory": "RO", "videos": 1, "months": 3}


def quote(client, kind="local_brand", song="t-hit", **use):
    r = client.post("/api/quote", json={"customer_kind": kind, "song_id": song, "use": {**BASE_USE, **use}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["example"] is True and body["price"]["example"] is True
    return body


def test_grid_price_per_song(client):
    songs = songs_by_id(client)
    assert songs["t-hit"]["price"] == {"base": 168, "currency": "EUR", "source": "grid"}  # 120 x 1,4
    assert songs["t-new"]["price"]["base"] == 120 and songs["t-cat"]["price"]["base"] == 96
    q = quote(client)
    assert q["price_source"] == "grid" and q["amount"] == 170  # 168 rounded to 5
    assert [s["key"] for s in q["breakdown"]][:2] == ["base", "tier"]


def test_local_brand_kind(client):
    o = client.get("/api/options").json()
    assert o["customer_kinds"][0] == {"id": "local_brand", "label": "Brand local",
                                      "hint": "O afacere locală care postează pentru propriul brand"}
    assert quote(client)["amount"] < quote(client, kind="creator_brand_deal")["amount"]
    sale(client, kind="local_brand")
    kinds = {k["customer_kind"]: k for k in client.get("/api/summary").json()["by_customer_kind"]}
    assert len(kinds) == 4 and kinds["local_brand"]["count"] == 1 and kinds["local_brand"]["label"] == "Brand local"


def test_quote_with_artist_price(client):
    r = client.put("/api/rules/t-hit", json={"price_base": 300})
    assert r.status_code == 200, r.text
    entry = r.json()
    assert entry["price"] == {"base": 300, "currency": "EUR", "source": "artist"}
    assert entry["categories"]["alcohol"] == "approval"  # modes untouched
    cat = {s["song_id"]: s for s in client.get("/api/catalogue").json()["songs"]}
    assert cat["t-hit"]["price"] == entry["price"] and cat["t-new"]["price"]["source"] == "grid"

    q = quote(client)
    assert q["price_source"] == "artist" and q["amount"] == 300
    first = q["breakdown"][0]
    assert first["key"] == "artist_price" and first["label"] == "Preț stabilit de artist" and first["amount"] == 300
    assert "tier" not in [s["key"] for s in q["breakdown"]]
    assert quote(client, kind="agency")["amount"] == 650            # 300 x 260 / 120
    assert quote(client, kind="agency")["breakdown"][0]["amount"] == 650
    assert quote(client, paid=True)["amount"] == 450                # other factors still apply
    assert quote(client, months=12)["amount"] == 480
    assert quote(client, song="t-new")["price_source"] == "grid"

    s = client.post("/api/sales", json={"customer_kind": "agency", "customer_name": "Agenția Test",
                                        "category": "coffee", "song_id": "t-hit", "use": BASE_USE}).json()
    assert s["price"] == {"amount": 650, "currency": "EUR", "example": True}
    html = client.get(f"/licence/{s['licence_id']}").text
    assert "Preț de pornire stabilit de artist: 300 EUR pentru un brand local." in html and "exemplu" not in html.lower()
    for word in FORBIDDEN:
        assert word not in html.lower()

    # together with categories, then back to the grid
    r = client.put("/api/rules/t-hit", json={"categories": {"coffee": "approval"}, "price_base": 500})
    assert r.json()["price"]["base"] == 500 and r.json()["categories"]["coffee"] == "approval"
    r = client.put("/api/rules/t-hit", json={"price_base": None})
    assert r.json()["price"] == {"base": 168, "currency": "EUR", "source": "grid"}
    assert r.json()["categories"]["coffee"] == "approval"
    assert quote(client)["price_source"] == "grid"


def test_artist_price_validation(client):
    for bad in [19, 20001, 300.5, "300", True, -5]:
        r = client.put("/api/rules/t-hit", json={"price_base": bad})
        assert r.status_code == 422, bad
        assert "număr întreg de euro" in r.json()["detail"]["message"]
    # a bad price with good categories writes nothing
    r = client.put("/api/rules/t-hit", json={"categories": {"coffee": "refused"}, "price_base": 5})
    assert r.status_code == 422
    entry = songs_by_id(client)["t-hit"]
    assert entry["categories"]["coffee"] == "auto" and entry["price"]["source"] == "grid"
    assert client.put("/api/rules/nope", json={"price_base": 300}).status_code == 404
    assert client.put("/api/rules/t-hit", json={}).status_code == 422
    assert client.put("/api/rules/t-hit", json={"price_base": 20}).json()["price"]["base"] == 20
    assert client.put("/api/rules/t-hit", json={"price_base": 20000}).json()["price"]["base"] == 20000
