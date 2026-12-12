"""Demo accounts and rehearsed scenes (api/accounts.py, api/routes_account.py).

A small app holds only the account router. Each test gets its own data folder with stand-in clip files (a few bytes;
nothing is probed) and, where needed, pin files written by the test itself."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import accounts, pins
from api.commerce.labels import CUSTOMER_KINDS
from api.routes_account import router

DERBY = "Pariuri sportive pentru derby, cote live"
BIG = "Campanie plătită, internațională"


@pytest.fixture()
def data(tmp_path, monkeypatch) -> Path:
    d = tmp_path / "data"
    pre = d / "clips" / "preloaded"
    pre.mkdir(parents=True)
    (pre / "doza_de_suc.mp4").write_bytes(b"can footage")
    (pre / "trei_cadre.mp4").write_bytes(b"three shots")
    (pre / "un_singur_cadru.mp4").write_bytes(b"one shot")
    (d / "pins").mkdir()
    monkeypatch.setenv("SYNC_NOW_DATA", str(d))
    monkeypatch.delenv(pins.PINS_ENV, raising=False)
    return d


@pytest.fixture()
def client(data) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _sha(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def _pin(data: Path, brief: str | None, clip: Path | None, category: str | None, label: str = "") -> str:
    """A pin file as tools/demo_pin.py would leave it (only the fields lookup reads)."""
    key = pins.pin_key(brief, _sha(clip) if clip else None, category)
    pin = {"key": key, "brief": brief, "clip_sha1": _sha(clip) if clip else None, "category_sent": category,
           "label": label, "candidates": [{"song_id": "s-x", "score": 0.9, "reason": "test"}]}
    (data / "pins" / f"{key}.json").write_text(json.dumps(pin), encoding="utf-8")
    return key


def _by_id(body: dict) -> dict[str, dict]:
    return {s["scene_id"]: s for s in body["scenes"]}


# ------------------------------------------------------------------------------------------------------------ accounts

def test_default_accounts(client):
    r = client.get("/api/accounts")
    assert r.status_code == 200
    body = r.json()
    assert body["note"] == "Conturi demonstrative, fără parolă."
    assert body["default_account_id"] == "bauturi_exemplu"
    assert body["source"] == "defaults" and body["problems"] == []
    names = [a["name"] for a in body["accounts"]]
    assert names == ["Băuturi Exemplu", "Cafeneaua Exemplu", "Cote Exemplu", "Pariuri Exemplu", "Agenția Exemplu",
                     "Festival Exemplu", "Creator Exemplu"]
    for a in body["accounts"]:
        assert set(a) == {"account_id", "name", "customer_kind", "kind_label", "about", "demo"}
        assert a["customer_kind"] in CUSTOMER_KINDS
        assert a["kind_label"] == CUSTOMER_KINDS[a["customer_kind"]]["label"]
        assert a["demo"] is True and a["about"] and "!" not in a["about"]
    kinds = {a["account_id"]: a["customer_kind"] for a in body["accounts"]}
    assert kinds["agentia_exemplu"] == "agency"
    assert kinds["festival_exemplu"] == "festival_sponsor"
    assert kinds["creator_exemplu"] == "creator_brand_deal"
    assert kinds["cote_exemplu"] == kinds["pariuri_exemplu"] == "local_brand"


def test_one_account(client):
    r = client.get("/api/account")
    assert r.status_code == 200 and r.json()["account_id"] == "bauturi_exemplu"
    assert client.get("/api/account", params={"account_id": ""}).json()["account_id"] == "bauturi_exemplu"
    r = client.get("/api/account", params={"account_id": "agentia_exemplu"})
    assert r.status_code == 200
    assert r.json() == {"account_id": "agentia_exemplu", "name": "Agenția Exemplu", "customer_kind": "agency",
                        "kind_label": CUSTOMER_KINDS["agency"]["label"],
                        "about": "Agenție care face campanii plătite pentru clienți mari.", "demo": True}


def test_unknown_account_is_404_in_romanian(client):
    r = client.get("/api/account", params={"account_id": "nimeni"})
    assert r.status_code == 404
    assert r.json()["detail"] == "Contul demonstrativ „nimeni” nu există."


def test_accounts_file_replaces_defaults(client, data):
    (data / "accounts.json").write_text(json.dumps({
        "default_account_id": "b",
        "accounts": [{"account_id": "a", "name": "Atelier Exemplu", "customer_kind": "creator_brand_deal",
                      "kind_label": "ignorat", "demo": False},
                     {"account_id": "b", "name": "Brutăria Exemplu", "customer_kind": "local_brand",
                      "about": "Pâine caldă."}]}), encoding="utf-8")
    body = client.get("/api/accounts").json()
    assert body["source"] == "file" and body["problems"] == []
    assert body["default_account_id"] == "b"
    assert [a["account_id"] for a in body["accounts"]] == ["a", "b"]
    first = body["accounts"][0]
    assert first["kind_label"] == CUSTOMER_KINDS["creator_brand_deal"]["label"]  # always from labels.py
    assert first["demo"] is True and first["about"] == ""
    assert client.get("/api/account").json()["name"] == "Brutăria Exemplu"
    assert client.get("/api/account", params={"account_id": "bauturi_exemplu"}).status_code == 404


def test_accounts_file_as_plain_list_defaults_to_first(client, data):
    (data / "accounts.json").write_text(json.dumps([
        {"account_id": "x", "name": "Florăria Exemplu", "customer_kind": "local_brand", "about": "Flori."}]),
        encoding="utf-8")
    body = client.get("/api/accounts").json()
    assert body["source"] == "file" and body["default_account_id"] == "x"


@pytest.mark.parametrize("content, words", [
    ("{not json", "nu e JSON valid"),
    ("[]", "lista de conturi e goală"),
    (json.dumps([{"account_id": "a", "name": "A", "customer_kind": "pirate"}]), "tip de client necunoscut"),
    (json.dumps([{"account_id": "a b", "name": "A", "customer_kind": "agency"}]), "„account_id”"),
    (json.dumps([{"account_id": "a", "customer_kind": "agency"}]), "nu are „name”"),
    (json.dumps([{"account_id": "a", "name": "A", "customer_kind": "agency"},
                 {"account_id": "a", "name": "B", "customer_kind": "agency"}]), "apare de două ori"),
    (json.dumps({"default_account_id": "z", "accounts": [{"account_id": "a", "name": "A",
                                                          "customer_kind": "agency"}]}), "nu e în listă"),
])
def test_broken_accounts_file_falls_back(client, data, content, words):
    (data / "accounts.json").write_text(content, encoding="utf-8")
    body = client.get("/api/accounts").json()
    assert body["source"] == "defaults"
    assert len(body["accounts"]) == 7 and body["default_account_id"] == "bauturi_exemplu"
    assert len(body["problems"]) == 1
    assert body["problems"][0].startswith("Fișierul data/accounts.json nu poate fi folosit")
    assert words in body["problems"][0]
    assert client.get("/api/account").json()["account_id"] == "bauturi_exemplu"
    # the scene list carries the same line, so the team page shows it
    assert body["problems"][0] in client.get("/api/scenes").json()["problems"]


# -------------------------------------------------------------------------------------------------------------- scenes

def _validate_brand(name: str = "Pariuri Exemplu", status: str = "approved", scope: str = "all") -> None:
    from api.commerce import controls
    controls.set_brand(name, status, scope)


NOT_VALIDATED = "Brandul „Pariuri Exemplu” nu e validat în consola casei de discuri."


def test_default_scenes(client):
    _validate_brand()
    body = client.get("/api/scenes").json()
    assert body["note"] == "O scenă fixată redă o rulare salvată din repetiție."
    assert body["source"] == "defaults" and body["problems"] == [] and body["pins_on"] is True
    scenes = _by_id(body)
    assert list(scenes) == ["doza_de_suc", "casa_de_pariuri", "brand_validat", "campanie_mare"]
    for s in body["scenes"]:
        assert {"scene_id", "label", "account_id", "brand_name", "customer_kind", "preloaded_clip", "brief",
                "category", "use", "needs_validated_brand", "expect", "pinned", "pin_key", "ready",
                "problems"} <= set(s)
        assert s["ready"] is True and s["problems"] == []
        assert s["pinned"] is False and s["pin_key"] is None
        assert s["category"] is None
        assert "!" not in s["expect"] and "acum" not in s["expect"]
    a, b, c, d = (scenes[k] for k in scenes)
    assert (a["brand_name"], a["preloaded_clip"], a["brief"]) == ("Băuturi Exemplu", "doza_de_suc.mp4", None)
    # the first stand-in the folder has, in sorted order
    assert (b["brand_name"], b["preloaded_clip"], b["brief"]) == ("Cote Exemplu", "trei_cadre.mp4", DERBY)
    assert (c["brand_name"], c["preloaded_clip"], c["brief"]) == ("Pariuri Exemplu", "trei_cadre.mp4", DERBY)
    assert (d["brand_name"], d["customer_kind"], d["preloaded_clip"], d["brief"]) == (
        "Agenția Exemplu", "agency", "doza_de_suc.mp4", BIG)
    assert a["request"] == {"customer_kind": "local_brand", "preloaded": "doza_de_suc.mp4", "brief": None,
                            "category": None}
    assert b["request"]["preloaded"] == "trei_cadre.mp4"
    # the use the phone pre-fills: only the big campaign has one, and it is never part of the match body
    assert [s["use"] for s in (a, b, c)] == [None, None, None]
    assert d["use"] == {"paid": True, "territory": "worldwide"}
    assert all("use" not in s["request"] for s in (a, b, c, d))
    assert [s["needs_validated_brand"] for s in (a, b, c, d)] == [False, False, True, False]


def test_big_campaign_use_is_above_the_handoff_threshold(client):
    """The scene promises "no instant price": its use is what makes a sale a lead (pricing.handoff_reasons)."""
    from api.commerce import pricing
    d = _by_id(client.get("/api/scenes").json())["campanie_mare"]
    assert pricing.handoff_reasons(d["use"]) == ["Promovare plătită la nivel global"]
    assert pricing.handoff_reasons(None) == []  # without the use the same scene would get a price


def test_brand_validat_needs_the_brand_validated(client, data):
    s = _by_id(client.get("/api/scenes").json())["brand_validat"]
    assert s["ready"] is False and s["problems"] == [NOT_VALIDATED]
    assert not (data / "sales.db").exists()  # the scene list never creates the sales file
    # validated for one song only still counts: the scene's song is picked at run time
    _validate_brand(scope="t-song")
    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["brand_validat"]["ready"] is True and scenes["brand_validat"]["problems"] == []
    assert scenes["casa_de_pariuri"]["ready"] is True  # the other betting scene does not need it
    # case, accents and spaces do not matter; a block for every song wins
    _validate_brand("  pariuri   EXEMPLU ", status="blocked")
    s = _by_id(client.get("/api/scenes").json())["brand_validat"]
    assert s["ready"] is False and s["problems"] == ["Brandul „Pariuri Exemplu” e blocat în consola casei de discuri."]
    _validate_brand("Pariuri Exemplu", status="none")
    _validate_brand("Pariuri Exemplu", status="none", scope="t-song")
    assert _by_id(client.get("/api/scenes").json())["brand_validat"]["problems"] == [NOT_VALIDATED]


def test_scene_use_from_the_file(client, data):
    (data / "scenes.json").write_text(json.dumps({"scenes": [
        {"scene_id": "mare", "label": "Mare", "account_id": "agentia_exemplu", "preloaded_clip": "doza_de_suc",
         "use": {"videos": 8, "platforms": ["tiktok"]}, "expect": "Fără preț pe loc."},
        {"scene_id": "teritoriu", "label": "Teritoriu", "account_id": "agentia_exemplu", "brief": "Ceva",
         "use": {"territory": "marte"}, "expect": "Nimic."},
        {"scene_id": "camp", "label": "Câmp", "account_id": "agentia_exemplu", "brief": "Ceva",
         "use": {"paid": True, "pret": 5}, "expect": "Nimic."},
        {"scene_id": "tip", "label": "Tip", "account_id": "agentia_exemplu", "brief": "Ceva",
         "use": {"paid": "da"}, "expect": "Nimic."},
        {"scene_id": "clipuri", "label": "Clipuri", "account_id": "agentia_exemplu", "brief": "Ceva",
         "use": {"videos": 51}, "expect": "Nimic."},
        {"scene_id": "fara", "label": "Fără", "account_id": "agentia_exemplu", "brief": "Ceva", "use": None,
         "expect": "Nimic."},
    ]}), encoding="utf-8")
    body = client.get("/api/scenes").json()
    assert body["source"] == "file" and body["problems"] == []
    scenes = _by_id(body)
    assert scenes["mare"]["ready"] is True and scenes["mare"]["use"] == {"videos": 8, "platforms": ["tiktok"]}
    assert scenes["fara"]["ready"] is True and scenes["fara"]["use"] is None
    assert scenes["teritoriu"]["problems"] == ["„use” nu e valid. Teritoriu necunoscut: marte."]
    assert scenes["camp"]["problems"] == ["„use” are câmpuri necunoscute: pret."]
    assert scenes["tip"]["problems"] == ["„use.paid” are un tip greșit."]
    assert scenes["clipuri"]["problems"][0].startswith("„use” nu e valid. Numărul de clipuri este între 1 și 5")
    for sid in ("teritoriu", "camp", "tip", "clipuri"):
        assert scenes[sid]["ready"] is False and scenes[sid]["use"] is None
        assert "!" not in scenes[sid]["problems"][0]


def test_pinned_follows_the_match_key(client, data):
    pre = data / "clips" / "preloaded"
    key_a = _pin(data, None, pre / "doza_de_suc.mp4", None)
    # a stand-in clip is never shown to the picker, so its pin has no clip
    key_b = _pin(data, "pariuri  sportive pentru DERBY; cote live", None, None)
    # the brief of (d) over another clip's bytes: a different scenario from (d)
    _pin(data, "Campanie platita internationala", pre / "trei_cadre.mp4", None)
    _validate_brand()
    before = sorted(p.name for p in (data / "pins").iterdir())

    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["doza_de_suc"]["pinned"] is True and scenes["doza_de_suc"]["pin_key"] == key_a
    assert scenes["casa_de_pariuri"]["pin_key"] == key_b
    assert scenes["brand_validat"]["pin_key"] == key_b  # same input as (b): the account is not part of the key
    assert scenes["campanie_mare"]["pinned"] is False and scenes["campanie_mare"]["pin_key"] is None
    assert all(s["ready"] for s in scenes.values())
    assert sorted(p.name for p in (data / "pins").iterdir()) == before  # read-only


def test_pin_on_other_clip_bytes_does_not_count(client, data):
    _pin(data, None, data / "clips" / "preloaded" / "un_singur_cadru.mp4", None)
    assert _by_id(client.get("/api/scenes").json())["doza_de_suc"]["pinned"] is False


def test_pins_off(client, data, monkeypatch):
    _pin(data, None, data / "clips" / "preloaded" / "doza_de_suc.mp4", None)
    monkeypatch.setenv(pins.PINS_ENV, "off")
    body = client.get("/api/scenes").json()
    assert body["pins_on"] is False
    assert not any(s["pinned"] for s in body["scenes"])


def test_missing_clips_make_scenes_not_ready(client, data):
    pre = data / "clips" / "preloaded"
    (pre / "doza_de_suc.mp4").unlink()
    (pre / "trei_cadre.mp4").unlink()
    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["casa_de_pariuri"]["ready"] is True  # falls to the other stand-in
    assert scenes["casa_de_pariuri"]["preloaded_clip"] == "un_singur_cadru.mp4"
    for sid in ("doza_de_suc", "campanie_mare"):
        s = scenes[sid]
        assert s["ready"] is False and s["pinned"] is False
        assert s["problems"] == ["Clipul „doza_de_suc.mp4” nu e în data/clips/preloaded."]
        assert s["preloaded_clip"] == "doza_de_suc.mp4" and s["request"]["preloaded"] is None
    (pre / "un_singur_cadru.mp4").unlink()
    s = _by_id(client.get("/api/scenes").json())["brand_validat"]
    assert s["ready"] is False and s["preloaded_clip"] is None
    assert s["problems"] == ["Nu e niciun clip de rezervă în data/clips/preloaded.", NOT_VALIDATED]


def test_scenes_file_replaces_defaults(client, data):
    pre = data / "clips" / "preloaded"
    key = _pin(data, "Cafea de dimineață", pre / "doza_de_suc.mp4", "coffee")
    (data / "scenes.json").write_text(json.dumps({"scenes": [
        {"scene_id": "cafea", "label": "Cafea", "account_id": "cafeneaua_exemplu", "preloaded_clip": "doza_de_suc",
         "brief": "cafea de dimineata", "category": "coffee", "expect": "Draftul se emite pe loc."},
        {"scene_id": "fantoma", "label": "Fără cont", "account_id": "nimeni", "preloaded_clip": "@stand_in",
         "brief": None, "expect": "Nimic."},
        {"scene_id": "domeniu", "label": "Domeniu greșit", "account_id": "creator_exemplu", "preloaded_clip": None,
         "brief": "Ceva", "category": "pirati", "expect": "Nimic."},
        {"scene_id": "gol", "label": "Gol", "account_id": "creator_exemplu", "expect": "Nimic."},
    ]}), encoding="utf-8")
    body = client.get("/api/scenes").json()
    assert body["source"] == "file" and body["problems"] == []
    scenes = _by_id(body)
    cafea = scenes["cafea"]
    assert cafea["ready"] is True and cafea["pinned"] is True and cafea["pin_key"] == key
    assert cafea["preloaded_clip"] == "doza_de_suc.mp4" and cafea["brand_name"] == "Cafeneaua Exemplu"
    assert cafea["request"] == {"customer_kind": "local_brand", "preloaded": "doza_de_suc.mp4",
                                "brief": "cafea de dimineata", "category": "coffee"}
    ghost = scenes["fantoma"]
    assert ghost["ready"] is False and ghost["brand_name"] is None and ghost["customer_kind"] is None
    assert ghost["problems"] == ["Contul „nimeni” nu există."]
    assert ghost["preloaded_clip"] == "trei_cadre.mp4"
    assert scenes["domeniu"]["ready"] is False
    assert scenes["domeniu"]["problems"] == ["Domeniul „pirati” nu există."]
    assert scenes["domeniu"]["request"]["category"] is None
    assert scenes["gol"]["problems"] == ["Scena nu are nici clip, nici brief."]


def test_scenes_follow_the_accounts_file(client, data):
    (data / "accounts.json").write_text(json.dumps([
        {"account_id": "bauturi_exemplu", "name": "Sucuri Exemplu", "customer_kind": "festival_sponsor"}]),
        encoding="utf-8")
    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["doza_de_suc"]["brand_name"] == "Sucuri Exemplu"
    assert scenes["doza_de_suc"]["customer_kind"] == "festival_sponsor"
    assert scenes["casa_de_pariuri"]["ready"] is False  # cote_exemplu is not in the file


@pytest.mark.parametrize("content, words", [
    ("nu e json", "nu e JSON valid"),
    (json.dumps({"scenes": []}), "lista de scene e goală"),
    (json.dumps([{"scene_id": "x", "account_id": "bauturi_exemplu", "expect": "E."}]), "nu are „label”"),
    (json.dumps([{"scene_id": "x", "label": "X", "account_id": "bauturi_exemplu", "expect": "E."},
                 {"scene_id": "x", "label": "Y", "account_id": "bauturi_exemplu", "expect": "E."}]),
     "apare de două ori"),
    (json.dumps([{"scene_id": "x", "label": "X", "account_id": "bauturi_exemplu", "brief": 3, "expect": "E."}]),
     "trebuie să fie text"),
    (json.dumps([{"scene_id": "x", "label": "X", "account_id": "bauturi_exemplu", "brief": "B", "expect": "E.",
                  "use": ["paid"]}]),
     "„use” trebuie să fie un obiect"),
    (json.dumps([{"scene_id": "x", "label": "X", "account_id": "bauturi_exemplu", "brief": "B", "expect": "E.",
                  "needs_validated_brand": "da"}]),
     "trebuie să fie true sau false"),
])
def test_broken_scenes_file_falls_back(client, data, content, words):
    (data / "scenes.json").write_text(content, encoding="utf-8")
    body = client.get("/api/scenes").json()
    assert body["source"] == "defaults"
    assert [s["scene_id"] for s in body["scenes"]] == [s["scene_id"] for s in accounts.DEFAULT_SCENES]
    assert len(body["problems"]) == 1
    assert body["problems"][0].startswith("Fișierul data/scenes.json nu poate fi folosit")
    assert words in body["problems"][0]
