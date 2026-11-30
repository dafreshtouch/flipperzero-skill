#!/usr/bin/env python3
"""Drive a Flipper Zero over its USB serial (text) CLI. Needs Python 3.8+ and pyserial.

Works on official, Momentum and Unleashed firmware: it only relies on commands all
three share (`device_info`, `info device`, `storage ...`, `loader ...`). The file
transfer protocol mirrors the SDK's scripts/flipper/storage.py, i.e. what
`ufbt launch` itself does, so if ufbt can talk to the device, so can this.

Examples:
  flipper_serial.py ports
  flipper_serial.py info --json
  flipper_serial.py cmd "storage info /ext"
  flipper_serial.py cmd "log debug" --timeout 10     # streams; Ctrl+C sent after 10 s
  flipper_serial.py ls /ext/apps
  flipper_serial.py push build/my_app.fap /ext/apps/Tools/my_app.fap
  flipper_serial.py pull /ext/subghz/garage.sub ./garage.sub
  flipper_serial.py install-fap dist/my_app.fap --category GPIO --launch
  flipper_serial.py launch /ext/apps/GPIO/my_app.fap

Only one program may hold the port: close qFlipper, lab.flipper.net and terminals first.
Exit codes: 0 ok, 1 device/command error, 2 setup error (pyserial, port, usage).
"""
import argparse
import hashlib
import json
import os
import posixpath
import re
import sys
import time

FLIPPER_VID, FLIPPER_PID = 0x0483, 0x5740  # STM32 VCP ids; serial number is "flip_<name>"
PROMPT = b"\r\n>: "  # the shell always prints "\r\n" + ">: " after a command
EOL = b"\r\n"
CHUNK_SIZE = 8192  # same chunk size as flipper/storage.py
XFER_TIMEOUT = 60.0  # idle timeout while transferring (storage.py WRITE_CHUNK_TIMEOUT)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
REGIONS = {"0": "Unknown", "1": "EuRu", "2": "UsCaAu", "3": "Jp", "4": "World"}
CLI_ERRORS = (
    "could not find command",
    "this command cannot be run while an application is open",
    "failed to load external command",
    ": illegal option -- ",
)


class FlipperError(Exception):
    pass


class FlipperTimeout(FlipperError):
    pass


def need_pyserial():
    try:
        import serial  # noqa: F401
        import serial.tools.list_ports  # noqa: F401
    except ImportError:
        print("error: pyserial is not installed. Install it with:\n"
              "    python3 -m pip install pyserial", file=sys.stderr)
        sys.exit(2)
    return serial


def find_flippers(all_ports=False):
    """Ports that look like a Flipper: serial number 'flip_*', else VID:PID 0483:5740."""
    need_pyserial()
    from serial.tools import list_ports
    ports = list(list_ports.comports())
    if all_ports:
        return ports
    named = [p for p in ports if (p.serial_number or "").startswith("flip_")]
    # Some Windows setups do not report the serial number; fall back to VID:PID
    # (generic STM32 VCP ids, so other STM32 boards can match too).
    return named or [p for p in ports if p.vid == FLIPPER_VID and p.pid == FLIPPER_PID]


def resolve_port(port):
    if port:
        return port
    found = find_flippers()
    if len(found) == 1:
        return found[0].device
    if not found:
        raise FlipperError(
            "no Flipper serial port found (USB 0483:5740, serial 'flip_*'). Check the cable "
            "(data, not charge-only), that the Flipper is not in DFU mode or running a USB app "
            "(Bad USB/U2F/HID replace the serial port), or pass --port.")
    raise FlipperError("several Flippers connected (%s); pick one with --port"
                       % ", ".join(p.device for p in found))


def open_error_hint(port, exc):
    if "No such file" in str(exc) or "FileNotFoundError" in str(exc):
        return (f"cannot open {port}: it does not exist (unplugged, renamed after a reboot, "
                "or the Flipper is in DFU/USB-app mode). Run the 'ports' subcommand.")
    return (f"cannot open {port}: {exc}\n"
            "Only one program can hold the Flipper's serial port: close qFlipper, any "
            "lab.flipper.net browser tab, `ufbt cli`, screen/minicom/PuTTY, then retry. "
            "On Linux 'Permission denied' instead means missing access rights: add your user "
            "to the 'dialout' (Debian/Ubuntu) or 'uucp' (Arch) group, or install the "
            "Flipper udev rules, then log in again.")


def clean(raw):
    """Bytes from the CLI -> text: drop ANSI colour/cursor codes, normalise newlines."""
    text = ANSI_RE.sub("", raw.decode("utf-8", "replace"))
    return text.replace("\r\n", "\n").replace("\r", "")


def check_cli_text(text, what):
    # The line editor accepts printable ASCII only; '"' cannot be escaped in paths.
    bad = [c for c in text if not (" " <= c <= "~")]
    if bad:
        raise FlipperError(f"{what} contains characters the Flipper CLI cannot receive "
                           f"(printable ASCII only): {''.join(sorted(set(bad)))!r}")


class FlipperCLI:
    def __init__(self, port, debug=False):
        serial = need_pyserial()
        self.port_name = port
        self.debug = debug
        self.ser = serial.Serial()
        self.ser.port = port
        self.ser.baudrate = 230400  # ignored by USB CDC, any value works
        self.ser.timeout = 0.1
        self.ser.write_timeout = XFER_TIMEOUT
        self.ser.exclusive = True  # refuse to share the port with another pyserial user
        self.buf = bytearray()
        self.interrupted = False  # set when run() had to send Ctrl+C

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.ser.close()

    # ---- low level -------------------------------------------------------------------
    def open(self):
        import serial
        try:
            self.ser.open()  # asserts DTR -> the firmware starts a fresh shell session
        except (serial.SerialException, OSError, ValueError) as exc:
            raise FlipperError(open_error_hint(self.port_name, exc)) from None
        try:
            # Same handshake as flipper/storage.py: wait for the MOTD prompt, flush, then
            # run a command with known output so we are in sync with the shell.
            try:
                self.read_until(b">: ", 2.0)
            except FlipperTimeout:
                self.write(b"\r")  # session already running or MOTD missed: ask for a prompt
                self.read_until(b">: ", 3.0)
            self.ser.reset_input_buffer()
            self.buf.clear()
            self.write(b"device_info\r")
            self.read_until(b"hardware_model", 5.0)
            self.read_until(PROMPT, 5.0)
        except FlipperTimeout:
            self.ser.close()
            raise FlipperError(
                f"no CLI prompt on {self.port_name}. Another program may be using the port "
                "(qFlipper, lab.flipper.net), the device may be stuck in an RPC session "
                "(replug USB), or this is not a Flipper.") from None

    def write(self, data):
        import serial
        if self.debug:
            print(f"[tx] {bytes(data)[:200]!r}", file=sys.stderr)
        try:
            self.ser.write(data)
        except serial.SerialTimeoutException:
            raise FlipperError("write timed out: the Flipper stopped reading (SD card stall?)")

    def _fill(self):
        chunk = self.ser.read(max(1, self.ser.in_waiting))
        if chunk:
            if self.debug:
                print(f"[rx] {chunk[:200]!r}", file=sys.stderr)
            self.buf += chunk
        return bool(chunk)

    def read_until(self, token, timeout=10.0, idle=True):
        """Return bytes before `token` (consumed). With idle=True the timeout restarts
        whenever data arrives (a slow but alive transfer never times out)."""
        deadline = time.monotonic() + timeout
        while True:
            i = self.buf.find(token)
            if i >= 0:
                data = bytes(self.buf[:i])
                del self.buf[: i + len(token)]
                return data
            if self._fill():
                if idle:
                    deadline = time.monotonic() + timeout
            elif time.monotonic() > deadline:
                raise FlipperTimeout(f"timed out after {timeout:g}s waiting for {token!r}")

    def read_exact(self, n, timeout=XFER_TIMEOUT):
        deadline = time.monotonic() + timeout
        while len(self.buf) < n:
            if self._fill():
                deadline = time.monotonic() + timeout
            elif time.monotonic() > deadline:
                raise FlipperTimeout(f"timed out: got {len(self.buf)} of {n} bytes")
        data = bytes(self.buf[:n])
        del self.buf[:n]
        return data

    # ---- commands --------------------------------------------------------------------
    def run(self, command, timeout=10.0, interrupt=False):
        """Run one CLI command, return its output as text (without echo and prompt).
        interrupt=True: when `timeout` (absolute) expires, send Ctrl+C - needed for
        streaming commands such as `log`, `top`, `ir rx`, `subghz rx`."""
        check_cli_text(command, "command")
        self.write(command.encode("ascii") + b"\r")
        self.read_until(EOL, 5.0)  # the shell echoes our command line, then "\r\n"
        try:
            out = self.read_until(PROMPT, timeout, idle=not interrupt)
        except FlipperTimeout:
            if not interrupt:
                raise
            self.interrupted = True
            self.write(b"\x03")  # Ctrl+C (ETX) stops streaming commands
            out = self.read_until(PROMPT, 10.0)
        return clean(out)

    def storage(self, sub, path, extra="", timeout=10.0):
        check_cli_text(path, "path")
        if '"' in path:
            raise FlipperError('paths containing " cannot be passed to the CLI')
        out = self.run(f'storage {sub} "{path}"' + (f" {extra}" if extra else ""), timeout)
        for line in out.splitlines():
            if line.strip().startswith("Storage error:"):
                raise FlipperError(f"{path}: {line.strip()}")
        return out

    def stat(self, path):
        """('file', size) | ('dir', None) | ('storage', None) | None if missing."""
        try:
            line = self.storage("stat", path).strip()
        except FlipperError as exc:
            if "not exist" in str(exc) or "invalid name" in str(exc):
                return None
            raise
        if line.startswith("File, size:"):
            return ("file", int(re.sub(r"\D", "", line.split(":", 1)[1])))
        if line == "Directory":
            return ("dir", None)
        if line.startswith("Storage"):
            return ("storage", None)
        raise FlipperError(f"unexpected stat output for {path}: {line!r}")

    def list_dir(self, path):
        entries = []
        for line in self.storage("list", path).splitlines():
            line = line.strip()
            if not line or line == "Empty":
                continue
            kind, rest = line.split(" ", 1)
            if kind == "[D]":
                entries.append(("dir", rest, None))
            elif kind == "[F]":
                name, size = rest.rsplit(" ", 1)
                entries.append(("file", name, int(size.rstrip("b"))))
        return entries

    def mkdir(self, path, parents=False):
        path = path.rstrip("/")
        if not parents:
            self.storage("mkdir", path)
            return
        parts, missing = path.split("/"), []
        while len(parts) > 2 and self.stat("/".join(parts)) is None:
            missing.append(parts.pop())
        for name in reversed(missing):
            parts.append(name)
            self.storage("mkdir", "/".join(parts))

    def remove(self, path, recursive=False):
        if recursive:
            st = self.stat(path)
            if st and st[0] == "dir":
                for kind, name, _ in self.list_dir(path):
                    self.remove(posixpath.join(path, name), recursive=True)
        self.storage("remove", path)

    def md5(self, path):
        return self.storage("md5", path, timeout=XFER_TIMEOUT).strip().lower()

    def push(self, local, remote, verify=True, progress=False):
        size = os.path.getsize(local)
        check_cli_text(remote, "path")
        st = self.stat(remote)
        if st and st[0] != "file":
            raise FlipperError(f"{remote} is a directory")
        if st:
            self.storage("remove", remote)  # write_chunk appends, so start from scratch
        sent = 0
        with open(local, "rb") as f:
            while True:
                data = f.read(CHUNK_SIZE)
                if not data and sent:
                    break
                # an empty file is created by a single zero-length chunk
                self.write(f'storage write_chunk "{remote}" {len(data)}\r'.encode("ascii"))
                self.read_until(EOL, XFER_TIMEOUT)  # echo
                answer = self.read_until(EOL, XFER_TIMEOUT).strip()
                if answer != b"Ready":
                    rest = self.read_until(PROMPT, XFER_TIMEOUT)
                    msg = clean(answer + b"\n" + rest).strip()
                    raise FlipperError(f"write_chunk {remote}: {msg}")
                self.write(data)
                tail = clean(self.read_until(PROMPT, XFER_TIMEOUT)).strip()
                if tail:
                    raise FlipperError(f"write_chunk {remote}: {tail}")
                sent += len(data)
                if progress and sys.stderr.isatty():
                    print(f"\r  push {sent}/{size} B", end="", file=sys.stderr, flush=True)
                if not data:
                    break
        if progress and sys.stderr.isatty():
            print(file=sys.stderr)
        if verify:
            with open(local, "rb") as f:
                local_md5 = hashlib.md5(f.read()).hexdigest()
            if self.md5(remote) != local_md5:
                raise FlipperError(f"md5 mismatch after upload of {remote}")
        return sent

    def pull(self, remote, progress=False):
        check_cli_text(remote, "path")
        self.write(f'storage read_chunks "{remote}" {CHUNK_SIZE}\r'.encode("ascii"))
        self.read_until(EOL, 10.0)  # echo
        answer = self.read_until(EOL, 10.0).strip()
        if not answer.startswith(b"Size: "):
            rest = self.read_until(PROMPT, 10.0)
            raise FlipperError(f"{remote}: {clean(answer + b' ' + rest).strip()}")
        size = int(answer.split(b": ")[1])
        data = bytearray()
        while len(data) < size:
            self.read_until(b"Ready?\r\n", XFER_TIMEOUT)
            self.write(b"y")  # any byte releases the next chunk
            data += self.read_exact(min(CHUNK_SIZE, size - len(data)))
            if progress and sys.stderr.isatty():
                print(f"\r  pull {len(data)}/{size} B", end="", file=sys.stderr, flush=True)
        if progress and sys.stderr.isatty():
            print(file=sys.stderr)
        self.read_until(PROMPT, XFER_TIMEOUT)
        return bytes(data)

    def close_app(self):
        """Like runfap.py: ask the running app to exit until none is left."""
        for _ in range(10):
            out = self.run("loader close").strip()
            if "was closed" in out:
                time.sleep(0.2)
                continue
            if out.startswith("No application"):
                return
            raise FlipperError(f"loader close: {out} (exit it on the device with Back)")
        raise FlipperError("the running app did not exit")

    def launch(self, target, app_args=None):
        check_cli_text(target, "app")
        self.close_app()
        cmd = f'loader open "{target}"' + (f" {app_args}" if app_args else "")
        out = self.run(cmd).strip()
        if out:  # success prints nothing; errors print one line
            raise FlipperError(f"loader open: {out}")

    def device_info(self):
        info = parse_kv(self.run("info device"))
        if "firmware.version" not in info:  # older firmware: legacy underscore keys
            info = parse_kv(self.run("device_info"))
        return info


def parse_kv(text):
    """'key<spaces>: value' lines -> dict (keys as printed: dots or underscores)."""
    info = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() and " " not in key.strip():
            info[key.strip()] = value.strip()
    return info


def summarize(info):
    def get(*keys):
        return next((info[k] for k in keys if k in info), None)

    major = get("firmware.api.major", "firmware_api_major")
    minor = get("firmware.api.minor", "firmware_api_minor")
    region = get("hardware.region.builtin", "hardware_region")
    return {
        "fork": get("firmware.origin.fork", "firmware_origin_fork"),
        "version": get("firmware.version", "firmware_version"),
        "branch": get("firmware.branch.name", "firmware_branch"),
        "commit": get("firmware.commit.hash", "firmware_commit"),
        "build_date": get("firmware.build.date", "firmware_build_date"),
        "git_origin": get("firmware.origin.git", "firmware_origin_git"),
        "api": f"{major}.{minor}" if major is not None else None,
        "hardware_region": region,
        "hardware_region_name": REGIONS.get(region or "", "?"),
        "region_provisioned": get("hardware.region.provisioned", "hardware_region_provisioned"),
        "name": get("hardware.name", "hardware_name"),
        "model": get("hardware.model", "hardware_model"),
    }


# ---- subcommands ---------------------------------------------------------------------
def do_ports(args):
    found = find_flippers(all_ports=args.all)
    if not found:
        print("no Flipper serial ports found" + ("" if args.all else " (try --all)"))
        return 1
    for p in found:
        ids = f"{p.vid:04X}:{p.pid:04X}" if p.vid is not None else "----:----"
        print(f"{p.device}\t{ids}\tserial={p.serial_number or '-'}\t{p.description or ''}")
    return 0


def do_info(args, cli):
    info = cli.device_info()
    s = summarize(info)
    if args.json:
        print(json.dumps({"summary": s, "raw": info} if args.all else s, indent=2))
        return 0
    print(f"Firmware : {s['fork']} {s['version']}  (branch {s['branch']}, commit {s['commit']}, "
          f"built {s['build_date']})")
    print(f"API      : {s['api']}  (a .fap must be built against this firmware's API major)")
    print(f"Device   : {s['model']} '{s['name']}', hardware region {s['hardware_region']} "
          f"({s['hardware_region_name']}), provisioned region {s['region_provisioned']}")
    print(f"Source   : {s['git_origin']}")
    if args.all:
        for k, v in info.items():
            print(f"  {k} = {v}")
    return 0


def do_cmd(args, cli):
    out = cli.run(args.command, timeout=args.timeout, interrupt=True)
    if args.raw:
        print(out, end="" if out.endswith("\n") else "\n")
    else:
        print(out.rstrip("\n"))
    if cli.interrupted:
        print(f"(no prompt within {args.timeout:g}s: sent Ctrl+C)", file=sys.stderr)
    return 1 if any(e in out for e in CLI_ERRORS) else 0


def do_ls(args, cli):
    entries = cli.list_dir(args.path)
    for kind, name, size in entries:
        print(f"{name}/" if kind == "dir" else f"{name}\t{size}")
    if not entries:
        print("(empty)", file=sys.stderr)
    return 0


def do_push(args, cli):
    remote = args.remote
    if remote.endswith("/"):
        remote += os.path.basename(args.local)
    if args.parents:
        cli.mkdir(posixpath.dirname(remote), parents=True)
    n = cli.push(args.local, remote, verify=not args.no_verify, progress=True)
    print(f"{args.local} -> {remote} ({n} bytes{', md5 ok' if not args.no_verify else ''})")
    return 0


def do_pull(args, cli):
    local = args.local or posixpath.basename(args.remote)
    if os.path.isdir(local):
        local = os.path.join(local, posixpath.basename(args.remote))
    data = cli.pull(args.remote, progress=True)
    with open(local, "wb") as f:
        f.write(data)
    print(f"{args.remote} -> {local} ({len(data)} bytes)")
    return 0


def do_mkdir(args, cli):
    cli.mkdir(args.path, parents=args.parents)
    return 0


def do_rm(args, cli):
    cli.remove(args.path, recursive=args.recursive)
    return 0


def do_install_fap(args, cli):
    if not args.fap.endswith(".fap"):
        print(f"warning: {args.fap} does not end in .fap", file=sys.stderr)
    target_dir = f"/ext/apps/{args.category}"
    remote = f"{target_dir}/{os.path.basename(args.fap)}"
    cli.mkdir(target_dir, parents=True)
    n = cli.push(args.fap, remote, verify=True, progress=True)
    print(f"installed {remote} ({n} bytes, md5 ok)")
    if args.launch:
        cli.launch(remote)
        print(f"launched {remote}")
    return 0


def do_launch(args, cli):
    cli.launch(args.target, args.args)
    print(f"launched {args.target}")
    return 0


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--port", default=argparse.SUPPRESS,
                        help="serial port (default: auto-detect a single Flipper; env FLIPPER_PORT)")
    common.add_argument("--debug", action="store_true", default=argparse.SUPPRESS,
                        help="print raw serial traffic to stderr")
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0], epilog="Run '<subcommand> --help' for details.",
        parents=[common], formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="sub", metavar="SUBCOMMAND")
    sub.required = True

    def add(name, func, help_text, needs_device=True):
        p = sub.add_parser(name, parents=[common], help=help_text, description=help_text)
        p.set_defaults(func=func, needs_device=needs_device)
        return p

    p = add("ports", do_ports, "list serial ports that look like a Flipper", needs_device=False)
    p.add_argument("--all", action="store_true", help="list every serial port")
    p = add("info", do_info, "firmware fork/version, API major.minor and region (`info device`)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--all", action="store_true", help="also print every raw key")
    p = add("cmd", do_cmd, "run one CLI command and print its output up to the next prompt")
    p.add_argument("command", help='full command line, e.g. "storage info /ext"')
    p.add_argument("--timeout", type=float, default=10.0,
                   help="seconds to wait for the prompt; then Ctrl+C is sent (default 10)")
    p.add_argument("--raw", action="store_true", help="do not strip trailing newlines")
    p = add("ls", do_ls, "list a directory (dirs end in '/', files show size in bytes)")
    p.add_argument("path", nargs="?", default="/ext", help="Flipper path (default /ext)")
    p = add("push", do_push, "upload a file (storage write_chunk), verified by md5")
    p.add_argument("local", help="local file")
    p.add_argument("remote", help="Flipper path; trailing '/' keeps the local file name")
    p.add_argument("-p", "--parents", action="store_true", help="create missing parent dirs")
    p.add_argument("--no-verify", action="store_true", help="skip the md5 comparison")
    p = add("pull", do_pull, "download a file (storage read_chunks)")
    p.add_argument("remote", help="Flipper path")
    p.add_argument("local", nargs="?", help="local file or directory (default: ./<name>)")
    p = add("mkdir", do_mkdir, "create a directory")
    p.add_argument("path")
    p.add_argument("-p", "--parents", action="store_true", help="create parents, no error if it exists")
    p = add("rm", do_rm, "remove a file or empty directory")
    p.add_argument("path")
    p.add_argument("-r", "--recursive", action="store_true", help="remove a directory tree")
    p = add("install-fap", do_install_fap, "copy a .fap to /ext/apps/<Category>/ and optionally start it")
    p.add_argument("fap", help="local .fap file (ufbt puts it in dist/)")
    p.add_argument("--category", default="Tools",
                   help="apps sub-folder = fap_category from application.fam (default Tools)")
    p.add_argument("--launch", action="store_true", help="close the running app and start this one")
    p = add("launch", do_launch, "start an app: .fap path or built-in app name (loader open)")
    p.add_argument("target", help='e.g. /ext/apps/Tools/my_app.fap or "Infrared"')
    p.add_argument("args", nargs="?", help="optional argument string passed to the app")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    port = getattr(args, "port", None) or os.environ.get("FLIPPER_PORT")
    try:
        if not args.needs_device:
            return args.func(args)
        need_pyserial()
        with FlipperCLI(resolve_port(port), debug=getattr(args, "debug", False)) as cli:
            return args.func(args, cli)
    except OSError as exc:  # local file problems
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except FlipperError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2 if "cannot open" in str(exc) or "serial port" in str(exc) else 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
