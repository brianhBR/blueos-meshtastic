import pytest

from meshlink.names import long_name, short_name


def test_long_name_keeps_a_short_ssid():
    assert long_name("DORIS-12") == "DORIS-12"


def test_long_name_truncates_to_the_mesh_limit():
    assert long_name("DORIS-" + ("x" * 40)) == ("DORIS-" + ("x" * 40))[:25]


def test_long_name_rejects_blank():
    with pytest.raises(ValueError):
        long_name("   ")


def test_short_name_uses_four_letters():
    assert short_name("doris-12") == "DORI"
