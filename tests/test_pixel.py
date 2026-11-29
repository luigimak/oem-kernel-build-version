"""Pixel firmware from Google's page of full OTA images: the tables, the build names, the request, the discover step."""
import io

import pytest
from helpers import read_json, write_json

from opkv import brands, catalog, cli, normalize, pixel

GOOGLE = brands.BRANDS["google"]
LINK = "https://dl.google.com/dl/android/aosp/"


def row(build, text, name=None, host=LINK):
    name = name or f"frankel-ota-{build.lower()}-0a1b2c3d.zip"
    return (f'<tr id="x{build.lower()}"><td>{text}</td><td><a href="{host}{name}">Link</a></td>'
            f'<td>{"0" * 64}</td></tr>')


def table(*rows):
    return ("<table><thead><tr><th>Version</th><th>Download</th><th>SHA-256 Checksum</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>")


PAGE = (
    '<h2 id="legal">Terms and conditions</h2><button>Acknowledge</button>'
    '<h2 id="frankel" data-text="x">"frankel" for Pixel 10</h2>'
    + table(row("CP4A.261105.040.A1", "17.0.0 (CP4A.261105.040.A1, Nov 2026)"),
            row("BP4A.251205.006", "16.0.0 (BP4A.251205.006, Dec 2025)"),
            row("BP4A.251205.006.A2", "16.0.0 (BP4A.251205.006.A2, Dec 2025, T-Mobile &amp; Verizon)"))
    + '<h2 id="marlin">"marlin" for Pixel XL</h2>'
    + table(row("OPM1.171019.021", "8.1.0 (OPM1.171019.021, Dec 2017)", "marlin-ota-opm1.171019.021-1.zip"))
    + '<h2 id="barbet">"barbet" for Pixel 5a</h2>'
    + table(row("AP2A.240805.005.S4", "14.0.0 (AP2A.240805.005.S4, Aug 2024)", "barbet-ota-ap2a.240805.005.s4-1.zip")))


def test_page_gives_android_14_plus_releases_of_every_device():
    got = {r["version"]: r for r in pixel.releases(GOOGLE, PAGE)}
    assert sorted(got) == ["barbet_14.0.0_AP2A.240805.005.S4", "frankel_16.0.0_BP4A.251205.006",
                           "frankel_16.0.0_BP4A.251205.006.A2", "frankel_17.0.0_CP4A.261105.040.A1"]
    r = got["frankel_17.0.0_CP4A.261105.040.A1"]
    assert (r["device"], r["model"], r["region"], r["origin"]) == ("Pixel 10", "frankel", "GLOBAL", "pixel")
    assert r["source_url"] == LINK + "frankel-ota-cp4a.261105.040.a1-0a1b2c3d.zip"
    assert r["ota_version"] == "frankel-ota-cp4a.261105.040.a1-0a1b2c3d.zip"
    assert got["barbet_14.0.0_AP2A.240805.005.S4"]["device"] == "Pixel 5a"


def test_carrier_tags_become_the_region_and_the_android_comes_from_the_table_not_the_build_id():
    got = {r["version"]: r for r in pixel.releases(GOOGLE, PAGE)}
    assert got["frankel_16.0.0_BP4A.251205.006.A2"]["region"] == "T-Mobile & Verizon"
    assert catalog.os_major("frankel_16.0.0_BP4A.251205.006") == 16
    assert catalog.wanted_version("frankel_17.0.0_CP4A.261105.040.A1")
    assert not catalog.wanted_version("marlin_8.1.0_OPM1.171019.021")


def test_ids_are_stable_and_distinct():
    a, b = pixel.releases(GOOGLE, PAGE), pixel.releases(GOOGLE, PAGE)
    assert [r["id"] for r in a] == [r["id"] for r in b] and len({r["id"] for r in a}) == len(a)
    assert all(r["id"].startswith("pxl-") for r in a)


@pytest.mark.parametrize("cell", ["", "17.0.0", "(CP4A.261105.040.A1, Nov 2026)", "17.0.0 (CP4A.261105.040.A1)", "Factory image"])
def test_a_row_that_does_not_read_as_a_build_is_left_out(cell):
    assert pixel.release(GOOGLE, "frankel", "Pixel 10", cell, LINK + "x.zip") is None


def test_only_packages_on_dl_google_com_are_taken():
    cell = "17.0.0 (CP4A.261105.040.A1, Nov 2026)"
    assert pixel.release(GOOGLE, "frankel", "Pixel 10", cell, LINK + "x.zip")
    for link in ("https://example.com/x.zip", "http://dl.google.com/x.zip", "https://dl.google.com.evil.test/x.zip", ""):
        assert pixel.release(GOOGLE, "frankel", "Pixel 10", cell, link) is None


def test_rows_outside_a_device_heading_or_without_a_link_are_ignored():
    page = table(row("CP4A.261105.040.A1", "17.0.0 (CP4A.261105.040.A1, Nov 2026)")) + '<h2>"frankel" for Pixel 10</h2>' + \
        '<table><tr id="a"><td>17.0.0 (CP4A.261105.040.A1, Nov 2026)</td><td>no link</td></tr></table>'
    assert pixel.releases(GOOGLE, page) == []


def test_a_build_listed_twice_is_one_firmware():
    page = PAGE + '<h2>"frankel" for Pixel 10</h2>' + table(row("CP4A.261105.040.A1", "17.0.0 (CP4A.261105.040.A1, Nov 2026)"))
    assert len(pixel.releases(GOOGLE, page)) == 4


class Page:
    """urlopen stand-in that answers with the page and keeps the requests."""
    def __init__(self, html=PAGE):
        self.html, self.seen = html, []

    def __call__(self, req, timeout=None):
        self.seen.append(req)
        return io.BytesIO(self.html.encode())


def test_the_page_is_one_request_with_the_acknowledgement_cookie(monkeypatch):
    page = Page()
    monkeypatch.setattr(pixel.urllib.request, "urlopen", page)
    assert len(pixel.releases(GOOGLE)) == 4
    (req,) = page.seen
    assert req.full_url == pixel.PAGE == GOOGLE.pixel
    assert req.get_header("Cookie") == "devsite_wall_acks=nexus-ota-tos"
    assert req.get_header("User-agent") == "opkv"


def test_discover_adds_the_pixel_firmware_to_the_catalog_once(tmp_path, monkeypatch):
    monkeypatch.setattr(pixel.urllib.request, "urlopen", Page())
    cat = write_json(tmp_path / "catalog.json", {"api_version": "1", "releases": []})
    for _ in range(2):                                                                  # the second run finds nothing new
        assert cli.main(["discover", "--brand", "google", "--data-dir", str(tmp_path), "--catalog", cat]) == 0
    rels = read_json(tmp_path / "catalog.json")["releases"]
    assert len(rels) == 4 and {r["origin"] for r in rels} == {"pixel"}
    assert all(r["source_url"].startswith(LINK) for r in rels)
    assert len(catalog.brand_releases(cat, GOOGLE.matches)) == 4


def test_pixel_names_are_kept_as_google_spells_them():
    assert normalize.device("Pixel 9a") == "Pixel 9a" and normalize.device("Pixel 4a (5G)") == "Pixel 4a (5G)"
    assert GOOGLE.short("Pixel 9 Pro XL") == "Pixel 9 Pro XL" and GOOGLE.full("Pixel 9 Pro XL") == "Pixel 9 Pro XL"
