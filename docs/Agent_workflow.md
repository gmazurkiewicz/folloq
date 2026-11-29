# Working on folloq with an AI agent

How an AI agent (Claude) writes code for this app, runs it on the UNO Q, reads logs and debugs. Status: SSH, deploy, start and logs are **verified** (2026-11-27). Other parts are still a plan unless marked **verified**.

## 1. Board architecture (what the agent has to keep in mind)

| Side | Chip | Runs | Code here |
|---|---|---|---|
| MPU | Qualcomm QRB2210 | Debian Linux, Docker, `arduino-app-cli`, App Lab | `python/main.py`, bricks (`app.yaml`), `assets/` |
| MCU | STM32U585 (Cortex-M33) | Arduino core on Zephyr OS | `sketch/sketch.ino` |
| Link | Bridge (RPC, `Arduino_RouterBridge`) | `Bridge.provide()` on the MCU, `Bridge.call()` in Python | |

A bug can be in three places: the Python side, the sketch, or the Bridge between them. Check which side fails before changing code.

## 2. Access to the board

Three ways into the Linux shell:

| Method | Command | Notes |
|---|---|---|
| SSH over Wi-Fi | `ssh arduino@<board-name>.local` | User is always `arduino`. Preferred for the agent. Set up key-based login so no password prompt blocks it. |
| ADB over USB-C | `adb shell` | No network needed and no password. Fallback when Wi-Fi is down. Needs a data cable. |
| App Lab terminal | built in | For manual use only. |

Key setup (once, on the PC):

```sh
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519_unoq
ssh-copy-id -i ~/.ssh/id_ed25519_unoq.pub arduino@<board-name>.local   # or paste into ~/.ssh/authorized_keys on the board
# ~/.ssh/config
Host unoq
    HostName <board-name>.local
    User arduino
    IdentityFile ~/.ssh/id_ed25519_unoq
```

Board: hostname `greguino` (mDNS `greguino.local`, LAN `greguino.home`). Development PC: Ubuntu laptop, checkout in `~/workspace/folloq`, SSH alias `unoq` (key `~/.ssh/id_ed25519_unoq`). **Verified.**

Installed (2026-11-27): Debian 13, OpenSSH 10.0, `arduino-app-cli` 0.14.1, core `arduino:zephyr` 1.1.0, `Arduino_RouterBridge` 0.4.4.

## 3. Deploy and run loop

Single source of truth is the git checkout on the PC (`~/workspace/folloq`). The board copy (`/home/arduino/ArduinoApps/folloq`) is a deploy target only. It also holds its own old `.git` and a `.skills/` folder written by App Lab; the deploy leaves both alone.

Reason: App Lab refreshes the app from the board and overwrote local `main.py` and `sketch.ino` after adding a brick (see README, Learnings).

```sh
# 1. copy the app to the board; the excludes keep the board's own .git, App Lab's .skills and the build cache,
#    and leave out the desktop uv environment (.venv, about 1.7 GB) and the CAD exports
rsync -av --delete --exclude .git --exclude .cache --exclude .skills --exclude __pycache__ --exclude runs --exclude .venv --exclude cad/out ./ unoq:/home/arduino/ArduinoApps/folloq/
# 2. (re)start it
ssh unoq 'arduino-app-cli app stop ~/ArduinoApps/folloq; arduino-app-cli app start ~/ArduinoApps/folloq'   # app ps shows status
# 3. read logs (section 4)
# 4. fix, commit, repeat
```

`arduino-app-cli app start` compiles and flashes the sketch and starts the Python container. **Verified:** a start takes about 90 s (compile, OpenOCD flash over SWD, container start). The MCU answered the Bridge about 8 s after the container started. **Don't rely on `app restart`** (0.14.1): twice on 2026-11-27 it stopped the container and then did not start it, once silently and once with `[ERROR] app "folloq" is running`. Explicit `app stop` then `app start` works. Check `arduino-app-cli app ps` afterwards. rsync 3.5.0 is installed on the board (**verified**); run with `-n` first to see what would change or be deleted.

## 4. Where the logs are

| Log | How to read it | Status |
|---|---|---|
| App start-up (sketch compile, flash, Python deploy) | output of `arduino-app-cli app start` | works |
| Python (`logger.info` in `main.py`) | `ssh unoq 'arduino-app-cli app logs ~/ArduinoApps/folloq --tail 100'` or `ssh unoq 'docker logs --timestamps folloq-main-1'` | **verified** |
| MCU (`mcuLog()` in the sketch) | forwarded over the Bridge, `[MCU] ...` lines (logger `folloq.mcu`) in the Python container log | **verified**, see section 5 |
| System (Docker, `arduino-app-cli` service, SSH) | `journalctl -u <service>`, `journalctl -b` | standard Debian |

## 5. MCU logs without the App Lab Serial Monitor

**Implemented (option 1, polling variant), verified on the board 2026-11-27:** boot lines buffered before Python started polling arrived intact, `[SENS]` arrives every 1 s, `/cal/reset` shows up as `[MCU] [CAL] reset` within one poll. The sketch writes log lines with `mcuLog()` into a ring buffer guarded by a `k_mutex` (the Bridge library uses `k_mutex` itself, so it is available to sketches). Python calls `get_logs` after every `get_state` (up to 5 calls per pass) and logs each line as `[MCU] ...`. Polling was chosen over `Bridge.notify` because `Bridge.call` from Python is already proven on this board and the Python side of `notify` is not confirmed. Serial Monitor output is off by default (`LOG_TO_MONITOR`). See README, Logs.

Background: the sketch's debug output (`[BOOT]`, `[SENS]`, `[FOLLOW] line lost`, `[WDG]`, `[TEST]`) is visible only in the App Lab Serial Monitor. An agent working over SSH can't read it, and neither can a script that records a test run. Community reports say `arduino-cli monitor` with the `arduino:zephyr` core answers "no monitor available".

Options, in order of preference:

1. **Forward MCU log lines over the Bridge.** Add a small `mcuLog()` helper in the sketch that both prints to `Monitor` and sends the line to Python (for example `Bridge.notify("mcu_log", line)`, or a queued buffer that Python drains with a `get_logs` call next to `get_state`). Python writes it with `logger.info("[MCU] ...")`, so it ends up in the container log and optionally in a file. Keep lines short (each reply char costs about 0.1 ms; size limits measured in README, Learnings). Rate-limit the `[SENS]` line.
2. **Find how App Lab reads `Monitor`.** App Lab gets the stream from the board somehow (likely through the router / `arduino-app-cli`). If there is a socket or API for it, read it directly over SSH. To investigate on the board: `arduino-app-cli --help`, running services (`systemctl list-units | grep -i arduino`), open sockets (`ss -lx`, `ss -ltn`).
3. **Hardware UART to a USB-serial adapter** on D0/D1 (3.3 V adapter). Fully independent of Linux, useful when the MPU side is down. On the AlphaBot, D0/D1 are shared with the Bluetooth header and the UART switch to the Pi header, so turn the switch off and leave Bluetooth unfitted. Needs a check of which Zephyr serial object maps to D0/D1 on the UNO Q.

Also keep from the README: call `Monitor.begin()` before any `Monitor.print`, printing earlier hung the MCU.

## 6. Data-driven PID tuning

Goal: tune the gains and speed from recorded runs instead of guessing.

1. **Done (verified 2026-11-28):** runtime gains over `set_tuning` / `/tuning`, no reflash.
2. **Done (verified 2026-11-28):** 50 Hz telemetry to a CSV per run in `runs/` (see README, Run recording). `--exclude runs` in the rsync command keeps `--delete` from removing them.
3. Pull runs with `scp unoq:ArduinoApps/folloq/runs/*.csv /tmp/...`, look at oscillation, overshoot and line-lost events, propose the next gains.
4. Automatic tuning (Twiddle trial runner): see `TODO.md`.

## 7. Things to watch

- **Hardware calls inside Bridge handlers.** `stop_all`, `follow_start`, `test_start` and `manual_drive` call `motorsStop()` (`digitalWrite` / `analogWrite`) from the Bridge RPC thread. It passes the hardware tests so far. One community source warns that hardware APIs inside `Bridge.provide()` handlers can fail because they run in a background thread. If STOP is ever late or ignored, change the handlers to only set a flag and let `loop()` touch the pins.
- MCU can take 30-60 s to answer after a restart; "no data from MCU" in that window is normal.
- The ecosystem moves fast (App Lab 0.7 added Custom Bricks). Installed versions are listed in section 2; update them after a board update.

## 8. What the agent needs from the user

- The `alphabot/` folder referenced by the docs (schematic, user manual, `AlphaBot_Config.h`), copied into this repo or a connected folder.
- For new modules: exact part, datasheet link, and which header / jumper it uses.

## 9. Knowledge sources

| Source | Use |
|---|---|
| docs.arduino.cc: UNO Q user manual, datasheet ABX00162, full pinout | Hardware facts |
| docs.arduino.cc/software/app-lab: App Lab docs, "Arduino App CLI" tutorial, Bridge API reference | App structure, CLI, Bridge |
| `github.com/arduino/arduino-app-cli` | CLI source and behaviour |
| Example apps installed on the board | Reference for `app.yaml`, `sketch.yaml`, Bridge use, bricks |
| forum.arduino.cc, UNO Q category | Real problems and workarounds |
| Community knowledge bases for LLM agents (e.g. `CWTI-Ltd/arduino_uno_q_knowledge_base_and_playground`, `mpous/ai-skills` `arduino-unoq-applab`) | Unofficial; check against official docs |
| This repo: README Learnings, `docs/` | Project-specific facts verified on the robot. Add new learnings there. |
