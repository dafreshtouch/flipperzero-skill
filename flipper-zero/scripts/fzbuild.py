#!/usr/bin/env python3
"""Build and install one Flipper Zero app for several firmwares.

A .fap only loads on a firmware whose API *major* version matches the SDK it was
built with, and every function it imports must exist in that firmware. Official,
Momentum and Unleashed ship different SDKs, so the reliable way to support all
three is to build once per firmware. This script keeps one ufbt SDK per firmware
side by side (sharing a single ARM toolchain) and drives ufbt for you.

Layout (root defaults to ~/.ufbt-fw, override with --root or $FZ_SDK_ROOT):
    <root>/toolchain/     shared ARM GCC (downloaded on first build)
    <root>/official/      UFBT_HOME for the official SDK
    <root>/momentum/      UFBT_HOME for the Momentum SDK
    <root>/unleashed/     UFBT_HOME for the Unleashed SDK

Commands:
    setup   [--fw LIST] [--channel release|rc|dev]   download/refresh SDKs
    status                                           show installed SDKs + API versions
    build   [APP_DIR] [--fw LIST]                    build APP_DIR for each firmware
    detect  [--port PORT]                            identify the connected Flipper
    launch  [APP_DIR] [--fw auto|NAME] [--port PORT] build, upload and start on device
    inspect FILE.fap [--symbols]                     which firmwares will load this .fap?
    run     --fw NAME -- <ufbt args>                 run any ufbt command with that SDK

Requires: Python 3.9+, ufbt (pip install ufbt). detect/launch --fw auto need pyserial.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

FIRMWARES = {
    # name: (value of firmware_origin_fork reported by the device, ufbt index URL)
    "official": ("Official", "https://update.flipperzero.one/firmware/directory.json"),
    "momentum": ("Momentum", "https://up.momentum-fw.dev/firmware/directory.json"),
    "unleashed": ("Unleashed", "https://up.unleashedflip.com/directory.json"),
}
API_RE = re.compile(r"API:\s*(\d+)\.(\d+)")
IMPLICIT_RE = re.compile(r"implicit declaration of function '(\w+)'")
ERROR_RE = re.compile(r"(error:|undefined reference|unresolved|Error \d|\[E\])", re.I)


# --------------------------------------------------------------------------- helpers


def die(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def parse_fw_list(value: str) -> list[str]:
    names = [n.strip().lower() for n in value.split(",") if n.strip()]
    if names == ["all"]:
        return list(FIRMWARES)
    unknown = [n for n in names if n not in FIRMWARES]
    if unknown:
        die(f"unknown firmware(s): {', '.join(unknown)} (choose from {', '.join(FIRMWARES)})")
    return names


def ufbt_cmd() -> list[str]:
    """Locate ufbt: $UFBT, then PATH, then `python -m ufbt`."""
    if os.environ.get("UFBT"):
        return [os.environ["UFBT"]]
    exe = shutil.which("ufbt")
    if exe:
        return [exe]
    try:
        import ufbt  # noqa: F401

        return [sys.executable, "-m", "ufbt"]
    except ImportError:
        die("ufbt not found. Install it with: python3 -m pip install --upgrade ufbt")
    return []  # unreachable


def fw_env(root: Path, fw: str) -> dict:
    env = os.environ.copy()
    env["UFBT_HOME"] = str(root / fw)
    # Share one toolchain between all SDK homes unless the user pinned another one.
    env.setdefault("FBT_TOOLCHAIN_PATH", str(root))
    return env


def sdk_info(root: Path, fw: str) -> dict | None:
    current = root / fw / "current"
    state_file = current / "ufbt_state.json"
    if not state_file.is_file():
        return None
    info = {"fw": fw}
    try:
        state = json.loads(state_file.read_text())
        info["version"] = state.get("version") or state.get("branch") or state.get("url", "?")
        info["channel"] = state.get("channel") or state.get("mode", "?")
    except (OSError, ValueError):
        info["version"] = info["channel"] = "?"
    symbols = current / "sdk_headers" / "f7_sdk" / "targets" / "f7" / "api_symbols.csv"
    info["api"] = None
    if symbols.is_file():
        with symbols.open() as f:
            for line in f:
                if line.startswith("Version,"):
                    major, minor = line.split(",")[2].split(".")[:2]
                    info["api"] = (int(major), int(minor))
                    break
    return info


def fmt_api(api) -> str:
    return f"{api[0]}.{api[1]}" if api else "?"


def check_dotenv(app_dir: Path) -> None:
    """ufbt loads ./.env and lets it override UFBT_HOME, which would defeat --fw."""
    dotenv = app_dir / ".env"
    if dotenv.is_file() and "UFBT_HOME" in dotenv.read_text(errors="ignore"):
        die(
            f"{dotenv} sets UFBT_HOME (created by `ufbt dotenv_create`), which overrides the "
            "SDK this script selects. Rename or delete it to build for several firmwares."
        )


def run(cmd: list[str], env: dict, cwd: Path, capture: bool) -> tuple[int, str]:
    if not capture:
        return subprocess.call(cmd, env=env, cwd=cwd), ""
    proc = subprocess.run(
        cmd, env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        errors="replace",
    )
    return proc.returncode, proc.stdout


# --------------------------------------------------------------------------- device


def find_flipper_ports() -> list[str]:
    try:
        from serial.tools import list_ports
    except ImportError:
        die("pyserial is required for device detection: python3 -m pip install pyserial")
    ports = []
    for p in list_ports.comports():
        ident = " ".join(str(x) for x in (p.serial_number, p.description, p.hwid) if x)
        if (p.vid, p.pid) == (0x0483, 0x5740) or "flip_" in ident:
            ports.append(p.device)
    return ports


def resolve_port(port: str | None) -> str:
    if port and port != "auto":
        return port
    ports = find_flipper_ports()
    if not ports:
        die("no Flipper found on USB. Plug it in, unlock it, and close qFlipper/lab.flipper.net.")
    if len(ports) > 1:
        die(f"several Flippers found ({', '.join(ports)}); pick one with --port")
    return ports[0]


def query_device(port: str, timeout: float = 5.0) -> dict:
    """Run `device_info` (the machine-readable variant of `info device`) and parse it."""
    import serial

    def read_until(ser, marker: bytes, buf: bytes = b"", start: int = 0) -> bytes:
        """Read until marker appears in buf at or after start; returns the whole buffer.

        ser.read() returns everything available, which can already include later output
        (e.g. the final prompt), so callers continue on the same buffer instead of a new one."""
        deadline = time.monotonic() + timeout
        while buf.find(marker, start) < 0:
            if time.monotonic() > deadline:
                tail = buf[-120:].decode("utf-8", "replace")
                die(f"no answer from {port} while waiting for {marker!r} (busy, locked, or in RPC "
                    f"mode?). Last bytes received: {tail!r}")
            buf += ser.read(ser.in_waiting or 1)
        return buf

    try:
        ser = serial.Serial(port, baudrate=115200, timeout=0.2)  # baud is ignored by USB CDC
    except serial.SerialException as e:
        die(f"cannot open {port}: {e}. Close qFlipper, lab.flipper.net or any open terminal.")
    with ser:
        time.sleep(0.3)
        ser.write(b"\r")  # wake the CLI in case its banner/prompt was already printed
        read_until(ser, b">: ")
        time.sleep(0.2)
        ser.reset_input_buffer()
        ser.write(b"device_info\r")
        # Like the SDK's storage.py: wait for a known key first, so a stale prompt left over
        # from the wake-up "\r" can't end the read before the real output arrives.
        raw = read_until(ser, b"hardware_model")
        raw = read_until(ser, b">: ", raw, raw.find(b"hardware_model"))
        raw = raw.decode("utf-8", "replace")
    info = {}
    for line in raw.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_.]+)\s*:\s*(.*?)\s*$", line)
        if m:
            info[m.group(1).replace(".", "_")] = m.group(2)
    if "firmware_api_major" not in info:
        die(f"unexpected device_info output from {port}:\n{raw}")
    return info


def device_fw_name(info: dict) -> str | None:
    origin = info.get("firmware_origin_fork", "").strip().lower()
    for name, (fork, _) in FIRMWARES.items():
        if origin == fork.lower():
            return name
    return None


# --------------------------------------------------------------------------- commands


def cmd_setup(args) -> int:
    root = args.root
    root.mkdir(parents=True, exist_ok=True)
    failed = []
    for fw in parse_fw_list(args.fw):
        _, index = FIRMWARES[fw]
        print(f"==> {fw}: ufbt update --channel {args.channel} ({index})")
        cmd = ufbt_cmd() + ["update", "--index-url", index, "--channel", args.channel]
        code, _ = run(cmd, fw_env(root, fw), root, capture=False)
        if code:
            failed.append(fw)
            hint = " (Momentum has no 'rc' channel)" if fw == "momentum" and args.channel == "rc" else ""
            print(f"    FAILED (exit {code}){hint}", file=sys.stderr)
    print()
    cmd_status(args)
    return 1 if failed else 0


def cmd_status(args) -> int:
    print(f"SDK root: {args.root}")
    print(f"{'firmware':<10} {'sdk version':<14} {'channel':<18} {'api':<7} home")
    for fw in FIRMWARES:
        info = sdk_info(args.root, fw)
        if info:
            print(f"{fw:<10} {info['version']:<14} {info['channel']:<18} {fmt_api(info['api']):<7} {args.root / fw}")
        else:
            print(f"{fw:<10} {'(not installed — run: fzbuild.py setup --fw ' + fw + ')'}")
    return 0


def cmd_build(args) -> int:
    app_dir = args.app_dir.resolve()
    if not (app_dir / "application.fam").is_file():
        die(f"{app_dir} has no application.fam")
    check_dotenv(app_dir)
    out_root = (args.out or app_dir / "dist").resolve()
    results = []
    for fw in parse_fw_list(args.fw):
        info = sdk_info(args.root, fw)
        if not info:
            results.append((fw, "NO SDK", None, f"run: fzbuild.py setup --fw {fw}"))
            continue
        print(f"==> building for {fw} (SDK {info['version']}, API {fmt_api(info['api'])})")
        # ufbt copies its result to dist/<appid>.fap, keeping the old timestamp when scons
        # considers it up to date, so clear previous results to know what this build produced.
        for stale in (app_dir / "dist").glob("*.fap"):
            stale.unlink()
        code, out = run(ufbt_cmd(), fw_env(args.root, fw), app_dir, capture=not args.verbose)
        m = API_RE.search(out)
        api = (int(m.group(1)), int(m.group(2))) if m else info["api"]
        faps = list((app_dir / "dist").glob("*.fap"))
        if code or not faps:
            errors = [l for l in out.splitlines() if ERROR_RE.search(l)][:15]
            print("\n".join("    " + l for l in errors) or "    (rerun with -v for full output)")
            exports = sdk_exports(args.root, fw)
            for name in sorted(set(IMPLICIT_RE.findall(out))):
                if name in exports:
                    header = find_declaring_header(args.root, fw, name)
                    where = f"#include <{header}>" if header else "the header that declares it"
                    print(f"    hint: {name} is exported by the {fw} SDK; add {where}")
                else:
                    print(f"    hint: {name} is not in the {fw} SDK. If other firmwares have it, compile the call "
                          f"only there (#ifndef FW_ORIGIN_{FIRMWARES[fw][0]} ... #else <fallback> #endif)")
            results.append((fw, "FAILED", api, ""))
            continue
        dest_dir = out_root / fw
        dest_dir.mkdir(parents=True, exist_ok=True)
        copied = []
        for fap in faps:
            target = dest_dir / fap.name
            shutil.copy2(fap, target)
            copied.append(str(target.relative_to(app_dir)) if target.is_relative_to(app_dir) else str(target))
        results.append((fw, "OK", api, ", ".join(copied)))

    print(f"\n{'firmware':<10} {'result':<8} {'api':<7} output")
    for fw, status, api, detail in results:
        print(f"{fw:<10} {status:<8} {fmt_api(api):<7} {detail}")
    return 0 if all(r[1] == "OK" for r in results) else 1


def cmd_detect(args) -> int:
    port = resolve_port(args.port)
    info = query_device(port)
    fw = device_fw_name(info)
    major, minor = info.get("firmware_api_major", "?"), info.get("firmware_api_minor", "?")
    print(f"port:      {port}")
    print(f"name:      {info.get('hardware_name', '?')}")
    print(f"firmware:  {info.get('firmware_origin_fork', '?')} {info.get('firmware_version', '?')}"
          f" ({info.get('firmware_branch', '?')}, {info.get('firmware_commit', '?')})")
    print(f"api:       {major}.{minor}")
    print(f"region:    {info.get('hardware_region_provisioned', info.get('hardware_region', '?'))}")
    if fw:
        sdk = sdk_info(args.root, fw)
        if not sdk:
            print(f"sdk:       none installed for {fw} — run: fzbuild.py setup --fw {fw}")
        else:
            print(f"sdk:       {fw} {sdk['version']} (API {fmt_api(sdk['api'])}) -> "
                  + compat_verdict(sdk["api"], (int(major), int(minor))))
    else:
        print("sdk:       unknown fork — pick the SDK whose API major matches, or build from that fork's source")
    if args.json:
        print(json.dumps(info, indent=2))
    return 0


def compat_verdict(sdk_api, dev_api) -> str:
    if not sdk_api:
        return "unknown"
    if sdk_api[0] > dev_api[0]:
        return ("INCOMPATIBLE: the SDK's API major is newer than the device's. Update the device "
                "firmware, or build with an SDK matching its version (ufbt update --url/--local)")
    if sdk_api[0] < dev_api[0]:
        return "INCOMPATIBLE: the device firmware is newer than the SDK. Refresh it: fzbuild.py setup"
    if sdk_api[1] > dev_api[1]:
        return ("loads unless the app uses functions added after the device's API minor "
                "(then: MissingImports) — updating the device is safest")
    return "compatible"


def cmd_launch(args) -> int:
    app_dir = args.app_dir.resolve()
    if not (app_dir / "application.fam").is_file():
        die(f"{app_dir} has no application.fam")
    check_dotenv(app_dir)
    port = resolve_port(args.port)
    fw = args.fw
    if fw == "auto":
        info = query_device(port)
        fw = device_fw_name(info)
        if not fw:
            die(f"device runs '{info.get('firmware_origin_fork')}', not a known fork; pass --fw explicitly")
        dev_api = (int(info["firmware_api_major"]), int(info["firmware_api_minor"]))
        sdk = sdk_info(args.root, fw)
        if not sdk:
            die(f"device runs {fw} but no {fw} SDK is installed — run: fzbuild.py setup --fw {fw}")
        verdict = compat_verdict(sdk["api"], dev_api)
        print(f"device: {info.get('firmware_origin_fork')} {info.get('firmware_version')} API {fmt_api(dev_api)}; "
              f"SDK: {sdk['version']} API {fmt_api(sdk['api'])} -> {verdict}")
        if verdict.startswith("INCOMPATIBLE") and not args.force:
            return 1
    elif fw not in FIRMWARES:
        die(f"unknown firmware '{fw}'")
    elif not sdk_info(args.root, fw):
        die(f"no {fw} SDK installed — run: fzbuild.py setup --fw {fw}")
    print(f"==> ufbt launch with the {fw} SDK on {port}")
    code, _ = run(ufbt_cmd() + ["launch", f"FLIP_PORT={port}"], fw_env(args.root, fw), app_dir, capture=False)
    return code


def cmd_run(args) -> int:
    if args.fw not in FIRMWARES:
        die(f"unknown firmware '{args.fw}'")
    extra = [a for a in args.ufbt_args if a != "--"]
    code, _ = run(ufbt_cmd() + extra, fw_env(args.root, args.fw), Path.cwd(), capture=False)
    return code



# --------------------------------------------------------------------------- .fap inspection

FAP_MAGIC = 0x52474448  # FAP_MANIFEST_MAGIC, lib/flipper_application/application_manifest.h


def read_fap(path: Path) -> dict:
    """Parse the .fapmeta manifest and the imported (undefined) symbols of a .fap ELF."""
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        die(f"{path} is not a 32-bit little-endian ELF, so not a .fap")

    def cstr(off: int) -> str:
        return data[off : data.index(b"\0", off)].decode("utf-8", "replace")

    shoff = struct.unpack_from("<I", data, 0x20)[0]
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x2E)
    # (name_offset, type, file_offset, size, link) for each section header
    secs = [
        struct.unpack_from("<IIxxxxxxxxIII", data, shoff + i * shentsize) for i in range(shnum)
    ]
    names_off = secs[shstrndx][2]
    by_name = {cstr(names_off + s[0]): s for s in secs}
    meta = by_name.get(".fapmeta")
    if not meta:
        die(f"{path} has no .fapmeta section, so it is not a Flipper app")
    off = meta[2]
    magic, mver, api_minor, api_major, target, stack, app_ver = struct.unpack_from("<IIHHHHI", data, off)
    if magic != FAP_MAGIC:
        die(f"{path}: bad manifest magic {magic:#x}")
    imports = set()
    symtab = by_name.get(".symtab")
    if symtab:
        str_off = secs[symtab[4]][2]  # sh_link -> its string table
        for i in range(symtab[3] // 16):
            st_name, _val, _size, _info, _other, shndx = struct.unpack_from("<IIIBBH", data, symtab[2] + i * 16)
            if shndx == 0 and st_name:  # SHN_UNDEF: resolved against the firmware at load time
                imports.add(cstr(str_off + st_name))
    return {
        "name": cstr(off + 20)[:32],
        "manifest_version": mver,
        "api": (api_major, api_minor),
        "target": target,
        "stack": stack,
        "version": f"{app_ver >> 16}.{app_ver & 0xFFFF}",
        "imports": imports,
    }


def sdk_exports(root: Path, fw: str) -> set[str]:
    csv_path = root / fw / "current" / "sdk_headers" / "f7_sdk" / "targets" / "f7" / "api_symbols.csv"
    exports = set()
    if csv_path.is_file():
        for line in csv_path.read_text().splitlines():
            parts = line.split(",")
            if len(parts) > 2 and parts[0] in ("Function", "Variable") and parts[1] == "+":
                exports.add(parts[2])
    return exports


def find_declaring_header(root: Path, fw: str, func: str) -> str | None:
    """Return the #include path (as Flipper sources write it) of the SDK header declaring func."""
    sdk = root / fw / "current" / "sdk_headers"
    try:
        cc_args = json.loads((sdk / "sdk.opts").read_text())["cc_args"].split()
    except (OSError, ValueError, KeyError):
        return None
    incs = [Path(a[2:].replace("SDK_ROOT_DIR", str(sdk))) for a in cc_args if a.startswith("-I")]
    lib = sdk / "f7_sdk" / "lib"
    # A declaration starts at column 0 (calls inside inline functions are indented).
    decl = re.compile(rf"^(?!\s|#|//|/\*)[A-Za-z_][^;{{]*\b{re.escape(func)}\s*\(", re.M)
    for header in sorted((sdk / "f7_sdk").rglob("*.h")):
        try:
            if not decl.search(header.read_text(errors="ignore")):
                continue
        except OSError:
            continue
        best = None
        for inc in incs:
            # Flipper code writes <toolbox/version.h>, not <version.h>: prefer lib-relative paths.
            if inc != lib and lib in inc.parents and header.is_relative_to(lib):
                continue
            if header.is_relative_to(inc):
                rel = header.relative_to(inc).as_posix()
                if best is None or len(rel) < len(best):
                    best = rel
        if best:
            return best
    return None


def load_verdict(fap: dict, fw_api, exports: set[str]) -> tuple[bool, str]:
    """Mirror the firmware loader: API major must match, then every import must resolve."""
    if fap["api"][0] < fw_api[0]:
        return False, 'ApiTooOld: "Update Application to use with this Firmware"'
    if fap["api"][0] > fw_api[0]:
        return False, 'ApiTooNew: "Update Firmware to use with this Application"'
    missing = sorted(fap["imports"] - exports)
    if missing:
        more = f" (+{len(missing) - 6} more)" if len(missing) > 6 else ""
        return False, f"MissingImports: {', '.join(missing[:6])}{more}"
    return True, f"loads (all {len(fap['imports'])} imports exported)"


def cmd_inspect(args) -> int:
    fap = read_fap(args.fap)
    print(f"file:     {args.fap}")
    print(f"app:      {fap['name']!r} v{fap['version']}, stack {fap['stack']} B, hw target f{fap['target']}")
    print(f"api:      {fmt_api(fap['api'])} (SDK it was built with)")
    print(f"imports:  {len(fap['imports'])} firmware symbols")
    if args.symbols:
        for name in sorted(fap["imports"]):
            print(f"            {name}")
    print("against installed SDKs (same check the firmware loader does):")
    any_sdk = False
    for fw in FIRMWARES:
        info = sdk_info(args.root, fw)
        if not info or not info["api"]:
            print(f"  {fw:<10} (no SDK installed)")
            continue
        any_sdk = True
        ok, why = load_verdict(fap, info["api"], sdk_exports(args.root, fw))
        print(f"  {fw:<10} {info['version']:<12} API {fmt_api(info['api']):<6} {'OK ' if ok else 'NO '} {why}")
    if not any_sdk:
        print("  run `fzbuild.py setup` to compare against firmware SDKs")
    return 0


# --------------------------------------------------------------------------- main


def main() -> int:
    if sys.version_info < (3, 9):
        die("Python 3.9+ required")
    default_root = Path(os.environ.get("FZ_SDK_ROOT", Path.home() / ".ufbt-fw"))
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", type=Path, default=default_root, help=f"SDK root (default: {default_root})")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("setup", help="download or refresh SDKs")
    s.add_argument("--fw", default="all", help="comma list: official,momentum,unleashed (default: all)")
    s.add_argument("--channel", default="release", choices=["release", "rc", "dev"])
    s.set_defaults(func=cmd_setup)

    s = sub.add_parser("status", help="show installed SDKs")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("build", help="build an app for each firmware into dist/<firmware>/")
    s.add_argument("app_dir", nargs="?", type=Path, default=Path("."))
    s.add_argument("--fw", default="all")
    s.add_argument("--out", type=Path, help="output root (default: APP_DIR/dist)")
    s.add_argument("-v", "--verbose", action="store_true", help="stream full ufbt output")
    s.set_defaults(func=cmd_build)

    s = sub.add_parser("detect", help="identify the connected Flipper's firmware and API")
    s.add_argument("--port", default="auto")
    s.add_argument("--json", action="store_true", help="also dump all device_info keys")
    s.set_defaults(func=cmd_detect)

    s = sub.add_parser("launch", help="build, upload to /ext/apps/<category>/ and start the app")
    s.add_argument("app_dir", nargs="?", type=Path, default=Path("."))
    s.add_argument("--fw", default="auto", help="auto (detect from device) or a firmware name")
    s.add_argument("--port", default="auto")
    s.add_argument("--force", action="store_true", help="launch even if API majors differ")
    s.set_defaults(func=cmd_launch)

    s = sub.add_parser("inspect", help="show a .fap's API version and which firmwares will load it")
    s.add_argument("fap", type=Path)
    s.add_argument("--symbols", action="store_true", help="list imported firmware symbols")
    s.set_defaults(func=cmd_inspect)

    s = sub.add_parser("run", help="run any ufbt command with a given firmware SDK")
    s.add_argument("--fw", required=True)
    s.add_argument("ufbt_args", nargs=argparse.REMAINDER, help="arguments for ufbt, after --")
    s.set_defaults(func=cmd_run)

    args = p.parse_args()
    args.root = args.root.expanduser().resolve()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
