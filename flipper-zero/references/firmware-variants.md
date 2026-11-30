# Firmware variants: building and installing for Official, Momentum and Unleashed

Read this whenever an app must run on Momentum or Unleashed (or on several firmwares), when a user
reports "API mismatch", "ApiTooOld/ApiTooNew", "MissingImports", or asks which `.fap` to install.
It explains the loader's two checks, how to set up one SDK per firmware, and how to write code
that compiles everywhere. Helper: `scripts/fzbuild.py` (setup/build/detect/launch/inspect).

## Contents
1. [Why one .fap does not fit all](#1-why-one-fap-does-not-fit-all)
2. [The three firmwares at a glance](#2-the-three-firmwares-at-a-glance)
3. [Workflow with fzbuild.py](#3-workflow-with-fzbuildpy)
4. [Doing it by hand with ufbt](#4-doing-it-by-hand-with-ufbt)
5. [Writing portable code](#5-writing-portable-code)
6. [Known API differences](#6-known-api-differences)
7. [Distributing builds](#7-distributing-builds)
8. [Other forks and custom builds](#8-other-forks-and-custom-builds)

## 1. Why one .fap does not fit all

A `.fap` is an ELF file with a manifest recording the API version of the SDK it was built with.
When it is opened, the firmware loader (`lib/flipper_application/`, identical logic in all three
firmwares) does two checks:

| Step | Check | Failure shown on the Flipper |
|---|---|---|
| Preload | app API **major** == firmware API major (the minor is *not* compared) | app major < fw major: `Update Application to use with this Firmware (ApiTooOld)` · app major > fw major: `Update Firmware to use with this Application (ApiTooNew)` |
| Load | every imported symbol exists in the firmware's export table (resolved **by name**) | `Update Firmware to use with this Application (MissingImports)` (Momentum words it `Update Application or Firmware to compatible versions (MissingImports)`) |

How each firmware reacts to a major mismatch (verified in each fork's
`applications/services/loader/loader.c`):

| Firmware | On API major mismatch |
|---|---|
| Official | Refuses with the ApiTooOld / ApiTooNew message above |
| Momentum | Maps the app first; if every import resolves, shows **`App Too New`/`App Too Old`, `APP:88 > FW:87`, `This app might not work`, `Continue anyways?`** (Cancel / Continue); otherwise the load error |
| Unleashed | Shows the same dialog with only a **Continue** button (Back cancels) |

Continuing on a fork can work, but signatures are not checked, so it can also crash later. Tell
users the dialog means "rebuild with this firmware's SDK", not "press Continue".

Consequences:
- Firmwares with different API majors don't share `.fap`s reliably, even for a hello-world.
- Same major + all imported functions present → the app loads, even if the minor versions differ.
- Symbols are matched by name only. If a fork changed a function's signature, the loader will not
  notice and the app can misbehave at runtime. This is why the safe practice is **one build per
  firmware, with that firmware's SDK**, rather than relying on cross-loading.

## 2. The three firmwares at a glance

Snapshot taken 2026-11-30. Versions move every few weeks, so check the live values with
`fzbuild.py status` (local SDKs) and `fzbuild.py detect` (connected device) instead of trusting
this table.

| | Official | Momentum | Unleashed |
|---|---|---|---|
| ufbt index URL | `https://update.flipperzero.one/firmware/directory.json` (ufbt default) | `https://up.momentum-fw.dev/firmware/directory.json` | `https://up.unleashedflip.com/directory.json` |
| Channels | `release`, `rc`, `dev` | `release`, `dev` (no rc) | `release`, `rc` (often empty), `dev` |
| Release SDK / API | 1.5.1 / **88.2** | mntm-012 / **87.1** | unlshd-095 / **88.26** |
| `firmware_origin_fork` (device_info) | `Official` | `Momentum` | `Unleashed` |
| Compile-time macro (from the SDK) | `FW_ORIGIN_Official` | `FW_ORIGIN_Momentum` | `FW_ORIGIN_Unleashed` |
| Exported app API vs Official | baseline (3059 symbols) | +164 functions, lacks 5 official ones, 1 signature differs | strict superset (+298 functions) |
| Hosts ufbt downloads from | update.flipperzero.one | up.momentum-fw.dev (+ update.flipperzero.one for the toolchain) | up.unleashedflip.com, unleashedflip.com (+ update.flipperzero.one for the toolchain) |

What that meant on 2026-11-30:
- **Official ↔ Unleashed** share major 88. An Official build loads on Unleashed, and an Unleashed
  build loads on Official only if it uses no Unleashed-only function. Still build separately for
  each when you can.
- **Momentum** was on major 87, so neither of the others' builds load on it and vice versa. That
  is a snapshot, not a rule: compare majors each time.
- A device on a `dev` or `rc` channel may be on a different API than `release`. Install the SDK
  for the same channel (`fzbuild.py setup --channel dev`).
- The API also moves between releases of the same fork (mntm-011 was 86.0, mntm-012 is 87.1;
  unlshd-094 was 88.19), so match the device's exact version, not just its fork. For an older
  release, point ufbt at that release's SDK zip (the `--url` mode needs `--hw-target f7`):
  - Official: `https://update.flipperzero.one/builds/firmware/<version>/flipper-z-f7-sdk-<version>.zip`
  - Momentum: `https://up.momentum-fw.dev/builds/firmware/mntm-0XX/flipper-z-f7-sdk-mntm-0XX.zip`
  - Unleashed: `https://unleashedflip.com/fw/unlshd-0XX/flipper-z-f7-sdk-unlshd-0XX.zip`
  The exact URL of every file is listed in the fork's `directory.json`.

## 3. Workflow with fzbuild.py

`scripts/fzbuild.py` keeps one ufbt home per firmware under `~/.ufbt-fw/` (override with
`--root` or `FZ_SDK_ROOT`). The ARM toolchain (~1.2 GB unpacked) is downloaded once into
`~/.ufbt-fw/toolchain/` and shared through `FBT_TOOLCHAIN_PATH`. Each SDK adds ~65–90 MB.
Needs Python 3.9+ and `pip install ufbt`. `detect` and `launch --fw auto` also need `pyserial`.

```bash
python3 fzbuild.py setup                      # all three, release channel
python3 fzbuild.py setup --fw momentum --channel dev
python3 fzbuild.py status                     # versions + API of installed SDKs
cd my_app && python3 /path/to/fzbuild.py build   # -> dist/official|momentum|unleashed/<appid>.fap
python3 fzbuild.py detect                     # what is the connected Flipper running?
python3 fzbuild.py launch my_app              # detect firmware, build with matching SDK, upload, start
python3 fzbuild.py inspect some_app.fap       # will this .fap load on each installed firmware?
python3 fzbuild.py run --fw unleashed -- vscode_dist   # any ufbt command with a chosen SDK
```

Notes:
- `build` prints a per-firmware table and the compiler errors for the firmwares that fail. For an
  "implicit declaration" error it checks the SDK: if the function is exported, it names the header
  to include; if not, it suggests a `FW_ORIGIN_*` guard (see §5).
- `launch` uses `ufbt launch`, which copies the app to `/ext/apps/<fap_category>/<appid>.fap`,
  closes the running app and opens the new one. If the device's API major differs from the
  installed SDK, it stops: update the SDK (`setup`) or the device firmware, whichever is older.
- `inspect` reads the `.fap` manifest and its imported symbols, then repeats the loader's checks
  against each installed SDK's `api_symbols.csv`. Use it on `.fap` files downloaded from elsewhere.
- A `.env` file created by `ufbt dotenv_create` in the app folder overrides `UFBT_HOME`, so
  `fzbuild.py` refuses to run there until it is renamed.
- Only one program can hold the Flipper's serial port. Close qFlipper and lab.flipper.net first.

Without the script, install manually: copy `dist/<firmware>/<appid>.fap` to
`/ext/apps/<Category>/` on the SD card (qFlipper file manager, SD card reader, or
`flipper_serial.py install-fap`), then open it from **Apps → <Category>**.

## 4. Doing it by hand with ufbt

ufbt keeps its state in `UFBT_HOME` (default `~/.ufbt`). Use one home per firmware:

```bash
# Linux / macOS
export FBT_TOOLCHAIN_PATH=~/.ufbt-fw          # share one toolchain (optional)
UFBT_HOME=~/.ufbt-fw/momentum ufbt update --index-url=https://up.momentum-fw.dev/firmware/directory.json --channel=release
UFBT_HOME=~/.ufbt-fw/momentum ufbt            # build in the app folder
UFBT_HOME=~/.ufbt-fw/momentum ufbt launch     # build + upload + run
```

```powershell
# Windows PowerShell
$env:UFBT_HOME = "$HOME\.ufbt-fw\unleashed"
ufbt update --index-url=https://up.unleashedflip.com/directory.json --channel=release
ufbt
```

Switching a single home between firmwares (`ufbt update --index-url=...` on the default home)
works too, but every switch re-downloads the SDK and forgets the previous one. ufbt also
remembers the last index URL, so a plain `ufbt update` afterwards stays on the fork: pass
`--index-url=https://update.flipperzero.one/firmware/directory.json` to go back to Official. Separate homes are
faster and avoid building with the wrong SDK by mistake. `ufbt status` shows which SDK a home holds.

Other `ufbt update` modes: `--branch <name>` (dev builds of a branch), `--url <sdk.zip>` (add
`--hw-target f7`, it can't be inferred), `--local <sdk.zip>`.

## 5. Writing portable code

1. **Prefer the official API.** Code that uses only official functions compiles on all three
   firmwares (except the few functions Momentum lacks, see §6) and loads on Unleashed even from an
   Official build.
2. **Use the SDK's origin macro for firmware-specific code.** Each SDK passes
   `-DFW_ORIGIN_<Origin>` to every app build (from `sdk_headers/sdk.opts`):

   ```c
   #include <gui/modules/submenu.h>

   static void menu_remove_last(Submenu* submenu, uint32_t index) {
   #if defined(FW_ORIGIN_Unleashed) || defined(FW_ORIGIN_Momentum)
       submenu_remove_item(submenu, index); // only these forks export it
   #else
       UNUSED(index);
       submenu_reset(submenu); // official fallback: rebuild the menu instead
   #endif
   }
   ```

   Guard with the macro of the firmware that *has* the function, and give the others a fallback.
   Don't key off API numbers in the preprocessor: no SDK exposes them as macros.
3. **Runtime check (rarely needed).** Builds are per firmware anyway, but for logging or "about"
   screens, `version_get_firmware_origin(furi_hal_version_get_firmware_version())` returns
   `"Official"`, `"Momentum"` or `"Unleashed"` (exported by all three; needs
   `#include <furi_hal_version.h>` and `#include <toolbox/version.h>`).
4. **Check every target.** Run `fzbuild.py build` (or the CI matrix in §7) before shipping. A
   function you think is "standard" may be missing from one fork.

## 6. Known API differences

Diff of the exported app API (`api_symbols.csv`), release SDKs of 2026-11-30. Regenerate for
newer SDKs by comparing the `+` rows of `<home>/current/sdk_headers/f7_sdk/targets/f7/api_symbols.csv`.

**Momentum lacks these official symbols** (don't use them in portable code):
`canvas_get_buffer`, `canvas_get_buffer_size`, `gui_view_port_send_to_back`,
`view_dispatcher_check_id`, `mf_desfire_send_chunks`, variable
`subghz_device_cc1101_preset_2fsk_dev12khz_async_regs`.

**Signature difference:** `widget_add_text_box_element` returns `void` on Official/Unleashed and
`WidgetElement*` on Momentum. Calling it as a statement (ignoring the result) is portable.

**Momentum-only highlights** (+164 functions): `rgb_backlight_*` (RGB backlight mod),
`momentum_settings_save`, `gui_set_hide_statusbar`, `gui_is_lockdown`, `submenu_add_lockable_item`,
`submenu_remove_item`, `submenu_set_orientation`, `variable_item_list_set_header`,
`variable_item_set_locked`, `canvas_draw_icon_animation_ex`, `elements_scrollbar_horizontal`,
`storage_virtual_*` (mount disk images), `storage_common_rename_safe`, `name_generator_make_*`,
`furi_hal_usb_ccid_*` (smart-card USB class), `furi_hal_rtc_get/set_alarm`, `expansion_is_connected`,
extra NFC protocols (EMV, NTAG4xx, Type 4 Tag, ISO15693-3 listener) and Sub-GHz helpers.

**Unleashed-only highlights** (+298 functions): `canvas_set_orientation`/`get_orientation`,
`canvas_draw_icon_bitmap`, `canvas_current_font_width`, `submenu_add_lockable_item`,
`submenu_remove_item`, `submenu_set_orientation`, `loading_set_text`/`set_progress`,
`view_dispatcher_show_loading`, `desktop_*`/`bt_settings_*`/`expansion_settings_*` (settings APIs),
`gps_*`, `network_*`, `t5577_*` and `lfrfid_*` write helpers, `ibutton_*` settings, `furi_hal_rtc_*_alarm`,
`furi_hal_subghz_is_tx_allowed`, and the same extra NFC protocols as Momentum plus Texkom.

Same name in both forks ≠ same behavior: when you use a fork-only function, test on that firmware.

## 7. Distributing builds

- **Name release files by firmware**, e.g. `myapp-official-api88.2.fap`, `myapp-momentum-api87.1.fap`,
  so users pick the right one. Tell them how to check their firmware: **Settings → About** on the
  device, or `info device` in the CLI (`firmware.origin.fork`, `firmware.api.major/minor`).
- **CI:** both app templates (`assets/templates/*/.github/workflows/build.yml`) build a matrix of the
  three firmwares with `flipperdevices/flipperzero-ufbt-action@v0.1` (`sdk-index-url` +
  `sdk-channel` inputs) and upload one artifact per firmware. A weekly schedule catches SDK API
  changes before users do.
- **Flipper Apps Catalog** (lab.flipper.net, mobile app) builds submitted apps with the official
  SDK. Those builds follow the rules of §1 on forks: fine where the API major matches and every
  import exists, refused otherwise. Publish fork builds yourself (e.g. GitHub releases) when you
  use fork-only APIs or a fork's API major differs.
- After a firmware update, a user's installed `.fap`s may show ApiTooOld: they need a rebuild
  against the new SDK. Point them to the latest release for their firmware.

## 8. Other forks and custom builds

- A fork that publishes a ufbt-compatible `directory.json` works with
  `ufbt update --index-url=<url>`. Add it to the `FIRMWARES` table at the top of `fzbuild.py`
  (name, `firmware_origin_fork` value, index URL) to get setup/build/detect/launch support.
- Otherwise, build the SDK from that firmware's source tree (`./fbt` produces an SDK zip as part of
  its dist targets; check the fork's docs), then `ufbt update --local path/to/flipper-z-f7-sdk-*.zip`.
- A user who compiled their own firmware should build apps with that tree's `./fbt fap_<appid>`
  (or its SDK zip), since its API may match no published SDK.
