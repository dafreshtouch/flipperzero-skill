# Flipper Zero file formats (.ir .sub .nfc .rfid .ibtn)

Exact syntax for the files the Flipper apps load from the SD card: headers, key names, value formats, allowed names and byte lengths, taken from the parsers in the official firmware (`flipperdevices/flipperzero-firmware`, Nov 2026) and checked against Momentum and Unleashed.
Read this before you write or fix one of these files. Then run `scripts/validate_flipper_file.py FILE...` on the result. BadUSB scripts are covered in `badusb.md`.

## Contents

1. [Flipper Format rules (all types)](#1-flipper-format-rules-all-types)
2. [Where files live on the SD card](#2-where-files-live-on-the-sd-card)
3. [Infrared `.ir`](#3-infrared-ir)
4. [Sub-GHz `.sub`](#4-sub-ghz-sub)
5. [NFC `.nfc`](#5-nfc-nfc)
6. [LF RFID `.rfid`](#6-lf-rfid-rfid)
7. [iButton `.ibtn`](#7-ibutton-ibtn)
8. ["Cannot parse file": symptom → cause](#8-cannot-parse-file-symptom--cause)

---

## 1. Flipper Format rules (all types)

Every type except BadUSB uses the same line-based "Flipper Format" (`lib/flipper_format/flipper_format_stream.c`). Most load failures come from parser details that a human reader wouldn't notice:

| Rule | Why it matters |
|---|---|
| First two keys are `Filetype: <exact string>` and `Version: <int>` | The app compares the Filetype string exactly and rejects any version it doesn't know |
| Lines are `Key: value`, with exactly one space after the colon | The reader finds the `:` and then skips 2 characters. `Key:value` loses the first character of the value, so `Frequency:433920000` is read as 33920000 |
| Keys are case-sensitive and may contain spaces (`Device type`, `Key type`, `Rom Data`) | Keys are matched with an exact string compare |
| `#` starts a comment **only in column 0**. There are no inline comments | `# Model: X` is a comment. In `Bit: 24 # note` the note is either ignored or becomes part of a text value |
| Text values run to the end of the line, **trailing spaces included** | `Protocol: Princeton␠` fails because "Princeton " is not a known protocol |
| Names (protocols, presets, types) are case-sensitive and compared exactly | `nec` ≠ `NEC`, `IOProxXSF` ≠ `IoProxXSF` |
| Hex data: space-separated 2-digit bytes, `A0 1F 00`. Flipper writes uppercase and also reads lowercase | `A01F00` is read as one token, gives only the byte `A0`, and the byte-count check then fails |
| Numbers are decimal (`433920000`, `38000`). Floats look like `0.330000`. Booleans are `true`/`false` | Hex numbers or units (`433.92MHz`) fail to parse |
| Arrays: values separated by spaces on one line (`data: 900 450 560`). Some keys repeat on several lines (`RAW_Data`, `Frequency` in setting files) | The reader counts the values on the line |
| **Keep keys in the documented order** | The reader mostly searches *forward* from the current position. A key that appears before where it is expected is not found, or a later signal's value is picked up instead |
| LF or CRLF line endings both work. **No UTF-8 BOM** | A BOM becomes part of the first key, so `Filetype` is not found |
| The extension must match (`.ir`, `.sub`, `.nfc`, `.rfid`, `.ibtn`) | Each app's file browser filters by extension |

---

## 2. Where files live on the SD card

`/ext` is the SD card root. Copy files over with qFlipper, the mobile app, or `scripts/flipper_serial.py push LOCAL /ext/...` (see `cli-and-serial.md`).

| Path | Contents |
|---|---|
| `/ext/infrared/*.ir` | Saved remotes (`IR signals file`) |
| `/ext/infrared/assets/{tv,ac,audio,projector}.ir` | Universal remote libraries (`IR library file`). Variants add more, see §3.5 |
| `/ext/subghz/*.sub` | Sub-GHz keys and RAW recordings |
| `/ext/subghz/assets/setting_user` | Extra frequencies and custom presets (copy `setting_user.example`) |
| `/ext/subghz/assets/keeloq_mfcodes_user` | User manufacturer-key store (format in the firmware docs; not covered here) |
| `/ext/nfc/*.nfc` | NFC device dumps |
| `/ext/nfc/assets/mf_classic_dict_user.nfc`, `mf_ultralight_c_dict_user.nfc` | User key dictionaries (one hex key per line) |
| `/ext/lfrfid/*.rfid` | 125 kHz keys |
| `/ext/ibutton/*.ibtn` | iButton keys |
| `/ext/badusb/*.txt`, `/ext/badusb/assets/layouts/*.kl` | BadUSB scripts and keyboard layouts (see `badusb.md`) |
| `/int/.region_data` | Sub-GHz region band plan, written by qFlipper, the mobile app or Flipper Lab when they install firmware |

Firmware updates re-extract the bundled assets. Keep your own copy of any library file you edit. User config files use `*_user` names so that updates don't overwrite them.

---

## 3. Infrared (`.ir`)

Sources: `firmware: documentation/file_formats/InfraredFileFormats.md`, `lib/infrared/signal/infrared_signal.c`, `applications/main/infrared/infrared_remote.c`.

### 3.1 Example: a remote for your own TV

```
Filetype: IR signals file
Version: 1
#
name: Power
type: parsed
protocol: NECext
address: EE 87 00 00
command: 5D A0 00 00
#
name: Vol_up
type: parsed
protocol: Samsung32
address: 07 00 00 00
command: 07 00 00 00
#
name: Input
type: raw
frequency: 38000
duty_cycle: 0.330000
data: 9024 4512 579 552 579 552 579 1683 579 552 579
```

A file holds any number of signals. Each signal starts with `name:`. The `#` lines between signals are just comments for readability.

### 3.2 Fields (order matters)

| Key | Signal type | Format | Rules |
|---|---|---|---|
| `name` | both | text | Printable ASCII; must come first. The on-device editor allows 22 characters |
| `type` | both | `parsed` or `raw` | Lowercase |
| `protocol` | parsed | name | One of the table in §3.3, exact case |
| `address` | parsed | 4 hex bytes | **Little-endian uint32**, zero-padded |
| `command` | parsed | 4 hex bytes | Little-endian uint32, zero-padded |
| `frequency` | raw | uint, Hz | 10000–1000000. Usually 38000 (36000 for RC5/RC6, 40000 for Sony) |
| `duty_cycle` | raw | float | Greater than 0 and at most 1. Usually `0.330000` |
| `data` | raw | uints, µs | 1–1024 values, alternating mark (carrier on) and space, starting with a mark. Positive values only |

The signal order must be `name, type, protocol, address, command` or `name, type, frequency, duty_cycle, data`.

### 3.3 Parsed protocols (`lib/infrared/encoder_decoder/*/infrared_protocol_*.c`)

The loader **rejects** an address or command that has bits set above the protocol's width ("out of range"). Bytes are little-endian: `address: EE 87 00 00` means 0x87EE, and NEC address 0x04 is written `04 00 00 00`.

| Protocol | Address bits (max) | Command bits (max) | Carrier |
|---|---|---|---|
| `NEC` | 8 (`FF`) | 8 | 38 kHz |
| `NECext` | 16 (`FF FF`) | 16 | 38 kHz |
| `NEC42` | 13 (`FF 1F`) | 8 | 38 kHz |
| `NEC42ext` | 26 | 16 | 38 kHz |
| `Samsung32` | 8 | 8 | 38 kHz |
| `RC5` | 5 (`1F`) | 6 (`3F`) | 36 kHz |
| `RC5X` | 5 | 7 (`7F`) | 36 kHz |
| `RC6` | 8 | 8 | 36 kHz |
| `SIRC` | 5 | 7 | 40 kHz |
| `SIRC15` | 8 | 7 | 40 kHz |
| `SIRC20` | 13 | 7 | 40 kHz |
| `Kaseikyo` | 26 | 10 | 38 kHz |
| `RCA` | 4 (`0F`) | 8 | 38 kHz |
| `Pioneer` | 8 | 8 | 40 kHz |

The official doc's list stops at RCA, but `Pioneer` is in the code enum and in all three firmwares. On the device, the CLI command `ir` with no arguments prints usage, including the protocols that firmware supports.

*NEC vs NECext:* standard NEC sends the address and its inverse. If a capture shows an address byte that isn't followed by its inverse, Flipper decodes it as `NECext` with a 16-bit address. Keep whatever the Flipper decoded; don't "simplify" NECext to NEC.

### 3.4 Raw signals

- Timings come straight from the receiver. Captures normally have an odd count (they start and end with a mark). The 1024-value limit is a hard reject.
- Hold-to-repeat isn't stored. A long capture (button held down) makes a long, slow replay, so capture with a quick press.
- Raw files from other tools (Pronto, LIRC) must be converted to µs durations. Negative signs (Sub-GHz style) are invalid here.

### 3.5 Universal remote libraries

Same format, but with `Filetype: IR library file`. The normal remote browser refuses to open these files ("Library file can't be loaded in this context"). The universal remote reads the file and sends **every** signal whose `name` matches the pressed button, one after another. That is why `tv.ir` holds hundreds of `name: Power` entries. Precede each device's block with `# Model: <name>` (a convention from `firmware: documentation/UniversalRemotes.md`).

| File in `/ext/infrared/assets/` | Button names, exact | Firmware |
|---|---|---|
| `tv.ir` | `Power Mute Vol_up Vol_dn Ch_next Ch_prev` | all |
| `audio.ir` | `Power Mute Play Pause Prev Next Vol_up Vol_dn` | all |
| `ac.ir` | `Off Dh Cool_hi Cool_lo Heat_hi Heat_lo` | all |
| `projector.ir` | `Power Mute Vol_up Vol_dn` | official |
| `projectors.ir` | `Power Mute Vol_up Vol_dn Play Pause` | Momentum, Unleashed |
| `fans.ir` | `Power Mode Speed_up Speed_dn Rotate Timer` | Momentum, Unleashed |
| `leds.ir` | `Power_on Power_off Brightness_up Brightness_dn Red Green Blue White` | Momentum, Unleashed |
| `bluray_dvd.ir` | `Power Eject Play Pause Fast_ba Fast_fo Ok Subtitle` | Momentum |
| `monitor.ir` / `digital_sign.ir` | `POWER SOURCE MENU EXIT` / `POWER SOURCE PLAY STOP` | Momentum |

- **Use only these names.** On official and Momentum firmware, an unknown name in a built-in universal library crashes the app (`furi_assert` in `lib/infrared/signal/infrared_brute_force.c`, and Momentum calls `furi_crash` explicitly). Unleashed skips unknown names.
- **One invalid signal aborts the whole library**, for example a wrong protocol name or an address out of range. All firmwares behave this way.
- A/C signals are full state frames, so record each mode as described in `UniversalRemotes.md` (Cool_lo = cooling at 23 °C, and so on).
- *Momentum:* Infrared → Universal Remotes → "Load from file" opens **any** `.ir` file as a universal remote and makes one button per distinct name.

---

## 4. Sub-GHz (`.sub`)

Sources: `firmware: documentation/file_formats/SubGhzFileFormats.md`, `applications/main/subghz/subghz_i.c` (`subghz_key_load`), `lib/subghz/blocks/generic.c`, `lib/subghz/protocols/*.c`, `lib/subghz/subghz_setting.c`.

> Legal: transmit only on frequencies and at duty cycles allowed in your region, and only to your own devices. Official firmware refuses to transmit outside the band plan in `/int/.region_data`.

### 4.1 Examples

Key file for your own fixed-code (static) remote:
```
Filetype: Flipper SubGhz Key File
Version: 1
Frequency: 433920000
Preset: FuriHalSubGhzPresetOok650Async
Protocol: Princeton
Bit: 24
Key: 00 00 00 00 00 95 D5 D4
TE: 400
```

RAW recording:
```
Filetype: Flipper SubGhz RAW File
Version: 1
Frequency: 433920000
Preset: FuriHalSubGhzPresetOok650Async
Protocol: RAW
RAW_Data: 400 -400 400 -1200 1200 -400 400 -12000
RAW_Data: 400 -400 400 -1200 1200 -400 400 -12000
```

### 4.2 Header and preset

| Key | Format | Notes |
|---|---|---|
| `Filetype` | `Flipper SubGhz Key File` or `Flipper SubGhz RAW File` | The loader accepts either. Convention: RAW → RAW File |
| `Version` | `1` | Anything else is rejected |
| `Frequency` | uint Hz, e.g. `433920000` | Must lie in a radio band (§4.6) |
| `Preset` | full preset name (below) | The short UI names (`AM650`) are **not** accepted in files |
| `Custom_preset_module` | `CC1101` | Only when Preset is `FuriHalSubGhzPresetCustom` |
| `Custom_preset_data` | hex bytes | `RR VV RR VV … 00 00` followed by an 8-byte PA table. The byte count must be even and non-zero |
| `Protocol` | protocol name (§4.4) or `RAW` | Exact case and spacing |

| Preset name in the file | UI name | Modulation |
|---|---|---|
| `FuriHalSubGhzPresetOok270Async` | AM270 | OOK, 270 kHz bandwidth |
| `FuriHalSubGhzPresetOok650Async` | AM650 | OOK, 650 kHz bandwidth (the usual choice for remotes) |
| `FuriHalSubGhzPreset2FSKDev238Async` | FM238 | 2-FSK, ≈2.4 kHz deviation |
| `FuriHalSubGhzPreset2FSKDev12KAsync` | FM12K | 2-FSK, 12 kHz deviation |
| `FuriHalSubGhzPreset2FSKDev476Async` | FM476 | 2-FSK, ≈47.6 kHz deviation |
| `FuriHalSubGhzPresetCustom` | (from file) | CC1101 registers from `Custom_preset_data` |

Custom preset example (the AM_1 preset from the official docs):
```
Preset: FuriHalSubGhzPresetCustom
Custom_preset_module: CC1101
Custom_preset_data: 02 0D 03 07 08 32 0B 06 14 00 13 00 12 30 11 32 10 17 18 18 19 18 1D 91 1C 00 1B 07 20 FB 22 11 21 B6 00 00 00 C0 00 00 00 00 00 00
```

### 4.3 Key-file payload fields

| Key | Format | Meaning |
|---|---|---|
| `Bit` | uint | Payload length in bits. Many protocols require an **exact** value (table below) |
| `Key` | **8** hex bytes | Payload as a big-endian uint64, right-aligned. A 24-bit code 0x95D5D4 is written `00 00 00 00 00 95 D5 D4` |
| `TE` | uint µs | Base pulse width. **Required** for Princeton, Holtek_HT12X, SMC5326, Legrand and BinRAW. Optional elsewhere |
| `Guard_time` | uint | Princeton only. Gap between repeats, in units of TE. Valid range 15–72; default 30 |
| `Repeat` | uint | Optional on many static protocols: how many times to repeat on transmit |

Bit values the loader enforces for common static protocols (`subghz_block_generic_deserialize_check_count_bit`):

| Bit | Protocols |
|---|---|
| exact 8 / 10 / 12 | `LinearDelta3` 8, `Linear` 10, `Ansonic` 12, `Holtek_HT12X` 12 |
| exact 18 | `BETT`, `Clemsa`, `Legrand`, `Elplast` |
| exact 24 / 25 | `Princeton`, `GateTX`, `MegaCode`, `Marantec24` 24, `SMC5326` 25 |
| exact 28–40 | `Roger` 28, `Magellan`/`Feron` 32, `GangQi` 34, `Mastercode` 36, `Doitrand` 37, `Holtek`/`Dooya`/`Nero Sketch` 40 |
| exact 42–64 | `Hollarm` 42, `Hormann HSM` 44, `Honeywell` 48, `Marantec` 49, `Phoenix_V2` 52, `CAME TWEE` 54, `Nero Radio` 56, `Power Smart`/`Revers_RB2` 64 |
| range | `CAME` 12–42 (12/18/24/25 typical), `Nice FLO` 12–24, `Cham_Code` ≤ 10, `Intertechno_V3` 32 or 36, `Dickert_MAHS` ≥ 36 |

The surest way to get a file right is to start from a file the Flipper saved itself, or from the unit-test samples in `firmware: applications/debug/unit_tests/resources/unit_tests/subghz/<protocol>.sub`, and change only `Key`.

### 4.4 Protocol names (official, `lib/subghz/protocols/protocol_items.c`)

Static (fixed code): `Princeton`, `CAME`, `CAME TWEE`, `Nice FLO`, `GateTX`, `Holtek`, `Holtek_HT12X`, `Linear`, `LinearDelta3`, `Cham_Code`, `MegaCode`, `Hormann HSM`, `Nero Sketch`, `Nero Radio`, `Power Smart`, `Marantec`, `Marantec24`, `BETT`, `Doitrand`, `Phoenix_V2`, `Honeywell`, `Magellan`, `Intertechno_V3`, `Clemsa`, `Ansonic`, `SMC5326`, `Dooya`, `Mastercode`, `Legrand`, `Dickert_MAHS`, `GangQi`, `Hollarm`, `Revers_RB2`, `Feron`, `Roger`, `Elplast`, plus the special `RAW` and `BinRAW`.

Dynamic (rolling code): `KeeLoq`, `Star Line`, `Faac SLH`, `Nice FloR-S`, `CAME Atomo`, `iDo 117/111`, `KIA Seed`, `Somfy Telis`, `Somfy Keytis`, `Scher-Khan`, `Security+ 1.0`, `Security+ 2.0`, `Alutech AT-4N`, `KingGates Stylo4k`, `Hay21`. Flipper can decode these. Crafting or replaying rolling-code files is out of scope: a replayed code is either rejected or makes your own remote fall out of sync with its receiver. For your own rolling-code gate, use the remote it came with, or pair a new transmitter through the receiver's official learn procedure.

### 4.5 RAW and BinRAW semantics

- `RAW_Data` values are signed integers in µs. Positive means carrier on (high), negative means off (low). They normally alternate in sign, but real captures do sometimes contain two values of the same sign. Flipper writes at most 512 values per line, and any number of `RAW_Data` lines may follow.
- The transmitter (`lib/subghz/subghz_file_encoder_worker.c`) reads **line by line after `Protocol: RAW`** and stops at the first line that isn't `RAW_Data: …`, including blank lines and comments. A `0` value also ends transmission. Put everything else above `Protocol`.
- Very long files with very short timings (under about 10 µs) can underrun when read from a slow SD card.
- `BinRAW` (from Read with BinRAW enabled) holds `Bit` (≤ 4096), `TE`, and then one or more `Bit_RAW: n` / `Data_RAW: <hex>` pairs. Each bit of Data_RAW is one TE slot, 1 = carrier.

### 4.6 Frequencies, region, `setting_user`

- Radio bands (`targets/f7/furi_hal/furi_hal_subghz.c`): **299.999755–348.000335 MHz, 386.999938–464 MHz, 778.999847–928 MHz**. A frequency outside them is rejected on load with "Cannot parse file".
- The region plan (`/int/.region_data`) further limits **transmit** on official firmware. If the region is not provisioned, transmit is refused until the firmware is reinstalled with qFlipper, the mobile app or Flipper Lab.
- Default list (official): 300.000, 303.875, 304.250, 310.000, 315.000, 318.000, 390.000, 418.000, 433.075, 433.420, **433.920 (default)**, 434.420, 434.775, 438.900, 868.350, 915.000, 925.000 MHz. Hopper: 310, 315, 318, 390, 433.92, 868.35 MHz.

`/ext/subghz/assets/setting_user`:
```
Filetype: Flipper SubGhz Setting File
Version: 1
Add_standard_frequencies: true
Default_frequency: 433920000
Frequency: 310000000
Hopper_frequency: 315000000
Custom_preset_name: AM_1
Custom_preset_module: CC1101
Custom_preset_data: 02 0D 03 07 08 32 0B 06 14 00 13 00 12 30 11 32 10 17 18 18 19 18 1D 91 1C 00 1B 07 20 FB 22 11 21 B6 00 00 00 C0 00 00 00 00 00 00
```
`Frequency` and `Hopper_frequency` can repeat. An invalid frequency is dropped without any message. Presets are embedded in the `.sub` file at save time, so another Flipper can load the file without having that preset.

### 4.7 Variant notes (Momentum / Unleashed)

- **Extra protocols** (verified in each `protocol_items.c`). Both firmwares add `Allstar Firefly`, `Beninca ARC`, `Ditec GOL4`, `Honeywell Sec`, `Jarolift`, `KeyFinder`, `Nord ICE` and `Treadmill37`. Momentum also adds `Hormann BiSecur`, `POCSAG` and `X10`. Unleashed also adds `BelKorn`, `Doorbell32`, `Faac TM`, `Freezer`, `KeyFinder2`, `Prastel`, `Proteco` and `Telcoma/Cardin EDGE`. Both *remove* `KIA Seed`, `Scher-Khan` and `Star Line`. A file using any of these won't load on the other firmwares.
- **Extended range:** both can extend the bands to 281–361, 378–481 and 749–962 MHz. Momentum: Momentum app → Protocols → "SubGHz Extend Freq Bands". Unleashed: `yes_i_want_to_destroy_my_flipper: true` in `/ext/subghz/assets/dangerous_settings`. Both projects warn that transmitting outside the CC1101 spec can damage the radio. Their stock range also takes 350 and 467 MHz without that setting. Momentum can bypass the region lock (Momentum → Protocols); you're responsible for staying legal.
- Momentum receives on any frequency and restricts only transmit. Official firmware also restricts receive to region-allowed frequencies (`momentum: documentation/SubGHzBypass&Extend.md`).
- Momentum edits the frequency list in-app (Momentum → Protocols → SubGHz Freqs). It writes the same `setting_user` file.
- Dynamic protocols carry extra keys (KeeLoq `Manufacture` on all firmwares; variants add `Seed` and others, and Unleashed adds `CounterMode`). They're irrelevant for static remotes and not covered here.
- **Sub-GHz Remote** app (built into Unleashed; Momentum documents the same app): map files in `/ext/subghz_remote/*.txt`.
  ```
  Filetype: Flipper SubRem Map file
  Version: 1
  UP: /ext/subghz/Fan_on.sub
  DOWN: /ext/subghz/Fan_off.sub
  ULABEL: Fan ON
  DLABEL: Fan OFF
  ```
  Slots are `UP DOWN LEFT RIGHT OK`, labels go in `ULABEL DLABEL LLABEL RLABEL OKLABEL`, and the optional `xBUTTON` keys take a hex code (`00` = as stored). Order is free and unused slots can be omitted.

---

## 5. NFC (`.nfc`)

Sources: `firmware: documentation/file_formats/NfcFileFormats.md`, `lib/nfc/nfc_device.c`, `lib/nfc/protocols/*/` (`*_load` functions are authoritative where they disagree with the doc).

### 5.1 Header and device types

```
Filetype: Flipper NFC device
Version: 4
Device type: NTAG/Ultralight
UID: 04 85 90 54 12 98 23
```
- `Version` 4 is current. Versions 2–3 (legacy: `Device type: NTAG215`, `UID`, `Mifare Classic`) still load. 1 is rejected.
- `Device type` must come **before** `UID`. The UID is 1–10 bytes; ISO14443-3A UIDs are 4, 7 or 10 bytes.
- Device types in Version 4 (`*_PROTOCOL_NAME`): `ISO14443-3A`, `ISO14443-3B`, `ISO14443-4A`, `ISO14443-4B`, `ISO15693-3`, `FeliCa`, `NTAG/Ultralight`, `Mifare Classic`, `Mifare Plus`, `Mifare DESFire`, `SLIX`, `ST25TB`, `NTAG4xx`, `Type 4 Tag`.
- ISO14443-3A-based types (3A, 4A, NTAG/Ultralight, Mifare Classic, DESFire) also need `ATQA: 00 44` (2 bytes, MSB first since v3) and `SAK: 00` (1 byte).
- ISO14443-3B: `Application data` (4 bytes) and `Protocol info` (3 bytes).
- ISO14443-4A: the doc shows `ATS:`, but the loader reads optional `T0`, `TA(1)`, `TB(1)`, `TC(1)` and `T1...Tk` keys. An `ATS:` line is ignored.
- For the other types (FeliCa, SLIX, ST25TB, DESFire, Plus, NTAG4xx), start from a file the Flipper saved and edit values only. Their layouts are long and specific to each type.

### 5.2 NTAG/Ultralight: an NFC tag file for your own use (e.g. a URL card)

```
Filetype: Flipper NFC device
Version: 4
Device type: NTAG/Ultralight
UID: 04 51 5C FA 6F 73 81
ATQA: 00 44
SAK: 00
Data format version: 2
NTAG/Ultralight type: NTAG213
Signature: 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
Mifare version: 00 04 04 02 01 00 0F 03
Counter 0: 0
Tearing 0: 00
Counter 1: 0
Tearing 1: 00
Counter 2: 0
Tearing 2: 00
Pages total: 45
Pages read: 45
Page 0: 04 51 5C 81
Page 1: FA 6F 73 81
Page 2: 67 48 00 00
Page 3: E1 10 12 00
Page 4: 03 10 D1 01
Page 5: 0C 55 04 65
Page 6: 78 61 6D 70
Page 7: 6C 65 2E 63
Page 8: 6F 6D FE 00
Page 9: 00 00 00 00
(… every page up to Page 39 must be listed …)
Page 40: 00 00 00 BD
Page 41: 04 00 00 FF
Page 42: 00 05 00 00
Page 43: 00 00 00 00
Page 44: 00 00 00 00
Failed authentication attempts: 0
```

| Key | Format | Notes |
|---|---|---|
| `Data format version` | uint | Use `2`, which requires `NTAG/Ultralight type` and `Pages read` |
| `NTAG/Ultralight type` | name | See the table below |
| `Signature` | 32 bytes | READ_SIG reply. Zeros are fine for a tag you made yourself |
| `Mifare version` | 8 bytes | GET_VERSION reply: NTAG213 `…0F 03`, NTAG215 `…11 03`, NTAG216 `…13 03` |
| `Counter 0..2` / `Tearing 0..2` | uint / 1 byte | All six lines are required |
| `Pages total`, `Pages read` | uint | ≤ 510 |
| `Page 0` … `Page N-1` | 4 bytes each | **Every page must be present**, in order |
| `Failed authentication attempts` | uint | Optional |

Types and page counts (`lib/nfc/protocols/mf_ultralight/mf_ultralight.c`): `Mifare Ultralight` 16, `Mifare Ultralight 11` 20, `Mifare Ultralight 21` 41, `Mifare Ultralight C` 48, `NTAG203` 42, `NTAG213` 45, `NTAG215` 135, `NTAG216` 231, `NTAG I2C 1K` 231, `NTAG I2C 2K` 485, `NTAG I2C Plus 1K` 236, `NTAG I2C Plus 2K` 492.

Page layout for NTAG21x (NXP datasheet):

| Pages | Content |
|---|---|
| Page 0 | UID0 UID1 UID2 BCC0, where BCC0 = 0x88 ⊕ UID0 ⊕ UID1 ⊕ UID2 |
| Page 1 | UID3–UID6 |
| Page 2 | BCC1 = UID3 ⊕ UID4 ⊕ UID5 ⊕ UID6, then `48 00 00` (internal byte and lock bytes) |
| Page 3 | Capability container. Its third byte is the data size ÷ 8: NTAG213 `E1 10 12 00`, NTAG215 `E1 10 3E 00`, NTAG216 `E1 10 6D 00` |
| From page 4 | NDEF data as TLV: `03 <len> <NDEF message> FE`. The example encodes the URI record `D1 01 0C 55 04 "example.com"`, where prefix `04` = `https://` |
| Last 5 pages | Dynamic lock, CFG0, CFG1, PWD, PACK |

For CFG0 and CFG1, `04 00 00 FF` and `00 05 00 00` mean no password protection.

### 5.3 Mifare Classic layout (structure only)

```
Device type: Mifare Classic
UID: BA E2 7C 9D
ATQA: 00 04
SAK: 08
Mifare Classic type: 1K
Data format version: 2
# '??' = byte not read / key not found
Block 0: BA E2 7C 9D B9 08 04 00 62 63 64 65 66 67 68 69
Block 1: 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
Block 2: 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
Block 3: ?? ?? ?? ?? ?? ?? FF 07 80 69 ?? ?? ?? ?? ?? ??
… Block 63
```
- `Mifare Classic type`: `MINI` (20 blocks), `1K` (64 blocks), `4K` (256 blocks). **All** `Block 0..N-1` lines are required, each with 16 tokens of hex or `??`.
- Sector trailers: blocks 3, 7, 11 … (and for 4K, every 16th block from block 128 on: 143, 159 …). Each holds Key A (6 bytes), access bits (3 bytes plus 1 user byte) and Key B (6 bytes). A key byte the Flipper didn't find is written `??`. Data blocks it couldn't read are all `??`.
- Block 0 for a 4-byte UID: `UID0–3, BCC (XOR of UID0–3), SAK, ATQA (LSB first), manufacturer data`.
- Version 1 files used `Key A map` / `Key B map` bitmasks instead of `??`. They still load.
- Only dump cards you own or administer.

### 5.4 Dictionaries and resources

- `/ext/nfc/assets/mf_classic_dict_user.nfc` has no header: one 12-hex-digit key per line, and `#` comments. `mf_ultralight_c_dict_user.nfc` takes 32-digit keys.
- Files starting with `Filetype: Flipper EMV resources` / `Flipper NFC resources` are lookup tables bundled with the firmware. Leave them alone.

### 5.5 Variant notes

- Momentum and Unleashed add `Device type: EMV`. Unleashed also adds `Texkom`. These files don't load on official firmware.
- Unleashed ships extra dictionaries: `mf_plus_dict.nfc` and `mf_ultralight_aes_dict.nfc`, both with 32-digit keys.
- Momentum and Unleashed use the same Version 4 format otherwise.

---

## 6. LF RFID (`.rfid`)

Sources: `firmware: documentation/file_formats/LfRfidFileFormat.md`, `lib/lfrfid/lfrfid_dict_file.c`, `lib/lfrfid/protocols/protocol_*.c` (`.name`, `.data_size`).

```
Filetype: Flipper RFID key
Version: 1
Key type: EM4100
Data: 01 23 45 67 89
```
`Version` must be 1. `Key type` is case-sensitive (`strcmp`). `Data` must contain at least the bytes listed below; extra bytes are ignored, so give exactly that many.

| Key type | Data bytes | Key type | Data bytes | Key type | Data bytes |
|---|---|---|---|---|---|
| `EM4100` | 5 | `AWID` | 9 | `PAC/Stanley` | 4 |
| `EM4100/32` | 5 | `FDX-A` | 5 | `Keri` | 4 |
| `EM4100/16` | 5 | `FDX-B` | 11 | `Gallagher` | 8 |
| `Electra` | 8 | `HIDProx` | 6 | `Nexwatch` | 8 |
| `H10301` | 3 | `HIDExt` | 12 | `Radio Key` | 6 |
| `Idteck` | 8 | `Pyramid` | 4 | `GProxII` | 12 |
| `Indala26` | 4 | `Viking` | 4 | `Noralsy` | 12 |
| `Indala224` | 28 | `Jablotron` | 5 | | |
| `IoProxXSF` | 4 | `Paradox` | 6 | | |

- **`IoProxXSF`**: the official doc writes `IOProxXSF`, but the code name is `IoProxXSF`, and only that spelling loads.
- The doc table also omits `EM4100/32`, `EM4100/16` (same ID at RF/32 and RF/16 bit rates), `Electra`, `Indala224`, `Nexwatch`, `Radio Key` and `Noralsy`.
- `EM4100` data is 5 bytes. The UI shows FC = byte 2 and Card = bytes 3–4. `H10301` data is FC (1 byte) followed by Card (2 bytes, big-endian), so FC 28, card 1337 is `Data: 1C 05 39`.
- Legacy `Key type: I40134` with 3 bytes still loads and is converted to `Indala26`.
- Variant notes: Momentum adds `InstaFob` (8 bytes). Unleashed is the same as official for `.rfid`, and additionally writes `.t5577` chip dumps (`Filetype: Flipper T5577 dump`, `unleashed: documentation/file_formats/T5577FileFormat.md`). A `.t5577` dump is not interchangeable with a `.rfid` key.

---

## 7. iButton (`.ibtn`)

Sources: `firmware: documentation/file_formats/iButtonFileFormat.md`, `lib/ibutton/ibutton_protocols.c`, `lib/ibutton/protocols/{dallas,misc}/`.

```
Filetype: Flipper iButton key
Version: 2
Protocol: DS1990
Rom Data: 01 12 34 56 78 9A 00 AC
```

| `Protocol` | Required fields (Version 2) | Notes |
|---|---|---|
| `DS1990` | `Rom Data` 8 bytes | Family code `01`. The common door key |
| `DS1992` | `Rom Data` 8, `Sram Data` 128 | Family code `08` |
| `DS1996` | `Rom Data` 8, `Sram Data` 8192 | Family code `0C` |
| `DS1971` | `Rom Data` 8, `Eeprom Data` 32 | Family code `14` |
| `DSGeneric` | `Rom Data` 8 | Any 1-Wire ROM, no checks. Files saved by the Flipper show `Protocol: (non-specific)`; both spellings load |
| `Cyfral` | `Data` 2 bytes | |
| `Metakom` | `Data` 4 bytes | |

- Dallas ROM layout: `family code, 6 serial bytes, CRC`. The CRC is Maxim/Dallas CRC-8 (polynomial 0x8C reflected, initial value 0) over the first 7 bytes, and the Flipper flags a mismatch on the info screen. The validator computes it; the doc example `08 DE AD BE EF FA CE 4E` is correct. Use `DSGeneric` when you deliberately need a ROM with an odd family code or CRC.
- Version 1 (deprecated) used `Key type: Cyfral|Dallas|Metakom` with `Data`. It still loads, and `Dallas` maps to DS1990.
- Variant notes: Momentum and Unleashed add `DS1420` (ROM only, family code `81`, otherwise like DS1990).

---

## 8. "Cannot parse file": symptom → cause

| Symptom | Likely cause |
|---|---|
| File not listed in the app | Wrong extension or wrong folder |
| Sub-GHz "Cannot parse file" | Preset short name (`AM650`), frequency in MHz or outside the bands, protocol name typo or wrong case, Version ≠ 1, BOM |
| Sub-GHz "Error in protocol parameters description" | Wrong `Bit` for the protocol, `Key` not 8 bytes, missing `TE` (Princeton …) |
| RAW plays only partly | Blank line, comment or other key between `RAW_Data` lines, or a `0` value |
| IR remote opens but a button fails | Address or command exceeds the protocol width, or it was written big-endian (`00 00 00 07`) |
| Universal remote crashes | Unknown button name in an `assets/*.ir` library (official/Momentum) |
| IR file refused in Infrared → Saved Remotes | It has `Filetype: IR library file`; saved remotes need `IR signals file` |
| NFC file fails to load | `UID` before `Device type`, a missing `Page n`/`Block n`, missing Counter/Tearing lines, type name typo (`NTAG 215`) |
| RFID/iButton not loaded | Key type case (`IoProxXSF`), too few Data bytes, `Rom Data` key missing (v2), Version mismatch |
| Value off by one character | No space after `:` |

Run `python3 scripts/validate_flipper_file.py FILE...` to catch all of the above before copying files. It prints `file:line: error|warning: message` and exits 1 on errors. Names that exist only on Momentum or Unleashed are reported as warnings.
