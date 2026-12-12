"""The access key (api/main.py): off by default; when set, only the public page of a draft licence is open to a
visitor from outside the laptop, and everything else needs the key once."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

KEY = "cheie-de-proba-42"


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("SYNC_NOW_LLM", "off")
    monkeypatch.delenv("SYNC_NOW_ACCESS_KEY", raising=False)
    from api.main import app as the_app

    return the_app


def outside(app) -> TestClient:
    """A visitor who is not on the laptop (the test client's host is not a loopback address)."""
    return TestClient(app, follow_redirects=False)


def test_gate_is_off_without_a_key(app):
    assert outside(app).get("/api/health").status_code == 200


def test_outside_visitor_needs_the_key(app, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_ACCESS_KEY", KEY)
    c = outside(app)
    r = c.get("/api/health")
    assert r.status_code == 403
    assert r.json()["error"] == "access_key_required"
    page = c.get("/console")
    assert page.status_code == 403
    assert "echipei SYNC NOW" in page.text and "demo" not in page.text.lower()
    assert c.put("/api/rules", json={"categories": {"alcohol": "auto"}}).status_code == 403
    assert c.get("/?k=alta-cheie").status_code == 403


def test_licence_page_stays_open(app, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_ACCESS_KEY", KEY)
    c = outside(app)
    # No such draft: the answers come from the routes themselves, not from the gate.
    assert c.get("/licence/SN-0000-0000").status_code != 403
    assert c.get("/api/licences/SN-0000-0000/status").status_code != 403
    assert c.get("/fonts/syne-latin-wght-normal.woff2").status_code != 403  # the page's fonts


def test_fonts_are_served_from_the_built_web_app(app, monkeypatch, tmp_path):
    dist = tmp_path / "dist"
    (dist / "fonts").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (dist / "fonts" / "syne-latin-wght-normal.woff2").write_bytes(b"wOF2-test")
    monkeypatch.setenv("SYNC_NOW_WEB_DIST", str(dist))
    monkeypatch.setenv("SYNC_NOW_ACCESS_KEY", KEY)
    r = outside(app).get("/fonts/syne-latin-wght-normal.woff2")
    assert r.status_code == 200 and r.content == b"wOF2-test"
    assert outside(app).get("/fonts/nu-exista.woff2").status_code == 404


def test_key_opens_once_and_leaves_the_address(app, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_ACCESS_KEY", KEY)
    c = outside(app)
    r = c.get(f"/?scene=doza_de_suc&k={KEY}")
    assert r.status_code == 303
    assert r.headers["location"] == "/?scene=doza_de_suc"
    cookie = r.cookies.get("sn_access")
    assert cookie and KEY not in cookie
    assert "httponly" in r.headers["set-cookie"].lower()
    assert c.get("/api/health").status_code == 200  # the client keeps the cookie
    # The key only opens with GET: a write that carries it in the address is still refused without the cookie.
    fresh = outside(app)
    assert fresh.put(f"/api/rules?k={KEY}", json={"categories": {}}).status_code == 403


def test_the_laptop_itself_needs_no_key(app, monkeypatch):
    monkeypatch.setenv("SYNC_NOW_ACCESS_KEY", KEY)
    local = TestClient(app, client=("127.0.0.1", 50000), follow_redirects=False)
    assert local.get("/api/health").status_code == 200
    # The tunnel also connects from loopback, but it always says who the visitor is.
    assert local.get("/api/health", headers={"cf-connecting-ip": "203.0.113.7"}).status_code == 403
    assert local.get("/api/health", headers={"x-forwarded-for": "203.0.113.7"}).status_code == 403
