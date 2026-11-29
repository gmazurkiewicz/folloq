import csv
import itertools
import logging
import os
import threading
import time
from collections import deque

from arduino.app_utils import App, Bridge
from arduino.app_bricks.web_ui import WebUI

logger = logging.getLogger("folloq")
mcu_logger = logging.getLogger("folloq.mcu")
logging.basicConfig(level=logging.INFO)

# Recent log lines (app and MCU) kept in memory for the web page, served by /logs.
LOG_KEEP = 1000
_log_buf = deque(maxlen=LOG_KEEP)
_log_seq = itertools.count(1)
_log_lock = threading.Lock()


class WebLogHandler(logging.Handler):
    def emit(self, record):
        try:
            msg = record.getMessage()
            if record.name == "folloq.mcu":
                src = "MCU"
                if msg.startswith("[MCU] "):
                    msg = msg[6:]
            else:
                src = "APP"
            with _log_lock:
                _log_buf.append({"id": next(_log_seq), "t": round(record.created, 3), "src": src,
                                 "level": record.levelname, "msg": msg})
        except Exception:
            self.handleError(record)


_web_log_handler = WebLogHandler(level=logging.INFO)
logger.addHandler(_web_log_handler)  # folloq.mcu propagates to folloq

web_ui = WebUI()
_fail_count = 0
_latest = {"error": "no data yet"}
_settings = {"speed": 35, "boost": False}


MODES = ["idle", "follow", "test", "manual"]
TEST_STATES = ["none", "running", "done", "aborted"]
STEP_NAMES = ["Left forward", "Left backward", "Right forward", "Right backward", "Both forward",
              "Both backward", "Spin left", "Spin right", "Ramp forward", "Full 100% fwd"]


def parse_state(raw: str) -> dict:
    # mode,test,step,pause, s1..s5, n1..n5, pos, found, cmdL, cmdR, batRaw, batMv, cap, speed,
    # encL, encR, rateL, rateR, lvlL, lvlR
    p = raw.split(",")
    step = int(p[2])
    mode = MODES[int(p[0])]
    return {
        "mode": mode,
        "test": TEST_STATES[int(p[1])],
        "step": step,
        "total": len(STEP_NAMES),
        "step_name": STEP_NAMES[step - 1] if mode == "test" and 1 <= step <= len(STEP_NAMES) else "-",
        "pause": p[3] == "1",
        "sensors": [int(x) for x in p[4:9]],
        "strength": [int(x) for x in p[9:14]],
        "position": int(p[14]) / 1000.0,
        "found": p[15] == "1",
        "motor_l": int(p[16]),
        "motor_r": int(p[17]),
        "battery_raw": int(p[18]),
        "battery_v": int(p[19]) / 1000.0,
        "pwm_cap": int(p[20]),
        "speed": int(p[21]),
        "enc_count": [int(p[22]), int(p[23])],   # rising edges since boot/reset, [left, right]
        "enc_rate": [int(p[24]), int(p[25])],    # edges per second
        "enc_level": [int(p[26]), int(p[27])],   # current pin level
    }


def call(name, *args):
    try:
        return Bridge.call(name, *args)
    except Exception as e:
        logger.error("Bridge.call(%s) failed: %s", name, e)
        return None


def api_state():
    return _latest


def api_logs(since: int = 0, limit: int = 300):
    # Lines with id > since, at most `limit` of the newest. If since is ahead of the
    # buffer (app restarted), start over.
    since = int(since)
    limit = max(1, min(LOG_KEEP, int(limit)))
    with _log_lock:
        last = _log_buf[-1]["id"] if _log_buf else 0
        if since > last:
            since = 0
        lines = [x for x in _log_buf if x["id"] > since][-limit:]
    return {"last": last, "lines": lines}


def as_bool(value) -> bool:
    # Query parameters may arrive as strings: bool("false") would be True.
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def api_settings(speed: int = 35, boost: bool = False):
    speed = int(speed)
    changed = speed != _settings["speed"]
    _settings["speed"] = speed
    _settings["boost"] = as_bool(boost)
    if changed and _tuning["synced"]:
        push_tuning(_tuning["kp"], _tuning["ki"], _tuning["kd"])  # speed applies live while following
    return dict(_settings)


def api_follow_start():
    logger.info("Follower start (speed=%s boost=%s)", _settings["speed"], _settings["boost"])
    if _rec_cfg["auto"]:
        rec_start("follow")
    return {"result": call("follow_start", _settings["speed"], _settings["boost"])}


def api_test_start():
    logger.info("Motor test start (boost=%s)", _settings["boost"])
    return {"result": call("test_start", _settings["boost"])}


_last_manual_req = 0.0
MANUAL_GAP_WARN_S = 0.8  # the page sends every 0.4 s, the MCU stops after 1 s without a command


def api_manual(left: int = 0, right: int = 0, start: bool = False):
    global _last_manual_req
    t0 = time.monotonic()
    gap = t0 - _last_manual_req
    _last_manual_req = t0
    if gap > MANUAL_GAP_WARN_S and not as_bool(start):
        logger.warning("manual: %d ms since the previous /manual request", gap * 1000)
    left = max(-100, min(100, int(left)))
    right = max(-100, min(100, int(right)))
    # start=1 only on the first command after the user clicks Start; keepalives use start=0 and get
    # "stopped" once the robot has left manual mode.
    result = call("manual_drive", left, right, _settings["boost"], as_bool(start))
    took = time.monotonic() - t0
    if took > 0.2:
        logger.warning("manual: Bridge call took %d ms", took * 1000)
    return {"result": result}


def api_stop():
    logger.warning("STOP")
    return {"result": call("stop_all")}


def api_cal_reset():
    logger.info("Calibration reset")
    return {"result": call("cal_reset")}


def api_enc_reset():
    logger.info("Encoder reset")
    return {"result": call("enc_reset")}


# ---------------- Tuning ----------------
# Gains travel over the Bridge as integers x 1e-4. kd is in seconds (derivative per second).
_tuning = {"kp": 0.30, "ki": 0.0, "kd": 0.012, "speed": 35, "synced": False}


def parse_tuning(raw) -> dict:
    p = str(raw).split(",")
    return {"kp": int(p[0]) / 1e4, "ki": int(p[1]) / 1e4, "kd": int(p[2]) / 1e4, "speed": int(p[3])}


def tuning_view() -> dict:
    return {k: _tuning[k] for k in ("kp", "ki", "kd", "speed", "synced")}


def push_tuning(kp: float, ki: float, kd: float) -> dict:
    raw = call("set_tuning", round(kp * 1e4), round(ki * 1e4), round(kd * 1e4), int(_settings["speed"]))
    if raw:
        _tuning.update(parse_tuning(raw))
        _tuning["synced"] = True
        logger.info("tuning kp=%.4f ki=%.4f kd=%.4f speed=%d", _tuning["kp"], _tuning["ki"], _tuning["kd"],
                    _tuning["speed"])
    return tuning_view()


def sync_tuning():
    raw = call("get_tuning")
    if raw:
        _tuning.update(parse_tuning(raw))
        _tuning["synced"] = True


def api_tuning(kp: str = "", ki: str = "", kd: str = ""):
    # Empty parameter = keep the current value. Strings, because query values may arrive as text.
    def val(v, cur):
        return cur if str(v).strip() == "" else float(v)
    return push_tuning(val(kp, _tuning["kp"]), val(ki, _tuning["ki"]), val(kd, _tuning["kd"]))


# ---------------- Run recording (telemetry -> CSV on the board) ----------------
# The app folder is mounted at /app in the container, so files land in ~/ArduinoApps/folloq/runs.
RUNS_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runs"))
REC_MAX_S = 600            # hard limit for one recording
REC_IDLE_STOP_S = 3.0      # follower recording stops after this long stopped without a line
REC_GRACE_S = 1.5          # no auto-stop right after the start (mode may not have switched yet)
TELEM_REPLY_FULL = 600     # a get_samples reply this long means more is probably waiting
COLUMNS = ["t_ms", "mode", "pos", "found", "cmd_l", "cmd_r", "enc_l", "enc_r", "n1", "n2", "n3", "n4", "n5"]

_rec_lock = threading.RLock()
_rec = None                # active recording
_rec_last = None           # summary of the last finished recording
_rec_cfg = {"auto": True}  # record every follower run started from the page / API


def rec_status() -> dict:
    with _rec_lock:
        active = None
        if _rec:
            active = {"name": _rec["name"], "reason": _rec["reason"], "samples": _rec["samples"],
                      "dropped": _rec["dropped"], "secs": round(time.monotonic() - _rec["t0"], 1)}
        return {"auto": _rec_cfg["auto"], "active": active, "last": _rec_last}


def rec_start(reason: str) -> dict:
    global _rec
    with _rec_lock:
        if _rec:
            rec_stop("restart")
        os.makedirs(RUNS_DIR, exist_ok=True)
        t = _tuning
        name = (time.strftime("%Y%m%d_%H%M%S") +
                f"_{reason}_kp{t['kp']:.3f}_ki{t['ki']:.3f}_kd{t['kd']:.4f}_s{_settings['speed']}.csv")
        path = os.path.join(RUNS_DIR, name)
        f = open(path, "w", newline="")
        f.write(f"# folloq run, started {time.strftime('%Y-%m-%d %H:%M:%S')}, reason={reason}\n")
        f.write(f"# kp={t['kp']} ki={t['ki']} kd={t['kd']} (steer = kp*e + ki*int(e dt) + kd*de/dt, "
                f"e = pos)\n")
        f.write(f"# speed={_settings['speed']} boost={_settings['boost']} pwm_cap={_latest.get('pwm_cap')} "
                f"battery_v={_latest.get('battery_v')} sample_ms=20\n")
        f.write("# pos -2 (left) .. +2 (right); cmd = signed PWM 0..255; enc = edges since start "
                "(no direction); n1..n5 = sensor strength 0-99 (99 = on the line)\n")
        w = csv.writer(f)
        w.writerow(COLUMNS)
        if call("telemetry", True) is None:
            f.close()
            os.remove(path)
            logger.error("recording not started: telemetry call failed")
            return rec_status()
        _rec = {"name": name, "path": path, "file": f, "writer": w, "reason": reason, "t0": time.monotonic(),
                "enc": [0, 0], "samples": 0, "dropped": 0, "idle_since": None}
        logger.info("recording started: %s", name)
        return rec_status()


def rec_drain(max_calls: int = 6):
    with _rec_lock:
        if not _rec:
            return
        for _ in range(max_calls):
            raw = call("get_samples")
            if not raw:
                return
            raw = str(raw)
            for line in raw.splitlines():
                if not line:
                    continue
                if line.startswith("#drop"):
                    n = int(line.split()[1])
                    _rec["dropped"] += n
                    logger.warning("telemetry: %d samples dropped", n)
                    continue
                try:
                    p = line.split(",")
                    _rec["enc"][0] += int(p[6])
                    _rec["enc"][1] += int(p[7])
                    n = [int(p[8][i:i + 2]) for i in range(0, 10, 2)]
                    _rec["writer"].writerow([int(p[0]), MODES[int(p[1])], int(p[2]) / 1000, int(p[3]),
                                             int(p[4]), int(p[5]), _rec["enc"][0], _rec["enc"][1], *n])
                    _rec["samples"] += 1
                except (ValueError, IndexError) as e:
                    logger.warning("telemetry: bad sample %r: %s", line, e)
            if len(raw) < TELEM_REPLY_FULL:
                return


def rec_stop(why: str) -> dict:
    global _rec, _rec_last
    with _rec_lock:
        if not _rec:
            return rec_status()
        call("telemetry", False)
        rec_drain(max_calls=20)
        _rec["file"].close()
        secs = round(time.monotonic() - _rec["t0"], 1)
        _rec_last = {"name": _rec["name"], "samples": _rec["samples"], "dropped": _rec["dropped"], "secs": secs,
                     "why": why}
        logger.info("recording saved: %s (%d samples, %d dropped, %.1f s, %s)", _rec["name"], _rec["samples"],
                    _rec["dropped"], secs, why)
        _rec = None
        return rec_status()


def rec_auto_stop(st: dict):
    # Called from the main loop with the latest state.
    with _rec_lock:
        if not _rec:
            return
        age = time.monotonic() - _rec["t0"]
        if age > REC_MAX_S:
            rec_stop("max length")
            return
        if _rec["reason"] != "follow" or age < REC_GRACE_S:
            return
        if st["mode"] != "follow":
            rec_stop(f"mode {st['mode']}")
            return
        stopped = not st["found"] and st["motor_l"] == 0 and st["motor_r"] == 0
        if not stopped:
            _rec["idle_since"] = None
        elif _rec["idle_since"] is None:
            _rec["idle_since"] = time.monotonic()
        elif time.monotonic() - _rec["idle_since"] > REC_IDLE_STOP_S:
            rec_stop("line lost, stopped")


def api_rec_start():
    return rec_start("manual")


def api_rec_stop():
    return rec_stop("user")


def api_rec_auto(on: str = "1"):
    _rec_cfg["auto"] = as_bool(on)
    return rec_status()


def list_runs() -> list:
    if not os.path.isdir(RUNS_DIR):
        return []
    out = []
    for name in os.listdir(RUNS_DIR):
        if name.endswith(".csv"):
            st = os.stat(os.path.join(RUNS_DIR, name))
            out.append({"name": name, "size": st.st_size, "mtime": round(st.st_mtime)})
    return sorted(out, key=lambda r: r["mtime"], reverse=True)


def api_runs(limit: int = 30):
    return {"dir": RUNS_DIR, "runs": list_runs()[:max(1, int(limit))]}


def api_run_get(name: str = ""):
    # Only plain file names from the runs folder (no paths).
    name = os.path.basename(str(name))
    if not name.endswith(".csv") or name not in {r["name"] for r in list_runs()}:
        return {"error": "no such run"}
    with open(os.path.join(RUNS_DIR, name)) as f:
        return {"name": name, "text": f.read()}


def api_probe(n: int = 64, direction: str = "reply"):
    # Diagnostics: time one Bridge round trip with an n-char reply (MCU -> Python)
    # or an n-char argument (Python -> MCU).
    n = max(0, min(4096, int(n)))
    t0 = time.monotonic()
    try:
        if direction == "request":
            r = Bridge.call("bridge_echo_len", "x" * n, timeout=3)
            ok = r == n
        else:
            r = Bridge.call("bridge_probe", n, timeout=3)
            expected = "".join(chr(ord("a") + i % 26) for i in range(n))
            ok = r == expected
            r = len(r) if isinstance(r, str) else r
        err = None
    except Exception as e:
        r, ok, err = None, False, f"{type(e).__name__}: {e}"
    ms = round((time.monotonic() - t0) * 1000, 1)
    logger.info("probe %s n=%d ok=%s result=%s ms=%s err=%s", direction, n, ok, r, ms, err)
    return {"direction": direction, "n": n, "ok": ok, "result": r, "ms": ms, "error": err}


web_ui.expose_api("GET", "/state", api_state)
web_ui.expose_api("GET", "/logs", api_logs)  # ?since=<last id>&limit=300
web_ui.expose_api("GET", "/debug/probe", api_probe)  # ?n=200&direction=reply|request
web_ui.expose_api("GET", "/settings", api_settings)  # ?speed=40&boost=false
web_ui.expose_api("POST", "/follow/start", api_follow_start)
web_ui.expose_api("POST", "/test/start", api_test_start)
web_ui.expose_api("GET", "/manual", api_manual)  # ?left=-50&right=50 (signed %, refreshed periodically)
web_ui.expose_api("POST", "/stop", api_stop)
web_ui.expose_api("POST", "/cal/reset", api_cal_reset)
web_ui.expose_api("POST", "/enc/reset", api_enc_reset)
web_ui.expose_api("GET", "/tuning", api_tuning)  # ?kp=0.3&ki=0&kd=0.012 (empty = keep)
web_ui.expose_api("POST", "/rec/start", api_rec_start)
web_ui.expose_api("POST", "/rec/stop", api_rec_stop)
web_ui.expose_api("GET", "/rec/auto", api_rec_auto)  # ?on=1|0
web_ui.expose_api("GET", "/runs", api_runs)
web_ui.expose_api("GET", "/runs/get", api_run_get)  # ?name=<file>.csv

_last_mode = None
_last_test = None
MAX_LOG_CALLS = 5  # get_logs calls per loop pass; each reply holds up to ~200 chars


def drain_mcu_logs():
    # The sketch buffers its log lines; forward them to the container log.
    for _ in range(MAX_LOG_CALLS):
        raw = call("get_logs")
        if not raw:
            return
        for line in str(raw).splitlines():
            if line:
                mcu_logger.info("[MCU] %s", line)


def loop():
    global _fail_count, _last_mode, _last_test
    raw = call("get_state")
    if not raw:
        _fail_count += 1
        if _fail_count % 20 == 1:
            logger.warning("No state from sketch (%d consecutive failures)", _fail_count)
        _latest.clear()
        _latest["error"] = "no data from MCU"
        time.sleep(0.2)
        return
    _fail_count = 0
    drain_mcu_logs()
    if not _tuning["synced"]:
        sync_tuning()
    try:
        st = parse_state(str(raw))
    except Exception as e:
        logger.error("Bad state string %r: %s", raw, e)
        time.sleep(0.2)
        return

    if st["mode"] != _last_mode or st["test"] != _last_test:
        logger.info("mode=%s test=%s", st["mode"], st["test"])
        _last_mode, _last_test = st["mode"], st["test"]
    # Periodic sensor/motor/battery line now comes from the MCU ([MCU] [SENS], every 1 s).

    rec_drain()
    rec_auto_stop(st)
    st["tuning"] = tuning_view()
    st["rec"] = rec_status()
    _latest.clear()
    _latest.update(st)
    time.sleep(0.05)


App.run(user_loop=loop)
