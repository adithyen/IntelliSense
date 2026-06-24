"""
╔══════════════════════════════════════════════════════════════════════════════╗
║    SENTINEL WATCH — HACKATHON EDITION (v4.0)                               ║
║    Multi-Sensor AI Safety & General Automation Platform                     ║
║    IEEE / College Hackathon — IoT + AI Track                               ║
╠══════════════════════════════════════════════════════════════════════════════╣
║  Hardware : ESP32 + MQ-2 + DHT22 + LM35 + PIR + Buzzer + LEDs + Relay     ║
║  AI       : MiniMax-M3 via NVIDIA NIM (primary) + Gemini (fallback)        ║
║  Stack    : Flask · Chart.js · Server-Sent Events · html2pdf               ║
╚══════════════════════════════════════════════════════════════════════════════╝

Architecture:
  ESP32  ──POST JSON──▶  /ingest  ──▶  SensorHub
                                           │
                              AnalyticsEngine (risk score, ETA, trend)
                                           │
                              RuleEngine (general IF-THEN, any sensor)
                                           │
                              GeminiAI / MiniMax (async, threaded)
                                           │
                              SSE /stream ──▶  Dashboard (5 tabs)

Quick Start:
    pip install flask requests google-genai
    python sentinel_server.py

Endpoints:
    /              → 5-tab live dashboard
    /ingest        → ESP32 POST JSON data
    /reading       → Legacy GET (backward compat)
    /stream        → SSE real-time event stream
    /api/status    → Current state JSON
    /api/history   → Alert history JSON
    /api/report    → Full session report (download)
    /api/config    → GET/POST threshold configuration
    /api/rules     → GET all automation rules
    /api/rules/add → POST add custom rule
    /api/rules/<id>/toggle → POST enable/disable rule
    /api/rules/<id>        → DELETE rule
    /api/scene/<id>        → POST activate scene
    /api/console           → POST AI console chat
"""

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 1 — IMPORTS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

from flask import Flask, request, Response, jsonify
import threading
import time
import json
import datetime
from collections import deque

# !! AI PRIMARY: MiniMax-M3 via NVIDIA NIM — replace key below if needed !!
import requests as http_requests
MINIMAX_API_KEY = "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"
MINIMAX_URL     = "https://integrate.api.nvidia.com/v1/chat/completions"
MINIMAX_MODEL   = "minimaxai/minimax-m3"

# !! AI FALLBACK: Google Gemini — replace key below if needed !!
GEMINI_API_KEY  = ""   # ← paste your Gemini key here (optional fallback)
try:
    from google import genai
    from google.genai import types as genai_types
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 2 — CONFIGURATION (all runtime-adjustable from Settings tab)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

config = {
    # ── Gas/Smoke thresholds (MQ-2 ADC, 0–4095) ──────────────────────────
    "T_SAFE_MAX":      500,    # ≤ this → SAFE (green)
    "T_WATCH_MAX":     900,    # ≤ this → WATCH (yellow)
    "T_WARNING_MAX":  1300,    # ≤ this → WARNING (orange) | above → CRITICAL (red)

    # ── Trend / rate detection ────────────────────────────────────────────
    "RISE_THRESHOLD":  150,    # ADC units rise across 15-reading window = "rising fast"
    "SUSTAIN_COUNT":     8,    # Readings above WATCH threshold to confirm sustained hazard

    # ── Timing ───────────────────────────────────────────────────────────
    "ALERT_COOLDOWN":   15,    # Seconds between AI analysis calls
    "MOTION_TIMEOUT":    8,    # Seconds no motion → room unoccupied

    # ── AI keys (settable at runtime from Settings tab) ───────────────────
    # !! Replace these keys here or from the dashboard Settings tab !!
    "MINIMAX_API_KEY": MINIMAX_API_KEY,
    "GEMINI_API_KEY":  GEMINI_API_KEY,
}

# ── Buffer & window sizes (not runtime-adjustable) ───────────────────────────
WINDOW_SIZE  = 15    # Analytics rolling window (readings)
TREND_SIZE   = 300   # Chart data buffer (points)
HISTORY_SIZE = 100   # Alert history log (events)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 3 — RUNTIME STATE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

# ── Sensor rolling windows ────────────────────────────────────────────────────
gas_readings  = deque(maxlen=WINDOW_SIZE)
temp_readings = deque(maxlen=WINDOW_SIZE)
hum_readings  = deque(maxlen=WINDOW_SIZE)

# ── Chart trend buffers ───────────────────────────────────────────────────────
trend_gas     = deque(maxlen=TREND_SIZE)
trend_temp    = deque(maxlen=TREND_SIZE)
trend_hum     = deque(maxlen=TREND_SIZE)

# ── Alert history log ─────────────────────────────────────────────────────────
alert_history = deque(maxlen=HISTORY_SIZE)

# ── Thread safety ─────────────────────────────────────────────────────────────
lock          = threading.Lock()
server_start  = time.time()

# ── Physical output state (what ESP32 should currently have active) ───────────
#    relay_1 / relay_2 are optional — ESP32 ignores them gracefully if not wired
outputs = {
    "buzzer":     False,
    "led_red":    False,
    "led_yellow": False,
    "led_green":  False,
    "relay_1":    False,   # Cooling / fan control (optional relay)
    "relay_2":    False,   # Exhaust / alarm relay (optional relay)
}

# ── Main sensor & system state ────────────────────────────────────────────────
sensor_state = {
    # Live sensor readings
    "gas":             0,
    "temp":            0.0,
    "humidity":        0.0,
    "motion":          0,
    "rssi":            0,
    "device_uptime":   0,
    "esp32_connected": False,
    "last_seen":       0,

    # Derived analytics
    "motion_absent_seconds": 0.0,
    "gas_rate":   0,
    "gas_avg":    0,
    "gas_peak":   0,
    "temp_avg":   0.0,
    "hum_avg":    0.0,

    # Risk assessment
    "level":       "SAFE",
    "risk_score":  0,
    "eta_critical": None,
    "sustained":   0,

    # AI analysis
    "ai_classification": "SAFE",
    "ai_cause":          "—",
    "ai_severity":       "—",
    "ai_action":         "—",
    "ai_prediction":     "—",
    "ai_last_update":    0,
    "ai_busy":           False,
    "ai_error":          "",
    "last_alert_time":   0,

    # Automation
    "active_scene":    "home_mode",
    "triggered_rules": [],
}

last_motion_time = time.time()


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 4 — AUTOMATION RULE ENGINE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#
#  Each rule structure:
#    id          : unique string identifier
#    name        : display name
#    enabled     : bool
#    category    : "safety" | "automation" | "comfort" | "custom"
#    description : human-readable description
#    conditions  : list of {sensor, op, value}
#                  sensor:  gas | temp | humidity | motion | gas_rate | sustained
#                           risk_score | level | motion_absent_seconds | time_hour
#                  op:      > | < | >= | <= | == | != | in | between
#                  value:   number | string | list (for 'in') | [lo,hi] (for 'between')
#    logic       : "AND" | "OR"
#    actions     : list of {output, state}
#                  output:  buzzer | led_red | led_yellow | led_green | relay_1 | relay_2
#                           ai_alert | notification
#                  state:   true | false
#    cooldown    : seconds before rule can re-trigger
#    last_triggered, trigger_count: managed automatically

DEFAULT_RULES = [
    {
        "id": "r_gas_critical",
        "name": "Gas Critical — Full Alert",
        "enabled": True,
        "category": "safety",
        "description": "Activates buzzer, red LED, and exhaust relay when gas hits CRITICAL",
        "conditions": [{"sensor": "level", "op": "==", "value": "CRITICAL"}],
        "logic": "AND",
        "actions": [
            {"output": "buzzer",   "state": True},
            {"output": "led_red",  "state": True},
            {"output": "relay_2",  "state": True},
            {"output": "ai_alert", "state": True},
        ],
        "cooldown": 15,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_gas_warning",
        "name": "Gas Warning — Yellow Alert",
        "enabled": True,
        "category": "safety",
        "description": "Yellow LED + AI analysis when gas reaches WARNING level",
        "conditions": [{"sensor": "level", "op": "in", "value": ["WARNING", "CRITICAL"]}],
        "logic": "AND",
        "actions": [
            {"output": "led_yellow", "state": True},
            {"output": "ai_alert",   "state": True},
        ],
        "cooldown": 20,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_gas_watch",
        "name": "Gas Watch — Early Indicator",
        "enabled": True,
        "category": "safety",
        "description": "Subtle yellow LED pulse when gas enters WATCH range (early warning)",
        "conditions": [{"sensor": "level", "op": "==", "value": "WATCH"}],
        "logic": "AND",
        "actions": [{"output": "led_yellow", "state": True}],
        "cooldown": 30,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_temp_cooling",
        "name": "Temperature — Cooling Activation",
        "enabled": True,
        "category": "automation",
        "description": "Turns on cooling relay (fan/AC) and green LED when temp > 28°C",
        "conditions": [{"sensor": "temp", "op": ">", "value": 28.0}],
        "logic": "AND",
        "actions": [
            {"output": "led_green", "state": True},
            {"output": "relay_1",   "state": True},
        ],
        "cooldown": 30,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_no_motion_power",
        "name": "Presence — Device Power Off",
        "enabled": True,
        "category": "automation",
        "description": "Signals room unoccupied: yellow LED + cuts relay_2 after 8s no motion",
        "conditions": [{"sensor": "motion_absent_seconds", "op": ">", "value": 8.0}],
        "logic": "AND",
        "actions": [{"output": "led_yellow", "state": True}],
        "cooldown": 5,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_fire_multisensor",
        "name": "Fire Risk — Multi-Sensor Fusion",
        "enabled": True,
        "category": "safety",
        "description": "Gas + high temp simultaneously = elevated fire risk. Full alert.",
        "conditions": [
            {"sensor": "gas",  "op": ">", "value": 500},
            {"sensor": "temp", "op": ">", "value": 35.0},
        ],
        "logic": "AND",
        "actions": [
            {"output": "buzzer",   "state": True},
            {"output": "led_red",  "state": True},
            {"output": "relay_2",  "state": True},
            {"output": "ai_alert", "state": True},
        ],
        "cooldown": 20,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_dry_air_risk",
        "name": "Dry Air + Gas — Fire Amplifier",
        "enabled": True,
        "category": "safety",
        "description": "Low humidity + moderate gas = amplified fire hazard. Alert at lower threshold.",
        "conditions": [
            {"sensor": "humidity", "op": "<", "value": 30.0},
            {"sensor": "gas",      "op": ">", "value": 300},
        ],
        "logic": "AND",
        "actions": [
            {"output": "led_red",  "state": True},
            {"output": "ai_alert", "state": True},
        ],
        "cooldown": 20,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_rapid_rise",
        "name": "Rapid Gas Rise — Trend Alert",
        "enabled": True,
        "category": "safety",
        "description": "Gas concentration rising at dangerous rate (trend-based, not threshold)",
        "conditions": [{"sensor": "gas_rate", "op": ">", "value": 150}],
        "logic": "AND",
        "actions": [
            {"output": "led_yellow", "state": True},
            {"output": "ai_alert",   "state": True},
        ],
        "cooldown": 15,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_high_risk_score",
        "name": "Risk Score — Composite Hazard",
        "enabled": True,
        "category": "safety",
        "description": "Composite risk score (gas + temp + rate + humidity) exceeds 70/100",
        "conditions": [{"sensor": "risk_score", "op": ">", "value": 70}],
        "logic": "AND",
        "actions": [
            {"output": "led_red",  "state": True},
            {"output": "buzzer",   "state": True},
            {"output": "ai_alert", "state": True},
        ],
        "cooldown": 20,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_night_motion",
        "name": "Night Mode — Motion Detected",
        "enabled": False,
        "category": "comfort",
        "description": "Gentle green light when motion detected between 22:00–06:00",
        "conditions": [
            {"sensor": "time_hour", "op": "between", "value": [22, 6]},
            {"sensor": "motion",    "op": "==",       "value": 1},
        ],
        "logic": "AND",
        "actions": [{"output": "led_green", "state": True}],
        "cooldown": 30,
        "last_triggered": 0,
        "trigger_count": 0,
    },
    {
        "id": "r_safe_all_clear",
        "name": "All Clear — Safe Indicator",
        "enabled": True,
        "category": "comfort",
        "description": "Steady green LED when level is SAFE and no one is absent",
        "conditions": [
            {"sensor": "level",  "op": "==", "value": "SAFE"},
            {"sensor": "motion_absent_seconds", "op": "<=", "value": 8.0},
        ],
        "logic": "AND",
        "actions": [{"output": "led_green", "state": True}],
        "cooldown": 10,
        "last_triggered": 0,
        "trigger_count": 0,
    },
]

automation_rules = [dict(r) for r in DEFAULT_RULES]


def evaluate_condition(cond, state):
    """Evaluate a single rule condition against current sensor state."""
    sensor = cond.get("sensor", "")
    op     = cond.get("op", ">")
    value  = cond.get("value", 0)

    if sensor == "time_hour":
        actual = datetime.datetime.now().hour
    elif sensor in state:
        actual = state[sensor]
    else:
        return False

    try:
        if op == ">":      return actual > value
        if op == "<":      return actual < value
        if op == ">=":     return actual >= value
        if op == "<=":     return actual <= value
        if op == "==":     return actual == value
        if op == "!=":     return actual != value
        if op == "in":     return actual in value
        if op == "between":
            lo, hi = value[0], value[1]
            if lo <= hi:
                return lo <= actual <= hi
            else:            # wraps midnight e.g. [22, 6]
                return actual >= lo or actual <= hi
    except Exception:
        return False
    return False


def evaluate_rules(eval_state):
    """
    Run all enabled automation rules against current eval_state.
    Returns (merged_outputs dict, list of triggered rule names).
    """
    now = time.time()
    merged = {k: False for k in outputs}
    merged["_ai_alert"] = False
    triggered_names = []

    for rule in automation_rules:
        if not rule.get("enabled", True):
            continue
        if (now - rule.get("last_triggered", 0)) < rule.get("cooldown", 0):
            continue

        conds   = rule.get("conditions", [])
        results = [evaluate_condition(c, eval_state) for c in conds]
        if not results:
            continue

        logic    = rule.get("logic", "AND")
        triggered = all(results) if logic == "AND" else any(results)

        if triggered:
            rule["last_triggered"] = now
            rule["trigger_count"]  = rule.get("trigger_count", 0) + 1
            triggered_names.append(rule["name"])

            for action in rule.get("actions", []):
                out   = action.get("output", "")
                state = action.get("state", True)
                if out == "ai_alert" and state:
                    merged["_ai_alert"] = True
                elif out in merged and state:
                    merged[out] = True   # ON wins; rules can't force-OFF another rule's ON

    return merged, triggered_names


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 5 — SCENES
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

SCENES = {
    "home_mode": {
        "name":        "🏠 Home Mode",
        "description": "Standard operation — all sensors active, default thresholds",
        "color":       "#3b82f6",
        "thresholds": {"T_SAFE_MAX": 500, "T_WATCH_MAX": 900, "T_WARNING_MAX": 1300},
        "rules_enabled": [
            "r_gas_critical", "r_gas_warning", "r_gas_watch",
            "r_temp_cooling", "r_no_motion_power", "r_fire_multisensor",
            "r_dry_air_risk", "r_rapid_rise", "r_high_risk_score", "r_safe_all_clear",
        ],
    },
    "night_mode": {
        "name":        "🌙 Night Mode",
        "description": "Sensitive monitoring — lower thresholds, buzzer only on CRITICAL",
        "color":       "#8b5cf6",
        "thresholds": {"T_SAFE_MAX": 400, "T_WATCH_MAX": 700, "T_WARNING_MAX": 1000},
        "rules_enabled": [
            "r_gas_critical", "r_gas_warning", "r_fire_multisensor",
            "r_rapid_rise", "r_night_motion", "r_safe_all_clear",
        ],
    },
    "away_mode": {
        "name":        "🚪 Away Mode",
        "description": "Maximum sensitivity — all thresholds lowered, everything alert-active",
        "color":       "#f59e0b",
        "thresholds": {"T_SAFE_MAX": 350, "T_WATCH_MAX": 600, "T_WARNING_MAX": 900},
        "rules_enabled": [
            "r_gas_critical", "r_gas_warning", "r_gas_watch",
            "r_fire_multisensor", "r_dry_air_risk", "r_rapid_rise",
            "r_high_risk_score",
        ],
    },
    "demo_mode": {
        "name":        "🧪 Demo Mode",
        "description": "Low thresholds for live demonstration — triggers easily with smoke",
        "color":       "#06b6d4",
        "thresholds": {"T_SAFE_MAX": 100, "T_WATCH_MAX": 200, "T_WARNING_MAX": 350},
        "rules_enabled": [
            "r_gas_critical", "r_gas_warning", "r_gas_watch",
            "r_temp_cooling", "r_fire_multisensor", "r_rapid_rise",
        ],
    },
    "lab_mode": {
        "name":        "🔬 Lab / Calibration Mode",
        "description": "Maximized thresholds for safe calibration — no automation triggers",
        "color":       "#64748b",
        "thresholds": {"T_SAFE_MAX": 2000, "T_WATCH_MAX": 3000, "T_WARNING_MAX": 3800},
        "rules_enabled": [],
    },
}


def apply_scene(scene_id):
    """Apply a scene: update thresholds and enable/disable appropriate rules."""
    global automation_rules
    if scene_id not in SCENES:
        return False
    scene = SCENES[scene_id]
    enabled_ids = set(scene.get("rules_enabled", []))
    with lock:
        config.update(scene["thresholds"])
        sensor_state["active_scene"] = scene_id
        for rule in automation_rules:
            rule["enabled"] = rule["id"] in enabled_ids
    return True


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 6 — ANALYTICS ENGINE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def compute_analytics(gas, temp, humidity):
    """
    Compute composite risk score, alert level, ETA to critical, and trend metrics.
    Returns analytics dict used by both the rule engine and AI module.
    """
    cfg = config
    vals = list(gas_readings)
    n    = len(vals)

    # ── Trend metrics ──────────────────────────────────────────────────────
    gas_rate  = int(vals[-1] - vals[0]) if n >= 2 else 0
    gas_avg   = int(sum(vals) / n)       if n > 0  else gas
    gas_peak  = max(vals)                if n > 0  else gas
    sustained = sum(1 for v in vals if v >= cfg["T_WATCH_MAX"])

    t_vals   = list(temp_readings)
    temp_avg = round(sum(t_vals) / len(t_vals), 1) if t_vals else temp

    h_vals  = list(hum_readings)
    hum_avg = round(sum(h_vals) / len(h_vals), 1)  if h_vals else humidity

    # ── Alert level ────────────────────────────────────────────────────────
    if gas >= cfg["T_WARNING_MAX"]:   level = "CRITICAL"
    elif gas >= cfg["T_WATCH_MAX"]:   level = "WARNING"
    elif gas >= cfg["T_SAFE_MAX"]:    level = "WATCH"
    else:                             level = "SAFE"

    # ── Composite risk score 0–100 ─────────────────────────────────────────
    # Gas concentration  (40%) — main signal
    c_gas  = min(gas / 4095.0, 1.0)
    # Rate of rise       (30%) — early warning amplifier
    c_rise = min(max(gas_rate, 0) / 600.0, 1.0)
    # Sustained count    (15%) — confirms genuine trend vs spike
    c_sus  = min(sustained / max(WINDOW_SIZE, 1), 1.0)
    # Temperature        (10%) — fire risk modifier
    c_temp = min(max(temp - 20.0, 0.0) / 40.0, 1.0)
    # Humidity (inverse) (5%)  — dry air = amplified fire risk
    c_hum  = max(0.0, (60.0 - humidity) / 60.0) if humidity > 0 else 0.5

    risk_score = int(
        (c_gas * 0.40 + c_rise * 0.30 + c_sus * 0.15 + c_temp * 0.10 + c_hum * 0.05) * 100
    )
    risk_score = min(max(risk_score, 0), 100)

    # ── ETA to CRITICAL (linear extrapolation) ─────────────────────────────
    eta_critical = None
    if gas_rate > 0 and n >= 2 and gas < cfg["T_WARNING_MAX"]:
        # Each reading is ~300ms; rate is units per window
        units_per_second = (gas_rate / max(n - 1, 1)) * (1.0 / 0.3)
        if units_per_second > 0:
            seconds = (cfg["T_WARNING_MAX"] - gas) / units_per_second
            eta_critical = max(0, round(seconds))

    # ── Hazard confirmed (sustained + rising) ─────────────────────────────
    is_hazard = (
        n >= WINDOW_SIZE and
        gas_rate > cfg["RISE_THRESHOLD"] and
        sustained >= cfg["SUSTAIN_COUNT"]
    )

    return {
        "gas_rate": gas_rate, "gas_avg": gas_avg, "gas_peak": gas_peak,
        "temp_avg": temp_avg, "hum_avg": hum_avg,
        "sustained": sustained, "level": level,
        "risk_score": risk_score, "eta_critical": eta_critical,
        "is_hazard": is_hazard,
    }


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 7 — AI MODULE
# !! To swap AI provider, see call_minimax() and call_gemini() below !!
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def call_minimax(messages, max_tokens=512, temperature=0.2):
    """
    !! AI PROVIDER (PRIMARY): MiniMax-M3 via NVIDIA NIM free endpoint !!
    !! Replace MINIMAX_API_KEY at top of file or via Settings tab      !!
    """
    key = config.get("MINIMAX_API_KEY", MINIMAX_API_KEY)
    if not key:
        raise RuntimeError("MiniMax API key not configured")
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept":        "application/json",
        "Content-Type":  "application/json",
    }
    payload = {
        "model":       MINIMAX_MODEL,
        "messages":    messages,
        "max_tokens":  max_tokens,
        "temperature": temperature,
        "top_p":       0.95,
        "stream":      False,
    }
    resp = http_requests.post(MINIMAX_URL, headers=headers, json=payload, timeout=20)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def call_gemini_fallback(prompt_text):
    """
    !! AI PROVIDER (FALLBACK): Google Gemini Flash             !!
    !! Replace GEMINI_API_KEY at top of file or Settings tab   !!
    !! Requires: pip install google-genai                       !!
    """
    if not GEMINI_AVAILABLE:
        raise RuntimeError("google-genai not installed — run: pip install google-genai")
    key = config.get("GEMINI_API_KEY", "")
    if not key:
        raise RuntimeError("Gemini API key not set")
    client = genai.Client(api_key=key)
    r = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=prompt_text,
        config=genai_types.GenerateContentConfig(temperature=0.2, max_output_tokens=400),
    )
    return r.text.strip()


def build_hazard_prompt(state, analytics):
    """Build a rich, context-aware hazard analysis prompt for MiniMax/Gemini."""
    triggered = ", ".join(state.get("triggered_rules", [])) or "None"
    return (
        "You are the AI safety core of Sentinel Watch, an IoT multi-sensor hazard alert platform.\n\n"
        "LIVE SENSOR DATA:\n"
        f"  Gas/Smoke (MQ-2 ADC 0–4095): {state['gas']}\n"
        f"  Temperature: {state['temp']:.1f}°C\n"
        f"  Humidity: {state['humidity']:.1f}%\n"
        f"  Motion: {'Detected' if state['motion'] else 'Not detected'} "
        f"(absent {state['motion_absent_seconds']:.0f}s)\n\n"
        "ANALYTICS (15-reading rolling window):\n"
        f"  Rate of Rise: +{analytics['gas_rate']} ADC units\n"
        f"  Window Average: {analytics['gas_avg']} | Session Peak: {analytics['gas_peak']}\n"
        f"  Sustained above watch: {analytics['sustained']}/{WINDOW_SIZE} readings\n"
        f"  Composite Risk Score: {analytics['risk_score']}/100\n"
        f"  ETA to CRITICAL: {str(analytics['eta_critical'])+'s' if analytics['eta_critical'] is not None else 'N/A'}\n\n"
        f"THRESHOLDS: SAFE<{config['T_SAFE_MAX']} | WATCH<{config['T_WATCH_MAX']} "
        f"| WARNING<{config['T_WARNING_MAX']} | CRITICAL≥{config['T_WARNING_MAX']}\n"
        f"COMPUTED LEVEL: {analytics['level']}\n"
        f"TRIGGERED RULES: {triggered}\n\n"
        "Respond in EXACTLY this format (no markdown, no extra lines):\n"
        "CLASSIFICATION: [SAFE | WATCH | WARNING | CRITICAL]\n"
        "CAUSE: [One sentence — physical cause e.g. gas leak, smoke, cooking fumes, fire onset]\n"
        "SEVERITY: [One sentence — quantify risk using rate, peak, and risk score]\n"
        "ACTION: [One imperative sentence — most important action right now]\n"
        "PREDICTION: [One sentence — consequence if ignored for 60 seconds]"
    )


def build_console_messages(user_message, state, analytics):
    """Build AI Console chat messages with live sensor context injected."""
    context = (
        f"[SENTINEL WATCH — Live Context at {datetime.datetime.now().strftime('%H:%M:%S')}]\n"
        f"Gas: {state['gas']} ADC | Temp: {state['temp']:.1f}°C | "
        f"Humidity: {state['humidity']:.1f}% | Motion: {'Yes' if state['motion'] else 'No'}\n"
        f"Level: {analytics['level']} | Risk Score: {analytics['risk_score']}/100 | "
        f"Rate of Rise: +{analytics['gas_rate']} | Scene: {state['active_scene']}\n"
    )
    return [
        {
            "role": "system",
            "content": (
                "You are Sentinel Watch's AI assistant — an expert in IoT safety systems, "
                "gas/smoke hazard detection, and smart home automation. You help users "
                "understand their sensor data and take the right action. Be concise, precise, "
                "and always reference the actual sensor values provided in context."
            ),
        },
        {"role": "user", "content": context + "\nUser: " + user_message},
    ]


def parse_ai_response(text):
    """Parse the structured 5-field AI response into a dict."""
    result = {
        "raw": text, "classification": "—", "cause": "—",
        "severity": "—", "action": "—", "prediction": "—",
    }
    for line in (text or "").split("\n"):
        idx = line.find(":")
        if idx > 0:
            key = line[:idx].strip().lower()
            val = line[idx + 1:].strip()
            if key in result:
                result[key] = val
    return result


def call_ai_async(state_snapshot, analytics_snapshot):
    """
    Background thread: call AI, parse response, update sensor_state + alert_history.
    Tries MiniMax-M3 first; falls back to Gemini if it fails.
    """
    try:
        prompt = build_hazard_prompt(state_snapshot, analytics_snapshot)

        # !! Try MiniMax-M3 (NVIDIA NIM) first !!
        raw = None
        try:
            raw = call_minimax([{"role": "user", "content": prompt}], max_tokens=400, temperature=0.2)
        except Exception as minimax_err:
            print(f"[AI] MiniMax failed: {minimax_err} — trying Gemini fallback")
            # !! Fallback to Google Gemini !!
            try:
                raw = call_gemini_fallback(prompt)
            except Exception as gemini_err:
                print(f"[AI] Gemini also failed: {gemini_err} — using static fallback")
                raw = (
                    f"CLASSIFICATION: {analytics_snapshot['level']}\n"
                    f"CAUSE: Elevated gas/smoke concentration detected (AI temporarily unavailable).\n"
                    f"SEVERITY: Peak {analytics_snapshot['gas_peak']}, rate +{analytics_snapshot['gas_rate']}, "
                    f"risk {analytics_snapshot['risk_score']}/100.\n"
                    f"ACTION: Inspect the area immediately and ventilate if gas detected.\n"
                    f"PREDICTION: Continued inaction risks dangerous concentration buildup."
                )

        parsed = parse_ai_response(raw)
        now = time.time()

        with lock:
            sensor_state.update({
                "ai_classification": parsed.get("classification", "—"),
                "ai_cause":          parsed.get("cause",          "—"),
                "ai_severity":       parsed.get("severity",       "—"),
                "ai_action":         parsed.get("action",         "—"),
                "ai_prediction":     parsed.get("prediction",     "—"),
                "ai_last_update":    now,
                "ai_busy":           False,
                "ai_error":          "",
                "last_alert_time":   now,
            })
            alert_history.appendleft({
                "ts":     datetime.datetime.now().strftime("%H:%M:%S"),
                "level":  analytics_snapshot["level"],
                "gas":    state_snapshot["gas"],
                "temp":   state_snapshot["temp"],
                "hum":    state_snapshot["humidity"],
                "risk":   analytics_snapshot["risk_score"],
                "cause":  parsed.get("cause", ""),
                "action": parsed.get("action", ""),
                "raw":    raw,
            })

    except Exception as e:
        with lock:
            sensor_state["ai_busy"]  = False
            sensor_state["ai_error"] = str(e)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 8 — SENSOR DATA PROCESSING PIPELINE
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def process_sensor_data(gas, temp, humidity, motion, rssi=0, dev_uptime=0):
    """
    Main processing pipeline:
    1. Update rolling windows
    2. Compute analytics
    3. Build evaluation state
    4. Evaluate automation rules
    5. Trigger AI if needed
    6. Update global state
    Returns (analytics, output_commands)
    """
    global last_motion_time

    now = time.time()

    # ── 1. Update rolling windows & trend buffers ─────────────────────────
    gas_readings.append(gas)
    temp_readings.append(temp)
    hum_readings.append(humidity)

    elapsed = round(now - server_start, 1)
    trend_gas.append( {"t": elapsed, "v": gas})
    trend_temp.append({"t": elapsed, "v": temp})
    trend_hum.append( {"t": elapsed, "v": humidity})

    # ── 2. Motion tracking ────────────────────────────────────────────────
    if motion:
        last_motion_time = now
    motion_absent = round(now - last_motion_time, 1)

    # ── 3. Analytics ──────────────────────────────────────────────────────
    analytics = compute_analytics(gas, temp, humidity)

    # ── 4. Build full evaluation state for rule engine ────────────────────
    eval_state = {
        **sensor_state,
        "gas":                   gas,
        "temp":                  temp,
        "humidity":              humidity,
        "motion":                motion,
        "motion_absent_seconds": motion_absent,
        "gas_rate":              analytics["gas_rate"],
        "sustained":             analytics["sustained"],
        "level":                 analytics["level"],
        "risk_score":            analytics["risk_score"],
        "time_hour":             datetime.datetime.now().hour,
    }

    # ── 5. Evaluate automation rules ──────────────────────────────────────
    new_outputs, triggered_names = evaluate_rules(eval_state)
    ai_requested = new_outputs.pop("_ai_alert", False)

    # ── 6. Update global state (thread-safe) ──────────────────────────────
    with lock:
        sensor_state.update({
            "gas":                   gas,
            "temp":                  temp,
            "humidity":              humidity,
            "motion":                motion,
            "rssi":                  rssi,
            "device_uptime":         dev_uptime,
            "esp32_connected":       True,
            "last_seen":             now,
            "motion_absent_seconds": motion_absent,
            "gas_rate":              analytics["gas_rate"],
            "gas_avg":               analytics["gas_avg"],
            "gas_peak":              analytics["gas_peak"],
            "temp_avg":              analytics["temp_avg"],
            "hum_avg":               analytics["hum_avg"],
            "sustained":             analytics["sustained"],
            "level":                 analytics["level"],
            "risk_score":            analytics["risk_score"],
            "eta_critical":          analytics["eta_critical"],
            "triggered_rules":       triggered_names,
        })

        # Apply new output states
        for k, v in new_outputs.items():
            if k in outputs:
                outputs[k] = v

        # If SAFE and no rules triggered, clear all outputs
        if analytics["level"] == "SAFE" and not triggered_names:
            for k in outputs:
                outputs[k] = False
            sensor_state["ai_classification"] = "SAFE"

        # Trigger AI (async) if any rule requested it and cooldown passed
        if ai_requested and not sensor_state["ai_busy"]:
            since_last = now - sensor_state.get("last_alert_time", 0)
            if since_last > config["ALERT_COOLDOWN"]:
                sensor_state["ai_busy"] = True
                state_snap     = dict(sensor_state)
                analytics_snap = dict(analytics)
                threading.Thread(
                    target=call_ai_async,
                    args=(state_snap, analytics_snap),
                    daemon=True
                ).start()

    return analytics, dict(outputs)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 9 — FLASK APP & API ROUTES
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

app = Flask(__name__)


@app.route("/ingest", methods=["POST"])
def ingest():
    """Primary endpoint — ESP32 sends JSON POST with all sensor data."""
    data       = request.get_json(force=True, silent=True) or {}
    gas        = int(data.get("gas",      data.get("value", 0)))
    temp       = float(data.get("temp",      0.0))
    humidity   = float(data.get("humidity",  50.0))
    motion     = int(data.get("motion",   0))
    rssi       = int(data.get("rssi",     0))
    dev_uptime = int(data.get("uptime",   0))

    analytics, out = process_sensor_data(gas, temp, humidity, motion, rssi, dev_uptime)

    # Return commands to ESP32 — relay fields are optional; ESP32 ignores if not wired
    return jsonify({
        "buzzer":     out["buzzer"],
        "led_red":    out["led_red"],
        "led_yellow": out["led_yellow"],
        "led_green":  out["led_green"],
        "relay_1":    out["relay_1"],
        "relay_2":    out["relay_2"],
        "level":      analytics["level"],
        "risk":       analytics["risk_score"],
    })


@app.route("/reading")
def reading_get():
    """Legacy GET endpoint — backward compat with old firmware / manual testing."""
    gas        = int(float(request.args.get("gas",      request.args.get("value", 0))))
    temp       = float(request.args.get("temp",       0.0))
    humidity   = float(request.args.get("humidity",   50.0))
    motion     = int(float(request.args.get("motion", 0)))
    rssi       = int(request.args.get("rssi",         0))
    dev_uptime = int(request.args.get("uptime",       0))

    analytics, out = process_sensor_data(gas, temp, humidity, motion, rssi, dev_uptime)

    # Legacy 3-value response for old ESP32 firmware: HAZARD,AC,DEVICE
    hazard = 1 if analytics["level"] in ("WARNING", "CRITICAL") else 0
    ac     = 1 if out["relay_1"] else 0
    device = 1 if out["led_yellow"] else 0
    return f"{hazard},{ac},{device}"


@app.route("/stream")
def stream():
    """Server-Sent Events stream — dashboard polls this for all live data."""
    def gen():
        while True:
            with lock:
                payload = {
                    **{k: v for k, v in sensor_state.items() if k != "last_alert_time"},
                    "outputs":       dict(outputs),
                    "server_uptime": round(time.time() - server_start),
                    "trend_gas":     list(trend_gas)[-80:],
                    "trend_temp":    list(trend_temp)[-80:],
                    "trend_hum":     list(trend_hum)[-80:],
                    "reading_count": len(trend_gas),
                    "config":        {k: v for k, v in config.items() if "KEY" not in k},
                    "rules": [{
                        "id":          r["id"],
                        "name":        r["name"],
                        "enabled":     r["enabled"],
                        "category":    r.get("category", ""),
                        "description": r.get("description", ""),
                        "trigger_count": r.get("trigger_count", 0),
                        "last_triggered": r.get("last_triggered", 0),
                        "conditions":  r["conditions"],
                        "actions":     r["actions"],
                        "cooldown":    r.get("cooldown", 0),
                    } for r in automation_rules],
                    "scenes": {k: {
                        "name":        v["name"],
                        "description": v["description"],
                        "color":       v.get("color", "#3b82f6"),
                    } for k, v in SCENES.items()},
                    "alert_history": list(alert_history)[:25],
                }
            yield f"data: {json.dumps(payload)}\n\n"
            time.sleep(0.4)

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/api/config", methods=["GET", "POST"])
def api_config():
    if request.method == "GET":
        return jsonify({k: ("***" if "KEY" in k and v else v) for k, v in config.items()})
    data    = request.get_json(force=True, silent=True) or {}
    allowed = {
        "T_SAFE_MAX", "T_WATCH_MAX", "T_WARNING_MAX",
        "RISE_THRESHOLD", "SUSTAIN_COUNT", "ALERT_COOLDOWN", "MOTION_TIMEOUT",
        "MINIMAX_API_KEY", "GEMINI_API_KEY",
    }
    with lock:
        for k, v in data.items():
            if k in allowed:
                if "KEY" in k:
                    s = str(v).strip()
                    if s and not s.startswith("***"):
                        config[k] = s
                else:
                    try:
                        config[k] = int(v)
                    except (TypeError, ValueError):
                        config[k] = v
    return jsonify({"ok": True})


@app.route("/api/rules", methods=["GET"])
def get_rules():
    return jsonify(automation_rules)


@app.route("/api/rules/add", methods=["POST"])
def add_rule():
    data    = request.get_json(force=True, silent=True) or {}
    rule_id = f"r_custom_{int(time.time())}"
    new_rule = {
        "id":          rule_id,
        "name":        data.get("name", "Custom Rule"),
        "enabled":     True,
        "category":    "custom",
        "description": data.get("description", ""),
        "conditions":  data.get("conditions", []),
        "logic":       data.get("logic", "AND"),
        "actions":     data.get("actions", []),
        "cooldown":    int(data.get("cooldown", 15)),
        "last_triggered": 0,
        "trigger_count":  0,
    }
    with lock:
        automation_rules.append(new_rule)
    return jsonify({"ok": True, "id": rule_id})


@app.route("/api/rules/<rule_id>/toggle", methods=["POST"])
def toggle_rule(rule_id):
    with lock:
        for rule in automation_rules:
            if rule["id"] == rule_id:
                rule["enabled"] = not rule["enabled"]
                return jsonify({"ok": True, "enabled": rule["enabled"]})
    return jsonify({"ok": False, "error": "Rule not found"}), 404


@app.route("/api/rules/<rule_id>", methods=["DELETE"])
def delete_rule(rule_id):
    global automation_rules
    with lock:
        automation_rules = [r for r in automation_rules if r["id"] != rule_id]
    return jsonify({"ok": True})


@app.route("/api/scene/<scene_id>", methods=["POST"])
def activate_scene(scene_id):
    if apply_scene(scene_id):
        return jsonify({"ok": True, "scene": SCENES[scene_id]["name"]})
    return jsonify({"ok": False, "error": "Unknown scene"}), 404


@app.route("/api/console", methods=["POST"])
def ai_console():
    """AI Console endpoint — free-text chat with MiniMax using live sensor context."""
    data     = request.get_json(force=True, silent=True) or {}
    user_msg = data.get("message", "").strip()
    if not user_msg:
        return jsonify({"error": "Empty message"}), 400

    with lock:
        state_snap = dict(sensor_state)
        analytics_snap = {
            "level":      sensor_state["level"],
            "risk_score": sensor_state["risk_score"],
            "gas_rate":   sensor_state["gas_rate"],
            "gas_peak":   sensor_state["gas_peak"],
        }

    messages = build_console_messages(user_msg, state_snap, analytics_snap)

    try:
        reply = call_minimax(messages, max_tokens=700, temperature=0.6)
    except Exception as minimax_err:
        try:
            prompt_text = messages[-1]["content"]
            reply = call_gemini_fallback(prompt_text)
        except Exception as gemini_err:
            reply = f"AI unavailable: {minimax_err}. Please check your API key in Settings."

    return jsonify({
        "reply":   reply,
        "context": {
            "level":   state_snap["level"],
            "gas":     state_snap["gas"],
            "temp":    state_snap["temp"],
            "humidity": state_snap["humidity"],
            "risk":    state_snap["risk_score"],
        },
    })


@app.route("/api/status")
def api_status():
    with lock:
        return jsonify({
            **{k: v for k, v in sensor_state.items() if k != "last_alert_time"},
            "outputs":       dict(outputs),
            "server_uptime": round(time.time() - server_start),
            "config":        {k: v for k, v in config.items() if "KEY" not in k},
        })


@app.route("/api/history")
def api_history():
    with lock:
        return jsonify(list(alert_history))


@app.route("/api/report")
def api_report():
    with lock:
        report = {
            "generated_at":    datetime.datetime.now().isoformat(),
            "server_uptime_s": round(time.time() - server_start),
            "total_readings":  len(trend_gas),
            "total_alerts":    len(alert_history),
            "config":          {k: v for k, v in config.items() if "KEY" not in k},
            "current_state":   {k: v for k, v in sensor_state.items() if k != "last_alert_time"},
            "outputs":         dict(outputs),
            "alert_history":   list(alert_history),
            "automation_rules": [{
                "id": r["id"], "name": r["name"], "enabled": r["enabled"],
                "trigger_count": r.get("trigger_count", 0),
                "conditions": r["conditions"], "actions": r["actions"],
            } for r in automation_rules],
        }
    resp = Response(json.dumps(report, indent=2), mimetype="application/json")
    resp.headers["Content-Disposition"] = "attachment; filename=sentinel_watch_report.json"
    return resp


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 10 — DASHBOARD (5-Tab Embedded HTML)
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Sentinel Watch — AI Hazard Platform</title>
  <meta name="description" content="Multi-sensor IoT safety and automation platform with AI analysis">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;900&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/html2pdf.js/0.10.1/html2pdf.bundle.min.js"></script>
  <style>
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    :root {
      --safe:     #00e676; --safe-bg:     rgba(0,230,118,.10);  --safe-border:     rgba(0,230,118,.3);
      --watch:    #ffeb3b; --watch-bg:    rgba(255,235,59,.10);  --watch-border:    rgba(255,235,59,.3);
      --warning:  #ff9800; --warning-bg:  rgba(255,152,0,.10);   --warning-border:  rgba(255,152,0,.3);
      --critical: #ff1744; --critical-bg: rgba(255,23,68,.12);   --critical-border: rgba(255,23,68,.4);
      --bg: #07090f; --surface: #0d1117; --surface2: #111827;
      --card: rgba(255,255,255,.034); --card2: rgba(255,255,255,.06);
      --border: rgba(255,255,255,.07); --border2: rgba(255,255,255,.12);
      --text: #e2e8f0; --muted: #64748b; --muted2: #94a3b8;
      --blue: #3b82f6; --purple: #8b5cf6; --cyan: #06b6d4; --amber: #f59e0b;
      --radius: 14px; --radius-sm: 8px;
    }
    html, body { height: 100%; background: var(--bg); color: var(--text);
                 font-family: 'Inter', sans-serif; overflow-x: hidden; }
    /* Background mesh */
    body::before {
      content: ''; position: fixed; inset: 0; z-index: 0; pointer-events: none;
      background:
        radial-gradient(ellipse 100% 60% at 10% 0%,   rgba(59,130,246,.07) 0%, transparent 55%),
        radial-gradient(ellipse 80%  55% at 90% 100%, rgba(255,23,68,.05)  0%, transparent 55%),
        radial-gradient(ellipse 60%  50% at 50% 50%,  rgba(139,92,246,.04) 0%, transparent 65%);
    }

    /* ── Header ─────────────────────────────────────────────────────────── */
    header {
      position: sticky; top: 0; z-index: 200;
      display: flex; align-items: center; justify-content: space-between;
      padding: 11px 24px;
      background: rgba(7,9,15,.92); backdrop-filter: blur(28px);
      border-bottom: 1px solid var(--border);
    }
    .logo { display: flex; align-items: center; gap: 12px; }
    .logo-icon {
      width: 36px; height: 36px; border-radius: 9px; flex-shrink: 0;
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      display: grid; place-items: center; font-size: 17px;
      box-shadow: 0 0 18px rgba(139,92,246,.4);
    }
    .logo-name { font-size: 1rem; font-weight: 800; letter-spacing: -.02em; }
    .logo-sub  { font-size: .62rem; color: var(--muted); }
    .hdr-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    #live-pill {
      display: flex; align-items: center; gap: 5px; border-radius: 20px;
      background: rgba(0,230,118,.10); border: 1px solid rgba(0,230,118,.3);
      padding: 3px 10px; font-size: .66rem; font-weight: 700; color: var(--safe);
    }
    #live-dot {
      width: 6px; height: 6px; border-radius: 50%; background: var(--safe);
      animation: pulse-dot 1.5s ease-in-out infinite;
    }
    @keyframes pulse-dot { 0%,100%{opacity:1;transform:scale(1)} 50%{opacity:.5;transform:scale(.65)} }
    #hdr-uptime { font-size: .68rem; color: var(--muted); font-family: 'JetBrains Mono', monospace; }
    .hdr-btn {
      padding: 5px 13px; border-radius: var(--radius-sm); border: 1px solid var(--border);
      background: var(--card); color: var(--text); font-size: .68rem; font-weight: 500;
      cursor: pointer; transition: all .2s; white-space: nowrap; font-family: 'Inter', sans-serif;
    }
    .hdr-btn:hover { background: rgba(255,255,255,.08); border-color: var(--blue); }

    /* ── Tab Navigation ─────────────────────────────────────────────────── */
    .tab-nav {
      position: sticky; top: 60px; z-index: 100;
      display: flex; gap: 2px; padding: 0 24px;
      background: rgba(7,9,15,.88); backdrop-filter: blur(20px);
      border-bottom: 1px solid var(--border);
    }
    .tab-btn {
      padding: 11px 20px; font-size: .8rem; font-weight: 600; cursor: pointer;
      border: none; background: transparent; color: var(--muted);
      border-bottom: 2px solid transparent; transition: all .2s;
      font-family: 'Inter', sans-serif; display: flex; align-items: center; gap: 7px;
    }
    .tab-btn:hover { color: var(--text); }
    .tab-btn.active { color: var(--blue); border-bottom-color: var(--blue); }
    .tab-panel { display: none; position: relative; z-index: 1; }
    .tab-panel.active { display: block; }

    /* ── Common layout ───────────────────────────────────────────────────── */
    .page { max-width: 1480px; margin: 0 auto; padding: 16px 18px 32px; }
    .card {
      background: var(--card); border: 1px solid var(--border);
      border-radius: var(--radius); backdrop-filter: blur(10px);
      padding: 16px 18px; transition: border-color .4s;
    }
    .card-title {
      font-size: .63rem; font-weight: 700; text-transform: uppercase;
      letter-spacing: .1em; color: var(--muted); margin-bottom: 12px;
    }
    .mono { font-family: 'JetBrains Mono', monospace; }

    /* ══════════════════════════════════════════════════════════════════════
       TAB 1 — LIVE
    ══════════════════════════════════════════════════════════════════════ */
    #tab-live .page {
      display: grid;
      grid-template-columns: 200px 1fr 1fr 270px;
      grid-template-rows: auto auto auto;
      gap: 13px;
    }

    /* Beacon */
    #beacon-card {
      grid-column: 1/2; grid-row: 1/3;
      display: flex; flex-direction: column; align-items: center;
      justify-content: center; gap: 14px; min-height: 300px;
    }
    #beacon {
      width: 90px; height: 90px; border-radius: 50%;
      display: grid; place-items: center; font-size: 2.2rem;
      border: 2px solid var(--safe); background: var(--safe-bg);
      box-shadow: 0 0 32px rgba(0,230,118,.22); transition: all .5s ease;
    }
    #status-text { font-size: 1.4rem; font-weight: 900; letter-spacing: .06em; color: var(--safe); transition: color .4s; }
    #status-sub  { font-size: .7rem; color: var(--muted); text-align: center; line-height: 1.5; }
    #eta-display {
      font-size: .76rem; font-family: 'JetBrains Mono', monospace;
      background: rgba(255,152,0,.1); border: 1px solid rgba(255,152,0,.3);
      color: var(--warning); border-radius: var(--radius-sm); padding: 5px 11px;
      display: none; text-align: center; animation: fadeIn .3s;
    }
    @keyframes fadeIn { from{opacity:0;transform:translateY(4px)} to{opacity:1;transform:translateY(0)} }
    /* Level-driven beacon styles */
    body.lvl-watch    #beacon { border-color:var(--watch);    background:var(--watch-bg);    box-shadow:0 0 32px rgba(255,235,59,.3); }
    body.lvl-warning  #beacon { border-color:var(--warning);  background:var(--warning-bg);  box-shadow:0 0 48px rgba(255,152,0,.4); }
    body.lvl-critical #beacon {
      border-color:var(--critical); background:var(--critical-bg);
      box-shadow:0 0 70px rgba(255,23,68,.6);
      animation:beacon-pulse .7s ease-in-out infinite;
    }
    @keyframes beacon-pulse {
      0%,100%{transform:scale(1);   box-shadow:0 0 70px rgba(255,23,68,.6);}
      50%    {transform:scale(1.1); box-shadow:0 0 100px rgba(255,23,68,.9);}
    }
    body.lvl-watch   #status-text { color:var(--watch);   }
    body.lvl-warning #status-text { color:var(--warning); }
    body.lvl-critical #status-text { color:var(--critical); }

    /* Gauge */
    #gauge-card {
      grid-column: 2/3; grid-row: 1/2;
      display: flex; flex-direction: column; align-items: center; gap: 8px; padding-top: 20px;
    }
    #gauge-wrap { position: relative; width: 210px; height: 125px; }
    #gauge-svg  { width: 210px; height: 125px; overflow: visible; }
    #gauge-center { position: absolute; bottom: 0; left: 50%; transform: translateX(-50%); text-align: center; }
    #gauge-score  { font-size: 2.2rem; font-weight: 900; font-family: 'JetBrains Mono', monospace; transition: color .4s; }
    #gauge-lbl    { font-size: .64rem; color: var(--muted); }

    /* Vitals grid */
    #vitals-card { grid-column: 3/4; grid-row: 1/2; display: grid; grid-template-columns: 1fr 1fr; gap: 14px 16px; }
    .vit { display: flex; flex-direction: column; gap: 3px; }
    .vit-val  { font-size: 1.6rem; font-weight: 800; font-family: 'JetBrains Mono', monospace; transition: color .3s; }
    .vit-name { font-size: .62rem; color: var(--muted); text-transform: uppercase; letter-spacing: .08em; }
    .vit-bar  { height: 3px; border-radius: 2px; background: var(--border); margin-top: 3px; overflow: hidden; }
    .vit-bar-fill { height: 100%; border-radius: 2px; transition: width .5s ease, background .4s; }

    /* Signal & stats */
    #signal-card { grid-column: 4/5; grid-row: 1/3; display: flex; flex-direction: column; gap: 13px; }
    .sig-bar-wrap { display: flex; align-items: flex-end; gap: 3px; height: 28px; }
    .sig-bar { flex: 1; border-radius: 3px 3px 0 0; background: rgba(255,255,255,.07); transition: all .4s; }
    #rssi-val  { font-size: 1.45rem; font-weight: 800; font-family: 'JetBrains Mono', monospace; }
    #rssi-qual { font-size: .72rem; color: var(--muted); }
    .divider   { height: 1px; background: var(--border); }
    .mini-stat { display: flex; justify-content: space-between; align-items: center; font-size: .74rem; padding: 2px 0; }
    .mini-val  { font-family: 'JetBrains Mono', monospace; font-weight: 600; }

    /* Level strip */
    #level-strip {
      grid-column: 2/4; grid-row: 2/3;
      display: grid; grid-template-columns: repeat(4,1fr); gap: 10px;
    }
    .lvl-badge {
      display: flex; flex-direction: column; align-items: center; gap: 6px;
      padding: 12px 8px; border-radius: var(--radius);
      border: 1px solid var(--border); background: var(--card); transition: all .4s;
    }
    .lvl-badge.active { border-width: 2px; }
    .lvl-dot  { width: 10px; height: 10px; border-radius: 50%; }
    .lvl-name { font-size: .73rem; font-weight: 700; text-transform: uppercase; letter-spacing: .07em; }
    .lvl-range { font-size: .62rem; color: var(--muted); font-family: 'JetBrains Mono', monospace; }
    .lvl-val  { font-size: 1.2rem; font-weight: 900; font-family: 'JetBrains Mono', monospace; }

    /* Chart row */
    #chart-row {
      grid-column: 1/4; grid-row: 3/4;
      display: grid; grid-template-columns: 3fr 1fr 1fr; gap: 13px;
    }
    #chart-main { position: relative; }
    .chart-hdr { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
    .chart-title { font-weight: 700; font-size: .85rem; }
    .cleg-strip { display: flex; gap: 12px; align-items: center; }
    .cleg { display: flex; align-items: center; gap: 4px; font-size: .65rem; color: var(--muted); }
    .cleg-dot { width: 8px; height: 3px; border-radius: 2px; }
    canvas { display: block; }

    /* AI panel */
    #ai-card {
      grid-column: 4/5; grid-row: 3/4;
      display: flex; flex-direction: column; gap: 10px; position: relative; overflow: hidden;
    }
    #ai-card::before {
      content: ''; position: absolute; top: 0; left: 0; right: 0; height: 2px;
      background: linear-gradient(90deg, #3b82f6, #8b5cf6, #ec4899);
    }
    .ai-badge {
      display: inline-flex; align-items: center; gap: 5px;
      background: rgba(139,92,246,.12); border: 1px solid rgba(139,92,246,.25);
      border-radius: 20px; padding: 3px 10px; font-size: .62rem; font-weight: 700; color: #a78bfa;
    }
    .ai-busy-anim { display: flex; gap: 4px; }
    .ai-busy-anim span {
      width: 5px; height: 5px; border-radius: 50%; background: #8b5cf6;
      animation: ai-bounce .8s ease-in-out infinite;
    }
    .ai-busy-anim span:nth-child(2) { animation-delay: .15s; }
    .ai-busy-anim span:nth-child(3) { animation-delay: .3s; }
    @keyframes ai-bounce { 0%,100%{transform:translateY(0)} 50%{transform:translateY(-5px)} }
    .ai-field { margin-bottom: 6px; }
    .ai-field-lbl { font-size: .58rem; text-transform: uppercase; letter-spacing: .09em; color: var(--muted); margin-bottom: 2px; }
    .ai-field-val { font-size: .78rem; line-height: 1.55; color: #cbd5e1; }
    #ai-chip {
      align-self: flex-start; padding: 3px 12px; border-radius: 20px;
      font-size: .68rem; font-weight: 700; transition: all .4s;
      background: var(--safe-bg); color: var(--safe); border: 1px solid var(--safe-border);
    }

    /* Alert banner */
    #alert-banner {
      position: fixed; top: 70px; left: 50%; transform: translateX(-50%);
      z-index: 999; display: none;
      background: rgba(255,23,68,.15); backdrop-filter: blur(22px);
      border: 1px solid rgba(255,23,68,.45); border-radius: var(--radius);
      padding: 14px 24px; text-align: center; min-width: 340px;
    }
    #alert-banner.show { display: block; animation: banner-in .3s ease; }
    @keyframes banner-in { from{opacity:0;top:60px} to{opacity:1;top:70px} }
    #banner-title { font-size: .95rem; font-weight: 800; color: var(--critical); }
    #banner-body  { font-size: .75rem; color: #fca5a5; margin-top: 3px; }

    /* ══════════════════════════════════════════════════════════════════════
       TAB 2 — AUTOMATION
    ══════════════════════════════════════════════════════════════════════ */
    #tab-automation .page { display: flex; flex-direction: column; gap: 16px; }

    /* Output status strip */
    #output-strip {
      display: grid; grid-template-columns: repeat(6, 1fr); gap: 10px;
    }
    .out-pill {
      display: flex; flex-direction: column; align-items: center; gap: 6px;
      padding: 12px 8px; border-radius: var(--radius);
      border: 1px solid var(--border); background: var(--card); transition: all .3s;
    }
    .out-pill.active {
      background: rgba(0,230,118,.08); border-color: rgba(0,230,118,.35);
      box-shadow: 0 0 18px rgba(0,230,118,.15);
    }
    .out-pill.active.red  { background:rgba(255,23,68,.1);  border-color:rgba(255,23,68,.4);  box-shadow:0 0 18px rgba(255,23,68,.2); }
    .out-pill.active.yellow { background:rgba(255,235,59,.08); border-color:rgba(255,235,59,.35); }
    .out-icon { font-size: 1.5rem; }
    .out-name { font-size: .62rem; font-weight: 700; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
    .out-state { font-size: .7rem; font-weight: 700; color: var(--muted); transition: color .3s; }
    .out-pill.active .out-state { color: var(--safe); }
    .out-pill.active.red   .out-state { color: var(--critical); }
    .out-pill.active.yellow .out-state { color: var(--watch); }

    /* Scenes strip */
    #scenes-strip { display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; }
    .scene-card {
      padding: 14px 12px; border-radius: var(--radius); cursor: pointer;
      border: 1px solid var(--border); background: var(--card);
      transition: all .25s; text-align: center;
    }
    .scene-card:hover { transform: translateY(-2px); border-color: var(--blue); }
    .scene-card.active-scene { border-color: var(--blue); background: rgba(59,130,246,.08); }
    .scene-name { font-size: .8rem; font-weight: 700; margin-top: 4px; }
    .scene-desc { font-size: .62rem; color: var(--muted); margin-top: 3px; line-height: 1.4; }

    /* Rules list */
    #rules-list { display: flex; flex-direction: column; gap: 8px; }
    .rule-row {
      display: flex; align-items: center; gap: 12px;
      background: var(--card); border: 1px solid var(--border);
      border-radius: var(--radius-sm); padding: 11px 14px; transition: border-color .3s;
    }
    .rule-row:hover { border-color: var(--border2); }
    .rule-cat {
      font-size: .55rem; font-weight: 700; text-transform: uppercase; letter-spacing: .08em;
      padding: 2px 7px; border-radius: 20px; flex-shrink: 0;
    }
    .cat-safety  { background:rgba(255,23,68,.15);   color:var(--critical); }
    .cat-automation { background:rgba(59,130,246,.15); color:#60a5fa; }
    .cat-comfort { background:rgba(0,230,118,.12);   color:var(--safe); }
    .cat-custom  { background:rgba(139,92,246,.15);  color:#a78bfa; }
    .rule-info { flex: 1; min-width: 0; }
    .rule-name { font-size: .82rem; font-weight: 600; }
    .rule-desc { font-size: .68rem; color: var(--muted); margin-top: 1px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .rule-meta { font-size: .62rem; color: var(--muted); display: flex; gap: 10px; margin-top: 3px; }
    .rule-count { font-weight: 600; color: var(--blue); }
    .rule-toggle {
      width: 36px; height: 20px; border-radius: 10px; border: none; cursor: pointer;
      background: rgba(255,255,255,.1); position: relative; transition: background .25s; flex-shrink: 0;
    }
    .rule-toggle.on { background: var(--blue); }
    .rule-toggle::after {
      content: ''; position: absolute; top: 2px; left: 2px;
      width: 16px; height: 16px; border-radius: 50%; background: #fff; transition: left .25s;
    }
    .rule-toggle.on::after { left: 18px; }
    .rule-del { background: none; border: none; color: var(--muted); cursor: pointer; font-size: 1rem; padding: 2px 5px; transition: color .2s; }
    .rule-del:hover { color: var(--critical); }
    .triggered-flash { animation: trigger-glow .6s ease; }
    @keyframes trigger-glow { 0%,100%{background:var(--card)} 50%{background:rgba(59,130,246,.12);border-color:var(--blue)} }

    /* Rule builder */
    #rule-builder {
      display: grid; grid-template-columns: 1fr 1fr; gap: 20px;
    }
    .builder-side { display: flex; flex-direction: column; gap: 10px; }
    .builder-label { font-size: .72rem; font-weight: 700; color: var(--muted2); text-transform: uppercase; letter-spacing: .07em; margin-bottom: 2px; }
    .cond-row, .action-row {
      display: flex; gap: 6px; align-items: center;
      background: rgba(255,255,255,.03); border: 1px solid var(--border);
      border-radius: var(--radius-sm); padding: 8px 10px;
    }
    .cond-row select, .action-row select, .rule-input {
      background: rgba(255,255,255,.05); border: 1px solid var(--border);
      color: var(--text); border-radius: 6px; padding: 5px 8px;
      font-size: .75rem; font-family: 'Inter', sans-serif; flex: 1;
    }
    .cond-row select:focus, .action-row select:focus, .rule-input:focus {
      outline: none; border-color: var(--blue);
    }
    .del-cond, .del-action { background: none; border: none; color: var(--muted); cursor: pointer; font-size: .9rem; }
    .del-cond:hover, .del-action:hover { color: var(--critical); }
    .btn-add {
      display: flex; align-items: center; gap: 6px; font-size: .75rem; font-weight: 600;
      color: var(--blue); background: rgba(59,130,246,.1); border: 1px dashed rgba(59,130,246,.3);
      border-radius: var(--radius-sm); padding: 7px 12px; cursor: pointer; transition: all .2s;
    }
    .btn-add:hover { background: rgba(59,130,246,.18); }
    .builder-footer { grid-column: 1/3; display: flex; gap: 10px; align-items: center; }
    .builder-logic { display: flex; gap: 0; }
    .logic-btn {
      padding: 5px 14px; font-size: .72rem; font-weight: 700; cursor: pointer;
      border: 1px solid var(--border); background: var(--card); color: var(--muted);
      transition: all .2s;
    }
    .logic-btn:first-child { border-radius: 6px 0 0 6px; }
    .logic-btn:last-child  { border-radius: 0 6px 6px 0; }
    .logic-btn.active { background: var(--blue); color: #fff; border-color: var(--blue); }
    .btn-save {
      padding: 8px 22px; border-radius: var(--radius-sm); border: none;
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      color: #fff; font-size: .82rem; font-weight: 700; cursor: pointer;
      transition: opacity .2s; font-family: 'Inter', sans-serif;
    }
    .btn-save:hover { opacity: .88; }
    .cooldown-wrap { display: flex; align-items: center; gap: 6px; font-size: .75rem; color: var(--muted); }
    .cooldown-wrap input { width: 60px; }
    .rule-name-input { flex: 1; }

    /* ══════════════════════════════════════════════════════════════════════
       TAB 3 — HISTORY
    ══════════════════════════════════════════════════════════════════════ */
    #tab-history .page { display: flex; flex-direction: column; gap: 14px; }

    #session-summary { display: grid; grid-template-columns: repeat(4,1fr); gap: 12px; }
    .sum-card { text-align: center; padding: 18px 12px; }
    .sum-val  { font-size: 2rem; font-weight: 900; font-family: 'JetBrains Mono', monospace; }
    .sum-lbl  { font-size: .65rem; color: var(--muted); text-transform: uppercase; letter-spacing: .08em; margin-top: 4px; }

    .log-hdr { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
    #log-list { display: flex; flex-direction: column; gap: 6px; max-height: 360px; overflow-y: auto;
                scrollbar-width: thin; scrollbar-color: var(--border) transparent; }
    .log-row {
      display: grid; grid-template-columns: 65px 90px 65px 55px 55px 1fr;
      gap: 10px; align-items: start;
      background: rgba(255,255,255,.025); border: 1px solid var(--border);
      border-radius: var(--radius-sm); padding: 9px 14px; font-size: .73rem;
      animation: slide-in .3s ease;
    }
    @keyframes slide-in { from{opacity:0;transform:translateY(-6px)} to{opacity:1;transform:translateY(0)} }
    .log-ts   { color: var(--muted); font-family: 'JetBrains Mono', monospace; font-size: .68rem; }
    .log-lvl  { font-weight: 700; font-size: .72rem; }
    .log-lvl.SAFE    { color:var(--safe); }
    .log-lvl.WATCH   { color:var(--watch); }
    .log-lvl.WARNING { color:var(--warning); }
    .log-lvl.CRITICAL { color:var(--critical); }
    .log-cause { color: #94a3b8; line-height: 1.4; font-size: .71rem; }
    .log-empty { color: var(--muted); text-align: center; padding: 30px; font-size: .82rem; }

    .export-strip { display: flex; gap: 10px; }
    .export-btn {
      display: flex; align-items: center; gap: 7px;
      padding: 9px 18px; border-radius: var(--radius-sm); border: 1px solid var(--border);
      background: var(--card); color: var(--text); font-size: .78rem; font-weight: 600;
      cursor: pointer; transition: all .2s; font-family: 'Inter', sans-serif;
    }
    .export-btn:hover { border-color: var(--blue); background: rgba(59,130,246,.08); }

    /* ══════════════════════════════════════════════════════════════════════
       TAB 4 — SETTINGS
    ══════════════════════════════════════════════════════════════════════ */
    #tab-settings .page { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    .settings-full { grid-column: 1/3; }
    .sfield { display: flex; flex-direction: column; gap: 8px; margin-bottom: 14px; }
    .sfield label { font-size: .72rem; font-weight: 700; color: var(--muted2); text-transform: uppercase; letter-spacing: .07em; }
    .sfield-row { display: flex; align-items: center; gap: 10px; }
    .sfield input[type="range"] { flex: 1; accent-color: var(--blue); }
    .sfield input[type="number"], .sfield input[type="password"], .sfield input[type="text"] {
      background: rgba(255,255,255,.05); border: 1px solid var(--border);
      color: var(--text); border-radius: var(--radius-sm); padding: 6px 10px;
      font-size: .8rem; font-family: 'JetBrains Mono', monospace; width: 80px;
    }
    .sfield input[type="password"], .sfield input[type="text"] { width: 100%; }
    .sfield input:focus { outline: none; border-color: var(--blue); }
    .swatch { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }
    .apply-btn {
      width: 100%; padding: 10px; border-radius: var(--radius-sm); border: none;
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      color: #fff; font-size: .85rem; font-weight: 700; cursor: pointer;
      transition: opacity .2s; font-family: 'Inter', sans-serif; margin-top: 4px;
    }
    .apply-btn:hover { opacity: .88; }
    #settings-status { font-size: .72rem; color: var(--safe); text-align: center; min-height: 1.2em; margin-top: 6px; }
    .s-info {
      font-size: .72rem; color: var(--muted); line-height: 1.6;
      background: rgba(59,130,246,.07); border: 1px solid rgba(59,130,246,.18);
      border-radius: var(--radius-sm); padding: 10px 13px; margin-bottom: 14px;
    }
    .s-divider { height: 1px; background: var(--border); margin: 12px 0; }
    .active-scene-display {
      display: flex; align-items: center; gap: 10px;
      background: rgba(59,130,246,.08); border: 1px solid rgba(59,130,246,.2);
      border-radius: var(--radius-sm); padding: 10px 14px; font-size: .82rem; font-weight: 600;
    }

    /* ══════════════════════════════════════════════════════════════════════
       TAB 5 — AI CONSOLE
    ══════════════════════════════════════════════════════════════════════ */
    #tab-console .page { display: grid; grid-template-columns: 1fr 300px; gap: 16px; height: calc(100vh - 120px); }
    #console-main { display: flex; flex-direction: column; gap: 10px; min-height: 0; }
    #console-ctx {
      display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; flex-shrink: 0;
    }
    .ctx-chip {
      background: var(--card); border: 1px solid var(--border); border-radius: var(--radius-sm);
      padding: 8px 12px; font-size: .72rem; display: flex; flex-direction: column; gap: 2px;
    }
    .ctx-key { color: var(--muted); font-size: .6rem; text-transform: uppercase; letter-spacing: .07em; }
    .ctx-val { font-family: 'JetBrains Mono', monospace; font-weight: 600; }
    #chat-area {
      flex: 1; overflow-y: auto; display: flex; flex-direction: column; gap: 12px;
      padding: 14px; background: var(--card); border: 1px solid var(--border);
      border-radius: var(--radius); scrollbar-width: thin; scrollbar-color: var(--border) transparent;
    }
    .msg { display: flex; gap: 10px; animation: fadeIn .3s; }
    .msg.user { flex-direction: row-reverse; }
    .msg-avatar {
      width: 30px; height: 30px; border-radius: 50%; flex-shrink: 0;
      display: grid; place-items: center; font-size: .8rem; background: var(--card2);
    }
    .msg.user .msg-avatar { background: linear-gradient(135deg, #3b82f6, #8b5cf6); }
    .msg-bubble {
      max-width: 80%; background: var(--surface2); border: 1px solid var(--border);
      border-radius: 12px; padding: 10px 14px; font-size: .8rem; line-height: 1.6; color: var(--text);
    }
    .msg.user .msg-bubble {
      background: rgba(59,130,246,.15); border-color: rgba(59,130,246,.25); text-align: right;
    }
    .typing-indicator { display: flex; align-items: center; gap: 5px; padding: 8px 14px; }
    .typing-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); animation: ai-bounce .8s ease-in-out infinite; }
    .typing-dot:nth-child(2) { animation-delay: .15s; }
    .typing-dot:nth-child(3) { animation-delay: .3s; }
    #chat-input-row {
      display: flex; gap: 8px; flex-shrink: 0;
    }
    #chat-input {
      flex: 1; background: rgba(255,255,255,.05); border: 1px solid var(--border);
      color: var(--text); border-radius: var(--radius-sm); padding: 10px 14px;
      font-size: .82rem; font-family: 'Inter', sans-serif; resize: none; height: 48px;
    }
    #chat-input:focus { outline: none; border-color: var(--blue); }
    #chat-send {
      padding: 10px 18px; border-radius: var(--radius-sm); border: none;
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      color: #fff; font-weight: 700; cursor: pointer; font-family: 'Inter', sans-serif; font-size: .82rem;
    }
    #console-sidebar { display: flex; flex-direction: column; gap: 10px; }
    .prompt-template {
      background: var(--card); border: 1px solid var(--border); border-radius: var(--radius-sm);
      padding: 9px 12px; cursor: pointer; font-size: .76rem; transition: all .2s;
    }
    .prompt-template:hover { border-color: var(--blue); background: rgba(59,130,246,.07); }
    .prompt-template strong { display: block; font-weight: 700; margin-bottom: 2px; }
    .prompt-template span  { color: var(--muted); font-size: .68rem; }

    /* ── Responsive ─────────────────────────────────────────────────────── */
    @media (max-width: 1100px) {
      #tab-live .page { grid-template-columns: 1fr 1fr; }
      #beacon-card { grid-column: 1/2; grid-row: 1/2; }
      #gauge-card  { grid-column: 2/3; grid-row: 1/2; }
      #vitals-card { grid-column: 1/2; grid-row: 2/3; }
      #signal-card { grid-column: 2/3; grid-row: 2/3; }
      #level-strip { grid-column: 1/3; grid-row: 3/4; }
      #chart-row   { grid-column: 1/3; grid-row: 4/5; grid-template-columns: 1fr; }
      #ai-card     { grid-column: 1/3; grid-row: 5/6; }
      #output-strip { grid-template-columns: repeat(3, 1fr); }
      #scenes-strip { grid-template-columns: repeat(3, 1fr); }
      #session-summary { grid-template-columns: repeat(2,1fr); }
      #tab-settings .page { grid-template-columns: 1fr; }
      .settings-full { grid-column: 1/2; }
      #tab-console .page { grid-template-columns: 1fr; height: auto; }
    }
    @media (max-width: 640px) {
      #rule-builder { grid-template-columns: 1fr; }
      .builder-footer { flex-direction: column; align-items: flex-start; }
    }
  </style>
</head>
<body>

<!-- ── Alert Banner ─────────────────────────────────────────────────────── -->
<div id="alert-banner">
  <div id="banner-title">🚨 HAZARD CONFIRMED</div>
  <div id="banner-body">Elevated hazard pattern detected. Check AI analysis panel.</div>
</div>

<!-- ── Header ───────────────────────────────────────────────────────────── -->
<header>
  <div class="logo">
    <div class="logo-icon">🛡️</div>
    <div>
      <div class="logo-name">Sentinel Watch</div>
      <div class="logo-sub">Multi-Sensor AI Safety & Automation Platform</div>
    </div>
  </div>
  <div class="hdr-right">
    <div id="live-pill"><div id="live-dot"></div><span id="conn-label">CONNECTING</span></div>
    <span id="hdr-uptime" class="mono">--</span>
    <button class="hdr-btn" onclick="exportPDF()">📄 PDF</button>
    <button class="hdr-btn" onclick="window.open('/api/report','_blank')">⬇ Report</button>
    <button class="hdr-btn" id="mute-btn" onclick="toggleMute()">🔔 Sound</button>
  </div>
</header>

<!-- ── Tab Navigation ───────────────────────────────────────────────────── -->
<nav class="tab-nav">
  <button class="tab-btn active" id="btn-live"       onclick="switchTab('live')">      📡 Live Monitor</button>
  <button class="tab-btn"        id="btn-automation" onclick="switchTab('automation')">⚡ Automation</button>
  <button class="tab-btn"        id="btn-history"    onclick="switchTab('history')">   📋 History</button>
  <button class="tab-btn"        id="btn-settings"   onclick="switchTab('settings')">  ⚙️ Settings</button>
  <button class="tab-btn"        id="btn-console"    onclick="switchTab('console')">   🧠 AI Console</button>
</nav>

<!-- ══════════════════════════════════════════════════════════════════════════
     TAB 1 — LIVE MONITOR
══════════════════════════════════════════════════════════════════════════ -->
<div id="tab-live" class="tab-panel active">
<div class="page">

  <!-- Beacon -->
  <div class="card" id="beacon-card">
    <div class="card-title">System Status</div>
    <div id="beacon">🛡️</div>
    <div id="status-text">SAFE</div>
    <div id="status-sub">All sensors nominal<br>Monitoring continuously</div>
    <div id="eta-display">⏱ Critical in: <span id="eta-val">--</span>s</div>
  </div>

  <!-- Risk Gauge -->
  <div class="card" id="gauge-card">
    <div class="card-title">Composite Risk Index</div>
    <div id="gauge-wrap">
      <svg id="gauge-svg" viewBox="0 0 210 125">
        <defs>
          <linearGradient id="ggrad" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%"   stop-color="#00e676"/>
            <stop offset="30%"  stop-color="#ffeb3b"/>
            <stop offset="65%"  stop-color="#ff9800"/>
            <stop offset="100%" stop-color="#ff1744"/>
          </linearGradient>
        </defs>
        <path d="M 20 105 A 90 90 0 0 1 190 105"
              fill="none" stroke="rgba(255,255,255,0.05)" stroke-width="15" stroke-linecap="round"/>
        <path id="g-arc" d="M 20 105 A 90 90 0 0 1 190 105"
              fill="none" stroke="url(#ggrad)" stroke-width="15" stroke-linecap="round"
              stroke-dasharray="283" stroke-dashoffset="283"
              style="transition:stroke-dashoffset .7s ease"/>
        <circle id="g-needle" cx="20" cy="105" r="8"
                fill="#00e676" stroke="#07090f" stroke-width="2.5"
                style="transition:all .7s ease"/>
      </svg>
      <div id="gauge-center">
        <div id="gauge-score" class="mono" style="color:var(--safe)">0</div>
        <div id="gauge-lbl">/ 100 Risk</div>
      </div>
    </div>
  </div>

  <!-- Vitals -->
  <div class="card" id="vitals-card">
    <div class="card-title">Live Sensor Vitals</div>
    <div class="vit">
      <div class="vit-val mono" id="v-gas" style="color:var(--safe)">—</div>
      <div class="vit-name">Gas / Smoke ADC</div>
      <div class="vit-bar"><div class="vit-bar-fill" id="b-gas" style="width:0%;background:var(--safe)"></div></div>
    </div>
    <div class="vit">
      <div class="vit-val mono" id="v-temp" style="color:var(--blue)">—</div>
      <div class="vit-name">Temperature</div>
      <div class="vit-bar"><div class="vit-bar-fill" id="b-temp" style="width:0%;background:var(--blue)"></div></div>
    </div>
    <div class="vit">
      <div class="vit-val mono" id="v-hum" style="color:var(--cyan)">—</div>
      <div class="vit-name">Humidity</div>
      <div class="vit-bar"><div class="vit-bar-fill" id="b-hum" style="width:0%;background:var(--cyan)"></div></div>
    </div>
    <div class="vit">
      <div class="vit-val mono" id="v-motion" style="color:var(--muted)">—</div>
      <div class="vit-name">Motion / Presence</div>
    </div>
  </div>

  <!-- Signal & Session Stats -->
  <div class="card" id="signal-card">
    <div class="card-title">WiFi Signal</div>
    <div class="sig-bar-wrap" id="sig-bars">
      <div class="sig-bar" style="height:20%"></div>
      <div class="sig-bar" style="height:40%"></div>
      <div class="sig-bar" style="height:60%"></div>
      <div class="sig-bar" style="height:80%"></div>
      <div class="sig-bar" style="height:100%"></div>
    </div>
    <div id="rssi-val" class="mono">-- dBm</div>
    <div id="rssi-qual">No data</div>
    <div class="divider"></div>
    <div class="card-title" style="margin-top:10px">Session Metrics</div>
    <div class="mini-stat"><span>Readings</span><span class="mini-val mono" id="st-count">0</span></div>
    <div class="mini-stat"><span>AI Alerts</span><span class="mini-val mono" id="st-alerts">0</span></div>
    <div class="mini-stat"><span>Session Peak</span><span class="mini-val mono" id="st-peak">—</span></div>
    <div class="mini-stat"><span>Sustained</span><span class="mini-val mono" id="st-sus">0/15</span></div>
    <div class="mini-stat"><span>Rate of Rise</span><span class="mini-val mono" id="st-rate">—</span></div>
    <div class="mini-stat"><span>Dev Uptime</span><span class="mini-val mono" id="st-devup">—</span></div>
    <div class="divider"></div>
    <div class="card-title" style="margin-top:10px">Active Rules</div>
    <div id="triggered-rules-live" style="font-size:.68rem;color:var(--muted);line-height:1.6">None</div>
  </div>

  <!-- Level Badge Strip -->
  <div id="level-strip">
    <div class="lvl-badge" id="badge-safe">
      <div class="lvl-dot" style="background:var(--safe)"></div>
      <div class="lvl-name" style="color:var(--safe)">Safe</div>
      <div class="lvl-range" id="range-safe">0 – 499</div>
      <div class="lvl-val mono" id="bval-safe" style="color:var(--safe)">—</div>
    </div>
    <div class="lvl-badge" id="badge-watch">
      <div class="lvl-dot" style="background:var(--watch)"></div>
      <div class="lvl-name" style="color:var(--watch)">Watch</div>
      <div class="lvl-range" id="range-watch">500 – 899</div>
      <div class="lvl-val mono" id="bval-watch" style="color:var(--watch)">—</div>
    </div>
    <div class="lvl-badge" id="badge-warning">
      <div class="lvl-dot" style="background:var(--warning)"></div>
      <div class="lvl-name" style="color:var(--warning)">Warning</div>
      <div class="lvl-range" id="range-warning">900 – 1299</div>
      <div class="lvl-val mono" id="bval-warning" style="color:var(--warning)">—</div>
    </div>
    <div class="lvl-badge" id="badge-critical">
      <div class="lvl-dot" style="background:var(--critical)"></div>
      <div class="lvl-name" style="color:var(--critical)">Critical</div>
      <div class="lvl-range" id="range-critical">≥ 1300</div>
      <div class="lvl-val mono" id="bval-critical" style="color:var(--critical)">—</div>
    </div>
  </div>

  <!-- Charts -->
  <div id="chart-row">
    <div class="card" id="chart-main">
      <div class="chart-hdr">
        <div class="chart-title">Gas / Smoke Trend</div>
        <div class="cleg-strip">
          <div class="cleg"><div class="cleg-dot" style="background:#3b82f6"></div>Gas ADC</div>
          <div class="cleg"><div class="cleg-dot" style="background:#ff9800;height:2px;border-top:2px dashed #ff9800"></div>Rate trend</div>
        </div>
      </div>
      <canvas id="gasChart" height="90"></canvas>
    </div>
    <div class="card">
      <div class="chart-title" style="margin-bottom:10px">Temperature</div>
      <canvas id="tempChart" height="130"></canvas>
    </div>
    <div class="card">
      <div class="chart-title" style="margin-bottom:10px">Humidity</div>
      <canvas id="humChart" height="130"></canvas>
    </div>
  </div>

  <!-- AI Analysis Panel -->
  <div class="card" id="ai-card">
    <div style="display:flex;align-items:center;justify-content:space-between">
      <div class="ai-badge">🧠 MiniMax-M3 AI</div>
      <div id="ai-chip">SAFE</div>
    </div>
    <div id="ai-busy-row" style="display:none;gap:8px;align-items:center;color:var(--muted);font-size:.74rem">
      <div class="ai-busy-anim"><span></span><span></span><span></span></div>
      Analyzing sensors…
    </div>
    <div id="ai-fields">
      <div class="ai-field"><div class="ai-field-lbl">Cause</div><div class="ai-field-val" id="ai-cause">—</div></div>
      <div class="ai-field"><div class="ai-field-lbl">Severity</div><div class="ai-field-val" id="ai-severity">—</div></div>
      <div class="ai-field"><div class="ai-field-lbl">Recommended Action</div><div class="ai-field-val" id="ai-action">—</div></div>
      <div class="ai-field"><div class="ai-field-lbl">60s Prediction</div><div class="ai-field-val" id="ai-prediction">—</div></div>
      <div style="font-size:.6rem;color:var(--muted);margin-top:4px" id="ai-ts">—</div>
    </div>
  </div>

</div><!-- /page -->
</div><!-- /tab-live -->

<!-- ══════════════════════════════════════════════════════════════════════════
     TAB 2 — AUTOMATION
══════════════════════════════════════════════════════════════════════════ -->
<div id="tab-automation" class="tab-panel">
<div class="page">

  <!-- Physical Outputs -->
  <div class="card">
    <div class="card-title">Physical Output Status</div>
    <div id="output-strip">
      <div class="out-pill red" id="out-buzzer"><div class="out-icon">🔊</div><div class="out-name">Buzzer</div><div class="out-state" id="os-buzzer">OFF</div></div>
      <div class="out-pill red" id="out-led_red"><div class="out-icon">🔴</div><div class="out-name">LED Red</div><div class="out-state" id="os-led_red">OFF</div></div>
      <div class="out-pill yellow" id="out-led_yellow"><div class="out-icon">🟡</div><div class="out-name">LED Yellow</div><div class="out-state" id="os-led_yellow">OFF</div></div>
      <div class="out-pill" id="out-led_green"><div class="out-icon">🟢</div><div class="out-name">LED Green</div><div class="out-state" id="os-led_green">OFF</div></div>
      <div class="out-pill" id="out-relay_1"><div class="out-icon">⚡</div><div class="out-name">Relay 1</div><div class="out-state" id="os-relay_1">OFF</div></div>
      <div class="out-pill" id="out-relay_2"><div class="out-icon">💨</div><div class="out-name">Relay 2</div><div class="out-state" id="os-relay_2">OFF</div></div>
    </div>
  </div>

  <!-- Scenes -->
  <div class="card">
    <div class="card-title">Operating Scenes</div>
    <div id="scenes-strip">
      <!-- Populated by JS -->
    </div>
  </div>

  <!-- Rules List -->
  <div class="card">
    <div class="log-hdr">
      <div style="font-weight:700;font-size:.88rem">Automation Rules</div>
      <div style="font-size:.7rem;color:var(--muted)" id="rules-summary">Loading…</div>
    </div>
    <div id="rules-list">
      <!-- Populated by JS -->
    </div>
  </div>

  <!-- Rule Builder -->
  <div class="card">
    <div class="card-title">Rule Builder — Add Custom Rule</div>
    <div style="margin-bottom:12px">
      <input type="text" class="rule-input rule-name-input" id="new-rule-name" placeholder="Rule name e.g. High Temp + High Gas Alert" style="width:100%;background:rgba(255,255,255,.05);border:1px solid var(--border);color:var(--text);border-radius:6px;padding:7px 12px;font-size:.82rem;font-family:Inter,sans-serif">
    </div>
    <div id="rule-builder">
      <div class="builder-side">
        <div class="builder-label">IF (conditions)</div>
        <div id="cond-list"></div>
        <button class="btn-add" onclick="addCondition()">+ Add Condition</button>
      </div>
      <div class="builder-side">
        <div class="builder-label">THEN (actions)</div>
        <div id="action-list"></div>
        <button class="btn-add" onclick="addAction()">+ Add Action</button>
      </div>
      <div class="builder-footer">
        <div>
          <div class="builder-label" style="margin-bottom:5px">Logic</div>
          <div class="builder-logic">
            <button class="logic-btn active" id="logic-and" onclick="setLogic('AND')">AND</button>
            <button class="logic-btn"        id="logic-or"  onclick="setLogic('OR')">OR</button>
          </div>
        </div>
        <div class="cooldown-wrap">
          <span>Cooldown:</span>
          <input type="number" id="new-rule-cooldown" class="rule-input" value="15" min="0" max="300" style="width:60px">
          <span>sec</span>
        </div>
        <button class="btn-save" onclick="saveRule()">Save Rule</button>
      </div>
    </div>
  </div>

</div><!-- /page -->
</div><!-- /tab-automation -->

<!-- ══════════════════════════════════════════════════════════════════════════
     TAB 3 — HISTORY
══════════════════════════════════════════════════════════════════════════ -->
<div id="tab-history" class="tab-panel">
<div class="page">

  <div class="card">
    <div class="card-title">Session Summary</div>
    <div id="session-summary">
      <div class="sum-card card"><div class="sum-val mono" id="sum-readings">0</div><div class="sum-lbl">Total Readings</div></div>
      <div class="sum-card card"><div class="sum-val mono" id="sum-alerts">0</div><div class="sum-lbl">AI Alerts</div></div>
      <div class="sum-card card"><div class="sum-val mono" id="sum-peak">—</div><div class="sum-lbl">Session Peak</div></div>
      <div class="sum-card card"><div class="sum-val mono" id="sum-uptime">—</div><div class="sum-lbl">Server Uptime</div></div>
    </div>
  </div>

  <div class="card">
    <div class="log-hdr">
      <div style="font-weight:700;font-size:.88rem">Alert History Log</div>
      <div class="export-strip">
        <button class="export-btn" onclick="window.open('/api/report','_blank')">⬇ JSON Report</button>
        <button class="export-btn" onclick="exportCSV()">📊 CSV Export</button>
        <button class="export-btn" onclick="exportPDF()">📄 PDF Report</button>
      </div>
    </div>
    <div id="log-list">
      <div class="log-empty">No alerts yet. Monitoring normally.</div>
    </div>
  </div>

</div>
</div><!-- /tab-history -->

<!-- ══════════════════════════════════════════════════════════════════════════
     TAB 4 — SETTINGS
══════════════════════════════════════════════════════════════════════════ -->
<div id="tab-settings" class="tab-panel">
<div class="page">

  <div class="card">
    <div class="card-title">Gas / Smoke Detection Thresholds</div>
    <div class="s-info">
      These thresholds determine when the system escalates alert levels.
      Lower = more sensitive. Use Demo Mode scene for quick threshold testing.
    </div>
    <div class="sfield">
      <label><span class="swatch" style="background:var(--safe);display:inline-block;vertical-align:middle;margin-right:5px"></span>SAFE → WATCH</label>
      <div class="sfield-row">
        <input type="range" id="sl-safe" min="0" max="2000" step="10" value="500" oninput="syncNum('safe',this.value)">
        <input type="number" id="num-safe" value="500" min="0" max="4000" oninput="syncSlider('safe',this.value)">
      </div>
    </div>
    <div class="sfield">
      <label><span class="swatch" style="background:var(--watch);display:inline-block;vertical-align:middle;margin-right:5px"></span>WATCH → WARNING</label>
      <div class="sfield-row">
        <input type="range" id="sl-watch" min="0" max="3000" step="10" value="900" oninput="syncNum('watch',this.value)">
        <input type="number" id="num-watch" value="900" min="0" max="4000" oninput="syncSlider('watch',this.value)">
      </div>
    </div>
    <div class="sfield">
      <label><span class="swatch" style="background:var(--warning);display:inline-block;vertical-align:middle;margin-right:5px"></span>WARNING → CRITICAL</label>
      <div class="sfield-row">
        <input type="range" id="sl-warning" min="0" max="4095" step="10" value="1300" oninput="syncNum('warning',this.value)">
        <input type="number" id="num-warning" value="1300" min="0" max="4095" oninput="syncSlider('warning',this.value)">
      </div>
    </div>
    <div class="s-divider"></div>
    <div class="sfield">
      <label>Rate of Rise Threshold (ADC units / window)</label>
      <div class="sfield-row">
        <input type="range" id="sl-rise" min="10" max="500" step="10" value="150" oninput="syncNum('rise',this.value)">
        <input type="number" id="num-rise" value="150" min="10" max="500" oninput="syncSlider('rise',this.value)">
      </div>
    </div>
    <div class="sfield">
      <label>Alert Cooldown (seconds between AI calls)</label>
      <div class="sfield-row">
        <input type="range" id="sl-cooldown" min="5" max="120" step="5" value="15" oninput="syncNum('cooldown',this.value)">
        <input type="number" id="num-cooldown" value="15" min="5" max="120" oninput="syncSlider('cooldown',this.value)">
      </div>
    </div>
    <button class="apply-btn" onclick="applyThresholds()">✓ Apply Thresholds</button>
    <div id="settings-status"></div>
  </div>

  <div class="card">
    <div class="card-title">AI Configuration</div>
    <div class="s-info">
      Primary AI: MiniMax-M3 (NVIDIA NIM). Fallback: Google Gemini.
      Update keys here if the defaults expire.
    </div>
    <div class="sfield">
      <label>MiniMax API Key (NVIDIA NIM)</label>
      <input type="password" id="minimax-key" placeholder="nvapi-..." style="width:100%">
    </div>
    <div class="sfield">
      <label>Gemini API Key (Fallback, optional)</label>
      <input type="password" id="gemini-key" placeholder="AIzaSy...">
    </div>
    <button class="apply-btn" onclick="applyAIKeys()">✓ Update AI Keys</button>
    <div class="s-divider"></div>
    <div class="card-title">Active Scene</div>
    <div class="active-scene-display" id="active-scene-display">
      🏠 Home Mode — Standard operation
    </div>
  </div>

</div>
</div><!-- /tab-settings -->

<!-- ══════════════════════════════════════════════════════════════════════════
     TAB 5 — AI CONSOLE
══════════════════════════════════════════════════════════════════════════ -->
<div id="tab-console" class="tab-panel">
<div class="page">

  <div id="console-main">
    <!-- Live Context Strip -->
    <div id="console-ctx">
      <div class="ctx-chip"><span class="ctx-key">Gas</span><span class="ctx-val" id="ctx-gas">—</span></div>
      <div class="ctx-chip"><span class="ctx-key">Temp</span><span class="ctx-val" id="ctx-temp">—</span></div>
      <div class="ctx-chip"><span class="ctx-key">Humidity</span><span class="ctx-val" id="ctx-hum">—</span></div>
      <div class="ctx-chip"><span class="ctx-key">Level / Risk</span><span class="ctx-val" id="ctx-level">—</span></div>
    </div>

    <!-- Chat Area -->
    <div id="chat-area">
      <div class="msg">
        <div class="msg-avatar">🛡️</div>
        <div class="msg-bubble">
          <strong>Sentinel AI (MiniMax-M3)</strong><br>
          Hello! I'm your AI safety assistant. I have live access to all your sensor readings.
          Ask me anything — current risk analysis, what a sensor reading means, safety recommendations,
          or how to configure your automation rules.
        </div>
      </div>
    </div>

    <!-- Input -->
    <div id="chat-input-row">
      <textarea id="chat-input" placeholder="Ask anything about your sensors, safety, or automation..." onkeydown="if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();sendChat()}"></textarea>
      <button id="chat-send" onclick="sendChat()">Send ➤</button>
    </div>
  </div>

  <!-- Sidebar: Prompt Templates -->
  <div id="console-sidebar">
    <div class="card-title" style="margin-bottom:8px">Quick Prompts</div>
    <div class="prompt-template" onclick="usePrompt('Analyze the current sensor readings and tell me if there is any safety concern.')">
      <strong>🔍 Safety Analysis</strong><span>Full analysis of current readings</span>
    </div>
    <div class="prompt-template" onclick="usePrompt('What is the current risk score based on and how is it calculated?')">
      <strong>📊 Risk Score Explained</strong><span>How the composite score works</span>
    </div>
    <div class="prompt-template" onclick="usePrompt('What automation rules should I add to better protect my space given the current sensor configuration?')">
      <strong>⚡ Rule Suggestions</strong><span>AI-recommended automation rules</span>
    </div>
    <div class="prompt-template" onclick="usePrompt('Is the current humidity level a concern for fire risk? Explain.')">
      <strong>💧 Humidity & Fire Risk</strong><span>Humidity impact on fire hazard</span>
    </div>
    <div class="prompt-template" onclick="usePrompt('Based on the current trend, will the gas level reach critical in the next few minutes?')">
      <strong>⏱ Trend Prediction</strong><span>ETA to critical extrapolation</span>
    </div>
    <div class="prompt-template" onclick="usePrompt('What are the best threshold values for a home kitchen environment?')">
      <strong>🏠 Threshold Advice</strong><span>Calibration guidance</span>
    </div>
    <div class="prompt-template" onclick="usePrompt('If I smell gas right now, what exact steps should I take immediately?')">
      <strong>🚨 Emergency Protocol</strong><span>Step-by-step emergency response</span>
    </div>
  </div>

</div><!-- /page -->
</div><!-- /tab-console -->

<!-- ─── PDF Report Template (hidden) ──────────────────────────────────── -->
<div id="pdf-report" style="display:none;width:800px;font-family:Inter,sans-serif;background:#07090f;color:#e2e8f0">
  <div style="padding:40px">
    <div style="display:flex;align-items:center;gap:14px;margin-bottom:30px;border-bottom:2px solid #1e3a5f;padding-bottom:20px">
      <div style="width:44px;height:44px;border-radius:10px;background:linear-gradient(135deg,#3b82f6,#8b5cf6);display:flex;align-items:center;justify-content:center;font-size:20px">🛡️</div>
      <div>
        <div style="font-size:1.5rem;font-weight:900">Sentinel Watch</div>
        <div style="font-size:.8rem;color:#64748b">Multi-Sensor AI Safety & Automation Platform</div>
      </div>
      <div style="margin-left:auto;text-align:right;font-size:.75rem;color:#64748b;font-family:monospace" id="pdf-meta"></div>
    </div>
    <div id="pdf-body"></div>
  </div>
</div>

<script>
// ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
// JAVASCRIPT — Dashboard Logic
// ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

// ── State ──────────────────────────────────────────────────────────────────
let lastData = null;
let muted    = false;
let audioCtx = null;
let ruleLogic = "AND";

const LEVEL_COLORS = {
  SAFE:     { text: "var(--safe)",     bg: "var(--safe-bg)",     border: "var(--safe-border)",     cls: "" },
  WATCH:    { text: "var(--watch)",    bg: "var(--watch-bg)",    border: "var(--watch-border)",    cls: "lvl-watch" },
  WARNING:  { text: "var(--warning)",  bg: "var(--warning-bg)",  border: "var(--warning-border)",  cls: "lvl-warning" },
  CRITICAL: { text: "var(--critical)", bg: "var(--critical-bg)", border: "var(--critical-border)", cls: "lvl-critical" },
};
const BEACON_ICONS = { SAFE: "🛡️", WATCH: "👁️", WARNING: "⚠️", CRITICAL: "🚨" };
const SENSOR_KEYS  = ["gas","temp","humidity","motion","gas_rate","sustained","level","risk_score","motion_absent_seconds"];
const ACTION_OUTPUTS = ["buzzer","led_red","led_yellow","led_green","relay_1","relay_2","ai_alert","notification"];

// ── Chart Setup ────────────────────────────────────────────────────────────
const gasCtx  = document.getElementById("gasChart").getContext("2d");
const tempCtx = document.getElementById("tempChart").getContext("2d");
const humCtx  = document.getElementById("humChart").getContext("2d");

const gasChart = new Chart(gasCtx, {
  type: "line",
  data: { labels: [], datasets: [
    { label: "Gas ADC", data: [], borderColor: "#3b82f6", backgroundColor: "rgba(59,130,246,.1)",
      fill: true, tension: 0.3, borderWidth: 2, pointRadius: 0 },
  ]},
  options: {
    animation: false, responsive: true, maintainAspectRatio: false,
    scales: {
      x: { display: false },
      y: { min: 0, max: 4095, grid: { color: "rgba(255,255,255,.05)" },
           ticks: { color: "#64748b", font: { family: "'JetBrains Mono'" } } }
    },
    plugins: { legend: { display: false }, tooltip: { mode: "index" } }
  }
});

function makeSparkChart(ctx, color) {
  return new Chart(ctx, {
    type: "line",
    data: { labels: [], datasets: [{ data: [], borderColor: color,
      backgroundColor: color.replace(")", ",.1)").replace("rgb","rgba"),
      fill: true, tension: 0.4, borderWidth: 1.5, pointRadius: 0 }] },
    options: {
      animation: false, responsive: true, maintainAspectRatio: false,
      scales: { x: { display: false }, y: { grid: { color: "rgba(255,255,255,.04)" },
        ticks: { color: "#64748b", font: { size: 10, family: "'JetBrains Mono'" } } } },
      plugins: { legend: { display: false } }
    }
  });
}
const tempChart = makeSparkChart(tempCtx, "#ff9800");
const humChart  = makeSparkChart(humCtx,  "#06b6d4");

// ── SSE Connection ─────────────────────────────────────────────────────────
function connect() {
  const es = new EventSource("/stream");
  es.onmessage = e => {
    const d = JSON.parse(e.data);
    lastData = d;
    updateLive(d);
    updateAutomation(d);
    updateHistory(d);
    updateConsoleCtx(d);
  };
  es.onerror = () => {
    document.getElementById("conn-label").textContent = "OFFLINE";
    document.getElementById("live-dot").style.background = "var(--critical)";
    setTimeout(connect, 3000);
  };
  es.onopen = () => {
    document.getElementById("conn-label").textContent = "LIVE";
    document.getElementById("live-dot").style.background = "var(--safe)";
  };
}

// ── Live Tab Update ────────────────────────────────────────────────────────
let prevLevel = "SAFE";
let alertBannerTimeout = null;

function updateLive(d) {
  const level = d.level || "SAFE";
  const lc    = LEVEL_COLORS[level] || LEVEL_COLORS.SAFE;
  const cfg   = d.config || {};

  // Body class for beacon animation
  document.body.className = "";
  if (lc.cls) document.body.classList.add(lc.cls);

  // Beacon
  set("beacon",      BEACON_ICONS[level] || "🛡️");
  set("status-text", level);
  set("status-sub",  levelSubtext(d));
  style("status-text", "color", lc.text);

  // Alert banner
  if (level === "CRITICAL" && prevLevel !== "CRITICAL") {
    showBanner(d.ai_cause || "Elevated hazard detected.");
    playAlert();
  } else if (level !== "CRITICAL") {
    hideBanner();
  }
  prevLevel = level;

  // ETA
  const etaEl = document.getElementById("eta-display");
  if (d.eta_critical !== null && d.eta_critical !== undefined && level !== "CRITICAL") {
    etaEl.style.display = "block";
    set("eta-val", d.eta_critical);
  } else {
    etaEl.style.display = "none";
  }

  // Gauge
  const score = d.risk_score || 0;
  const ARC   = 283;
  const offset = ARC - (score / 100) * ARC;
  const arcPath = document.getElementById("g-arc");
  if (arcPath) arcPath.style.strokeDashoffset = offset;
  const angle  = (score / 100) * Math.PI;
  const cx = 20 + 170 * Math.cos(Math.PI - angle);
  const cy = 105 - 90 * Math.sin(angle);
  setAttr("g-needle", "cx", cx);
  setAttr("g-needle", "cy", cy);
  set("gauge-score", score);
  style("gauge-score", "color", lc.text);

  // Vitals
  const gasColor  = d.gas  > (cfg.T_WARNING_MAX||1300) ? "var(--critical)"
                  : d.gas  > (cfg.T_WATCH_MAX  ||900)  ? "var(--warning)"
                  : d.gas  > (cfg.T_SAFE_MAX   ||500)  ? "var(--watch)"  : "var(--safe)";
  const tempColor = d.temp > 32 ? "var(--warning)" : d.temp > 28 ? "var(--watch)" : "var(--blue)";
  const humColor  = d.humidity < 30 ? "var(--warning)" : "var(--cyan)";

  setStyledVal("v-gas",    `${d.gas} ADC`,          "color", gasColor);
  setStyledVal("v-temp",   `${(d.temp||0).toFixed(1)}°C`,  "color", tempColor);
  setStyledVal("v-hum",    `${(d.humidity||0).toFixed(1)}%`, "color", humColor);
  setStyledVal("v-motion", d.motion ? "DETECTED" : "CLEAR", "color", d.motion ? "var(--safe)" : "var(--muted)");

  // Progress bars
  setBarWidth("b-gas",  (d.gas / 4095) * 100, gasColor);
  setBarWidth("b-temp", ((d.temp - 10) / 40)  * 100, tempColor);
  setBarWidth("b-hum",  d.humidity, humColor);

  // Signal
  updateRSSI(d.rssi || 0);

  // Stats
  set("st-count",  d.reading_count || 0);
  set("st-alerts", (d.alert_history||[]).length);
  set("st-peak",   d.gas_peak || "—");
  set("st-sus",    `${d.sustained||0}/15`);
  set("st-rate",   d.gas_rate >= 0 ? `+${d.gas_rate}` : `${d.gas_rate}`);
  set("st-devup",  fmtUptime(d.device_uptime || 0));
  set("hdr-uptime", fmtUptime(d.server_uptime || 0));

  // Triggered rules
  const tr = (d.triggered_rules||[]);
  set("triggered-rules-live", tr.length ? tr.join(" · ") : "None");

  // Level badges
  updateBadge("safe",     cfg.T_SAFE_MAX    || 500,  cfg.T_WATCH_MAX   || 900,  level, d.gas, 0, (cfg.T_SAFE_MAX||500)-1);
  updateBadge("watch",    cfg.T_WATCH_MAX   || 900,  cfg.T_WARNING_MAX || 1300, level, d.gas, cfg.T_SAFE_MAX||500, (cfg.T_WATCH_MAX||900)-1);
  updateBadge("warning",  cfg.T_WARNING_MAX || 1300, Infinity,                  level, d.gas, cfg.T_WATCH_MAX||900, (cfg.T_WARNING_MAX||1300)-1);
  updateBadge("critical", Infinity,                  Infinity,                  level, d.gas, cfg.T_WARNING_MAX||1300, "≥"+(cfg.T_WARNING_MAX||1300));

  set("range-safe",    `0 – ${(cfg.T_SAFE_MAX||500)-1}`);
  set("range-watch",   `${cfg.T_SAFE_MAX||500} – ${(cfg.T_WATCH_MAX||900)-1}`);
  set("range-warning", `${cfg.T_WATCH_MAX||900} – ${(cfg.T_WARNING_MAX||1300)-1}`);
  set("range-critical",`≥ ${cfg.T_WARNING_MAX||1300}`);
  set("bval-safe",    level==="SAFE"    ? d.gas : "—");
  set("bval-watch",   level==="WATCH"   ? d.gas : "—");
  set("bval-warning", level==="WARNING" ? d.gas : "—");
  set("bval-critical",level==="CRITICAL"? d.gas : "—");

  // Charts
  if (d.trend_gas && d.trend_gas.length) {
    const labels = d.trend_gas.map(p => p.t);
    gasChart.data.labels = labels;
    gasChart.data.datasets[0].data = d.trend_gas.map(p => p.v);
    gasChart.update("none");
  }
  if (d.trend_temp && d.trend_temp.length) {
    tempChart.data.labels = d.trend_temp.map(p => p.t);
    tempChart.data.datasets[0].data = d.trend_temp.map(p => p.v);
    tempChart.update("none");
  }
  if (d.trend_hum && d.trend_hum.length) {
    humChart.data.labels = d.trend_hum.map(p => p.t);
    humChart.data.datasets[0].data = d.trend_hum.map(p => p.v);
    humChart.update("none");
  }

  // AI Panel
  const aiChip = document.getElementById("ai-chip");
  const aiBusy = document.getElementById("ai-busy-row");
  const aiFields = document.getElementById("ai-fields");
  if (d.ai_busy) {
    aiBusy.style.display = "flex";
    aiFields.style.opacity = ".5";
  } else {
    aiBusy.style.display = "none";
    aiFields.style.opacity = "1";
  }
  const aiClass = d.ai_classification || level;
  const aiLC    = LEVEL_COLORS[aiClass.toUpperCase()] || lc;
  if (aiChip) {
    aiChip.textContent  = aiClass;
    aiChip.style.color  = aiLC.text;
    aiChip.style.background = aiLC.bg;
    aiChip.style.borderColor = aiLC.border;
  }
  set("ai-cause",      d.ai_cause      || "—");
  set("ai-severity",   d.ai_severity   || "—");
  set("ai-action",     d.ai_action     || "—");
  set("ai-prediction", d.ai_prediction || "—");
  if (d.ai_last_update) {
    set("ai-ts", `Last updated: ${new Date(d.ai_last_update * 1000).toLocaleTimeString()}`);
  }
}

// ── Automation Tab Update ──────────────────────────────────────────────────
let scenesRendered = false;
let lastRulesHash  = "";

function updateAutomation(d) {
  // Outputs
  const outMap = d.outputs || {};
  ["buzzer","led_red","led_yellow","led_green","relay_1","relay_2"].forEach(k => {
    const pill    = document.getElementById("out-" + k);
    const stateEl = document.getElementById("os-" + k);
    if (!pill) return;
    const on = outMap[k];
    pill.classList.toggle("active", on);
    if (stateEl) stateEl.textContent = on ? "ACTIVE" : "OFF";
  });

  // Scenes
  if (!scenesRendered && d.scenes) {
    const strip = document.getElementById("scenes-strip");
    strip.innerHTML = "";
    Object.entries(d.scenes).forEach(([id, sc]) => {
      const el = document.createElement("div");
      el.className = "scene-card";
      el.id = "scene-" + id;
      el.innerHTML = `<div style="font-size:1.5rem">${sc.name.split(" ")[0]}</div>
                      <div class="scene-name">${sc.name.replace(/^[^\s]+\s/,"")}</div>
                      <div class="scene-desc">${sc.description}</div>`;
      el.onclick = () => activateScene(id);
      strip.appendChild(el);
    });
    scenesRendered = true;
  }
  // Highlight active scene
  document.querySelectorAll(".scene-card").forEach(el => el.classList.remove("active-scene"));
  const activeEl = document.getElementById("scene-" + (d.active_scene || "home_mode"));
  if (activeEl) activeEl.classList.add("active-scene");

  // Update active scene in settings
  const activeSceneInfo = d.scenes && d.scenes[d.active_scene];
  if (activeSceneInfo) {
    set("active-scene-display", `${activeSceneInfo.name} — ${activeSceneInfo.description}`);
  }

  // Rules list (only re-render if changed)
  if (!d.rules) return;
  const hash = JSON.stringify(d.rules.map(r => `${r.id}:${r.enabled}:${r.trigger_count}`));
  if (hash === lastRulesHash) return;
  lastRulesHash = hash;

  const list = document.getElementById("rules-list");
  list.innerHTML = "";
  const total   = d.rules.length;
  const enabled = d.rules.filter(r => r.enabled).length;
  set("rules-summary", `${enabled}/${total} active`);

  d.rules.forEach(r => {
    const conds  = (r.conditions || []).map(c => `${c.sensor} ${c.op} ${JSON.stringify(c.value)}`).join(` ${r.logic||"AND"} `);
    const acts   = (r.actions   || []).map(a => `${a.output}→${a.state?"ON":"OFF"}`).join(", ");
    const catCls = { safety:"cat-safety", automation:"cat-automation", comfort:"cat-comfort", custom:"cat-custom" }[r.category] || "cat-custom";
    const row = document.createElement("div");
    row.className = "rule-row";
    row.id        = "rule-row-" + r.id;
    row.innerHTML = `
      <span class="rule-cat ${catCls}">${r.category||"custom"}</span>
      <div class="rule-info">
        <div class="rule-name">${r.name}</div>
        <div class="rule-desc">${r.description || (conds + " → " + acts)}</div>
        <div class="rule-meta">
          <span>IF: <b>${conds}</b></span>
          <span>THEN: <b>${acts}</b></span>
          <span class="rule-count">Triggered: ${r.trigger_count||0}×</span>
          <span>Cooldown: ${r.cooldown}s</span>
        </div>
      </div>
      <button class="rule-toggle ${r.enabled?"on":""}" id="rtog-${r.id}" onclick="toggleRule('${r.id}')" title="${r.enabled?'Disable':'Enable'}"></button>
      <button class="rule-del" onclick="deleteRule('${r.id}')" title="Delete">✕</button>`;
    list.appendChild(row);
  });

  // Flash triggered rules
  if (d.triggered_rules) {
    d.rules.forEach(r => {
      if (d.triggered_rules.includes(r.name)) {
        const el = document.getElementById("rule-row-" + r.id);
        if (el) { el.classList.remove("triggered-flash"); void el.offsetWidth; el.classList.add("triggered-flash"); }
      }
    });
  }
}

// ── History Tab Update ─────────────────────────────────────────────────────
let histLen = 0;
function updateHistory(d) {
  set("sum-readings", d.reading_count || 0);
  set("sum-alerts",   (d.alert_history||[]).length);
  set("sum-peak",     d.gas_peak || "—");
  set("sum-uptime",   fmtUptime(d.server_uptime || 0));

  const hist = d.alert_history || [];
  if (hist.length === histLen) return;
  histLen = hist.length;

  const list = document.getElementById("log-list");
  if (!hist.length) { list.innerHTML = `<div class="log-empty">No alerts yet. Monitoring normally.</div>`; return; }
  list.innerHTML = "";
  hist.forEach(h => {
    const row = document.createElement("div");
    row.className = "log-row";
    row.innerHTML = `
      <span class="log-ts">${h.ts}</span>
      <span class="log-lvl ${h.level}">${h.level}</span>
      <span class="mono" style="color:var(--muted2);font-size:.71rem">G:${h.gas}</span>
      <span class="mono" style="font-size:.71rem">${(h.temp||0).toFixed(1)}°C</span>
      <span class="mono" style="font-size:.71rem;color:var(--cyan)">${(h.hum||0).toFixed(0)}%</span>
      <span class="log-cause">${h.cause || h.action || "—"}</span>`;
    list.appendChild(row);
  });
}

// ── Console Tab Update ─────────────────────────────────────────────────────
function updateConsoleCtx(d) {
  set("ctx-gas",   `${d.gas} ADC`);
  set("ctx-temp",  `${(d.temp||0).toFixed(1)}°C`);
  set("ctx-hum",   `${(d.humidity||0).toFixed(1)}%`);
  set("ctx-level", `${d.level} / ${d.risk_score}`);
}

// ── AI Console Logic ───────────────────────────────────────────────────────
const chatArea = document.getElementById("chat-area");
let chatTypingEl = null;

async function sendChat() {
  const inp = document.getElementById("chat-input");
  const msg = inp.value.trim();
  if (!msg) return;
  inp.value = "";
  addMsg("user", msg, "👤");

  chatTypingEl = document.createElement("div");
  chatTypingEl.className = "msg";
  chatTypingEl.innerHTML = `<div class="msg-avatar">🛡️</div>
    <div class="msg-bubble"><div class="typing-indicator">
      <div class="typing-dot"></div><div class="typing-dot"></div><div class="typing-dot"></div>
    </div></div>`;
  chatArea.appendChild(chatTypingEl);
  chatArea.scrollTop = chatArea.scrollHeight;

  try {
    const resp = await fetch("/api/console", {
      method: "POST", headers: {"Content-Type":"application/json"},
      body: JSON.stringify({ message: msg })
    });
    const data = await resp.json();
    chatTypingEl.remove();
    addMsg("ai", data.reply || data.error || "—", "🛡️");
  } catch(e) {
    chatTypingEl.remove();
    addMsg("ai", "Connection error: " + e.message, "🛡️");
  }
}

function addMsg(role, text, avatar) {
  const el = document.createElement("div");
  el.className = `msg ${role === "user" ? "user" : ""}`;
  el.innerHTML = `<div class="msg-avatar">${avatar}</div>
                  <div class="msg-bubble">${text.replace(/\n/g,"<br>")}</div>`;
  chatArea.appendChild(el);
  chatArea.scrollTop = chatArea.scrollHeight;
}

function usePrompt(text) {
  document.getElementById("chat-input").value = text;
  switchTab("console");
  document.getElementById("chat-input").focus();
}

// ── Rule Builder ───────────────────────────────────────────────────────────
function addCondition() {
  const list = document.getElementById("cond-list");
  const row  = document.createElement("div");
  row.className = "cond-row";
  row.innerHTML = `
    <select class="cond-sensor">
      ${SENSOR_KEYS.map(k=>`<option value="${k}">${k}</option>`).join("")}
    </select>
    <select class="cond-op"><option>>></option><option><</option><option>>=</option><option><=</option><option>==</option><option>!=</option></select>
    <input type="text" class="cond-val rule-input" placeholder="value" style="width:70px">
    <button class="del-cond" onclick="this.parentElement.remove()">✕</button>`;
  list.appendChild(row);
}

function addAction() {
  const list = document.getElementById("action-list");
  const row  = document.createElement("div");
  row.className = "action-row";
  row.innerHTML = `
    <select class="action-output">
      ${ACTION_OUTPUTS.map(k=>`<option value="${k}">${k}</option>`).join("")}
    </select>
    <select class="action-state"><option value="true">ON / true</option><option value="false">OFF / false</option></select>
    <button class="del-action" onclick="this.parentElement.remove()">✕</button>`;
  list.appendChild(row);
}

function setLogic(l) {
  ruleLogic = l;
  document.getElementById("logic-and").classList.toggle("active", l === "AND");
  document.getElementById("logic-or").classList.toggle("active",  l === "OR");
}

async function saveRule() {
  const name = document.getElementById("new-rule-name").value.trim();
  if (!name) { alert("Enter a rule name."); return; }

  const conds = [...document.querySelectorAll(".cond-row")].map(row => ({
    sensor: row.querySelector(".cond-sensor").value,
    op:     row.querySelector(".cond-op").value,
    value:  parseCondValue(row.querySelector(".cond-val").value),
  }));
  const actions = [...document.querySelectorAll(".action-row")].map(row => ({
    output: row.querySelector(".action-output").value,
    state:  row.querySelector(".action-state").value === "true",
  }));

  if (!conds.length)   { alert("Add at least one condition."); return; }
  if (!actions.length) { alert("Add at least one action.");    return; }

  const cooldown = parseInt(document.getElementById("new-rule-cooldown").value) || 15;
  const resp = await fetch("/api/rules/add", {
    method: "POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({ name, conditions: conds, actions, logic: ruleLogic, cooldown })
  });
  const d = await resp.json();
  if (d.ok) {
    document.getElementById("new-rule-name").value = "";
    document.getElementById("cond-list").innerHTML   = "";
    document.getElementById("action-list").innerHTML = "";
    lastRulesHash = "";  // force re-render
  }
}

function parseCondValue(v) {
  if (v.startsWith("[")) { try { return JSON.parse(v); } catch(e){} }
  const n = parseFloat(v);
  return isNaN(n) ? v : n;
}

async function toggleRule(id) {
  await fetch(`/api/rules/${id}/toggle`, { method: "POST" });
  lastRulesHash = "";
}

async function deleteRule(id) {
  if (!confirm("Delete this rule?")) return;
  await fetch(`/api/rules/${id}`, { method: "DELETE" });
  lastRulesHash = "";
}

async function activateScene(id) {
  const resp = await fetch(`/api/scene/${id}`, { method: "POST" });
  const d = await resp.json();
  if (d.ok) {
    document.querySelectorAll(".scene-card").forEach(el => el.classList.remove("active-scene"));
    const el = document.getElementById("scene-" + id);
    if (el) el.classList.add("active-scene");
  }
}

// ── Settings Logic ─────────────────────────────────────────────────────────
function syncNum(k, v)    { const el = document.getElementById("num-"   + k); if(el) el.value = v; }
function syncSlider(k, v) { const el = document.getElementById("sl-"    + k); if(el) el.value = v; }

async function applyThresholds() {
  const payload = {
    T_SAFE_MAX:    parseInt(document.getElementById("num-safe").value),
    T_WATCH_MAX:   parseInt(document.getElementById("num-watch").value),
    T_WARNING_MAX: parseInt(document.getElementById("num-warning").value),
    RISE_THRESHOLD: parseInt(document.getElementById("num-rise").value),
    ALERT_COOLDOWN: parseInt(document.getElementById("num-cooldown").value),
  };
  const resp = await fetch("/api/config", {
    method: "POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify(payload)
  });
  const d = await resp.json();
  const el = document.getElementById("settings-status");
  if (d.ok) { el.textContent = "✓ Thresholds applied"; el.style.color = "var(--safe)"; }
  else      { el.textContent = "✗ Failed";             el.style.color = "var(--critical)"; }
  setTimeout(() => el.textContent = "", 3000);
}

async function applyAIKeys() {
  const minimax = document.getElementById("minimax-key").value.trim();
  const gemini  = document.getElementById("gemini-key").value.trim();
  const payload = {};
  if (minimax && !minimax.startsWith("***")) payload.MINIMAX_API_KEY = minimax;
  if (gemini  && !gemini.startsWith("***"))  payload.GEMINI_API_KEY  = gemini;
  const resp = await fetch("/api/config", {
    method:"POST", headers:{"Content-Type":"application/json"}, body: JSON.stringify(payload)
  });
  const d = await resp.json();
  const el = document.getElementById("settings-status");
  if (d.ok) { el.textContent = "✓ AI keys updated"; el.style.color="var(--safe)"; }
  setTimeout(() => el.textContent = "", 3000);
}

// ── Helpers ────────────────────────────────────────────────────────────────
function set(id, v)              { const el = document.getElementById(id); if(el) el.textContent = v; }
function setAttr(id, attr, v)    { const el = document.getElementById(id); if(el) el.setAttribute(attr, v); }
function style(id, prop, v)      { const el = document.getElementById(id); if(el) el.style[prop] = v; }
function setStyledVal(id, text, prop, val) { const el = document.getElementById(id); if(el){el.textContent=text;el.style[prop]=val;} }
function setBarWidth(id, pct, col) { const el = document.getElementById(id); if(el){el.style.width=Math.min(100,Math.max(0,pct))+'%';el.style.background=col;} }

function levelSubtext(d) {
  const l = d.level;
  if (l === "SAFE")     return "All parameters nominal<br>Monitoring continuously";
  if (l === "WATCH")    return `Gas: ${d.gas} ADC<br>Rate: +${d.gas_rate} — early trend`;
  if (l === "WARNING")  return `Gas: ${d.gas} ADC<br>Elevated — take action`;
  if (l === "CRITICAL") return `HAZARD DETECTED<br>Risk: ${d.risk_score}/100`;
  return "";
}

function updateRSSI(rssi) {
  const bars = document.querySelectorAll(".sig-bar");
  const qual = rssi > -50 ? "Excellent" : rssi > -65 ? "Good" : rssi > -75 ? "Fair" : rssi > -85 ? "Poor" : "Very Poor";
  const strength = rssi > -50 ? 5 : rssi > -65 ? 4 : rssi > -75 ? 3 : rssi > -85 ? 2 : 1;
  const color = rssi > -65 ? "var(--safe)" : rssi > -80 ? "var(--warning)" : "var(--critical)";
  bars.forEach((b,i) => { b.style.background = i < strength ? color : "rgba(255,255,255,.07)"; });
  set("rssi-val", rssi ? `${rssi} dBm` : "-- dBm");
  set("rssi-qual", rssi ? qual : "No data");
}

function updateBadge(name, _upper, _upper2, level, gas, lo, hi) {
  const el    = document.getElementById("badge-" + name);
  const upper = name === "safe" ? "SAFE" : name === "watch" ? "WATCH" : name === "warning" ? "WARNING" : "CRITICAL";
  if (!el) return;
  el.classList.toggle("active", level === upper);
  if (level === upper) {
    const c = LEVEL_COLORS[upper];
    el.style.borderColor   = c.text;
    el.style.background    = c.bg;
  } else {
    el.style.borderColor = "var(--border)";
    el.style.background  = "var(--card)";
  }
}

function fmtUptime(s) {
  if (!s) return "--";
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  return h > 0 ? `${h}h ${m}m` : m > 0 ? `${m}m ${sec}s` : `${sec}s`;
}

function showBanner(cause) {
  const b = document.getElementById("alert-banner");
  document.getElementById("banner-body").textContent = cause || "Elevated hazard pattern detected.";
  b.classList.add("show");
  clearTimeout(alertBannerTimeout);
  alertBannerTimeout = setTimeout(hideBanner, 8000);
}

function hideBanner() {
  document.getElementById("alert-banner").classList.remove("show");
}

// ── Audio ──────────────────────────────────────────────────────────────────
function playAlert() {
  if (muted) return;
  try {
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    [440, 880, 440, 880].forEach((freq, i) => {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.connect(gain); gain.connect(audioCtx.destination);
      osc.frequency.value = freq;
      osc.type = "square";
      const start = audioCtx.currentTime + i * 0.2;
      gain.gain.setValueAtTime(0.3, start);
      gain.gain.exponentialRampToValueAtTime(0.001, start + 0.18);
      osc.start(start); osc.stop(start + 0.18);
    });
  } catch(e) {}
}

function toggleMute() {
  muted = !muted;
  document.getElementById("mute-btn").textContent = muted ? "🔇 Muted" : "🔔 Sound";
}

// ── Tab Switching ──────────────────────────────────────────────────────────
function switchTab(name) {
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
  const panelEl = document.getElementById("tab-" + name);
  const btnEl   = document.getElementById("btn-" + name);
  if (panelEl) panelEl.classList.add("active");
  if (btnEl)   btnEl.classList.add("active");
}

// ── Export ─────────────────────────────────────────────────────────────────
async function exportPDF() {
  const d = lastData;
  if (!d) { alert("No data yet"); return; }
  const meta = document.getElementById("pdf-meta");
  if (meta) meta.innerHTML = `Generated: ${new Date().toLocaleString()}<br>Server uptime: ${fmtUptime(d.server_uptime||0)}<br>Total readings: ${d.reading_count||0}`;
  const body = document.getElementById("pdf-body");
  if (body) body.innerHTML = `
    <table style="width:100%;border-collapse:collapse;font-size:.85rem;margin-bottom:20px">
      <tr style="background:#0e1e35;color:#94a3b8"><th style="padding:8px;text-align:left">Sensor</th><th style="padding:8px;text-align:left">Value</th><th>Status</th></tr>
      <tr><td style="padding:8px">Gas ADC</td><td style="font-family:monospace">${d.gas}</td><td><b style="color:${LEVEL_COLORS[d.level]?.text||'white'}">${d.level}</b></td></tr>
      <tr><td style="padding:8px">Temperature</td><td style="font-family:monospace">${(d.temp||0).toFixed(1)}°C</td><td>—</td></tr>
      <tr><td style="padding:8px">Humidity</td><td style="font-family:monospace">${(d.humidity||0).toFixed(1)}%</td><td>—</td></tr>
      <tr><td style="padding:8px">Motion</td><td style="font-family:monospace">${d.motion?"Detected":"Clear"}</td><td>—</td></tr>
      <tr><td style="padding:8px">Risk Score</td><td style="font-family:monospace;font-size:1.1em"><b>${d.risk_score}/100</b></td><td>—</td></tr>
    </table>
    <div style="background:#0e1e35;border-radius:8px;padding:16px;margin-bottom:16px">
      <div style="font-size:.65rem;color:#64748b;text-transform:uppercase;letter-spacing:.1em;margin-bottom:10px">AI Analysis</div>
      <b>Cause:</b> ${d.ai_cause||'—'}<br><br>
      <b>Severity:</b> ${d.ai_severity||'—'}<br><br>
      <b>Action:</b> ${d.ai_action||'—'}<br><br>
      <b>Prediction:</b> ${d.ai_prediction||'—'}
    </div>
    <div style="font-size:.75rem;color:#64748b">Sentinel Watch — AI Hazard Platform | Generated by MiniMax-M3 + Sentinel Analytics Engine</div>`;

  const reportEl = document.getElementById("pdf-report");
  reportEl.style.display = "block";
  html2pdf().set({ margin:0, filename:"sentinel_watch_report.pdf",
    html2canvas:{scale:2}, jsPDF:{format:"a4"} }).from(reportEl).save()
    .then(() => reportEl.style.display = "none");
}

function exportCSV() {
  const d = lastData;
  if (!d || !d.alert_history) { alert("No history yet"); return; }
  let csv = "Timestamp,Level,Gas,Temp,Humidity,Risk,Cause,Action\n";
  d.alert_history.forEach(h => {
    csv += `"${h.ts}","${h.level}",${h.gas},${(h.temp||0).toFixed(1)},${(h.hum||0).toFixed(1)},${h.risk},"${(h.cause||"").replace(/"/g,'""')}","${(h.action||"").replace(/"/g,'""')}"\n`;
  });
  const a = document.createElement("a");
  a.href = "data:text/csv;charset=utf-8," + encodeURIComponent(csv);
  a.download = "sentinel_history.csv";
  a.click();
}

// ── Boot ───────────────────────────────────────────────────────────────────
// Preload rule builder with one empty condition + action
addCondition();
addAction();

// Seed slider values from server config on load
fetch("/api/config").then(r=>r.json()).then(cfg => {
  const map = {safe:"T_SAFE_MAX", watch:"T_WATCH_MAX", warning:"T_WARNING_MAX", rise:"RISE_THRESHOLD", cooldown:"ALERT_COOLDOWN"};
  Object.entries(map).forEach(([k, v]) => {
    if (cfg[v] !== undefined) { syncNum(k, cfg[v]); syncSlider(k, cfg[v]); }
  });
}).catch(()=>{});

connect();
</script>

<!-- PDF hidden report template end is above -->
</body>
</html>"""


@app.route("/")
def dashboard():
    return DASHBOARD_HTML


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# SECTION 11 — ENTRY POINT
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

if __name__ == "__main__":
    print("=" * 65)
    print("  SENTINEL WATCH — HACKATHON EDITION (v4.0)")
    print("  Multi-Sensor AI Safety & General Automation Platform")
    print("=" * 65)
    print(f"  Dashboard   →  http://0.0.0.0:5000")
    print(f"  Ingest      →  POST http://0.0.0.0:5000/ingest")
    print(f"  Legacy GET  →  GET  http://0.0.0.0:5000/reading?gas=&temp=&motion=")
    print(f"  SSE Stream  →  http://0.0.0.0:5000/stream")
    print(f"  JSON Report →  http://0.0.0.0:5000/api/report")
    print("=" * 65)
    print(f"  AI: MiniMax-M3 (NVIDIA NIM)  +  Gemini fallback")
    print(f"  Sensors: MQ-2 + DHT22 + LM35 + PIR")
    print(f"  Relay: Optional (fail-safe if not wired)")
    print("=" * 65)
    # !! Replace host IP and port if needed !!
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
