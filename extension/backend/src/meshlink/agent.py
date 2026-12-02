"""BlueZ agent that types the radio's fixed pairing PIN."""

import logging

from dbus_fast.service import ServiceInterface, method

logger = logging.getLogger(__name__)

_bus = None
_registered = False


class FixedPinAgent(ServiceInterface):
    def __init__(self, pin: str) -> None:
        super().__init__("org.bluez.Agent1")
        self._pin = pin

    @method()
    def Release(self) -> None:
        logger.info("bluetooth agent released")

    @method()
    def RequestPinCode(self, device: "o") -> "s":
        logger.info("supplying pin code to %s", device)
        return self._pin

    @method()
    def DisplayPinCode(self, device: "o", pincode: "s") -> None:
        logger.info("radio displayed pin %s for %s", pincode, device)

    @method()
    def RequestPasskey(self, device: "o") -> "u":
        logger.info("supplying passkey to %s", device)
        return int(self._pin)

    @method()
    def DisplayPasskey(self, device: "o", passkey: "u", entered: "q") -> None:
        logger.info("radio displayed passkey %s for %s", passkey, device)

    @method()
    def RequestConfirmation(self, device: "o", passkey: "u") -> None:
        logger.info("confirming passkey %s for %s", passkey, device)

    @method()
    def RequestAuthorization(self, device: "o") -> None:
        logger.info("authorizing %s", device)

    @method()
    def AuthorizeService(self, device: "o", uuid: "s") -> None:
        logger.info("authorizing service %s on %s", uuid, device)

    @method()
    def Cancel(self) -> None:
        logger.info("bluetooth agent cancelled")


async def ensure_agent(pin: str) -> None:
    global _bus, _registered
    if _registered:
        return
    from dbus_fast.aio import MessageBus
    from dbus_fast.constants import BusType

    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    path = "/org/blueos/meshlink/agent"
    bus.export(path, FixedPinAgent(pin))
    intro = await bus.introspect("org.bluez", "/org/bluez")
    manager = bus.get_proxy_object("org.bluez", "/org/bluez", intro).get_interface("org.bluez.AgentManager1")
    await manager.call_register_agent(path, "KeyboardOnly")
    await manager.call_request_default_agent(path)
    _bus = bus
    _registered = True
    logger.info("bluetooth agent registered for pin %s", pin)


async def bluez_devices() -> dict[str, dict]:
    from dbus_fast.aio import MessageBus
    from dbus_fast.constants import BusType

    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        intro = await bus.introspect("org.bluez", "/")
        manager = bus.get_proxy_object("org.bluez", "/", intro).get_interface("org.freedesktop.DBus.ObjectManager")
        objects = await manager.call_get_managed_objects()
    finally:
        bus.disconnect()
    found: dict[str, dict] = {}
    for _path, ifaces in objects.items():
        device = ifaces.get("org.bluez.Device1")
        if not device:
            continue
        address = _variant(device.get("Address"), "")
        if not address:
            continue
        name = _variant(device.get("Name"), "") or _variant(device.get("Alias"), "")
        if name.upper() == address.upper():
            name = ""
        found[address.upper()] = {
            "name": name,
            "uuids": [str(item).lower() for item in _variant(device.get("UUIDs"), [])],
            "rssi": _variant(device.get("RSSI"), None),
            "paired": bool(_variant(device.get("Paired"), False)),
            "connected": bool(_variant(device.get("Connected"), False)),
            "path": _path,
        }
    return found


async def trust_device(address: str) -> None:
    from dbus_fast import Variant
    from dbus_fast.aio import MessageBus
    from dbus_fast.constants import BusType

    info = (await bluez_devices()).get(address.upper())
    path = info.get("path") if info else ""
    if not path:
        return
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        intro = await bus.introspect("org.bluez", path)
        props = bus.get_proxy_object("org.bluez", path, intro).get_interface("org.freedesktop.DBus.Properties")
        await props.call_set("org.bluez.Device1", "Trusted", Variant("b", True))
    finally:
        bus.disconnect()


async def disconnect_device(address: str) -> None:
    """Drop a Bluetooth link the page no longer owns. BlueZ keeps it after a client exits."""
    from dbus_fast.aio import MessageBus
    from dbus_fast.constants import BusType

    info = (await bluez_devices()).get(address.upper())
    path = info.get("path") if info else ""
    if not path or not info.get("connected"):
        return
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        intro = await bus.introspect("org.bluez", path)
        dev = bus.get_proxy_object("org.bluez", path, intro).get_interface("org.bluez.Device1")
        try:
            await dev.call_cancel_pairing()
        except Exception:
            logger.debug("no pairing in progress for %s", address)
        await dev.call_disconnect()
    finally:
        bus.disconnect()


async def forget_device(address: str) -> None:
    """Drop the saved bond so the bootloader can connect without the app's keys."""
    from dbus_fast.aio import MessageBus
    from dbus_fast.constants import BusType

    info = (await bluez_devices()).get(address.upper())
    path = info.get("path") if info else ""
    if not path:
        return
    adapter = path.rsplit("/", 1)[0]
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        intro = await bus.introspect("org.bluez", adapter)
        iface = bus.get_proxy_object("org.bluez", adapter, intro).get_interface("org.bluez.Adapter1")
        await iface.call_remove_device(path)
    finally:
        bus.disconnect()


def _variant(value, default):
    if value is None:
        return default
    return getattr(value, "value", value)
