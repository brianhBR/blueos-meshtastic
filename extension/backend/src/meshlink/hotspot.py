"""Read the vehicle hotspot name from BlueOS wifi-manager."""

from __future__ import annotations

import socket
from typing import Any

import httpx

from .config import settings


def _strings(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        text = value.strip()
        if text:
            found.append(text)
    elif isinstance(value, dict):
        for key in ("ssid", "hotspot_ssid", "name"):
            if key in value:
                found.extend(_strings(value[key]))
        for child in value.values():
            if isinstance(child, (dict, list)):
                found.extend(_strings(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_strings(child))
    return found


def pick_ssid(payload: Any, hostname: str) -> str:
    names = _strings(payload)
    doris = next((name for name in names if name.upper().startswith("DORIS")), "")
    if doris:
        return doris
    if names:
        return names[0]
    return hostname


async def hotspot_ssid() -> str:
    hostname = socket.gethostname()
    url = f"{settings.blueos_address.rstrip('/')}:{settings.wifi_port}/v1.0/hotspot_credentials"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(url)
            response.raise_for_status()
            payload = response.json()
    except (httpx.HTTPError, ValueError):
        return hostname
    return pick_ssid(payload, hostname)
