"""One phone-API session to the vehicle radio, over BLE or a UART."""

from __future__ import annotations

import json
import logging
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import settings
from .names import long_name, short_name
from .nodes import format_node, local_position

logger = logging.getLogger(__name__)


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class RadioSession:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._iface: Any = None
        self._link = ""
        self._address = ""
        self._error = ""
        self._lines: deque[str] = deque(maxlen=400)
        self._logging = False
        self._log_path: Path | None = None
        self._log_handle: Any = None

    def state_path(self) -> Path:
        return settings.data_dir / "mesh.json"

    def connect(self, link: str, address: str) -> None:
        if link not in {"ble", "serial"}:
            raise ValueError("link must be ble or serial")
        self.disconnect()
        iface = self._open(link, address)
        with self._lock:
            self._iface = iface
            self._link = link
            self._address = address
            self._error = ""
        self._listen()
        self._remember(link, address)
        self._append("LINK", f"connected via {link} {address or 'any'}")

    def disconnect(self) -> None:
        self._unlisten()
        with self._lock:
            iface = self._iface
            self._iface = None
            self._link = ""
            self._address = ""
        if iface is not None:
            try:
                iface.close()
            except Exception:
                logger.exception("closing radio session")
            self._append("LINK", "disconnected")

    def status(self) -> dict[str, Any]:
        with self._lock:
            iface = self._iface
            link = self._link
            address = self._address
            error = self._error
            logging_on = self._logging
            log_path = str(self._log_path) if self._log_path else ""
        connected = iface is not None
        firmware = ""
        battery = None
        node_name = ""
        if connected:
            metadata = getattr(iface, "metadata", None)
            firmware = getattr(metadata, "firmware_version", "") or ""
            nodes = self.nodes()
            self_node = next((node for node in nodes if node.get("isSelf")), None)
            if self_node:
                battery = self_node.get("battery")
                node_name = self_node.get("longName") or ""
        return {
            "connected": connected,
            "link": link,
            "address": address,
            "error": error,
            "firmware": firmware,
            "battery": battery,
            "longName": node_name,
            "logging": logging_on,
            "logPath": log_path,
            "pin": settings.ble_pin,
        }

    def nodes(self) -> list[dict[str, Any]]:
        iface = self._require()
        raw = getattr(iface, "nodes", None) or {}
        my_info = getattr(iface, "myInfo", None)
        my_num = getattr(my_info, "my_node_num", None)
        rows = [format_node(node_id, node, my_num) for node_id, node in raw.items()]
        rows.sort(key=lambda row: (not row["isSelf"], row["longName"].lower(), row["id"]))
        return rows

    def position(self) -> dict[str, Any] | None:
        return local_position(self.nodes())

    def set_name(self, ssid: str) -> dict[str, str]:
        iface = self._require()
        full = long_name(ssid)
        short = short_name(ssid)
        iface.localNode.setOwner(full, short)
        self._append("NAME", f"set long name to {full}")
        return {"longName": full, "shortName": short, "ssid": ssid}

    def reboot(self) -> None:
        iface = self._require()
        self._append("LINK", "reboot requested")
        iface.localNode.reboot()

    def scan_ble(self) -> list[dict[str, str]]:
        from meshtastic.ble_interface import BLEInterface

        devices = BLEInterface.scan()
        return [{"address": device.address, "name": device.name or ""} for device in devices]

    def serial_ports(self) -> list[str]:
        from serial.tools import list_ports

        return [port.device for port in list_ports.comports()]

    def start_log(self) -> str:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        log_dir = settings.data_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = log_dir / f"mesh-{stamp}.log"
        handle = path.open("a", encoding="utf-8")
        with self._lock:
            if self._log_handle is not None:
                self._log_handle.close()
            self._log_path = path
            self._log_handle = handle
            self._logging = True
        self._append("LOG", f"recording {path.name}")
        return str(path)

    def stop_log(self) -> None:
        with self._lock:
            self._logging = False
            handle = self._log_handle
            self._log_handle = None
        if handle is not None:
            handle.close()
        self._append("LOG", "recording stopped")

    def recent_log(self) -> list[str]:
        with self._lock:
            return list(self._lines)

    def log_text(self) -> str:
        with self._lock:
            path = self._log_path
        if path is None or not path.exists():
            return ""
        return path.read_text(encoding="utf-8")

    def restore(self) -> None:
        path = self.state_path()
        if not path.exists():
            return
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.connect(saved.get("link") or "ble", saved.get("address") or "")
        except Exception as exc:
            logger.warning("saved radio session did not reconnect: %s", exc)
            with self._lock:
                self._error = str(exc)

    def _require(self) -> Any:
        with self._lock:
            iface = self._iface
        if iface is None:
            raise RuntimeError("radio is not connected")
        return iface

    def _open(self, link: str, address: str) -> Any:
        if link == "ble":
            from meshtastic.ble_interface import BLEInterface

            return BLEInterface(address or None)
        from meshtastic.serial_interface import SerialInterface

        return SerialInterface(devPath=address or settings.serial_port)

    def _listen(self) -> None:
        from pubsub import pub

        pub.subscribe(self._on_log, "meshtastic.log.line")
        pub.subscribe(self._on_receive, "meshtastic.receive")

    def _unlisten(self) -> None:
        try:
            from pubsub import pub

            pub.unsubscribe(self._on_log, "meshtastic.log.line")
            pub.unsubscribe(self._on_receive, "meshtastic.receive")
        except Exception:
            logger.debug("log subscriptions were not active")

    def _on_log(self, line: str = "", **_kwargs: Any) -> None:
        text = str(line).rstrip()
        if text:
            self._append("FW", text)

    def _on_receive(self, packet: dict | None = None, **_kwargs: Any) -> None:
        if not packet:
            return
        decoded = packet.get("decoded") or {}
        port = decoded.get("portnum") or "packet"
        sender = packet.get("fromId") or packet.get("from") or "?"
        self._append("RX", f"{port} from {sender}")

    def _append(self, kind: str, text: str) -> None:
        line = f"{_utc_stamp()} {kind} {text}"
        with self._lock:
            self._lines.append(line)
            handle = self._log_handle if self._logging else None
        if handle is not None:
            handle.write(line + "\n")
            handle.flush()

    def _remember(self, link: str, address: str) -> None:
        try:
            settings.data_dir.mkdir(parents=True, exist_ok=True)
            self.state_path().write_text(
                json.dumps({"link": link, "address": address}),
                encoding="utf-8",
            )
        except OSError:
            logger.warning("could not save radio connection settings")


session = RadioSession()
