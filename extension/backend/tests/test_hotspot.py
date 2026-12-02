from meshlink.hotspot import pick_ssid


def test_pick_ssid_prefers_the_doris_hotspot():
    payload = [{"ssid": "workshop"}, {"ssid": "DORIS-12"}]
    assert pick_ssid(payload, "blueos") == "DORIS-12"


def test_pick_ssid_falls_back_to_the_hostname():
    assert pick_ssid({}, "blueos") == "blueos"
