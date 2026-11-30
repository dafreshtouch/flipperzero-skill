#!/usr/bin/env python3
"""Validate Flipper Zero data files before copying them to the SD card.

Usage: validate_flipper_file.py [--quiet] FILE...

Type is detected from the `Filetype:` header and the extension:
  .ir Infrared | .sub Sub-GHz key/RAW (+ setting_user) | .nfc NFC device or key dictionary
  .rfid LF RFID | .ibtn iButton | .txt BadUSB DuckyScript (unless it has a Filetype header)

Rules mirror the official firmware parsers (lib/flipper_format, lib/infrared, lib/subghz,
lib/nfc, lib/lfrfid, lib/ibutton, applications/main/bad_usb). Names that only Momentum or
Unleashed accept are warnings, not errors. Output: `file:line: error|warning: message`,
then a summary; exit code 1 if any error. Standard library only.
"""
import argparse
import os
import re
import sys
from collections import namedtuple

# ------------------------------------------------------------------ tables (from firmware source)
IR_PROTOCOLS = {  # name: (address bits, command bits) - lib/infrared/encoder_decoder/*/
    "NEC": (8, 8), "NECext": (16, 16), "NEC42": (13, 8), "NEC42ext": (26, 16),
    "Samsung32": (8, 8), "RC6": (8, 8), "RC5": (5, 6), "RC5X": (5, 7), "SIRC": (5, 7),
    "SIRC15": (8, 7), "SIRC20": (13, 7), "Kaseikyo": (26, 10), "RCA": (4, 8), "Pioneer": (8, 8)}
IR_UNIVERSAL = {  # universal library file -> button names the app looks up
    "tv.ir": "Power Mute Vol_up Vol_dn Ch_next Ch_prev",
    "ac.ir": "Off Dh Cool_hi Cool_lo Heat_hi Heat_lo",
    "audio.ir": "Power Mute Play Pause Prev Next Vol_up Vol_dn",
    "projector.ir": "Power Mute Vol_up Vol_dn",                          # official
    "projectors.ir": "Power Mute Vol_up Vol_dn Play Pause",              # Momentum/Unleashed
    "fans.ir": "Power Mode Speed_up Speed_dn Rotate Timer",              # Momentum/Unleashed
    "leds.ir": "Power_on Power_off Brightness_up Brightness_dn Red Green Blue White",
    "bluray_dvd.ir": "Power Eject Play Pause Fast_ba Fast_fo Ok Subtitle",  # Momentum
    "monitor.ir": "POWER SOURCE MENU EXIT", "digital_sign.ir": "POWER SOURCE PLAY STOP"}

SUBGHZ_PRESETS = {"FuriHalSubGhzPresetOok270Async", "FuriHalSubGhzPresetOok650Async",
                  "FuriHalSubGhzPreset2FSKDev238Async", "FuriHalSubGhzPreset2FSKDev12KAsync",
                  "FuriHalSubGhzPreset2FSKDev476Async", "FuriHalSubGhzPresetCustom"}
SUBGHZ_PROTOCOLS = set(  # lib/subghz/protocols/protocol_items.c
    "GateTX|KeeLoq|Star Line|Nice FLO|CAME|Faac SLH|Nice FloR-S|CAME TWEE|CAME Atomo|Nero Sketch|"
    "iDo 117/111|KIA Seed|Hormann HSM|Nero Radio|Somfy Telis|Somfy Keytis|Scher-Khan|Princeton|RAW|"
    "Linear|Security+ 2.0|Security+ 1.0|MegaCode|Holtek|Cham_Code|Power Smart|Marantec|BETT|"
    "Doitrand|Phoenix_V2|Honeywell|Magellan|Intertechno_V3|Clemsa|Ansonic|SMC5326|Holtek_HT12X|"
    "LinearDelta3|Dooya|Alutech AT-4N|KingGates Stylo4k|BinRAW|Mastercode|Legrand|Dickert_MAHS|"
    "GangQi|Marantec24|Hollarm|Hay21|Revers_RB2|Feron|Roger|Elplast".split("|"))
SUBGHZ_VARIANT_PROTOCOLS = set(  # Momentum and/or Unleashed only
    "Allstar Firefly|BelKorn|Beninca ARC|Ditec GOL4|Doorbell32|Faac TM|Freezer|Honeywell Sec|"
    "Hormann BiSecur|Jarolift|KeyFinder|KeyFinder2|Nord ICE|POCSAG|Prastel|Proteco|"
    "Telcoma/Cardin EDGE|Treadmill37|X10".split("|"))
SUBGHZ_BITS = {  # static protocols: exact Bit value, or (min, max), as the loader enforces it
    "GateTX": 24, "Princeton": 24, "Linear": 10, "MegaCode": 24, "Holtek": 40, "Power Smart": 64,
    "Marantec": 49, "BETT": 18, "Doitrand": 37, "Phoenix_V2": 52, "Honeywell": 48, "Magellan": 32,
    "Clemsa": 18, "Ansonic": 12, "SMC5326": 25, "Holtek_HT12X": 12, "LinearDelta3": 8, "Dooya": 40,
    "Mastercode": 36, "Legrand": 18, "GangQi": 34, "Marantec24": 24, "Hollarm": 42, "Feron": 32,
    "Roger": 28, "Elplast": 18, "Hormann HSM": 44, "CAME TWEE": 54, "Nero Sketch": 40,
    "Nero Radio": 56, "Revers_RB2": 64, "CAME": (12, 42), "Nice FLO": (12, 24),
    "Cham_Code": (1, 10), "Dickert_MAHS": (36, 64), "Intertechno_V3": (32, 36)}
SUBGHZ_TE_REQUIRED = {"Princeton", "Holtek_HT12X", "SMC5326", "Legrand", "BinRAW"}
BANDS = [(299999755, 348000335), (386999938, 464000000), (778999847, 928000000)]
EXT_BANDS = [(281000000, 361000000), (378000000, 481000000), (749000000, 962000000)]

NFC_TYPES = {"ISO14443-3A", "ISO14443-3B", "ISO14443-4A", "ISO14443-4B", "ISO15693-3", "FeliCa",
             "NTAG/Ultralight", "Mifare Classic", "Mifare Plus", "Mifare DESFire", "SLIX", "ST25TB",
             "NTAG4xx", "Type 4 Tag"}  # lib/nfc/protocols/*  *_PROTOCOL_NAME
NFC_VARIANT_TYPES = {"EMV": "Momentum/Unleashed", "Texkom": "Unleashed"}
NFC_UL_PAGES = {"Mifare Ultralight": 16, "Mifare Ultralight C": 48, "NTAG203": 42,
                "Mifare Ultralight 11": 20, "Mifare Ultralight 21": 41, "NTAG213": 45,
                "NTAG215": 135, "NTAG216": 231, "NTAG I2C 1K": 231, "NTAG I2C 2K": 485,
                "NTAG I2C Plus 1K": 236, "NTAG I2C Plus 2K": 492}
NFC_LEGACY_TYPES = {"UID", "Mifare Classic", "Mifare DESFire"} | set(NFC_UL_PAGES)  # Version 2-3
NFC_3A_TYPES = {"ISO14443-3A", "ISO14443-4A", "NTAG/Ultralight", "Mifare Classic",
                "Mifare DESFire"} | NFC_LEGACY_TYPES
NFC_MFC_BLOCKS = {"MINI": 20, "1K": 64, "4K": 256}

RFID_TYPES = {  # Key type -> Data bytes (lib/lfrfid/protocols: .name / .data_size)
    "EM4100": 5, "EM4100/32": 5, "EM4100/16": 5, "Electra": 8, "H10301": 3, "Idteck": 8,
    "Indala26": 4, "Indala224": 28, "IoProxXSF": 4, "AWID": 9, "FDX-A": 5, "FDX-B": 11,
    "HIDProx": 6, "HIDExt": 12, "Pyramid": 4, "Viking": 4, "Jablotron": 5, "Paradox": 6,
    "PAC/Stanley": 4, "Keri": 4, "Gallagher": 8, "Nexwatch": 8, "Radio Key": 6, "GProxII": 12,
    "Noralsy": 12, "I40134": 3}  # I40134: legacy name, loaded as Indala26
RFID_VARIANT_TYPES = {"InstaFob": "Momentum"}
RFID_VARIANT_BYTES = {"InstaFob": 8}

IB_FAMILY = {"DS1990": 0x01, "DS1992": 0x08, "DS1996": 0x0C, "DS1971": 0x14, "DS1420": 0x81}
IB_EXTRA = {"DS1992": ("Sram Data", 128), "DS1996": ("Sram Data", 8192),
            "DS1971": ("Eeprom Data", 32)}
IB_MISC = {"Cyfral": 2, "Metakom": 4}
IB_NAMES = {"DS1990", "DS1992", "DS1996", "DS1971", "DSGeneric", "(non-specific)", "Dallas",
            "Cyfral", "Metakom"}

DUCKY_COMMANDS = set(  # applications/main/bad_usb/helpers/ducky_script_commands.c
    "REM ID BT_ID BLE_ID DELAY STRING STRINGLN DEFAULT_DELAY DEFAULTDELAY STRINGDELAY STRING_DELAY "
    "DEFAULT_STRING_DELAY DEFAULTSTRINGDELAY REPEAT SYSRQ ALTCHAR ALTSTRING ALTCODE HOLD RELEASE "
    "WAIT_FOR_BUTTON_PRESS MEDIA GLOBE MOUSEMOVE MOUSE_MOVE MOUSESCROLL MOUSE_SCROLL".split())
DUCKY_SETUP = {"REM", "ID", "BT_ID", "BLE_ID", "DEFAULT_DELAY", "DEFAULTDELAY", "STRING_DELAY",
               "STRINGDELAY", "DEFAULT_STRING_DELAY", "DEFAULTSTRINGDELAY"}
DUCKY_MODIFIERS = {"CTRL", "CONTROL", "SHIFT", "ALT", "GUI", "WINDOWS"}
DUCKY_KEYS = {f"F{i}" for i in range(1, 25)} | set(
    "DOWNARROW DOWN LEFTARROW LEFT RIGHTARROW RIGHT UPARROW UP ENTER BREAK PAUSE CAPSLOCK DELETE "
    "BACKSPACE END ESC ESCAPE HOME INSERT NUMLOCK PAGEUP PAGEDOWN PRINTSCREEN SCROLLLOCK SPACE TAB "
    "MENU APP".split())
DUCKY_MEDIA = set("POWER REBOOT SLEEP LOGOFF EXIT HOME BACK FORWARD REFRESH SNAPSHOT PLAY PAUSE "
                  "PLAY_PAUSE NEXT_TRACK PREV_TRACK STOP EJECT MUTE VOLUME_UP VOLUME_DOWN FN "
                  "BRIGHT_UP BRIGHT_DOWN".split())
DUCKY_MOUSE = set("LEFTCLICK LEFT_CLICK RIGHTCLICK RIGHT_CLICK MIDDLECLICK MIDDLE_CLICK "
                  "WHEELCLICK WHEEL_CLICK".split())
DUCKY_HINTS = {"COMMAND": "GUI", "CMD": "GUI", "OPTION": "ALT", "DEL": "DELETE", "RETURN": "ENTER",
               "WIN": "GUI", "SUPER": "GUI", "PGUP": "PAGEUP", "PGDN": "PAGEDOWN"}
LAUNCHER = re.compile(  # key combos that open a run box / launcher / terminal
    r"^((GUI|WINDOWS)([ -](r|R|SPACE))?|CTRL[ -]ESC|ALT[ -]F2|CTRL[ -]ALT[ -][tT])$")
LONG_LINE = 512
HEX2, UINT, INT = re.compile(r"^[0-9A-Fa-f]{2}$"), re.compile(r"^\d+$"), re.compile(r"^[+-]?\d+$")


# ------------------------------------------------------------------ reporting / Flipper Format
class Report(list):
    """Collects (line, level, message); line 0 = whole file."""

    def err(self, line, msg):
        self.append((line or 0, "error", msg))

    def warn(self, line, msg):
        self.append((line or 0, "warning", msg))


Entry = namedtuple("Entry", "line key value")


class Doc:
    """Flipper Format: `Key: value` lines; `#` starts a comment only at column 0."""

    def __init__(self, text, rep, lenient=False):
        self.lines, self.entries = text.split("\n"), []
        for n, line in enumerate(self.lines, 1):
            line = line.rstrip("\r")
            if not line.strip() or line.startswith("#"):
                continue
            if ":" not in line:
                if not lenient:
                    rep.warn(n, "neither 'Key: value' nor a '#' comment; the parser skips it")
                continue
            key, rest = line.split(":", 1)
            if key != key.strip():
                rep.err(n, f"key '{key}' has leading/trailing whitespace; keys match exactly")
            if rest and not rest.startswith(" "):
                rep.err(n, f"'{key}:' needs one space after the colon; the reader skips 2 "
                           "characters, so the first character of the value would be lost")
            self.entries.append(Entry(n, key.strip(), rest[1:] if rest.startswith(" ") else rest))

    def get(self, key, after=0):
        return next((e for e in self.entries if e.key == key and e.line > after), None)

    def all(self, key):
        return [e for e in self.entries if e.key == key]


def name_ok(e, allowed, rep, what, variant=None):
    """Names are compared with strcmp: exact, case-sensitive, whitespace included."""
    v = e.value
    if v in allowed:
        return True
    if variant and v in variant:
        rep.warn(e.line, f"{what} '{v}' exists only in {variant[v]}; official firmware rejects it")
        return True
    ci = [a for a in allowed if a.lower() == v.strip().lower()]
    hint = (" (remove the surrounding whitespace)" if v.strip() in allowed else
            f" (case-sensitive: use '{ci[0]}')" if ci else "")
    rep.err(e.line, f"unknown {what} '{v}'{hint}")
    return False


def hex_bytes(e, rep, n=None, unknown_ok=False):
    toks = e.value.split()
    bad = [t for t in toks if not (HEX2.match(t) or (unknown_ok and t == "??"))]
    if bad:
        rep.err(e.line, f"{e.key}: '{bad[0]}' is not a hex byte; write space-separated pairs "
                        "like 'A0 1F 00'")
    elif n is not None and len(toks) != n:
        rep.err(e.line, f"{e.key}: expected {n} byte(s), found {len(toks)}")
    else:
        return [None if t == "??" else int(t, 16) for t in toks]
    return None


def uint(e, rep, lo=None, hi=None):
    v = e.value.strip()
    if not UINT.match(v):
        rep.err(e.line, f"{e.key}: '{e.value}' is not a decimal unsigned integer")
    elif (lo is not None and int(v) < lo) or (hi is not None and int(v) > hi):
        rep.err(e.line, f"{e.key}: {v} is outside [{lo}, {hi}]")
    else:
        return int(v)
    return None


def need(doc, rep, key, nbytes=None, kind="hex", after=0):
    """Required key; validates hex byte count or unsigned int. Returns (entry, parsed)."""
    e = doc.get(key, after)
    if e is None:
        rep.err(0, f"missing required key '{key}'")
        return None, None
    return e, (hex_bytes(e, rep, nbytes) if kind == "hex" else uint(e, rep) if kind == "uint"
               else e.value)


def header(doc, rep, filetypes, versions):
    ft = doc.get("Filetype")
    if ft is None:
        rep.err(1, "missing 'Filetype:' header")
        return None, None
    if doc.entries[0] is not ft:
        rep.warn(doc.entries[0].line, "'Filetype' must be the first key; keys before it are lost")
    name_ok(ft, filetypes, rep, "Filetype")
    ve = doc.get("Version", ft.line)
    ver = uint(ve, rep) if ve else rep.err(ft.line, "missing 'Version:' after 'Filetype:'")
    if ver is not None and versions and ver not in versions:
        rep.err(ve.line, f"Version {ver} not supported for '{ft.value}' (expected "
                         f"{'/'.join(map(str, sorted(versions)))})")
    return ft.value, ver


# ------------------------------------------------------------------ Infrared (.ir)
def check_ir(doc, rep, path):
    ft, _ = header(doc, rep, {"IR signals file", "IR library file"}, {1})
    signals = []
    for e in doc.entries:
        if e.key == "name":
            signals.append([e])
        elif e.key not in ("Filetype", "Version"):
            if signals:
                signals[-1].append(e)
            else:
                rep.warn(e.line, f"'{e.key}' before the first 'name:' line is ignored")
    if not signals:
        rep.err(0, "no signals found (each signal starts with 'name:')")
    library = set(IR_UNIVERSAL.get(os.path.basename(path).lower(), "").split())
    seen = {}
    for ne, *body in signals:
        nm, d, keys = ne.value, {e.key: e for e in body}, [e.key for e in body]
        if not nm or any(not 32 <= ord(c) < 127 for c in nm):
            rep.err(ne.line, f"name '{nm}' must be non-empty printable ASCII")
        if library and nm not in library:
            rep.err(ne.line, f"'{nm}' is not a {os.path.basename(path)} universal button "
                             f"({', '.join(sorted(library))}); official and Momentum crash on "
                             "unknown names in universal libraries")
        if ft == "IR signals file" and nm in seen:
            rep.warn(ne.line, f"duplicate button name '{nm}' (also line {seen[nm]})")
        seen.setdefault(nm, ne.line)
        if len(set(keys)) != len(keys):
            rep.err(ne.line, f"signal '{nm}' repeats a key (missing 'name:' line?)")
        typ = d.get("type")
        expected = {"parsed": ["protocol", "address", "command"],
                    "raw": ["frequency", "duty_cycle", "data"]}.get(typ.value if typ else None)
        if expected is None:
            rep.err((typ or ne).line, f"signal '{nm}': 'type:' must be 'parsed' or 'raw'")
            continue
        missing = [k for k in expected if k not in d]
        if missing:
            rep.err(ne.line, f"signal '{nm}': missing {', '.join(missing)}")
            continue
        for k in keys:
            if k not in expected + ["type"]:
                rep.warn(d[k].line, f"signal '{nm}': unexpected key '{k}'")
        if [k for k in keys if k in expected or k == "type"] != ["type"] + expected:
            rep.err(ne.line, f"signal '{nm}': keys must be in the order type, "
                             f"{', '.join(expected)} (the reader only searches forward)")
        if typ.value == "parsed":
            if not name_ok(d["protocol"], IR_PROTOCOLS, rep, "IR protocol"):
                continue
            for k, bits in zip(("address", "command"), IR_PROTOCOLS[d["protocol"].value]):
                b = hex_bytes(d[k], rep, 4)
                if b and int.from_bytes(bytes(b), "little") >> bits:
                    rep.err(d[k].line, f"{k} exceeds {bits} bits for {d['protocol'].value}: "
                                       "bytes are little-endian (low byte first), rest must be 00")
            continue
        uint(d["frequency"], rep, 10000, 1000000)
        try:
            if not 0 < float(d["duty_cycle"].value) <= 1:
                rep.err(d["duty_cycle"].line, "duty_cycle must be in (0, 1], usually 0.33")
        except ValueError:
            rep.err(d["duty_cycle"].line, "duty_cycle must be a number like 0.330000")
        toks = d["data"].value.split()
        if not 1 <= len(toks) <= 1024:
            rep.err(d["data"].line, f"data has {len(toks)} timings; allowed 1..1024")
        if any(not UINT.match(t) for t in toks):
            rep.err(d["data"].line, "data must be positive integers (µs, mark/space alternating, "
                                    "no minus signs)")


# ------------------------------------------------------------------ Sub-GHz (.sub)
def check_frequency(e, rep):
    f = uint(e, rep)
    if f is None or any(lo <= f <= hi for lo, hi in BANDS):
        return
    if any(lo <= f <= hi for lo, hi in EXT_BANDS):
        rep.warn(e.line, f"{f} Hz is outside 300-348/387-464/779-928 MHz: official rejects it; "
                         "Momentum/Unleashed take 350/467 MHz stock, the rest only with "
                         "extended range enabled")
    else:
        rep.err(e.line, f"{f} Hz is not in any radio band; Frequency is in Hz (433920000)")


def check_custom_preset(doc, rep, after):
    mod, _ = need(doc, rep, "Custom_preset_module", kind="str", after=after)
    de, data = need(doc, rep, "Custom_preset_data", after=after)
    if mod and mod.value != "CC1101":
        rep.warn(mod.line, "Custom_preset_module is 'CC1101' on Flipper Zero")
    if de and data is not None and (not data or len(data) % 2):
        rep.err(de.line, "Custom_preset_data needs an even, non-zero number of bytes "
                         "(register/value pairs, 00 00, then the 8-byte PA table)")


def check_sub(doc, rep, path):
    ft, _ = header(doc, rep, {"Flipper SubGhz Key File", "Flipper SubGhz RAW File"}, {1})
    fe, _ = need(doc, rep, "Frequency", kind="str")
    if fe:
        check_frequency(fe, rep)
    pe, _ = need(doc, rep, "Preset", kind="str")
    if pe and pe.value in ("AM270", "AM650", "FM238", "FM12K", "FM476"):
        rep.err(pe.line, "Preset needs the full name, e.g. FuriHalSubGhzPresetOok650Async "
                         "for AM650")
    elif pe and name_ok(pe, SUBGHZ_PRESETS, rep, "Preset") and pe.value.endswith("Custom"):
        check_custom_preset(doc, rep, pe.line)
    pr, proto = need(doc, rep, "Protocol", kind="str")
    if pr is None:
        return
    if fe and pe and not fe.line < pe.line < pr.line:
        rep.err(pr.line, "order must be Frequency, Preset (+ custom preset lines), Protocol")
    if proto == "RAW":
        if ft == "Flipper SubGhz Key File":
            rep.warn(pr.line, "RAW recordings normally use 'Filetype: Flipper SubGhz RAW File'")
        return check_raw_data(doc, rep, pr.line)
    name_ok(pr, SUBGHZ_PROTOCOLS, rep, "Sub-GHz protocol",
            dict.fromkeys(SUBGHZ_VARIANT_PROTOCOLS, "Momentum/Unleashed"))
    be, bits = need(doc, rep, "Bit", kind="uint")
    if proto == "BinRAW":
        if len(doc.all("Bit_RAW")) != len(doc.all("Data_RAW")) or not doc.all("Data_RAW"):
            rep.err(pr.line, "BinRAW needs Bit_RAW / Data_RAW line pairs")
        for e in doc.all("Data_RAW"):
            hex_bytes(e, rep)
    else:
        need(doc, rep, "Key", 8)
    rule = SUBGHZ_BITS.get(proto)
    if bits is not None and rule is not None:
        lo, hi = rule if isinstance(rule, tuple) else (rule, rule)
        if not lo <= bits <= hi:
            rep.err(be.line, f"{proto} needs Bit {lo if lo == hi else f'{lo}..{hi}'}, not {bits}")
    if doc.get("TE"):
        uint(doc.get("TE"), rep)
    elif proto in SUBGHZ_TE_REQUIRED:
        rep.err(pr.line, f"{proto} requires 'TE:' (base pulse width in µs)")


def check_raw_data(doc, rep, proto_line):
    """The TX worker reads line by line after 'Protocol: RAW' and stops at any other line."""
    lines = doc.lines[proto_line:]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        rep.err(proto_line, "'Protocol: RAW' needs at least one 'RAW_Data:' line after it")
    for n, line in enumerate(lines, proto_line + 1):
        line = line.strip()
        if not line.startswith("RAW_Data: "):
            rep.err(n, "only 'RAW_Data: ...' lines may follow 'Protocol: RAW'; transmission "
                       "stops at the first other line (blank lines and comments included)")
            return
        toks = line[10:].replace(",", " ").split()
        if len(toks) > 512:
            rep.warn(n, f"{len(toks)} values on one line; Flipper writes at most 512")
        bad = next((t for t in toks if not INT.match(t) or int(t) == 0), None)
        if bad is not None:
            rep.err(n, f"RAW_Data value '{bad}' must be a non-zero integer (µs, + high / - low); "
                       "a 0 ends transmission, text ends parsing of the line")


def check_sub_setting(doc, rep, path):
    header(doc, rep, {"Flipper SubGhz Setting File"}, {1})
    for e in doc.all("Frequency") + doc.all("Hopper_frequency") + doc.all("Default_frequency"):
        check_frequency(e, rep)
    for e in doc.all("Add_standard_frequencies"):
        if e.value.lower() not in ("true", "false"):
            rep.err(e.line, "Add_standard_frequencies must be true or false")
    for e in doc.all("Custom_preset_name"):
        check_custom_preset(doc, rep, e.line)


# ------------------------------------------------------------------ NFC (.nfc)
def check_nfc(doc, rep, path):
    _, ver = header(doc, rep, {"Flipper NFC device"}, None)
    if ver is not None and ver < 2:
        rep.err(0, "NFC file Version < 2 is not supported; current is 4")
    elif ver is not None and ver < 4:
        rep.warn(0, f"legacy NFC format Version {ver}; still loads, current is 4")
    dt, t = need(doc, rep, "Device type", kind="str")
    uid, ub = need(doc, rep, "UID")
    allowed = NFC_TYPES if (ver or 4) >= 4 else NFC_LEGACY_TYPES
    if not dt or not name_ok(dt, allowed, rep, "Device type", NFC_VARIANT_TYPES):
        return
    if uid and uid.line < dt.line:
        rep.err(uid.line, "'Device type' must come before 'UID'")
    if ub is not None and not 1 <= len(ub) <= 10:
        rep.err(uid.line, "UID must be 1..10 bytes")
    elif ub is not None and t in NFC_3A_TYPES and len(ub) not in (4, 7, 10):
        rep.warn(uid.line, f"ISO14443-3A UIDs are 4, 7 or 10 bytes, not {len(ub)}")
    if t in NFC_3A_TYPES:
        need(doc, rep, "ATQA", 2), need(doc, rep, "SAK", 1)
    if t == "ISO14443-3B":
        need(doc, rep, "Application data", 4), need(doc, rep, "Protocol info", 3)
    if t == "ISO14443-4A" and doc.get("ATS") and not doc.get("T0"):
        rep.warn(doc.get("ATS").line, "ATS is stored as T0 / TA(1) / TB(1) / TC(1) / T1...Tk "
                                      "keys; an 'ATS:' line is ignored")
    if t == "NTAG/Ultralight" or t in NFC_UL_PAGES:
        check_ultralight(doc, rep, t)
    if t == "Mifare Classic":
        te, mtype = need(doc, rep, "Mifare Classic type", kind="str")
        if te and name_ok(te, NFC_MFC_BLOCKS, rep, "Mifare Classic type"):
            check_blocks(doc, rep, te, "Block", NFC_MFC_BLOCKS[mtype], 16, unknown_ok=True)
            b0 = doc.get("Block 0")
            if b0 and ub and len(ub) == 4 and b0.value.split()[:4] != uid.value.split():
                rep.warn(b0.line, "Block 0 should start with the 4-byte UID")


def check_blocks(doc, rep, anchor, prefix, count, size, unknown_ok=False):
    for i in range(count):
        e = doc.get(f"{prefix} {i}")
        if e is None:
            return rep.err(anchor.line, f"missing '{prefix} {i}:' (all of 0..{count - 1} needed)")
        hex_bytes(e, rep, size, unknown_ok)


def check_ultralight(doc, rep, t):
    dfv = doc.get("Data format version")
    if t == "NTAG/Ultralight":
        te, t = need(doc, rep, "NTAG/Ultralight type", kind="str")
        if te and not name_ok(te, NFC_UL_PAGES, rep, "NTAG/Ultralight type"):
            t = None
    need(doc, rep, "Signature", 32), need(doc, rep, "Mifare version", 8)
    for i in range(3):
        need(doc, rep, f"Counter {i}", kind="uint"), need(doc, rep, f"Tearing {i}", 1)
    pt, total = need(doc, rep, "Pages total", kind="uint")
    if dfv and dfv.value.strip() not in ("0", "1"):
        need(doc, rep, "Pages read", kind="uint")
    if total is None:
        return
    if total > 510 or (t in NFC_UL_PAGES and total != NFC_UL_PAGES[t]):
        rep.warn(pt.line, f"Pages total {total}; {t} has {NFC_UL_PAGES.get(t, '<= 510')} pages")
    check_blocks(doc, rep, pt, "Page", min(total, 510), 4)


def check_nfc_dict(doc, rep, path):
    for n, line in enumerate(doc.lines, 1):
        s = line.strip()
        if s and not s.startswith("#"):
            if not re.match(r"^[0-9A-Fa-f]+$", s):
                rep.err(n, f"dictionary line '{s[:40]}' is not a hex key")
            elif len(s) not in (12, 32):
                rep.warn(n, f"key has {len(s)} hex digits; Mifare Classic keys have 12, "
                            "Ultralight C / AES keys 32")


# ------------------------------------------------------------------ LF RFID, iButton
def check_rfid(doc, rep, path):
    header(doc, rep, {"Flipper RFID key"}, {1})
    kt, _ = need(doc, rep, "Key type", kind="str")
    if kt and name_ok(kt, RFID_TYPES, rep, "Key type", RFID_VARIANT_TYPES):
        need(doc, rep, "Data", {**RFID_TYPES, **RFID_VARIANT_BYTES}[kt.value])


def maxim_crc8(data):
    crc = 0
    for byte in data:
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8C if (crc ^ byte) & 1 else 0)
            byte >>= 1
    return crc


def check_ibutton(doc, rep, path):
    _, ver = header(doc, rep, {"Flipper iButton key"}, {1, 2})
    if ver == 1:
        kt, _ = need(doc, rep, "Key type", kind="str")
        sizes = {"Cyfral": 2, "Dallas": 8, "Metakom": 4}
        if kt and name_ok(kt, sizes, rep, "Key type"):
            need(doc, rep, "Data", sizes[kt.value])
        return
    pe, p = need(doc, rep, "Protocol", kind="str")
    variant = {"DS1420": "Momentum/Unleashed"}
    if not pe or not name_ok(pe, IB_NAMES, rep, "iButton protocol", variant):
        return
    if p in IB_MISC:
        return need(doc, rep, "Data", IB_MISC[p])
    re_, rom = need(doc, rep, "Rom Data", 8)
    if rom and p in IB_FAMILY and rom[0] != IB_FAMILY[p]:
        rep.warn(re_.line, f"family code {rom[0]:02X} should be {IB_FAMILY[p]:02X} for {p} "
                           "(use DSGeneric for arbitrary ROMs)")
    if rom and p in IB_FAMILY and maxim_crc8(rom[:7]) != rom[7]:
        rep.warn(re_.line, f"last ROM byte {rom[7]:02X} should be CRC {maxim_crc8(rom[:7]):02X} "
                           "(Maxim CRC-8 of the first 7 bytes)")
    if p in IB_EXTRA:
        need(doc, rep, *IB_EXTRA[p])


# ------------------------------------------------------------------ BadUSB (.txt)
def check_badusb(text, rep, path):
    held, prev, launcher, default_delay, started, trailing_ws = 0, None, None, 0, False, None
    for n, raw in enumerate(text.split("\n"), 1):
        if len(raw) > LONG_LINE:
            rep.warn(n, f"line has {len(raw)} characters; split long STRINGs (hosts drop keys)")
        line = raw.strip(" \t\r")
        if not line:
            continue
        cmd, _, arg = line.partition(" ")
        arg = arg.strip()
        if cmd in ("STRING", "STRINGLN") and raw.rstrip("\r") != raw.rstrip() and not trailing_ws:
            trailing_ws = n
            rep.warn(n, "lines are trimmed, so trailing spaces after STRING text are not typed "
                        "(first occurrence)")
        if launcher and cmd not in ("DELAY", "REM") and default_delay < 200:
            rep.warn(n, f"no DELAY after '{launcher}'; the window it opens may miss these keys")
        if launcher and cmd != "REM":
            launcher = None
        if not started and cmd not in DUCKY_SETUP:
            started = True
            if cmd not in ("DELAY", "WAIT_FOR_BUTTON_PRESS"):
                rep.warn(n, "first keystroke has no DELAY before it; give the host ~1 s to set "
                            "up the new keyboard")
        if cmd in DUCKY_COMMANDS:
            check_ducky_command(n, cmd, arg, prev, rep)
            if cmd in ("DEFAULT_DELAY", "DEFAULTDELAY") and UINT.match(arg):
                default_delay = int(arg)
            held += {"HOLD": 1, "RELEASE": -1}.get(cmd, 0)
            if held > 6:
                rep.err(n, "at most 6 keys can be held at once (HID report limit; docs say 5)")
            if held < 0:
                rep.err(n, "RELEASE without a matching HOLD stops the script with an error")
                held = 0
        elif cmd == "DUCKY_LANG":
            rep.warn(n, "DUCKY_LANG exists only in Unleashed; elsewhere this line presses 'd'")
        elif line not in DUCKY_MOUSE:
            rest = line
            while m := re.match(r"^(CTRL|CONTROL|SHIFT|ALT|GUI|WINDOWS)(?=$|[ -])[ -]?", rest):
                rest = rest[m.end():]
            key = rest.split(" ")[0]
            if rest and key not in DUCKY_KEYS and len(key) != 1:
                hint = f" (use {DUCKY_HINTS[key]})" if key in DUCKY_HINTS else ""
                if key.upper() in DUCKY_COMMANDS | DUCKY_KEYS | DUCKY_MODIFIERS:
                    hint = f" (commands and key names are upper case: {key.upper()})"
                rep.err(n, f"unknown command or key '{key}'{hint}; the firmware would press "
                           f"'{key[0].lower()}' and carry on")
                continue
            if LAUNCHER.match(line):
                launcher = line
        prev = cmd if cmd != "REM" else prev
    if held:
        rep.warn(0, f"{held} key(s) still held at the end (missing RELEASE)")


def check_ducky_command(n, cmd, arg, prev, rep):
    key_ok = arg in DUCKY_KEYS | DUCKY_MODIFIERS | DUCKY_MOUSE or len(arg) == 1
    checks = [
        (cmd in ("ID", "BT_ID", "BLE_ID") and n != 1, "warn",
         f"{cmd} is only applied when it is the very first line of the file"),
        (cmd == "ID" and not re.match(r"^[0-9A-Fa-f]{1,4}:[0-9A-Fa-f]{1,4}( [^:]+(:.+)?)?$", arg),
         "err", "ID syntax: ID VID:PID [Manufacturer:Product] (VID/PID in hex)"),
        (cmd in ("BT_ID", "BLE_ID") and not re.match(r"^([0-9A-F]{2}:){5}[0-9A-F]{2} .", arg, re.I),
         "err", f"{cmd} syntax: {cmd} AA:BB:CC:DD:EE:FF Device Name"),
        (cmd in ("DELAY", "REPEAT") and not (UINT.match(arg) and int(arg) > 0), "err",
         f"{cmd} needs a positive integer, got '{arg}'"),
        (cmd != "DELAY" and "DELAY" in cmd and not UINT.match(arg), "err",
         f"{cmd} needs an integer number of milliseconds, got '{arg}'"),
        (cmd == "REPEAT" and prev is None, "warn", "REPEAT has no previous command to repeat"),
        (cmd in ("STRING", "STRINGLN", "ALTSTRING", "ALTCODE") and not arg, "err",
         f"{cmd} needs text after one space"),
        (cmd in ("STRING", "STRINGLN") and any(ord(c) > 127 for c in arg), "warn",
         "non-ASCII characters are skipped (official) or rejected (Unleashed); use a keyboard "
         "layout that has them or ALTSTRING"),
        (cmd == "ALTCHAR" and not arg.isdigit(), "err", "ALTCHAR needs a decimal code (169)"),
        (cmd == "SYSRQ" and len(arg) != 1, "err", "SYSRQ needs a single character"),
        (cmd in ("HOLD", "RELEASE", "GLOBE") and not key_ok, "err",
         f"{cmd}: '{arg}' is not a key name, modifier, mouse button or single character"),
        (cmd == "MEDIA" and arg not in DUCKY_MEDIA, "err", f"unknown MEDIA key '{arg}'"),
        (cmd in ("MOUSEMOVE", "MOUSE_MOVE") and not re.match(r"^-?\d+ -?\d+$", arg), "err",
         f"{cmd} needs two integers: x y"),
        (cmd in ("MOUSESCROLL", "MOUSE_SCROLL") and not re.match(r"^-?\d+$", arg), "err",
         f"{cmd} needs one integer"),
        (cmd == "WAIT_FOR_BUTTON_PRESS" and arg, "warn", "WAIT_FOR_BUTTON_PRESS takes no argument")]
    for cond, level, msg in checks:
        if cond:
            getattr(rep, level)(n, msg)


# ------------------------------------------------------------------ dispatch
CHECKERS = {"IR signals file": check_ir, "IR library file": check_ir,
            "Flipper SubGhz Key File": check_sub, "Flipper SubGhz RAW File": check_sub,
            "Flipper SubGhz Setting File": check_sub_setting, "Flipper NFC device": check_nfc,
            "Flipper RFID key": check_rfid, "Flipper iButton key": check_ibutton}
EXTENSIONS = {".ir": check_ir, ".sub": check_sub, ".nfc": check_nfc, ".rfid": check_rfid,
              ".ibtn": check_ibutton}


def validate(path):
    rep = Report()
    try:
        data = open(path, "rb").read()
    except OSError as exc:
        rep.err(0, f"cannot read file: {exc}")
        return rep, "unreadable"
    if data.startswith(b"\xef\xbb\xbf"):
        rep.err(1, "UTF-8 BOM at start of file; Flipper reads it as part of the first key or "
                   "command. Save as UTF-8 without BOM")
        data = data[3:]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        rep.warn(0, "file is not valid UTF-8")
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
    checker = CHECKERS.get(filetype) or (EXTENSIONS.get(ext) if filetype is None else None)
    if checker is None:
        if filetype is None:
            rep.err(0, "no 'Filetype:' header and unknown extension")
        else:  # resource/config files (EMV resources, keystore, Sub-GHz Remote map, ...)
            header(doc, rep, {filetype}, None)
        return rep, f"{filetype}, syntax only"
    want = {v: k for k, v in EXTENSIONS.items()}.get(checker)
    if filetype and want and ext != want:
        rep.warn(0, f"'{filetype}' files need the {want} extension to show up in the app")
    checker(doc, rep, path)
    return rep, filetype or ext


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], epilog="Checks the .ir "
                                 ".sub .nfc .rfid .ibtn formats and BadUSB .txt scripts against "
                                 "the official firmware's parser rules.")
    ap.add_argument("files", nargs="+", metavar="FILE")
    ap.add_argument("-q", "--quiet", action="store_true", help="print errors only, no summary")
    args = ap.parse_args(argv)
    errors = warnings = 0
    for path in args.files:
        rep, kind = validate(path)
        errors += sum(1 for i in rep if i[1] == "error")
        warnings += sum(1 for i in rep if i[1] == "warning")
        for line, level, msg in sorted(rep, key=lambda i: i[0]):
            if not (args.quiet and level == "warning"):
                print(f"{path}:{line}: {level}: {msg}" if line else f"{path}: {level}: {msg}")
        if not rep and not args.quiet:
            print(f"{path}: OK ({kind})")
    if not args.quiet:
        print(f"\n{len(args.files)} file(s) checked: {errors} error(s), {warnings} warning(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
