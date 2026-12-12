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
    # the song every test pin points at: its first credited artist is the betting scenes' artist
    (d / "songs" / "s-x").mkdir(parents=True)
    (d / "songs" / "s-x" / "analysis.json").write_text(json.dumps({"song_id": "s-x", "title": "Piesa X",
                                                                    "artist": "Artist Probă x Alt Artist"}),
                                                        encoding="utf-8")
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
    assert names == ["Băuturi Exemplu", "Pariuri Exemplu", "Festival Exemplu"]
    abouts = {a["account_id"]: a["about"] for a in body["accounts"]}
    assert abouts == {"bauturi_exemplu": "Băuturi răcoritoare", "pariuri_exemplu": "Casă de pariuri sportive",
                      "festival_exemplu": "Festival de muzică"}
    for a in body["accounts"]:
        assert set(a) == {"account_id", "name", "customer_kind", "kind_label", "about", "demo"}
        assert a["customer_kind"] in CUSTOMER_KINDS
        assert a["kind_label"] == CUSTOMER_KINDS[a["customer_kind"]]["label"]
        assert a["demo"] is True and a["about"] and "!" not in a["about"]
        assert "valid" not in a["about"] and "demonstrativ" not in a["about"]
    kinds = {a["account_id"]: a["customer_kind"] for a in body["accounts"]}
    assert kinds == {"bauturi_exemplu": "local_brand", "pariuri_exemplu": "local_brand",
                     "festival_exemplu": "festival_sponsor"}


def test_one_account(client):
    r = client.get("/api/account")
    assert r.status_code == 200 and r.json()["account_id"] == "bauturi_exemplu"
    assert client.get("/api/account", params={"account_id": ""}).json()["account_id"] == "bauturi_exemplu"
    r = client.get("/api/account", params={"account_id": "festival_exemplu"})
    assert r.status_code == 200
    assert r.json() == {"account_id": "festival_exemplu", "name": "Festival Exemplu",
                        "customer_kind": "festival_sponsor",
                        "kind_label": CUSTOMER_KINDS["festival_sponsor"]["label"],
                        "about": "Festival de muzică", "demo": True}
    for removed in ("agentia_exemplu", "cote_exemplu", "creator_exemplu", "cafeneaua_exemplu"):
        assert client.get("/api/account", params={"account_id": removed}).status_code == 404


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
    assert len(body["accounts"]) == 3 and body["default_account_id"] == "bauturi_exemplu"
    assert len(body["problems"]) == 1
    assert body["problems"][0].startswith("Fișierul data/accounts.json nu poate fi folosit")
    assert words in body["problems"][0]
    assert client.get("/api/account").json()["account_id"] == "bauturi_exemplu"
    # the scene list carries the same line, so the team page shows it
    assert body["problems"][0] in client.get("/api/scenes").json()["problems"]


# -------------------------------------------------------------------------------------------------------------- scenes

def _brand_row(status: str = "approved", artist: str = "Artist Probă", account_id: str = "pariuri_exemplu") -> None:
    from api.commerce import controls
    controls.set_brand_row(account_id, "Pariuri Exemplu", artist, status, by="label")


def _remove_row(artist: str = "Artist Probă") -> None:
    from api.commerce import controls
    controls.set_brand_row("pariuri_exemplu", "Pariuri Exemplu", artist, "none", by="label")


DERBY_PIN = "pariuri  sportive pentru DERBY; cote live"  # the betting scenes' brief, as the pin key reads it
SECOND_NOT_YET = "Devine gata după prima cerere, aprobată cu „Aprobă și validează brandul”."


def test_default_scenes(client, data):
    _pin(data, None, data / "clips" / "preloaded" / "doza_de_suc.mp4", None)
    _pin(data, DERBY_PIN, None, None)
    body = client.get("/api/scenes").json()
    assert body["note"] == "O scenă fixată redă o rulare salvată din repetiție."
    assert body["source"] == "defaults" and body["problems"] == [] and body["pins_on"] is True
    scenes = _by_id(body)
    assert list(scenes) == ["doza_de_suc", "pariuri_prima_cerere", "pariuri_a_doua_cerere", "campanie_mare"]
    for s in body["scenes"]:
        assert {"scene_id", "label", "account_id", "brand_name", "customer_kind", "preloaded_clip", "brief",
                "category", "use", "needs_validated_brand", "needs_no_brand_entry", "after", "brand_artist",
                "expect", "pinned", "pin_key", "ready", "problems"} <= set(s)
        assert s["category"] is None
        assert "!" not in s["expect"] and "acum" not in s["expect"]
    a, b, c, d = (scenes[k] for k in scenes)
    assert (a["brand_name"], a["preloaded_clip"], a["brief"]) == ("Băuturi Exemplu", "doza_de_suc.mp4", None)
    # the first stand-in the folder has, in sorted order
    assert (b["label"], b["brand_name"], b["preloaded_clip"], b["brief"]) == (
        "Casă de pariuri, prima cerere", "Pariuri Exemplu", "trei_cadre.mp4", DERBY)
    assert (c["label"], c["brand_name"], c["preloaded_clip"], c["brief"]) == (
        "Casă de pariuri, a doua cerere", "Pariuri Exemplu", "trei_cadre.mp4", DERBY)
    assert b["request"] == c["request"] and c["after"] == "pariuri_prima_cerere" and b["after"] is None
    assert b["brand_artist"] == c["brand_artist"] == "Artist Probă"  # first credited artist of the pin's song
    assert b["expect"] == "Cererea așteaptă acordul artistului. Aprob-o din consolă cu „Aprobă și validează brandul”."
    assert c["expect"] == "Cererea trece pe loc: brandul Pariuri Exemplu e validat pentru piesele lui Artist Probă."
    assert (d["brand_name"], d["customer_kind"], d["preloaded_clip"], d["brief"]) == (
        "Festival Exemplu", "festival_sponsor", "doza_de_suc.mp4", BIG)
    assert a["request"] == {"customer_kind": "local_brand", "preloaded": "doza_de_suc.mp4", "brief": None,
                            "category": None}
    # the use the phone pre-fills: only the big campaign has one, and it is never part of the match body
    assert [s["use"] for s in (a, b, c)] == [None, None, None]
    assert d["use"] == {"paid": True, "territory": "worldwide"}
    assert all("use" not in s["request"] for s in (a, b, c, d))
    assert [s["needs_no_brand_entry"] for s in (a, b, c, d)] == [False, True, False, False]
    assert [s["needs_validated_brand"] for s in (a, b, c, d)] == [False, False, True, False]
    # with no brand row: the first request is ready, the second waits for it
    assert [s["ready"] for s in (a, b, c, d)] == [True, True, False, True]
    assert c["problems"] == [SECOND_NOT_YET]


def test_big_campaign_use_is_above_the_handoff_threshold(client):
    """The scene promises "no instant price": its use is what makes a sale a lead (the hand-off policy)."""
    from api.commerce import pricing
    d = _by_id(client.get("/api/scenes").json())["campanie_mare"]
    assert pricing.handoff_reasons(d["use"]) == ["Folosire în toată lumea"]
    assert pricing.handoff_reasons(None) == []  # without the use the same scene would get a price


def test_betting_scenes_follow_the_brand_row(client, data):
    _pin(data, DERBY_PIN, None, None)
    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["pariuri_prima_cerere"]["ready"] is True
    assert not (data / "sales.db").exists()  # the scene list never creates the sales file
    # the first request approved with "remember the brand": the second becomes ready, the first does not
    _brand_row("approved")
    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["pariuri_a_doua_cerere"]["ready"] is True and scenes["pariuri_a_doua_cerere"]["problems"] == []
    first = scenes["pariuri_prima_cerere"]
    assert first["ready"] is False and first["problems"] == [
        "Brandul Pariuri Exemplu e deja validat pentru piesele lui Artist Probă: prima cerere nu va mai aștepta. "
        "Scoate-l din „Branduri validate și blocate”."]
    # blocked: the first request would be refused, the second too
    _brand_row("blocked")
    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["pariuri_prima_cerere"]["problems"] == [
        "Brandul Pariuri Exemplu e blocat pentru piesele lui Artist Probă: prima cerere va fi refuzată. "
        "Scoate-l din „Branduri validate și blocate”."]
    assert scenes["pariuri_a_doua_cerere"]["ready"] is False
    # a row for another artist, or for another account, does not count
    _remove_row()
    _brand_row("approved", artist="Alt Artist Probă")
    _brand_row("approved", account_id="festival_exemplu")
    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["pariuri_prima_cerere"]["ready"] is True
    assert scenes["pariuri_a_doua_cerere"]["problems"] == [SECOND_NOT_YET]


def test_betting_scenes_without_a_saved_run_name_no_artist(client, data):
    scenes = _by_id(client.get("/api/scenes").json())
    for sid in ("pariuri_prima_cerere", "pariuri_a_doua_cerere"):
        assert scenes[sid]["ready"] is False and scenes[sid]["brand_artist"] is None
        assert scenes[sid]["problems"] == [accounts.NO_ARTIST]
    assert scenes[sid]["expect"].endswith("pentru piesele lui artistul piesei.")


def test_scene_flags_and_artist_from_the_file(client, data):
    """The lead's scenes file: flags left out take the defaults of the scene ids; old ids do not crash."""
    (data / "scenes.json").write_text(json.dumps({"scenes": [
        {"scene_id": "pariuri_prima_cerere", "label": "Prima", "account_id": "pariuri_exemplu",
         "preloaded_clip": "@stand_in", "brief": DERBY, "brand_artist": "Ana Probă", "expect": "Așteaptă."},
        {"scene_id": "pariuri_a_doua_cerere", "label": "A doua", "account_id": "pariuri_exemplu",
         "preloaded_clip": "@stand_in", "brief": DERBY, "brand_artist": "Ana Probă", "expect": "Trece."},
        {"scene_id": "fara_flag", "label": "Fără", "account_id": "pariuri_exemplu", "brief": DERBY,
         "needs_no_brand_entry": False, "expect": "Nimic."},
        {"scene_id": "casa_de_pariuri", "label": "Vechi", "account_id": "cote_exemplu", "brief": DERBY,
         "needs_no_brand_entry": True, "expect": "Vechi."},
        {"scene_id": "brand_validat", "label": "Vechi 2", "account_id": "pariuri_exemplu", "brief": DERBY,
         "needs_validated_brand": True, "expect": "Vechi."},
    ]}), encoding="utf-8")
    body = client.get("/api/scenes").json()
    assert body["source"] == "file" and body["problems"] == []
    scenes = _by_id(body)
    first, second = scenes["pariuri_prima_cerere"], scenes["pariuri_a_doua_cerere"]
    assert first["needs_no_brand_entry"] is True and second["needs_validated_brand"] is True
    assert second["after"] == "pariuri_prima_cerere" and first["brand_artist"] == "Ana Probă"
    assert first["ready"] is True and second["problems"] == [SECOND_NOT_YET]
    assert scenes["fara_flag"]["needs_no_brand_entry"] is False and scenes["fara_flag"]["ready"] is True
    assert scenes["casa_de_pariuri"]["problems"] == ["Contul „cote_exemplu” nu există."]  # a removed account
    assert scenes["brand_validat"]["problems"] == [accounts.NO_ARTIST]  # no pin, no brand_artist: no crash
    _brand_row("approved", artist="ana proba")
    assert _by_id(client.get("/api/scenes").json())["pariuri_a_doua_cerere"]["ready"] is True


def test_scene_use_from_the_file(client, data):
    (data / "scenes.json").write_text(json.dumps({"scenes": [
        {"scene_id": "mare", "label": "Mare", "account_id": "festival_exemplu", "preloaded_clip": "doza_de_suc",
         "use": {"videos": 8, "platforms": ["tiktok"]}, "expect": "Fără preț pe loc."},
        {"scene_id": "teritoriu", "label": "Teritoriu", "account_id": "festival_exemplu", "brief": "Ceva",
         "use": {"territory": "marte"}, "expect": "Nimic."},
        {"scene_id": "camp", "label": "Câmp", "account_id": "festival_exemplu", "brief": "Ceva",
         "use": {"paid": True, "pret": 5}, "expect": "Nimic."},
        {"scene_id": "tip", "label": "Tip", "account_id": "festival_exemplu", "brief": "Ceva",
         "use": {"paid": "da"}, "expect": "Nimic."},
        {"scene_id": "clipuri", "label": "Clipuri", "account_id": "festival_exemplu", "brief": "Ceva",
         "use": {"videos": 51}, "expect": "Nimic."},
        {"scene_id": "fara", "label": "Fără", "account_id": "festival_exemplu", "brief": "Ceva", "use": None,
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
    _brand_row("approved")
    before = sorted(p.name for p in (data / "pins").iterdir())

    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["doza_de_suc"]["pinned"] is True and scenes["doza_de_suc"]["pin_key"] == key_a
    assert scenes["pariuri_prima_cerere"]["pin_key"] == key_b
    assert scenes["pariuri_a_doua_cerere"]["pin_key"] == key_b  # the same input: one pin
    assert scenes["campanie_mare"]["pinned"] is False and scenes["campanie_mare"]["pin_key"] is None
    assert scenes["pariuri_a_doua_cerere"]["ready"] and scenes["doza_de_suc"]["ready"]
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
    _pin(data, DERBY_PIN, None, None)
    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["pariuri_prima_cerere"]["ready"] is True  # falls to the other stand-in
    assert scenes["pariuri_prima_cerere"]["preloaded_clip"] == "un_singur_cadru.mp4"
    for sid in ("doza_de_suc", "campanie_mare"):
        s = scenes[sid]
        assert s["ready"] is False and s["pinned"] is False
        assert s["problems"] == ["Clipul „doza_de_suc.mp4” nu e în data/clips/preloaded."]
        assert s["preloaded_clip"] == "doza_de_suc.mp4" and s["request"]["preloaded"] is None
    (pre / "un_singur_cadru.mp4").unlink()
    s = _by_id(client.get("/api/scenes").json())["pariuri_prima_cerere"]
    assert s["ready"] is False and s["preloaded_clip"] is None
    assert s["problems"] == ["Nu e niciun clip de rezervă în data/clips/preloaded.", accounts.NO_ARTIST]


def test_scenes_file_replaces_defaults(client, data):
    pre = data / "clips" / "preloaded"
    key = _pin(data, "Cafea de dimineață", pre / "doza_de_suc.mp4", "coffee")
    (data / "scenes.json").write_text(json.dumps({"scenes": [
        {"scene_id": "cafea", "label": "Cafea", "account_id": "bauturi_exemplu", "preloaded_clip": "doza_de_suc",
         "brief": "cafea de dimineata", "category": "coffee", "expect": "Draftul se emite pe loc."},
        {"scene_id": "fantoma", "label": "Fără cont", "account_id": "nimeni", "preloaded_clip": "@stand_in",
         "brief": None, "expect": "Nimic."},
        {"scene_id": "domeniu", "label": "Domeniu greșit", "account_id": "festival_exemplu", "preloaded_clip": None,
         "brief": "Ceva", "category": "pirati", "expect": "Nimic."},
        {"scene_id": "gol", "label": "Gol", "account_id": "festival_exemplu", "expect": "Nimic."},
    ]}), encoding="utf-8")
    body = client.get("/api/scenes").json()
    assert body["source"] == "file" and body["problems"] == []
    scenes = _by_id(body)
    cafea = scenes["cafea"]
    assert cafea["ready"] is True and cafea["pinned"] is True and cafea["pin_key"] == key
    assert cafea["preloaded_clip"] == "doza_de_suc.mp4" and cafea["brand_name"] == "Băuturi Exemplu"
    assert cafea["request"] == {"customer_kind": "local_brand", "preloaded": "doza_de_suc.mp4",
                                "brief": "cafea de dimineata", "category": "coffee"}
    ghost = scenes["fantoma"]
    assert ghost["ready"] is False and ghost["brand_name"] is None and ghost["customer_kind"] is None
    assert ghost["problems"] == ["Contul „nimeni” nu există."]
    assert ghost["preloaded_clip"] == "trei_cadre.mp4"
    assert scenes["domeniu"]["ready"] is False
    assert scenes["domeniu"]["problems"] == ["Categoria „pirati” nu există."]
    assert scenes["domeniu"]["request"]["category"] is None
    assert scenes["gol"]["problems"] == ["Scena nu are nici clip, nici brief."]


def test_scenes_follow_the_accounts_file(client, data):
    (data / "accounts.json").write_text(json.dumps([
        {"account_id": "bauturi_exemplu", "name": "Sucuri Exemplu", "customer_kind": "festival_sponsor"}]),
        encoding="utf-8")
    scenes = _by_id(client.get("/api/scenes").json())
    assert scenes["doza_de_suc"]["brand_name"] == "Sucuri Exemplu"
    assert scenes["doza_de_suc"]["customer_kind"] == "festival_sponsor"
    assert scenes["pariuri_prima_cerere"]["ready"] is False  # pariuri_exemplu is not in the file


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
