# 🛼 folloq

UNO Q on the Waveshare AlphaBot: line follower plus hardware test.
https://www.waveshare.com/wiki/AlphaBot

## Functionality

- **Line follower** runs by default at boot.
- **Motor test** starts on demand from the web GUI.
- **Manual drive** sets each wheel's speed and direction from the web GUI.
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
- PD steering: `wheel = base * (1 ± (KP*err + KD*Δerr))`.
- Line lost: spin toward the last side for 2 s, then stop.
- Never seen a line since boot: stays still.
- Default speed 35%; set 10-80%, or up to 100% with Boost.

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
- Lift the robot first.

### Safety

- Power cap 80% (PWM 204); 100% only via Boost.
- Motors off if Python stops polling for 2 s.
- Manual drive stops 1 s after the last command.
- STOP button sets idle.
- Motor pins low at boot.

### Web GUI

- Live view: five sensor circles, raw values, strength bars, line marker, position pointer.
- Also shows motor outputs, battery voltage and a log.
- Controls: speed, Boost, Start follower, Start motor test, manual wheel sliders, Reset calibration, STOP.

### REST API

| Endpoint | Method | Purpose |
|---|---|---|
| `/state` | GET | Latest state (JSON) |
| `/settings?speed=40&boost=false` | GET | Set speed and boost |
| `/manual?left=-50&right=50` | GET | Manual drive, signed % per wheel (refresh at least every 1 s) |
| `/follow/start` | POST | Start follower |
| `/test/start` | POST | Start motor test |
| `/stop` | POST | Idle |
| `/cal/reset` | POST | Reset calibration |

### Bridge (MCU)

`get_state`, `get_logs`, `follow_start(speed, boost)`, `test_start(boost)`, `manual_drive(left, right, boost)`, `stop_all`, `cal_reset`.

### Logs

- The sketch logs with `mcuLog()` (printf style, integers only) into a 2 KB ring buffer.
- Python drains it with `get_logs` after each `get_state` and writes each line as `[MCU] ...` to the container log (`docker logs`, App Lab console).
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

## Learnings

- **Motor channels are swapped versus the pinout doc.** L298P channel A (ENA, IN1/IN2) drives the right wheel and channel B (ENB, IN3/IN4) the left. Forward is IN2 / IN3 high. Confirmed on the robot.
- **Battery channel is 10**, not 5 as in `alphabot/AlphaBot_Config.h` (see `docs/AlphaBot_Pinout.md`).
- **`ADC_VREF` = 4.87 V**, measured on TLC1543 (pin 20 vs pin 10).
  - Pin 12 (battery, TA10) vs GND: 4.22 V, so VIN is about 8.44 V.
  - Safe margin: input is below VCC + 0.3 V.
  - Earlier assumed 4.6 V read the battery about 5% low.
- **Encoders unused.** D3 is not 5 V safe (see `docs/UNO_Q_on_AlphaBot_compatibility.md`).
- **`/settings?boost=false` arrives as a string.** `bool("false")` is `True`, so Boost could turn on with the box unticked. Parsed with `as_bool()` now.
- **Serial Monitor needs `Monitor`**, not `Serial`.
  - Call `Monitor.begin()` before any `Monitor.print`.
  - Printing earlier hung the MCU: `get_state` timed out and the page showed "no data".
- **Keep the `get_state` reply short.** Use numeric codes, not names. The long string version stopped answering.
- **WebUI brick does not serve `/socket.io/socket.io.js`.**
  - The page stayed on "connecting" with dead buttons.
  - Now uses REST polling (`fetch`) instead.
- **`expose_api` handlers take query parameters**, e.g. `/settings?speed=40`.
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

## Next steps

- Tune `KP`, `KD` and speed on a real track.
  - Make them runtime parameters over Bridge/REST and record runs to CSV (see `docs/Agent_workflow.md`, section 6).
- Verify on the board: MCU log over the Bridge (`[MCU]` lines in `docker logs`) and the Boost fix (untested so far).
- Set up the agent workflow: SSH key access, rsync deploy, `arduino-app-cli` start/stop (see `docs/Agent_workflow.md`).
