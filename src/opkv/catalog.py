"""Load catalog.json (releases list) and keep the entries of one brand (OnePlus, OPPO, Realme, Xiaomi, ..., Motorola, Lenovo, Google)."""
from __future__ import annotations

import json
import re
import urllib.request

from . import normalize

OLD_RE = re.compile(r"^OP (\d(?!\d)|ONE$|X$|NORD( 2| CE| N10| N100| N200)?$)")

MIN_ANDROID = 14                                  # only firmware from Android 14 onward
_VER = re.compile(r"^[A-Za-z0-9]+_(\d+)\.\d")     # CPH2653_16.0.10.600(EX01) -> 16


def os_major(version: str) -> int | None:
    """Android release of a firmware version string: the OS major of OxygenOS/ColorOS (14+ = Android 14+), the
    dessert letter of Xiaomi and Nothing versions; None for old formats."""
    m = _VER.match(version or "")
    return int(m.group(1)) if m else normalize.other_android(version)


def wanted_version(version: str, android: str | None = None) -> bool:
    """True if the firmware is Android 14 or newer (Android from OTA metadata if known)."""
    if android:
        try:
            return int(android) >= MIN_ANDROID
        except ValueError:
            pass
    major = os_major(version)
    return major is not None and major >= MIN_ANDROID


def load(src: str) -> list[dict]:
    if src.startswith(("http://", "https://")):
        with urllib.request.urlopen(src, timeout=60) as r:
            data = json.load(r)
    else:
        with open(src, encoding="utf-8") as f:
            data = json.load(f)
    return data["releases"] if isinstance(data, dict) else data


def is_oneplus(rel: dict) -> bool:
    # catalog device names: "OP 13", "OP PAD3", "OP NORD 4", "OP OPEN" vs "OPPO ...", "Realme ..."
    d = rel.get("device", "").upper()
    if not d.startswith("OP ") or d.startswith("OPPO"):
        return False
    # old models excluded: OnePlus 9 and older (OP 9/8/7/..., Nord 1/2/N10/N100/CE 1)
    return not OLD_RE.match(d)


def is_oppo(rel: dict) -> bool:
    return rel.get("device", "").upper().startswith("OPPO ")


def is_realme(rel: dict) -> bool:
    return rel.get("device", "").upper().startswith("REALME ")


def is_xiaomi(rel: dict) -> bool:
    return rel.get("device", "").upper().startswith("XIAOMI ")


def is_poco(rel: dict) -> bool:
    return rel.get("device", "").upper().startswith("POCO ")


def is_redmi(rel: dict) -> bool:
    return rel.get("device", "").upper().startswith("REDMI ")


def is_nothing(rel: dict) -> bool:
    return rel.get("device", "").upper().startswith("NOTHING ")


def is_motorola(rel: dict) -> bool:
    return rel.get("device", "").upper().startswith("MOTOROLA ")


def is_lenovo(rel: dict) -> bool:
    return rel.get("device", "").upper().startswith("LENOVO ")


def is_google(rel: dict) -> bool:
    return rel.get("device", "").upper().startswith("PIXEL ")


XIAOMI_CDN = "https://bigota.d.miui.com/"
# the catalog lists some Xiaomi firmware by the page of the store that announces it, not by the package
_NOT_A_PACKAGE = "https://sgp-api.buy.mi.com/"


def download_link(rel: dict) -> str:
    """Where the package of a release can be read: its own link, or for a Xiaomi firmware the CDN path every Xiaomi
    package has (<version>/<ota version>.zip on bigota.d.miui.com) when the catalog only names the announcing page."""
    url = rel.get("source_url", "")
    if url.startswith(_NOT_A_PACKAGE):
        return f"{XIAOMI_CDN}{rel['version']}/{rel['ota_version']}.zip" if rel.get("version") and rel.get("ota_version") else ""
    return url if url.startswith("http") else ""


def brand_releases(src: str, matches) -> list[dict]:
    """Android 14+ releases with a download link (or a reference to ask for one) whose device `matches`, one per firmware."""
    seen, out = set(), []
    for r in load(src):
        if not matches(r) or not (download_link(r) or r.get("violet")):
            continue
        if not wanted_version(r.get("version", "")):
            continue
        key = normalize.firmware_key(r)         # the catalog can list one firmware under several ids
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out
