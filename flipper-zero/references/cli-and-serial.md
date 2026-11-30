# Flipper Zero USB CLI, serial scripting and RPC

What's here: how to reach the Flipper's text CLI over USB, every command of the current official
firmware with exact syntax, how to script the CLI reliably (prompt/echo/transfer protocol), how to
identify the firmware fork and API version, and how to install/launch a `.fap` without qFlipper.
Read it before sending anything to the device or when a command/transfer misbehaves.

Verified against: official firmware `dev` (Nov 2026, API 88.5; latest release 1.5.1 = API 88.2),
Momentum `mntm-012`/dev (API 87.1), Unleashed `unlshd-095` (API 88.26). Command availability can
change between releases: when in doubt, run `help` on the device.

## Contents
1. [Connecting](#1-connecting) · 2. [Terminals](#2-terminals) · 3. [Scripting rules](#3-scripting-the-cli)
4. [Command reference](#4-command-reference-official-firmware) · 5. [Identify firmware & API](#5-identify-firmware-fork-and-api)
6. [RPC mode](#6-protobuf-rpc-mode) · 7. [SDK scripts & flipper_serial.py](#7-sdk-scripts-and-flipper_serialpy)
8. [Installing and launching a .fap](#8-installing-and-launching-a-fap) · 9. [Variant notes](#9-variant-notes-momentum--unleashed) · 10. [Gotchas](#10-gotchas)

## 1. Connecting

The Flipper enumerates as a USB CDC-ACM serial port (firmware: `targets/f7/furi_hal/furi_hal_usb_cdc.c`):

| Field | Value |
|---|---|
| VID:PID | `0483:5740` (generic STM32 VCP ids, other STM32 boards share them) |
| Manufacturer / product | `Flipper Devices Inc.` / `Flipper <Name>` |
| Serial number | `flip_<Name>` (best way to recognise a Flipper; used by ufbt and the JS SDK) |
| Linux | `/dev/ttyACM0` (stable: `/dev/serial/by-id/usb-Flipper_Devices_Inc._Flipper_<Name>_flip_<Name>-if00`) |
| macOS | `/dev/cu.usbmodemflip_<Name>1` (use `cu.*`, not `tty.*`) |
| Windows | `COMn` (Device Manager → Ports; serial number is sometimes not reported) |

- **Baud rate is irrelevant** (USB CDC). Tools pass 230400 or 115200; any value works.
- **A session starts when DTR goes high** (a terminal opens the port): after ~0.1 s the firmware prints
  an ASCII-art banner, `Firmware version: <branch> <version> (<hash> built on <date>)` and the prompt
  `>: `. Closing the port (DTR low) ends the session; reopening starts a new one
  (firmware: `applications/services/cli/cli_vcp.c`, `lib/toolbox/cli/shell/`).
- **Only one program can hold the port.** Close qFlipper, any lab.flipper.net tab (WebSerial),
  `ufbt cli`, screen/minicom before scripting. Busy port symptoms: `Device or resource busy` or
  `Could not exclusively lock port` (Linux/macOS), `Access is denied`/`PermissionError` (Windows),
  or a port that opens but never shows a prompt.
- Linux `Permission denied` = missing rights, not busy: add the user to `dialout` (Debian/Ubuntu) or
  `uucp` (Arch) or install Flipper's udev rules (qFlipper ships them), then log in again.
- **No port at all?** Charge-only cable; Flipper in DFU mode (black screen); or an app that switches USB
  to another profile is running (Bad USB, U2F, USB remote/HID, Momentum/Unleashed mass storage). Exit
  the app and the CDC port comes back.

## 2. Terminals

| Tool | Command | Exit |
|---|---|---|
| ufbt | `ufbt cli` (`FLIP_PORT=/dev/ttyACM1` if several) — runs `scripts/serial_cli.py` = pyserial miniterm `--raw` at 230400 | Ctrl+] |
| pyserial | `python3 -m serial.tools.miniterm --raw /dev/ttyACM0 230400` | Ctrl+] |
| screen | `screen /dev/ttyACM0 115200` | Ctrl+A k |
| picocom | `picocom /dev/ttyACM0` | Ctrl+A Ctrl+X |
| minicom | `minicom -D /dev/ttyACM0` | Ctrl+A X |
| PuTTY (Windows) | Connection type Serial, `COM5`, any speed | close window |
| Browser | lab.flipper.net → CLI (Chrome/Edge, WebSerial) | close tab |

Interactive niceties (firmware line editor): Up/Down history, Tab completion, Ctrl+L clears screen,
Ctrl+C clears the current line or stops a streaming command, `exit` ends the session.
The shell sends its own echo, so turn off local echo; Enter must send CR (`\r`); LF is ignored.

## 3. Scripting the CLI

Exact wire behaviour (what `scripts/flipper/storage.py` from the SDK relies on):

1. Open the port, wait for `>: ` (banner end), flush input, send `device_info\r`, read until
   `hardware_model`, then until the prompt. Now you are in sync.
2. Send `<command>\r` (**CR only**). The shell echoes the command, then `\r\n`.
3. Command output follows, then the shell prints `\r\n>: `. So: read one line (echo), then read until
   `\r\n>: ` — that is the output. Commands that succeed silently (`storage mkdir`, `loader open`) print
   nothing.
4. Streaming commands (`log`, `top`, `ir rx`, `subghz rx`, `input dump`, `echo`) never return on
   their own: send `\x03` (Ctrl+C) and read until the prompt.
5. Some output contains ANSI colour/cursor codes (`help`, errors, `top`): strip `\x1b[...X` before
   parsing.

Rules that save debugging time:
- **Printable ASCII only.** The line editor drops bytes outside 0x20–0x7E, so non-ASCII file names
  cannot be addressed from the CLI (use qFlipper/SD reader). Paths with spaces must be in `"..."`;
  a `"` inside a path cannot be escaped.
- **Errors are plain text, exit status does not exist.** Detect them by string:

  | Output | Meaning |
  |---|---|
  | ``could not find command `x`, try `help` `` | not built in and no `/ext/apps_data/cli/plugins/cli_x.fal` |
  | `this command cannot be run while an application is open` | command needs the loader lock: exit the app (`loader close`) |
  | `failed to load external command` | plugin `.fal` incompatible with firmware (stale SD resources) |
  | `<cmd>: illegal option -- <arg>` + `usage: ...` | wrong arguments |
  | `Storage error: <desc>` | `file/dir not exist`, `file/dir already exist`, `access denied`, `invalid name/path`, `filesystem not ready` (no SD) |

- Commands run while an app is open only if registered "parallel safe": `info`, `device_info`, `!`,
  `storage`, `loader`, `log`, `top`, `free`, `date`, `uptime`, `power`, `input`, `nfc`,
  `start_rpc_session`. Everything else (`gpio`, `led`, `vibro`, `i2c`, `ir`, `subghz`, `rfid`, `ikey`,
  `onewire`, `bt`, `crypto`, `js`, `update`, `sysctl`, `buzzer`) refuses while an app is running.
- Some commands ask `(y/n)` and block on one byte: `factory_reset`, `storage format /ext`, `gpio
  mode/set` on debug pins (PA13, PA14, PB6, PB7, PB14, PB8, PB9). Send `y` (or anything else to cancel).
- **Command plugins live on the SD card.** `ir`, `subghz`, `rfid`, `ikey`, `nfc`, `onewire`, `buzzer`,
  `neofetch` are `.fal` files in `/ext/apps_data/cli/plugins/` (installed with the firmware's SD
  resources), so they vanish without an SD card. The list is rescanned on SD insert/remove; after
  copying a new `cli_<name>.fal` by hand, run `reload_ext_cmds`.

## 4. Command reference (official firmware)

Syntax is taken from the usage strings in the sources (`applications/services/cli/cli_main_commands.c`,
`storage/storage_cli.c`, `loader/loader_cli.c`, `applications/main/*/*_cli.c`, `power/power_cli.c`, ...).
"SD" = external plugin.

### System
| Command | Notes |
|---|---|
| `help`, `?` | list commands (incl. SD plugins) |
| `info device` | `key : value` lines, dotted keys (see §5) |
| `info power` / `info power_debug` | `charge.level`, `charge.state`, `battery.voltage`, `battery.current`, `battery.temp`, `battery.health`, ... |
| `device_info`, `!` | same as `info device` but legacy underscore keys (`hardware_model`, `firmware_origin_fork`) |
| `uptime` | `Uptime: 1h2m3s` |
| `date` | prints `2026-11-30 14:05:00 1` (last field = ISO weekday 1–7) |
| `date 2026-11-30 14:05:00 1` | set RTC; all 7 fields required (`%Y-%m-%d %H:%M:%S %u`) |
| `log [none\|error\|warn\|info\|default\|debug\|trace]` | stream system log (incl. JS `console.*`, FURI_LOG from your app) until Ctrl+C; level reverts afterwards |
| `top [interval]` | thread list, heap, CPU; refreshes every 1 s until Ctrl+C; `top 0` = one snapshot, `top 500ms`. (`ps` no longer exists) |
| `free`, `free_blocks` | heap statistics / free block dump |
| `echo` | echoes input until Ctrl+C (link test); `sleep 5s` waits (`ms`/`s`/`m`/`h`) |
| `sysctl debug <0\|1>` | debug flag: unlocks hidden test subcommands (`power 3v3`, `bt tx_*`, `subghz tx_carrier`...) |
| `sysctl heap_track <none\|main>` | heap tracking for app main thread (`tree`/`all` in debug builds) |
| `power off` / `power reboot` / `power reboot2dfu` | reboot2dfu = USB DFU bootloader (port disappears) |
| `power 5v <0\|1>` | 5 V on GPIO header pin 1 (OTG) |
| `update install /ext/update/<dir>/update.fuf` | apply an update package; also `update backup /ext/int.tar`, `update restore /ext/int.tar` |
| `factory_reset` | asks y/n, wipes `/int` on next boot |
| `exit`, `reload_ext_cmds` | end session / rescan `/ext/apps_data/cli/plugins` |
| `start_rpc_session` | switch this session to protobuf RPC (§6) |
| `neofetch`, `hello_world`, `subshell_demo` | SD demo plugins |

### Storage (`storage <cmd> <path> [args]`, paths start with `/int` or `/ext`; `/any` = ext if present)
| Command | Output / notes |
|---|---|
| `storage info /ext` (`/int`) | label, FS type, `NNNKiB total`, `NNNKiB free`, SD card id |
| `storage list <dir>` | `\t[D] name` / `\t[F] name 1234b` / `\tEmpty`; `storage list /` shows `int ext any` |
| `storage tree <dir>` | recursive list, full paths |
| `storage stat <path>` | `File, size: 1234b` / `Directory` / `Storage, XKiB total, YKiB free` (for `/ext`) |
| `storage read <file>` | `Size: N` then raw content (text only: no binary-safe framing) |
| `storage read_chunks <file> <chunk>` | binary-safe download, see protocol below |
| `storage write <file>` | **appends** typed text until Ctrl+C (interactive only) |
| `storage write_chunk <file> <N>` | binary-safe upload of exactly N bytes, **appends** |
| `storage copy <src> <dst>` / `storage rename <src> <dst>` | rename = move |
| `storage remove <path>` | file or **empty** dir (non-empty: `access denied`) |
| `storage mkdir <dir>` | parent must exist; existing dir → `already exist` |
| `storage md5 <file>` | 32 hex chars |
| `storage timestamp <path>` | `Timestamp <unix>` |
| `storage extract <file.tar\|file.ths> <dir>` | unpack a tar (`.ths` = heatshrink-compressed tar) |
| `storage format /ext` | asks y/n, erases the SD card |

Transfer protocol (mirror `scripts/flipper/storage.py`; `flipper_serial.py` implements it):

```
upload:   [storage remove "<f>"]                # write_chunk appends -> delete old file first
          > storage write_chunk "<f>" <N>\r     # N <= 8192 per chunk (SDK default)
          < echo\r\n  then  "Ready\r\n"  (or "Storage error: ...\r\n" -> abort)
          > exactly N raw bytes                  # no echo, no escaping
          < "\r\n>: "                            # repeat per chunk; N=0 creates an empty file
download: > storage read_chunks "<f>" 8192\r
          < echo\r\n "Size: <total>\r\n"         (or "Storage error: ...")
          loop: < "\r\nReady?\r\n"  > any 1 byte (e.g. "y")  < min(8192, remaining) raw bytes
          < "\r\n" then "\r\n>: "
verify:   storage md5 "<f>"  == local md5
```

### Loader (apps)
| Command | Notes |
|---|---|
| `loader list` | internal + settings app names |
| `loader open <name\|path> [args]` | `loader open "/ext/apps/Tools/my_app.fap"`, `loader open Infrared`, `loader open "JS Runner" /ext/apps/Scripts/x.js`, `loader open "Sub-GHz" /ext/subghz/garage.sub`. Success prints **nothing** |
| `loader close` | `Application "X" was closed` / `No application is running` / `... has to be closed manually` |
| `loader info` | `Application "X" is running` / `No application is running` |
| `loader signal <num> [hex_arg]` | send a custom signal to the running app |

Menu apps are matched by display name (`Sub-GHz`, `125 kHz RFID`, `NFC`, `Infrared`, `GPIO`,
`iButton`, `Bad USB`, `U2F`) and resolve to `/ext/apps/<Category>/<appid>.fap`. Errors:
`Loader is locked, please close the "X" first`, `Application "X" not found`, and for faps
`Preload failed, <path>: Update Application to use with this Firmware (ApiTooOld)` / `(ApiTooNew)`,
`Load failed, <path>: Update Firmware to use with this Application (MissingImports)`,
`Hardware target mismatch`, `Invalid file`.

### Hardware & radios (only on hardware you own or are authorised to test; Sub-GHz/IR TX is subject to local radio law)
| Command | Syntax |
|---|---|
| `gpio` | `gpio mode <pin> <0\|1>` (1 = output low, 0 = input), `gpio set <pin> <0\|1>`, `gpio read <pin>`; pins PA7 PA6 PA4 PB3 PB2 PC3 PC1 PC0 (+ debug pins with y/n prompt) |
| `led` | `led <r\|g\|b\|bl> <0-255>` (`bl` = backlight) |
| `vibro` | `vibro <0\|1>` (ignored in stealth mode / when vibration disabled) |
| `buzzer` (SD) | `buzzer freq <hz> [duration]`, `buzzer note <note> [duration]` |
| `i2c` | scan external bus SCL=PC0 SDA=PC1, prints address map |
| `input` | `input dump` (stream button events), `input send <up\|down\|left\|right\|ok\|back> <press\|release\|short\|long>` — remote-control the UI from a script |
| `ir` (SD) | `ir rx [raw]`; `ir tx <protocol> <hex_addr> <hex_cmd>` (e.g. `ir tx NEC 0x04 0x08`); `ir tx RAW F:38000 DC:33 <µs> <µs>...` (≤512 samples); `ir decode <in.ir> [<out.ir>]`; `ir universal list <remote>`; `ir universal <remote> <signal>` (remotes: tv, ac, audio, projector...) |
| `subghz` (SD) | `subghz rx <freq_hz> <device 0=internal\|1=external>`; `subghz rx_raw <freq_hz>`; `subghz tx <3-byte hex key> <freq_hz> <te_us> <repeat> <device>`; `subghz tx_from_file <file.sub> <repeat> <device>`; `subghz decode_raw <file.sub>`; `subghz chat <freq_hz> <device>`. TX outside the region's allowed bands is refused |
| `rfid` (SD) | `rfid read [normal\|indala]`; `rfid write\|emulate <key_type> <hex>`; `rfid raw_read <ask\|psk> <file>`; `rfid raw_emulate <file>`; `rfid raw_analyze <file>` |
| `ikey` (SD) | `ikey read`; `ikey emulate <Dallas\|Cyfral\|Metakom> <hex>`; `ikey write Dallas <hex>` |
| `onewire` (SD) | `onewire search` |
| `nfc` (SD) | opens a **sub-shell** with prompt `[nfc]>: ` and commands `scanner`, `field`, `dump`, `emulate`, `raw`, `apdu`, `mfu` (`help` inside, `exit` to leave). Refuses while the NFC app runs |
| `bt` | `bt hci_info` (radio test commands need `sysctl debug 1`) |
| `crypto` | `crypto has_key <slot>`, `encrypt <slot> <iv_hex>`, `decrypt <slot> <iv_hex>`, `store_key ...` (irreversible; secure-enclave key slots) |
| `js` | `js /ext/apps/Scripts/x.js` — runs a JS script with `print()` output on the CLI; Ctrl+C stops; ends with `Script done!` or `---- ERROR ----` (see javascript.md) |

## 5. Identify firmware fork and API

`info device` prints `%-30s: %s` lines (firmware: `targets/f7/furi_hal/furi_hal_info.c`; identical in
all three forks). The important keys (`device_info` uses `_` instead of `.` and a few legacy names):

| `info device` key | `device_info` key | Example |
|---|---|---|
| `firmware.origin.fork` | `firmware_origin_fork` | `Official` / `Momentum` / `Unleashed` (others: whatever their `FIRMWARE_ORIGIN` is) |
| `firmware.version` | `firmware_version` | `1.5.1` / `mntm-012` / `unlshd-095` |
| `firmware.branch.name` | `firmware_branch` | `1.5.1`, `dev`, `release-cfw` |
| `firmware.commit.hash`, `firmware.build.date` | `firmware_commit`, `firmware_build_date` | `9e810dc3`, `15-10-2026` |
| `firmware.api.major` / `.minor` | `firmware_api_major` / `_minor` | `88` / `2` |
| `firmware.origin.git` | `firmware_origin_git` | repo URL |
| `hardware.region.builtin` | `hardware_region` | 0 Unknown, 1 EuRu, 2 UsCaAu, 3 Jp, 4 World |
| `hardware.region.provisioned` | `hardware_region_provisioned` | `EU`, `US`, `JP`, `00`, `--` (radio region actually applied) |
| `hardware.name`, `hardware.model`, `hardware.uid` | `hardware_name`, ... | `Testy`, `Flipper Zero` |
| `protobuf.version.major/minor` | `protobuf_version_major/minor` | RPC protocol version |

Why the API matters: a `.fap` records the SDK API it was built against. The loader rejects it if
the **major** differs (`ApiTooOld`/`ApiTooNew`); the minor is not compared, but any symbol missing in
the running firmware fails with `MissingImports`
(firmware: `lib/flipper_application/application_manifest.c`). So build with the SDK of the firmware
actually installed and compare `ufbt get_apiversion` (SDK) with `firmware.api.*` (device):
`ufbt update --channel=release` (official), `ufbt update --index-url=https://up.momentum-fw.dev/firmware/directory.json`
(Momentum), `ufbt update --index-url=https://up.unleashedflip.com/directory.json` (Unleashed).
Quick device check: `python3 scripts/flipper_serial.py info` prints fork, version, API and region.

## 6. Protobuf RPC mode

`start_rpc_session` turns the current serial session into a binary RPC channel (this is what
qFlipper and lab.flipper.net use; the mobile app speaks the same protocol over BLE). Messages are
nanopb `PB_Main` structures, each prefixed with a varint length (firmware:
`applications/services/rpc/rpc.c`, schemas in the `assets/protobuf` submodule =
github.com/flipperdevices/flipperzero-protobuf). Services: system (ping, device_info, reboot,
get/set_datetime, power_info, update, factory_reset), storage (info/stat/list/read/write/delete/
mkdir/rename/md5sum/timestamp/tar_extract/backup), app (start, exit, load_file, button press/release
for apps that support RPC control), gui (screen streaming, input injection, virtual display), gpio,
property, desktop. A session ends with a `stop_session` request or when the port closes.
Use RPC only when the text CLI cannot do the job (screen streaming, remote UI); for files and app
launches the CLI above is simpler. If a crashed RPC client leaves the port silent, replug USB.

## 7. SDK scripts and flipper_serial.py

The ufbt SDK ships the official host scripts in `~/.ufbt/current/scripts/` (`$UFBT_HOME/current`).
They need pyserial: ufbt's bundled toolchain Python has it (`eval "$(ufbt -s env)"` puts it on PATH),
otherwise `pip install pyserial`. `-p auto` (default) picks the single port whose serial starts with
`flip_`.

| Script | Usage |
|---|---|
| `storage.py` | `python3 storage.py [-p PORT] send [-f] <local file or dir> <flipper path>` (recursive, skips files with equal md5 unless `-f`, creates parents) · `receive <flipper path> <local>` (recursive) · `list <path>` · `mkdir <path>` · `remove <path>` · `read <file>` · `size <file>` · `format_ext` |
| `runfap.py` | what `ufbt launch` runs: `python3 runfap.py -p auto -s dist/app.fap -t /ext/apps/<Category>/<appid>.fap [-a "<host app name>"]` → uploads, then `loader close` until no app runs, then `loader open "<target>"` |
| `serial_cli.py` | what `ufbt cli` runs: miniterm `--raw` at 230400 |

`ufbt launch` = build + `runfap.py` (target path from `fap_category`/`appid` in `application.fam`;
`ufbt launch FLIP_PORT=/dev/ttyACM1` to choose a device). `ufbt cli` opens a terminal.

This skill's helper, `scripts/flipper_serial.py` (stdlib + pyserial, same protocol as `storage.py`,
works on all three forks; global `--port`, else auto-detect; exit 0 ok / 1 device error / 2 setup):

```bash
python3 scripts/flipper_serial.py ports                       # candidate ports (serial flip_*, else 0483:5740)
python3 scripts/flipper_serial.py info [--json] [--all]       # fork, version, API major.minor, region
python3 scripts/flipper_serial.py cmd "storage info /ext"     # any command; output up to next prompt
python3 scripts/flipper_serial.py cmd "log debug" --timeout 15  # streaming: Ctrl+C sent after 15 s
python3 scripts/flipper_serial.py ls /ext/apps/Tools
python3 scripts/flipper_serial.py push [-p] local.sub /ext/subghz/   # md5-verified; '/' keeps name
python3 scripts/flipper_serial.py pull /ext/nfc/card.nfc ./
python3 scripts/flipper_serial.py mkdir -p /ext/apps_data/my_app
python3 scripts/flipper_serial.py rm [-r] /ext/apps_data/my_app
python3 scripts/flipper_serial.py install-fap dist/my_app.fap --category GPIO --launch
python3 scripts/flipper_serial.py launch /ext/apps/GPIO/my_app.fap ["arg string"]
```

## 8. Installing and launching a .fap

A `.fap` belongs in `/ext/apps/<fap_category>/<appid>.fap`; the Apps menu shows the folder name
as category (official categories: `Bluetooth`, `GPIO`, `Games`, `Infrared`, `Media`, `NFC`, `RFID`,
`Sub-GHz`, `Tools`, `USB`, `iButton`; `Scripts` holds `.js`). App data goes to
`/ext/apps_data/<appid>/`. Options, fastest first:

1. `ufbt launch` (builds, uploads, starts; closes the running app first).
2. `python3 scripts/flipper_serial.py install-fap dist/<appid>.fap --category <Category> [--launch]`
   or `storage.py send dist/<appid>.fap /ext/apps/<Category>/<appid>.fap`.
3. qFlipper → File manager → `SD Card/apps/<Category>/` → drag and drop.
4. SD card in a card reader: copy to `apps/<Category>/` on the FAT32 volume, eject cleanly.

Start it from the device (Apps → category) or `loader open "/ext/apps/<Category>/<appid>.fap"`.
If it was built for another firmware/API you get the `ApiTooOld/ApiTooNew/MissingImports` errors
from §4 — rebuild with the matching SDK instead of copying faps between forks.

## 9. Variant notes (Momentum / Unleashed)

Same shell, prompt (`>: `), storage/loader protocol and `info device` format in all three, so
`flipper_serial.py`, `storage.py` and `ufbt launch` work everywhere. Differences (verified in
`applications/services/*/application.fam`, `*_cli.c` and the release SD resources):

| Topic | Momentum (`mntm-012`) | Unleashed (`unlshd-095`) |
|---|---|---|
| Moved from firmware to SD plugins (`/ext/apps_data/cli/plugins`) | `loader`, `power`, `input`, `date`, `uptime`, `top`, `sysctl`, `gpio`, `led`, `vibro`, `i2c`, `bt`, `crypto`, `js` | `gpio`, `led`, `vibro`, `i2c`, `bt`, `crypto`, `js` |
| Still built in (work without SD) | `help`, `info`, `device_info`/`!`, `log`, `free`, `free_blocks`, `echo`, `sleep`, `storage`, `update`, `factory_reset`, `start_rpc_session` | official set minus the row above |
| Extra commands | `src` (prints repo URL), `clear` (clear screen), `storage migrate <old> <new>` (move dir, renaming duplicates), `input keyboard` (drive the UI with arrow/Enter/Backspace keys) | `rfid read ask134`, `rfid raw_read ask134 <file>` |
| `loader open` args | remainder passed **verbatim**: do not quote app args (`loader open "Sub-GHz" /ext/subghz/a b.sub`) | as official (quotes stripped) |
| `loader list` | also lists external (SD) apps | splits `Int Settings` / `Ext Settings` |
| Sub-GHz TX | limits follow user settings + region | can be extended in settings ("outside of default range") |
| `firmware.origin.fork` / git | `Momentum` / `https://github.com/Next-Flip/Momentum-Firmware` | `Unleashed` / `https://github.com/DarkFlippers/unleashed-firmware.git` |

Consequence: on Momentum without a working SD card even `loader` and `power` disappear; on both forks
`js`, `gpio`, `led` need the SD resources that match the firmware build (stale plugins → `failed to
load external command`; reinstall the firmware package or copy its `apps_data/cli/plugins`).

## 10. Gotchas

- Port held by qFlipper/lab.flipper.net → open fails or the prompt never arrives. Close them first.
- Terminate commands with `\r`; wait for `\r\n>: ` before sending the next command; never type ahead
  during `write_chunk` (raw bytes would be parsed as commands if the chunk aborts).
- `storage write_chunk`/`write` append: delete the target first or the file grows.
- `storage read` is not binary-safe: use `read_chunks` (or `flipper_serial.py pull`).
- `loader open` success is silent; text after it is an error. Close the current app first (`loader
  close`) or you get `Loader is locked`.
- Many commands refuse while any app is open (`this command cannot be run while an application is
  open`) — including `js`, `gpio`, `ir`, `subghz`.
- Non-ASCII names are unreachable from the CLI; `"` in a path cannot be quoted.
- Streaming commands need Ctrl+C; `top`'s output is full of cursor escape codes (`top 0` for a single
  snapshot).
- Momentum/Unleashed move many commands to the SD card: "could not find command" usually means
  missing/outdated `/ext/apps_data/cli/plugins`, then `reload_ext_cmds`.
