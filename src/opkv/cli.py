from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import brands, catalog, normalize
from .brands import Brand
from .extract import Result, extract, extract_android


def _path(a, brand: Brand, ext: str = "json") -> str:
    return os.path.join(a.data_dir, f"{brand.key}.{ext}")


def _load_results(path: str, brand: Brand) -> dict:
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            rows = {r["id"]: brand.adopt(r) for r in json.load(f)}
        normalize.dedupe(rows)             # a file written by an older version can hold one firmware twice
        return rows
    return {}


def _save(path: str, rows: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    for i in [i for i, r in rows.items() if not catalog.wanted_version(r["version"], r.get("android_version"))]:
        del rows[i]                            # only Android 14+ firmware is kept
    for r in rows.values():
        r.pop("source_url", None)              # never persist URLs
        normalize.row(r)                       # fix catalog typos / naming (idempotent)
        if (not r["ok"] or r.get("origin") in ("lolinet", "spike0en-archive")) and not r.get("android_version"):
            major = catalog.os_major(r["version"])      # no OTA metadata was read: the version names the Android release
            r["android_version"] = str(major) if major else r.get("android_version")
    dropped = normalize.dedupe(rows)           # one row per firmware, whatever the ids it came with
    if dropped:
        print(f"dropped {len(dropped)} duplicate rows", file=sys.stderr)
    normalize.relabel(rows.values())           # one device label per model code
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted(rows.values(), key=lambda r: (r["device"], r["model"], r.get("build_timestamp", ""))),
                  f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def _empty(v) -> bool:
    return v is None or v == "" or (isinstance(v, int) and not isinstance(v, bool) and v == 0)


def cmd_url(a):
    r = extract(a.url)
    print(json.dumps(r.dict(), indent=1))
    return 0 if r.ok else 1


def cmd_fetch(a):
    """Download the live catalog and MERGE it into the local one (by id): known releases are
    kept even if the API drops them; new ones are added."""
    import urllib.request
    with urllib.request.urlopen(a.api, timeout=120) as r:
        live = json.load(r)
    live_rel = live["releases"] if isinstance(live, dict) else live
    local = {"api_version": "1", "releases": []}
    existed = os.path.exists(a.out)
    if existed:
        with open(a.out, encoding="utf-8") as f:
            local = json.load(f)
    by_id = {r["id"]: r for r in local["releases"]}
    new = [r for r in live_rel if r["id"] not in by_id]
    for r in live_rel:                      # also refresh known ones (e.g. is_latest, new links) ...
        old = by_id.get(r["id"], {})
        merged = {**old, **r}
        for k in ("md5", "size"):           # ... but keep the md5/size that only the local copy has (other sources complete them)
            if _empty(r.get(k)) and not _empty(old.get(k)):
                merged[k] = old[k]
        by_id[r["id"]] = merged
    local["releases"] = list(by_id.values())
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(local, f, ensure_ascii=False)
    new_brand = [r for r in new if brands.of_release(r)]
    per_brand = ", ".join(f"{sum(1 for r in new_brand if b.matches(r))} {b.label}" for b in brands.BRANDS.values())
    if not existed:
        print(f"{a.out}: catalog initialized with {len(local['releases'])} releases ({per_brand})")
        return 0
    print(f"{a.out}: {len(local['releases'])} releases in total, {len(new)} new ({per_brand})")
    shown = sorted(new_brand, key=lambda r: r["build_timestamp"])
    for r in shown[:20]:
        print(f"  + {r['device']:<16} {r['region']:<4} {r['version']}")
    if len(shown) > 20:
        print(f"  ... and {len(shown) - 20} more")
    return 0


def cmd_discover(a):
    """Query the OTA servers (OTA Pulse protocol), Oxygen Updater and VioletToolBox for the firmware of every model
    of the selected brands and add the ones not yet known to the local catalog."""
    import re

    from . import ota_query as oq

    cat = {"api_version": "1", "releases": []}
    if os.path.exists(a.catalog):
        with open(a.catalog, encoding="utf-8") as f:
            cat = json.load(f)
    by_id = {r["id"]: r for r in cat["releases"]}
    by_key: dict[tuple[str, str], str] = {}        # firmware -> id of its catalog entry (first wins)
    for r in cat["releases"]:
        by_key.setdefault(normalize.firmware_key(r), r["id"])
    letters: dict[str, set[str]] = {}          # model -> track letters seen in the catalog (11.<L>.)
    for r in cat["releases"]:
        m = re.search(r"_11\.([A-Z])\.", r["ota_version"])
        if m:
            letters.setdefault(r["model"], set()).add(m.group(1))

    for brand in brands.select(a.brand):
        if brand.lolinet:
            _discover_lolinet(a, brand, cat, by_id, by_key)
        elif brand.pixel:
            _discover_pixel(brand, cat, by_id, by_key, a)
        elif brand.pulse:
            _discover_brand(a, brand, cat, by_id, by_key, letters, oq)
        elif a.brand != "all":                         # its firmware only comes from the catalog or an archive
            print(f"{brand.label}: no source to discover from, `fetch` lists its firmware", file=sys.stderr)
    return 0


def _discover_lolinet(a, brand: Brand, cat: dict, by_id: dict, by_key: dict) -> None:
    """Add the firmware the lolinet mirror lists for the brand to the local catalog: all of it, or what changed in the last
    `--lolinet-days` days."""
    from . import lolinet

    since = datetime.date.today() - datetime.timedelta(days=a.lolinet_days) if a.lolinet_days > 0 else None
    _add_listed(a, brand, cat, by_id, by_key, lolinet.releases(brand, since), "lolinet")


def _discover_pixel(brand: Brand, cat: dict, by_id: dict, by_key: dict, a) -> None:
    """Add the firmware Google's page of full OTA images lists (the whole page, one request) to the local catalog."""
    from . import pixel

    _add_listed(a, brand, cat, by_id, by_key, pixel.releases(brand), "Google")


def _add_listed(a, brand: Brand, cat: dict, by_id: dict, by_key: dict, rels: list[dict], source: str) -> None:
    """Add the releases a listing gives to the local catalog; the link of a known firmware is kept current."""
    done = {normalize.firmware_key(r) for r in _load_results(_path(a, brand), brand).values()}
    added = 0
    for rel in rels:
        key = normalize.firmware_key(rel)
        if key in by_key:                              # known firmware: keep the link current
            by_id[by_key[key]]["source_url"] = rel["source_url"]
            continue
        by_id[rel["id"]] = rel
        by_key[key] = rel["id"]
        if key not in done:
            added += 1
            print(f"  + {rel['device']} {rel['region']} {rel['version']}  [{source}]", file=sys.stderr)
    cat["releases"] = list(by_id.values())
    with open(a.catalog, "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False)
    print(f"{brand.label}: new releases from {source}: {added}")


def _discover_brand(a, brand: Brand, cat: dict, by_id: dict, by_key: dict, letters: dict, oq) -> None:
    import hashlib
    import urllib.request

    with urllib.request.urlopen(brand.pulse, timeout=60) as r:
        devices = json.load(r)
    results = list(_load_results(_path(a, brand), brand).values())
    done = {normalize.firmware_key(r) for r in results}      # already processed: not "new"
    read = {normalize.firmware_key(r) for r in results if r["ok"]}      # kernel already read: no link needed
    labels = normalize.labels_by_model(r for r in cat["releases"] if brand.matches(r))

    queries: dict[tuple, tuple] = {}
    for d in devices:
        name = d.get("name", "")
        if not brand.matches({"device": normalize.device_from_name(name)}):
            continue                                   # old models (same rule as the catalog)
        base = d.get("variants") or []
        for grp, val in (d.get("firmwareGroups") or {}).items():
            rui = oq.rui_from_group(grp)
            variants = val if isinstance(val, list) else [dict(v, versionLetter=val) if isinstance(val, str) else v for v in base]
            for v in variants:
                disp = v.get("displayName")
                if disp not in oq.REGIONS:
                    continue
                model = v.get("productModel") or v.get("model")
                if not model:
                    continue
                q = oq.Query(v.get("productName") or model, model, disp, rui, v.get("versionLetter", "A"), v.get("reqMode", "manual"))
                # the same query is listed under several groups and devices: ask the server once
                queries.setdefault((q.product, q.model, q.region_name, q.rui, q.letter, q.req_mode), (name, disp, model, q))
    jobs = list(queries.values())
    print(f"{brand.label}: OTA queries: {len(jobs)}", file=sys.stderr)

    def work(j):
        _, _, model, q = j
        err = None
        # OTA Pulse letter first, then the ones seen in the catalog for the same model
        tries = [q.letter, *sorted(letters.get(model, set()) - {q.letter})]
        for L in tries:
            q.letter = L
            try:
                return j, oq.components(oq.query(q)), None
            except Exception as e:  # noqa: BLE001
                err = str(e)
                if "2004" not in err:           # only "no update" is worth retrying
                    break
        return j, [], err

    errs: dict[str, int] = {}
    added, new_keys, refreshed = 0, set(), set()
    fresh: set[tuple] = set()                    # firmware that got a new link in this run
    with ThreadPoolExecutor(a.workers) as ex:
        for j, comps, err in ex.map(work, jobs):
            name, disp, model, q = j
            if err:
                errs[err] = errs.get(err, 0) + 1
                kind = ("restricted track (taste/beta): covered by the catalog only" if q.req_mode == "taste"
                        else "no public update for this track")
                print(f"  ! {name} {disp} {model} (rui {q.rui}, {q.req_mode}): {kind}", file=sys.stderr)
            for c in comps:
                if not catalog.wanted_version(c["version"]):
                    continue                             # Android 13 and older
                key = normalize.firmware_key({"version": c["version"], "region": disp})
                if key in new_keys:                      # several queries report the same firmware
                    continue
                if key in by_key:                        # already known: refresh the link (it may have expired)
                    rel = by_id[by_key[key]]
                    rel["source_url"], rel["md5"] = c["source_url"], c["md5"] or rel.get("md5", "")
                    refreshed.add(rel["id"])
                    fresh.add(key)
                    continue
                new_keys.add(key)
                rid = "q-" + hashlib.sha1("|".join((model, c["ota_version"], disp)).encode(), usedforsecurity=False).hexdigest()[:20]
                by_id[rid] = {"id": rid, "device": labels.get(model) or normalize.device_from_name(name), "region": disp,
                              "model": model, "version": c["version"], "ota_version": c["ota_version"],
                              "build_timestamp": normalize.ota_timestamp(c["ota_version"]),
                              "security_patch": c["security_patch"],
                              "source_url": c["source_url"], "md5": c["md5"], "size": c["size"],
                              "is_latest": True, "origin": "ota-query"}
                by_key[key] = rid
                fresh.add(key)
                if key not in done:                      # already processed ones stay in the catalog (retries) but are not "new"
                    added += 1
                    print(f"  + {name} {disp} {c['version']}", file=sys.stderr)
    ou_added = 0
    if not a.no_ou:
        from . import sources
        for rel in sources.ou_releases(brand, a.workers):
            rel["device"] = labels.get(rel["model"], rel["device"])
            key = normalize.firmware_key(rel)
            if key in by_key:                            # same firmware already in the catalog: complete missing metadata
                old = by_id[by_key[key]]
                old["md5"] = old.get("md5") or rel["md5"]
                old["size"] = old.get("size") or rel["size"]
                continue
            by_id[rel["id"]] = rel
            by_key[key] = rel["id"]
            fresh.add(key)
            if key not in done:                          # already processed ones stay in the catalog (retries) but are not "new"
                ou_added += 1
                print(f"  + {rel['device']} {rel['region']} {rel['version']}  [oxygen-updater]", file=sys.stderr)
    vt_added = 0
    if not a.no_violet:
        from . import sources
        for rel in sources.violet_releases(brand):
            rel["device"] = labels.get(rel["model"], rel["device"])
            key = normalize.firmware_key(rel)
            if key in read:                              # kernel already read: nothing to look for
                continue
            if key in by_key:                            # known firmware (e.g. a failed read): `run` can ask this source for a link
                by_id[by_key[key]]["violet"] = rel["violet"]
                continue
            by_id[rel["id"]] = rel
            by_key[key] = rel["id"]
            fresh.add(key)
            if key not in done:
                vt_added += 1
                print(f"  + {rel['device']} {rel['region']} {rel['version']}  [violettoolbox]", file=sys.stderr)
    checked = found = 0
    if not a.no_scan:
        todo = [r for r in results if not r["ok"] and r["region"] in oq.REGIONS
                and normalize.firmware_key(r) not in fresh and _due(r, a.rescan_days, datetime.date.today())]
        checked = len(todo)
        with ThreadPoolExecutor(a.workers) as ex:
            for row, c in ex.map(lambda r: _scan_failed(r, oq), todo):
                if c is None:
                    continue
                key = normalize.firmware_key(row)
                found += 1
                if key in by_key:                        # the catalog knows it: only the link is new
                    rel = by_id[by_key[key]]
                    rel["source_url"], rel["md5"] = c["source_url"], c["md5"] or rel.get("md5", "")
                else:                                    # an older firmware that no source lists any more
                    rid = "q-" + hashlib.sha1("|".join((row["model"], c["ota_version"], row["region"])).encode(),
                                              usedforsecurity=False).hexdigest()[:20]
                    by_id[rid] = {"id": rid, "device": brand.full(row["device"]), "region": row["region"], "model": row["model"],
                                  "version": row["version"], "ota_version": c["ota_version"],
                                  "build_timestamp": normalize.ota_timestamp(c["ota_version"]),
                                  "security_patch": c["security_patch"], "source_url": c["source_url"], "md5": c["md5"],
                                  "size": c["size"], "is_latest": False, "origin": "ota-scan"}
                    by_key[key] = rid
                print(f"  = {brand.full(row['device'])} {row['region']} {row['version']}  [letter scan]", file=sys.stderr)
    cat["releases"] = list(by_id.values())
    with open(a.catalog, "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False)
    print(f"{brand.label}: new releases from OTA query: {added}  from Oxygen Updater: {ou_added}  from VioletToolBox: {vt_added}  "
          f"links refreshed: {len(refreshed)}  (queries without answer: {sum(errs.values())})")
    if not a.no_scan:
        print(f"{brand.label}: failed firmware searched with every OTA letter: {checked}  found again: {found}")


def _due(row: dict, days: int, today: datetime.date) -> bool:
    """Is the failed `row` searched today? Rows take turns, each one every `days` days (no state is kept)."""
    import hashlib
    if days <= 1:
        return True
    turn = int(hashlib.sha1(f"{row['version']}|{row['region']}".encode(), usedforsecurity=False).hexdigest(), 16)
    return turn % days == today.toordinal() % days


def _answer(oq, q) -> list[dict]:
    try:
        return oq.components(oq.query(q))
    except Exception:  # noqa: BLE001 - most letters have no update: that is the answer, not an error
        return []


def _scan_failed(row: dict, oq) -> tuple[dict, dict | None]:
    """Ask the OTA servers for a failed firmware under every letter: the link of the catalog or of the service that
    listed it has expired, but the same firmware may still be the current one of a track nobody asked for. Returns
    the OTA component of that firmware, or None."""
    import string
    key = normalize.firmware_key(row)
    major = catalog.os_major(row["version"])
    if major is None:
        return row, None
    for q in oq.scan_queries(normalize.model_of(row), row["region"], major):
        for letter in string.ascii_uppercase:
            q.letter = letter
            for c in _answer(oq, q):
                if normalize.firmware_key({"version": c["version"], "region": row["region"]}) == key:
                    return row, c
    return row, None


def cmd_report(a):
    """Markdown table per brand; rows of the same device sharing kernel + build are merged."""
    for brand in brands.select(a.brand):
        if os.path.exists(_path(a, brand)):
            _report_brand(brand, _path(a, brand), _path(a, brand, "md"))
        elif a.brand != "all":
            raise SystemExit(f"{_path(a, brand)} does not exist: run `opkv run --brand {brand.key}` first")
    return 0


def _report_brand(brand: Brand, results: str, out_path: str) -> None:
    with open(results, encoding="utf-8") as f:
        data = json.load(f)
    rows = [normalize.row(brand.adopt(r)) for r in data
            if r["ok"] and catalog.wanted_version(r["version"], r.get("android_version"))]
    normalize.relabel(rows)
    # oldest build first: the table lists kernel builds, so by the kernel build date (archive rows carry no OTA
    # stamp), then by OTA stamp
    rows.sort(key=lambda r: (r["device"], normalize.build_date(r["build"]) or r.get("build_timestamp") or "",
                             r.get("build_timestamp") or "", r["model"], r["region"]))
    groups: dict[tuple, list] = {}
    for r in rows:                                   # dict keeps first-seen order = oldest build first
        groups.setdefault((r["device"], r["kernel_release"], r["build"]), []).append(r)
    out = ["| Brand | Device | Models | Regions | Android version | FW versions | Kernel | Build |",
           "|---|---|---|---|---|---|---|---|"]
    for (device, kernel, build), g in groups.items():
        models = "<br>".join(sorted({r["model"] for r in g}))
        regions = "<br>".join(sorted({r["region"] for r in g}))
        pairs = list(dict.fromkeys((r["version"], normalize.android(r)) for r in g))   # one line per FW version
        versions = "<br>".join(v for v, _ in pairs)
        androids = "<br>".join(f"A{an}" if an else "?" for _, an in pairs)                   # same order as FW versions
        out.append(f"| {brand.label} | {device} | {models} | {regions} | {androids} | {versions} | `{kernel}` | `{build}` |")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print(f"{brand.label}: {len(rows)} firmware -> {len(groups)} rows -> {out_path}")


def cmd_archive(a):
    """Add Android 14+ firmware missing from the results, from the spike0en archives (boot.7z assets).
    The archives only have OnePlus and Nothing firmware."""
    import importlib.util

    if not a.dry_run and importlib.util.find_spec("py7zr") is None:
        raise SystemExit("opkv archive needs py7zr: pip install 'opkv[archive]'")
    for brand in brands.select(a.brand):
        if brand.archive:
            _archive_brand(a, brand)
        elif a.brand != "all":
            print(f"{brand.label}: the spike0en archives have no {brand.label} firmware", file=sys.stderr)
    return 0


def _archive_brand(a, brand: Brand) -> None:
    import hashlib

    from . import archive
    out = _path(a, brand)
    rows = _load_results(out, brand)
    # a failed row is tried from the archive, unless it already failed there (--retry-failed downloads it again)
    have = {normalize.firmware_key(r) for r in rows.values()
            if r["ok"] or (r.get("origin") == "spike0en-archive" and not a.retry_failed)}
    device_of = {**normalize.labels_by_model(rows.values()), **archive.devices(brand.archive)}
    todo, seen = [], set()
    listed = (archive.latest_releases(brand.archive) if a.latest and brand.archive.endswith("nothing_archive")
              else archive.releases(brand.archive, os.environ.get("GITHUB_TOKEN")))
    for rel in listed:
        v = normalize.version(rel["version"])
        key = (v, rel["region"])
        if key in have or key in seen or v.split("_")[0] not in device_of:
            continue
        seen.add(key)                                  # ROW and GLO tags both end up as GLO
        todo.append({**rel, "version": v})
    if a.limit:
        todo = todo[: a.limit]
    print(f"{brand.label} archive: {len(todo)} missing firmware", file=sys.stderr)
    if a.dry_run:
        for t in todo:
            print(f"  {device_of[t['version'].split('_')[0]]} {t['version']} {t['region']}")
        return
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {ex.submit(archive.extract_asset, t["asset_url"]): t for t in todo}
        for n, fu in enumerate(as_completed(futs), 1):
            t, res = futs[fu], fu.result()
            if a.latest and not res.ok and "HTTP Error 404" in (res.error or ""):
                print(f"[{n}/{len(todo)}] {t['version']}: asset not published yet, left for the next run", file=sys.stderr)
                continue                               # the feed lists a release before its assets: try again tomorrow
            code = t["version"].split("_")[0]
            rid = "sp-" + hashlib.sha1(f"{t['version']}|{t['region']}".encode(), usedforsecurity=False).hexdigest()[:10]
            rows[rid] = {
                "id": rid, "brand": brand.label, "device": device_of[code], "region": t["region"], "model": code,
                "version": t["version"], "ota_version": t["version"], "build_timestamp": "", "md5": "", "size": 0,
                "origin": "spike0en-archive",
                "ok": res.ok, "android_version": str(catalog.os_major(t["version"])),
                "linux_version": res.linux_version, "kernel_release": res.kernel_release, "build": res.build,
                "compiler": res.compiler, "source": res.source, "error": res.error,
            }
            print(f"[{n}/{len(todo)}] {t['version']} {t['region']}: {res.kernel_release or res.error}", file=sys.stderr)
            if n % 10 == 0:
                _save(out, rows)
    _save(out, rows)


def cmd_run(a):
    for brand in brands.select(a.brand):
        _run_brand(a, brand)
    return 0


def _link(rel: dict) -> str:
    """Download link of a release, asked for now when its source gives links that expire within minutes."""
    if rel.get("violet"):
        from . import sources
        return sources.violet_link(rel["violet"]) or catalog.download_link(rel)
    return catalog.download_link(rel)


def _run_brand(a, brand: Brand) -> None:
    out = _path(a, brand)
    rels = catalog.brand_releases(a.catalog, brand.matches)
    rows = _load_results(out, brand)
    row_of = {normalize.firmware_key(r): i for i, r in rows.items()}      # firmware -> id of its stored row
    todo = [r for r in rels
            if (i := row_of.get(normalize.firmware_key(r))) is None or (a.retry_failed and not rows[i]["ok"])]
    if a.limit:
        todo = todo[: a.limit]
    print(f"{brand.label} releases: {len(rels)}  already done: {len(rels) - len(todo)}  to do: {len(todo)}", file=sys.stderr)

    def work(rel):
        url = _link(rel)
        return rel, (extract(url) if url else Result(error="no download link"))

    with ThreadPoolExecutor(a.workers) as ex:
        futs = [ex.submit(work, r) for r in todo]
        for n, fu in enumerate(as_completed(futs), 1):
            rel, res = fu.result()
            rid = row_of.get(normalize.firmware_key(rel), rel["id"])      # a retry updates the stored row
            rows[rid] = {
                "id": rid, "brand": brand.label, "device": brand.short(rel["device"]), "region": rel["region"],
                "model": rel["model"], "version": rel["version"], "ota_version": rel["ota_version"],
                "build_timestamp": rel.get("build_timestamp", ""), "md5": rel.get("md5", ""),
                "size": rel.get("size") or res.size or 0, "origin": rel.get("origin", "catalog"),
                "ok": res.ok, "android_version": res.android_version or rows.get(rid, {}).get("android_version"),
                "linux_version": res.linux_version, "kernel_release": res.kernel_release,
                "build": res.build, "compiler": res.compiler,
                "source": res.source, "error": res.error,
            }
            print(f"[{n}/{len(todo)}] {rel['device']} {rel['model']} {rel['version']}: "
                  f"{res.kernel_release or res.error}", file=sys.stderr)
            if n % 10 == 0:
                _save(out, rows)
    _save(out, rows)

    # metadata pass for rows that miss Android version, size or md5 (a few KB per row, no full extraction)
    rel_of = {normalize.firmware_key(r): r for r in rels}
    need = [i for i, r in rows.items() if r.get("ok") and (
        ("android_version" not in r or (r["android_version"] is None and a.retry_failed))
        or not r.get("size") or not r.get("md5"))]
    if need:
        print(f"metadata pass: {len(need)} rows", file=sys.stderr)
        arb = None
        if any(not rows[i].get("md5") for i in need):
            try:
                from . import sources
                arb = sources.arb_index()
            except Exception as e:  # noqa: BLE001 - the md5 index is optional
                print(f"  antirollchecker index unavailable: {type(e).__name__}", file=sys.stderr)

        def work_meta(i):
            r = rows[i]
            rel = rel_of.get(normalize.firmware_key(r))
            url = _link(rel) if rel else ""
            res = extract_android(url) if url and (
                "android_version" not in r or not r.get("size")) else None
            return i, res

        with ThreadPoolExecutor(a.workers) as ex:
            for n, (i, res) in enumerate(ex.map(work_meta, need), 1):
                r = rows[i]
                rel = rel_of.get(normalize.firmware_key(r))
                if res is not None:
                    if "android_version" not in r or res.android_version:
                        r["android_version"] = res.android_version or r.get("android_version")
                    if not r.get("size") and res.size:
                        r["size"] = res.size
                if not r.get("size") and rel and rel.get("size"):
                    r["size"] = rel["size"]
                if not r.get("md5"):
                    r["md5"] = (rel or {}).get("md5") or (arb or {}).get((r["version"], r["region"]), "")
                if n % 50 == 0:
                    print(f"  [{n}/{len(need)}]", file=sys.stderr)
                    _save(out, rows)
        _save(out, rows)


def main(argv=None):
    p = argparse.ArgumentParser(prog="opkv")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--brand", choices=["all", *brands.BRANDS], default="all")
        sp.add_argument("--data-dir", default="data", help="where <brand>.json and <brand>.md live")

    u = sub.add_parser("url", help="extract Linux version from a single OTA zip (URL)")
    u.add_argument("url"); u.set_defaults(fn=cmd_url)
    f = sub.add_parser("fetch", help="update the local release catalog (roms.danielspringer.at API)")
    f.add_argument("--api", default="https://roms.danielspringer.at/api/ota.php")
    f.add_argument("--out", default="data/catalog.json"); f.set_defaults(fn=cmd_fetch)
    dsc = sub.add_parser("discover", help="native OTA query: find firmware missing from the catalog")
    common(dsc)
    dsc.add_argument("--no-ou", action="store_true", help="skip the Oxygen Updater source")
    dsc.add_argument("--no-violet", action="store_true", help="skip the VioletToolBox source")
    dsc.add_argument("--no-scan", action="store_true", help="do not search the failed firmware under every OTA letter")
    dsc.add_argument("--rescan-days", type=int, default=7, metavar="N",
                     help="each failed firmware is searched every N days (default 7; 1 = all of them today)")
    dsc.add_argument("--lolinet-days", type=int, default=14, metavar="N",
                     help="Motorola and Lenovo: look at what the lolinet mirror changed in the last N days (default 14; 0 = everything)")
    dsc.add_argument("--catalog", default="data/catalog.json")
    dsc.add_argument("--workers", type=int, default=4)
    dsc.set_defaults(fn=cmd_discover)
    ar = sub.add_parser("archive", help="add Android 14+ OnePlus and Nothing firmware missing from the results (spike0en archives)")
    common(ar)
    ar.add_argument("--workers", type=int, default=3)
    ar.add_argument("--limit", type=int, default=0); ar.add_argument("--dry-run", action="store_true")
    ar.add_argument("--retry-failed", action="store_true", help="download again the archive assets that failed before")
    ar.add_argument("--latest", action="store_true",
                    help="Nothing: only the latest releases, listed from the public feed instead of the GitHub API (no token needed)")
    ar.set_defaults(fn=cmd_archive)
    g = sub.add_parser("report", help="<brand>.json -> markdown table")
    common(g)
    g.set_defaults(fn=cmd_report)
    r = sub.add_parser("run", help="extract the kernel version of all releases not yet processed")
    common(r)
    r.add_argument("--catalog", default="data/catalog.json", help="file or URL")
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--retry-failed", action="store_true")
    r.set_defaults(fn=cmd_run)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
