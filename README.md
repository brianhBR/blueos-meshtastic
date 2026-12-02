# blueos-meshtastic

BlueOS page for the vehicle Meshtastic radio.

The page connects over the Pi's Bluetooth radio or a logic-level UART, sets the mesh name from the hotspot SSID, lists nodes, shows the position the radio decoded from the Artemis UART, and records the firmware log while that connection is held.

Install the image from GitHub Container Registry once a build has been published:

```
ghcr.io/brianhBR/blueos-meshtastic:latest
```

BlueOS: Extensions, Install from URL, then open Mesh.

The extension listens on port 8096. Bluetooth uses the host BlueZ socket. Serial defaults to `/dev/ttyAMA0` and should be wired to the RAK Serial2 pins (RX 8, TX 6). The Artemis NMEA feed stays on Serial1.

## Local build

```
docker build -t blueos-meshtastic:dev extension
```
