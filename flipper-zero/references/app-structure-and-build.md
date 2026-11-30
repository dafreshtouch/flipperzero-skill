# App structure, manifest and build (ufbt)

What a `.fap` project looks like, every `application.fam` field that matters for external apps,
the ufbt commands, where files end up on the SD card, how API versions decide whether an app
loads, and the basics of logging, debugging and publishing. Read it when creating, configuring,
building or installing an app. For several firmwares at once see `firmware-variants.md`.

## Contents
1. [Project layout](#1-project-layout)
2. [application.fam](#2-applicationfam)
3. [Entry point](#3-entry-point)
4. [Images: images/ to `<appid>_icons.h`](#4-images-images-to-appid_iconsh)
5. [Files on the SD card: install path, app data, bundled assets](#5-files-on-the-sd-card)
6. [Libraries and sources](#6-libraries-and-sources)
7. [Complete example (compile-verified)](#7-complete-example)
8. [ufbt commands](#8-ufbt-commands)
9. [SDK management (`ufbt update`)](#9-sdk-management)
10. [API versions and compatibility](#10-api-versions-and-compatibility)
11. [Logging and debugging](#11-logging-and-debugging)
12. [Publishing to the Flipper Apps Catalog](#12-publishing-to-the-flipper-apps-catalog)
13. [Variant notes (Momentum / Unleashed)](#13-variant-notes-momentum--unleashed)

## 1. Project layout

`ufbt create APPID=my_app` (or `ufbt vscode_dist create APPID=my_app`) in an empty folder creates:

```
my_app/
├── application.fam          # manifest (Python syntax)
├── my_app.c                 # entry point my_app_app()
├── my_app.png               # 10x10 1-bit menu icon (fap_icon)
├── images/.gitkeep          # PNGs here become I_<name> symbols (fap_icon_assets="images")
└── .github/workflows/build.yml   # flipperzero-ufbt-action, builds for dev + release SDK channels
```

`ufbt vscode_dist` adds `.vscode/` (tasks, launch configs for ST-Link/CMSIS-DAP/Black Magic/J-Link),
`.clang-format`, `.clangd`, `.editorconfig`, `.gitignore`. `APPID` must match `^[a-z0-9_]+$`.

Build output (`ufbt` with no target):
- `dist/<appid>.fap`: the installable file.
- `dist/debug/<appid>_d.elf`: unstripped ELF for gdb.
- `.vscode/compile_commands.json`: for clangd/IntelliSense.
- Intermediates live in `$UFBT_HOME/build/<appid>/` (default `~/.ufbt/build/`), not in the project:
  generated `<appid>_icons.c/.h`, `<appid>.impsyms` (imported symbols), `<appid>_d.elf.map`.

Code is compiled with `-Wall -Wextra -Werror -Wdouble-promotion -Wundef -fsingle-precision-constant
-Os` and `-DFURI_NDEBUG -DNDEBUG`, so `furi_assert()` is compiled out in your app (`furi_check()` is
not). The SDK also defines `FW_ORIGIN_Official` (or `_Momentum`/`_Unleashed`) and
`FAP_VERSION="<fap_version>"`. See `troubleshooting.md` for the warnings that most often fail builds.

## 2. application.fam

One `App(...)` call per app (a file may hold several, e.g. an app plus its plugins). Only `appid`
and `apptype` are mandatory, but an installable app needs the fields in the first block.

| Field | Default | Notes |
|---|---|---|
| `appid` | (required) | `^[a-z0-9_]+$`, unique. Names the output file `<appid>.fap`, the icon header `<appid>_icons.h`. Invalid → `Failed parsing manifest ... Invalid appid` warning and nothing builds. |
| `apptype` | (required) | `FlipperAppType.EXTERNAL` for a normal app. `PLUGIN` for a `.fal` loaded by a host app (no `stack_size`, `requires=[host_appid]` mandatory). Other types (`APP`, `SERVICE`, `SETTINGS`, `MENUEXTERNAL`, ...) are for firmware builds. |
| `name` | `""` | Shown in Apps menu. ASCII only (non-ASCII fails with `UnicodeEncodeError`), stored in a 32-byte field: keep it ≤ 31 chars. |
| `entry_point` | none | Exact C function name (see §3). |
| `stack_size` | `2048` | Bytes for the app thread (`uint16_t`, so < 64 KB). Template uses `2 * 1024`; GUI apps doing storage/FlipperFormat work commonly use `4 * 1024`. Too small → crash; too big → less heap. |
| `fap_category` | `""` | Subfolder under `/ext/apps/`: `fap_category="Tools"` installs to `/ext/apps/Tools/<appid>.fap` and appears under **Apps → Tools**. Any string works for the firmware; the catalog accepts `Sub-GHz`, `RFID`, `NFC`, `Infrared`, `GPIO`, `iButton`, `USB`, `Games`, `Media`, `Tools`, `Bluetooth`. Firmware examples use `Examples`/`Debug`. Avoid `assets`: the Apps browser hides folders with that name. |
| `fap_icon` | none | Path to a 10x10 PNG, 1-bit (black = drawn pixel). Wrong size fails: `Flipper app icon must be 10x10 pixels, but 12x10 was given`. |
| `fap_version` | `"0.1"` | String `"1.2"` or tuple `(1, 2)`. Only major.minor are stored. A float (`1.2`) fails on the official SDK with the cryptic `TypeError: 'float' object is not iterable`. Exposed to C as `FAP_VERSION`. |
| `fap_description`, `fap_author`, `fap_weburl` | `""` | Metadata; the catalog maps `short_description` ↔ `fap_description`. |
| `fap_icon_assets` | none | Folder of PNGs compiled into `<appid>_icons.h` (§4). Template sets `"images"`. |
| `fap_icon_assets_symbol` | appid | Changes the generated header/bundle name to `<symbol>_icons.h`. |
| `fap_file_assets` | none | Folder embedded in the `.fap` and unpacked to the app's assets dir on launch (§5). |
| `fap_libs` | `[]` | Extra SDK static libs to link (they add size and RAM): e.g. `"mbedtls"`, `"u8g2"`, `"music_worker"`, `"infrared"`, `"ble_profile"`, `"hwdrivers"`. Names = `lib*.a` in `$UFBT_HOME/current/lib/`. |
| `fap_private_libs` | `[]` | `Lib(name=..., fap_include_paths=["."], sources=["*.c*"], cflags=[], cdefines=[], cincludes=[])`; sources live in `lib/<name>/` (§6). |
| `sources` | `["*.c*"]` | Recursive globs; `"!x"` excludes. `lib/` is always excluded (reserved for private libs). |
| `cdefines` | `[]` | For external apps: defines used when compiling this app. |
| `requires` | `[]` | For EXTERNAL apps informational (official examples list `"gui"`); for PLUGIN the host appid. |
| `targets` | `["all"]` | e.g. `["f7"]` (Flipper Zero). |
| `fap_extbuild`, `fal_embedded` | | External build steps (`ExtFile(path=..., command=...)`); embed a PLUGIN in its host `.fap`. |

`flags`, `icon`, `order`, `sdk_headers`, `provides`, `conflicts` are for firmware components.
`resources` is rejected for EXTERNAL apps on the official SDK (use `fap_file_assets`).

## 3. Entry point

```c
int32_t my_app_app(void* p);   // name must equal entry_point; non-static; returns exit code
```

- `p` is `const char*` args or `NULL`. Launched from the Apps menu it is `NULL`; `loader open
  /ext/apps/Tools/my_app.fap /ext/some/file` (CLI) or file-browser associations pass a string. The
  loader `strdup`s it and frees it after you return.
- Mismatched name → link error `--gc-sections requires a defined symbol root specified by -e or -u`.
  `static` → `defined but not used [-Werror=unused-function]`.
- C++: wrap the entry in `extern "C"`.
- When it returns, the loader joins the thread, waits for pending notifications, then unloads the
  FAP code from RAM. Anything still pointing into your code (timers, threads, pubsub subscriptions,
  ISR callbacks) must be stopped and freed before returning.

## 4. Images: images/ to `<appid>_icons.h`

Every PNG under the `fap_icon_assets` folder (recursive) is converted to 1-bit (dark = drawn pixel),
compressed and exported as a `const Icon`:

| Source | Symbol |
|---|---|
| `images/logo_32x16.png` | `I_logo_32x16` |
| `images/arrow-left_5x9.png` | `I_arrow_left_5x9` (`-` and `.` become `_`) |
| `images/spinner_8x8/frame_00.png ...` + a `frame_rate` file containing e.g. `4` | `A_spinner_8x8` (animated; frames sorted by name, all the same size) |

Use with `#include "<appid>_icons.h"` and `canvas_draw_icon(canvas, x, y, &I_logo_32x16)`;
animations via `icon_animation_alloc(&A_spinner_8x8)` (see `gui.md`). Naming rules that break
builds: spaces or other non-identifier characters in a file name, and the same file name in two
subfolders (the folder is not part of the symbol: `redefinition of 'I_dup'`). Keep PNGs opaque
black-on-white; the name suffix `_WxH` is a convention, not parsed.

The official SDK ships no `assets_icons.h`, so firmware icons (`I_ButtonCenter_7x7`...) are not
available: draw your own into `images/`. (Momentum's SDK does ship it, §13.)

## 5. Files on the SD card

| What | Path | How |
|---|---|---|
| The app | `/ext/apps/<fap_category>/<appid>.fap` | `ufbt launch`, qFlipper, SD reader |
| App data (settings, saves) | `/ext/apps_data/<name>/` | `APP_DATA_PATH("file.txt")` → `"/data/file.txt"` |
| Bundled read-only assets | `/ext/apps_assets/<name>/` | `APP_ASSETS_PATH("x.txt")` → `"/assets/x.txt"` + `fap_file_assets` |

- `/data` and `/assets` are aliases resolved by the storage service from the calling thread's app
  ID. Threads you create inherit it. `/ext/apps_data/<name>/` is created on the first file/dir open.
- `<name>` is the `.fap` **file name without extension**, not the manifest appid (loader:
  `path_extract_filename_no_ext`). ufbt names the file `<appid>.fap`; if a user renames the file,
  the app gets a new, empty data folder.
- `fap_file_assets="files"`: `files/levels/l1.txt` is embedded and unpacked to
  `/ext/apps_assets/<name>/levels/l1.txt` on launch whenever its hash differs from
  `.assets.signature`. The folder is **deleted and rewritten** then, so never save user data there.
- Moving data from an old hard-coded folder: `storage_common_migrate(storage, src_dir, dst_dir)` moves
  the contents (renaming conflicts) and deletes the source on success.
- Details on file APIs: `storage-and-data.md`.

## 6. Libraries and sources

- All `*.c*` files below the app folder are compiled (recursive), except `lib/` and `"!"`-excluded
  paths. The app root and the build dir are on the include path, so `#include "views/foo.h"` works.
- **Private library**: put sources in `lib/<name>/`, declare `fap_private_libs=[Lib(name="<name>")]`.
  Its folder joins the include path. Use `cflags=["-Wno-error"]` for third-party code. Code in `lib/`
  without a `Lib()` entry is silently not built (undefined references at link).
- **Calling the firmware**: only symbols marked `+` in
  `$UFBT_HOME/current/sdk_headers/f7_sdk/targets/f7/api_symbols.csv` exist at runtime. Some
  libc functions are `-`; verified failing: `sprintf`, `vsprintf`, `strcat`, `strncat`, `strtok`,
  `strndup`, `qsort`, `bsearch` (APPCHK error, `troubleshooting.md` §3). Use `snprintf`, `strlcat`,
  `FuriString`, your own sort.
  `printf`/`snprintf`/`vsnprintf`/`puts` are wrapped by the firmware and fine; libm (`sqrtf`,
  `floorf`, `sinf`...) is linked statically into the `.fap`.
- **Extra defines from the command line**: `ufbt --extra-define=MY_FLAG=1`.

## 7. Complete example

Builds unchanged on official 1.5.1 (API 88.2), Momentum mntm-012 (87.1) and Unleashed unlshd-095
(88.26). Runtime behavior was not tested on hardware. Files: `application.fam` as below,
`demo_app.png` (10x10), `images/logo_32x16.png`, `images/arrow-left_5x9.png`,
`images/spinner_8x8/frame_00..02.png` + `frame_rate`, `files/levels/level1.txt`,
`lib/mylib/mylib.{c,h}` (`int32_t mylib_add(int32_t a, int32_t b)`).

```python
App(
    appid="demo_app",
    name="Demo App",
    apptype=FlipperAppType.EXTERNAL,
    entry_point="demo_app_main",
    stack_size=4 * 1024,
    fap_category="Tools",
    fap_version="1.2",
    fap_icon="demo_app.png",
    fap_icon_assets="images",
    fap_file_assets="files",
    fap_description="Shows the layout of a FAP project",
    fap_author="you",
    fap_weburl="https://example.com/demo_app",
    fap_private_libs=[
        Lib(name="mylib", cflags=["-Wno-error"]),
    ],
)
```

```c
#include <furi.h>
#include <gui/gui.h>
#include <gui/icon_animation.h>
#include <storage/storage.h>
#include <mylib.h> // from lib/mylib (fap_private_libs adds it to the include path)

#include "demo_app_icons.h" // generated from images/ -> I_logo_32x16, I_arrow_left_5x9, A_spinner_8x8

#define TAG "DemoApp"

typedef struct {
    FuriMessageQueue* input_queue;
    ViewPort* view_port;
    Gui* gui;
    IconAnimation* spinner;
} DemoApp;

static void demo_draw_callback(Canvas* canvas, void* ctx) {
    DemoApp* app = ctx;
    canvas_clear(canvas);
    canvas_draw_icon(canvas, 0, 0, &I_logo_32x16);
    canvas_draw_icon(canvas, 0, 20, &I_arrow_left_5x9);
    canvas_draw_icon_animation(canvas, 40, 0, app->spinner);
    canvas_draw_str(canvas, 0, 50, "v" FAP_VERSION);
}

static void demo_input_callback(InputEvent* event, void* ctx) {
    DemoApp* app = ctx;
    // Runs in the GUI thread: never block here, just hand the event over.
    furi_message_queue_put(app->input_queue, event, 0);
}

static void demo_spinner_callback(IconAnimation* instance, void* ctx) {
    UNUSED(instance);
    DemoApp* app = ctx;
    view_port_update(app->view_port);
}

static void demo_storage(void) {
    Storage* storage = furi_record_open(RECORD_STORAGE);
    File* file = storage_file_alloc(storage);

    // Bundled read-only data: files/levels/level1.txt -> /ext/apps_assets/demo_app/levels/level1.txt
    char buf[32] = {0};
    if(storage_file_open(file, APP_ASSETS_PATH("levels/level1.txt"), FSAM_READ, FSOM_OPEN_EXISTING)) {
        size_t n = storage_file_read(file, buf, sizeof(buf) - 1);
        FURI_LOG_I(TAG, "asset (%zu bytes): %s", n, buf);
    } else {
        FURI_LOG_E(TAG, "asset open failed: %s", storage_file_get_error_desc(file));
    }
    storage_file_close(file);

    // User data: /ext/apps_data/demo_app/settings.txt (folder auto-created)
    if(storage_file_open(file, APP_DATA_PATH("settings.txt"), FSAM_WRITE, FSOM_CREATE_ALWAYS)) {
        storage_file_write(file, "x=1\n", 4);
    }
    storage_file_close(file);

    storage_file_free(file);
    furi_record_close(RECORD_STORAGE);
}

int32_t demo_app_main(void* p) {
    const char* args = p; // NULL from the menu; a string (e.g. a file path) from `loader open` / file browser
    FURI_LOG_I(TAG, "start, args=%s, 2+3=%ld", args ? args : "(none)", mylib_add(2, 3));

    demo_storage();

    DemoApp* app = malloc(sizeof(DemoApp));
    app->input_queue = furi_message_queue_alloc(8, sizeof(InputEvent));
    app->spinner = icon_animation_alloc(&A_spinner_8x8);
    icon_animation_set_update_callback(app->spinner, demo_spinner_callback, app);

    app->view_port = view_port_alloc();
    view_port_draw_callback_set(app->view_port, demo_draw_callback, app);
    view_port_input_callback_set(app->view_port, demo_input_callback, app);
    app->gui = furi_record_open(RECORD_GUI);
    gui_add_view_port(app->gui, app->view_port, GuiLayerFullscreen);
    icon_animation_start(app->spinner);

    InputEvent event;
    bool running = true;
    while(running) {
        if(furi_message_queue_get(app->input_queue, &event, FuriWaitForever) == FuriStatusOk) {
            if(event.type == InputTypeShort && event.key == InputKeyBack) running = false;
        }
    }

    // Teardown in reverse order. The GUI must forget the view port before it is freed.
    icon_animation_stop(app->spinner);
    view_port_enabled_set(app->view_port, false);
    gui_remove_view_port(app->gui, app->view_port);
    view_port_free(app->view_port);
    furi_record_close(RECORD_GUI);
    icon_animation_free(app->spinner);
    furi_message_queue_free(app->input_queue);
    free(app);
    return 0;
}
```

This app uses a plain message-queue loop, so `loader close` (and therefore a second `ufbt launch`)
cannot stop it: exit it on the device first. Apps built on `ViewDispatcher`/`FuriEventLoop` stop on
`loader close`.

## 8. ufbt commands

Run in the app folder. `UFBT_HOME` picks the SDK (default `~/.ufbt`); a `.env` file in the folder
(`ufbt dotenv_create`) can set it per project.

| Command | Does |
|---|---|
| `ufbt` | Build every app in the folder → `dist/`, refresh `compile_commands.json`. |
| `ufbt build` / `ufbt fap_<appid>` / `ufbt faps` | Build one app (needs `APPID=` if the .fam has several) / that app / all. |
| `ufbt launch [APPID=x]` | Build, upload to `/ext/apps/<category>/<appid>.fap`, `loader close`, `loader open <path>`. |
| `ufbt -c` | Delete build artifacts (`dist/`, build dir). Not `ufbt clean`, which deletes the SDK. |
| `ufbt create APPID=x` / `ufbt vscode_dist` | Scaffold / write VS Code + clang config. |
| `ufbt cdb` | Regenerate `.vscode/compile_commands.json`. |
| `ufbt lint` / `ufbt format` | clang-format check / reformat C sources (uses the SDK's `.clang-format`). |
| `ufbt cli` | Interactive serial CLI (`FLIP_PORT=/dev/ttyACM0` if several devices). |
| `ufbt flash_usb` (= `flash_usb_full`) | Install the firmware that matches this SDK (full update package with resources) over USB. |
| `ufbt flash` / `jflash` | Flash that firmware over SWD (`SWD_TRANSPORT=auto|cmsis-dap|stlink|blackmagic_usb|blackmagic_wifi`). |
| `ufbt debug` / `ufbt blackmagic` | gdb on the SDK's `firmware.elf` via OpenOCD / Black Magic, with FAP symbol loading. |
| `ufbt debug_other OTHER_ELF=...` | gdb on another ELF. |
| `ufbt fap_<appid>_list` | Disassembly listing `$UFBT_HOME/build/<appid>_d.lst`. |
| `ufbt get_apiversion` | Print the SDK API version (e.g. `88.2`). |
| `ufbt devboard_flash` | Update the Wi-Fi devboard firmware. |
| `eval "$(ufbt -s env)"` | Put the toolchain (`arm-none-eabi-*`) on PATH in your shell. |

Variables (`NAME=value` on the command line): `VERBOSE=1` (full compiler lines), `FORCE=1`,
`APPID=`, `FLIP_PORT=`, `SWD_TRANSPORT=`, `BLACKMAGIC=`, `OPENOCD_OPTS=`, `ARGS=` (extra script
args), `STRICT_FAP_IMPORT_CHECK=no` (turn unresolved-symbol errors into warnings; the app still won't
load). `ufbt -h` lists them.

## 9. SDK management

Bootstrap subcommands (handled by the `ufbt` Python package, not SCons):

```bash
ufbt update                         # re-deploy using the LAST mode/channel/index-url of this UFBT_HOME
ufbt update --channel=release       # or dev | rc
ufbt update --branch=<branch>       # dev builds of a branch (--index-url sets the branch root)
ufbt update --url=<sdk.zip> --hw-target=f7      # or --local=<sdk.zip> --hw-target=f7
ufbt update --index-url=https://up.momentum-fw.dev/firmware/directory.json --channel=release
ufbt status [--json] [version|sdk_dir|...]      # what is deployed
ufbt clean [--downloads | --purge]  # remove SDK / downloads / whole UFBT_HOME
ufbt dotenv_create [--state-dir .ufbt]          # per-project UFBT_HOME via .env
```

Global flags: `-d/--ufbt-home`, `-f/--force`, `--verbose`. `ufbt update` remembers the previous
index URL: going back to the official SDK from a Momentum or Unleashed one needs
`--index-url=https://update.flipperzero.one/firmware/directory.json` explicitly. One `UFBT_HOME`
per firmware avoids this entirely (`firmware-variants.md` §3–4).

## 10. API versions and compatibility

An SDK has an API version `major.minor` (`ufbt get_apiversion`; on the device `info device` →
`firmware.api.major/minor`). The minor grows when functions are added; the major grows on removals
or signature changes. The loader (`lib/flipper_application/`) checks, in this order:

1. Hardware target equal (f7), else `HW Target Mismatch`.
2. **App major == firmware major.** App major smaller → `Outdated App` (ApiTooOld). Bigger →
   `Outdated Firmware` (ApiTooNew). The minor is not compared (the check is commented out in
   `application_manifest.c`), despite `AppsOnSDCard.md` implying more.
3. Every imported symbol resolved **by name** in the firmware's table, else `Missing Imports`.
   An app built against a newer minor loads on an older one unless it uses a newly added function.

So: build with the SDK matching the device's firmware (`ufbt flash_usb` syncs the device to the SDK
instead). Exact on-screen texts and fixes: `troubleshooting.md` §2. Multi-firmware: `firmware-variants.md`.

## 11. Logging and debugging

- **Logs**: `FURI_LOG_E/W/I/D/T(TAG, fmt, ...)`. View with `ufbt cli` then `log` (current system
  level) or `log debug` (temporary level; also `error|warn|info|trace`). Ctrl+C stops. Default level
  shows E/W/I; `FURI_LOG_D` needs `log debug`. The filter is at runtime, so debug logs still cost
  time and a heap allocation per call.
- **printf**: goes to the same log stream unprefixed and unfiltered, line-buffered until `\n`.
- **Memory/stack**: CLI `free` (heap, largest block) and `top` (per thread `Stack Min` free bytes).
  If your app returns with < 256 bytes of stack left, the log shows
  `Stack watermark is too low ... Increase stack size.` `sysctl heap_track main` then
  `<name> allocation balance: N` at exit reports leaked bytes (error level if non-zero).
- **Crashes**: the full dump (`[CRASH]`, registers, stack watermark, heap) is printed on the
  hardware UART (pins 13 TX / 14 RX). See `troubleshooting.md` §4.
- **SWD debugging** (`documentation/app_dev/app_dev_debugging_faps.md`): a probe on pins 10 (SWCLK),
  12 (SWDIO), GND (8/11/18): another Flipper running the DAP Link app, the Wi-Fi devboard, CMSIS-DAP,
  ST-Link, J-Link or Black Magic. Set **Settings → System → Debug** to ON (or CLI `sysctl debug 1`).
  The device must run the exact firmware of the SDK (`ufbt flash_usb`), because gdb uses the SDK's
  `firmware.elf`. `ufbt debug`/`blackmagic` (or the VS Code "Attach FW" configs) load
  `flipperapps.py`; with a debugger attached the loader executes `bkpt` right after loading a FAP, so
  set breakpoints in your code then (earlier ones need re-setting).

## 12. Publishing to the Flipper Apps Catalog

Apps appear in the mobile app and lab.flipper.net after a PR to
`github.com/flipperdevices/flipper-application-catalog` (see its `documentation/Contributing.md`
and `Manifest.md`):

1. Public GitHub repo that builds with ufbt, containing a 10x10 1-bit icon, `README.md`
   (description), `docs/changelog.md`, and ≥ 1 screenshot taken with qFlipper (unmodified size/format).
2. In the catalog fork, add `applications/<Category>/<appid>/manifest.yml` with `sourcecode`
   (`type: git`, `location.origin`, `location.commit_sha`, optional `subdir`), `screenshots`,
   `changelog`, `description`, `short_description`, etc. Fields may come from `application.fam`;
   `fap_category` must equal the folder's category (list in §2).
3. Validate: `python3 tools/bundle.py --nolint applications/<Category>/<appid>/manifest.yml bundle.zip`
   (catalog repo, with ufbt installed), then open a PR from branch `<username>/<appid>_<version>`.
4. Every update needs a higher `fap_version`.

## 13. Variant notes (Momentum / Unleashed)

Same layout, same `application.fam`, same ufbt; only the SDK differs (`UFBT_HOME` per firmware,
`firmware-variants.md`). Differences verified in the bundled SDK scripts and headers:

- **Momentum** (mntm-012, API 87.1): ships `assets_icons.h` and exports 249 firmware `I_*` and 15
  `A_*` icons to apps (official/Unleashed: neither). Its SDK writes the manifest `flags` field
  (`InsomniaSafe`, `UnloadAssetPacks`) into an extended FAP manifest. `FlipperAppType.SETTINGS` apps
  are built as FAPs. `ufbt flash`/`debug`/`blackmagic` first run `enable_debug.py`, which sends
  `sysctl debug 1`, `sysctl sleep_mode legacy` and `sysctl log_level debug` to the device.
- **Unleashed** (unlshd-095, API 88.26): extra apptype `EXTSETTINGS`; extra manifest field
  `fap_exclude_libs` (don't link listed toolchain libs statically); a float `fap_version` fails with
  a clear `floats are not accepted` message.
- Index URLs: Momentum `https://up.momentum-fw.dev/firmware/directory.json`, Unleashed
  `https://up.unleashedflip.com/directory.json`.

Deeper reading (firmware repo): `documentation/AppManifests.md`, `documentation/AppsOnSDCard.md`,
`applications/examples/example_apps_data/`, `applications/examples/example_apps_assets/`,
`applications/examples/example_images/`, `lib/flipper_application/`,
`applications/services/loader/loader.c`; ufbt: `$UFBT_HOME/current/scripts/ufbt/SConstruct`.
