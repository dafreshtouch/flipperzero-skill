#!/usr/bin/env python3
"""Create a new Flipper Zero app project from one of the skill's templates.

Templates (in ../assets/templates/), both compile unchanged on Official, Momentum and Unleashed:
  viewport  one full-screen canvas + input loop (games, gauges, custom drawing)
  scenes    ViewDispatcher + SceneManager: menu, settings saved to SD, about screen

Example:
  new_app.py "Pin Monitor" --template viewport --category GPIO --author "Ada"
  -> ./pin_monitor/ with application.fam, pin_monitor.c, icon.png, images/, .github/workflows/
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "assets" / "templates"
# Folders under /ext/apps/ used by the official firmware's Apps menu.
KNOWN_CATEGORIES = {
    "Bluetooth", "Examples", "Games", "GPIO", "iButton", "Infrared", "Media",
    "NFC", "RFID", "Sub-GHz", "Tools", "USB",
}
TEXT_SUFFIXES = {".c", ".h", ".fam", ".md", ".yml", ".yaml", ".txt", ".js", ".json"}


def to_appid(text: str) -> str:
    appid = re.sub(r"[^a-z0-9]+", "_", text.strip().lower()).strip("_")
    if not appid or not appid[0].isalpha():
        appid = "app_" + appid
    return appid


def to_camel(appid: str) -> str:
    return "".join(part.capitalize() for part in appid.split("_") if part)


def set_fam_field(fam: str, field: str, value: str) -> str:
    pattern = re.compile(rf'^(\s*{field}=)"[^"]*"', re.M)
    if not pattern.search(fam):
        raise SystemExit(f"template application.fam has no {field}= line")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return pattern.sub(lambda m: f'{m.group(1)}"{escaped}"', fam, count=1)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name", help='display name ("Pin Monitor") or appid (pin_monitor)')
    p.add_argument("--template", "-t", default="scenes", choices=sorted(d.name for d in TEMPLATES_DIR.iterdir() if d.is_dir()))
    p.add_argument("--appid", help="override the derived appid (lowercase, digits, underscores)")
    p.add_argument("--category", default="Tools", help="fap_category = folder under /ext/apps/ (default: Tools)")
    p.add_argument("--author", default="Your Name")
    p.add_argument("--description", help="fap_description")
    p.add_argument("--weburl", help="fap_weburl")
    p.add_argument("--dir", type=Path, default=Path("."), help="parent directory (default: .)")
    p.add_argument("--no-workflow", action="store_true", help="skip the GitHub Actions workflow")
    args = p.parse_args()

    appid = args.appid or to_appid(args.name)
    if not re.fullmatch(r"[a-z][a-z0-9_]*", appid):
        p.error(f"invalid appid '{appid}': use lowercase letters, digits and underscores")
    display = args.name if args.name != appid else appid.replace("_", " ").title()
    camel, upper = to_camel(appid), appid.upper()

    warnings = []
    if len(display) > 31:
        warnings.append(f"name is {len(display)} chars; the .fap manifest stores at most 31")
    if args.category not in KNOWN_CATEGORIES:
        warnings.append(f"category '{args.category}' is not a stock Apps-menu folder ({', '.join(sorted(KNOWN_CATEGORIES))})")

    src = TEMPLATES_DIR / args.template
    dest = (args.dir / appid).resolve()
    if dest.exists():
        print(f"error: {dest} already exists", file=sys.stderr)
        return 1

    replacements = [  # longest/most specific first
        ("APP_TEMPLATE", upper),
        ("AppTemplate", camel),
        ("app_template", appid),
        ("App Template", display),
    ]

    def substitute(text: str) -> str:
        for old, new in replacements:
            text = text.replace(old, new)
        return text

    ignore = shutil.ignore_patterns(".github") if args.no_workflow else None
    shutil.copytree(src, dest, ignore=ignore)
    for path in sorted(dest.rglob("*"), key=lambda x: len(x.parts), reverse=True):
        if path.is_file() and (path.suffix in TEXT_SUFFIXES):
            path.write_text(substitute(path.read_text()))
        if "app_template" in path.name:
            path.rename(path.with_name(path.name.replace("app_template", appid)))

    fam_path = dest / "application.fam"
    fam = fam_path.read_text()
    fam = set_fam_field(fam, "fap_category", args.category)
    fam = set_fam_field(fam, "fap_author", args.author)
    if args.description:
        fam = set_fam_field(fam, "fap_description", args.description)
    fam = set_fam_field(fam, "fap_weburl", args.weburl or f"https://github.com/you/{appid}")
    fam_path.write_text(fam)

    print(f"Created {dest} from the '{args.template}' template")
    print(f"  appid={appid}  name={display!r}  entry point={appid}_main  installs to /ext/apps/{args.category}/{appid}.fap")
    for w in warnings:
        print(f"  warning: {w}")
    print("Next steps:")
    print(f"  cd {dest}")
    print("  ufbt                                  # build for the SDK ufbt currently uses")
    print(f"  python3 {Path(__file__).resolve().parent / 'fzbuild.py'} build   # build for Official, Momentum and Unleashed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
