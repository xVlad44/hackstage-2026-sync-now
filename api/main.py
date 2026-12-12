"""SYNC NOW HTTP server: `uvicorn api.main:app`.

Includes the media router (clips, match, render jobs, /media) and, when it imports, the commerce router
(/api/quote, /api/sales, /api/catalogue, /api/summary, /licence/{id}). Serves web/dist at / with an index.html
fallback for client routes such as /console.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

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
for _name in ("routes_account", "routes_insights", "routes_detect"):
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
