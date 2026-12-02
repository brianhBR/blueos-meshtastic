import io
import json
import zipfile

import pytest

from meshlink.dfu import load_package


def _zip(name: str, manifest: dict, files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        for path, blob in files.items():
            archive.writestr(path, blob)
    return buf.getvalue()


def test_reads_the_rak4631_application_image():
    blob = _zip(
        "firmware-rak4631-2.7.20-ota.zip",
        {"manifest": {"application": {"bin_file": "app.bin", "dat_file": "app.dat"}, "dfu_version": 0.5}},
        {"app.bin": b"firmware", "app.dat": b"init"},
    )
    init_packet, firmware = load_package(blob, "firmware-rak4631-2.7.20-ota.zip")
    assert init_packet == b"init"
    assert firmware == b"firmware"


def test_rejects_a_uf2():
    with pytest.raises(ValueError, match="ota.zip"):
        load_package(b"UF2\nnot a zip", "firmware-thinknode_m1-2.7.20.uf2")


def test_rejects_another_board():
    blob = _zip(
        "firmware-heltec-v3-ota.zip",
        {"manifest": {"application": {"bin_file": "app.bin", "dat_file": "app.dat"}}},
        {"app.bin": b"firmware", "app.dat": b"init"},
    )
    with pytest.raises(ValueError, match="rak4631"):
        load_package(blob, "firmware-heltec-v3-ota.zip")


def test_rejects_a_package_that_replaces_the_bootloader():
    blob = _zip(
        "firmware-rak4631-2.7.20-ota.zip",
        {
            "manifest": {
                "application": {"bin_file": "app.bin", "dat_file": "app.dat"},
                "bootloader": {"bin_file": "bl.bin", "dat_file": "bl.dat"},
            }
        },
        {"app.bin": b"firmware", "app.dat": b"init", "bl.bin": b"boot", "bl.dat": b"bdat"},
    )
    with pytest.raises(ValueError, match="bootloader"):
        load_package(blob, "firmware-rak4631-2.7.20-ota.zip")
