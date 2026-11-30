# BadUSB scripts (Flipper DuckyScript)

The Flipper BadUSB dialect: every command the parser accepts, key and combo syntax, keyboard layouts, timing, and two worked examples. All of it was checked against `firmware: applications/main/bad_usb/helpers/ducky_script*.c`, Nov 2026.
Read this when you write, fix or explain a `.txt` script for the Bad USB app. Run `scripts/validate_flipper_file.py script.txt` before copying a script to the Flipper.

> BadUSB types on a computer as if it were a keyboard. Run scripts only on machines you own or are explicitly authorized to test.

## Contents
1. [How scripts are read](#1-how-scripts-are-read)
2. [Command reference](#2-command-reference)
3. [Keys, modifiers and combos](#3-keys-modifiers-and-combos)
4. [Keyboard layouts](#4-keyboard-layouts)
5. [Timing: why delays matter](#5-timing-why-delays-matter)
6. [Examples (your own computer)](#6-examples-your-own-computer)
7. [Variant notes (Momentum / Unleashed)](#7-variant-notes-momentum--unleashed)

---

## 1. How scripts are read

- Scripts are plain `.txt` files in `/ext/badusb/`; subfolders are allowed. Nothing is compiled. LF and CRLF line endings both work. Save as UTF-8 **without a BOM**: a BOM becomes part of the first command, which breaks `ID` and anything else on line 1.
- There is one command per line. Each line is **trimmed** at both ends, so indentation is fine, but trailing spaces after `STRING` text are lost. Blank lines are skipped.
- Commands and key names are **UPPERCASE and case-sensitive**. The argument follows after a single space.
- **An unknown command is not an error.** The parser tries the line as a key combo, and if that fails it presses the key for the line's first character and carries on (`ducky_parse_line` ignores the error). `string hello` presses `s`, `COMMAND SPACE` presses `c`, `DEL` presses `d`. The script keeps running with the wrong input, so validate scripts instead of trusting the Flipper to complain.
- Real errors do stop the script and show the line number: a bad number in `DELAY`, an unknown `MEDIA` key, `RELEASE` without `HOLD`, and similar.
- On the device: open Bad USB, pick a script, plug in the cable (or pair over BLE), and press **OK** to run. While the script runs, **Right** = Pause/Resume and **OK** = Stop. When idle, **Left** = Config and **Right** toggles USB/BLE.

## 2. Command reference

Source: the `ducky_commands[]` table in `ducky_script_commands.c` and the key tables in `ducky_script_keycodes.c`.

| Command | Argument | Behaviour |
|---|---|---|
| `REM` | any text | Comment. It still gets `DEFAULT_DELAY` added; blank lines don't |
| `DELAY` | ms, integer > 0 | Pause. `DELAY 0` is an error |
| `DEFAULT_DELAY`, `DEFAULTDELAY` | ms, ≥ 0 | Added after **every** following command |
| `STRING` | text | Types the text through the selected layout. Only ASCII characters can be typed; others are skipped |
| `STRINGLN` | text | `STRING`, then Enter |
| `STRING_DELAY`, `STRINGDELAY` | ms | Delay between characters, for the **next** `STRING`/`STRINGLN` only |
| `DEFAULT_STRING_DELAY`, `DEFAULTSTRINGDELAY` | ms | Delay between characters for every following `STRING` |
| `REPEAT` | integer > 0 | Runs the previous command N **more** times, each followed by the default delay |
| `HOLD` / `RELEASE` | key name, modifier, mouse button, or one character | Press a key until it's released. Up to 6 keys can be held at once (the docs say 5). `RELEASE` with nothing held is an error |
| `ALTCHAR` | decimal code | Alt + numpad code, e.g. `ALTCHAR 169` for ©. NumLock is switched on automatically |
| `ALTSTRING`, `ALTCODE` | text | Types each printable ASCII character via Alt + numpad. Works whatever the host keyboard layout is (Windows, some Linux) |
| `SYSRQ` | one character | Alt + PrintScreen + the key (Linux Magic SysRq) |
| `MEDIA` | media key (§3) | Consumer-control key, e.g. `MEDIA VOLUME_UP` |
| `GLOBE` | key or character | Fn/Globe + key (macOS/iPadOS), e.g. `GLOBE e` |
| `WAIT_FOR_BUTTON_PRESS` | none | Pauses until you press **OK** on the Flipper |
| `LEFTCLICK` `LEFT_CLICK` `RIGHTCLICK` `RIGHT_CLICK` `MIDDLECLICK` `MIDDLE_CLICK` `WHEELCLICK` `WHEEL_CLICK` | none | Mouse click. Can also be used with `HOLD`/`RELEASE` to drag |
| `MOUSEMOVE`, `MOUSE_MOVE` | `x y` (signed ints) | Relative mouse move |
| `MOUSESCROLL`, `MOUSE_SCROLL` | signed int | Wheel scroll |
| `ID` | `VID:PID [Manufacturer:Product]` | **Line 1 only.** USB identity: hex VID/PID, and names up to 31 characters each. Example: `ID 1234:abcd Generic:USB Keyboard`. It also switches the connection to USB |
| `BLE_ID`, `BT_ID` | `AA:BB:CC:DD:EE:FF Name` | **Line 1 only.** BLE MAC address and device name (up to 19 characters). It also switches the connection to BLE |

`ID`, `BLE_ID` and `BT_ID` are read once when the script is opened, and only from the literal first line of the file. Anywhere else they do nothing.

Numbers are decimal. Trailing junk is ignored (`DELAY 500ms` waits 500), but don't rely on it.

## 3. Keys, modifiers and combos

**Special keys:** `ENTER` `ESC`/`ESCAPE` `TAB` `SPACE` `BACKSPACE` `DELETE` `INSERT` `HOME` `END` `PAGEUP` `PAGEDOWN` `UP`/`UPARROW` `DOWN`/`DOWNARROW` `LEFT`/`LEFTARROW` `RIGHT`/`RIGHTARROW` `CAPSLOCK` `NUMLOCK` `SCROLLLOCK` `PRINTSCREEN` `PAUSE`/`BREAK` `MENU`/`APP` (context menu) `F1`…`F24`.

**Modifiers:** `CTRL`/`CONTROL`, `SHIFT`, `ALT`, `GUI`/`WINDOWS`. There is no `COMMAND`, `OPTION` or `DEL`. On a Mac, Command = `GUI` and Option = `ALT`.

**Combos:** write modifiers first, separated by spaces or hyphens, then at most one key name or a single character:

```
GUI r
CTRL-ALT DELETE
CTRL SHIFT ESC
GUI SPACE
ALT F4
SHIFT
```

- The final character is mapped through the layout but **without** that layout's Shift, so `GUI R` is the same as `GUI r`. If you need Shift, write it: `CTRL SHIFT t`.
- A line with only modifiers presses just those (for example `GUI` opens the Start menu).
- A single character on its own line (`a`) presses that key.

**MEDIA keys:** `POWER` `REBOOT` `SLEEP` `LOGOFF` `EXIT` `HOME` `BACK` `FORWARD` `REFRESH` `SNAPSHOT` `PLAY` `PAUSE` `PLAY_PAUSE` `NEXT_TRACK` `PREV_TRACK` `STOP` `EJECT` `MUTE` `VOLUME_UP` `VOLUME_DOWN` `FN` `BRIGHT_UP` `BRIGHT_DOWN`.

## 4. Keyboard layouts

The Flipper sends key *positions*, and the host turns them into characters using **its own** layout setting. If the host uses AZERTY while the Flipper assumes en-US, `STRING a` comes out as `q`. Pick the `.kl` file that matches the host's layout.

- Choose it on the device: script screen → **Left (Config)** → *Keyboard layout* → a file from `/ext/badusb/assets/layouts/`. The choice is saved in `/ext/badusb/.badusb.settings` (key `layout`). The default is `en-US.kl`; the built-in en-US table is used if the file is missing or not 256 bytes.
- `.kl` format: 256 bytes of binary data, 128 little-endian `uint16` entries for ASCII 0–127. The low byte is the HID keycode and the high byte holds the modifier bits (Shift, AltGr). Characters above 127 can't be typed through a layout.
- Shipped layouts (official): `ba-BA cz_CS da-DA de-CH de-DE de-DE-mac dvorak en-UK en-US es-ES es-LA fi-FI fr-BE fr-CA fr-CH fr-FR fr-FR-mac hr-HR hu-HU it-IT it-IT-mac ja-JP nb-NO nl-NL pt-BR pt-PT si-SI sk-SK sv-SE tr-TR`.
- On Windows, `ALTSTRING` works whatever the layout. It is slower, but it's the fallback for odd characters.

## 5. Timing: why delays matter

The Flipper sends keystrokes as soon as the host accepts them, but the host's UI is much slower. Anything typed while a window is still opening goes to the previous window or is lost. Missing delays are the main reason a script "works once, fails next time".

| Situation | Typical delay | Why |
|---|---|---|
| Start of the script | `DELAY 1000`–`2000` | The host has to enumerate the new keyboard. The first time on Windows it also installs a driver |
| After `GUI r`, `GUI SPACE` (Spotlight), `GUI` | 500 ms | Dialog or launcher animation |
| After launching an app (`ENTER` on the app name) | 1000–2000 ms | App start-up; longer on slow machines |
| Between UI actions in general | `DEFAULT_DELAY 50`–`100` | Makes the script robust on a loaded host |
| Characters dropped inside `STRING` | `DEFAULT_STRING_DELAY 5`–`20` | Remote desktops, VMs and editors with autocomplete |
| Human step needed (login, dialog) | `WAIT_FOR_BUTTON_PRESS` | You continue manually with OK |

- On macOS, the first connection of a new keyboard can open the *Keyboard Setup Assistant*, which swallows the first keystrokes. Close it once, or start with `WAIT_FOR_BUTTON_PRESS`. The official `demo_macos.txt` script suggests setting `ID` to the VID/PID of an Apple keyboard.
- Leave the script idle-safe: release anything you `HOLD`, and don't end on a modifier.

## 6. Examples (your own computer)

These are benign examples for your own machine. Each starts with a delay and waits after every launcher. Both pass the validator.

**Windows: open Notepad and type a note**
```
REM Notepad note - for my own Windows PC
DELAY 1500
GUI r
DELAY 500
STRING notepad
ENTER
DELAY 1500
DEFAULT_STRING_DELAY 5
STRINGLN Shopping list:
STRINGLN - milk
STRING - coffee
```

**Windows: open a URL in the default browser**
```
REM Opens a page via the Run dialog
DELAY 1500
GUI r
DELAY 500
STRING https://docs.flipper.net
ENTER
```

**macOS: open TextEdit and type a note**
```
REM TextEdit note - for my own Mac
DELAY 1500
GUI SPACE
DELAY 600
STRING TextEdit
DELAY 300
ENTER
DELAY 2000
GUI n
DELAY 700
STRINGLN Notes from my Flipper
STRING Remember to back up the SD card.
```

**macOS: open a URL in the default browser**
```
REM Uses Terminal's `open` command
DELAY 1500
GUI SPACE
DELAY 600
STRING Terminal
DELAY 300
ENTER
DELAY 2000
STRINGLN open https://docs.flipper.net
```

For a German Mac, select `de-DE-mac.kl` in Config; the scripts stay the same. On macOS, `GUI SPACE` assumes Spotlight is still bound to Cmd+Space.

**Useful patterns**
```
REM select the current line and copy it
HOME
HOLD SHIFT
END
RELEASE SHIFT
CTRL c

REM 60 '=' characters
STRING =
REPEAT 59

REM slow typing for one string only
STRING_DELAY 30
STRING typed slowly
```

### Common mistakes

| Symptom | Cause / fix |
|---|---|
| First characters missing | No initial `DELAY`, or no delay after `GUI r` / `GUI SPACE` / app launch |
| Wrong characters (`y`↔`z`, `@` → `"`) | Host layout ≠ selected `.kl`: pick the matching layout in Config |
| A stray letter is typed, then the script continues | Unknown or lowercase command (`string`, `COMMAND`, `DEL`): the first letter is pressed instead |
| `STRING` typed `TRING` | `STRING` with no text. The argument is taken from after the first space |
| Accented characters missing | Non-ASCII in `STRING`: use a layout that has them, or `ALTSTRING`/`ALTCHAR` on Windows |
| Custom `ID` ignored | `ID` isn't on line 1, there's a BOM or blank line before it, or the connection was switched afterwards |
| Script stops with an error | `DELAY 0`, `REPEAT` without a number, `RELEASE` without `HOLD`, unknown `MEDIA` key |
| Modifier stuck after the script | `HOLD` without `RELEASE`. Unplug, or add `RELEASE` |

## 7. Variant notes (Momentum / Unleashed)

Verified against each firmware's `applications/main/bad_usb/`.

| | Official | Momentum | Unleashed |
|---|---|---|---|
| App name | Bad USB | **Bad KB** (appid `bad_kb`) | Bad USB |
| Script folder | `/ext/badusb` | `/ext/badusb` | `/ext/badusb` |
| Settings file | `.badusb.settings` | `.badkb.settings` | `.badusb.settings` |
| USB + BLE connection, `BLE_ID`/`BT_ID` | yes (older official builds: USB only) | yes | yes |
| Command set | table §2 | identical to official | official **plus `DUCKY_LANG`** |
| Non-ASCII in `STRING` | silently skipped | silently skipped | **script error** ("Native .kl supports ASCII, not UTF-8") |
| Extra layouts | – | `colemak` (no `ja-JP`) | `colemak` |

- **`DUCKY_LANG <code>`** (Unleashed only) switches the layout from inside the script: `DUCKY_LANG de-CH` loads `/ext/badusb/assets/layouts/de-CH.kl`. `en`, `de` and `fr` are aliases for `en-US`, `de-DE` and `fr-FR`. An unknown code falls back to the built-in en-US layout. Other firmwares treat the line as an unknown command and press `d`, so scripts that use it are Unleashed-only.
- Momentum's command parser and key tables match official, apart from logging and slightly more lenient `MOUSEMOVE` argument splitting, so official-syntax scripts behave the same.
- BLE mode: use Config → Connection to switch to BLE, then pair the host with the Flipper. The BLE options are pairing persistence, pairing mode, device name and MAC. `BLE_ID` on line 1 sets the name and MAC for that script.

Validator checks for `.txt` scripts: unknown commands and wrong case (errors, with hints such as `COMMAND` → `GUI`), bad `DELAY`/`REPEAT`/`ID`/`MOUSEMOVE` arguments, `RELEASE` without `HOLD`, unknown `MEDIA` keys, `ID` not on line 1, a missing `DELAY` after launcher combos (`GUI r`, `GUI SPACE`, `CTRL ESC`, `ALT F2`, `CTRL ALT t`), no initial delay, non-ASCII text, trailing spaces after `STRING`, lines over 512 characters, and `DUCKY_LANG` (warning: Unleashed only).
