"""SYNC NOW HTTP server: `uvicorn api.main:app`.

Includes the media router (clips, match, render jobs, /media) and, when it imports, the commerce router
(/api/quote, /api/sales, /api/catalogue, /api/summary, /licence/{id}). Serves web/dist at / with an index.html
fallback for client routes such as /console.

Access key (off unless $SYNC_NOW_ACCESS_KEY is set): when the server is reachable from outside the laptop, only
the public page of a draft licence stays open; everything else needs the key once, as `?k=<key>`.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
from urllib.parse import urlencode

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse

from common.paths import REPO_ROOT

load_dotenv(REPO_ROOT / ".env", override=False)

from api.jobs import SeatUnavailable  # noqa: E402
from api.routes_media import router as media_router  # noqa: E402

RESERVED_PREFIXES = ("api", "media", "licence")


def web_dist() -> Path:
    """The built web app: $SYNC_NOW_WEB_DIST if set, otherwise <repo>/web/dist."""
    return Path(os.environ.get("SYNC_NOW_WEB_DIST") or REPO_ROOT / "web" / "dist")


app = FastAPI(title="SYNC NOW", version="0.1.0")
app.state.web_dist = web_dist
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- Access key -------------------------------------------------------------------------------------------------
# The demo runs on one laptop: every render and every model call is paid for by that machine and its owner's
# account, and the consoles can change rules and decide requests. Once the server has a public address (a tunnel)
# a stranger with the link must get no further than the page a QR code points to.

ACCESS_KEY_ENV = "SYNC_NOW_ACCESS_KEY"
ACCESS_COOKIE = "sn_access"
# What a QR code on a draft opens: the licence page, its status poll and its QR image. Read-only, no cost.
OPEN_PREFIXES = ("/licence/", "/api/licences/", "/fonts/")  # /fonts/: the licence page's fonts (web/dist/fonts)
# A tunnel or a proxy always adds one of these; the laptop's own browser sends none.
FORWARD_HEADERS = ("cf-connecting-ip", "cf-ray", "x-forwarded-for", "forwarded")
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}

ACCESS_DENIED_PAGE = """<!doctype html>
<html lang="ro">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SYNC NOW</title>
<style>
:root{color-scheme:light dark}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#fbfaf8;color:#121212;
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:34ch;padding:24px}
h1{font-size:22px;line-height:1.2;margin:0 0 8px}
p{margin:0}
@media (prefers-color-scheme:dark){body{background:#121212;color:#fbfaf8}}
</style>
</head>
<body>
<main>
<h1>Pagina e deschisă doar echipei SYNC NOW</h1>
<p>Scanează codul de la masa SYNC NOW ca să încerci aplicația.</p>
</main>
</body>
</html>
"""


def access_key() -> str:
    """The demo's access key. Empty (the default): the gate is off and every route is open, as before."""
    return (os.environ.get(ACCESS_KEY_ENV) or "").strip()


def _access_token(key: str) -> str:
    """What the cookie holds: a digest of the key, so the key itself is never stored in a browser."""
    return hashlib.sha256(f"sync-now-access:{key}".encode()).hexdigest()


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def _is_this_laptop(request: Request) -> bool:
    """The laptop's own browser: a loopback client with no forwarding header. A tunnel also connects from
    loopback, which is why the headers are checked too."""
    host = request.client.host if request.client else ""
    return host in LOOPBACK_HOSTS and not any(h in request.headers for h in FORWARD_HEADERS)


@app.middleware("http")
async def access_gate(request: Request, call_next):
    key = access_key()
    path = request.url.path
    if not key or _is_this_laptop(request) or path.startswith(OPEN_PREFIXES):
        return await call_next(request)
    token = _access_token(key)
    if _same(request.cookies.get(ACCESS_COOKIE, ""), token):
        return await call_next(request)
    given = request.query_params.get("k")
    if given is not None and request.method in ("GET", "HEAD") and _same(given, key):
        # The key opens the door once: set the cookie and drop the key from the address.
        rest = [(k, v) for k, v in request.query_params.multi_items() if k != "k"]
        response = RedirectResponse(path + (f"?{urlencode(rest)}" if rest else ""), status_code=303)
        https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        response.set_cookie(ACCESS_COOKIE, token, max_age=3 * 24 * 3600, httponly=True, samesite="lax", secure=https)
        return response
    if path.startswith(("/api/", "/media/")):
        return JSONResponse(
            status_code=403,
            content={"error": "access_key_required", "message": "Pagina e deschisă doar echipei SYNC NOW."},
        )
    return HTMLResponse(ACCESS_DENIED_PAGE, status_code=403)


@app.exception_handler(SeatUnavailable)
async def seat_unavailable(_: Request, exc: SeatUnavailable) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={
            "error": "seat_unavailable",
            "seat": exc.seat,
            "detail": exc.detail,
            "message": f"{exc.seat} is not ready yet or failed: {exc.detail}",
        },
    )


app.include_router(media_router)

try:
    from api.routes_commerce import router as commerce_router

    app.include_router(commerce_router)
    app.state.commerce = {"ok": True, "error": None}
except Exception as exc:  # noqa: BLE001 - the commerce half is written in parallel; report it in /api/health
    app.state.commerce = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

# Routers added on 12 Dec, each written by its own builder: a half that fails to import is reported, not fatal.
app.state.extras = {}
for _name in ("routes_account", "routes_insights", "routes_detect", "routes_assist"):
    try:
        _mod = __import__(f"api.{_name}", fromlist=["router"])
        app.include_router(_mod.router)
        app.state.extras[_name] = {"ok": True, "error": None}
    except Exception as exc:  # noqa: BLE001 - same rule as the commerce half above
        app.state.extras[_name] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


@app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def spa(full_path: str):
    """web/dist files, index.html for client routes. Never answers for /api, /media or /licence."""
    first = full_path.split("/", 1)[0]
    if first in RESERVED_PREFIXES:
        raise HTTPException(404, "not found")
    dist = web_dist().resolve()
    index = dist / "index.html"
    if not index.is_file():
        return PlainTextResponse(
            "SYNC NOW API is running. The web app is not built yet: run `pnpm build` in web/ "
            "(or use the Vite dev server on http://localhost:5173). Health: /api/health\n"
        )
    if full_path:
        target = (dist / full_path).resolve()
        if target.is_relative_to(dist) and target.is_file():
            return FileResponse(target)
        if "." in Path(full_path).name and not full_path.endswith(".html"):
            raise HTTPException(404, "not found")  # a missing asset, not a client route
    return FileResponse(index, headers={"Cache-Control": "no-cache"})
