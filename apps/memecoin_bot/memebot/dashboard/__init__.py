"""FastAPI dashboard: GET /api/state every second; POST pause/resume/kill.

Binds to 127.0.0.1 by default. If you expose it beyond your machine, set
MEMEBOT_DASHBOARD_TOKEN: every API call then needs ?token=... or an X-Token header.
"""

from __future__ import annotations

import hmac
import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

STATIC = Path(__file__).parent / "static"


def create_app(engine, now=time.time) -> FastAPI:
    app = FastAPI(title="memebot", docs_url=None, redoc_url=None)
    token = os.environ.get("MEMEBOT_DASHBOARD_TOKEN", "")

    def check(request: Request) -> None:
        if not token:
            return
        given = request.headers.get("x-token") or request.query_params.get("token") or ""
        if not hmac.compare_digest(given, token):
            raise HTTPException(status_code=401, detail="bad or missing token")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/state")
    def state(request: Request):
        check(request)
        return JSONResponse(engine.snapshot(now()))

    @app.post("/api/pause")
    def pause(request: Request):
        check(request)
        engine.pause("from dashboard", now())
        return {"ok": True}

    @app.post("/api/resume")
    def resume(request: Request):
        check(request)
        if engine.risk.killed:
            raise HTTPException(status_code=409, detail="kill switch is on; restart the bot to trade again")
        engine.resume(now())
        return {"ok": True}

    @app.post("/api/kill")
    def kill(request: Request):
        check(request)
        engine.kill(now())
        return {"ok": True}

    return app
