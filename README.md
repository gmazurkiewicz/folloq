# 🛼 folloq

UNO Q on the Waveshare AlphaBot: line follower plus hardware test.
https://www.waveshare.com/wiki/AlphaBot

## Functionality

- **Line follower** runs by default at boot.
- **Motor test** starts on demand from the web GUI.
- **Manual drive** sets each wheel's speed and direction from the web GUI.
- **Wheel encoders** count slots on both wheels (D2 left, D3 right) and show edges, rate and rpm.
- **Web GUI** at `http://<board-ip>:7000`.

### Architecture

| Part | File | Role |
|---|---|---|
| MCU sketch | `sketch/sketch.ino` | TLC1543 read, line algorithm, motors, test, manual drive, watchdog, log buffer |
| Python | `python/main.py` | Polls MCU over Bridge, forwards MCU log, serves REST API |
| Web page | `assets/index.html` | Visualization and controls |

### Line follower

- Line is dark: low sensor value = on the line.
- Each sensor is scaled 0..1 from its own min/max.
  - Fallback limits until calibrated: 250 (line), 900 (floor).
- Position = strength-weighted average, -2 (IR1, left) to +2 (IR5, right).
- PID steering: `steer = kp*e + ki*∫e dt + kd*de/dt`, `wheel = base * (1 ± steer)`, `e` = position.
  - Defaults kp 0.30, ki 0, kd 0.012 s (the old 0.60 per 20 ms sample). Integral clamped to ±2 and reset when the line is lost or gains change; no derivative kick on the first tick.
  - Gains change at runtime (`/tuning`, Tuning card in the GUI), also while following. The speed slider also applies live.
- Line lost: spin toward the last side for 2 s, then stop.
- Never seen a line since boot: stays still.
- Default speed 35%; set 10-80%, or up to 100% with Boost.

### Run recording

- 50 Hz telemetry (one sample per control tick) from the MCU, drained over the Bridge in batches and written by Python to a CSV per run in `runs/` on the board (`~/ArduinoApps/folloq/runs`, the container's `/app/runs`).
- Columns: `t_ms, mode, pos, found, cmd_l, cmd_r, enc_l, enc_r, n1..n5`. Header comment lines hold gains, speed, Boost, PWM cap and battery. The file name holds the time, reason and gains.
- Every follower run started from the page or `/follow/start` is recorded (switch off with "Record every follower run"). It stops when the mode changes, 3 s after the robot stopped without a line, or after 10 min.
- Manual recordings: Start / Stop recording in the GUI (`/rec/start`, `/rec/stop`), any mode.
- Download from the GUI list, or `scp unoq:ArduinoApps/folloq/runs/*.csv .`
- Measured: 499 samples in 10 s, 19–22 ms apart, none dropped. Samples are about 40 chars, about 2 kB/s on the Bridge.

### Motor test

- 10 steps, 1.5 s each, 0.5 s pause between:
  - single wheels fwd/back
  - both fwd/back
  - spins
  - ramp
  - 100% step (Boost only)
- Operator watches the wheels (no encoders).
- Lift the robot first.
- Ends in idle.

### Manual drive

- Left and right sliders, -80..+80% (negative = backward); -100..+100% with Boost.
- Link checkbox keeps both wheels equal; presets: both fwd/rev, spin left/right, zero.
- The page re-sends the command every 400 ms. The MCU stops if none arrives for 1 s.
- Only the first command after Start (`start=1`) may enter manual mode. Keepalives (`start=0`) are refused with `stopped` once the robot has left manual mode, so STOP (from any page) and the timeout are final; the page then ends its manual loop.
- The page stops manual drive when its tab is hidden (browsers throttle timers in background tabs to 1 s or slower).
- Lift the robot first.

### Wheel encoders

- One photo-interrupter per wheel, 20 slots per revolution, no direction (counts only go up).
- The sketch counts rising edges by interrupt, with a 1 ms glitch filter, and computes edges per second over 200 ms.
- `get_state` reports counts, rates and current pin levels; the web GUI also shows rpm. `[ENC]` log lines appear when counts change.
- **D3 (right) is not 5 V tolerant.** Run the right speed module from 3.3 V before closing the D3 jumper; see `docs/UNO_Q_on_AlphaBot_compatibility.md`, Fix for D3.

### Safety

- Power cap 80% (PWM 204); 100% only via Boost.
- Motors off if Python stops polling for 2 s.
- Manual drive stops 1 s after the last command.
- STOP button sets idle.
- Motor pins low at boot.

### Web GUI

- Responsive grid that uses the whole screen: 3 columns from 1400 px (log at full height on the right), 2 columns from 900 px (log below), 1 column on phones.
- Sticky header with connection, mode, battery, motor outputs and the STOP button, so STOP is always on screen.
- Live view: five sensor circles, raw values, strength bars, line marker, position pointer; wheel encoder table.
- Controls: speed, Boost, Start follower, Start motor test, manual wheel sliders, Reset calibration, Reset encoder counts.
- Log panel: firmware (`MCU`), Python app (`APP`) and page events (`WEB`) in one view, polled from `/logs` every 1 s. Filters per source, `[SENS]` hidden by default, auto-scroll, clear. Warnings (`[WDG]`, line lost, timeouts, LOW) are orange, errors red.

### REST API

| Endpoint | Method | Purpose |
|---|---|---|
| `/state` | GET | Latest state (JSON) |
| `/logs?since=0&limit=300` | GET | Log lines (app and MCU) with id > `since`, newest `limit`; the last 1000 are kept in memory |
| `/settings?speed=40&boost=false` | GET | Set speed and boost |
| `/manual?left=-50&right=50&start=1` | GET | Manual drive, signed % per wheel. `start=1` enters manual mode; keepalives use `start=0` (refresh at least every 1 s) and return `stopped` once manual mode has ended |
| `/follow/start` | POST | Start follower |
| `/test/start` | POST | Start motor test |
| `/stop` | POST | Idle |
| `/cal/reset` | POST | Reset calibration |
| `/enc/reset` | POST | Reset encoder counts |
| `/tuning?kp=0.3&ki=0&kd=0.012` | GET | Set gains (empty = keep), applies at once; returns the applied values |
| `/rec/start`, `/rec/stop` | POST | Start / stop a recording |
| `/rec/auto?on=1` | GET | Record every follower run (default on) |
| `/runs`, `/runs/get?name=<file>` | GET | List recordings / get one CSV as text |
| `/debug/probe?n=200&direction=reply` | GET | Diagnostics: time one Bridge round trip with an n-char reply (`reply`, MCU to Python) or argument (`request`, Python to MCU) |

### Bridge (MCU)

`get_state`, `get_logs`, `get_samples`, `telemetry(on)`, `set_tuning(kp_e4, ki_e4, kd_e4, speed)`, `get_tuning`, `enc_reset`, `follow_start(speed, boost)`, `test_start(boost)`, `manual_drive(left, right, boost, start)`, `stop_all`, `cal_reset`.

### Logs

- The sketch logs with `mcuLog()` (printf style, integers only) into a 2 KB ring buffer.
- Python drains it with `get_logs` after each `get_state` and writes each line as `[MCU] ...` to the container log (`docker logs`, App Lab console). The same lines (plus the app's own `folloq` log) are kept in memory for the web log panel (`/logs`).
- `get_logs` returns whole lines, at most 100 chars per reply; lines over 96 chars are truncated.
- If Python stops draining, new lines are dropped and a `[LOG] dropped N lines` line follows once it resumes.
- `[SENS]` (sensors, position, motors, battery, mode) comes every 1 s.
- Set `LOG_TO_MONITOR` to 1 in the sketch to also print to the App Lab Serial Monitor.

## Pins (sketch)

| Function | Pin |
|---|---|
| Right motor ENA / IN1 / IN2 | D5 / A0 / A1 (forward = IN2 high) |
| Left motor ENB / IN3 / IN4 | D6 / A2 / A3 (forward = IN3 high) |
| TLC1543 CS / CLK / ADDR / DOUT | D10 / D13 / D12 / D11 |
| Line sensors IR1-IR5 | TLC1543 ch 0-4 |
| Battery | TLC1543 ch 10, 2:1 divider |
| Encoders left / right (CNTL / CNTR) | D2 / D3 (D3 needs the module on 3.3 V) |

## Desktop tools (uv)

`pyproject.toml` in the repo root describes a Python environment for the desktop tools (CadQuery, matplotlib). It is not used on the board. Install [uv](https://docs.astral.sh/uv/), then:

```sh
uv sync                        # creates .venv with Python 3.12 and the packages from uv.lock
uv run cad/chassis_plate.py    # any script, from anywhere in the repo
uv run python                  # interactive Python with the same packages
uv add <package>               # add a package (updates pyproject.toml and uv.lock)
```

`.venv` is about 1.7 GB; it is in `.gitignore` and excluded from the rsync deploy.

## Learnings

- **Motor channels are swapped versus the pinout doc.** L298P channel A (ENA, IN1/IN2) drives the right wheel and channel B (ENB, IN3/IN4) the left. Forward is IN2 / IN3 high. Confirmed on the robot.
- **Battery channel is 10**, not 5 as in `alphabot/AlphaBot_Config.h` (see `docs/AlphaBot_Pinout.md`).
- **`ADC_VREF` = 4.87 V**, measured on TLC1543 (pin 20 vs pin 10).
  - Pin 12 (battery, TA10) vs GND: 4.22 V, so VIN is about 8.44 V.
  - Safe margin: input is below VCC + 0.3 V.
  - Earlier assumed 4.6 V read the battery about 5% low.
- **Encoder gate is on the speed module and runs from its VCC (5 V from H1/H2 pin 1).** Waveshare rates the module 3.3–5 V, so the right module can run from 3.3 V to make D3 safe. The gate is an SN74LVC1G14 (marking `C145`). See `docs/UNO_Q_on_AlphaBot_compatibility.md`, Fix for D3 and "Running the sensor modules from 3.3 V".
- **`/settings?boost=false` arrives as a string.** `bool("false")` is `True`, so Boost could turn on with the box unticked. Parsed with `as_bool()` now.
- **Serial Monitor needs `Monitor`**, not `Serial`.
  - Call `Monitor.begin()` before any `Monitor.print`.
  - Printing earlier hung the MCU: `get_state` timed out and the page showed "no data".
- **Bridge message size limits** (measured 2026-11-27 with `/debug/probe`, RouterBridge 0.4.4, RPClite 0.4.0):
  - **Python to MCU (call arguments): the whole encoded request must fit in 256 bytes** (`BRIDGE_RPC_BUFFER_SIZE` = 1024 / 4). With method `bridge_echo_len`, a 230-char string argument works and 231 fails. Over the limit the router rejects the call at once with `RpcError: ... message size exceeds the limit (6)`; nothing hangs. Keep string arguments well under 200 bytes; numbers are fine.
  - **MCU to Python (replies): no limit seen up to 4096 chars.** Cost is about 0.1 ms per char (about 10 kB/s): 100 chars take 15 ms, 1 KB 108 ms, 4 KB 390 ms. All replies arrived complete.
  - So the earlier "long `get_state` reply stopped answering" was not a reply size limit. The likely cause was the other bug from that time (printing to `Monitor` before `Monitor.begin()` hung the MCU); not reproduced. Replies are still kept short because every char adds poll latency (`get_state` is about 90 chars, about 13 ms).
- **WebUI brick does not serve `/socket.io/socket.io.js`.**
  - The page stayed on "connecting" with dead buttons.
  - Now uses REST polling (`fetch`) instead.
- **`expose_api` handlers take query parameters**, e.g. `/settings?speed=40`.
- **Manual drive could restart itself after STOP.** A keepalive already in flight re-entered manual mode 10 ms after STOP, and a forgotten background tab (timers throttled to 1 s or slower) kept restarting manual mode every few seconds, each time followed by `[MANUAL] command timeout`. Fixed with the `start` flag on `manual_drive` and by stopping manual drive when the tab is hidden. Diagnostics: the timeout line shows ms since the last command, Python warns about gaps over 800 ms between keepalives, and `[LOOP] stall` reports `loop()` stalls over 200 ms (none seen in a 60 s test).
- **Adding a brick reverts the checkout.** App Lab refreshed it from the board and overwrote local `main.py` and `sketch.ino`. Re-check files after `app_bricks_add`.
- **After restart the MCU can take 30-60 s** to answer. "no data from MCU" in that window is normal. If it persists, check the Serial Monitor.
- **Sensors on a bright floor read about 960-990** (no line, or sensors lifted).

## Verified on hardware

All tests pass:

- Motor direction and left/right wiring.
- Sensor order (IR1 = left) and line detection.
- Motor test run and the web buttons in a browser.
- Manual drive from the web GUI.
- Battery readout.
- MCU log forwarded over the Bridge (`[MCU]` lines in the container log).
- `/settings?boost=false` and `boost=true` parsed correctly.
- Deploy over SSH (`ssh unoq`), start and logs from the PC (see `docs/Agent_workflow.md`).

## Next steps

- Tune the gains and speed on a real track using recorded runs.
- See `TODO.md`: encoder hardware test, adaptive calibration, automatic PID tuning, smaller items.
