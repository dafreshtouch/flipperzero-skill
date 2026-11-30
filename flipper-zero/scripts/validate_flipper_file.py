#!/usr/bin/env python3
"""Validate Flipper Zero data files before copying them to the SD card.

Usage: validate_flipper_file.py [--quiet] FILE...

Types are detected from the `Filetype:` header and the extension:
  .ir (Infrared)  .sub (Sub-GHz key/RAW, setting_user)  .nfc (NFC device or key dictionary)
  .rfid (LF RFID)  .ibtn (iButton)  .txt (BadUSB DuckyScript, unless it has a Filetype header)

The rules mirror the official firmware parsers (lib/flipper_format, lib/infrared, lib/subghz,
lib/nfc, lib/lfrfid, lib/ibutton, applications/main/bad_usb). Values that only Momentum or
Unleashed accept are reported as warnings, not errors.
Output: `file:line: error|warning: message`, then a summary. Exit code 1 if any error.
Python 3 standard library only.
"""
import argparse
import os
import re
import sys

# ---------------------------------------------------------------- tables (from firmware source)
IR_PROTOCOLS = {  # name: (address bits, command bits)   lib/infrared/encoder_decoder/*/
    "NEC": (8, 8), "NECext": (16, 16), "NEC42": (13, 8), "NEC42ext": (26, 16),
    "Samsung32": (8, 8), "RC6": (8, 8), "RC5": (5, 6), "RC5X": (5, 7), "SIRC": (5, 7),
    "SIRC15": (8, 7), "SIRC20": (13, 7), "Kaseikyo": (26, 10), "RCA": (4, 8), "Pioneer": (8, 8)}
IR_UNIVERSAL = {  # library file name -> button names the universal remote looks up
    "tv.ir": "Power Mute Vol_up Vol_dn Ch_next Ch_prev",
    "ac.ir": "Off Dh Cool_hi Cool_lo Heat_hi Heat_lo",
    "audio.ir": "Power Mute Play Pause Prev Next Vol_up Vol_dn",
    "projector.ir": "Power Mute Vol_up Vol_dn",                    # official
    "projectors.ir": "Power Mute Vol_up Vol_dn Play Pause",        # Momentum/Unleashed
    "fans.ir": "Power Mode Speed_up Speed_dn Rotate Timer",
    "leds.ir": "Power_on Power_off Brightness_up Brightness_dn Red Green Blue White",
    "bluray_dvd.ir": "Power Eject Play Pause Fast_ba Fast_fo Ok Subtitle",
    "monitor.ir": "POWER SOURCE MENU EXIT", "digital_sign.ir": "POWER SOURCE PLAY STOP"}

SUBGHZ_PRESETS = {"FuriHalSubGhzPresetOok270Async", "FuriHalSubGhzPresetOok650Async",
                  "FuriHalSubGhzPreset2FSKDev238Async", "FuriHalSubGhzPreset2FSKDev12KAsync",
                  "FuriHalSubGhzPreset2FSKDev476Async", "FuriHalSubGhzPresetCustom"}
SUBGHZ_PROTOCOLS = set(  # lib/subghz/protocols/protocol_items.c (official)
    "GateTX|KeeLoq|Star Line|Nice FLO|CAME|Faac SLH|Nice FloR-S|CAME TWEE|CAME Atomo|Nero Sketch|"
    "iDo 117/111|KIA Seed|Hormann HSM|Nero Radio|Somfy Telis|Somfy Keytis|Scher-Khan|Princeton|RAW|"
    "Linear|Security+ 2.0|Security+ 1.0|MegaCode|Holtek|Cham_Code|Power Smart|Marantec|BETT|"
    "Doitrand|Phoenix_V2|Honeywell|Magellan|Intertechno_V3|Clemsa|Ansonic|SMC5326|Holtek_HT12X|"
    "LinearDelta3|Dooya|Alutech AT-4N|KingGates Stylo4k|BinRAW|Mastercode|Legrand|Dickert_MAHS|"
    "GangQi|Marantec24|Hollarm|Hay21|Revers_RB2|Feron|Roger|Elplast".split("|"))
SUBGHZ_VARIANT_PROTOCOLS = set(  # present in Momentum and/or Unleashed only
    "Allstar Firefly|BelKorn|Beninca ARC|Ditec GOL4|Doorbell32|Faac TM|Freezer|Honeywell Sec|"
    "Hormann BiSecur|Jarolift|KeyFinder|KeyFinder2|Nord ICE|POCSAG|Prastel|Proteco|"
    "Telcoma/Cardin EDGE|Treadmill37|X10".split("|"))
SUBGHZ_EXACT_BITS = {  # static protocols whose loader rejects any other Bit value
    "GateTX": 24, "Princeton": 24, "Linear": 10, "MegaCode": 24, "Holtek": 40, "Power Smart": 64,
    "Marantec": 49, "BETT": 18, "Doitrand": 37, "Phoenix_V2": 52, "Honeywell": 48, "Magellan": 32,
    "Clemsa": 18, "Ansonic": 12, "SMC5326": 25, "Holtek_HT12X": 12, "LinearDelta3": 8, "Dooya": 40,
    "Mastercode": 36, "Legrand": 18, "GangQi": 34, "Marantec24": 24, "Hollarm": 42, "Feron": 32,
    "Roger": 28, "Elplast": 18, "Hormann HSM": 44, "CAME TWEE": 54, "Nero Sketch": 40,
    "Nero Radio": 56, "Revers_RB2": 64}
SUBGHZ_BIT_RANGES = {"CAME": (12, 42), "Nice FLO": (12, 24), "Cham_Code": (1, 10),
                     "Dickert_MAHS": (36, 64)}
SUBGHZ_TE_REQUIRED = {"Princeton", "Holtek_HT12X", "SMC5326", "Legrand", "BinRAW"}
SUBGHZ_BANDS = [(299999755, 348000335), (386999938, 464000000), (778999847, 928000000)]
SUBGHZ_EXT_BANDS = [(281000000, 361000000), (378000000, 481000000), (749000000, 962000000)]

NFC_TYPES = {"ISO14443-3A", "ISO14443-3B", "ISO14443-4A", "ISO14443-4B", "ISO15693-3", "FeliCa",
             "NTAG/Ultralight", "Mifare Classic", "Mifare Plus", "Mifare DESFire", "SLIX", "ST25TB",
             "NTAG4xx", "Type 4 Tag"}
NFC_VARIANT_TYPES = {"EMV": "Momentum/Unleashed", "Texkom": "Unleashed"}
NFC_UL_PAGES = {"Mifare Ultralight": 16, "Mifare Ultralight C": 48, "NTAG203": 42,
                "Mifare Ultralight 11": 20, "Mifare Ultralight 21": 41, "NTAG213": 45,
                "NTAG215": 135, "NTAG216": 231, "NTAG I2C 1K": 231, "NTAG I2C 2K": 485,
                "NTAG I2C Plus 1K": 236, "NTAG I2C Plus 2K": 492}
NFC_LEGACY_TYPES = {"UID", "Mifare Classic", "Mifare DESFire"} | set(NFC_UL_PAGES)
NFC_3A_TYPES = {"ISO14443-3A", "ISO14443-4A", "NTAG/Ultralight", "Mifare Classic",
                "Mifare DESFire"} | NFC_LEGACY_TYPES
NFC_MFC_BLOCKS = {"MINI": 20, "1K": 64, "4K": 256}

RFID_TYPES = {  # Key type: Data bytes   (lib/lfrfid/protocols, .name / .data_size)
    "EM4100": 5, "EM4100/32": 5, "EM4100/16": 5, "Electra": 8, "H10301": 3, "Idteck": 8,
    "Indala26": 4, "Indala224": 28, "IoProxXSF": 4, "AWID": 9, "FDX-A": 5, "FDX-B": 11,
    "HIDProx": 6, "HIDExt": 12, "Pyramid": 4, "Viking": 4, "Jablotron": 5, "Paradox": 6,
    "PAC/Stanley": 4, "Keri": 4, "Gallagher": 8, "Nexwatch": 8, "Radio Key": 6, "GProxII": 12,
    "Noralsy": 12, "I40134": 3}  # I40134 = legacy name, loaded as Indala26
RFID_VARIANT_TYPES = {"InstaFob": 8}  # Momentum

IB_DALLAS = {"DS1990": 0x01, "DS1992": 0x08, "DS1996": 0x0C, "DS1971": 0x14, "DS1420": 0x81}
IB_DALLAS_EXTRA = {"DS1992": ("Sram Data", 128), "DS1996": ("Sram Data", 8192),
                   "DS1971": ("Eeprom Data", 32)}
IB_MISC = {"Cyfral": 2, "Metakom": 4}

DUCKY_COMMANDS = set(  # applications/main/bad_usb/helpers/ducky_script_commands.c
    "REM ID BT_ID BLE_ID DELAY STRING STRINGLN DEFAULT_DELAY DEFAULTDELAY STRINGDELAY STRING_DELAY "
    "DEFAULT_STRING_DELAY DEFAULTSTRINGDELAY REPEAT SYSRQ ALTCHAR ALTSTRING ALTCODE HOLD RELEASE "
    "WAIT_FOR_BUTTON_PRESS MEDIA GLOBE MOUSEMOVE MOUSE_MOVE MOUSESCROLL MOUSE_SCROLL".split())
DUCKY_MODIFIERS = {"CTRL", "CONTROL", "SHIFT", "ALT", "GUI", "WINDOWS"}
DUCKY_KEYS = set("DOWNARROW DOWN LEFTARROW LEFT RIGHTARROW RIGHT UPARROW UP ENTER BREAK PAUSE "
                 "CAPSLOCK DELETE BACKSPACE END ESC ESCAPE HOME INSERT NUMLOCK PAGEUP PAGEDOWN "
                 "PRINTSCREEN SCROLLLOCK SPACE TAB MENU APP".split()) | {f"F{i}" for i in range(1, 25)}
DUCKY_MEDIA = set("POWER REBOOT SLEEP LOGOFF EXIT HOME BACK FORWARD REFRESH SNAPSHOT PLAY PAUSE "
                  "PLAY_PAUSE NEXT_TRACK PREV_TRACK STOP EJECT MUTE VOLUME_UP VOLUME_DOWN FN "
                  "BRIGHT_UP BRIGHT_DOWN".split())
DUCKY_MOUSE = set("LEFTCLICK LEFT_CLICK RIGHTCLICK RIGHT_CLICK MIDDLECLICK MIDDLE_CLICK "
                  "WHEELCLICK WHEEL_CLICK".split())
DUCKY_HINTS = {"COMMAND": "GUI", "CMD": "GUI", "OPTION": "ALT", "DEL": "DELETE", "RETURN": "ENTER",
               "CONTROL-": "CTRL", "WIN": "GUI", "SUPER": "GUI", "PGUP": "PAGEUP", "PGDN": "PAGEDOWN"}
LAUNCHER_RE = re.compile(r"^((GUI|WINDOWS)([ -](r|R|SPACE|x|X))?|CTRL[ -]ESC|ALT[ -]F2|"
                         r"CTRL[ -]ALT[ -](t|T)|(GUI|WINDOWS)[ -]SPACE)$")
LONG_LINE = 512

HEX2 = re.compile(r"^[0-9A-Fa-f]{2}$")
UINT = re.compile(r"^\d+$")
INT = re.compile(r"^[+-]?\d+$")


# ---------------------------------------------------------------- reporting and parsing
class Report:
    def __init__(self, path):
        self.path, self.items = path, []

    def add(self, level, line, msg):
        self.items.append((line or 0, level, msg))

    def err(self, line, msg):
        self.add("error", line, msg)

    def warn(self, line, msg):
        self.add("warning", line, msg)

    @property
    def errors(self):
        return sum(1 for i in self.items if i[1] == "error")


class Entry:
    __slots__ = ("line", "key", "value")

    def __init__(self, line, key, value):
        self.line, self.key, self.value = line, key, value


class Doc:
    """A Flipper Format file: `Key: value` lines, `#` comments at line start."""

    def __init__(self, text, rep, lenient=False):
        self.lines = text.split("\n")
        self.entries = []
        for n, raw in enumerate(self.lines, 1):
            line = raw.rstrip("\r")
            if not line.strip() or line.startswith("#"):
                continue
            if ":" not in line:
                if not lenient:
                    rep.warn(n, "not a 'Key: value' line or '#' comment; the parser skips it")
                continue
            key, rest = line.split(":", 1)
            if key != key.strip():
                rep.err(n, f"key '{key}' has surrounding whitespace; keys are matched exactly")
            if not rest.startswith(" ") and rest:
                rep.err(n, f"'{key}:' must be followed by one space; the reader skips 2 "
                           "characters after the key, so the first character of the value is lost")
                value = rest
            else:
                value = rest[1:]
            self.entries.append(Entry(n, key.strip(), value))

    def get(self, key, after=0):
        return next((e for e in self.entries if e.key == key and e.line > after), None)

    def all(self, key):
        return [e for e in self.entries if e.key == key]


def require(doc, rep, key, after=0):
    e = doc.get(key, after)
    if e is None:
        rep.err(None, f"missing required key '{key}'")
    return e


def name_ok(e, allowed, rep, what, variant=None, line_hint=""):
    """Exact-match a name (Flipper uses strcmp). Returns True if accepted."""
    v = e.value
    if v in allowed:
        return True
    if variant and v in variant:
        extra = variant[v] if isinstance(variant, dict) else "Momentum/Unleashed"
        rep.warn(e.line, f"{what} '{v}' exists only in {extra}; official firmware rejects it")
        return True
    if v.strip() in allowed:
        rep.err(e.line, f"{what} '{v}' has leading/trailing whitespace, which is part of the value")
        return False
    ci = [a for a in allowed if a.lower() == v.strip().lower()]
    hint = f" (names are case-sensitive: use '{ci[0]}')" if ci else line_hint
    rep.err(e.line, f"unknown {what} '{v}'{hint}")
    return False


def hex_bytes(e, rep, n=None, allow_unknown=False, minimum=None):
    toks = e.value.split()
    for t in toks:
        if not (HEX2.match(t) or (allow_unknown and t == "??")):
            rep.err(e.line, f"{e.key}: '{t}' is not a 2-digit hex byte; write bytes as "
                            "space-separated pairs like 'A0 1F 00'")
            return None
    if n is not None and len(toks) != n:
        rep.err(e.line, f"{e.key}: expected {n} byte(s), found {len(toks)}")
        return None
    if minimum is not None and len(toks) < minimum:
        rep.err(e.line, f"{e.key}: expected at least {minimum} byte(s), found {len(toks)}")
        return None
    return [None if t == "??" else int(t, 16) for t in toks]


def uint(e, rep, lo=None, hi=None):
    v = e.value.strip()
    if not UINT.match(v):
        rep.err(e.line, f"{e.key}: '{e.value}' is not a decimal unsigned integer")
        return None
    x = int(v)
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        rep.err(e.line, f"{e.key}: {x} out of range [{lo}, {hi}]")
        return None
    return x


def header(doc, rep, filetypes, versions):
    es = doc.entries
    ft = doc.get("Filetype")
    if ft is None:
        rep.err(1, "missing 'Filetype:' header line")
        return None, None
    if es[0] is not ft:
        rep.warn(es[0].line, "'Filetype' should be the first key; earlier keys are skipped")
    name_ok(ft, filetypes, rep, "Filetype")
    ve = doc.get("Version", ft.line)
    if ve is None:
        rep.err(ft.line, "missing 'Version:' line after Filetype")
        return ft.value, None
    ver = uint(ve, rep)
    if ver is not None and versions and ver not in versions:
        rep.err(ve.line, f"Version {ver} not supported for '{ft.value}' (expected "
                         f"{'/'.join(map(str, sorted(versions)))})")
    return ft.value, ver


# ---------------------------------------------------------------- Infrared
def check_ir(doc, rep, path):
    ft, _ = header(doc, rep, {"IR signals file", "IR library file"}, {1})
    signals, cur = [], None
    for e in doc.entries:
        if e.key in ("Filetype", "Version"):
            continue
        if e.key == "name":
            cur = [e]
            signals.append(cur)
        elif cur is None:
            rep.warn(e.line, f"'{e.key}' before the first 'name:' line is ignored")
        else:
            cur.append(e)
    if not signals:
        rep.err(None, "no signals found (each signal starts with 'name:')")
    universal = set(IR_UNIVERSAL.get(os.path.basename(path).lower(), "").split())
    seen = {}
    for sig in signals:
        ne, body = sig[0], sig[1:]
        nm = ne.value
        if not nm or any(not (32 <= ord(c) < 127) for c in nm):
            rep.err(ne.line, f"signal name '{nm}' must be non-empty printable ASCII")
        elif len(nm) > 22:
            rep.warn(ne.line, f"name '{nm}' is longer than the 22 characters the on-device "
                              "editor allows")
        if universal and nm not in universal:
            rep.err(ne.line, f"'{nm}' is not a button of the {os.path.basename(path)} universal "
                             f"remote ({', '.join(sorted(universal))}); official/Momentum crash "
                             "on unknown names in universal libraries")
        if ft == "IR signals file" and nm in seen:
            rep.warn(ne.line, f"duplicate button name '{nm}' (first at line {seen[nm]})")
        seen.setdefault(nm, ne.line)
        keys = [e.key for e in body]
        d = {e.key: e for e in body}
        typ = d.get("type")
        if typ is None:
            rep.err(ne.line, f"signal '{nm}': missing 'type:' (parsed or raw)")
            continue
        if typ.value == "parsed":
            expected = ["protocol", "address", "command"]
        elif typ.value == "raw":
            expected = ["frequency", "duty_cycle", "data"]
        else:
            rep.err(typ.line, f"signal '{nm}': type must be 'parsed' or 'raw', not '{typ.value}'")
            continue
        for k in keys:
            if keys.count(k) > 1:
                rep.err(ne.line, f"signal '{nm}': key '{k}' repeated (missing 'name:' line?)")
                break
        for k in expected:
            if k not in d:
                rep.err(ne.line, f"signal '{nm}': missing '{k}:'")
        for k in keys:
            if k not in expected and k != "type":
                rep.warn(d[k].line, f"signal '{nm}': unexpected key '{k}' for a {typ.value} signal")
        order = [k for k in keys if k in expected or k == "type"]
        if order != [k for k in ["type"] + expected if k in d]:
            rep.err(ne.line, f"signal '{nm}': keys must be in the order type, "
                             f"{', '.join(expected)} (the reader only searches forward)")
        if typ.value == "parsed" and all(k in d for k in expected):
            if not name_ok(d["protocol"], IR_PROTOCOLS, rep, "IR protocol"):
                continue
            abits, cbits = IR_PROTOCOLS[d["protocol"].value]
            for k, bits in (("address", abits), ("command", cbits)):
                b = hex_bytes(d[k], rep, 4)
                if b is not None:
                    val = int.from_bytes(bytes(b), "little")
                    if val >> bits:
                        rep.err(d[k].line, f"{k} 0x{val:X} exceeds {bits} bits for "
                                           f"{d['protocol'].value}; bytes are little-endian "
                                           "(low byte first), unused bytes must be 00")
        elif typ.value == "raw" and all(k in d for k in expected):
            uint(d["frequency"], rep, 10000, 1000000)
            try:
                dc = float(d["duty_cycle"].value)
                if not 0 < dc <= 1:
                    rep.err(d["duty_cycle"].line, f"duty_cycle {dc} must be in (0, 1], e.g. 0.33")
            except ValueError:
                rep.err(d["duty_cycle"].line, "duty_cycle must be a decimal number like 0.330000")
            toks = d["data"].value.split()
            if not toks or len(toks) > 1024:
                rep.err(d["data"].line, f"data has {len(toks)} timings; allowed 1..1024")
            bad = [t for t in toks if not UINT.match(t)]
            if bad:
                rep.err(d["data"].line, f"data: '{bad[0]}' is not a positive integer (raw IR "
                                        "timings are unsigned microseconds, mark/space alternate)")
            elif "0" in toks:
                rep.warn(d["data"].line, "data contains a 0 µs timing")


# ---------------------------------------------------------------- Sub-GHz
def check_frequency(e, rep):
    f = uint(e, rep)
    if f is None:
        if re.match(r"^\d+\.\d+$", e.value.strip()):
            rep.err(e.line, "Frequency is in Hz as an integer, e.g. 433920000 (not 433.92)")
        return
    if any(lo <= f <= hi for lo, hi in SUBGHZ_BANDS):
        return
    if any(lo <= f <= hi for lo, hi in SUBGHZ_EXT_BANDS):
        rep.warn(e.line, f"{f} Hz is outside the CC1101 bands 300-348/387-464/779-928 MHz; only "
                         "Momentum/Unleashed with extended range enabled accept it")
    elif f < 1000000:
        rep.err(e.line, f"{f} looks like kHz/MHz; Frequency must be in Hz (e.g. 433920000)")
    else:
        rep.err(e.line, f"{f} Hz is outside every band the radio supports")


def check_custom_preset(doc, rep, after=0):
    mod = doc.get("Custom_preset_module", after)
    data = doc.get("Custom_preset_data", after)
    if mod is None or data is None:
        rep.err(None, "custom preset needs Custom_preset_module and Custom_preset_data")
        return
    if mod.value != "CC1101":
        rep.warn(mod.line, "Custom_preset_module is 'CC1101' on Flipper Zero")
    b = hex_bytes(data, rep)
    if b is None:
        return
    if not b or len(b) % 2:
        rep.err(data.line, "Custom_preset_data must have an even, non-zero number of bytes")
    elif len(b) < 10 or b[-10:-8] != [0, 0]:
        rep.warn(data.line, "expected register pairs, then '00 00', then an 8-byte PA table")


def check_sub(doc, rep, path):
    ft, _ = header(doc, rep, {"Flipper SubGhz Key File", "Flipper SubGhz RAW File"}, {1})
    if (fe := require(doc, rep, "Frequency")):
        check_frequency(fe, rep)
    pe = require(doc, rep, "Preset")
    if pe and name_ok(pe, SUBGHZ_PRESETS, rep, "Preset",
                      line_hint=" (use the full name, e.g. FuriHalSubGhzPresetOok650Async)"):
        if pe.value == "FuriHalSubGhzPresetCustom":
            check_custom_preset(doc, rep, pe.line)
    pr = require(doc, rep, "Protocol")
    if pr is None:
        return
    proto = pr.value
    if fe and pe and not (fe.line < pe.line < pr.line):
        rep.err(pr.line, "order must be Frequency, Preset (custom preset lines), Protocol")
    if proto == "RAW":
        if ft == "Flipper SubGhz Key File":
            rep.warn(pr.line, "RAW data normally uses 'Filetype: Flipper SubGhz RAW File'")
        check_raw_data(doc, rep, pr.line)
        return
    if not name_ok(pr, SUBGHZ_PROTOCOLS, rep, "Sub-GHz protocol", SUBGHZ_VARIANT_PROTOCOLS):
        return
    be = require(doc, rep, "Bit")
    bits = uint(be, rep) if be else None
    if proto == "BinRAW":
        if bits is not None and bits > 4096:
            rep.err(be.line, "BinRAW Bit must be <= 4096")
        for e in doc.all("Data_RAW"):
            hex_bytes(e, rep)
        if not doc.all("Bit_RAW") or len(doc.all("Bit_RAW")) != len(doc.all("Data_RAW")):
            rep.err(pr.line, "BinRAW needs matching Bit_RAW/Data_RAW line pairs")
    else:
        ke = require(doc, rep, "Key")
        if ke:
            hex_bytes(ke, rep, 8)
    if bits is not None and proto in SUBGHZ_EXACT_BITS and bits != SUBGHZ_EXACT_BITS[proto]:
        rep.err(be.line, f"{proto} requires Bit: {SUBGHZ_EXACT_BITS[proto]} (loader rejects {bits})")
    if bits is not None and proto in SUBGHZ_BIT_RANGES:
        lo, hi = SUBGHZ_BIT_RANGES[proto]
        if not lo <= bits <= hi:
            rep.err(be.line, f"{proto} accepts Bit {lo}..{hi}, not {bits}")
    if proto == "Intertechno_V3" and bits not in (None, 32, 36):
        rep.err(be.line, "Intertechno_V3 accepts Bit 32 or 36")
    te = doc.get("TE")
    if te:
        uint(te, rep)
    elif proto in SUBGHZ_TE_REQUIRED:
        rep.err(pr.line, f"{proto} requires a 'TE:' line (pulse width in µs)")


def check_raw_data(doc, rep, proto_line):
    lines = doc.lines[proto_line:]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        rep.err(proto_line, "Protocol: RAW needs at least one 'RAW_Data:' line")
        return
    prev_sign = None
    for i, raw in enumerate(lines, proto_line + 1):
        line = raw.strip()
        if not line.startswith("RAW_Data: "):
            rep.err(i, "every line after 'Protocol: RAW' must be 'RAW_Data: ...'; the "
                       "transmitter stops at the first other line (blank lines and comments too)")
            return
        toks = line[len("RAW_Data: "):].replace(",", " ").split()
        if len(toks) > 512:
            rep.warn(i, f"{len(toks)} values on one line; keep it <= 512")
        for t in toks:
            if not INT.match(t):
                rep.err(i, f"RAW_Data value '{t}' is not an integer; parsing of the line stops here")
                break
            v = int(t)
            if v == 0:
                rep.err(i, "RAW_Data contains 0, which ends the transmission")
                break
            if prev_sign is not None and (v > 0) == prev_sign:
                rep.warn(i, "consecutive RAW_Data values have the same sign (expected "
                            "alternating +high/-low durations)")
                prev_sign = None
                break
            prev_sign = v > 0


def check_sub_setting(doc, rep, path):
    header(doc, rep, {"Flipper SubGhz Setting File"}, {1})
    for k in ("Frequency", "Hopper_frequency", "Default_frequency"):
        for e in doc.all(k):
            check_frequency(e, rep)
    for e in doc.all("Add_standard_frequencies"):
        if e.value.lower() not in ("true", "false"):
            rep.err(e.line, "Add_standard_frequencies must be true or false")
    for e in doc.all("Custom_preset_name"):
        check_custom_preset(doc, rep, e.line)


# ---------------------------------------------------------------- NFC
def check_nfc(doc, rep, path):
    _, ver = header(doc, rep, {"Flipper NFC device"}, None)
    if ver is not None:
        if ver < 2:
            rep.err(None, "NFC file Version < 2 is not supported; current is 4")
        elif ver < 4:
            rep.warn(None, f"legacy NFC format Version {ver}; Flipper still loads it, current is 4")
    dt = require(doc, rep, "Device type")
    uid = require(doc, rep, "UID")
    if not dt:
        return
    allowed = NFC_TYPES if (ver or 4) >= 4 else NFC_LEGACY_TYPES
    if not name_ok(dt, allowed, rep, "Device type", NFC_VARIANT_TYPES):
        return
    t = dt.value
    if uid:
        if uid.line < dt.line:
            rep.err(uid.line, "'Device type' must come before 'UID'")
        b = hex_bytes(uid, rep)
        if b is not None and not 1 <= len(b) <= 10:
            rep.err(uid.line, "UID must be 1..10 bytes")
        elif b is not None and t in NFC_3A_TYPES and len(b) not in (4, 7, 10):
            rep.warn(uid.line, f"ISO14443-3A UIDs are 4, 7 or 10 bytes, found {len(b)}")
    if t in NFC_3A_TYPES:
        for k, n in (("ATQA", 2), ("SAK", 1)):
            if (e := require(doc, rep, k)):
                hex_bytes(e, rep, n)
    if t == "ISO14443-3B":
        for k, n in (("Application data", 4), ("Protocol info", 3)):
            if (e := require(doc, rep, k)):
                hex_bytes(e, rep, n)
    if t == "ISO14443-4A" and doc.get("ATS") and not doc.get("T0"):
        rep.warn(doc.get("ATS").line, "current firmware stores ATS as T0 / TA(1) / TB(1) / TC(1) "
                                      "/ T1...Tk keys; an 'ATS:' line is ignored")
    if t == "NTAG/Ultralight" or t in NFC_UL_PAGES:
        check_ultralight(doc, rep, t)
    if t == "Mifare Classic":
        check_classic(doc, rep, uid)


def check_ultralight(doc, rep, t):
    dfv_e = doc.get("Data format version")
    dfv = uint(dfv_e, rep) if dfv_e else 0
    if t == "NTAG/Ultralight":
        te = require(doc, rep, "NTAG/Ultralight type")
        if te and name_ok(te, NFC_UL_PAGES, rep, "NTAG/Ultralight type"):
            t = te.value
    for k, n in (("Signature", 32), ("Mifare version", 8)):
        if (e := require(doc, rep, k)):
            hex_bytes(e, rep, n)
    for i in range(3):
        if (e := require(doc, rep, f"Counter {i}")):
            uint(e, rep)
        if (e := require(doc, rep, f"Tearing {i}")):
            hex_bytes(e, rep, 1)
    tot_e = require(doc, rep, "Pages total")
    total = uint(tot_e, rep, 1, 510) if tot_e else None
    if dfv and dfv >= 2 and (pr := require(doc, rep, "Pages read")):
        uint(pr, rep, 0, 510)
    if total is None:
        return
    if t in NFC_UL_PAGES and total != NFC_UL_PAGES[t]:
        rep.warn(tot_e.line, f"{t} has {NFC_UL_PAGES[t]} pages, file says {total}")
    for i in range(total):
        e = doc.get(f"Page {i}")
        if e is None:
            rep.err(tot_e.line, f"missing 'Page {i}:' (pages 0..{total - 1} are all required)")
            break
        hex_bytes(e, rep, 4)


def check_classic(doc, rep, uid):
    te = require(doc, rep, "Mifare Classic type")
    if not te or not name_ok(te, NFC_MFC_BLOCKS, rep, "Mifare Classic type"):
        return
    n = NFC_MFC_BLOCKS[te.value]
    for i in range(n):
        e = doc.get(f"Block {i}")
        if e is None:
            rep.err(te.line, f"missing 'Block {i}:' ({te.value} needs blocks 0..{n - 1})")
            return
        b = hex_bytes(e, rep, 16, allow_unknown=True)
        if i == 0 and b and uid and len(uid.value.split()) == 4:
            if [x for x in b[:4]] != [int(x, 16) for x in uid.value.split()]:
                rep.warn(e.line, "Block 0 does not start with the 4-byte UID")


def check_nfc_dict(doc, rep, path):
    want = 32 if "ultralight_c" in os.path.basename(path).lower() else 12
    for n, raw in enumerate(doc.lines, 1):
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if not re.match(r"^[0-9A-Fa-f]+$", s):
            rep.err(n, f"dictionary line '{s[:40]}' is not a hex key")
        elif len(s) != want:
            rep.warn(n, f"key has {len(s)} hex digits, expected {want}")


# ---------------------------------------------------------------- LF RFID / iButton
def check_rfid(doc, rep, path):
    header(doc, rep, {"Flipper RFID key"}, {1})
    kt = require(doc, rep, "Key type")
    data = require(doc, rep, "Data")
    if kt and name_ok(kt, RFID_TYPES, rep, "Key type", RFID_VARIANT_TYPES) and data:
        hex_bytes(data, rep, {**RFID_TYPES, **RFID_VARIANT_TYPES}[kt.value])


def maxim_crc8(data):
    crc = 0
    for byte in data:
        for _ in range(8):
            mix = (crc ^ byte) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
            byte >>= 1
    return crc


def check_ibutton(doc, rep, path):
    _, ver = header(doc, rep, {"Flipper iButton key"}, {1, 2})
    if ver == 1:
        kt = require(doc, rep, "Key type")
        de = require(doc, rep, "Data")
        if kt and name_ok(kt, {"Cyfral": 0, "Dallas": 0, "Metakom": 0}, rep, "Key type") and de:
            hex_bytes(de, rep, {"Cyfral": 2, "Dallas": 8, "Metakom": 4}[kt.value])
        return
    pe = require(doc, rep, "Protocol")
    allowed = {k for k in IB_DALLAS if k != "DS1420"} | set(IB_MISC) | {"DSGeneric",
                                                                        "(non-specific)", "Dallas"}
    if not pe or not name_ok(pe, allowed, rep, "iButton protocol", {"DS1420": "Momentum/Unleashed"}):
        return
    p = pe.value
    if p in IB_MISC:
        if (de := require(doc, rep, "Data")):
            hex_bytes(de, rep, IB_MISC[p])
        return
    re_ = require(doc, rep, "Rom Data")
    rom = hex_bytes(re_, rep, 8) if re_ else None
    if rom and p in IB_DALLAS:
        if rom[0] != IB_DALLAS[p]:
            rep.warn(re_.line, f"family code {rom[0]:02X} != {IB_DALLAS[p]:02X} for {p} (use "
                               "DSGeneric for arbitrary ROMs)")
        if maxim_crc8(rom[:7]) != rom[7]:
            rep.warn(re_.line, f"ROM CRC byte is {rom[7]:02X}, expected {maxim_crc8(rom[:7]):02X}"
                               " (Maxim CRC-8 of the first 7 bytes)")
    if p in IB_DALLAS_EXTRA:
        k, n = IB_DALLAS_EXTRA[p]
        if (e := require(doc, rep, k)):
            hex_bytes(e, rep, n)


# ---------------------------------------------------------------- BadUSB
def ducky_key_ok(arg):
    return arg in DUCKY_KEYS or arg in DUCKY_MODIFIERS or arg in DUCKY_MOUSE or len(arg) == 1


def check_badusb(text, rep, path):
    held, prev_cmd, launcher, default_delay = 0, None, None, 0
    warned_start, started = False, False
    setup = {"REM", "ID", "BT_ID", "BLE_ID", "DEFAULT_DELAY", "DEFAULTDELAY", "STRING_DELAY",
             "STRINGDELAY", "DEFAULT_STRING_DELAY", "DEFAULTSTRINGDELAY"}
    for n, raw in enumerate(text.split("\n"), 1):
        if len(raw) > LONG_LINE:
            rep.warn(n, f"line is {len(raw)} characters; split long STRINGs (hosts drop keys)")
        line = raw.strip(" \t\r")
        if not line:
            continue
        cmd, _, arg = line.partition(" ")
        arg = arg.strip()
        if cmd in ("STRING", "STRINGLN") and raw.rstrip("\r").endswith((" ", "\t")):
            rep.warn(n, "trailing whitespace is trimmed before STRING runs; it won't be typed")
        if launcher and cmd not in ("DELAY", "REM"):
            if default_delay < 200:
                rep.warn(n, f"no DELAY after launcher '{launcher}'; the window that opens may "
                            "swallow these keystrokes (add e.g. DELAY 500)")
            launcher = None
        if cmd in ("DELAY", "WAIT_FOR_BUTTON_PRESS"):
            launcher, started = None, True
        elif cmd not in setup and not started:
            started = True
            if not warned_start:
                warned_start = True
                rep.warn(n, "first keystroke has no DELAY before it; give the host ~500-1000 ms "
                            "to finish setting up the keyboard")
        if cmd in DUCKY_COMMANDS:
            check_ducky_command(n, cmd, arg, prev_cmd, rep)
            if cmd in ("DEFAULT_DELAY", "DEFAULTDELAY") and UINT.match(arg):
                default_delay = int(arg)
            if cmd == "HOLD":
                held += 1
                if held > 5:
                    rep.err(n, "more than 5 keys held at once")
            elif cmd == "RELEASE":
                if held == 0:
                    rep.err(n, "RELEASE without a matching HOLD stops the script with an error")
                held = max(0, held - 1)
        elif cmd == "DUCKY_LANG":
            rep.warn(n, "DUCKY_LANG exists only in Unleashed; other firmware presses 'd' instead")
        elif line not in DUCKY_MOUSE:
            rest = line
            while (m := re.match(r"^(CTRL|CONTROL|SHIFT|ALT|GUI|WINDOWS)(?=$|[ -])[ -]?", rest)):
                rest = rest[m.end():]
            key = rest.split(" ")[0] if rest else ""
            if rest and not (key in DUCKY_KEYS or len(key) == 1):
                hint = next((f" (use {v})" for k, v in DUCKY_HINTS.items() if key == k), "")
                if key.upper() in DUCKY_COMMANDS | DUCKY_KEYS | DUCKY_MODIFIERS and key != key.upper():
                    hint = f" (commands and key names are upper case: {key.upper()})"
                rep.err(n, f"unknown command or key '{key}'{hint}; the firmware would just press "
                           f"'{key[0].lower()}' and carry on")
                continue
            if LAUNCHER_RE.match(line):
                launcher = line
        if cmd != "REM":
            prev_cmd = cmd
    if held:
        rep.warn(None, f"{held} key(s) still held at end of script (missing RELEASE)")
    if launcher:
        rep.warn(None, f"script ends right after launcher '{launcher}'")


def check_ducky_command(n, cmd, arg, prev_cmd, rep):
    if cmd in ("ID", "BT_ID", "BLE_ID") and n != 1:
        rep.warn(n, f"{cmd} is only applied when it is the very first line of the file")
    if cmd == "ID" and not re.match(r"^[0-9A-Fa-f]{1,4}:[0-9A-Fa-f]{1,4}( [^:]+(:.+)?)?$", arg):
        rep.err(n, "ID syntax: ID VID:PID [Manufacturer:Product], VID/PID in hex")
    if cmd in ("BT_ID", "BLE_ID") and not re.match(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2} .+$", arg):
        rep.err(n, f"{cmd} syntax: {cmd} AA:BB:CC:DD:EE:FF Device Name")
    if cmd in ("DELAY", "REPEAT") and not (UINT.match(arg) and int(arg) > 0):
        rep.err(n, f"{cmd} needs a positive integer, got '{arg}'")
    elif "DELAY" in cmd and cmd != "DELAY" and not UINT.match(arg):
        rep.err(n, f"{cmd} needs an integer number of ms, got '{arg}'")
    if cmd == "REPEAT" and prev_cmd is None:
        rep.warn(n, "REPEAT has no previous command to repeat")
    if cmd in ("STRING", "STRINGLN", "ALTSTRING", "ALTCODE") and not arg:
        rep.err(n, f"{cmd} needs text after a space")
    if cmd in ("STRING", "STRINGLN") and any(ord(c) > 127 for c in arg):
        rep.warn(n, "non-ASCII characters are skipped (official) or rejected (Unleashed); "
                    "use ALTSTRING or a matching keyboard layout")
    if cmd == "ALTCHAR" and not arg.isdigit():
        rep.err(n, "ALTCHAR needs a decimal character code, e.g. ALTCHAR 169")
    if cmd == "SYSRQ" and len(arg) != 1:
        rep.err(n, "SYSRQ needs a single character")
    if cmd in ("HOLD", "RELEASE", "GLOBE") and not ducky_key_ok(arg):
        rep.err(n, f"{cmd}: '{arg}' is not a key name, modifier, mouse button or single character")
    if cmd == "MEDIA" and arg not in DUCKY_MEDIA:
        rep.err(n, f"unknown MEDIA key '{arg}'")
    if cmd in ("MOUSEMOVE", "MOUSE_MOVE") and not re.match(r"^-?\d+ -?\d+$", arg):
        rep.err(n, f"{cmd} needs two integers: x y")
    if cmd in ("MOUSESCROLL", "MOUSE_SCROLL") and not re.match(r"^-?\d+$", arg):
        rep.err(n, f"{cmd} needs one integer")
    if cmd == "WAIT_FOR_BUTTON_PRESS" and arg:
        rep.warn(n, "WAIT_FOR_BUTTON_PRESS takes no argument")


# ---------------------------------------------------------------- dispatch
CHECKERS = {
    "IR signals file": check_ir, "IR library file": check_ir,
    "Flipper SubGhz Key File": check_sub, "Flipper SubGhz RAW File": check_sub,
    "Flipper SubGhz Setting File": check_sub_setting,
    "Flipper NFC device": check_nfc, "Flipper RFID key": check_rfid,
    "Flipper iButton key": check_ibutton}
EXT_CHECKERS = {".ir": check_ir, ".sub": check_sub, ".nfc": check_nfc, ".rfid": check_rfid,
                ".ibtn": check_ibutton}


def validate(path):
    rep = Report(path)
    try:
        data = open(path, "rb").read()
    except OSError as exc:
        rep.err(None, f"cannot read file: {exc}")
        return rep, "?"
    if data.startswith(b"\xef\xbb\xbf"):
        rep.err(1, "file starts with a UTF-8 BOM; Flipper reads it as part of the first "
                   "key/command. Save as UTF-8 without BOM")
        data = data[3:]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        rep.warn(None, "file is not valid UTF-8")
        text = data.decode("latin-1")
    ext = os.path.splitext(path)[1].lower()
    m = re.search(r"^Filetype: ?(.*?)\r?$", text, re.M)
    filetype = m.group(1) if m else None
    if filetype is None and ext == ".txt":
        check_badusb(text, rep, path)
        return rep, "BadUSB script"
    if filetype is None and ext == ".nfc":
        check_nfc_dict(Doc(text, rep, lenient=True), rep, path)
        return rep, "NFC key dictionary"
    doc = Doc(text, rep)
    checker = CHECKERS.get(filetype) or (EXT_CHECKERS.get(ext) if filetype is None else None)
    if checker is None:
        if filetype is None:
            rep.err(None, "no 'Filetype:' header and unknown extension")
        else:
            header(doc, rep, {filetype}, None)
            rep.warn(None, f"Filetype '{filetype}' has no specific checks; only syntax checked")
        return rep, filetype or "unknown"
    expected_ext = {check_ir: ".ir", check_sub: ".sub", check_nfc: ".nfc", check_rfid: ".rfid",
                    check_ibutton: ".ibtn"}.get(checker)
    if expected_ext and ext != expected_ext and filetype:
        rep.warn(None, f"'{filetype}' files use the {expected_ext} extension; the app's file "
                       "browser won't list this file")
    checker(doc, rep, path)
    return rep, filetype or ext


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Validate Flipper Zero .ir/.sub/.nfc/.rfid/.ibtn files and BadUSB .txt "
                    "scripts against the official firmware's parser rules.")
    ap.add_argument("files", nargs="+", metavar="FILE")
    ap.add_argument("-q", "--quiet", action="store_true",
                    help="print errors only (no warnings, no OK lines, no summary)")
    args = ap.parse_args(argv)
    total_e = total_w = 0
    for path in args.files:
        rep, kind = validate(path)
        e = rep.errors
        w = len(rep.items) - e
        total_e += e
        total_w += w
        for line, level, msg in sorted(rep.items, key=lambda i: i[0]):
            if args.quiet and level != "error":
                continue
            loc = f"{path}:{line}" if line else path
            print(f"{loc}: {level}: {msg}")
        if not args.quiet and not rep.items:
            print(f"{path}: OK ({kind})")
    if not args.quiet:
        print(f"\n{len(args.files)} file(s) checked: {total_e} error(s), {total_w} warning(s)")
    return 1 if total_e else 0


if __name__ == "__main__":
    sys.exit(main())
