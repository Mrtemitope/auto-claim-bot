"""HTTP control plane for the dashboard (mode + status)."""

from __future__ import annotations

import json
import os

from aiohttp import web
from loguru import logger

from .commands import request_portal_refresh
from .mode_manager import get_mode, set_mode
from .runtime_status import read_status, tail_logs


def _authorized(request: web.Request) -> bool:
    token = os.getenv("CONTROL_API_TOKEN", "").strip()
    if not token:
        return True
    header = request.headers.get("Authorization", "")
    if header == f"Bearer {token}":
        return True
    return request.headers.get("X-Control-Token", "") == token


@web.middleware
async def cors_middleware(request: web.Request, handler):
    if request.method == "OPTIONS":
        resp = web.Response(status=204)
    else:
        resp = await handler(request)
    resp.headers["Access-Control-Allow-Origin"] = os.getenv("CONTROL_CORS_ORIGIN", "*")
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-Control-Token"
    return resp


async def health(_request: web.Request) -> web.Response:
    return web.json_response({"ok": True})


async def status(_request: web.Request) -> web.Response:
    data = read_status()
    data["recent_logs"] = tail_logs(50)
    data["mode"] = get_mode()
    return web.json_response(data)


async def mode_get(_request: web.Request) -> web.Response:
    return web.json_response({"mode": get_mode()})


async def mode_post(request: web.Request) -> web.Response:
    if not _authorized(request):
        return web.json_response({"error": "unauthorized"}, status=401)
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return web.json_response({"error": "invalid json"}, status=400)
    mode = str(body.get("mode") or "").strip().lower()
    try:
        set_mode(mode)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)
    return web.json_response({"mode": get_mode()})


async def refresh_post(request: web.Request) -> web.Response:
    """Queue a portal refresh for the worker's next safe loop boundary."""
    if not _authorized(request):
        return web.json_response({"error": "unauthorized"}, status=401)
    payload = request_portal_refresh()
    return web.json_response({"accepted": True, **payload}, status=202)


async def start_control_server() -> web.AppRunner:
    port = int(os.getenv("CONTROL_PORT", "8765"))
    app = web.Application(middlewares=[cors_middleware])
    app.router.add_get("/health", health)
    app.router.add_get("/api/status", status)
    app.router.add_get("/api/mode", mode_get)
    app.router.add_post("/api/mode", mode_post)
    app.router.add_post("/api/refresh", refresh_post)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info(f"Dashboard control API listening on http://0.0.0.0:{port}")
    return runner
