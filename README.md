# flipper-zero skill for Claude

A [Claude Agent Skill](https://docs.claude.com/en/docs/agents-and-tools/agent-skills/overview) that makes Claude
good at Flipper Zero work:

- **App development** (`.fap`, C, [ufbt](https://pypi.org/project/ufbt/)): project templates, GUI, Furi, storage,
  GPIO/UART/I2C/SPI, debugging.
- **Official, Momentum and Unleashed firmware**: build one app for each firmware, install the right build,
  understand `ApiTooOld` / `ApiTooNew` / `MissingImports`.
- **Device files**: infrared `.ir`, Sub-GHz `.sub`, NFC `.nfc`, LF RFID `.rfid`, iButton `.ibtn`, BadUSB scripts,
  with a validator.
- **Driving the device**: USB serial CLI, file transfer, JavaScript apps.

Content is checked against the official firmware sources and the Official 1.5.1 (API 88.2),
Momentum mntm-012 (API 87.1) and Unleashed unlshd-095 (API 88.26) SDKs. Code templates and examples were compiled
against those SDKs.

## Layout

```
flipper-zero/
├── SKILL.md                  entry point: routing table and core rules
├── references/               loaded on demand (build, firmware variants, GUI, Furi, storage,
│                             hardware, file formats, BadUSB, CLI, JavaScript, troubleshooting)
├── scripts/
│   ├── fzbuild.py            per-firmware SDKs, multi-firmware build, detect, launch, inspect .fap
│   ├── new_app.py            new project from a template
│   ├── flipper_serial.py     serial CLI client (info, ls, push, pull, install-fap, launch)
│   └── validate_flipper_file.py   lint .ir/.sub/.nfc/.rfid/.ibtn and BadUSB files
├── assets/templates/         viewport and scenes app templates (+ multi-firmware GitHub workflow)
└── evals/                    test cases (claude plugin eval format)
```

## Install

**Claude Code**: copy or symlink the `flipper-zero/` folder into `~/.claude/skills/` (all projects) or
`<project>/.claude/skills/` (one project):

```bash
git clone https://github.com/dafreshtouch/flipperzero-skill.git
mkdir -p ~/.claude/skills && ln -s "$PWD/flipperzero-skill/flipper-zero" ~/.claude/skills/flipper-zero
```

**claude.ai**: zip the `flipper-zero/` folder (or use a released `flipper-zero.skill` file) and upload it under
Settings → Capabilities → Skills.

The scripts need Python 3.9+, `pip install ufbt` for building and `pip install pyserial` for talking to the device.

## Multi-firmware quick start

```bash
python3 flipper-zero/scripts/new_app.py "My App" --template scenes
cd my_app
python3 ../flipper-zero/scripts/fzbuild.py setup     # Official + Momentum + Unleashed SDKs, shared toolchain
python3 ../flipper-zero/scripts/fzbuild.py build     # dist/official|momentum|unleashed/my_app.fap
python3 ../flipper-zero/scripts/fzbuild.py launch    # detects the connected Flipper's firmware, installs the matching build
```

## En bref (français)

Skill Claude pour le Flipper Zero : développement d'apps `.fap` en C avec ufbt, compilation et installation sur
les firmwares officiel, Momentum et Unleashed (`fzbuild.py`), création de fichiers (.ir, .sub, .nfc, .rfid,
.ibtn, BadUSB), pilotage par le CLI série et apps JavaScript. Le skill est rédigé en anglais, mais Claude répond
dans la langue de l'utilisateur.

## Responsible use

The skill helps with your own devices, learning, app development and authorized testing, and declines to help
attack other people's systems (cloning credentials you don't own, defeating rolling codes, jamming, malicious
BadUSB payloads). Radio transmission rules depend on your country.
