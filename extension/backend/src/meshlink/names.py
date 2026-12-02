"""Mesh names derived from the vehicle WiFi SSID."""

from .config import settings


def _suffix(ssid: str) -> str:
    letters = [ch for ch in ssid.upper() if ch.isalnum()]
    if not letters:
        raise ValueError("WiFi name has no letters or digits")
    return "".join(letters[-settings.short_name_limit :])


def long_name(ssid: str) -> str:
    text = f"DORIS {_suffix(ssid)}"
    return text[: settings.long_name_limit]


def short_name(ssid: str) -> str:
    return _suffix(ssid)
