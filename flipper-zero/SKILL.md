---
name: flipper-zero
description: Flipper Zero development and device work. Use for writing, building, debugging or porting Flipper Zero apps (.fap, C, ufbt, application.fam, Furi, GUI ViewPort/ViewDispatcher/SceneManager, GPIO/UART/I2C/SPI, storage), for building and installing apps on Official, Momentum or Unleashed firmware (API mismatch, ApiTooOld/ApiTooNew, MissingImports), for creating or fixing Flipper files (.ir infrared remotes, .sub Sub-GHz, .nfc, .rfid, .ibtn, BadUSB DuckyScript), for JavaScript apps on the Flipper, for the USB serial CLI, qFlipper and scripting the device, and for general questions about firmware, SD card layout and modules. Use it whenever the user mentions Flipper, Flipper Zero, FAP, ufbt, fbt, Momentum, Unleashed, qFlipper or a Flipper file format, even if they don't say "skill" or "app".
---

# Flipper Zero

Helps with four kinds of work, all grounded in the official firmware sources and SDKs (release
1.5.1, API 88.2 at the time of writing), with notes for the Momentum and Unleashed forks:

1. **Developing apps** (`.fap`, C, ufbt): scaffold, write, build, install, debug.
2. **Multi-firmware builds**: one app, built and installed for Official, Momentum and Unleashed.
3. **Device files**: infrared, Sub-GHz, NFC, RFID, iButton, BadUSB scripts.
4. **Driving the device**: USB serial CLI, file transfer, JS scripts, general questions.

Paths below are relative to this skill's folder.

## Start by pinning down the context

- **Which firmware, which version?** It decides the SDK to build with, the APIs available and
  which `.fap` loads. If the user hasn't said, ask, or have them run `scripts/fzbuild.py detect`
  (or look at **Settings → About**, or `info device` in the CLI). Default to Official.
- **Where is the Flipper plugged in?** Building works anywhere ufbt runs, but anything touching the
  device (launch, CLI, file push) must run on the computer the Flipper is connected to. If that is
  not your environment, give the user the exact commands to run.
- **Is ufbt available?** `python3 -m pip install --upgrade ufbt`. The first build downloads the
  SDK and ARM toolchain from update.flipperzero.one (Momentum/Unleashed SDKs come from their own
  servers, see firmware-variants.md).

## Where to look

| Task | Read | Tools |
|---|---|---|
| New app, manifest, ufbt commands, install paths, publishing | `references/app-structure-and-build.md` | `scripts/new_app.py` |
| Momentum / Unleashed, several firmwares, API mismatch errors | `references/firmware-variants.md` | `scripts/fzbuild.py` |
| Screens, menus, input, canvas drawing, icons | `references/gui.md` | |
| Threads, timers, message queues, event loop, logging, records | `references/furi-api.md` | |
| Files and settings from an app, SD card, file browser dialog | `references/storage-and-data.md` | |
| GPIO pins, UART, I2C, SPI, ADC, PWM, 5V, LED/vibro/speaker, USB HID | `references/hardware.md` | |
| `.ir` `.sub` `.nfc` `.rfid` `.ibtn` files | `references/file-formats.md` | `scripts/validate_flipper_file.py` |
| BadUSB (DuckyScript) scripts | `references/badusb.md` | `scripts/validate_flipper_file.py` |
| CLI commands, serial automation, copying files, qFlipper | `references/cli-and-serial.md` | `scripts/flipper_serial.py` |
| JavaScript apps | `references/javascript.md` | |
| Crashes, error screens, build or load failures | `references/troubleshooting.md` | `scripts/fzbuild.py inspect` |

Read the relevant file before writing code or files: Flipper APIs are specific and easy to
half-remember, and a wrong function name costs the user a build cycle. Load several references
when a task spans areas (a GPIO app with a menu needs `hardware.md` and `gui.md`).

## App development workflow

1. **Scaffold** from a template that already compiles on all three firmwares:
   `python3 scripts/new_app.py "My App" --template scenes|viewport --category Tools`
   - `viewport`: one full-screen canvas + input loop. For games, gauges, custom drawing.
   - `scenes`: ViewDispatcher + SceneManager with a menu, a settings screen saved to SD, and an
     about screen. For anything menu-driven.
   Both include a GitHub Actions workflow that builds the app for each firmware.
2. **Write the code** following `gui.md`, `furi-api.md` and the other references. When unsure
   whether a function exists or how it is declared, grep the SDK headers
   (`~/.ufbt/current/sdk_headers/f7_sdk/`, or `~/.ufbt-fw/<firmware>/current/...`) and check that
   it is marked `+` in `targets/f7/api_symbols.csv`. Apps can only call exported (`+`) symbols.
3. **Build**: `ufbt` in the app folder (official SDK), or `python3 scripts/fzbuild.py build` for
   Official + Momentum + Unleashed into `dist/<firmware>/`. Warnings are errors (`-Werror`).
4. **Run**: `ufbt launch` (or `fzbuild.py launch`, which picks the SDK matching the connected
   device). Watch logs with `ufbt cli`, then `log` (Ctrl+C to stop).
5. **Hand over** complete files: `application.fam` plus every source file, and say which
   firmware SDKs the code was built against. If you could not compile it, say so plainly.

## Rules that prevent most bugs

- **Callbacks run in other threads.** ViewPort draw/input callbacks run in the GUI thread, timer
  callbacks in the shared timer thread (ViewDispatcher delivers view input to the app thread, but
  drawing stays in the GUI thread). Keep callbacks short and non-blocking, no file I/O; send events
  to the app thread through a `FuriMessageQueue` or `view_dispatcher_send_custom_event`, and guard
  state shared with a draw callback with a `FuriMutex` or a locking View model. Never `return` or
  `break` inside a `with_view_model` block: the model stays locked and the UI hangs.
- **Tear down in reverse order.** Remove each view from the ViewDispatcher before freeing the
  module that owns it; disable and remove a ViewPort from the GUI before `view_port_free`; close
  every `furi_record_open` with `furi_record_close`; free queues, mutexes, timers and threads.
  Doing it in the wrong order crashes on exit, often only sometimes.
- **Memory.** `malloc` never returns NULL (the system crashes instead, also on `malloc(0)`),
  so don't add NULL checks, but don't allocate huge buffers either. Default app stack is small
  (2–4 KB via `stack_size`); put large arrays on the heap. `furi_assert` compiles to nothing in
  ufbt builds: use `furi_check` for checks that must run.
- **Only exported libc.** `printf`, `sprintf`, `strncat`, `qsort` are not exported by any of the
  three firmwares; `strcat` and `strtok` exist on Momentum/Unleashed but not Official. Use
  `snprintf`, `strlcat`, `FuriString`, `FURI_LOG_*`. An unexported symbol fails the build's import
  check, or worse, builds on one fork and not another.
- **`-Werror` is on.** Mark unused parameters with `UNUSED(x)`; print `int32_t` with `%ld` +
  `(long)` cast, `uint32_t` with `%lu`, floats with a `(double)` cast; include the header that
  declares each function (an "implicit declaration" error means a missing include *or* a
  function the SDK doesn't have).
- **Module strings are borrowed.** Popup, text_box, text_input/byte_input headers and
  variable_item labels keep your pointer instead of copying, and text_input writes into your
  buffer as the user types: keep those buffers alive while the view is shown.
- **Paths.** Store app data under `APP_DATA_PATH("file")` (`/ext/apps_data/<appid>/`, named
  after the `.fap` file) and bundled read-only files with `fap_file_assets` + `APP_ASSETS_PATH`
  (that folder is replaced when the app updates). The alias resolves per thread: inside a timer
  callback it points to `/ext/apps_data/system`, so do file I/O from the app thread. The SD card
  may be missing: check results instead of assuming success.
- **Input sequence.** A tap gives Press → Short → Release; a hold gives Press → Long → Repeat… →
  Release and never Short. Filter on the type you mean (widget button callbacks receive all types).
- **One build per firmware.** A `.fap` loads only when its API major equals the firmware's and every
  imported function exists there (Momentum and Unleashed instead show an "App Too New/Old …
  Continue anyways?" dialog, which means "rebuild", not "press Continue"). The API also changes
  between releases of the same fork, so match the device's exact version. Use
  `fzbuild.py inspect file.fap` to predict loading, and `#ifdef FW_ORIGIN_Momentum` /
  `FW_ORIGIN_Unleashed` / `FW_ORIGIN_Official` for fork-specific code.

## Device files and the CLI

- Generate files in the exact format from `file-formats.md` / `badusb.md`, then run
  `python3 scripts/validate_flipper_file.py <file>` and fix anything it reports. The format is
  stricter than it looks: exactly one space after `Key:`, case-sensitive protocol names, IR
  address/command as 4 little-endian bytes, full `FuriHalSubGhzPreset…` names in `.sub` files,
  and BadUSB silently presses the first letter of an unknown or lowercase command. Tell the user
  where the file goes on the SD card (e.g. `/ext/infrared/`, `/ext/badusb/`) and how to copy it
  (qFlipper, an SD card reader, or `scripts/flipper_serial.py push`).
- For the serial CLI, only one program can hold the port: close qFlipper and lab.flipper.net
  first. BadUSB, U2F and USB HID apps switch the USB mode and the serial port disappears while
  they run. Most hardware commands (and `js`) refuse while an app is open: `loader close` first.
  `could not find command` for `ir`/`subghz`/`nfc` usually means missing or outdated SD-card
  resources (those commands are plugins loaded from the SD card).
- `scripts/flipper_serial.py` wraps common operations (info, ls, push, pull, install-fap,
  launch) and handles the protocol details: `storage write_chunk` appends, `storage read` is not
  binary-safe, streaming commands need Ctrl+C. Prefer it over hand-rolled serial code.
- JavaScript runs on mJS: no closures, `switch`, `try`, arrow functions or `JSON`. See
  `javascript.md` before writing a script.

## Responsible use

The Flipper is a hobbyist and security-research tool. Help freely with the user's own devices,
learning, app development and authorized testing. Explain features (including fork settings such
as extended Sub-GHz ranges) factually, and add a short note on the user's legal responsibility
where transmitting or emulating is regulated. Don't help clone or replay access credentials,
car or garage remotes that aren't the user's, defeat rolling-code systems, jam radio, or write
BadUSB payloads aimed at other people's computers or at stealing data.

## Scripts

All are Python 3, run with `--help` for details:
- `scripts/fzbuild.py`: per-firmware SDKs (`setup`, `status`), multi-firmware `build`, `detect`
  the connected device, `launch` with the matching SDK, `inspect` a `.fap`, `run` any ufbt command.
- `scripts/new_app.py`: new project from `assets/templates/` (viewport or scenes).
- `scripts/flipper_serial.py`: serial CLI client (needs `pyserial`).
- `scripts/validate_flipper_file.py`: checks `.ir/.sub/.nfc/.rfid/.ibtn` and BadUSB `.txt` files.
