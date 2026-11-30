# Troubleshooting Flipper Zero apps

Symptom → cause → fix for build failures, load errors on the device, crashes, hangs and missing
apps, with the exact messages the firmware and ufbt print. Read it when a user reports an error
screen, a reboot, a freeze, or a failing `ufbt` build. Background: `app-structure-and-build.md`,
threading rules: `gui.md` §2, multi-firmware loading: `firmware-variants.md`.

## Contents
1. [Quick table](#1-quick-table)
2. [Load errors on the device](#2-load-errors-on-the-device)
3. [Build failures](#3-build-failures)
4. [Crashes: furi_check, furi_crash and the crash dump](#4-crashes)
5. [Stack overflow](#5-stack-overflow)
6. [Out of memory](#6-out-of-memory)
7. [Records never return NULL](#7-records-never-return-null)
8. [GUI teardown crashes](#8-gui-teardown-crashes)
9. [Deadlocks and frozen UI](#9-deadlocks-and-frozen-ui)
10. [Crashes after the app exits](#10-crashes-after-the-app-exits)
11. [printf vs FURI_LOG](#11-printf-vs-furi_log)
12. [App missing from the menu, launch problems](#12-app-missing-from-the-menu-launch-problems)
13. [SD card missing](#13-sd-card-missing)
14. [Variant notes (Momentum / Unleashed)](#14-variant-notes-momentum--unleashed)

## 1. Quick table

| Symptom | Likely cause | Fix |
|---|---|---|
| `Error: Outdated App` (ApiTooOld) | App built with an SDK whose API major is lower than the firmware's | Rebuild with the SDK matching the device (§2) |
| `Error: Outdated Firmware` (ApiTooNew) | SDK API major higher than the firmware's (e.g. official 88 `.fap` on Momentum 87) | Update firmware, or build with that firmware's SDK |
| `Error: Missing Imports` | App calls a function the running firmware doesn't export | Build with that firmware's SDK; avoid fork-only APIs |
| Build ends with `app may not be runnable. Symbols not resolved using firmware's API: {...}` | Function not exported (`-` or absent in `api_symbols.csv`) | Use an exported alternative (§3.2) |
| `error: ... [-Werror=...]` | All warnings are errors | §3.1 |
| `--gc-sections requires a defined symbol root specified by -e or -u` | `entry_point` in `.fam` ≠ C function name | Make them identical |
| `fatal error: assets_icons.h: No such file` | Official/Unleashed SDKs don't ship firmware icons | Put your own PNGs in `images/` |
| `expected '=' ... before 'icon'` in `<appid>_icons.h` | Space or symbol in an image file name | Rename to `[A-Za-z0-9_-]` |
| `redefinition of 'I_x'` | Same PNG name in two subfolders | Rename one |
| Device reboots, or halts with debugger attached | `furi_check`/`furi_crash`, fault, stack overflow, OOM | §4–6 |
| App freezes at start, no crash | `furi_record_open()` with a wrong/missing record name | §7 |
| Crash when leaving the app | Freed a view still in a ViewDispatcher / ViewPort still in GUI / timer still running | §8, §10 |
| UI freezes (screen stops updating, buttons dead) | Blocking or deadlock in a draw/input callback | §9 |
| Log: `ViewPort lockup: see ...view_port.c:NNN` | ViewPort mutex held > 2 ms (draw blocked) | §9 |
| Back button does nothing | ViewDispatcher view has no previous callback and no navigation callback | §8 |
| `FURI_LOG_D` lines missing | Log level is Info by default | `log debug` in the CLI |
| App listed under its file name with a generic icon | Manifest preload failed (API major mismatch, corrupt file) | Open it to see the error; rebuild |
| App not listed at all | Not under `/ext/apps/`, wrong extension, or in a folder named `assets` | §12 |
| `ufbt launch`: `Unexpected response: Application "X" has to be closed manually` | Running app doesn't stop on `loader close` | Exit it on the device, retry (§12) |
| `ufbt launch`: `Failed to find connected Flipper` / `More than one Flipper is attached` | No/multiple devices | Plug in, or `FLIP_PORT=/dev/ttyACM0` |
| Serial port busy / permission denied | qFlipper or lab.flipper.net holds the port; Linux permissions | Close them; udev rules (§12) |
| `SD card needed` / `Update needed` when opening NFC, Sub-GHz, ... | Those built-in apps are FAPs on the SD card | Insert card / reinstall firmware with resources (§13) |

## 2. Load errors on the device

The loader (`applications/services/loader/loader.c`) shows a dialog with header `Error: <error>`
and text `<description>\nLearn more:\nr.flipper.net/<code>`:

| Dialog error | Description | Code | Cause (`lib/flipper_application/`) |
|---|---|---|---|
| `App Not Found` | `Update firmware or app` | err_01 | Name/path unknown to the loader |
| `Invalid File` | `Update the app` | err_02 | Not a valid FAP ELF, missing `.fapmeta` |
| `Invalid Manifest` | `Update firmware or app` | err_03 | Bad manifest magic/version |
| `Missing Imports` | `Update firmware` | err_04 | A symbol isn't in the firmware's export table |
| `HW Target\nMismatch` | `App not supported` | err_05 | Built for another hardware target |
| `Outdated App` | `Update the app` | err_06 | app API major < firmware major |
| `Outdated\nFirmware` | `Update firmware` | err_07 | app API major > firmware major |
| `Error: Out of Memory` | `Not enough RAM to run the\napp. Please reboot the device` + Reboot button | | Section table didn't fit in RAM |

From the CLI (`loader open <path>`) or `ufbt launch` the same failure prints as text, e.g.
`Preload failed, /ext/apps/Tools/my_app.fap: Update Application to use with this Firmware (ApiTooOld)`,
`... Update Firmware to use with this Application (ApiTooNew)`, `Load failed, ...: Update Firmware to
use with this Application (MissingImports)`, `Application "X" not found`, or
`Loader is locked, please close the "X" first`. With MissingImports, `log` also names each
missing function: `[E][Elf]   No symbol address of <name>`.

Compatibility rule: only the **major** API version must match (minor isn't checked), then every
imported name must resolve. Compare `ufbt get_apiversion` with the device's `info device`
(`firmware.api.major` / `firmware.api.minor`). Fix by building with the SDK for the device's firmware
and channel, or by moving the device to the SDK's firmware with `ufbt flash_usb`.

## 3. Build failures

### 3.1 `-Werror` (flags: `-Wall -Wextra -Werror -Wdouble-promotion -Wundef`)

Each message below was reproduced with the official SDK:

| Message | Fix |
|---|---|
| `unused parameter 'p' [-Werror=unused-parameter]` | `UNUSED(p);` |
| `unused variable 'x'` / `'f' defined but not used [-Werror=unused-function]` | Delete it, or `UNUSED(x)`; don't make the entry point `static` |
| `format '%d' expects argument of type 'int', but argument 4 has type 'int32_t' {aka 'long int'}` | `%ld`/`%lu` for `int32_t`/`uint32_t` (they are `long` on this target), `%zu` for `size_t` |
| `implicit conversion from 'float' to 'double' when passing argument to function [-Werror=double-promotion]` | `(double)f` when passing to `printf`/`FURI_LOG_*`/`snprintf` |
| `"FOO" is not defined, evaluates to 0 [-Werror=undef]` | `#ifdef FOO` / `#if defined(FOO)` |
| `comparison of integer expressions of different signedness` | Matching types or a cast |
| `missing initializer for field 'b'` | `= {0}` or designated initializers |
| `initialization discards 'const' qualifier` | Keep `const char*` |
| `this statement may fall through [-Werror=implicit-fallthrough=]` | `break;` or `/* fall through */` comment |
| `implicit declaration of function 'x'` | Missing `#include`, or the function isn't in this SDK at all (grep `sdk_headers`) |
| `redundant redeclaration of 'I_x' [-Werror=redundant-decls]` | Duplicate image names (§3.3) |
| `'strncat' specified bound 1 equals source length [-Werror=stringop-overflow=]` | Pass the remaining buffer size |

Deprecated APIs only warn (`-Wno-error=deprecated-declarations`). For third-party code in a private
library use `Lib(name=..., cflags=["-Wno-error"])`; don't disable warnings for your own code.

### 3.2 Unresolved symbols at APPCHK

After linking, ufbt compares the `.fap`'s imports (`$UFBT_HOME/build/<appid>.impsyms`) with
`api_symbols.csv` and fails:

```
APPCHK  .../my_app.fap
        Target: 7, API: 88.2
scons: *** [...my_app.impsyms] .../my_app.fap: app may not be runnable. Symbols not resolved using
firmware's API: {'qsort', 'strcat'} (in API, but disabled: {'qsort', 'strcat'})
```

"In API, but disabled" means the row is `-` in `api_symbols.csv`: the header declares it, the
firmware doesn't export it. Verified on official 1.5.1: `sprintf` (shows as `__wrap_sprintf`),
`vsprintf`, `strcat`, `strncat`, `strtok`, `strndup`, `qsort`, `bsearch`. Replacements: `snprintf`,
`strlcat`, `FuriString`, hand-written sort/search, `strdup` + truncate. libm functions (`sqrtf`,
`floorf`, `sinf`) are linked statically and are fine even though they are `-`.
`STRICT_FAP_IMPORT_CHECK=no` turns this into a warning, but the app then fails with Missing Imports.
Check a name quickly: `grep ',strcat,' $UFBT_HOME/current/sdk_headers/f7_sdk/targets/f7/api_symbols.csv`.

### 3.3 Manifest and asset errors

| Message | Cause |
|---|---|
| `fbt: warning: Failed parsing manifest ... Invalid appid 'MyApp'. Must match regex ...` | appid must be `[a-z0-9_]+` |
| `TypeError: 'float' object is not iterable` | `fap_version=1.1`; write `"1.1"` |
| `ValueError: Flipper app icon must be 10x10 pixels, but 12x10 was given` | `fap_icon` size |
| `UnicodeEncodeError: 'ascii' codec can't encode character` | Non-ASCII `name` |
| `fbt: warning: App folder '...': missing manifest (application.fam)` | Running ufbt outside the app folder |
| `More than one app is runnable: a, b. Please specify an app with APPID=...` | Several EXTERNAL apps in one `.fam` |
| `error: expected '=', ',', ';' ... before 'icon'` in `<appid>_icons.h` | `images/my icon.png`: the symbol is `I_` + file name with only `-`/`.` replaced |
| `redefinition of 'I_dup'` | `images/dup.png` and `images/sub/dup.png` |

## 4. Crashes

`furi/core/check.h`, `documentation/FuriCheck.md`:
- `furi_check(cond[, "msg"])`: always active. Most SDK functions `furi_check` their arguments and
  state, so misuse (NULL handle, freeing something still in use) crashes immediately.
- `furi_assert(cond[, "msg"])`: active only with `FURI_DEBUG`. ufbt builds apps with `FURI_NDEBUG`
  and release firmware has it off too, so don't rely on it catching anything.
- `furi_crash("msg")`: unconditional crash. `furi_halt("msg")`: stop without reboot.

On a crash the firmware disables interrupts, prints a dump, then **reboots** (release firmware, no
debugger) or **halts at a breakpoint** (debugger attached, or a debug firmware build). The dump goes to the log output with
interrupts off, so capture it on the hardware UART (pins 13 TX, 14 RX, 230400 baud by default); a
USB `log` session usually won't receive it. Format:

```
[CRASH][<thread name or ISR name>] <message>
	r0 : 0x...      (r0..r11, one per line)
	lr : 0x...
	stack watermark: <bytes>
	     heap total: ...
	      heap free: ...
	 heap watermark: ...
	core2: not faulted
Rebooting system.      (or "System halted. Connect debugger for more info")
```

After a reboot only messages located in flash survive; a FAP's strings live in RAM, so your own
`furi_crash("...")` text is replaced by `Check serial logs`. Messages you'll see:

| Message | Meaning |
|---|---|
| `furi_check failed` / `furi_assert failed` / `Fatal Error` | Check without message / `furi_crash()` without message. Look at `lr`, or attach a debugger |
| `NULL pointer dereference` | MPU fault on an address < 1 MB |
| `StackOverflow`, `MPU fault, possibly stack overflow`, `MemManage fault, possibly stack overflow` | §5 |
| `out of memory` / `malloc(0)` / `memmgt in ISR` | §6 |
| `HardFault`, `BusFault`, `UsageFault` | Wild pointer, use-after-free, unaligned access, bad function pointer (e.g. calling into an unloaded FAP, §10) |
| `You are doing it wrong` | A thread exited the wrong way (e.g. returning from inside a critical section) |

FAP code is relocated into RAM at load time, so `addr2line` on `dist/debug/<appid>_d.elf` with the
raw `lr` doesn't work directly. Use `ufbt debug` (SWD probe), which loads the FAP's symbols at its
real address (`app-structure-and-build.md` §11). Without a probe, bisect with `FURI_LOG_I` lines.

## 5. Stack overflow

The app thread gets `stack_size` bytes from `application.fam` (default 2048). Overflow is caught by
the FreeRTOS hook (`StackOverflow`, log line ` stack overflow in <thread>`) or the MPU guard at the
bottom of the stack (`MPU fault, possibly stack overflow`). Causes: big local arrays or structs,
`char buf[1024]` in a callback, deep recursion, `FuriString`-heavy formatting chains, FlipperFormat or
storage calls on a 2 KB stack. Callbacks that run on other threads use *their* stacks (GUI, timer
service), so keep big locals out of draw/timer callbacks entirely.

Fix: move buffers to the heap or into your app struct, then raise `stack_size` (e.g. `4 * 1024`).
Measure: CLI `top` shows `Stack Min` (lowest free bytes) per thread while the app runs; on exit the log
warns `Stack watermark is too low <n> < 256. Increase stack size.`

## 6. Out of memory

`malloc`/`calloc`/`realloc` never return NULL: on failure the system crashes with `out of memory`.
Two more traps: `malloc(0)` crashes with `malloc(0)`, and allocating from an interrupt (e.g. a GPIO
interrupt callback) crashes with `memmgt in ISR`. Memory from `malloc` is zero-filled.

The `.fap` itself is copied into RAM, so code size and static data reduce the heap. `fap_libs`
grow it further. Check `free` (free heap, largest block) in the CLI; `top`'s per-thread Heap column
is only filled while heap tracking is on.
Large single allocations fail on fragmentation even when total free heap looks fine: allocate big
buffers once at start, and free everything on exit (`sysctl heap_track main` then watch
`<app name> allocation balance: N` in `log` when the app exits; non-zero means a leak).
Loader-level OOM (sections don't fit) shows the `Error: Out of Memory` dialog instead.

## 7. Records never return NULL

`furi_record_open(name)` is declared `FURI_RETURNS_NONNULL`: it **blocks until the record exists**.
A typo (`furi_record_open("Gui")`) or a service absent from the firmware means the app hangs
forever at that line, with no crash and no log. Always use the macros (`RECORD_GUI`,
`RECORD_STORAGE`, `RECORD_NOTIFICATION`, `RECORD_DIALOGS`, `RECORD_INPUT_EVENTS`, `RECORD_LOADER`,
`RECORD_BT`, `RECORD_POWER`, `RECORD_CLI`, `RECORD_DOLPHIN`, `RECORD_EXPANSION`, `RECORD_RPC`) and
pair every open with `furi_record_close(SAME_NAME)` from the same thread. Don't NULL-check the result.
A real `NULL pointer dereference` usually comes from your own uninitialized struct fields.

## 8. GUI teardown crashes

Rules enforced by `furi_check` in `applications/services/gui/`:

| Mistake | What happens |
|---|---|
| `view_port_free()` while still added to the GUI | `furi_check(view_port->gui == NULL)` → crash. Call `gui_remove_view_port()` first |
| `view_dispatcher_free()` with views still added | `furi_check(!ViewDict_size(...))` → crash. `view_dispatcher_remove_view()` every id first |
| Freeing a module (`submenu_free`...) before removing its view | Dispatcher keeps a dangling `View*`; the later `remove_view` writes into freed memory: random HardFault later |
| `view_dispatcher_remove_view()` with an id never added | NULL dereference |
| `view_dispatcher_add_view()` twice with one id / `switch_to_view()` to an unknown id | `furi_check` crash |
| Vertical `ViewPortOrientation` on a non-fullscreen layer | `furi_check` in `gui_add_view_port` |

Back navigation: if the current view's previous callback returns a view id, the dispatcher switches
to it; `VIEW_NONE` stops the dispatcher (`view_dispatcher_run()` returns); with no previous callback
(or `VIEW_IGNORE`) the navigation callback runs, and returning `false` from it stops the dispatcher.
No previous callback and no navigation callback: Back does nothing.

Correct order (from a test app compiled on all three SDKs):

```c
    view_dispatcher_attach_to_gui(app->vd, app->gui, ViewDispatcherTypeFullscreen);
    view_dispatcher_switch_to_view(app->vd, TsViewMenu);
    view_dispatcher_run(app->vd); // blocks; also returns on `loader close` (event loop handles the exit signal)

    // Teardown: remove every view BEFORE freeing the modules and the dispatcher.
    view_dispatcher_remove_view(app->vd, TsViewMenu);
    view_dispatcher_remove_view(app->vd, TsViewInfo);
    submenu_free(app->menu);
    widget_free(app->info);
    view_dispatcher_free(app->vd); // furi_check fails here if a view is still registered
    furi_record_close(RECORD_GUI);
    free(app);
```

For a ViewPort: `view_port_enabled_set(vp, false); gui_remove_view_port(gui, vp); view_port_free(vp);
furi_record_close(RECORD_GUI);`. Full skeletons: `gui.md` §3 and §10.

## 9. Deadlocks and frozen UI

Where callbacks run (details `gui.md` §2): ViewPort draw **and** input callbacks and every View draw
callback run in the GUI thread while it holds the GUI lock. Under a ViewDispatcher, view input and
custom-event callbacks run in the thread that called `view_dispatcher_run()`. Timer callbacks run in
the timer service thread. Consequences:

- **Blocking in a ViewPort input or any draw callback freezes the whole UI** (status bar included):
  no `furi_delay_ms`, storage I/O, `furi_message_queue_put(..., FuriWaitForever)` into a queue that
  can fill, or dialogs. Copy the event into a queue with timeout 0 and return.
- **Lock-order deadlock**: the app thread holds your mutex and calls something that needs the GUI
  lock (`view_dispatcher_add/remove_view`, `gui_add/remove_view_port`), while the GUI thread sits in
  your draw callback waiting for that mutex. The same applies to a `with_view_model(...)` block on a
  locking model, which holds the model mutex: keep those blocks to plain data updates.
- `view_port_update()` is safe from any thread, but call it after releasing your mutex.
- `FuriMutexTypeNormal` isn't recursive: taking it twice in one thread deadlocks. Releasing from a
  thread that doesn't own it returns an error (crash if wrapped in `furi_check`). Mutex calls from an
  ISR return `FuriStatusErrorISR`.
- The GUI logs `ViewPort lockup: see .../view_port.c:NNN` when it can't take a ViewPort's mutex within
  2 ms; that points at a draw path that is blocked.

Pattern that avoids both problems (excerpt from the same compiled test app):

```c
static void ts_vp_draw(Canvas* canvas, void* ctx) {
    TsVpApp* app = ctx;
    // GUI thread: take the lock briefly, copy, release. Never wait on the app thread here.
    furi_check(furi_mutex_acquire(app->state.mutex, FuriWaitForever) == FuriStatusOk);
    int32_t counter = app->state.counter;
    furi_mutex_release(app->state.mutex);

    char text[16];
    snprintf(text, sizeof(text), "%ld", counter);
    canvas_clear(canvas);
    canvas_draw_str(canvas, 2, 12, text);
}

static void ts_vp_input(InputEvent* event, void* ctx) {
    TsVpApp* app = ctx;
    furi_message_queue_put(app->queue, event, 0); // non-blocking: drop if full
}

/* app thread loop */
        if(furi_message_queue_get(app->queue, &ev, 100) != FuriStatusOk) continue;
        if(ev.type != InputTypeShort) continue;
        if(ev.key == InputKeyBack) {
            run = false;
        } else {
            furi_mutex_acquire(app->state.mutex, FuriWaitForever);
            app->state.counter++;
            furi_mutex_release(app->state.mutex);
            view_port_update(app->vp); // after releasing the lock
        }
```

## 10. Crashes after the app exits

When the entry point returns, the loader frees the FAP's code and data. Anything that can still call
into it then jumps to freed memory (HardFault/BusFault, often seconds later in another app). Before
returning:
- `furi_timer_stop` + `furi_timer_free` every `FuriTimer` (free waits for a running callback).
- `furi_thread_join` then `furi_thread_free` every thread you started (`furi_thread_free` crashes on
  a thread that isn't stopped).
- `furi_pubsub_unsubscribe` (input events, loader, power...), remove GPIO interrupt callbacks,
  stop workers (Sub-GHz, NFC, IR) and HAL peripherals you acquired.
- With a `FuriEventLoop`: unsubscribe every queue/mutex/semaphore before freeing it (their `_free`
  checks this), free event-loop timers, then `furi_event_loop_free()` from the owning thread.
- `icon_animation_stop` before freeing an animation that drives `view_port_update`.

## 11. printf vs FURI_LOG

| | `FURI_LOG_I(TAG, fmt, ...)` | `printf(fmt, ...)` |
|---|---|---|
| Output | Log stream with timestamp, level letter and tag | Thread stdout. For an app thread it goes to the same log stream, raw |
| Filtering | By current log level (default Info; `log debug` to see D) | None |
| Buffering | One line per call | Buffered until `\n` (flushed at thread exit) |
| From an ISR | Silently dropped | Don't |

Use `FURI_LOG_*` with a `#define TAG "MyApp"`. Both run their formatter on your stack (watch the
stack size), and `%f` needs a `(double)` cast. View with `ufbt cli` → `log` / `log debug`; only one
program can hold the port.

## 12. App missing from the menu, launch problems

- **Apps** is a file browser rooted at `/ext/apps/` showing `.fap` and `.js` files, so the file must
  be inside `/ext/apps/` (any depth; `ufbt launch` uses `/ext/apps/<fap_category>/`). Folders named
  `assets` are hidden. Always set `fap_category`.
- Name and icon come from the manifest. If they can't be read (API major mismatch, corrupt or
  truncated copy) the entry shows the bare file name with a generic icon; opening it shows the §2 error.
- `/ext/apps_data/<x>` and `/ext/apps_assets/<x>` are named after the `.fap` file name: renaming the
  file "loses" settings.
- `ufbt launch` runs `loader close` first. Apps that use `ViewDispatcher`/`FuriEventLoop` stop on it;
  a hand-written message-queue loop doesn't, which prints
  `Unexpected response: Application "X" has to be closed manually`. Exit on the device and retry.
- Port problems: `Failed to find connected Flipper` (cable, power-only cable, Flipper in DFU/update
  mode), `More than one Flipper is attached` (set `FLIP_PORT=`). Busy port: close qFlipper,
  lab.flipper.net, other `ufbt cli`/serial monitors. Linux "Permission denied": `sudo usermod -a -G
  dialout $USER` and install `$UFBT_HOME/current/scripts/debug/41-flipper.rules` into
  `/etc/udev/rules.d/`, then `sudo udevadm control --reload-rules && sudo udevadm trigger`.
- Launch works but nothing visible: the app may have crashed/returned immediately. Watch `log` while
  launching (tag `Loader`: `Loading <path>`, `App returned: <code>`, `Application stopped. Free heap: ...`).

## 13. SD card missing

All FAPs, app data and assets live on the SD card. Without it the Apps menu is empty, and the
firmware's own SD-based apps (Sub-GHz, NFC, Infrared, 125 kHz RFID, iButton, GPIO, Bad USB are FAPs,
`MENUEXTERNAL`) show `SD card needed` / `Install SD card\nto run this app`. With a card but the app
file missing (e.g. firmware flashed without resources, or the file deleted) they show
`Update needed` / `Update firmware\nto run this app`: reinstall the firmware with resources (qFlipper,
or `ufbt flash_usb` for the SDK's firmware version).

In app code, assume the card can be absent or removed: `storage_sd_status(storage) == FSE_OK`
before doing file work, check every `storage_file_open()` (false; `storage_file_get_error()` gives
`FSE_NOT_READY` and friends, `storage_file_get_error_desc()` a string) and show a message instead of
continuing. `furi_hal_sd_is_present()` reports only the card-detect pin. See `storage-and-data.md`.

## 14. Variant notes (Momentum / Unleashed)

- Load checks and messages come from the same `lib/flipper_application/` code in all three. Momentum
  words the import failure `Update Application or Firmware to compatible versions (MissingImports)`.
- On an API **major** mismatch the forks don't refuse outright: they show a dialog titled
  `App Too New` / `App Too Old` with `APP:88 > FW:87` / `This app might not work` / `Continue anyways?`.
  Momentum first maps the app and only offers Continue if every import resolves (otherwise the
  normal load error); Unleashed offers Continue directly. Continuing can work, but a symbol whose
  signature differs between SDKs can crash later, so treat the dialog as a sign to rebuild with
  the device's SDK (`applications/services/loader/loader.c` in each fork).
- API majors differ (Momentum 87 vs Official/Unleashed 88 at the time of writing), so a `.fap` from
  one SDK typically shows `Outdated App` or `Outdated Firmware` on the other; an Unleashed build on
  Official shows `Missing Imports` only if it uses Unleashed-only functions. `firmware-variants.md`.
- `assets_icons.h` and firmware `I_*` icons exist only in Momentum's SDK; code using them fails to
  compile on Official/Unleashed.
- Momentum lacks `canvas_get_buffer`, `canvas_get_buffer_size`, `view_dispatcher_check_id`,
  `gui_view_port_send_to_back`, `mf_desfire_send_chunks` (implicit declaration / unresolved there), and
  its `widget_add_text_box_element` returns `WidgetElement*` instead of `void`.
- Momentum's `ufbt flash`/`debug` run `enable_debug.py`, which switches the device's debug mode and log
  level to debug, so you may see more log output after debugging on Momentum.
- The same `-Werror` flags apply on all three SDKs.

Source reading (firmware repo): `applications/services/loader/loader.c`,
`lib/flipper_application/flipper_application.c`, `lib/flipper_application/application_manifest.c`,
`furi/core/check.c`, `furi/core/memmgr_heap.c`, `furi/core/record.c`, `furi/core/thread.c`,
`targets/f7/furi_hal/furi_hal_interrupt.c`, `applications/services/gui/view_dispatcher.c`,
`applications/services/gui/view_port.c`, `documentation/FuriCheck.md`.
