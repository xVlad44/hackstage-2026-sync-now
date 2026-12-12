"""Sale lifecycle (docs/api-notes/sale-lifecycle.md): the decision trail, timestamps, withdrawing a draft, the
licence status, and the hand-off of big campaigns to the label's team. Runs against a temporary data directory."""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FORBIDDEN = ["licență validă", "licenta valida", "trimisă", "trimisa", "!"]

LISTS = {"approval_categories": ["betting", "tobacco", "alcohol"], "refused_categories": ["politics"]}
CATALOGUE = {"songs": [
    {"song_id": "t-hit", "rights": "clear", "tier": "hit", "rules": {**LISTS, "artist_share": 0.2}},
    {"song_id": "t-new", "rights": "clear", "tier": "new_release", "rules": {**LISTS, "artist_share": 0.25}},
    {"song_id": "t-cat", "rights": "to_check", "tier": "catalogue", "rules": {**LISTS, "artist_share": 0.2}},
    {"song_id": "t-out", "rights": "excluded", "tier": "hit", "rules": {"artist_share": 0.2}},
]}
BIG = {"paid": True, "territory": "worldwide"}


@pytest.fixture()
def data(tmp_path, monkeypatch):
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
    return tmp_path


@pytest.fixture()
def client(data):
    from api.routes_commerce import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, base_url="http://192.168.43.10:8000")


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sale(client, name="Cafeneaua Exemplu", category="coffee", song="t-new", kind="festival_sponsor", code=200,
         **extra):
    use = extra.pop("use", {})
    r = client.post("/api/sales", json={"customer_kind": kind, "customer_name": name, "category": category,
                                        "song_id": song, "use": use, **extra})
    assert r.status_code == code, r.text
    return r.json()


def kinds(s: dict) -> list[str]:
    return [e["kind"] for e in s["events"]]


def decide(client, sale_id, decision="approve", remember=False, code=200):
    r = client.post(f"/api/sales/{sale_id}/decision", json={"decision": decision, "remember_brand": remember})
    assert r.status_code == code, r.text
    return r.json()


def revoke(client, sale_id, body=None, code=200):
    r = client.post(f"/api/sales/{sale_id}/revoke", json=body) if body is not None else \
        client.post(f"/api/sales/{sale_id}/revoke")
    assert r.status_code == code, r.text
    return r.json()


def no_forbidden(text: str) -> None:
    low = text.lower()
    for word in FORBIDDEN:
        assert word not in low, word


# ---------- 1. the decision trail ----------

def test_trail_auto_issue(client):
    s = sale(client)
    assert kinds(s) == ["requested", "rule_applied", "draft_issued"]
    got = client.get(f"/api/sales/{s['sale_id']}").json()
    assert got["events"] == s["events"]
    req, rule, issued = got["events"]
    assert req["label"] == "Cerere de la brand" and req["by"] == "brand" and req["at"] == s["created_at"]
    assert rule["label"] == "Regula artistului" and rule["by"] == "rules"
    assert rule["detail"]["rule"] == "auto" and rule["detail"]["mode"] == "auto"
    assert "Automat" in rule["detail"]["text"]
    assert issued["label"] == "Draft emis" and issued["detail"]["licence_id"] == s["licence_id"]
    assert issued["detail"]["example"] is True and "exemplu" not in issued["detail"]["text"]
    from api.commerce.pricing import eur
    assert issued["detail"]["text"] == f"Draft {s['licence_id']}, {eur(issued['detail']['amount'])}."
    for e in got["events"]:
        assert set(e) == {"at", "kind", "label", "by", "detail"}
        no_forbidden(json.dumps(e, ensure_ascii=False))


def test_lists_stay_light(client):
    sale(client)
    assert all("events" not in x for x in client.get("/api/sales").json())
    assert all("events" not in x for x in client.get("/api/sales", params={"status": "draft_issued"}).json())


def test_trail_wait_then_approve_with_brand(client):
    p = sale(client, category="alcohol", account_id="festival_exemplu")
    assert p["customer_name"] == "Festival Exemplu" and p["identity"] == "account"
    assert kinds(p) == ["requested", "rule_applied", "waiting"]
    assert p["events"][2]["label"] == "Așteaptă acordul"
    assert p["events"][2]["detail"]["text"].startswith("Așteaptă acordul artistului")
    out = decide(client, p["sale_id"], "approve", remember=True)
    assert kinds(out) == ["requested", "rule_applied", "waiting", "approved", "brand_validated", "draft_issued"]
    assert [e["by"] for e in out["events"][3:]] == ["label", "label", "label"]
    assert out["events"][3]["detail"]["text"] == "Aprobată de casa de discuri, în numele artistului."
    assert out["events"][4]["detail"]["text"] == \
        "Casa de discuri a validat brandul Festival Exemplu pentru piesele lui Ton de probă."
    assert out["events"][5]["detail"]["licence_id"] == out["licence_id"]
    assert client.get(f"/api/sales/{p['sale_id']}").json() == out


def test_trail_wait_then_refuse(client):
    p = sale(client, name="Tutun Exemplu", category="tobacco")
    out = decide(client, p["sale_id"], "refuse")
    assert kinds(out) == ["requested", "rule_applied", "waiting", "refused"]
    assert out["events"][-1]["by"] == "label" and out["events"][-1]["label"] == "Refuzată"
    assert out["events"][-1]["detail"]["reason"] == "Refuzată de casa de discuri la acord"
    assert out["events"][-1]["detail"]["text"] == "Refuzată de casa de discuri, în numele artistului."


def test_refuse_with_remember_brand_blocks_it_and_says_so(client):
    from api.commerce import controls
    p = sale(client, category="tobacco", account_id="pariuri_exemplu")
    out = decide(client, p["sale_id"], "refuse", remember=True)
    assert kinds(out) == ["requested", "rule_applied", "waiting", "refused", "brand_blocked"]
    blocked = out["events"][-1]
    assert blocked["label"] == "Brand blocat" and blocked["by"] == "label"
    assert blocked["detail"]["brand"] == "Pariuri Exemplu" and blocked["detail"]["artist"] == "Ton de probă"
    assert blocked["detail"]["text"] == "Casa de discuri a blocat brandul Pariuri Exemplu pentru piesele lui Ton de probă."
    no_forbidden(json.dumps(blocked, ensure_ascii=False))
    assert controls.brand_for_song("pariuri_exemplu", "Ton de probă")["status"] == controls.BLOCKED
    assert client.get(f"/api/sales/{p['sale_id']}").json() == out
    # the block holds: the next request from that account for that artist is refused by the rules
    again = sale(client, category="coffee", account_id="pariuri_exemplu")
    assert again["status"] == "refused" and again["decision"]["rule"] == "brand_blocked"


def test_remember_brand_is_stored_with_the_decision(client, monkeypatch):
    """The brand and its trail step are written in the decision's own transaction: when the brand cannot be stored,
    nothing is (no decision, no event, no licence number)."""
    from api.commerce import controls, store
    p = sale(client, category="alcohol", account_id="bauturi_exemplu")
    before = client.get(f"/api/sales/{p['sale_id']}").json()

    def broken(conn, *a, **kw):
        raise controls.ControlError("Scrie numele brandului.")

    real = controls.write_brand_row
    monkeypatch.setattr(controls, "write_brand_row", broken)
    r = client.post(f"/api/sales/{p['sale_id']}/decision", json={"decision": "approve", "remember_brand": True})
    assert r.status_code == 422 and r.json()["detail"]["error"] == "bad_request"
    assert client.get(f"/api/sales/{p['sale_id']}").json() == before
    assert controls.brand_for_song("bauturi_exemplu", "Ton de probă") is None
    # put it back by hand: monkeypatch.undo() would also drop the fixture's SYNC_NOW_DATA (the temporary folder)
    monkeypatch.setattr(controls, "write_brand_row", real)
    out = decide(client, p["sale_id"], "approve", remember=True)
    assert out["licence_id"].endswith("-0001")
    assert controls.brand_for_song("bauturi_exemplu", "Ton de probă")["status"] == controls.APPROVED
    assert [b["brand"] for b in controls.list_brands()] == ["Băuturi Exemplu"]
    assert store.get_sale(p["sale_id"])["status"] == "draft_issued"


def test_trail_refused_by_rules_and_validated_brand(client):
    r = sale(client, category="politics")
    assert kinds(r) == ["requested", "rule_applied", "refused"]
    assert r["events"][2]["detail"]["reason"] == r["refusal_reason"]
    r = client.put("/api/brands", json={"account_id": "bauturi_exemplu", "artist": "Ton de probă",
                                        "status": "approved"})
    assert r.status_code == 200, r.text
    v = sale(client, category="alcohol", account_id="bauturi_exemplu")
    assert v["status"] == "draft_issued"
    assert kinds(v) == ["requested", "rule_applied", "brand_validated", "draft_issued"]
    assert v["events"][2]["label"] == "Brand validat"
    assert v["events"][2]["detail"]["text"] == \
        "Casa de discuri a validat brandul Băuturi Exemplu pentru piesele lui Ton de probă."


def test_old_rows_get_a_short_trail(client, data):
    auto = sale(client)
    waiting = sale(client, name="Crama Veche Exemplu", category="alcohol")
    old_fields = ("pending_reason", "decision", "flow_started_at", "issued_at", "decided_at", "revoked_at",
                  "seconds_to_draft", "seed", "lead_reasons")
    with sqlite3.connect(data / "sales.db") as conn:
        conn.execute("DELETE FROM sale_events")
        old = {k: v for k, v in auto.items() if k not in old_fields and k != "events"}
        conn.execute("UPDATE sales SET data = ? WHERE sale_id = ?", (json.dumps(old), auto["sale_id"]))
        old_w = {k: v for k, v in waiting.items() if k not in ("issued_at", "decided_at", "seconds_to_draft",
                                                                "seed", "events")}
        conn.execute("UPDATE sales SET data = ? WHERE sale_id = ?", (json.dumps(old_w), waiting["sale_id"]))
    got = client.get(f"/api/sales/{auto['sale_id']}").json()
    assert kinds(got) == ["requested", "draft_issued"]
    assert all(e["detail"]["derived"] is True for e in got["events"])
    assert got["issued_at"] == auto["created_at"] and got["decided_at"] == auto["created_at"]
    assert got["seconds_to_draft"] is None  # no flow_started_at: nothing to measure from
    assert got["seed"] is False and got["revoked_at"] is None
    assert got["flow_started_at"] is None and got["lead_reasons"] == []
    w = client.get(f"/api/sales/{waiting['sale_id']}").json()
    assert kinds(w) == ["requested", "rule_applied", "waiting"]
    assert w["issued_at"] is None and w["decided_at"] is None
    # deciding an old row keeps the derived start and adds the stored decision
    out = decide(client, waiting["sale_id"], "approve")
    assert kinds(out) == ["requested", "rule_applied", "waiting", "approved", "draft_issued"]
    assert [e["detail"].get("derived", False) for e in out["events"]] == [True, True, True, False, False]
    # revoking an old issued row
    r = revoke(client, auto["sale_id"])
    assert kinds(r) == ["requested", "draft_issued", "revoked"]


# ---------- 2. timestamps ----------

def test_flow_started_at_and_seconds_to_draft(client):
    start = datetime.now(timezone.utc) - timedelta(seconds=40)
    s = sale(client, flow_started_at=start.isoformat().replace("+00:00", "Z"))
    assert s["flow_started_at"] == iso(start)
    assert s["issued_at"] == s["created_at"] and s["decided_at"] == s["created_at"]
    assert 39 <= s["seconds_to_draft"] <= 42
    assert s["seed"] is False and s["revoked_at"] is None
    assert s["events"][0]["detail"]["flow_started_at"] == iso(start)
    # an offset is accepted and stored in UTC
    plus2 = (start + timedelta(seconds=10)).astimezone(timezone(timedelta(hours=2)))
    assert sale(client, flow_started_at=plus2.isoformat())["flow_started_at"] == iso(start + timedelta(seconds=10))


@pytest.mark.parametrize("value", ["ieri", "2026-13-40T99:00:00Z", "", 1765540000, None, {"x": 1},
                                   "FUTURE", "OLD"])
def test_flow_started_at_ignored(client, value):
    now = datetime.now(timezone.utc)
    if value == "FUTURE":
        value = iso(now + timedelta(seconds=30))
    elif value == "OLD":
        value = iso(now - timedelta(hours=6, minutes=1))
    s = sale(client, flow_started_at=value)
    assert s["flow_started_at"] is None
    assert s["issued_at"] == s["created_at"]
    assert s["seconds_to_draft"] is None  # never measured from created_at: an automatic draft would read 0


def test_old_row_with_a_zero_from_created_at_reads_null(client, data):
    """Rows stored before the fix kept seconds_to_draft 0 without flow_started_at; they read as not measured."""
    s = sale(client)
    with sqlite3.connect(data / "sales.db") as conn:
        stored = {k: v for k, v in s.items() if k != "events"}
        conn.execute("UPDATE sales SET data = ? WHERE sale_id = ?",
                     (json.dumps({**stored, "seconds_to_draft": 0}), s["sale_id"]))
    assert client.get(f"/api/sales/{s['sale_id']}").json()["seconds_to_draft"] is None
    assert client.get("/api/sales").json()[0]["seconds_to_draft"] is None


def test_flow_started_at_small_clock_skew(client):
    s = sale(client, flow_started_at=iso(datetime.now(timezone.utc) + timedelta(seconds=3)))
    assert s["flow_started_at"] is not None and s["seconds_to_draft"] == 0


def test_timestamps_while_waiting_and_after_decision(client):
    start = datetime.now(timezone.utc) - timedelta(seconds=20)
    p = sale(client, name="Crama Exemplu", category="alcohol", flow_started_at=iso(start))
    assert p["issued_at"] is None and p["decided_at"] is None and p["seconds_to_draft"] is None
    out = decide(client, p["sale_id"])
    assert out["issued_at"] == out["decision"]["at"] == out["decided_at"]
    assert 19 <= out["seconds_to_draft"] <= 25
    q = sale(client, name="Crama Exemplu", category="alcohol")
    refused = decide(client, q["sale_id"], "refuse")
    assert refused["decided_at"] and refused["issued_at"] is None and refused["seconds_to_draft"] is None


def test_seed_flag(client, data):
    from api.commerce import seed, store
    made = seed.seed()
    assert made and all(m["seed"] is True for m in made)
    assert all(x["seed"] is True for x in client.get("/api/sales").json())
    assert sale(client, name="Cafeneaua Exemplu")["seed"] is False
    # a seed row written before the flag existed is still recognised by its fictional name
    first = made[0]
    with sqlite3.connect(data / "sales.db") as conn:
        old = {k: v for k, v in first.items() if k != "seed"}
        conn.execute("UPDATE sales SET data = ? WHERE sale_id = ?", (json.dumps(old), first["sale_id"]))
    assert store.get_sale(first["sale_id"])["seed"] is True
    seed.main(["--reset"])
    with sqlite3.connect(data / "sales.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM sale_events").fetchone()[0] == 0


# ---------- 3. withdrawing a draft and the licence status ----------

def test_revoke_draft(client):
    s = sale(client)
    out = revoke(client, s["sale_id"])
    assert out["status"] == "revoked" and out["status_label"] == "Draft retras"
    assert out["licence_id"] == s["licence_id"] and out["revoked_at"] and out["revoked_by"] == "label"
    assert kinds(out) == ["requested", "rule_applied", "draft_issued", "revoked"]
    assert out["events"][-1]["by"] == "label" and out["events"][-1]["label"] == "Draft retras"
    assert client.get(f"/api/sales/{s['sale_id']}").json() == out
    assert [x["sale_id"] for x in client.get("/api/sales", params={"status": "revoked"}).json()] == [s["sale_id"]]
    # the number stays taken
    assert sale(client)["licence_id"].endswith("-0002")


def test_revoke_errors(client):
    revoke(client, "s_999", code=404)
    p = sale(client, name="Crama Exemplu", category="alcohol")
    r = revoke(client, p["sale_id"], code=409)
    assert r["detail"]["error"] == "not_revocable"
    assert r["detail"]["message"] == f"Doar un draft emis se poate retrage. Cererea {p['sale_id']} are starea: " \
                                     f"Așteaptă acordul."
    refused = sale(client, category="politics")
    assert revoke(client, refused["sale_id"], code=409)["detail"]["error"] == "not_revocable"
    lead = sale(client, use=BIG)
    assert revoke(client, lead["sale_id"], code=409)["detail"]["error"] == "not_revocable"
    s = sale(client)
    revoke(client, s["sale_id"], {"by": "label"})
    again = revoke(client, s["sale_id"], code=409)
    assert "Draft retras" in again["detail"]["message"]
    t = sale(client)
    assert revoke(client, t["sale_id"], {"by": "cineva"}, code=422)["detail"]["error"] == "bad_request"
    assert client.get(f"/api/sales/{t['sale_id']}").json()["status"] == "draft_issued"
    # a decision on a withdrawn draft is refused as before
    decide(client, s["sale_id"], code=409)


def test_licence_status_active_revoked(client):
    s = sale(client)
    st = client.get(f"/api/licences/{s['licence_id']}/status").json()
    assert set(st) == {"licence_id", "status", "label", "term_start", "term_end", "checked_at"}
    assert st["status"] == "active" and st["label"] == "Draft, nu licență"
    assert st["term_start"] == s["issued_at"]
    start = datetime.fromisoformat(st["term_start"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(st["term_end"].replace("Z", "+00:00"))
    assert 360 <= (end - start).days <= 366  # 12 months, the default use
    revoke(client, s["sale_id"])
    st = client.get(f"/api/licences/{s['licence_id']}/status").json()
    assert st["status"] == "revoked" and st["label"] == "Casa de discuri a retras acest draft."
    a = sale(client)
    revoke(client, a["sale_id"], {"by": "artist"})
    assert client.get(f"/api/licences/{a['licence_id']}/status").json()["label"] == "Artistul a retras acest draft."
    r = client.get("/api/licences/SN-2026-9999/status")
    assert r.status_code == 404 and r.json()["detail"]["error"] == "unknown_licence"


def test_licence_status_expired(client):
    from api.commerce import pricing, rules, store
    from api.commerce.catalogue import get_song
    long_ago = iso(datetime.now(timezone.utc) - timedelta(days=70))
    s = store.create_sale(customer_kind="local_brand", customer_name="Cote Exemplu", category="coffee",
                          song=get_song("t-new"), use={"months": 1}, created_at=long_ago)
    assert s["status"] == "draft_issued" and pricing and rules
    st = client.get(f"/api/licences/{s['licence_id']}/status").json()
    assert st["status"] == "expired" and st["label"] == "Draft expirat"
    html = client.get(f"/licence/{s['licence_id']}").text
    assert 'data-status="expired"' in html and "Draft expirat" in html


def test_licence_page_status_line(client):
    s = sale(client)
    html = client.get(f"/licence/{s['licence_id']}").text
    m = re.search(r'<span class="tag" id="licence-status" data-status="active"[^>]*>Draft, nu licență</span>', html)
    assert m, html[:2000]
    assert html.index('id="licence-status"') < html.index('aria-labelledby="h-cine"')  # near the top
    assert f'"/api/licences/" + encodeURIComponent("{s["licence_id"]}") + "/status"' in html
    assert "3000" in html and "setAttribute(\"data-status\"" in html
    revoke(client, s["sale_id"])
    assert "Nu dă dreptul de a folosi piesa." in html  # an active draft
    html = client.get(f"/licence/{s['licence_id']}").text
    assert 'data-status="revoked"' in html and "Casa de discuri a retras acest draft." in html
    low = html.lower()
    assert "draft" in low and "licență validă" not in low and "licenta valida" not in low


# ---------- 4. hand-off to the label's team ----------

def test_handoff_reasons_unit():
    from api.commerce import pricing
    assert pricing.HANDOFF_TEAM_LABEL == "echipa de parteneriate a casei de discuri"
    assert pricing.handoff_reasons({}) == []
    assert pricing.handoff_reasons({"paid": True, "territory": "CEE"}) == []
    assert pricing.handoff_reasons({"paid": False, "territory": "worldwide"}) == ["Folosire în toată lumea"]
    assert pricing.handoff_reasons(BIG) == ["Folosire în toată lumea"]
    assert pricing.handoff_reasons({"videos": pricing.VIDEOS_MAX}) == []
    assert pricing.handoff_reasons({"videos": pricing.VIDEOS_MAX + 1}) == [
        f"{pricing.VIDEOS_MAX + 1} clipuri, peste maximul de {pricing.VIDEOS_MAX} pentru o cerere directă"]
    assert pricing.handoff_reasons({"artist_appears": True}) == ["Artistul apare în campanie"]
    assert len(pricing.handoff_reasons({**BIG, "videos": 8, "artist_appears": True})) == 3


def test_quote_handoff(client):
    def quote(**use):
        r = client.post("/api/quote", json={"customer_kind": "agency", "song_id": "t-hit", "use": use})
        assert r.status_code == 200, r.text
        return r.json()

    small = quote()
    assert small["handoff"] == {"required": False, "reasons": [], "reason_ids": [], "note": "pragul unei cereri directe",
                                "team": "echipa de parteneriate a casei de discuri",
                                "policy_version": small["handoff"]["policy_version"]}
    big = quote(**BIG)
    assert big["handoff"]["required"] is True and big["handoff"]["reasons"] == ["Folosire în toată lumea"]
    assert big["handoff"]["reason_ids"] == ["territory_worldwide"]
    assert big["handoff"]["note"] == "pragul unei cereri directe"
    # every other field is still there
    for key in ["example", "customer_kind", "song_id", "use", "amount", "currency", "price", "standard_amount",
                "label", "breakdown", "mode", "credit_required", "credit_text", "price_source", "note"]:
        assert key in big
    assert big["amount"] > small["amount"] and big["price"]["example"] is True
    # above the threshold: the numbers stay, the label is the hand-off text, priced is false
    assert big["priced"] is False and big["label"] == "Fără preț pe loc: cerere pentru echipa de parteneriate"
    assert "EUR" not in big["label"] and isinstance(big["amount"], int) and big["price"]["amount"] == big["amount"]
    assert small["priced"] is True and small["label"].endswith(" EUR") and "exemplu" not in small["label"]
    assert quote(videos=8)["priced"] is False and quote(videos=5)["priced"] is True
    assert quote(artist_appears=True)["handoff"]["required"] is True
    assert quote(artist_appears=True)["use"]["artist_appears"] is True
    assert small["use"]["artist_appears"] is False
    assert quote(videos=8)["handoff"]["reasons"][0].startswith("8 clipuri")
    r = client.post("/api/quote", json={"customer_kind": "agency", "song_id": "t-hit", "use": {"videos": 51}})
    assert r.status_code == 422


def test_sale_becomes_lead(client):
    s = sale(client, kind="agency", name="Agenția Exemplu", use={**BIG, "artist_appears": True})
    assert s["status"] == "lead" and s["status_label"] == "Pregătită pentru echipa de parteneriate"
    assert s["licence_id"] is None and s["licence_url"] is None
    assert s["price"] == {"amount": 0, "currency": "EUR", "example": True}
    assert s["lead_reasons"] == ["Folosire în toată lumea", "Artistul apare în campanie"]
    assert s["refusal_reason"] is None and s["pending_reason"] is None
    assert s["decision"]["by"] == "rules" and s["decision"]["rule"] == "handoff"
    assert s["issued_at"] is None and s["decided_at"] is None and s["seconds_to_draft"] is None
    assert kinds(s) == ["requested", "rule_applied", "lead_prepared"]
    lead = s["events"][-1]
    assert lead["label"] == "Pregătită pentru echipa de parteneriate"
    assert lead["detail"]["team"] == "echipa de parteneriate a casei de discuri"
    assert lead["detail"]["reasons"] == s["lead_reasons"] and lead["detail"]["note"] == "pragul unei cereri directe"
    assert "pregătită" in lead["detail"]["text"].lower()
    no_forbidden(json.dumps(s, ensure_ascii=False))
    assert [x["sale_id"] for x in client.get("/api/sales", params={"status": "lead"}).json()] == [s["sale_id"]]
    decide(client, s["sale_id"], code=409)  # the team decides, not the console's approval queue
    # a lead takes no licence number
    assert sale(client)["licence_id"].endswith("-0001")


def test_order_of_outcomes(client):
    # an industry the artist refuses stays refused, even for a big campaign
    r = sale(client, category="politics", use=BIG)
    assert r["status"] == "refused" and r["lead_reasons"] == []
    # an excluded song or a blocked brand stays refused too
    assert sale(client, song="t-out", use=BIG)["status"] == "refused"
    client.put("/api/brands", json={"account_id": "festival_exemplu", "artist": "Ton de probă", "status": "blocked"})
    assert sale(client, account_id="festival_exemplu", use=BIG)["status"] == "refused"
    # an industry that needs agreement, or a song whose rights are to check: the hand-off wins over the wait
    a = sale(client, category="alcohol", use=BIG)
    assert a["status"] == "lead" and a["events"][1]["detail"]["rule"] == "approval"
    assert sale(client, song="t-cat", use=BIG)["status"] == "lead"
    # below the threshold the existing logic is unchanged
    assert sale(client, category="alcohol", use={"paid": True, "territory": "CEE"})["status"] == "pending_approval"
    assert sale(client, use={"paid": False, "territory": "CEE"})["status"] == "draft_issued"
    # any worldwide use is handed off now, paid or organic (the hand-off policy)
    assert sale(client, use={"paid": False, "territory": "worldwide"})["status"] == "lead"


# ---------- 5. statuses and the summary ----------

def test_statuses_and_summary(client):
    from api.commerce import labels
    assert labels.STATUSES["revoked"] == "Draft retras"
    assert labels.STATUSES["lead"] == "Pregătită pentru echipa de parteneriate"
    a = sale(client)
    b = sale(client, song="t-hit")
    revoke(client, b["sale_id"])
    sale(client, kind="agency", use=BIG)
    sale(client, category="politics")
    sale(client, category="alcohol")
    s = client.get("/api/summary").json()
    assert s["counts"] == {"total": 5, "draft_issued": 1, "refused": 1, "pending_approval": 1, "revoked": 1,
                           "lead": 1}
    assert s["revoked_count"] == 1 and s["lead_count"] == 1 and s["refused_count"] == 1 and s["pending"] == 1
    assert s["example_total"] == {"amount": a["price"]["amount"], "currency": "EUR", "example": True}
    assert abs(sum(s["split_amounts"].values()) - a["price"]["amount"]) < 0.05
    kinds_ = {k["customer_kind"]: k for k in s["by_customer_kind"]}
    assert kinds_["agency"]["count"] == 1 and kinds_["agency"]["example_amount"] == 0
    songs = {x["song_id"]: x for x in s["by_song"]}
    assert songs["t-hit"]["count"] == 1 and songs["t-hit"]["example_amount"] == 0
    for status in ("revoked", "lead"):
        assert client.get("/api/sales", params={"status": status}).status_code == 200
