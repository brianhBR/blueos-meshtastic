"""Bluetooth firmware update for the RAK4631.

The running firmware accepts a one-byte start on the legacy DFU control
characteristic and reboots into the Adafruit bootloader. The bootloader then
takes the application image from a Meshtastic ``*-ota.zip`` package.
"""

import asyncio
import io
import json
import logging
import struct
import time
import zipfile
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

DFU_SERVICE = "00001530-1212-efde-1523-785feabcd123"
MESH_SERVICE = "6ba1b218-15a8-461f-9fa8-5dcae273eafd"
DFU_CONTROL = "00001531-1212-efde-1523-785feabcd123"
DFU_PACKET = "00001532-1212-efde-1523-785feabcd123"
APPLICATION = 4
START_DFU = 1
INITIALIZE_DFU = 2
RECEIVE_FIRMWARE = 3
VALIDATE_FIRMWARE = 4
ACTIVATE_AND_RESET = 5
RECEIPTS_EVERY = 10
RESPONSE = 16
RECEIPT = 17
SUCCESS = 1


def load_package(blob: bytes, filename: str) -> tuple[bytes, bytes]:
    _check_filename(filename)
    if blob[:4] == b"UF2\n":
        raise ValueError("This is a UF2 file. Bluetooth update needs the rak4631 -ota.zip package.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile as exc:
        raise ValueError("The firmware file is not a zip package.") from exc
    with archive:
        try:
            manifest = json.loads(archive.read("manifest.json"))
        except KeyError as exc:
            raise ValueError("The zip has no manifest.json. Bluetooth update needs the rak4631 -ota.zip package.") from exc
        except json.JSONDecodeError as exc:
            raise ValueError("The firmware manifest is not valid.") from exc
        body = manifest.get("manifest") or {}
        section = body.get("application")
        if not isinstance(section, dict):
            raise ValueError("The package has no application image.")
        extra = sorted(set(body) - {"application", "dfu_version"})
        if extra:
            raise ValueError(f"The package also updates {', '.join(extra)}. Refusing it.")
        try:
            init_packet = archive.read(section["dat_file"])
            firmware = archive.read(section["bin_file"])
        except KeyError as exc:
            raise ValueError("The package is missing the application image.") from exc
    if not init_packet or not firmware:
        raise ValueError("The application image is empty.")
    return init_packet, firmware


def _check_filename(filename: str) -> None:
    name = filename.lower().strip()
    if name.endswith(".uf2") or name.endswith(".hex"):
        raise ValueError("Bluetooth update needs the rak4631 -ota.zip package, not a UF2 or hex file.")
    if not name.endswith(".zip"):
        raise ValueError("Bluetooth update needs the rak4631 -ota.zip package.")
    if "rak4631" not in name:
        raise ValueError("The file name has to contain rak4631. A different board uses a different image.")


async def run_update(
    address: str,
    init_packet: bytes,
    firmware: bytes,
    progress: Callable[[int], None],
    note: Callable[[str], None] | None = None,
) -> None:
    from bleak import BleakClient, BleakScanner

    from .agent import forget_device

    def say(text: str) -> None:
        logger.info(text)
        if note:
            note(text)

    say("dropping the saved bond so the bootloader can connect")
    await forget_device(address)
    say("waiting for the bootloader")
    device = await _wait_for_bootloader(address, BleakScanner, say)
    progress(0)

    notes: asyncio.Queue[bytes] = asyncio.Queue()

    def _on_notify(_characteristic: Any, data: bytearray) -> None:
        notes.put_nowait(bytes(data))

    client = BleakClient(device, timeout=40)
    await client.connect()
    try:
        packet_size = max(20, int(getattr(client, "mtu_size", 23) or 23) - 3)
        await client.start_notify(DFU_CONTROL, _on_notify)
        await _start(client, notes, len(firmware))
        await _init(client, notes, init_packet, packet_size)
        await _firmware(client, notes, firmware, packet_size, progress)
        await client.write_gatt_char(DFU_CONTROL, bytes([VALIDATE_FIRMWARE]), response=True)
        await _response(notes, VALIDATE_FIRMWARE, 60)
        try:
            await client.write_gatt_char(DFU_CONTROL, bytes([ACTIVATE_AND_RESET]), response=True)
        except Exception:
            logger.info("radio reset to start the new firmware")
    finally:
        try:
            await client.disconnect()
        except Exception:
            logger.debug("bootloader link already closed")


async def _wait_for_bootloader(address: str, scanner: Any, note: Callable[[str], None] | None = None) -> Any:
    wanted = address.upper()
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        try:
            found = await asyncio.wait_for(scanner.discover(timeout=4.0, return_adv=True), timeout=8)
        except asyncio.TimeoutError:
            continue
        for device, adv in found.values():
            if device.address.upper() != wanted:
                continue
            uuids = {str(item).lower() for item in (getattr(adv, "service_uuids", None) or [])}
            name = (device.name or "").upper()
            # BlueZ can keep the application's service list after the reboot. The bootloader name is the reliable signal.
            if name in {"ADADFU", "DFUTARG"} or name.endswith("DFU"):
                logger.info("bootloader %s name=%r", device.address, device.name)
                return device
            # The running radio also advertises the DFU service. The bootloader does not advertise the phone API.
            if MESH_SERVICE in uuids:
                if note:
                    note("radio is still running the application")
                continue
            if DFU_SERVICE not in uuids:
                continue
            logger.info("bootloader %s name=%r", device.address, device.name)
            return device
        await asyncio.sleep(1)
    raise TimeoutError(f"{address} did not advertise the bootloader.")


async def _start(client: Any, notes: asyncio.Queue[bytes], size: int) -> None:
    await client.write_gatt_char(DFU_CONTROL, bytes([START_DFU, APPLICATION]), response=True)
    await client.write_gatt_char(DFU_PACKET, struct.pack("<III", 0, 0, size), response=False)
    await _response(notes, START_DFU, 60)


async def _init(client: Any, notes: asyncio.Queue[bytes], init_packet: bytes, packet_size: int) -> None:
    await client.write_gatt_char(DFU_CONTROL, bytes([INITIALIZE_DFU, 0]), response=True)
    await _packets(client, init_packet, packet_size)
    await client.write_gatt_char(DFU_CONTROL, bytes([INITIALIZE_DFU, 1]), response=True)
    await _response(notes, INITIALIZE_DFU, 60)
    await client.write_gatt_char(DFU_CONTROL, bytes([8]) + struct.pack("<H", RECEIPTS_EVERY), response=True)


async def _firmware(
    client: Any,
    notes: asyncio.Queue[bytes],
    firmware: bytes,
    packet_size: int,
    progress: Callable[[int], None],
) -> None:
    await client.write_gatt_char(DFU_CONTROL, bytes([RECEIVE_FIRMWARE]), response=True)
    sent = 0
    total = len(firmware)
    for offset in range(0, total, packet_size):
        if sent and sent % RECEIPTS_EVERY == 0:
            await _receipt(notes, 30)
        await client.write_gatt_char(DFU_PACKET, firmware[offset : offset + packet_size], response=False)
        sent += 1
        progress(min(99, sent * packet_size * 100 // total))
    await _response(notes, RECEIVE_FIRMWARE, 60)


async def _packets(client: Any, blob: bytes, packet_size: int) -> None:
    for offset in range(0, len(blob), packet_size):
        await client.write_gatt_char(DFU_PACKET, blob[offset : offset + packet_size], response=False)


async def _response(notes: asyncio.Queue[bytes], opcode: int, timeout: float) -> None:
    data = await _next(notes, timeout, lambda item: len(item) >= 3 and item[0] == RESPONSE and item[1] == opcode)
    if data[2] != SUCCESS:
        raise RuntimeError(f"bootloader rejected command {opcode} with code {data[2]}")


async def _receipt(notes: asyncio.Queue[bytes], timeout: float) -> None:
    await _next(notes, timeout, lambda item: len(item) >= 1 and item[0] == RECEIPT)


async def _next(notes: asyncio.Queue[bytes], timeout: float, match: Callable[[bytes], bool]) -> bytes:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("bootloader stopped answering")
        data = await asyncio.wait_for(notes.get(), remaining)
        if match(data):
            return data
