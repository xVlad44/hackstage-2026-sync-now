"""The judges' findings on the commerce engine (12 Dec): who decided, the QR base, rule_now, today's figures, whole
artist names, the hand-off policy and the quote's outcome preview, account identity, the licence counter and the
demo reset tool. Runs against a temporary data directory; never the live data/."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

LISTS = {"approval_categories": ["betting", "tobacco", "alcohol"], "refused_categories": ["politics"]}
CATALOGUE = {"songs": [
    {"song_id": "t-ana", "rights": "clear", "tier": "hit", "rules": {**LISTS, "artist_share": 0.2}},
    {"song_id": "t-diana", "rights": "clear", "tier": "new_release", "rules": {**LISTS, "artist_share": 0.2}},
    {"song_id": "t-duo", "rights": "clear", "tier": "catalogue", "rules": {**LISTS, "artist_share": 0.2}},
    {"song_id": "t-check", "rights": "to_check", "tier": "catalogue", "rules": {**LISTS, "artist_share": 0.2}},
]}
ARTISTS = {"t-ana": "Ana Probă", "t-diana": "Diana Probă", "t-duo": "Ion Probă x Ana Probă",
           "t-check": "Anastasia Probă"}


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path))
    monkeypatch.delenv("SYNC_NOW_PUBLIC_BASE", raising=False)
    (tmp_path / "catalogue.json").write_text(json.dumps(CATALOGUE), encoding="utf-8")
    for song in CATALOGUE["songs"]:
        d = tmp_path / "songs" / song["song_id"]
        d.mkdir(parents=True)
        (d / "analysis.json").write_text(json.dumps({"song_id": song["song_id"], "title": f"Titlu {song['song_id']}",
                                                     "artist": ARTISTS[song["song_id"]]}), encoding="utf-8")
    return tmp_path


def _client(base="http://192.168.43.10:8000") -> TestClient:
    from api.routes_commerce import router as commerce
    from api.routes_insights import router as insights
    app = FastAPI()
    app.include_router(commerce)
    app.include_router(insights)
    return TestClient(app, base_url=base)


@pytest.fixture()
def client(data):
    return _client()


def sale(client, category="coffee", song="t-ana", code=200, **extra):
    body = {"customer_kind": "local_brand", "customer_name": "Brand Tastat Exemplu", "category": category,
            "song_id": song, "use": extra.pop("use", {}), **extra}
    r = client.post("/api/sales", json=body)
    assert r.status_code == code, r.text
    return r.json()


def decide(client, sale_id, decision="approve", code=200, **extra):
    r = client.post(f"/api/sales/{sale_id}/decision", json={"decision": decision, **extra})
    assert r.status_code == code, r.text
    return r.json()


# ---------- item 1, 6, 15: who decided, rights waits ----------

def test_decision_by_artist_and_by_label(client):
    a = sale(client, category="alcohol")
    out = decide(client, a["sale_id"], by="artist")
    assert out["decision"]["by"] == "artist" and out["decision"]["by_label"] == "artistul"
    assert out["events"][3]["by"] == "artist" and out["events"][3]["detail"]["text"] == "Aprobată de artist."
    html = client.get(f"/licence/{out['licence_id']}").text
    assert "Cum a fost emis: după acordul artistului, pentru categoria alcool." in html
    b = decide(client, sale(client, category="alcohol")["sale_id"], "refuse")
    assert b["refusal_reason"] == "Refuzată de casa de discuri la acord"
    assert b["events"][-1]["detail"]["text"] == "Refuzată de casa de discuri, în numele artistului."
    c = decide(client, sale(client, category="alcohol")["sale_id"], "refuse", by="artist")
    assert c["refusal_reason"] == "Refuzată de artist la acord" and c["decision"]["by"] == "artist"
    r = decide(client, sale(client, category="alcohol")["sale_id"], code=422, by="cineva")
    assert r["detail"]["error"] == "bad_request"
    assert sale(client)["decision"]["by_label"] == "regulile artistului"


def test_rights_wait_is_approved_for_this_request_only(client):
    p = sale(client, song="t-check", category="coffee")
    assert p["decision"]["rule"] == "rights"
    out = decide(client, p["sale_id"])
    assert out["events"][3]["detail"]["text"] == \
        "Aprobată de casa de discuri pentru această cerere; drepturile piesei rămân de verificat."
    html = client.get(f"/licence/{out['licence_id']}").text
    assert "pentru această cerere; drepturile piesei rămân de verificat." in html
    assert "după verificarea drepturilor" not in html


def test_rights_and_agreement_both_named(client):
    p = sale(client, song="t-check", category="betting")
    assert p["decision"]["rule"] == "rights_approval"
    assert p["pending_reason"] == "Drepturi de verificat și acordul artistului pentru categoria pariuri și jocuri de noroc"
    out = decide(client, p["sale_id"])
    text = out["events"][3]["detail"]["text"]
    assert "acordul dat de casa de discuri în numele artistului" in text and "rămân de verificat" in text
    html = client.get(f"/licence/{out['licence_id']}").text
    assert "după acordul dat de casa de discuri în numele artistului pentru categoria pariuri" in html
    assert "drepturile piesei rămân de verificat" in html


# ---------- item 2: the QR base ----------

def test_public_base_env_lan_and_fallback(data, monkeypatch):
    from api.commerce import public_base
    s = sale(_client())
    lid = s["licence_id"]
    monkeypatch.setattr(public_base, "lan_address", lambda: "192.168.1.50")
    local = _client("http://localhost:8000")
    assert local.get("/api/public-base").json() == {"base": "http://192.168.1.50:8000"}
    assert f"http://192.168.1.50:8000/licence/{lid}" in local.get(f"/api/licences/{lid}/qr.svg").text
    assert f"http://192.168.1.50:8000/licence/{lid}" in local.get(f"/licence/{lid}").text
    assert _client("http://127.0.0.1:8000").get("/api/public-base").json()["base"] == "http://192.168.1.50:8000"
    # a request already on the LAN keeps its own base
    assert _client("http://10.0.0.7:8000").get("/api/public-base").json()["base"] == "http://10.0.0.7:8000"
    monkeypatch.setattr(public_base, "lan_address", lambda: None)
    assert local.get("/api/public-base").json()["base"] == "http://localhost:8000"
    monkeypatch.setenv("SYNC_NOW_PUBLIC_BASE", "http://demo.local:9000/")
    assert local.get("/api/public-base").json()["base"] == "http://demo.local:9000"
    assert f"http://demo.local:9000/licence/{lid}" in local.get(f"/api/licences/{lid}/qr.svg").text


def test_lan_address_sends_nothing_and_reads_its_own_name(monkeypatch):
    from api.commerce import public_base
    calls = []

    class FakeSocket:
        def __init__(self, *a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def connect(self, addr):
            calls.append(("connect", addr))

        def getsockname(self):
            return ("192.168.7.7", 50000)

        def send(self, *a):  # pragma: no cover - must never be called
            raise AssertionError("no packet may be sent")

    monkeypatch.setattr(public_base.socket, "socket", FakeSocket)
    assert public_base.lan_address() == "192.168.7.7"
    assert calls and calls[0][0] == "connect"


# ---------- item 7: rule_now ----------

def test_rule_now_and_approval_after_a_rule_change(client):
    p = sale(client, category="betting")
    assert p["rule_now"] == "approval"
    assert [x["rule_now"] for x in client.get("/api/sales").json()] == ["approval"]
    assert sale(client)["rule_now"] is None  # not waiting
    client.put("/api/rules/t-ana", json={"categories": {"betting": "refused"}})
    assert client.get(f"/api/sales/{p['sale_id']}").json()["rule_now"] == "refused"
    r = decide(client, p["sale_id"], code=409)
    assert r["detail"]["error"] == "rule_now_refused" and "„Niciodată”" in r["detail"]["message"]
    assert client.get(f"/api/sales/{p['sale_id']}").json()["status"] == "pending_approval"
    client.put("/api/rules/t-ana", json={"categories": {"betting": "auto"}})
    assert decide(client, p["sale_id"])["status"] == "draft_issued"  # "auto" now: approved as before


# ---------- items 13, 14: the price shown, a brand blocked at decision time ----------

def test_quoted_total_must_match(client):
    q = client.post("/api/quote", json={"customer_kind": "local_brand", "song_id": "t-ana", "use": {}}).json()
    assert sale(client, quoted_total=q["amount"])["status"] == "draft_issued"
    client.put("/api/rules/t-ana", json={"price_base": 500})
    before = len(client.get("/api/sales").json())
    r = client.post("/api/sales", json={"customer_kind": "local_brand", "customer_name": "X", "category": "coffee",
                                        "song_id": "t-ana", "use": {}, "quoted_total": q["amount"]})
    assert r.status_code == 409
    body = r.json()["detail"]
    assert body["error"] == "price_changed" and "exemplu" not in body["message"] and body["quote"]["amount"] != q["amount"]
    assert f"Prețul nou este {body['quote']['label']}. Verifică-l" in body["message"]
    assert len(client.get("/api/sales").json()) == before  # nothing created
    assert sale(client, quoted_total="mult", code=422)["detail"]["error"] == "bad_request"


def test_approval_refused_when_the_account_is_blocked_now(client):
    p = sale(client, category="betting", account_id="pariuri_exemplu")
    client.put("/api/brands", json={"account_id": "pariuri_exemplu", "artist": "Ana Probă", "status": "blocked"})
    r = decide(client, p["sale_id"], code=409)
    assert r["detail"]["error"] == "brand_blocked" and "Ana Probă" in r["detail"]["message"]
    assert client.get(f"/api/sales/{p['sale_id']}").json()["licence_id"] is None


# ---------- items 23, 24: identity and per-artist rows ----------

def test_identity_from_the_account(client):
    q = client.post("/api/quote", json={"customer_kind": "agency", "song_id": "t-ana", "account_id": "bauturi_exemplu",
                                        "use": {}}).json()
    assert q["customer_kind"] == "local_brand" and q["account_id"] == "bauturi_exemplu"
    s = sale(client, account_id="festival_exemplu", customer_name="Altcineva", customer_kind="agency")
    assert (s["customer_name"], s["customer_kind"], s["identity"]) == ("Festival Exemplu", "festival_sponsor",
                                                                      "account")
    assert sale(client)["identity"] == "typed"
    r = sale(client, account_id="cote_exemplu", code=422)
    assert r["detail"]["error"] == "unknown_account" and "cote_exemplu" in r["detail"]["message"]


def test_remember_needs_an_account_and_a_credited_artist(client):
    typed = sale(client, song="t-duo", category="alcohol")
    out = decide(client, typed["sale_id"], remember_brand=True)
    assert out["brand_remembered"] is False
    assert out["brand_note"] == "Brandul nu vine dintr-un cont, deci nu a fost ținut minte"
    assert client.get("/api/rules").json()["brands"] == []
    p = sale(client, song="t-duo", category="alcohol", account_id="pariuri_exemplu")
    assert decide(client, p["sale_id"], code=422, artist="Ana")["detail"]["error"] == "bad_request"
    out = decide(client, p["sale_id"], remember_brand=True, artist="ana proba", by="artist")
    assert out["brand_remembered"] is True
    [row] = client.get("/api/rules").json()["brands"]
    assert (row["account_id"], row["artist"], row["status"], row["by"], row["from_sale_id"]) == (
        "pariuri_exemplu", "Ana Probă", "approved", "artist", p["sale_id"])
    # the row counts on every song credited to Ana Probă, not Diana's
    assert sale(client, song="t-ana", category="alcohol", account_id="pariuri_exemplu")["status"] == "draft_issued"
    assert sale(client, song="t-diana", category="alcohol",
                account_id="pariuri_exemplu")["status"] == "pending_approval"


# ---------- item 5: whole names ----------

def test_whole_artist_names_everywhere(client):
    from api.commerce import credits
    assert credits.credit_matches("Ana Probă", "Ion Probă x Ana Probă")
    assert credits.credit_matches("ana proba", "Ana Probă feat. Ion Probă")
    assert credits.credit_matches("Ana Probă", "Ion Probă & Ana Probă, Alt Probă")
    assert not credits.credit_matches("Ana", "Ana Probă")
    assert not credits.credit_matches("Ana Probă", "Diana Probă")
    assert not credits.credit_matches("Ana Probă", "Anastasia Probă")
    assert not credits.credit_matches("", "Ana Probă")
    r = client.put("/api/rules", json={"categories": {"tech": "refused"}, "artist": "Ana Probă"})
    assert r.json() == {"changed": 2}  # t-ana and the duo, never Diana or Anastasia
    modes = {s["song_id"]: s["categories"]["tech"] for s in client.get("/api/rules").json()["songs"]}
    assert modes == {"t-ana": "refused", "t-duo": "refused", "t-diana": "auto", "t-check": "auto"}
    assert {s["song_id"] for s in client.get("/api/rules", params={"artist": "Ana Probă"}).json()["songs"]} == \
        {"t-ana", "t-duo"}
    sale(client, song="t-diana")
    sale(client, song="t-duo")
    assert [x["song_id"] for x in client.get("/api/sales", params={"artist": "Ana Probă"}).json()] == ["t-duo"]
    detail = client.get("/api/insights/artists/ANA PROBA").json()
    assert detail["artist"] == "Ana Probă" and {s["song_id"] for s in detail["songs"]} == {"t-ana", "t-duo"}
    assert client.get("/api/insights/artists/Ana").status_code == 404


# ---------- items 4, 22: today's figures ----------

def test_today_totals_refusals_artist_filter_and_buckets_add_up(client):
    issued = sale(client)
    sale(client, song="t-diana")
    sale(client, category="politics")                                     # refused by the rules
    decide(client, sale(client, category="alcohol")["sale_id"], "refuse")  # refused by a person
    sale(client, category="betting")                                      # waiting
    sale(client, use={"territory": "worldwide"})                          # a lead
    revoked = sale(client)
    client.post(f"/api/sales/{revoked['sale_id']}/revoke")
    from api.commerce import seed
    seed.seed(force=True)  # example rows: left out
    body = client.get("/api/insights/today").json()
    assert body["requests"] == 7
    assert body["refused_by_rules"] == 1 and body["refused_by_decision"] == 1
    assert sum(body[k] for k in ("issued", "waiting", "refused_by_rules", "refused_by_decision", "revoked",
                                 "leads")) == body["requests"]
    drafts = [s for s in client.get("/api/sales").json() if s["status"] == "draft_issued" and not s["seed"]]
    assert body["issued_total"] == {"amount": sum(s["price"]["amount"] for s in drafts), "currency": "EUR",
                                    "example": True}
    assert issued["price"]["amount"] > 0
    ana = client.get("/api/insights/today", params={"artist": "Ana Probă"}).json()
    assert ana["artist"] == "Ana Probă" and ana["requests"] == 6  # Diana's request is not Ana's
    seeded = client.get("/api/insights/today", params={"include_seed": 1}).json()
    assert sum(seeded[k] for k in ("issued", "waiting", "refused_by_rules", "refused_by_decision", "revoked",
                                   "leads")) == seeded["requests"]


# ---------- items 27, 27b, 28: the hand-off policy and the outcome preview ----------

def _quote(client, song="t-ana", kind="local_brand", **extra):
    r = client.post("/api/quote", json={"customer_kind": kind, "song_id": song, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def test_options_expose_the_policy(client):
    o = client.get("/api/options").json()
    assert o["paid_budgets"] == [{"id": "under_1000", "label": "Până la 1.000 EUR"},
                                 {"id": "1000_5000", "label": "1.000–5.000 EUR"},
                                 {"id": "over_5000", "label": "Peste 5.000 EUR"}]
    pol = o["handoff_policy"]
    assert pol["version"] and pol["note"] == "pragul unei cereri directe"
    assert pol["notes"].startswith("Ca la serviciile de licențiere existente,") and "exemplu" not in pol["notes"]
    ids = [t["id"] for t in pol["triggers"]]
    assert ids[-1] == "amount_ceiling" and set(ids) == {"territory_worldwide", "paid_budget_over_limit",
                                                       "videos_over_max", "artist_appears", "amount_ceiling"}
    limits = {t["id"]: t["limit"] for t in pol["triggers"]}
    assert limits["amount_ceiling"] == 2000 and limits["paid_budget_over_limit"] == 5000
    assert o["videos"] == [1, 2, 3, 4, 5] and o["months"] == [1, 3, 6, 12]


@pytest.mark.parametrize("artist_price, use, lead, ids", [
    # amount_ceiling: the standard price (artist price x festival 190/120 x ...) around 2.000 EUR
    (1260, {"months": 3, "platforms": ["tiktok"]}, False, []),                     # 1.995 EUR: under
    (1263, {"months": 3, "platforms": ["tiktok"]}, False, []),                     # 2.000 EUR: at the limit
    (1266, {"months": 3, "platforms": ["tiktok"]}, True, ["amount_ceiling"]),       # 2.005 EUR: over
    (None, {"territory": "worldwide"}, True, ["territory_worldwide"]),              # organic, worldwide
    (None, {"territory": "worldwide", "paid": True}, True, ["territory_worldwide"]),
    (None, {"paid": True, "paid_budget": "1000_5000"}, False, []),
    (None, {"paid": True, "paid_budget": "over_5000"}, True, ["paid_budget_over_limit"]),
    (None, {"paid": False, "paid_budget": "over_5000"}, False, []),                # read only when paid
    (None, {"videos": 5}, False, []),
    (None, {"videos": 6}, True, ["videos_over_max"]),
    (None, {"artist_appears": True}, True, ["artist_appears"]),
    (20000, {"months": 3, "platforms": ["tiktok"]}, True, ["amount_ceiling"]),      # never a 31.665 EUR draft
])
def test_handoff_policy_cases(client, artist_price, use, lead, ids):
    if artist_price is not None:
        client.put("/api/rules/t-ana", json={"price_base": artist_price})
    q = _quote(client, kind="festival_sponsor", use=use)
    assert q["handoff"]["required"] is lead and q["handoff"]["reason_ids"] == ids
    assert q["handoff"]["policy_version"] and q["priced"] is (not lead)
    s = sale(client, customer_kind="festival_sponsor", use=use)
    assert (s["status"] == "lead") is lead and s["lead_reasons"][:len(ids)] == q["handoff"]["reasons"]


def test_budget_does_not_change_the_price_and_shows_on_the_licence(client):
    a = _quote(client, use={"paid": True, "paid_budget": "under_1000"})
    b = _quote(client, use={"paid": True, "paid_budget": "1000_5000"})
    assert a["amount"] == b["amount"] and b["use"]["paid_budget"] == "1000_5000"
    assert _quote(client, use={"paid": True})["use"]["paid_budget"] == "under_1000"
    assert _quote(client, use={})["use"]["paid_budget"] is None
    r = client.post("/api/quote", json={"customer_kind": "local_brand", "song_id": "t-ana",
                                        "use": {"paid": True, "paid_budget": "mult"}})
    assert r.status_code == 422
    s = sale(client, use={"paid": True, "paid_budget": "1000_5000"})
    assert "Promovare plătită, buget 1.000–5.000 EUR" in client.get(f"/licence/{s['licence_id']}").text


def test_policy_file_overrides_limits_and_a_bad_file_falls_back(client, data):
    (data / "handoff_policy.json").write_text(json.dumps({"limits": {"amount_ceiling": 100,
                                                                     "paid_budget_over_limit": 1000}}))
    pol = client.get("/api/options").json()["handoff_policy"]
    assert pol["source"] == "file" and pol["version"].endswith("+local")
    q = _quote(client, use={"paid": True, "paid_budget": "1000_5000"})
    assert q["handoff"]["reason_ids"] == ["paid_budget_over_limit", "amount_ceiling"]
    assert q["handoff"]["reasons"] == ["Buget de promovare peste 1.000 EUR",
                                       "Prețul standard trece de 100 EUR"]
    (data / "handoff_policy.json").write_text(json.dumps({"limits": {"paid_budget_over_limit": 1234}}))
    pol = client.get("/api/options").json()["handoff_policy"]
    assert pol["source"] == "defaults" and "handoff_policy.json" in pol["problems"][0]
    (data / "handoff_policy.json").write_text(json.dumps({"limits": {"artist_appears": 3}}))
    assert "nu are o limită" in client.get("/api/options").json()["handoff_policy"]["problems"][0]


def test_seed_rows_agree_with_the_policy_and_are_never_free(client):
    from api.commerce import catalogue, pricing, seed
    for s in seed.seed(force=True):
        song = catalogue.get_song(s["song_id"])
        q = pricing.quote(s["customer_kind"], song, s["use"])
        assert (s["status"] == "lead") is q["handoff"]["required"]
        if s["status"] != "lead":
            assert s["price"]["amount"] == q["amount"]
        if s["status"] == "draft_issued":
            assert s["price"]["amount"] > 0


def test_outcome_preview_matches_the_sale(client):
    cases = [("coffee", "t-ana", {}, "draft"), ("betting", "t-ana", {}, "approval"),
             ("politics", "t-ana", {}, "refused"), ("coffee", "t-ana", {"territory": "worldwide"}, "lead"),
             ("coffee", "t-check", {}, "rights")]
    status_of = {"draft": "draft_issued", "approval": "pending_approval", "refused": "refused", "lead": "lead",
                 "rights": "pending_approval"}
    before = len(client.get("/api/sales").json())
    previews = [_quote(client, song=song, category=cat, use=use)["outcome_preview"] for cat, song, use, _ in cases]
    assert len(client.get("/api/sales").json()) == before  # the preview creates nothing
    for (cat, song, use, want), prev in zip(cases, previews):
        assert prev["status"] == want and prev["line"]
        assert sale(client, category=cat, song=song, use=use)["status"] == status_of[want]
    assert previews[0]["line"] == "Primești pe loc un draft de licență."
    assert previews[2]["line"] == "Refuzat: artistul nu acceptă mesaje politice"
    assert _quote(client)["outcome_preview"] is None


# ---------- items 8, 11, 16, 17, 18, 19, 21 ----------

def test_price_rules_and_words(client):
    from api.commerce import labels, pricing, store
    r = client.put("/api/rules/t-ana", json={"price_base": 5})
    msg = r.json()["detail"]["message"]
    assert "20 EUR" in msg and "20.000 EUR" in msg and "exemplu" not in msg and "gol" in msg and "null" not in msg
    assert msg.endswith("la 20.000 EUR. Lasă câmpul gol ca piesa să revină la prețul din grila de prețuri.")
    # a lead in a category that needs the artist's agreement says so
    lead = sale(client, category="betting", use={"territory": "worldwide"})
    assert lead["lead_reasons"][-1] == "Categoria cere și acordul artistului"
    assert "Categoria cere" not in " ".join(sale(client, use={"territory": "worldwide"})["lead_reasons"])
    # the receipt explains the total: agency with an artist price of 100 -> 217 shown, 215 total
    client.put("/api/rules/t-ana", json={"price_base": 100})
    q = _quote(client, kind="agency", use={"months": 3, "platforms": ["tiktok"]})
    assert q["breakdown"][0]["amount"] == 217 and q["amount"] == 215
    assert q["breakdown"][-1] == {"key": "rounding", "label": "Rotunjit la 5 EUR", "amount": 215,
                                  "detail": "din 217 EUR"}
    # never under the minimum; the launch offer only on new releases; periods from the options
    client.put("/api/rules/t-ana", json={"price_base": 20})
    low = _quote(client, use={"months": 1, "platforms": ["tiktok"]})
    assert low["amount"] == 20 and low["breakdown"][-1]["key"] == "minimum"
    for use in ({"months": 24}, {"months": 2}, {"mode": "promo"}):
        assert client.post("/api/quote", json={"customer_kind": "local_brand", "song_id": "t-ana",
                                               "use": use}).status_code == 422
    assert _quote(client, song="t-diana", use={"mode": "promo"})["amount"] == 0
    # licence numbers survive a reset of the sales
    last = sale(client)["licence_id"]
    store.reset()
    assert int(sale(client)["licence_id"].rsplit("-", 1)[1]) == int(last.rsplit("-", 1)[1]) + 1
    # the licence page: the price sentence follows the price source, no raw song id, the agreed words
    html = client.get(f"/licence/{sale(client)['licence_id']}").text
    assert "Preț calculat pornind de la prețul stabilit de artist. Nu s-a plătit nimic." in html
    assert "grila de prețuri" not in html and "Cod piesă" not in html and "Tip de preț" not in html
    assert "<dt>Difuzare</dt><dd>Organic</dd>" in html
    client.put("/api/rules/t-ana", json={"price_base": None})
    html = client.get(f"/licence/{sale(client, use={'videos': 2})['licence_id']}").text
    assert "Preț calculat din grila de prețuri. Nu s-a plătit nimic." in html and "2 clipuri" in html
    assert html.lower().count("exemplu") == html.lower().count("brand tastat exemplu") and "demonstrație" not in html and "Acesta este un draft SYNC NOW, nu o licență." in html
    assert labels.count_ro(1, "clip", "clipuri") == "1 clip" and labels.count_ro(20, "clip", "clipuri") == \
        "20 de clipuri" and labels.count_ro(101, "clip", "clipuri") == "101 clipuri"
    assert labels.CATEGORIES["other"][0] == "Altele" and labels.RIGHTS["excluded"] == "Scoasă din catalog"
    assert labels.STATUSES["refused"] == "Refuzată" and labels.STATUSES["pending_approval"] == "Așteaptă acordul"
    assert labels.EVENT_KINDS["requested"] == "Cerere de la brand" and labels.EVENT_KINDS["rule_applied"] == \
        "Regula artistului"
    assert pricing.months_label(1) == "1 lună"


# ---------- item 9: the demo reset tool (temporary folder only) ----------

def test_demo_reset_tool(client, data, capsys):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import demo_reset
    from api.commerce import store
    sale(client)
    client.put("/api/brands", json={"account_id": "pariuri_exemplu", "artist": "Ana Probă", "status": "approved"})
    before = (data / "sales.db").read_bytes()
    assert demo_reset.main([]) == 2  # refuses without --yes
    assert demo_reset.main(["--dry-run"]) == 0
    assert (data / "sales.db").read_bytes() == before and not (data / "backups").exists()
    out = capsys.readouterr().out
    assert "[dry run]" in out and "brand row left" in out
    last = store.last_licence_number()
    assert demo_reset.main(["--yes"]) == 0
    [backup] = list((data / "backups").glob("sales-*.db"))
    assert backup.stat().st_size > 0
    rows = client.get("/api/sales").json()
    assert rows and all(r["seed"] for r in rows)
    assert all(int(r["licence_id"].rsplit("-", 1)[1]) > last for r in rows if r["licence_id"])
    assert any(b["account_id"] == "pariuri_exemplu" for b in client.get("/api/rules").json()["brands"])
    assert demo_reset.main(["--rules", "--yes"]) == 0
    brands = client.get("/api/rules").json()["brands"]
    assert not any(b["account_id"] == "pariuri_exemplu" for b in brands)  # the betting scenes need none
    assert any(b["account_id"] == "festival_exemplu" for b in brands)    # the seed's own row is back
    assert len(list((data / "backups").glob("sales-*.db"))) == 2
