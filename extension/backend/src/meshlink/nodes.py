"""Plain-dict views of a Meshtastic node database."""

from __future__ import annotations

import time
from typing import Any


def _deg(position: dict[str, Any], key: str) -> float | None:
    if position.get(key) is not None:
        return float(position[key])
    scaled = position.get(f"{key}I")
    if scaled is None:
        return None
    return float(scaled) / 1e7


def format_node(node_id: str, node: dict[str, Any], my_node_num: int | None) -> dict[str, Any]:
    user = node.get("user") or {}
    position = node.get("position") or {}
    metrics = node.get("deviceMetrics") or {}
    num = node.get("num")
    return {
        "id": user.get("id") or node_id,
        "num": num,
        "longName": user.get("longName") or "",
        "shortName": user.get("shortName") or "",
        "hwModel": user.get("hwModel") or "",
        "lastHeard": node.get("lastHeard"),
        "snr": node.get("snr"),
        "battery": metrics.get("batteryLevel"),
        "latitude": _deg(position, "latitude"),
        "longitude": _deg(position, "longitude"),
        "altitude": position.get("altitude"),
        "positionTime": position.get("time") or None,
        "locationSource": position.get("locationSource"),
        "isSelf": my_node_num is not None and num == my_node_num,
    }


def local_position(nodes: list[dict[str, Any]], now: float | None = None) -> dict[str, Any] | None:
    self_node = next((node for node in nodes if node.get("isSelf")), None)
    if self_node is None:
        return None
    stamp = self_node.get("positionTime")
    age = None
    if stamp:
        age = max(0, int((now if now is not None else time.time()) - int(stamp)))
    return {
        "latitude": self_node.get("latitude"),
        "longitude": self_node.get("longitude"),
        "altitude": self_node.get("altitude"),
        "positionTime": stamp,
        "ageSeconds": age,
        "locationSource": self_node.get("locationSource"),
        "longName": self_node.get("longName") or "",
    }
