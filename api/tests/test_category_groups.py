"""Category groups and the categories added on 12 Dec (docs/artist-controls-api.md, CONTRACTS.md "GET /api/options"):
the options shape, the starting modes of the new categories, quotes and sales in them, saving a rule for one, and
the engine's restricted set. Runs against a temporary data directory."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api.commerce import labels  # noqa: E402

GROUPS = [
    ("food_drink", "Mâncare și băuturi", ["coffee", "food", "snacks", "soft_drinks", "energy_drinks"]),
    ("style", "Modă, frumusețe și sport", ["fashion", "beauty", "fitness"]),
    ("home_shopping", "Casă și cumpărături", ["retail", "home", "kids", "pets"]),
    ("tech_services", "Tehnologie și servicii", ["tech", "telecom", "finance", "gaming", "education", "real_estate"]),
    ("travel_auto_events", "Călătorii, auto și evenimente", ["automotive", "travel", "events"]),
    ("health", "Sănătate", ["health", "supplements", "weight_loss"]),
    ("sensitive", "Categorii sensibile", ["alcohol", "tobacco", "betting", "politics", "adult", "weapons", "religion",
                                          "social_causes", "crypto"]),
]
SENSITIVE_DESCRIPTION = ("Categorii pe care platformele de reclame le tratează ca sensibile. "
                         "Tu hotărăști pentru fiecare.")
NEW = {"pets": "Animale de companie", "gaming": "Jocuri video", "education": "Educație și cursuri",
       "real_estate": "Imobiliare", "supplements": "Suplimente alimentare", "weight_loss": "Slăbit și diete",
       "adult": "Conținut pentru adulți", "weapons": "Arme", "religion": "Religie",
       "social_causes": "Cauze sociale și ONG-uri", "crypto": "Criptomonede și investiții"}
NEW_DEFAULTS = {"adult": "refused", "weapons": "refused", "religion": "approval", "social_causes": "approval",
                "crypto": "approval", "supplements": "approval", "weight_loss": "approval", "pets": "auto",
                "gaming": "auto", "education": "auto", "real_estate": "auto"}

# The real catalogue's shape: approval for betting, tobacco, alcohol; refused for politics. "t-plain" has no lists.
LISTS = {"approval_categories": ["betting", "tobacco", "alcohol"], "refused_categories": ["politics"]}
CATALOGUE = {"songs": [
    {"song_id": "t-hit", "rights": "clear", "tier": "hit", "rules": {**LISTS, "artist_share": 0.2}},
    {"song_id": "t-new", "rights": "clear", "tier": "new_release", "rules": {**LISTS, "artist_share": 0.25}},
    {"song_id": "t-plain", "rights": "clear", "tier": "catalogue", "rules": {"artist_share": 0.2}},
]}


def _app() -> TestClient:
    from api.routes_commerce import router
    from api.routes_insights import router as insights_router
    app = FastAPI()
    app.include_router(router)
    app.include_router(insights_router)
    return TestClient(app)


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
    return _app()


def _stored_overrides(data: Path) -> list[tuple]:
    db = data / "sales.db"
    if not db.exists():
        return []
    with sqlite3.connect(db) as conn:
        try:
            return list(conn.execute("SELECT song_id, category, mode FROM rule_overrides ORDER BY song_id, category"))
        except sqlite3.OperationalError:  # no table yet: nothing stored
            return []


# ---------- GET /api/options ----------

def test_options_list_34_categories_in_7_groups_in_order(client):
    body = client.get("/api/options").json()
    cats, groups = body["categories"], body["category_groups"]
    assert len(cats) == 34 and len(groups) == 7
    assert [g["id"] for g in groups] == [g for g, _, _ in GROUPS]
    for g, (gid, label, ids) in zip(groups, GROUPS):
        assert set(g) == {"id", "label", "sensitive", "description", "categories"}
        assert (g["id"], g["label"], g["categories"]) == (gid, label, ids)
        assert g["sensitive"] is (gid == "sensitive")
        assert g["description"] == (SENSITIVE_DESCRIPTION if gid == "sensitive" else None)
    # categories: group by group in the groups' order, "other" last and in no group
    assert [c["id"] for c in cats] == [cid for _, _, ids in GROUPS for cid in ids] + ["other"]
    assert cats[-1] == {"id": "other", "label": "Altele", "group": None, "sensitive": False}
    for c in cats:
        assert set(c) == {"id", "label", "group", "sensitive"}
        assert c["sensitive"] is (c["group"] == "sensitive")
    # every category in exactly one group, or none (other)
    placed = [cid for g in groups for cid in g["categories"]]
    assert len(placed) == len(set(placed)) == 33 and set(placed) | {"other"} == {c["id"] for c in cats}
    assert all(c["group"] == next(g["id"] for g in groups if c["id"] in g["categories"]) for c in cats[:-1])
    # existing ids and labels unchanged, new ones as decided
    by_id = {c["id"]: c["label"] for c in cats}
    assert by_id["coffee"] == "Cafea" and by_id["betting"] == "Pariuri și jocuri de noroc"
    assert by_id["politics"] == "Politică" and by_id["soft_drinks"] == "Băuturi răcoritoare"
    assert {k: by_id[k] for k in NEW} == NEW
    assert [k for k in labels.CATEGORIES] == [c["id"] for c in cats]  # one order everywhere


def test_rules_and_demand_rows_name_the_group(client):
    rows = client.get("/api/rules").json()["categories"]
    assert len(rows) == 34 and all(set(r) == {"id", "label", "group"} for r in rows)
    assert {r["id"]: r["group"] for r in rows}["crypto"] == "sensitive"
    assert {r["id"]: r["group"] for r in rows}["other"] is None
    s = client.post("/api/sales", json={"customer_kind": "local_brand", "customer_name": "Cafeneaua Test",
                                        "category": "coffee", "song_id": "t-new", "use": {}})
    assert s.status_code == 200, s.text
    demand = client.get("/api/insights/demand").json()["categories"]
    assert demand and demand[0]["id"] == "coffee" and demand[0]["group"] == "food_drink"


# ---------- starting modes of the new categories ----------

def test_a_song_with_no_stored_rule_answers_each_new_categorys_default(client, data):
    songs = {s["song_id"]: s for s in client.get("/api/rules").json()["songs"]}
    for sid in ("t-hit", "t-new", "t-plain"):
        modes = songs[sid]["categories"]
        assert len(modes) == 34
        assert {k: modes[k] for k in NEW_DEFAULTS} == NEW_DEFAULTS, sid
    # the catalogue's own lists still decide the old categories
    hit, plain = songs["t-hit"]["categories"], songs["t-plain"]["categories"]
    assert hit["betting"] == "approval" and hit["politics"] == "refused"
    assert plain["betting"] == "auto" and plain["coffee"] == "auto"
    # the defaults are read, never written: nothing is stored
    assert _stored_overrides(data) == []


def test_stored_rules_stay_and_the_defaults_fill_only_what_is_not_stored(client, data):
    r = client.put("/api/rules/t-hit", json={"categories": {"alcohol": "refused", "coffee": "approval"}})
    assert r.status_code == 200, r.text
    assert _stored_overrides(data) == [("t-hit", "alcohol", "refused"), ("t-hit", "coffee", "approval")]
    modes = r.json()["categories"]
    assert modes["alcohol"] == "refused" and modes["coffee"] == "approval"
    assert {k: modes[k] for k in NEW_DEFAULTS} == NEW_DEFAULTS


# ---------- quotes and sales ----------

def _quote(client, category: str, song: str = "t-hit") -> dict:
    r = client.post("/api/quote", json={"customer_kind": "local_brand", "song_id": song, "category": category,
                                        "use": {}})
    assert r.status_code == 200, r.text
    return r.json()


def _sale(client, category: str, song: str = "t-hit") -> dict:
    r = client.post("/api/sales", json={"customer_kind": "local_brand", "customer_name": "Brand de Test",
                                        "category": category, "song_id": song, "use": {}})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_quote_in_adult_is_refused_and_one_in_crypto_waits_for_approval(client):
    adult = _quote(client, "adult")["outcome_preview"]
    assert adult["status"] == "refused"
    assert adult["line"] == "Refuzat: artistul nu acceptă conținut pentru adulți"
    assert _quote(client, "weapons")["outcome_preview"]["status"] == "refused"
    assert _quote(client, "crypto")["outcome_preview"]["status"] == "approval"
    assert _quote(client, "gaming")["outcome_preview"]["status"] == "draft"
    sale = _sale(client, "adult")
    assert sale["status"] == "refused" and sale["decision"]["rule"] == "refused"
    waiting = _sale(client, "crypto")
    assert waiting["status"] == "pending_approval" and waiting["decision"]["rule"] == "approval"
    assert waiting["pending_reason"] == "Așteaptă acordul artistului pentru categoria criptomonede și investiții"
    ngo = _sale(client, "social_causes")  # an acronym inside a label keeps its capitals in a sentence
    assert ngo["pending_reason"] == "Așteaptă acordul artistului pentru categoria cauze sociale și ONG-uri"
    assert _sale(client, "pets")["status"] == "draft_issued"


# ---------- saving a rule for a new category ----------

def test_saving_a_rule_for_a_new_category_reads_back(client, data):
    r = client.put("/api/rules/t-new", json={"categories": {"crypto": "auto", "adult": "approval"}})
    assert r.status_code == 200, r.text
    assert r.json()["categories"]["crypto"] == "auto" and r.json()["categories"]["adult"] == "approval"
    songs = {s["song_id"]: s for s in client.get("/api/rules").json()["songs"]}
    assert songs["t-new"]["categories"]["crypto"] == "auto" and songs["t-new"]["categories"]["adult"] == "approval"
    assert songs["t-hit"]["categories"]["crypto"] == "approval"  # other songs keep the default
    assert _quote(client, "crypto", song="t-new")["outcome_preview"]["status"] == "draft"
    # for every song at once
    r = client.put("/api/rules", json={"categories": {"gaming": "refused", "religion": "auto"}})
    assert r.status_code == 200 and r.json() == {"changed": 3}
    songs = {s["song_id"]: s for s in client.get("/api/rules").json()["songs"]}
    assert all(s["categories"]["gaming"] == "refused" and s["categories"]["religion"] == "auto"
               for s in songs.values())
    assert _quote(client, "gaming")["outcome_preview"]["line"] == "Refuzat: artistul nu acceptă jocuri video"
    bad = client.put("/api/rules/t-new", json={"categories": {"crypto": "maybe"}})
    assert bad.status_code == 422


# ---------- the engine's restricted set ----------

def test_the_restricted_set_is_the_sensitive_group(data):
    from songbrain import match
    assert match.RESTRICTED_CATEGORIES == labels.SENSITIVE_CATEGORIES
    sensitive = next(ids for gid, _, ids in GROUPS if gid == "sensitive")
    assert labels.SENSITIVE_CATEGORIES == frozenset(sensitive)
    # the look at the ad ("what the ad shows") is offered the whole sensitive group, in the form's order
    from api.routes_assist import restricted_categories
    assert [c["id"] for c in restricted_categories()] == sensitive
