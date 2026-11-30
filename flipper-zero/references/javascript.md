# JavaScript apps on Flipper Zero

What's here: the on-device JS runtime (mJS) and its language limits, where scripts live and how to
run them, every JS module with its key functions (verified against the module sources), the event
loop + GUI pattern, the TypeScript JS SDK workflow, JS-vs-C guidance, fork differences and a
complete example. Read it before writing or debugging any `.js` for a Flipper.

Sources: official firmware `applications/system/js_app/` (runtime, `modules/`, `examples/apps/Scripts/`,
`packages/fz-sdk/*.d.ts`) and `documentation/js/`. JS SDK version in all three firmwares: **1.0**.
Where the prose docs and the code disagree, this file follows the code (noted below).

## Contents
1. [Runtime and language limits](#1-runtime-mjs-and-language-limits) · 2. [Running scripts](#2-where-scripts-live-and-how-to-run-them)
3. [Modules](#3-modules) · 4. [Event loop and GUI pattern](#4-event-loop-and-gui-pattern) · 5. [Complete example](#5-complete-example)
6. [JS SDK (TypeScript) workflow](#6-js-sdk-typescript-workflow) · 7. [JS or C?](#7-js-or-c) · 8. [Variant notes](#8-variant-notes-momentum--unleashed) · 9. [Gotchas](#9-gotchas)

## 1. Runtime (mJS) and language limits

The engine is a modified [mJS](https://github.com/cesanta/mjs) (firmware: `lib/mjs/`): a small
ES5-ish subset interpreted on the device. What does **not** exist (parser returns
`[...] is not implemented` or the global is missing):

| Missing | Use instead |
|---|---|
| closures: a callback cannot rely on locals of the function that created it | pass values as extra arguments to `eventLoop.subscribe(...)` (§4) |
| `switch`/`case`, `try`/`catch`/`throw`, `new`, `delete`, `do…while`, `instanceof`, `void`, `with` | `if/else` chains; check return values (`undefined` = failure); `die("msg")` to abort |
| arrow functions, `class`, template literals (backticks), destructuring, spread, default params, `for…of`, `async/await`, generators | `function (…) {}`, string concatenation `"a" + b`, index loops |
| `JSON`, `Math` (global), `Date`, `RegExp`, `setTimeout`/`setInterval`, `eval` | `require("math")`, event-loop timers, `load()` |
| UTF-8 strings | strings are byte strings; keep text ASCII |

Available: `let`/`const`/`var`, `function`, `if`, `for`, `for…in`, `while`, `break`/`continue`,
objects, arrays (`length`, `push`, `splice`), strings (`length`, `charCodeAt`, `at`, `indexOf`,
`slice`, `toUpperCase`, `toLowerCase`), `number.toString(base)`, `ArrayBuffer` (`slice`, `byteLength`),
typed views (`Uint8Array`, `Int8Array`, `Uint16Array`, `Int16Array`, `Uint32Array`, `Int32Array` —
called **without** `new`: `Uint8Array([1, 2])`), `Object.create`, `isNaN`, `NaN`.

Built-in globals (firmware: `applications/system/js_app/js_thread.c`, `lib/mjs/mjs_builtin.c`):

| Global | Purpose |
|---|---|
| `require(name)` | load a module (§3); requiring the same module twice is an error |
| `print(a, b, ...)` | output: JS Runner console on screen, or the CLI when started with `js` |
| `console.log/warn/error/debug(...)` | system log (tag `JS`), visible with the CLI `log` command (`log debug` for `debug`) |
| `delay(ms)` | blocking sleep (do not use inside an event-loop app; use timers) |
| `load(path[, scope])` | run another `.js` file, returns its last expression value (multi-file scripts) |
| `__filename`, `__dirname` | path of the running script / its folder |
| `parseInt(str[, base])`, `chr(code)` | conversions (`parseInt` returns 0 on garbage) |
| `die(msg)` | stop the script with an error message |
| `ffi_address(name)` | address of a firmware symbol (advanced FFI, rarely needed) |
| `sdkCompatibilityStatus(maj, min)`, `isSdkCompatible(maj, min)`, `checkSdkCompatibility(maj, min)` | compare with the firmware's JS SDK version (1.0); `check…` asks the user whether to continue if incompatible |
| `doesSdkSupport([features])`, `checkSdkFeatures([features])` | test fork-specific features (§8); official firmware only reports `"baseline"` |

## 2. Where scripts live and how to run them

- Put scripts in **`/ext/apps/Scripts/`** (`SD Card/apps/Scripts` in qFlipper). Subfolders are fine.
  Official examples ship there (`gui.js`, `gpio.js`, `event_loop.js`, `storage.js`, `badusb_demo.js`,
  `uart_echo.js`, `interactive.js`, ...): read them on the device or in `examples/apps/Scripts/`.
- **From the device:** Apps → Scripts → pick the file (the JS Runner app, internal name
  `JS Runner`, appid `js_app`). `print()` goes to an on-screen console.
- **From the CLI:** `js /ext/apps/Scripts/my.js`. Output of `print()` streams to the terminal,
  then `Script done!`, or `---- ERROR ----` + message + `Trace:`. Ctrl+C stops the script. Like
  most hardware commands it refuses while another app is open (`loader close` first).
- **Through the loader:** `loader open "JS Runner" /ext/apps/Scripts/my.js` (on-screen console).
- **Upload + run in one step:** `python3 scripts/flipper_serial.py push my.js /ext/apps/Scripts/`
  then `python3 scripts/flipper_serial.py cmd "js /ext/apps/Scripts/my.js" --timeout 30`
  (Ctrl+C is sent when the timeout expires), or the JS SDK's `npm start` (§6).
- Modules are `.fal` plugins in `/ext/apps_data/js_app/plugins/js_<name>.fal` (`gui/submenu` →
  `js_gui__submenu.fal`). They come with the firmware's SD resources; a missing or mismatched file
  gives `"<name>" module load fail`.

## 3. Modules

`require` names and the functions they expose (from `modules/*.c`; types in `packages/fz-sdk/<name>/index.d.ts`).
Load order matters: **`event_loop` first, then `gui`, then `gui/*` views; `gpio` also needs
`event_loop` loaded before it.**

| Module | Key API |
|---|---|
| `flipper` (built in) | `getModel()` → `"Flipper Zero"`, `getName()`, `getBatteryCharge()` → %, `firmwareVendor` (`"flipperdevices"`, `"momentum"`, `"unleashed"`), `jsSdkVersion` |
| `event_loop` | `subscribe(contract, callback, ...extraArgs)` → subscription (`.cancel()`), `run()`, `stop()`, `timer("oneshot"\|"periodic", ms)` → contract, `queue(length)` → `{ send(value), input }` (contract) |
| `gui` | `viewDispatcher.switchTo(view)`, `.sendTo("front"\|"back")`, `.sendCustom(number)`, contracts `.custom` and `.navigation` (Back pressed), `.currentView` |
| `gui/<view>` (view factory) | `make()`, `makeWith(props, children)`; a view has `set(prop, value)`, `addChild(c)`, `resetChildren()`, `setChildren([...])` and event contracts (table below) |
| `gpio` | `get("pc3"\|7)` → pin; `pin.init({direction:"out", outMode:"push_pull"\|"open_drain"})` or `{direction:"in", inMode:"plain_digital"\|"analog"\|"interrupt"\|"event", edge:"rising"\|"falling"\|"both", pull:"up"\|"down"}`; `write(bool)`, `read()`, `readAnalog()` → mV, `interrupt()` → contract, `isPwmSupported()`, `pwmWrite(freqHz, dutyPct)`, `isPwmRunning()`, `pwmStop()` |
| `notification` | `success()`, `error()`, `blink(color, "short"\|"long")` with color `red`, `green`, `blue`, `yellow`, `cyan`, `magenta` |
| `serial` | `setup("usart"\|"lpuart", baud[, {dataBits, parity, stopBits}])` (usart = pins 13 TX/14 RX, lpuart = pins 15 TX/16 RX), `write(str\|byte\|[bytes]\|ArrayBuffer, ...)`, `read(n[, ms])`, `readln([ms])`, `readAny([ms])` → string/undefined, `readBytes(n[, ms])` → ArrayBuffer, `expect(pattern\|[patterns][, ms])` → index, `end()` |
| `storage` | `openFile(path, "r"\|"w"\|"rw", "open_existing"\|"open_always"\|"open_append"\|"create_new"\|"create_always")` → File (`read("ascii"\|"binary", n)`, `write(str\|ArrayBuffer)`, `seekAbsolute/seekRelative`, `tell`, `size`, `eof`, `truncate`, `copyTo(file, n)`, `close`, `isOpen`); `fileExists`, `directoryExists`, `fileOrDirExists`, `makeDirectory`, `readDirectory(path)` → `[{path (name only), isDirectory, size, timestamp}]`, `stat(path)` → `{path, isDirectory, size, accessTime}`, `remove`, `rmrf`, `rename`, `copy`, `fsInfo("/ext")`, `nextAvailableFilename(dir, name, ext, maxLen)`, `arePathsEqual`, `isSubpathOf` |
| `badusb` | `setup([{vid, pid, mfrName, prodName, layoutPath}])`, `isConnected()`, `press("CTRL", "a")`, `hold(...)`, `release(...)`, `print(str[, delayMs])`, `println(...)`, `altPrint`, `altPrintln`, `quit()` — test on your own computer only |
| `math` | `abs`, `acos`, `acosh`, `asin`, `asinh`, `atan`, `atanh`, `cbrt`, `ceil`, `cos`, `exp`, `floor`, `log`, `max`, `min`, `pow`, `random`, `sign`, `sin`, `sqrt`, `trunc`, `isEqual(a, b, eps)`, `PI`, `E`, `EPSILON` |

GUI views (`require("gui/<name>")`; props from each `modules/js_gui/<name>.c`):

| View | Props | Children | Event contract → item |
|---|---|---|---|
| `submenu` | `header` | **strings** (menu entries) | `chosen` → index |
| `dialog` | `header`, `text`, `left`, `center`, `right` | – | `input` → `"left"\|"center"\|"right"` |
| `text_input` | `header`, `minLength`, `maxLength`, `defaultText`, `defaultTextClear` | – | `input` → string |
| `byte_input` | `header`, `length`, `defaultData` (Uint8Array) | – | `input` → ArrayBuffer |
| `number_input` | `header`, `minValue`, `maxValue`, `defaultValue` | – | `input` → number |
| `text_box` | `text`, `font`, `focus` | – | – |
| `popup` | `header`, `text`, `timeout` (ms) | – | `timeout` |
| `widget` | – | `{element:"string"\|"string_multiline"\|"text_box"\|"text_scroll"\|"button"\|"icon"\|"rect"\|"circle"\|"line", ...}` | `button` → `{key, type}` |
| `button_menu` | `header` | `{type:"common"\|"control", label}` | `input` → `{index, type}` |
| `button_panel` | `matrixSizeX`, `matrixSizeY` | `{type:"button", x, y, matrixX, matrixY, icon, iconSelected}` / `{type:"label", x, y, text, font}` | `input` → `{index, type}` |
| `menu` | – | `{label, icon}` | `chosen` → index |
| `vi_list` | – | `{label, variants:[...]}` | `valueUpdate` → `{itemIndex, valueIndex}` |
| `loading`, `empty_screen` | – | – | – (loading swallows Back) |
| `file_picker` | function `pickFile(basePath, ext)` → path or `undefined` (blocking) | | |
| `icon` | functions `getBuiltin("DolphinWait_59x54")`, `loadFxbm(path)` → IconData for widget/menu | | |

Doc drift: `documentation/js/js_gui__submenu.md` and the `js_gui.md` example still show an `items`
prop; since JS SDK 0.4 submenu entries are **children**: `submenuView.makeWith({header: "Pick"}, ["A", "B"])`.
Direct canvas drawing (ViewPort) is not available from JS; use `widget` elements.

## 4. Event loop and GUI pattern

Nothing happens asynchronously unless the script calls `eventLoop.run()`, which blocks until
`eventLoop.stop()`. Callbacks get `(subscription, item, ...extraArgs)`; because there are no
closures, everything a callback needs is passed as extra args, and returning an array of the same
length replaces those args for the next call (state without globals):

```js
let eventLoop = require("event_loop");
eventLoop.subscribe(eventLoop.timer("periodic", 1000), function (sub, _item, count, loop) {
    print("tick", count);
    if (count === 5) loop.stop();
    return [count + 1, loop];          // new extra args for the next tick
}, 0, eventLoop);
eventLoop.run();
```

Rules: one callback per event source; `sub.cancel()` unsubscribes; GUI apps must handle
`gui.viewDispatcher.navigation` (Back) or the user cannot leave; a script that ends without `run()`
simply exits.

## 5. Complete example

Submenu that blinks the LED, reads a GPIO pin and exits. Save as `/ext/apps/Scripts/gpio_menu.js`.
Checked against the module sources (submenu children, dialog `input`, gpio `init`/`read`,
notification `blink`); same structure as the official `gui.js`/`gpio.js` examples.

```js
// gpio_menu.js - blink the LED or read PA7 (header pin 2) from a submenu.
let eventLoop = require("event_loop"); // first: gui and gpio depend on it
let gui = require("gui");
let submenuView = require("gui/submenu");
let dialogView = require("gui/dialog");
let gpio = require("gpio");
let notify = require("notification");

let pin = gpio.get("pa7"); // same as gpio.get(2)
pin.init({ direction: "in", inMode: "plain_digital", pull: "up" });

let views = {
    menu: submenuView.makeWith({ header: "GPIO demo" }, ["Blink LED", "Read PA7", "Exit"]),
    result: dialogView.makeWith({ header: "PA7", text: "?", center: "OK" }),
};

eventLoop.subscribe(views.menu.chosen, function (_sub, index, gui, views, loop, notify, pin) {
    if (index === 0) {
        notify.blink("green", "short");
    } else if (index === 1) {
        views.result.set("text", pin.read() ? "HIGH (1)" : "LOW (0)");
        gui.viewDispatcher.switchTo(views.result);
    } else {
        loop.stop();
    }
}, gui, views, eventLoop, notify, pin);

// any dialog button returns to the menu
eventLoop.subscribe(views.result.input, function (_sub, _button, gui, views) {
    gui.viewDispatcher.switchTo(views.menu);
}, gui, views);

// Back: leave from the menu, otherwise return to it
eventLoop.subscribe(gui.viewDispatcher.navigation, function (_sub, _item, gui, views, loop) {
    if (gui.viewDispatcher.currentView === views.menu) {
        loop.stop();
    } else {
        gui.viewDispatcher.switchTo(views.menu);
    }
}, gui, views, eventLoop);

gui.viewDispatcher.switchTo(views.menu);
eventLoop.run();
```

Run: `python3 scripts/flipper_serial.py push gpio_menu.js /ext/apps/Scripts/` then Apps → Scripts →
gpio_menu, or `cmd "js /ext/apps/Scripts/gpio_menu.js" --timeout 60`. PA7 reads HIGH with the
internal pull-up and LOW when tied to GND (pin 8/11/18). Do not drive pins above 3.3 V.

## 6. JS SDK (TypeScript) workflow

Needs Node.js + npm (`documentation/js/js_developing_apps_using_js_sdk.md`, `packages/create-fz-app`):

```bash
npx @flipperdevices/create-fz-app@latest      # wizard: project name + package manager
cd <app_name>
npm start                                      # tsc -> esbuild -> upload -> js <file>, prints output
```

- Code lives in `index.ts`; imports are `import * as gui from "@flipperdevices/fz-sdk/gui";`
  (the firmware strips the `@flipperdevices/fz-sdk/` prefix, so `require("gui")` is equivalent).
  Order still matters: event_loop, gui, then views.
- `fz-sdk.config.json5`: `build.output` (`dist/<app>.js`), `build.minify` (default false; minified
  errors are unreadable), `build.enforceSdkVersion` (prepends `checkSdkCompatibility(1, 0)`),
  `upload.output` (default `/ext/apps/Scripts/<app>.js`).
- `npm start` finds the port by serial `flip_*` (fallback VID:PID 0483:5740), runs
  `storage remove`, `storage write_chunk`, then `js <file>` over the CLI and streams output until
  `Script done!`. Close qFlipper/lab.flipper.net first. The build turns arrow functions etc. into
  mJS-compatible code, but closures still do not work at runtime: keep passing extra args.
- One `.ts` file per app (no local imports yet); use `load()` for extra files (untyped).
- Share the built `dist/<app>.js`: that plain JS file is what runs on the device.

## 7. JS or C?

| Choose JS when | Choose C (`.fap`, ufbt) when |
|---|---|
| quick automation: menus, dialogs, files, GPIO toggling, UART bridges, BadUSB scripting | you need Sub-GHz/NFC/RFID/IR radio APIs (official JS has none; forks add some, §8) |
| no toolchain wanted; edit on PC, `npm start` or push + `js` | custom drawing (canvas/ViewPort), animations, games, tight timing |
| script must run across firmware updates (JS SDK major stays 1) | performance, memory control, threads, large data |
| prototyping a UI flow before writing C | shipping to the app catalog or using SDK libraries |

JS scripts are slower and RAM-limited (each `require` loads a plugin; heap is shared with the
system), but they survive firmware updates as long as the JS SDK major matches, while a `.fap`
must be rebuilt when the firmware API major changes.

## 8. Variant notes (Momentum / Unleashed)

Both forks keep JS SDK **1.0** and the same core modules and GUI views, so official scripts run
unchanged. Differences (from `js_app/modules`, `js_modules.c`, `packages/fz-sdk`):

| | Momentum | Unleashed |
|---|---|---|
| `flipper.firmwareVendor` | `"momentum"` | `"unleashed"` |
| Extra modules | `subghz`, `i2c`, `spi`, `blebeacon`, `usbdisk`, `vgm`, `infrared` (in source; not in the `mntm-012` SD package) | `subghz`, `infrared`, `i2c`, `spi`, `blebeacon`, `usbdisk`, `vgm` |
| `doesSdkSupport` features | `blebeacon`, `i2c`, `spi`, `infrared-send`, `subghz`, `usbdisk`, `vgm`, `gui-textinput-illegalsymbols`, `storage-virtual`, `usbdisk-createimage` | `gpio-pwm`, `gui-widget`, `serial-framing`, `gui-widget-extras`, `blebeacon`, `i2c`, `spi`, `infrared-send`, `subghz`, `usbdisk`, `usbdisk-createimage`, `vgm` |
| Other API extras | `storage.virtualInit(img)/virtualMount()/virtualQuit()` (mount a FAT image at `/mnt`); `text_input` prop `illegalSymbols` | – |
| SDK packages | `npx @next-flip/create-fz-app-mntm@latest`, imports `@next-flip/fz-sdk-mntm/<module>` | `npx @darkflippers/create-fz-app-ul@latest`, imports `@darkflippers/fz-sdk-ul/<module>` |
| `js` CLI command | SD plugin (`cli_js.fal`) | SD plugin (`cli_js.fal`) |

Extra module APIs (Momentum `packages/fz-sdk/*/index.d.ts`; Unleashed identical names):
`subghz`: `setup()`, `setFrequency(hz)`, `getFrequency()`, `setRx()`, `getRssi()`, `getState()`,
`setIdle()`, `isExternal()`, `transmitFile(path[, repeat])`, `end()`. `infrared`:
`sendSignal(protocol, address, command[, options])`, `sendRawSignal(timings[, startFromMark,
{frequency, dutyCycle}])`. `i2c`: `isDeviceReady(addr)`, `write(addr, data)`, `read(addr, len)`,
`writeRead(addr, data, len)`. `spi`: `acquire()`, `write`, `read`, `writeRead`, `release()`.
`blebeacon`: `setConfig(mac[, power, minInt, maxInt])`, `setData(bytes)`, `start()`, `stop()`,
`keepAlive(bool)`, `isActive()`. `usbdisk`: `createImage(path, size)`, `start(path)`,
`wasEjected()`, `stop()`. `vgm` (Video Game Module IMU): `getPitch()`, `getRoll()`, `getYaw()`,
`deltaYaw(angle[, timeout])`.
Portable scripts should gate fork-only code: `if (doesSdkSupport(["subghz"])) { ... }`. Radio
transmission (Sub-GHz, IR, BLE beacons) is subject to local law; use it on your own equipment.

## 9. Gotchas

- `require` order: `event_loop` → `gui` → `gui/*`; `gpio` after `event_loop`. Wrong order or a
  second `require` of the same module aborts the script.
- No closures: a callback cannot rely on the variables around it; pass everything as extra
  `subscribe` args and return `[...]` to update them (the documented pattern).
- Submenu entries are children (`makeWith(props, ["A", "B"])`), not an `items` prop (docs outdated).
- `js` from the CLI refuses while another app runs, and keeps the loader locked until the script ends.
- `print` with a GUI view active is invisible on screen (console is hidden): use `console.log` +
  CLI `log`, or run via `js` in the CLI.
- No `try/catch`: functions signal failure by returning `undefined`/`false`; check before use.
- Strings are bytes: non-ASCII text renders badly and `length` counts bytes.
- A missing `/ext/apps_data/js_app/plugins/*.fal` (no SD, stale resources after a firmware change)
  shows as `module load fail`; reinstall the firmware's SD resources.
