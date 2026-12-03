# oem-kernel-build-version

Extracts the `Linux version …` string (kernel version + build) from the `boot.img` inside the `payload.bin`
of OnePlus, OPPO, Realme, Xiaomi, POCO, Redmi, Nothing, Motorola, Lenovo and Google Pixel firmware packages, without downloading the firmware: it reads only the needed bytes over HTTP Range
(about 10 MB per OTA, whose full package is several GB). Results, one pair of files per brand, updated every day by a GitHub Actions workflow:
[`data/oneplus.md`](data/oneplus.md) / [`data/oneplus.json`](data/oneplus.json),
[`data/oppo.md`](data/oppo.md) / [`data/oppo.json`](data/oppo.json),
[`data/realme.md`](data/realme.md) / [`data/realme.json`](data/realme.json),
[`data/xiaomi.md`](data/xiaomi.md) / [`data/xiaomi.json`](data/xiaomi.json),
[`data/poco.md`](data/poco.md) / [`data/poco.json`](data/poco.json),
[`data/redmi.md`](data/redmi.md) / [`data/redmi.json`](data/redmi.json),
[`data/nothing.md`](data/nothing.md) / [`data/nothing.json`](data/nothing.json),
[`data/motorola.md`](data/motorola.md) / [`data/motorola.json`](data/motorola.json),
[`data/lenovo.md`](data/lenovo.md) / [`data/lenovo.json`](data/lenovo.json),
[`data/google.md`](data/google.md) / [`data/google.json`](data/google.json).
A searchable, filterable table of all of them is published with GitHub Pages: <https://luigimak.github.io/oem-kernel-build-version/> (source in [`docs/`](docs/)).

## Usage
```bash
python3 -m venv .venv && .venv/bin/pip install .       # '.[archive]' adds what `opkv archive` needs
opkv fetch      # update the local release catalog (roms.danielspringer.at API)
opkv discover   # find firmware missing from the catalog: OTA servers, Oxygen Updater, VioletToolBox, the lolinet mirror, Google's OTA page; then search the failed ones again
opkv run        # extract kernel/build of new firmware -> data/<brand>.json
opkv archive    # add Android 14+ OnePlus and Nothing firmware missing from the results (spike0en archives, boot.7z); --latest: Nothing, latest releases only
opkv report     # data/<brand>.md
opkv url <URL>  # a single OTA zip
```
`fetch`, `discover`, `run`, `archive` and `report` take `--brand oneplus|oppo|realme|xiaomi|poco|redmi|nothing|motorola|lenovo|google|all` (default `all`) and `--data-dir` (default `data`).
`discover` also takes `--no-ou`, `--no-violet` and `--no-scan` to skip a source or the new search of the failed firmware, and `--lolinet-days N`
(Motorola and Lenovo: look at what the mirror changed in the last N days, default 14; 0 = everything).
OnePlus from the 10 series onward, every OPPO, Realme, Xiaomi, POCO, Redmi, Nothing, Motorola, Lenovo and Google Pixel model, and only firmware from Android 14 onward (older rows are dropped). `run` is resumable.

A GitHub Actions workflow (`.github/workflows/update.yml`) runs `fetch`, `discover`, `run --retry-failed` and `report` every day and commits
the updated results to the default branch, then add the new Nothing firmware with `archive --brand nothing --latest` (the latest releases, listed from the repository's public feed: the GitHub API without a token is rate limited on a shared runner). For OnePlus `archive` is a manual command.

## Results
`data/<brand>.json` is a list of rows, one per firmware, sorted by device, model and build time:

| Field | Meaning |
|---|---|
| `id`, `origin` | row id and where the firmware was found (`catalog`, `ota-query`, `ota-scan`, `oxygen-updater`, `violettoolbox`, `spike0en-archive`, `lolinet`) |
| `brand`, `device` | brand (`OnePlus`, `OPPO`, `Realme`, `Xiaomi`, `POCO`, `Redmi`, `Nothing`, `Motorola`, `Lenovo`, `Google`) and device label without the brand (`13R`, `FIND X9`, `GT7 PRO`, `15T PRO`, `Phone (2a)`) |
| `model`, `region` | model code (`CPH2645`), region (`EU`, `GLO`, `IN`, `CN`, `NA`, …) |
| `version`, `ota_version`, `build_timestamp` | firmware version (`CPH2645_15.0.0.840(EX01)`), OTA version string, OTA build time |
| `android_version` | Android release, from the OTA metadata; for a firmware that could not be read, from its version |
| `ok`, `error` | whether the kernel string was extracted, and why not |
| `linux_version`, `kernel_release`, `build`, `compiler` | the `Linux version …` banner and its parts |
| `source` | where the banner was read: `payload.bin` or `boot.img` |
| `md5`, `size` | of the OTA package, when known |

`data/<brand>.md` groups the rows of a device that share kernel and build, oldest kernel build first.

## Notes
- Firmware URLs are never stored or logged (error messages are redacted).
- A firmware is identified by `(version, region)`, whichever source or id it came with; each model code gets one device label (the most common one).
- Full OTAs only; incremental ones return an error. OTAs without `payload.bin` fall back to `boot.img` in the zip.
- If the OTA has no metadata, the Android release is inferred from the OS version (OxygenOS/ColorOS 13+ major = Android release).
- Missing `md5`/`size` are filled from Oxygen Updater, the antirollchecker database or the OTA `Content-Length`; rows whose links expired may stay empty.
- Failed firmware (expired links, servers that refuse) are searched again through every source that allows it, a few each day; some stay failed for good.
- VioletToolBox lists older Chinese-market (CN) firmware only; it is the one source of that history for OPPO and Realme.
- The spike0en archives (`archive`) cover OnePlus and Nothing; OPPO and Realme come from the catalog, OTA Pulse and Oxygen Updater.
- Xiaomi, POCO and Redmi come from the catalog only: its links point to Xiaomi's own CDN (`bigota.d.miui.com`), or name the store page that
  announces a firmware, in which case the package is read from the same CDN path (`<version>/<ota version>.zip`). Their Android release
  comes from the dessert letter of the version (`OS3.0.311.0.WPSMIXM`: `W` = Android 16). The OTA servers, Oxygen Updater and
  VioletToolBox do not list these brands.
- Nothing has no catalog: its firmware (Phone and CMF Phone, one package per build, region `GLO`) is read from the boot images
  that the [spike0en/nothing_archive](https://github.com/spike0en/nothing_archive) releases publish; the archive states that its
  files are unmodified and taken from Nothing's own OTA servers, and that a release fits every regional variant of the device.
- Motorola and Lenovo come from the [lolinet](https://mirrors.lolinet.com) community mirror, which says its files are "collected from
  the Internet": they are not read from the manufacturers' servers. `discover` walks its directory pages (one request at a time, with a pause;
  after the first run only what changed lately). Motorola: retail channels (`RET*`, no carrier builds), device = codename (`AVR`), region = channel
  (`RETEU`), Android from the file name. Lenovo: the ZUI tablet `.zip` packages (the `.7z` ones can not be read in part), device named after
  the mirror folder, region `ROW` or `CN`.
- Google Pixel (Pixel 4a (5G) and later, the ones that got Android 14+) comes from Google's own page of
  [full OTA images](https://developers.google.com/android/ota): one request a day. Device = the name on the page (`Pixel 10 Pro`), version =
  `<codename>_<Android>_<build id>`, region = the carrier tags of the build (`GLOBAL` when it has none). Only the kernel banner of each package is read;
  no package or checksum is stored or republished.
- Beta tracks (`taste`) cannot be found by `discover`; they depend on the catalog.

## Android app
[`android/`](android/) is a small native app (Kotlin, Jetpack Compose, Android 8.0+) built around the device you own:
pick brand, device and region (for example *OnePlus 13 EU*) and it lists the firmware of exactly that device, newest version first, each with
its kernel and build date. The Android version and the kernel branch narrow the list down, and a firmware page shows the full `Linux version …`
string, with buttons to copy the kernel version and the build, and to share it. *All devices* keeps the whole table with search and filters, for questions across devices ("who has kernel 6.6.89?").
English and Italian; another language is a `res/values-xx/strings.xml` away.

- It reads the data file of every brand (`oneplus.json`, `oppo.json`, `realme.json`, `xiaomi.json`, `poco.json`, `redmi.json`, `nothing.json`, `motorola.json`, `lenovo.json`, `google.json`) from the Pages site when it starts (conditional requests, a copy is kept on the phone and works offline), so the app does not need a new release when the data changes.
- Mark any number of devices as favorites (the star next to the device): each is a one-tap shortcut, and you are notified when new firmware of that very device appears (checked twice a day on the phone; no account, no server of ours).
- Build and test: `cd android && ./gradlew assembleDebug testDebugUnitTest lintDebug` (JDK 17, Android SDK 36).
- Releases: a tag `app-vX.Y.Z` runs `android-release.yml`, which builds the signed APK and leaves it in a draft GitHub release.
  It needs the secrets `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` and `ANDROID_KEY_PASSWORD`.
- Check what you download: the APK is signed with a key only the maintainer holds, so it can only be updated by the maintainer's builds. The certificate SHA-256 is
  `1fd1591e1c47cdde316d77f9a4e30ecbffbb8c40ac4d2a83b9ef3748e1adb92f` (`apksigner verify --print-certs app.apk`), and `gh attestation verify app.apk --repo luigimak/oem-kernel-build-version`
  proves it was built by the release workflow; each release also lists the file's SHA-256 in `SHA256SUMS`. If the fingerprint differs, it is not this app.
- The app looks for a newer release once a day (it can be switched off in the settings) and only links to the release page: it never downloads or installs anything by itself.
- A new brand must also be added to `Brand` in `android/app/src/main/kotlin/io/github/oemkbv/data/Firmware.kt`.

## Development
```bash
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest                # no network: a local server stands in for the OTA CDN, the OTA servers and Oxygen Updater
.venv/bin/ruff check .
.venv/bin/mypy
```
CI runs the tests, ruff and mypy on every push; the app has its own workflow (`android.yml`: unit tests, lint, debug build).

## License and attribution
Copyright 2026 luigimak, licensed under the Apache License 2.0 (see [LICENSE](LICENSE) and [NOTICE](NOTICE)).

`src/opkv/ota_query.py` and `src/opkv/resolver.py` are derived from
[OTA Pulse](https://github.com/RemuruSama/OTA-Pulse) (Apache-2.0, Copyright 2026 OTA Pulse), translated to Python
and modified; each file header says so. The model list (OTA Pulse `devices/{oneplus,oppo,realme}.json`) is downloaded at runtime
and not redistributed here.

No code from the other sources below is copied. They are queried at runtime, and `data/*.json` and `data/*.md` only contain factual
metadata (versions, regions, md5, size) and the `Linux version …` string extracted from `boot.img`. No firmware image or
download URL is stored or redistributed. Several of these sources publish no license (Oxygen Updater, spike0en/oneplus_archive,
OnePlus-antirollchecker); this project is not affiliated with them or with OnePlus/OPPO/Realme. Firmware remains the property of
its owners. If you are a source owner and want something changed or removed, open an issue.

## How it talks to the services
`opkv` only reads public metadata and never logs in. To get answers it has to present itself as the clients those services expect:
- the OnePlus/OPPO/Realme OTA servers (`discover`) are queried the way the OnePlus updater does, with a placeholder device identity (no real IMEI or account) and the protocol implemented by OTA Pulse; the OTA CDN (`run`) is read with the headers of that client, about 10 MB per new package, never the whole firmware;
- the Oxygen Updater API is called with the User-Agent of the Oxygen Updater app, which is the only one it accepts;
- the VioletToolBox ROM API (`violettool.top/rom-api`, public, no login) is called as `opkv`: version lists once a day, and a download link asked for right before a package is read (it expires within minutes, points to the manufacturer's own CDN and is used in memory only). Its README asks developers to use it moderately, hence the pause between requests.

Volume is moderate and read-only: a daily run makes about a thousand OTA queries, a few thousand Oxygen Updater requests and a few hundred VioletToolBox ones (one at a time, with a pause), plus the packages that are new that day. This may not match the terms of use of those services; if you run it, you do so on your own responsibility, and if you maintain one of them and object, open an issue.

## Sources
- [roms.danielspringer.at](https://roms.danielspringer.at) — release catalog (`opkv fetch`).
- [OTA Pulse](https://github.com/RemuruSama/OTA-Pulse) (Apache-2.0) protocol and model list — OTA server queries (`opkv discover`).
- [Oxygen Updater](https://github.com/oxygen-updater/os-updater) API — extra full-OTA releases, md5 and size.
- [spike0en/oneplus_archive](https://github.com/spike0en/oneplus_archive) — historical firmware: the `boot.7z` asset of each release is downloaded temporarily and read (`opkv archive`). Its `ROW` region is recorded as `GLO`.
- [VioletToolBox](https://github.com/Smart-Paocai/VioletToolBox) ROM API (the project is GPL-3.0; only its public HTTP API is called, none of its code is used) — older Chinese-market firmware of OnePlus, OPPO and Realme.
- [OnePlus-antirollchecker](https://github.com/Bartixxx32/OnePlus-antirollchecker) `database.json` — md5 checksums.
