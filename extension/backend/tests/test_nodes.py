import pytest

from meshlink.nodes import format_node, local_position


def test_format_node_marks_the_local_radio_and_scales_coordinates():
    row = format_node(
        "!abcd",
        {
            "num": 7,
            "user": {"id": "!abcd", "longName": "DORIS-12", "shortName": "DORI"},
            "position": {"latitudeI": 473000000, "longitudeI": -1223000000, "altitude": 4, "time": 100, "locationSource": "LOC_EXTERNAL"},
            "deviceMetrics": {"batteryLevel": 80, "voltage": 3.31},
            "lastHeard": 90,
            "snr": 6.5,
        },
        7,
    )
    assert row["isSelf"] is True
    assert row["latitude"] == pytest.approx(47.3)
    assert row["longitude"] == pytest.approx(-122.3)
    assert row["voltage"] == pytest.approx(3.31)


def test_local_position_reports_age_from_the_uart_fix():
    nodes = [
        {
            "isSelf": True,
            "latitude": 47.6,
            "longitude": -122.3,
            "altitude": 12,
            "positionTime": 1_000,
            "locationSource": "LOC_EXTERNAL",
            "longName": "DORIS-12",
        }
    ]
    fix = local_position(nodes, now=1_030)
    assert fix is not None
    assert fix["ageSeconds"] == 30
    assert fix["locationSource"] == "LOC_EXTERNAL"
