import pytest

from meshlink.names import long_name, short_name


def test_names_use_the_last_four_of_the_wifi_name():
    assert long_name("DORIS (D-0F58)") == "DORIS 0F58"
    assert short_name("DORIS (D-0F58)") == "0F58"


def test_long_name_stays_within_the_mesh_limit():
    assert len(long_name("DORIS-" + ("x" * 40))) <= 25


def test_long_name_rejects_blank():
    with pytest.raises(ValueError):
        long_name("   ")


def test_short_name_rejects_blank():
    with pytest.raises(ValueError):
        short_name("---")
