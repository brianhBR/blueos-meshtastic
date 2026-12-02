"""HTTP API for the mesh page."""

from __future__ import annotations

import asyncio
import base64
import json
import logging

from robyn import Request, Response, Robyn

from .hotspot import hotspot_ssid
from .radio import session

logger = logging.getLogger(__name__)

SERVICE_METADATA = {
    "name": "Mesh",
    "description": "Vehicle Meshtastic radio",
    "icon": "mdi-radio-tower",
    "company": "Blue Robotics",
    "version": "0.1.0",
    "webpage": "/",
    "api": "/docs",
    "new_page": True,
}


def _json(status_code: int, payload: dict | list) -> Response:
    return Response(
        status_code=status_code,
        description=json.dumps(payload),
        headers={"Content-Type": "application/json"},
    )


def _body(request: Request) -> dict:
    raw = request.body
    if not raw:
        return {}
    if isinstance(raw, bytes):
        raw = raw.decode()
    return json.loads(raw)


def register_routes(app: Robyn) -> None:
    @app.get("/register_service")
    async def register_service(request):
        return json.dumps(SERVICE_METADATA)

    @app.get("/api/v1/health")
    async def health(request):
        return _json(200, {"ok": True})

    @app.get("/api/v1/status")
    async def status(request):
        return _json(200, session.status())

    @app.get("/api/v1/hotspot")
    async def hotspot(request):
        return _json(200, {"ssid": await hotspot_ssid()})

    @app.get("/api/v1/serial-ports")
    async def serial_ports(request):
        try:
            ports = await asyncio.to_thread(session.serial_ports)
        except Exception as exc:
            return _json(200, {"ports": [], "error": str(exc)})
        return _json(200, {"ports": ports})

    @app.post("/api/v1/scan")
    async def scan(request):
        try:
            devices = await asyncio.to_thread(session.scan_ble)
        except Exception as exc:
            return _json(502, {"error": str(exc), "devices": []})
        return _json(200, {"devices": devices})

    @app.post("/api/v1/connect")
    async def connect(request):
        body = _body(request)
        link = body.get("link") or "ble"
        address = body.get("address") or ""
        try:
            await asyncio.to_thread(session.connect, link, address)
        except Exception as exc:
            logger.exception("connect failed")
            return _json(502, {**session.status(), "error": str(exc)})
        return _json(200, session.status())

    @app.post("/api/v1/disconnect")
    async def disconnect(request):
        await asyncio.to_thread(session.disconnect)
        return _json(200, session.status())

    @app.get("/api/v1/nodes")
    async def nodes(request):
        try:
            rows = await asyncio.to_thread(session.nodes)
        except RuntimeError as exc:
            return _json(409, {"error": str(exc), "nodes": []})
        return _json(200, {"nodes": rows})

    @app.get("/api/v1/position")
    async def position(request):
        try:
            fix = await asyncio.to_thread(session.position)
        except RuntimeError as exc:
            return _json(409, {"error": str(exc)})
        return _json(200, {"position": fix})

    @app.post("/api/v1/name")
    async def match_name(request):
        ssid = await hotspot_ssid()
        try:
            result = await asyncio.to_thread(session.set_name, ssid)
        except (RuntimeError, ValueError) as exc:
            return _json(409, {"error": str(exc)})
        return _json(200, result)

    @app.get("/api/v1/paired")
    async def paired(request):
        try:
            devices = await asyncio.to_thread(session.paired)
        except Exception as exc:
            return _json(200, {"devices": [], "error": str(exc)})
        return _json(200, {"devices": devices})

    @app.post("/api/v1/unpair")
    async def unpair(request):
        body = _body(request)
        try:
            await asyncio.to_thread(session.unpair, body.get("address") or "")
        except RuntimeError as exc:
            return _json(409, {"error": str(exc)})
        return _json(200, {"ok": True})

    @app.post("/api/v1/firmware")
    async def firmware(request):
        body = _body(request)
        try:
            blob = base64.b64decode(body.get("data") or "", validate=True)
            await asyncio.to_thread(session.start_firmware, blob, body.get("name") or "")
        except (ValueError, RuntimeError) as exc:
            return _json(400, {"error": str(exc)})
        return _json(202, {"ok": True})

    @app.post("/api/v1/reboot")
    async def reboot(request):
        try:
            await asyncio.to_thread(session.reboot)
        except RuntimeError as exc:
            return _json(409, {"error": str(exc)})
        return _json(200, {"ok": True})

    @app.post("/api/v1/log/start")
    async def log_start(request):
        path = await asyncio.to_thread(session.start_log)
        return _json(200, {"path": path})

    @app.post("/api/v1/log/stop")
    async def log_stop(request):
        await asyncio.to_thread(session.stop_log)
        return _json(200, {"ok": True})

    @app.get("/api/v1/log")
    async def log_recent(request):
        return _json(200, {"lines": session.recent_log(), "logging": session.status()["logging"]})

    @app.get("/api/v1/log/download")
    async def log_download(request):
        text = await asyncio.to_thread(session.log_text)
        return Response(
            status_code=200,
            description=text,
            headers={"Content-Type": "text/plain; charset=utf-8"},
        )
