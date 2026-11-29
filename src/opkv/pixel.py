"""Google Pixel firmware listed by Google's own page of full OTA images (https://developers.google.com/android/ota).

The page holds one table per device ("frankel" for Pixel 10): the Android release, the build id, the month, the carrier
tags, the link to the package on dl.google.com and its SHA-256. The page lists the builds only to a request that carries its
`devsite_wall_acks` cookie, which the request here sends; it is one request per run. Nothing of the packages is stored or
republished: each one is read in part, like every other package, for the `Linux version` banner of its boot image.

A package is a plain OTA zip with a `payload.bin`, which `extract` already reads with HTTP Range.
"""
from __future__ import annotations

import hashlib
import html.parser
import re
import urllib.request

from . import catalog, normalize
from .brands import Brand
from .rangehttp import check_scheme

PAGE = "https://developers.google.com/android/ota"
COOKIE = "devsite_wall_acks=nexus-ota-tos"
HEADERS = {"User-Agent": "opkv", "Cookie": COOKIE}
HOST = "https://dl.google.com/"
REGION = "GLOBAL"                           # no carrier tag: the package every unlocked device takes
# 17.0.0 (CP4A.261105.040.A1, Nov 2026, Verizon)  /  16.0.0 (BP4A.251205.006, Dec 2025)
_CELL = re.compile(r"^(?P<android>\d+(?:\.\d+)*) \((?P<build>[A-Z0-9][A-Z0-9.]*), [A-Z][a-z]{2} \d{4}(?:, (?P<tags>.+))?\)$")
_HEADING = re.compile(r'^"(?P<code>[a-z0-9_]+)" for (?P<name>.+)$')


class _Tables(html.parser.HTMLParser):
    """The rows of the page: (codename, device name, text of the first cell, link of the second cell)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[tuple[str, str, str, str]] = []
        self._device: tuple[str, str] | None = None
        self._h2 = False
        self._text = ""
        self._cells: list[str] | None = None
        self._link = ""

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "h2":
            self._h2, self._text = True, ""
        elif tag == "tr":
            self._cells, self._link = [], ""
        elif tag in ("td", "th") and self._cells is not None:
            self._text = ""
        elif tag == "a" and self._cells is not None:
            self._link = self._link or dict(attrs).get("href") or ""

    def handle_data(self, data: str) -> None:
        self._text += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "h2" and self._h2:
            self._h2 = False
            m = _HEADING.match(self._text.strip())
            self._device = (m["code"], m["name"].strip()) if m else None
        elif tag in ("td", "th") and self._cells is not None:
            self._cells.append(" ".join(self._text.split()))
        elif tag == "tr" and self._cells is not None:
            if self._device and len(self._cells) >= 2 and self._link:
                self.rows.append((*self._device, self._cells[0], self._link))
            self._cells = None


def fetch(url: str = PAGE) -> str:
    check_scheme(url)
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def release(brand: Brand, code: str, name: str, cell: str, link: str) -> dict | None:
    """Release of a table row, None for what is not wanted: a row that does not read as `<Android> (<build>, <month>[, tags])`,
    a package outside dl.google.com, or an Android release before 14."""
    m = _CELL.match(cell)
    if not m or not link.startswith(HOST):
        return None
    version = f"{code}_{m['android']}_{m['build']}"
    if not catalog.wanted_version(version):
        return None
    region = (m["tags"] or REGION).strip()
    key = f"{version}|{region}"
    return {"id": "pxl-" + hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:20], "device": brand.full(name),
            "region": region, "model": code, "version": version, "ota_version": link.rsplit("/", 1)[-1],
            "build_timestamp": "", "source_url": link, "md5": "", "size": 0, "is_latest": False, "origin": "pixel"}


def releases(brand: Brand, page: str | None = None) -> list[dict]:
    """Android 14+ releases of the page, one per firmware. `page` is the HTML to read; by default it is fetched."""
    parser = _Tables()
    parser.feed(fetch(brand.pixel) if page is None else page)
    out: dict[tuple[str, str], dict] = {}
    for row in parser.rows:
        rel = release(brand, *row)
        if rel:
            out.setdefault(normalize.firmware_key(rel), rel)
    return list(out.values())
