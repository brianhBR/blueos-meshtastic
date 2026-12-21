# Mesh - BlueOS Extension

A BlueOS page for the vehicle Meshtastic radio. It connects over the Pi Bluetooth radio or a logic-level UART, sets the mesh name from the hotspot SSID, lists nodes, shows the position the radio decoded from the Artemis UART, and records the firmware log while that connection is held.

## Features

- Bluetooth or serial connection to the vehicle radio
- Mesh name set from the hotspot SSID (`DORIS` plus the last four characters)
- Node list, voltage, and the position decoded from the Artemis UART
- Firmware log while the connection is held
- Bluetooth firmware update from a rak4631 `-ota.zip` package

## Installation

### From BlueOS Extensions Manager

Install from URL and paste:

```
sailorman225/blueos-meshtastic:latest
```

The same page also accepts the GitHub registry image:

```
ghcr.io/brianhbr/blueos-meshtastic:latest
```

### Manual Install

1. In BlueOS, go to Extensions Manager > Installed > "+"
2. Enter:
   - **Extension Identifier**: `blueos.mesh`
   - **Extension Name**: `Mesh`
   - **Docker image**: `sailorman225/blueos-meshtastic`
   - **Docker tag**: `latest`

## Custom Settings (Permissions)

When manually installing, paste this into the **Custom settings** field:

```json
{
  "ExposedPorts": {
    "8096/tcp": {}
  },
  "HostConfig": {
    "Privileged": true,
    "Binds": [
      "/dev:/dev:rw",
      "/run/dbus:/run/dbus",
      "/var/run/dbus:/var/run/dbus",
      "/usr/blueos/extensions/meshtastic:/data"
    ],
    "ExtraHosts": [
      "host.docker.internal:host-gateway"
    ],
    "PortBindings": {
      "8096/tcp": [
        {
          "HostPort": "8096"
        }
      ]
    }
  }
}
```

The extension listens on port 8096. Bluetooth uses the host BlueZ socket. The first pair uses PIN `123456`. Serial defaults to `/dev/ttyAMA0` and should be wired to the RAK Serial2 pins (RX 8, TX 6). The Artemis NMEA feed stays on Serial1. Do not open the Artemis USB serial port.

## Use

1. Open **Mesh** from the BlueOS menu.
2. Choose Bluetooth, press **Scan**, then **Connect**.
3. **Match WiFi name** sets the radio to `DORIS` plus the last four characters of the hotspot name, then reboots it.
4. For a Bluetooth firmware update, choose a rak4631 `-ota.zip` package. A `.uf2` file is for USB flashing and will be rejected.

## Local build

```
docker build -t blueos-meshtastic:dev extension
```
