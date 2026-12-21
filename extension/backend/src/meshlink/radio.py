"""One phone-API session to the vehicle radio, over BLE or a UART."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import settings
from .names import long_name, short_name
from .nodes import format_node, local_position

logger = logging.getLogger(__name__)

# BlueZ's discovery filter drops this 128-bit UUID, so match it from the advertisement.
MESH_SERVICE = "6ba1b218-15a8-461f-9fa8-5dcae273eafd"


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
        self._scan_lock = threading.Lock()
        self._ble_loop: Any = None
        self._reconnect_gen = 0
        self._update_running = False
        self._update: dict[str, Any] | None = None

    def state_path(self) -> Path:
        return settings.data_dir / "mesh.json"

    def connect(self, link: str, address: str) -> None:
        self._reject_during_update()
        if link not in {"ble", "serial"}:
            raise ValueError("link must be ble or serial")
        self.disconnect(cancel_reconnect=False)
        try:
            iface = self._open(link, address)
        except Exception as exc:
            if link == "ble" and address and _stale_link(exc):
                self._append("LINK", f"dropping stale bluetooth link to {address}")
                _drop_link(address)
                time.sleep(2)
                try:
                    iface = self._open(link, address)
                except Exception as retry_exc:
                    exc = retry_exc
                    iface = None
            else:
                iface = None
            if iface is None:
                logger.warning("connect failed: %s", exc)
                self._append("LINK", f"connect failed: {exc}")
                with self._lock:
                    self._error = str(exc)
                raise exc
        with self._lock:
            self._iface = iface
            self._link = link
            self._address = address
            self._error = ""
            self._update = None
        self._listen()
        self._remember(link, address)
        self._append("LINK", f"connected via {link} {address or 'any'}")

    def disconnect(self, cancel_reconnect: bool = True) -> None:
        if cancel_reconnect:
            self._reconnect_gen += 1
        self._unlisten()
        with self._lock:
            iface = self._iface
            self._iface = None
            self._link = ""
            self._address = ""
        if iface is not None:
            closer = threading.Thread(target=_close_iface, args=(iface,), name="mesh-close", daemon=True)
            closer.start()
            closer.join(timeout=5)
            if closer.is_alive():
                logger.warning("radio session close did not finish")
            self._append("LINK", "disconnected")

    def status(self) -> dict[str, Any]:
        with self._lock:
            iface = self._iface
            link = self._link
            address = self._address
            error = self._error
            logging_on = self._logging
            log_path = str(self._log_path) if self._log_path else ""
            update = self._update
        connected = iface is not None
        firmware = ""
        voltage = None
        node_name = ""
        if connected:
            metadata = getattr(iface, "metadata", None)
            firmware = getattr(metadata, "firmware_version", "") or ""
            nodes = self.nodes()
            self_node = next((node for node in nodes if node.get("isSelf")), None)
            if self_node:
                voltage = self_node.get("voltage")
                node_name = self_node.get("longName") or ""
        return {
            "connected": connected,
            "link": link,
            "address": address,
            "error": error,
            "firmware": firmware,
            "voltage": voltage,
            "longName": node_name,
            "logging": logging_on,
            "logPath": log_path,
            "pin": settings.ble_pin,
            "update": update,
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
        self._reject_during_update()
        iface = self._require()
        full = long_name(ssid)
        short = short_name(ssid)
        iface.localNode.setOwner(full, short)
        self._append("NAME", f"set long name to {full}, short name to {short}")
        # The advertised name is read at boot. Reboot after the owner write has been sent.
        time.sleep(1)
        self._reboot_and_drop(iface)
        return {"longName": full, "shortName": short, "ssid": ssid}

    def reboot(self) -> None:
        self._reject_during_update()
        iface = self._require()
        self._append("LINK", "reboot requested")
        self._reboot_and_drop(iface)

    def _reboot_and_drop(self, iface: Any) -> None:
        try:
            iface.localNode.reboot(5)
        except Exception:
            logger.exception("reboot request failed")
        self.disconnect(cancel_reconnect=False)
        self._schedule_reconnect()

    def _saved_link(self) -> tuple[str, str] | None:
        path = self.state_path()
        if not path.exists():
            return None
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        link = saved.get("link") or ""
        if link not in {"ble", "serial"}:
            return None
        return link, saved.get("address") or ""

    def _schedule_reconnect(self) -> None:
        saved = self._saved_link()
        if saved is None:
            return
        link, address = saved
        self._reconnect_gen += 1
        generation = self._reconnect_gen

        def attempt() -> None:
            for wait in (12, 10, 10):
                time.sleep(wait)
                if generation != self._reconnect_gen:
                    return
                with self._lock:
                    if self._iface is not None:
                        return
                try:
                    self.connect(link, address)
                    self._append("LINK", "reconnected")
                    return
                except Exception as exc:
                    logger.warning("reconnect failed: %s", exc)
                    self._append("LINK", f"reconnect failed: {exc}")

        threading.Thread(target=attempt, name="mesh-reconnect", daemon=True).start()

    def paired(self) -> list[dict[str, Any]]:
        from .agent import bluez_devices

        if self._ble_loop is None:
            self._ble_loop = _BleLoop()
        known = self._ble_loop.run(bluez_devices(), timeout=15)
        return paired_radios(known)

    def unpair(self, address: str = "") -> None:
        self._reject_during_update()
        target = address or self._address
        if not target:
            saved = self._saved_link()
            target = saved[1] if saved else ""
        if not target:
            raise RuntimeError("no radio address to unpair")
        self.disconnect(cancel_reconnect=True)
        if self._ble_loop is None:
            self._ble_loop = _BleLoop()
        from .agent import forget_device

        self._ble_loop.run(forget_device(target), timeout=20)
        self._append("LINK", f"unpaired {target}")

    def start_firmware(self, blob: bytes, filename: str) -> None:
        from .dfu import load_package, run_update

        self._reject_during_update()
        with self._lock:
            link = self._link
            address = self._address
        if link != "ble" or not address:
            raise RuntimeError("firmware update needs a bluetooth connection")
        init_packet, firmware = load_package(blob, filename)
        self._update_running = True
        self._set_update("rebooting", 0, "enabling update indications")

        def note(text: str) -> None:
            self._set_update("rebooting", 0, text)
            self._append("FW", text)

        def attempt() -> None:
            from .dfu import DFU_CONTROL

            try:
                self._append("FW", f"firmware update started for {address}")
                iface = self._require()
                note("enabling update indications")
                iface.client.start_notify(DFU_CONTROL, lambda *_args: None)
                note("asking the radio to reboot into the bootloader")
                try:
                    # The radio resets on this write, so the acknowledgement often never arrives.
                    iface.client.async_await(
                        iface.client.bleak_client.write_gatt_char(DFU_CONTROL, bytearray([1]), response=True),
                        timeout=8,
                    )
                except Exception as exc:
                    if _trigger_refused(exc):
                        raise RuntimeError("the radio refused to enter the bootloader. The update was not started.") from exc
                    logger.info("dfu trigger returned: %s", exc or type(exc).__name__)
                # The reboot write can leave the phone-API client stuck, so do not wait on it.
                self.disconnect(cancel_reconnect=True)
                _drop_link(address)
                if self._ble_loop is None:
                    self._ble_loop = _BleLoop()
                self._ble_loop.run(
                    run_update(
                        address,
                        init_packet,
                        firmware,
                        lambda percent: self._set_update("uploading", percent, ""),
                        note,
                    ),
                    timeout=1800,
                )
                self._set_update("done", 100, "")
                self._append("FW", "firmware update finished")
            except Exception as exc:
                logger.exception("firmware update failed")
                self._set_update("failed", 0, str(exc))
                self._append("FW", f"firmware update failed: {exc}")
                with self._lock:
                    self._error = str(exc)
            finally:
                self._update_running = False
                self._schedule_reconnect()

        threading.Thread(target=attempt, name="mesh-dfu", daemon=True).start()

    def _reject_during_update(self) -> None:
        if self._update_running:
            raise RuntimeError("a firmware update is running")

    def _set_update(self, phase: str, percent: int, detail: str) -> None:
        with self._lock:
            self._update = {"phase": phase, "percent": percent, "detail": detail}

    def scan_ble(self) -> list[dict[str, Any]]:
        mesh, others = self._discover()
        rows = [_device_row(device, True, name, rssi) for device, name, rssi in mesh]
        self._append("SCAN", f"heard {len(mesh) + len(others)} bluetooth devices, {len(mesh)} meshtastic")
        for row in rows:
            self._append("SCAN", f"{row['address']} {row['name'] or 'unnamed'} rssi={row['rssi']}")
        return rows

    def _discover(self) -> tuple[list[Any], list[Any]]:
        from bleak import BleakScanner

        async def _scan() -> Any:
            from .agent import bluez_devices, ensure_agent

            try:
                await ensure_agent(settings.ble_pin)
            except Exception as exc:
                logger.warning("bluetooth agent was not registered: %s", exc)
            try:
                await _power_adapter()
            except RuntimeError:
                raise
            except Exception as exc:
                logger.warning("could not power the bluetooth adapter: %s", exc)
            found = await BleakScanner.discover(timeout=8.0, return_adv=True)
            try:
                known = await bluez_devices()
            except Exception as exc:
                logger.warning("could not read bluetooth devices: %s", exc)
                known = {}
            return found, known

        with self._scan_lock:
            if self._ble_loop is None:
                self._ble_loop = _BleLoop()
            found, known = self._ble_loop.run(_scan(), timeout=25)
        return _classify(found, known)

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

            def scan() -> list[Any]:
                mesh, _others = self._discover()
                return [device for device, _name, _rssi in mesh]

            def find_device(self: Any, address: str | None = None) -> Any:
                devices = BLEInterface.scan()
                if address:
                    wanted = address.lower()
                    devices = [
                        device
                        for device in devices
                        if wanted in ((getattr(device, "name", None) or "").lower(), device.address.lower())
                    ]
                if not devices:
                    raise BLEInterface.BLEError(
                        f"No Meshtastic radio with address '{address or 'any'}' was heard.",
                        BLEInterface.BLEError.DEVICE_NOT_FOUND,
                    )
                if len(devices) > 1:
                    exact = [device for device in devices if address and device.address.lower() == address.lower()]
                    if len(exact) == 1:
                        return exact[0]
                    raise BLEInterface.BLEError(
                        "More than one radio was heard. Pick an address.",
                        BLEInterface.BLEError.MULTIPLE_DEVICES,
                    )
                return devices[0]

            BLEInterface.scan = staticmethod(scan)
            BLEInterface.find_device = find_device
            BLEInterface.connect = _connect_and_pair
            return BLEInterface(address or None, timeout=45)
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

    def _on_log(self, line: str = "", interface: Any = None, **_kwargs: Any) -> None:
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


def is_meshtastic(service_uuids: Any) -> bool:
    return MESH_SERVICE in {str(item).lower() for item in service_uuids or []}


def paired_radios(known: dict[str, dict]) -> list[dict[str, Any]]:
    rows = []
    for address, info in known.items():
        if not info.get("paired"):
            continue
        name = info.get("name") or ""
        if not is_meshtastic(info.get("uuids")) and not _radio_name(name):
            continue
        rows.append(
            {
                "address": address,
                "name": name,
                "connected": bool(info.get("connected")),
            }
        )
    rows.sort(key=lambda row: (row["name"].lower(), row["address"]))
    return rows


def _radio_name(name: str) -> bool:
    text = name.upper()
    return text.startswith("DORIS") or text.startswith("DORI") or text.startswith("MESHTASTIC")


def _device_row(device: Any, meshtastic: bool, name: str = "", rssi: Any = None) -> dict[str, Any]:
    return {
        "address": device.address,
        "name": name or device.name or "",
        "meshtastic": meshtastic,
        "rssi": rssi,
    }


class _Heard:
    def __init__(self, address: str, name: str) -> None:
        self.address = address
        self.name = name


def _classify(found: Any, known: dict[str, dict]) -> tuple[list[tuple[Any, str, Any]], list[tuple[Any, str, Any]]]:
    mesh: list[tuple[Any, str, Any]] = []
    others: list[tuple[Any, str, Any]] = []
    seen: set[str] = set()
    for device, adv in found.values():
        info = known.get(device.address.upper(), {})
        uuids = list(getattr(adv, "service_uuids", None) or [])
        uuids.extend(info.get("uuids") or [])
        name = device.name or getattr(adv, "local_name", None) or info.get("name") or ""
        rssi = getattr(adv, "rssi", None)
        if rssi is None:
            rssi = info.get("rssi")
        logger.info("heard %s name=%r rssi=%s uuids=%s", device.address, name, rssi, uuids)
        seen.add(device.address.upper())
        row = (device, name, rssi)
        if is_meshtastic(uuids):
            mesh.append(row)
        else:
            others.append(row)
    for address, info in known.items():
        if address in seen:
            continue
        name = info.get("name") or ""
        rssi = info.get("rssi")
        logger.info("heard %s name=%r rssi=%s uuids=%s", address, name, rssi, info.get("uuids"))
        row = (_Heard(address, name), name, rssi)
        if is_meshtastic(info.get("uuids")):
            mesh.append(row)
        else:
            others.append(row)
    return mesh, others


def _connect_and_pair(self: Any, address: str | None = None) -> Any:
    from meshtastic.ble_interface import BLEClient

    # A bonded radio that is already connected stops advertising, so a scan never sees it.
    target = _existing_ble_device(address) if address else None
    if target is None:
        device = self.find_device(address)
        target = _existing_ble_device(device.address) or device.address
        label = device.address
    else:
        label = target.address
        logger.info("connecting to bonded radio %s", label)
    client = BLEClient(target, disconnected_callback=lambda _: self.close(), timeout=30)
    try:
        client.async_await(client.bleak_client.connect(), timeout=20)
        if _device_is_paired(label):
            logger.info("already bonded to %s", label)
        else:
            logger.info("pairing %s", label)
            client.async_await(client.bleak_client.pair(), timeout=25)
            if session._ble_loop is not None:
                from .agent import trust_device

                session._ble_loop.run(trust_device(label), timeout=10)
        logger.info("bluetooth link is up for %s", label)
        return client
    except Exception as exc:
        message = str(exc) or type(exc).__name__
        logger.warning("bluetooth connect did not complete: %s", message)
        try:
            client.async_await(client.bleak_client.disconnect(), timeout=8)
        except Exception:
            _drop_link(label)
        raise self.BLEError(message) from exc


def _existing_ble_device(address: str | None) -> Any | None:
    if not address:
        return None
    if session._ble_loop is None:
        session._ble_loop = _BleLoop()

    async def _lookup() -> Any | None:
        import asyncio

        from bleak.backends.device import BLEDevice

        from .agent import bluez_devices, disconnect_device, ensure_agent
        from .config import settings

        try:
            await ensure_agent(settings.ble_pin)
        except Exception as exc:
            logger.warning("bluetooth agent was not registered: %s", exc)
        info = (await bluez_devices()).get(address.upper())
        path = info.get("path") if info else ""
        if not path:
            return None
        if info.get("connected"):
            logger.info("dropping stale bluetooth link to %s", address)
            await disconnect_device(address)
            await asyncio.sleep(2)
        name = info.get("name") or address
        return BLEDevice(
            address.upper(),
            name,
            {"path": path, "props": {"Adapter": path.rsplit("/", 1)[0], "Alias": name, "Address": address.upper()}},
        )

    try:
        return session._ble_loop.run(_lookup(), timeout=15)
    except Exception as exc:
        logger.warning("could not use the saved bluetooth device: %s", exc)
        return None


def _close_iface(iface: Any) -> None:
    try:
        iface.close()
    except Exception:
        logger.exception("closing radio session")


def _drop_link(address: str) -> None:
    if session._ble_loop is None:
        session._ble_loop = _BleLoop()

    async def _go() -> None:
        from .agent import disconnect_device

        await disconnect_device(address)

    try:
        session._ble_loop.run(_go(), timeout=15)
    except Exception as exc:
        logger.warning("could not drop bluetooth link to %s: %s", address, exc)


def _stale_link(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(phrase in text for phrase in ("writing ble", "not found", "disconnected", "timed out", "timeout"))


def _trigger_refused(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(
        phrase in text
        for phrase in ("cccd", "protocol", "not permitted", "not authorized", "insufficient", "improperly configured")
    )


def _device_is_paired(address: str) -> bool:
    loop = session._ble_loop
    if loop is None:
        return False

    async def _check() -> bool:
        from .agent import bluez_devices

        info = (await bluez_devices()).get(address.upper(), {})
        return bool(info.get("paired"))

    try:
        return bool(loop.run(_check(), timeout=10))
    except Exception as exc:
        logger.warning("could not read bond for %s: %s", address, exc)
        return False


class _BleLoop:
    """One living loop. Closing it between scans drops BlueZ's bus monitor."""

    def __init__(self) -> None:
        import asyncio

        self._asyncio = asyncio
        self.loop = asyncio.new_event_loop()
        ready = threading.Event()
        thread = threading.Thread(target=self._run, args=(ready,), name="ble-scan", daemon=True)
        thread.start()
        ready.wait()

    def _run(self, ready: threading.Event) -> None:
        self._asyncio.set_event_loop(self.loop)
        self.loop.call_soon(ready.set)
        self.loop.run_forever()

    def run(self, coro: Any, timeout: float) -> Any:
        future = self._asyncio.run_coroutine_threadsafe(coro, self.loop)
        return future.result(timeout)


async def _power_adapter() -> None:
    from dbus_fast import Variant
    from dbus_fast.aio import MessageBus
    from dbus_fast.constants import BusType

    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        root = await bus.introspect("org.bluez", "/")
        manager = bus.get_proxy_object("org.bluez", "/", root).get_interface("org.freedesktop.DBus.ObjectManager")
        objects = await manager.call_get_managed_objects()
        adapters = [path for path, ifaces in objects.items() if "org.bluez.Adapter1" in ifaces]
        if not adapters:
            raise RuntimeError("No Bluetooth adapter on this Pi")
        for path in adapters:
            intro = await bus.introspect("org.bluez", path)
            props = bus.get_proxy_object("org.bluez", path, intro).get_interface("org.freedesktop.DBus.Properties")
            await props.call_set("org.bluez.Adapter1", "Powered", Variant("b", True))
    finally:
        bus.disconnect()


session = RadioSession()
