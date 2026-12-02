from meshlink.radio import is_meshtastic


def test_meshtastic_service_matches_case_insensitively():
    assert is_meshtastic(["6BA1B218-15A8-461F-9FA8-5DCAE273EAFD"])


def test_paired_list_keeps_bonded_radios_only():
    from meshlink.radio import paired_radios

    rows = paired_radios(
        {
            "F9:80:46:F4:8B:C9": {
                "name": "DORI_8bc9",
                "uuids": ["6ba1b218-15a8-461f-9fa8-5dcae273eafd"],
                "paired": True,
                "connected": False,
            },
            "34:FC:99:9A:69:08": {"name": "Fridge", "uuids": [], "paired": True, "connected": False},
            "AA:BB:CC:DD:EE:FF": {
                "name": "Meshtastic_eeff",
                "uuids": [],
                "paired": False,
                "connected": False,
            },
        }
    )
    assert rows == [{"address": "F9:80:46:F4:8B:C9", "name": "DORI_8bc9", "connected": False}]


def test_other_services_are_not_the_radio():
    assert not is_meshtastic(["0000180f-0000-1000-8000-00805f9b34fb"])
    assert not is_meshtastic(None)
