// AlphaBot: line follower (default) + hardware test (on demand).
// Sensors: TLC1543 ADC (bit-banged), L298P motor driver. Controlled/monitored from Python over the Router Bridge.
// Debug log is buffered and drained by Python over the Bridge (get_logs), so it ends up in the
// Python container log. Set LOG_TO_MONITOR to 1 to also print to the App Lab Serial Monitor.
#include <Arduino_RouterBridge.h>
#include <zephyr/kernel.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

// ---------------- Pins (from docs/AlphaBot_Pinout.md) ----------------
// Measured on the robot: L298P channel A (ENA, IN1/IN2) drives the physical RIGHT wheel,
// channel B (ENB, IN3/IN4) drives the physical LEFT wheel. On both channels the wheel turns
// forward when IN2 / IN3 is high (IN1 / IN4 high = backward).
#define PIN_ENA   5    // right motor PWM
#define PIN_ENB   6    // left motor PWM
#define PIN_IN1   A0   // right motor backward
#define PIN_IN2   A1   // right motor forward
#define PIN_IN3   A2   // left motor forward
#define PIN_IN4   A3   // left motor backward
#define PIN_ADC_CS    10
#define PIN_ADC_CLK   13
#define PIN_ADC_ADDR  12   // MCU -> TLC1543 address input
#define PIN_ADC_DOUT  11   // TLC1543 data out -> MCU
#define PIN_ENC_L     2    // CNTL, left wheel encoder (D2 is 5 V tolerant)
#define PIN_ENC_R     3    // CNTR, right wheel encoder. D3 is NOT 5 V tolerant (3.6 V max):
                           // run the right speed module from 3.3 V, see docs/UNO_Q_on_AlphaBot_compatibility.md

// ---------------- Config ----------------
#define NUM_SENSORS        5
#define BATTERY_CHANNEL    10      // TA10 (schematic), NOT 5
#define BATTERY_DIVIDER    2.0f
#define ADC_VREF           4.87f   // measured: TLC1543 VCC/REF+ (pin 20 vs pin 10)
#define PWM_CAP_NORMAL     204     // 80% of 255
#define PWM_CAP_BOOST      255
#define STEP_MS            1500
#define PAUSE_MS           500
#define WATCHDOG_MS        2000    // motors stop if Python stops polling
#define MANUAL_TIMEOUT_MS  1000    // manual drive stops if the UI stops refreshing the command
#define LOG_PERIOD_MS      1000
#define LOOP_STALL_MS      200     // log a [LOOP] stall line when loop() did not run this long
#define ENC_MIN_US         1000    // encoder glitch filter: ignore rising edges closer than this
#define ENC_RATE_MS        200     // encoder rate window
#define ENC_SLOTS          20      // slots per wheel revolution (rising edges per revolution)
#define LOG_TO_MONITOR     0       // 1 = also print log lines to the App Lab Serial Monitor
#define LOG_BUF_SIZE       2048    // ring buffer for log lines waiting for Python
#define TELEM_BUF_SIZE     6144    // ring buffer for telemetry samples (~3 s at 50 Hz)
#define TELEM_REPLY_MAX    800     // max get_samples reply length (replies up to 4 KB measured fine)
#define LOG_LINE_MAX       96      // longer lines are truncated
#define LOG_REPLY_MAX      200     // max get_logs reply length; each reply char costs ~0.1 ms of Bridge time
#define SAMPLE_MS          20

// Line follower tuning. Line is DARK: sensor reading is LOW on the line.
#define DEFAULT_SPEED_PCT  35      // base speed in % of 255
// steer = kp*e + ki*integral(e dt) + kd*de/dt, e = line position (-2..2), steer = fraction of base speed.
// Defaults; changed at runtime with set_tuning (Bridge) / /tuning (REST).
#define DEFAULT_KP         0.30f
#define DEFAULT_KI         0.0f    // per second
#define DEFAULT_KD         0.012f  // seconds (= the old 0.60 per 20 ms sample)
#define I_LIMIT            2.0f    // integral clamp, position x seconds (anti-windup)
#define FOUND_THRESHOLD    0.35f   // min normalized strength on any sensor to count as "line seen"
#define CAL_MIN_RANGE      150     // min (max-min) before a sensor's own calibration is trusted
#define DEFAULT_LO         250     // fallback "on line" reading
#define DEFAULT_HI         900     // fallback "off line" reading
#define LOST_SEARCH_MS     2000    // spin toward the last side this long, then stop
#define SEARCH_SPEED_PCT   30

// ---------------- Modes ----------------
enum Mode { M_IDLE, M_FOLLOW, M_TEST, M_MANUAL };
enum TestState { T_NONE, T_RUNNING, T_DONE, T_ABORTED };

static Mode mode = M_FOLLOW;            // follower runs by default
static TestState testState = T_NONE;
static int  pwmCap = PWM_CAP_NORMAL;
static bool boostEnabled = false;
static int  speedPct = DEFAULT_SPEED_PCT;
static volatile unsigned long lastPollMs = 0;
static volatile bool everPolled = false;
static volatile int  manualL = 0, manualR = 0;   // signed %, -100..100
static volatile unsigned long lastManualMs = 0;
static volatile uint32_t manualCmds = 0;          // manual_drive calls received (diagnostics)

// ---------------- Sensors ----------------
static uint16_t sensors[NUM_SENSORS];
static uint16_t calMin[NUM_SENSORS], calMax[NUM_SENSORS];
static float    strength[NUM_SENSORS];  // 0..1, 1 = on the dark line
static uint16_t batteryRaw = 0;
static float    batteryV = 0;
static float    linePos = 0;            // -2 (IR1, left) .. +2 (IR5, right)
static bool     lineFound = false;

// ---------------- Follower state ----------------
static float lastErr = 0;
static float kp = DEFAULT_KP, ki = DEFAULT_KI, kd = DEFAULT_KD;
static float integ = 0;                 // integral of the error, position x seconds
static bool  dInit = false;             // false: next tick has no valid previous error (no D kick)
static unsigned long lastTickMs = 0;
static int   lastSide = 0;              // -1 line was left, +1 right, 0 unknown
static unsigned long lostSinceMs = 0;
static bool  lostStopped = false;
static int   cmdL = 0, cmdR = 0;        // last commanded signed PWM

// ---------------- Test steps ----------------
static int  stepIdx = 0;
static bool inPause = false;
static unsigned long stepStartMs = 0;

struct Step { const char* name; int8_t l; int8_t r; bool ramp; bool boostOnly; };
static const Step STEPS[] = {
  {"Left forward",   1,  0, false, false},
  {"Left backward", -1,  0, false, false},
  {"Right forward",  0,  1, false, false},
  {"Right backward", 0, -1, false, false},
  {"Both forward",   1,  1, false, false},
  {"Both backward", -1, -1, false, false},
  {"Spin left",     -1,  1, false, false},
  {"Spin right",     1, -1, false, false},
  {"Ramp forward",   1,  1, true,  false},
  {"Full 100% fwd",  1,  1, false, true},
};
static const int NUM_STEPS = sizeof(STEPS) / sizeof(STEPS[0]);

// ---------------- Encoders ----------------
// One channel per wheel, so no direction: counts only go up. Index 0 = left, 1 = right.
static volatile uint32_t encCount[2] = {0, 0};
static volatile uint32_t encLastUs[2] = {0, 0};
static uint32_t encPrev[2] = {0, 0};
static uint16_t encRate[2] = {0, 0};    // rising edges per second over the last ENC_RATE_MS

static inline void encEdge(int i) {
  uint32_t now = micros();
  if (now - encLastUs[i] >= ENC_MIN_US) { encLastUs[i] = now; encCount[i]++; }
}
static void isrEncL() { encEdge(0); }
static void isrEncR() { encEdge(1); }

static void encUpdateRate() {
  for (int i = 0; i < 2; i++) {
    uint32_t c = encCount[i];
    encRate[i] = (uint16_t)((c - encPrev[i]) * 1000UL / ENC_RATE_MS);
    encPrev[i] = c;
  }
}

// ---------------- Line rings (log and telemetry, drained over the Bridge) ----------------
// Written from loop() and from Bridge handlers (separate thread), read by the Bridge thread.
template <size_t N>
struct LineRing {
  char buf[N];
  size_t head = 0, tail = 0, used = 0;   // bytes, lines end with '\n'
  uint32_t dropped = 0;
  struct k_mutex mtx;

  void init() { k_mutex_init(&mtx); }

  void push(const char* line) {
    size_t n = strlen(line);
    k_mutex_lock(&mtx, K_FOREVER);
    if (used + n + 1 > N) {
      dropped++;                         // reader not draining: drop the newest line
    } else {
      for (size_t i = 0; i < n; i++) { buf[head] = line[i]; head = (head + 1) % N; }
      buf[head] = '\n'; head = (head + 1) % N;
      used += n + 1;
    }
    k_mutex_unlock(&mtx);
  }

  void clear() {
    k_mutex_lock(&mtx, K_FOREVER);
    head = tail = used = 0;
    dropped = 0;
    k_mutex_unlock(&mtx);
  }

  // Appends whole lines to out while out stays within maxLen. Returns the number of lines dropped
  // since the last report; reported only once the ring is empty, 0 otherwise.
  uint32_t drain(String& out, size_t maxLen) {
    uint32_t d = 0;
    k_mutex_lock(&mtx, K_FOREVER);
    while (used > 0) {
      size_t len = 0, i = tail;
      while (buf[i] != '\n') { len++; i = (i + 1) % N; }
      bool fits = out.length() + len + 1 <= maxLen;
      if (!fits && out.length() > 0) break;
      for (size_t k = 0; k < len; k++) {
        if (fits) out += buf[tail];
        tail = (tail + 1) % N;
      }
      if (fits) out += '\n'; else dropped++;   // a line longer than maxLen can never be sent
      tail = (tail + 1) % N;
      used -= len + 1;
    }
    if (used == 0 && dropped > 0) { d = dropped; dropped = 0; }
    k_mutex_unlock(&mtx);
    return d;
  }
};

static LineRing<LOG_BUF_SIZE> logRing;
static LineRing<TELEM_BUF_SIZE> telemRing;

// printf-style log line. Do not call before setup() has called logRing.init().
static void mcuLog(const char* fmt, ...) {
  char line[LOG_LINE_MAX + 1];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(line, sizeof(line), fmt, ap);
  va_end(ap);
  for (char* c = line; *c; c++) if (*c == '\n' || *c == '\r') *c = ' ';
#if LOG_TO_MONITOR
  Monitor.println(line);
#endif
  logRing.push(line);
}

// Bridge: returns whole buffered log lines, '\n'-separated, at most LOG_REPLY_MAX chars. Empty = nothing.
static String getLogs() {
  String out;
  out.reserve(LOG_REPLY_MAX + 1);
  uint32_t d = logRing.drain(out, LOG_REPLY_MAX - 30);   // leave room for the dropped notice
  if (d) { out += "[LOG] dropped "; out += (int)d; out += " lines\n"; }
  return out;
}

// ---------------- Telemetry (one line per control tick while enabled) ----------------
// Line: t_ms,mode,pos_milli,found,cmdL,cmdR,dEncL,dEncR,n1n2n3n4n5 (strengths 0-99, two digits each).
// t_ms counts from telemetry(true); encoder fields are edges since the previous sample.
static volatile bool telemOn = false;
static unsigned long telemStartMs = 0;
static uint32_t telemEnc[2] = {0, 0};

static void telemSample() {
  uint32_t eL = encCount[0], eR = encCount[1];
  int n[NUM_SENSORS];
  for (int i = 0; i < NUM_SENSORS; i++) {
    int v = (int)(strength[i] * 100);
    n[i] = v < 0 ? 0 : (v > 99 ? 99 : v);
  }
  char line[72];
  snprintf(line, sizeof(line), "%lu,%d,%d,%d,%d,%d,%lu,%lu,%02d%02d%02d%02d%02d",
           (unsigned long)(millis() - telemStartMs), (int)mode, (int)(linePos * 1000), lineFound ? 1 : 0,
           cmdL, cmdR, (unsigned long)(eL - telemEnc[0]), (unsigned long)(eR - telemEnc[1]),
           n[0], n[1], n[2], n[3], n[4]);
  telemEnc[0] = eL; telemEnc[1] = eR;
  telemRing.push(line);
}

// Bridge: whole sample lines, at most TELEM_REPLY_MAX chars; "#drop N" line if samples were lost.
static String getSamples() {
  String out;
  out.reserve(TELEM_REPLY_MAX + 1);
  uint32_t d = telemRing.drain(out, TELEM_REPLY_MAX - 16);
  if (d) { out += "#drop "; out += (int)d; out += '\n'; }
  return out;
}

static String telemetry(bool on) {
  if (on) {
    telemRing.clear();
    telemStartMs = millis();
    telemEnc[0] = encCount[0]; telemEnc[1] = encCount[1];
  }
  telemOn = on;
  mcuLog("[TELEM] %s", on ? "on" : "off");
  return "ok";
}

// ---------------- Motors ----------------
static void setMotor(int enPin, int inA, int inB, int signedPwm) {
  int pwm = abs(signedPwm);
  if (pwm > pwmCap) pwm = pwmCap;
  if (signedPwm > 0)      { digitalWrite(inA, HIGH); digitalWrite(inB, LOW); }
  else if (signedPwm < 0) { digitalWrite(inA, LOW);  digitalWrite(inB, HIGH); }
  else                    { digitalWrite(inA, LOW);  digitalWrite(inB, LOW); pwm = 0; }
  analogWrite(enPin, pwm);
}

static void driveLR(int l, int r) {
  if (l > pwmCap) l = pwmCap; if (l < -pwmCap) l = -pwmCap;
  if (r > pwmCap) r = pwmCap; if (r < -pwmCap) r = -pwmCap;
  cmdL = l; cmdR = r;
  setMotor(PIN_ENB, PIN_IN3, PIN_IN4, l);
  setMotor(PIN_ENA, PIN_IN2, PIN_IN1, r);
}

static void motorsStop() {
  cmdL = cmdR = 0;
  analogWrite(PIN_ENA, 0);
  analogWrite(PIN_ENB, 0);
  digitalWrite(PIN_IN1, LOW); digitalWrite(PIN_IN2, LOW);
  digitalWrite(PIN_IN3, LOW); digitalWrite(PIN_IN4, LOW);
}

// ---------------- TLC1543 (bit-banged) ----------------
// Sends 4-bit channel address while clocking out the previous result.
static uint16_t tlcTransfer(uint8_t nextChannel) {
  uint16_t value = 0;
  digitalWrite(PIN_ADC_CS, LOW);
  delayMicroseconds(2);
  for (int i = 0; i < 10; i++) {
    if (i < 4) digitalWrite(PIN_ADC_ADDR, (nextChannel >> (3 - i)) & 1);
    value <<= 1;
    if (digitalRead(PIN_ADC_DOUT)) value |= 1;
    digitalWrite(PIN_ADC_CLK, HIGH);
    delayMicroseconds(2);
    digitalWrite(PIN_ADC_CLK, LOW);
    delayMicroseconds(2);
  }
  digitalWrite(PIN_ADC_CS, HIGH);
  delayMicroseconds(25);  // conversion time (EOC not wired)
  return value;
}

static uint16_t readAdc(uint8_t channel) {
  tlcTransfer(channel);          // select channel, discard old result
  return tlcTransfer(channel);   // result of requested channel
}

static void calReset() {
  for (int i = 0; i < NUM_SENSORS; i++) { calMin[i] = 1023; calMax[i] = 0; }
  mcuLog("[CAL] reset");
}

// Reads sensors, updates calibration, computes line strength and position.
static void readAll() {
  float sum = 0, weighted = 0, maxS = 0;
  for (int i = 0; i < NUM_SENSORS; i++) {
    uint16_t v = readAdc(i);
    sensors[i] = v;
    if (v < calMin[i]) calMin[i] = v;
    if (v > calMax[i]) calMax[i] = v;
    bool trusted = (calMax[i] - calMin[i]) >= CAL_MIN_RANGE;
    float lo = trusted ? calMin[i] : DEFAULT_LO;
    float hi = trusted ? calMax[i] : DEFAULT_HI;
    float s = (hi - v) / (hi - lo);          // dark (low) -> 1
    if (s < 0) s = 0; if (s > 1) s = 1;
    strength[i] = s;
    sum += s;
    weighted += s * (float)(i - 2);
    if (s > maxS) maxS = s;
  }
  batteryRaw = readAdc(BATTERY_CHANNEL);
  batteryV = batteryRaw * ADC_VREF / 1023.0f * BATTERY_DIVIDER;

  lineFound = maxS >= FOUND_THRESHOLD && sum > 0.01f;
  if (lineFound) linePos = weighted / sum;
}

// ---------------- Follower ----------------
static void followTick() {
  if (!lineFound) {
    // Line lost: spin toward the side where it was last seen, then give up
    unsigned long now = millis();
    if (lostSinceMs == 0) { lostSinceMs = now; mcuLog("[FOLLOW] line lost"); }
    integ = 0; dInit = false;
    if (lastSide == 0 || lostStopped || now - lostSinceMs > LOST_SEARCH_MS) {
      if (!lostStopped && lastSide != 0) mcuLog("[FOLLOW] search timeout, stopped");
      lostStopped = true;
      motorsStop();
      return;
    }
    int sp = SEARCH_SPEED_PCT * 255 / 100;
    driveLR(lastSide * sp, -lastSide * sp);
    return;
  }
  if (lostSinceMs != 0) mcuLog("[FOLLOW] line found");
  lostSinceMs = 0;
  lostStopped = false;

  float err = linePos;                       // + = line on the right
  unsigned long nowMs = millis();
  float dt = dInit ? (nowMs - lastTickMs) / 1000.0f : SAMPLE_MS / 1000.0f;
  if (dt < 0.005f) dt = 0.005f; if (dt > 0.1f) dt = 0.1f;
  float d = dInit ? (err - lastErr) / dt : 0;  // per second; 0 on the first tick (no kick)
  lastErr = err; lastTickMs = nowMs; dInit = true;
  integ += err * dt;
  if (integ > I_LIMIT) integ = I_LIMIT; if (integ < -I_LIMIT) integ = -I_LIMIT;
  if (err > 0.3f) lastSide = 1; else if (err < -0.3f) lastSide = -1;

  float steer = kp * err + ki * integ + kd * d;   // fraction of base speed
  float base = speedPct * 255.0f / 100.0f;
  int l = (int)(base * (1.0f + steer));
  int r = (int)(base * (1.0f - steer));
  driveLR(l, r);
}

// ---------------- Manual drive ----------------
static void manualTick() {
  driveLR(manualL * 255 / 100, manualR * 255 / 100);   // driveLR clamps to pwmCap
}

// ---------------- Test state machine ----------------
static const char* modeName() {
  switch (mode) { case M_FOLLOW: return "follow"; case M_TEST: return "test"; case M_MANUAL: return "manual"; default: return "idle"; }
}
static const char* testName() {
  switch (testState) {
    case T_NONE: return "none"; case T_RUNNING: return "running";
    case T_DONE: return "done"; default: return "aborted";
  }
}

static void startStep(int idx) {
  stepIdx = idx;
  inPause = false;
  stepStartMs = millis();
  mcuLog("[TEST] step %d/%d '%s'", idx + 1, NUM_STEPS, STEPS[idx].name);
}

static void finishTest(TestState s) {
  motorsStop();
  testState = s;
  mode = M_IDLE;
  mcuLog("[TEST] finished: %s", testName());
}

static void testTick() {
  unsigned long now = millis();
  unsigned long el = now - stepStartMs;

  if (inPause) {
    if (el >= PAUSE_MS) {
      int next = stepIdx + 1;
      while (next < NUM_STEPS && STEPS[next].boostOnly && !boostEnabled) next++;
      if (next >= NUM_STEPS) finishTest(T_DONE);
      else startStep(next);
    }
    return;
  }

  const Step& s = STEPS[stepIdx];
  if (el >= STEP_MS) {
    motorsStop();
    inPause = true;
    stepStartMs = now;
    return;
  }
  int pwm;
  if (s.ramp) {
    float f = (float)el / STEP_MS;
    f = f < 0.5f ? f * 2 : (1 - f) * 2;
    pwm = (int)(f * pwmCap);
  } else {
    int third = el * 3 / STEP_MS;
    int pct = s.boostOnly ? 100 : (third == 0 ? 40 : (third == 1 ? 60 : 80));
    pwm = pct * 255 / 100;
    if (!s.boostOnly && pwm > PWM_CAP_NORMAL) pwm = PWM_CAP_NORMAL;
  }
  driveLR(s.l * pwm, s.r * pwm);
}

// ---------------- Bridge handlers ----------------
// mode(0 idle,1 follow,2 test,3 manual),testState(0 none,1 running,2 done,3 aborted),step,pause, s1..s5, n1..n5 (0-100), pos(milli), found,
// cmdL, cmdR, batRaw, batMv, cap, speed, encL, encR, rateL, rateR, lvlL, lvlR
static String getState() {
  lastPollMs = millis();
  everPolled = true;
  String s;
  s.reserve(120);
  s += (int)mode; s += ",";
  s += (int)testState; s += ",";
  s += (mode == M_TEST) ? (stepIdx + 1) : 0; s += ",";
  s += inPause ? 1 : 0; s += ",";
  for (int i = 0; i < NUM_SENSORS; i++) { s += sensors[i]; s += ","; }
  for (int i = 0; i < NUM_SENSORS; i++) { s += (int)(strength[i] * 100); s += ","; }
  s += (int)(linePos * 1000); s += ",";
  s += lineFound ? 1 : 0; s += ",";
  s += cmdL; s += ",";
  s += cmdR; s += ",";
  s += batteryRaw; s += ",";
  s += (int)(batteryV * 1000); s += ",";
  s += pwmCap; s += ",";
  s += speedPct; s += ",";
  s += (unsigned long)encCount[0]; s += ",";
  s += (unsigned long)encCount[1]; s += ",";
  s += encRate[0]; s += ",";
  s += encRate[1]; s += ",";
  s += digitalRead(PIN_ENC_L); s += ",";
  s += digitalRead(PIN_ENC_R);
  return s;
}

static void applyBoost(bool boost) {
  boostEnabled = boost;
  pwmCap = boost ? PWM_CAP_BOOST : PWM_CAP_NORMAL;
}

static String testStart(bool boost) {
  applyBoost(boost);
  lastPollMs = millis();
  mcuLog("[TEST] start, boost=%d cap=%d", boost ? 1 : 0, pwmCap);
  motorsStop();
  mode = M_TEST;
  testState = T_RUNNING;
  startStep(0);
  return "ok";
}

static String followStart(int speed, bool boost) {
  applyBoost(boost);
  if (speed < 10) speed = 10;
  if (speed > (boost ? 100 : 80)) speed = boost ? 100 : 80;
  speedPct = speed;
  lastErr = 0; integ = 0; dInit = false; lostSinceMs = 0; lostStopped = false;
  motorsStop();
  mode = M_FOLLOW;
  mcuLog("[FOLLOW] start, speed=%d%% cap=%d", speedPct, pwmCap);
  return "ok";
}

// Manual wheel control: signed percent per wheel (+ = forward). Must be refreshed within MANUAL_TIMEOUT_MS.
// Only a command with start=true may enter manual mode. Keepalives (start=false) are ignored once the
// robot has left manual mode (STOP from any client, timeout), so a queued keepalive or a forgotten
// browser tab cannot restart the motors. Returns "ok" or "stopped".
static String manualDrive(int l, int r, bool boost, bool start) {
  if (mode != M_MANUAL && !start) return "stopped";
  applyBoost(boost);
  int lim = boost ? 100 : 80;
  if (l > lim) l = lim; if (l < -lim) l = -lim;
  if (r > lim) r = lim; if (r < -lim) r = -lim;
  if (mode != M_MANUAL) {
    if (mode == M_TEST) testState = T_ABORTED;
    motorsStop();
    mode = M_MANUAL;
    mcuLog("[MANUAL] start, cap=%d", pwmCap);
  }
  manualL = l; manualR = r;
  lastManualMs = millis();
  manualCmds++;
  return "ok";
}

// Stops everything (both test and follower) and goes idle
static String stopAll() {
  mcuLog("[STOP] idle");
  if (mode == M_TEST) finishTest(T_ABORTED);
  mode = M_IDLE;
  motorsStop();
  applyBoost(false);
  return "ok";
}

static String calibrationReset() { calReset(); return "ok"; }

// Tuning over the Bridge: gains as integers x 1e-4 (kp 0.30 -> 3000, kd 0.012 s -> 120), speed in %.
// Applies immediately, also while following. Reply: "kp_e4,ki_e4,kd_e4,speed" as applied.
static float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

static String tuningString() {
  String s;
  s += (int)(kp * 1e4f + 0.5f); s += ",";
  s += (int)(ki * 1e4f + 0.5f); s += ",";
  s += (int)(kd * 1e4f + 0.5f); s += ",";
  s += speedPct;
  return s;
}

static String setTuning(int kpE4, int kiE4, int kdE4, int speed) {
  kp = clampf(kpE4 / 1e4f, 0, 5);
  ki = clampf(kiE4 / 1e4f, 0, 5);
  kd = clampf(kdE4 / 1e4f, 0, 1);
  int maxSp = boostEnabled ? 100 : 80;
  speedPct = speed < 10 ? 10 : (speed > maxSp ? maxSp : speed);
  integ = 0;
  mcuLog("[TUNE] kp=%d ki=%d kd=%d (x1e-4) speed=%d%%",
         (int)(kp * 1e4f + 0.5f), (int)(ki * 1e4f + 0.5f), (int)(kd * 1e4f + 0.5f), speedPct);
  return tuningString();
}

static String getTuning() { return tuningString(); }

static String encoderReset() {
  encCount[0] = encCount[1] = 0;
  encPrev[0] = encPrev[1] = 0;
  mcuLog("[ENC] reset");
  return "ok";
}

// Diagnostics for Bridge message size limits (see README, Learnings).
// bridge_probe(n): reply with n chars. bridge_echo_len(s): return the length of the received string.
static String bridgeProbe(int n) {
  if (n < 0) n = 0;
  if (n > 4096) n = 4096;
  String s;
  s.reserve(n);
  for (int i = 0; i < n; i++) s += (char)('a' + i % 26);
  return s;
}

static int bridgeEchoLen(String s) { return s.length(); }

void setup() {
  pinMode(PIN_ENA, OUTPUT); pinMode(PIN_ENB, OUTPUT);
  pinMode(PIN_IN1, OUTPUT); pinMode(PIN_IN2, OUTPUT);
  pinMode(PIN_IN3, OUTPUT); pinMode(PIN_IN4, OUTPUT);
  motorsStop();

  pinMode(PIN_ADC_CS, OUTPUT);   digitalWrite(PIN_ADC_CS, HIGH);
  pinMode(PIN_ADC_CLK, OUTPUT);  digitalWrite(PIN_ADC_CLK, LOW);
  pinMode(PIN_ADC_ADDR, OUTPUT); digitalWrite(PIN_ADC_ADDR, LOW);
  pinMode(PIN_ADC_DOUT, INPUT);

  pinMode(PIN_ENC_L, INPUT);           // speed module drives the line push-pull
  pinMode(PIN_ENC_R, INPUT);
  attachInterrupt(digitalPinToInterrupt(PIN_ENC_L), isrEncL, RISING);
  attachInterrupt(digitalPinToInterrupt(PIN_ENC_R), isrEncR, RISING);

  logRing.init();                    // before the first mcuLog()
  telemRing.init();
#if LOG_TO_MONITOR
  Monitor.begin(115200);             // before any Monitor.print, printing earlier hung the MCU
#endif
  calReset();
  Bridge.begin();
  Bridge.provide("get_state", getState);
  Bridge.provide("test_start", testStart);
  Bridge.provide("follow_start", followStart);
  Bridge.provide("manual_drive", manualDrive);
  Bridge.provide("stop_all", stopAll);
  Bridge.provide("cal_reset", calibrationReset);
  Bridge.provide("enc_reset", encoderReset);
  Bridge.provide("get_logs", getLogs);
  Bridge.provide("get_samples", getSamples);
  Bridge.provide("telemetry", telemetry);
  Bridge.provide("set_tuning", setTuning);
  Bridge.provide("get_tuning", getTuning);
  Bridge.provide("bridge_probe", bridgeProbe);
  Bridge.provide("bridge_echo_len", bridgeEchoLen);

  mcuLog("[BOOT] AlphaBot line follower ready (default mode: follow)");
  mcuLog("[BOOT] cap normal=%d boost=%d speed=%d%% vref=%dmV",
         PWM_CAP_NORMAL, PWM_CAP_BOOST, speedPct, (int)(ADC_VREF * 1000));
}

void loop() {
  static unsigned long lastSample = 0, lastLog = 0, lastEnc = 0, lastLoopMs = 0;
  static uint32_t loggedEnc[2] = {0, 0};
  static bool wdgTripped = false;
  unsigned long now = millis();
  // Diagnostics: report when loop() itself did not run for a while (thread starvation)
  if (lastLoopMs != 0 && now - lastLoopMs > LOOP_STALL_MS) mcuLog("[LOOP] stall %lu ms", now - lastLoopMs);
  lastLoopMs = now;

  if (now - lastSample >= SAMPLE_MS) {
    lastSample = now;
    readAll();

    // lastPollMs is written by the Bridge thread and may be newer than `now`, so compare signed
    bool alive = everPolled && ((long)(now - lastPollMs) <= (long)WATCHDOG_MS);
    if (mode != M_IDLE && !alive) {
      // Python side not polling: never drive motors blindly
      if (!wdgTripped) { mcuLog("[WDG] no poll from Python, motors held off"); wdgTripped = true; }
      motorsStop();
      if (mode == M_TEST) finishTest(T_ABORTED);
    } else {
      if (wdgTripped && alive) { mcuLog("[WDG] Python polling again"); wdgTripped = false; }
      if (mode == M_MANUAL && (long)(now - lastManualMs) > (long)MANUAL_TIMEOUT_MS) {
        mcuLog("[MANUAL] command timeout, stopped (last cmd %ld ms ago, %lu cmds)",
               (long)(now - lastManualMs), (unsigned long)manualCmds);
        motorsStop();
        mode = M_IDLE;
      }
      if (mode == M_FOLLOW) followTick();
      else if (mode == M_TEST) testTick();
      else if (mode == M_MANUAL) manualTick();
    }
    if (telemOn) telemSample();          // one sample per control tick, whatever the mode
  }

  if (now - lastEnc >= ENC_RATE_MS) {
    lastEnc = now;
    encUpdateRate();
  }

  if (now - lastLog >= LOG_PERIOD_MS) {
    lastLog = now;
    uint32_t eL = encCount[0], eR = encCount[1];
    if (eL != loggedEnc[0] || eR != loggedEnc[1]) {
      mcuLog("[ENC] L=%lu R=%lu rate=%u/%u per s lvl=%d/%d", (unsigned long)eL, (unsigned long)eR,
             encRate[0], encRate[1], digitalRead(PIN_ENC_L), digitalRead(PIN_ENC_R));
      loggedEnc[0] = eL; loggedEnc[1] = eR;
    }
    // Integers only (no %f), kept under LOG_LINE_MAX. Test state is logged on change by Python.
    mcuLog("[SENS] raw=%u %u %u %u %u line=%d pos=%d L=%d R=%d bat=%dmV%s mode=%s",
           sensors[0], sensors[1], sensors[2], sensors[3], sensors[4], lineFound ? 1 : 0,
           (int)(linePos * 1000), cmdL, cmdR, (int)(batteryV * 1000),
           batteryV < 7.0f ? " LOW" : "", modeName());
  }
}
