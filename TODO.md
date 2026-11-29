# TODO

Open work, roughly in order. Done items move to the README (Functionality, Learnings).

## 1. Encoders: hardware test (parked)

Code is in place (D2/D3 interrupts, `/state` fields, GUI table, `enc_l`/`enc_r` columns in recordings). Not yet tested with turning wheels.

- Left (D2, 5 V tolerant): close the D2 Speed JMP position, reset counts, turn the wheel one full turn by hand. Expect about 20 edges. Check that `ENC_MIN_US` (1 ms) does not eat real edges at full speed.
- Right (D3, **not** 5 V tolerant): first run the right speed module from 3.3 V (see `docs/UNO_Q_on_AlphaBot_compatibility.md`, Fix for D3), measure CNTR high level (at most about 3.3 V), then close the D3 jumper and repeat.
- Check the UNO Q 3V3 output rating before moving both modules to 3.3 V.
- Read the gate marking on the module (SN74LVC1G126 / 1G17 / 1G14) and note whether a slot gives high or low.

## 2. Adaptive sensor calibration

Today: per-sensor min/max since boot, never forgotten, fallback 250/900 until a sensor's range reaches 150. Problems: one outlier (lifting the robot, a shadow) stays forever; floor or light changes are not followed; a sensor that has not crossed the line yet stays on the fallback, so the sensors are scaled differently and the position is skewed.

Plan:

- **Floor level per sensor, tracked slowly.** Every sensor sees the floor most of the time, so let its "off line" value follow recent readings with a time constant of about 10–30 s (for example, move toward the current value only when the reading is in the brighter part of the range).
- **Line level shared by all sensors.** While following, some sensor is always on the line, so the darkest reading across all five over the last 10–20 s is a good common "on line" value. Do not let each outer sensor's own minimum drift toward the floor on long straights.
- **Spin calibration at follower start (optional, recommended).** Spin in place over the line for 2–3 s so every sensor sees both line and floor, then start following. Same idea as the Pololu QTR `calibrate()` sweep.
- Keep a sanity check: trust a sensor only if line and floor differ by at least `CAL_MIN_RANGE`.
- Record raw sensor values in telemetry as an option (today only strengths 0–99 are recorded), so calibration changes can be tested offline on recorded runs first.
- Show calibration (per-sensor floor and the shared line level) in the GUI.

## 3. Automatic PID tuning

Prerequisites done: runtime gains (`/tuning`) and 50 Hz recordings to CSV (`runs/`).

Plan:

- **Trial runner in Python.** On a closed track, run one parameter set for a fixed time or number of laps, record it, and score it, for example `mean(|pos|) + a * oscillation (sign changes or high-frequency energy of pos) + b * line-lost time - c * speed` (speed from encoders once they work, or from `cmd_l`/`cmd_r`).
- **Search: Twiddle** (coordinate search with adaptive step, the classic for line followers) over `kp`, `kd`, later `ki` and speed. Random search is the fallback.
- **Line lost ends the trial** with a bad score. The robot stops after its 2 s search, so a person has to put it back; the runner waits (button in the GUI) before the next trial.
- Expose it in the GUI: start/stop a tuning session, show the table of trials (gains, score, file) and the best set, with a button to apply it.
- Relay (Åström–Hägglund) autotune is a poor fit: the position saturates at ±2 and the line can be lost, so the loop is strongly non-linear.
- Before that, a simpler loop also works: record runs, then analyze the CSVs offline (agent or notebook) and propose the next gains.

## 4. Smaller items

- Deploy script: `rsync` (with the excludes from `docs/Agent_workflow.md`) plus `arduino-app-cli app stop` / `app start`, then tail the log.
- Battery: warn or stop the follower below a threshold (2S Li-ion: about 6.4–6.6 V under load).
- Remove or hide `/debug/probe` once Bridge limits no longer need re-measuring.
