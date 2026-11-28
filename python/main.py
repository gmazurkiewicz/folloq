import itertools
import logging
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
    _settings["speed"] = int(speed)
    _settings["boost"] = as_bool(boost)
    return dict(_settings)


def api_follow_start():
    logger.info("Follower start (speed=%s boost=%s)", _settings["speed"], _settings["boost"])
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

_last_mode = None
_last_test = None
MAX_LOG_CALLS = 5  # get_logs calls per loop pass; each reply holds up to ~100 chars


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

    _latest.clear()
    _latest.update(st)
    time.sleep(0.05)


App.run(user_loop=loop)
