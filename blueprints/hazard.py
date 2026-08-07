# ============================================================
#  blueprints/hazard.py — SENTINEL WATCH CORE + ESP32 Integration
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================
#
#  ╔══════════════════════════════════════════════════════════╗
#  ║   ESP32 INTEGRATION PROTOCOL                           ║
#  ╠══════════════════════════════════════════════════════════╣
#  ║  POST /hazard/ingest  ← ESP32 sends every 300ms        ║
#  ║  Body: { gas, temp, humidity, motion, rssi, uptime }   ║
#  ║                                                        ║
#  ║  Response to ESP32:                                    ║
#  ║  { buzzer, led_red, led_yellow, led_green,             ║
#  ║    relay_1, relay_2, level, risk }                     ║
#  ║                                                        ║
#  ║  relay_1 → Kitchen Exhaust Fan (device_id 4)           ║
#  ║  relay_2 → Gas Alarm Relay     (device_id 5)           ║
#  ║                                                        ║
#  ║  GET /hazard/stream  ← Browser SSE (real-time)         ║
#  ╚══════════════════════════════════════════════════════════╝

from flask import Blueprint, request, jsonify, Response, current_app
import threading
import time
import json
import datetime
from collections import deque

from database import query, log_device_action, get_db
from config import Config

hazard_bp = Blueprint("hazard", __name__, url_prefix="/hazard")

# ─────────────────────────────────────────────────────────────────────────────
# RUNTIME SENSOR STATE (thread-safe)
# ─────────────────────────────────────────────────────────────────────────────
lock          = threading.Lock()
server_start  = time.time()

# Rolling windows (analytics)
WINDOW = 15
gas_win  = deque(maxlen=WINDOW)
temp_win = deque(maxlen=WINDOW)
hum_win  = deque(maxlen=WINDOW)

# Chart trend buffers (80 points)
trend_gas  = deque(maxlen=80)
trend_temp = deque(maxlen=80)
trend_hum  = deque(maxlen=80)

# Alert history ring buffer
alert_ring = deque(maxlen=50)

last_motion_time = time.time()

# Runtime threshold (can be overridden by scenes/settings)
sentinel_cfg = dict(Config.SENTINEL)

# Main sensor state dict — SSE stream broadcasts this
sensor_state = {
    "gas": 0, "temp": 0.0, "humidity": 50.0, "motion": 0,
    "rssi": 0, "device_uptime": 0, "esp32_connected": False, "last_seen": 0,
    "motion_absent_seconds": 0.0,
    "gas_rate": 0, "gas_avg": 0, "gas_peak": 0,
    "temp_avg": 0.0, "hum_avg": 0.0,
    "sustained": 0, "level": "SAFE", "risk_score": 0, "eta_critical": None,
    "triggered_rules": [],
    "ai_classification": "SAFE", "ai_cause": "Sensor readings are within normal range.", "ai_severity": "Risk remains low and stable.",
    "ai_action": "Nothing needs to be done right now.", "ai_prediction": "No significant change expected in the next 60s.",
    "ai_last_update": 0, "ai_busy": False, "ai_error": "",
    "last_alert_time": 0, "active_scene": "home_mode",
    "reading_count": 0,
}

# Physical output commands (what ESP32 should do RIGHT NOW)
outputs = {
    "buzzer": False, "led_red": False, "led_yellow": False, "led_green": False,
    "relay_1": False, "relay_2": False,
}


def _fallback_ai_fields(level, risk_score):
    if level == "WATCH":
        return {
            "ai_classification": "WATCH",
            "ai_cause": "Readings are moving toward the watch threshold.",
            "ai_severity": f"Risk is rising and should be monitored closely at {risk_score}/100.",
            "ai_action": "Keep the area under observation and prepare ventilation.",
            "ai_prediction": "The gas trend could rise further within 60s if conditions stay the same.",
            "ai_last_update": 0,
            "ai_error": "",
        }
    if level == "WARNING":
        return {
            "ai_classification": "WARNING",
            "ai_cause": "Gas levels are above the warning threshold and need attention.",
            "ai_severity": f"Risk is elevated at {risk_score}/100 and the trend is still active.",
            "ai_action": "Ventilate the area immediately and inspect the source.",
            "ai_prediction": "Conditions may worsen quickly within the next 60s.",
            "ai_last_update": 0,
            "ai_error": "",
        }
    if level == "CRITICAL":
        return {
            "ai_classification": "CRITICAL",
            "ai_cause": "Gas levels are at a critical hazard threshold.",
            "ai_severity": f"Risk is severe at {risk_score}/100 and requires immediate action.",
            "ai_action": "Evacuate the area and trigger emergency ventilation or shutdown.",
            "ai_prediction": "The situation may become unsafe within 60s if it is ignored.",
            "ai_last_update": 0,
            "ai_error": "",
        }
    return {
        "ai_classification": "SAFE",
        "ai_cause": "Sensor readings are within normal range.",
        "ai_severity": f"Risk remains low at {risk_score}/100.",
        "ai_action": "Nothing needs to be done right now.",
        "ai_prediction": "No significant change expected in the next 60s.",
        "ai_last_update": 0,
        "ai_error": "",
    }

# !! UI-requested overrides: if a user toggles a relay-linked device
#    in the Control Panel, it queues here and overrides automation on
#    the next ESP32 poll cycle (then auto-clears).
pending_commands = {}   # {"relay_1": True/False, "relay_2": True/False}


# ─────────────────────────────────────────────────────────────────────────────
# ANALYTICS ENGINE
# ─────────────────────────────────────────────────────────────────────────────

def compute_analytics(gas, temp, humidity):
    cfg   = sentinel_cfg
    gvals = list(gas_win)
    n     = len(gvals)

    gas_rate  = int(gvals[-1] - gvals[0]) if n >= 2 else 0
    gas_avg   = int(sum(gvals) / n)       if n     else gas
    gas_peak  = max(gvals)                if n     else gas
    sustained = sum(1 for v in gvals if v >= cfg["T_WATCH_MAX"])

    t_vals   = list(temp_win)
    temp_avg = round(sum(t_vals) / len(t_vals), 1) if t_vals else temp
    h_vals   = list(hum_win)
    hum_avg  = round(sum(h_vals) / len(h_vals), 1) if h_vals else humidity

    # Alert level
    if gas >= cfg["T_WARNING_MAX"]:  level = "CRITICAL"
    elif gas >= cfg["T_WATCH_MAX"]:  level = "WARNING"
    elif gas >= cfg["T_SAFE_MAX"]:   level = "WATCH"
    else:                            level = "SAFE"

    # Composite risk score 0–100
    c_gas  = min(gas / 4095.0, 1.0)
    c_rise = min(max(gas_rate, 0) / 600.0, 1.0)
    c_sus  = min(sustained / max(WINDOW, 1), 1.0)
    c_temp = min(max(temp - 20.0, 0.0) / 40.0, 1.0)
    c_hum  = max(0.0, (60.0 - humidity) / 60.0) if humidity > 0 else 0.5
    risk   = int((c_gas*0.40 + c_rise*0.30 + c_sus*0.15 + c_temp*0.10 + c_hum*0.05)*100)
    risk   = min(max(risk, 0), 100)

    # ETA to CRITICAL
    eta = None
    if gas_rate > 0 and n >= 2 and gas < cfg["T_WARNING_MAX"]:
        ups = (gas_rate / max(n-1, 1)) * (1.0/0.3)
        if ups > 0:
            eta = max(0, round((cfg["T_WARNING_MAX"] - gas) / ups))

    return {
        "gas_rate": gas_rate, "gas_avg": gas_avg, "gas_peak": gas_peak,
        "temp_avg": temp_avg, "hum_avg": hum_avg,
        "sustained": sustained, "level": level,
        "risk_score": risk, "eta_critical": eta,
    }


# ─────────────────────────────────────────────────────────────────────────────
# AUTOMATION RULE ENGINE
# ─────────────────────────────────────────────────────────────────────────────

def _eval_cond(cond, state):
    sensor = cond.get("sensor","")
    op     = cond.get("op",">")
    value  = cond.get("value",0)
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
            return (actual >= lo or actual <= hi) if lo > hi else lo <= actual <= hi
    except Exception:
        return False
    return False


def evaluate_rules(eval_state):
    """
    Load enabled rules from DB, evaluate against eval_state.
    Returns (output_commands, triggered_rule_names, ai_requested).
    Also fires device toggles for rules that target SmartHome devices.
    """
    now     = time.time()
    rules   = query(
        "SELECT id,name,enabled,conditions_json,logic,actions_json,cooldown,last_triggered,trigger_count "
        "FROM automation_rules WHERE enabled=1", fetchall=True
    )
    merged  = {k: False for k in outputs}
    ai_req  = False
    names   = []
    notifs  = []

    for r in (rules or []):
        cooldown = r["cooldown"] or 15
        if (now - (r["last_triggered"] or 0)) < cooldown:
            continue

        conds   = json.loads(r["conditions_json"] or "[]")
        results = [_eval_cond(c, eval_state) for c in conds]
        if not results:
            continue
        logic = (r["logic"] or "AND").upper()
        fired = all(results) if logic == "AND" else any(results)
        if not fired:
            continue

        # Update stats
        query(
            "UPDATE automation_rules SET last_triggered=?,trigger_count=trigger_count+1 WHERE id=?",
            (now, r["id"]), commit=True
        )
        names.append(r["name"])

        for action in json.loads(r["actions_json"] or "[]"):
            out   = action.get("output","")
            state_val = action.get("state", True)
            if out == "ai_alert" and state_val:
                ai_req = True
            elif out == "notification":
                notifs.append(action.get("message","Automation triggered"))
            elif out == "device_toggle":
                # !! Automation can toggle a specific SmartHome device !!
                _toggle_device_by_id(action.get("device_id"), triggered_by="automation")
            elif out in merged and state_val:
                merged[out] = True

    # Add any notifications
    for msg in notifs:
        query(
            "INSERT INTO notifications (title,message,type) VALUES (?,?,?)",
            ("Automation", msg, "automation"), commit=True
        )

    return merged, names, ai_req


def _toggle_device_by_id(device_id, triggered_by="automation"):
    """Toggle a SmartHome device status and emit SocketIO event."""
    if not device_id:
        return
    dev = query("SELECT id,name,status FROM devices WHERE id=?", (device_id,), fetchone=True)
    if not dev:
        return
    new_status = "OFF" if dev["status"] == "ON" else "ON"
    query("UPDATE devices SET status=? WHERE id=?", (new_status, device_id), commit=True)
    log_device_action(device_id, dev["name"], new_status, triggered_by)
    # Emit via SocketIO if available
    try:
        from app import socketio
        socketio.emit("device_update", {
            "device_id": device_id, "device_name": dev["name"],
            "status": new_status, "triggered_by": triggered_by
        })
    except Exception:
        pass


def _sync_relay_devices(new_outputs):
    """
    !! INTEGRATION CORE !!
    When relay_1 or relay_2 state changes, update the linked SmartHome device
    so it appears ON/OFF in the Control Panel and Floor Plan.
    """
    for channel, state_val in new_outputs.items():
        if channel not in Config.ESP32_RELAY_CHANNELS:
            continue
        dev = query(
            "SELECT id,name,status FROM devices WHERE relay_channel=?",
            (channel,), fetchone=True
        )
        if not dev:
            continue
        new_status = "ON" if state_val else "OFF"
        if dev["status"] == new_status:
            continue  # No change
        query("UPDATE devices SET status=? WHERE id=?", (new_status, dev["id"]), commit=True)
        log_device_action(dev["id"], dev["name"], new_status, "sentinel")
        # Update sensor device current_value display
        try:
            from app import socketio
            socketio.emit("device_update", {
                "device_id":   dev["id"],
                "device_name": dev["name"],
                "status":      new_status,
                "triggered_by":"sentinel",
            })
        except Exception:
            pass


def _update_sensor_device_values(gas, temp, humidity, motion):
    """
    Update current_value on sensor-type devices so they display live readings
    in the Control Panel and Floor Plan tooltips.
    Device IDs: 6=MQ-2, 7=DHT22, 8=PIR (from database seed)
    """
    try:
        query("UPDATE devices SET current_value=? WHERE id=6",
              (f"{gas} ADC",), commit=True)
        query("UPDATE devices SET current_value=? WHERE id=7",
              (f"{temp:.1f}°C | {humidity:.0f}%",), commit=True)
        query("UPDATE devices SET current_value=?,status=? WHERE id=8",
              (f"{'Detected' if motion else 'Clear'}",
               "ON" if motion else "OFF"), commit=True)
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────
# MAIN SENSOR PROCESSING PIPELINE
# ─────────────────────────────────────────────────────────────────────────────

def process_sensor_data(gas, temp, humidity, motion, rssi=0, dev_uptime=0):
    """
    Full pipeline:
    1. Update rolling windows + trend buffers
    2. Compute analytics
    3. Evaluate automation rules → produce ESP32 output commands
    4. Apply UI-requested pending_commands (overrides)
    5. Sync relay → SmartHome device states
    6. Update sensor device display values
    7. Trigger AI if needed
    8. Persist reading to DB (every 10th reading)
    Returns (analytics, final_output_commands)
    """
    global last_motion_time

    now = time.time()

    # 1. Windows
    gas_win.append(gas)
    temp_win.append(temp)
    hum_win.append(humidity)
    elapsed = round(now - server_start, 1)
    trend_gas.append({"t": elapsed, "v": gas})
    trend_temp.append({"t": elapsed, "v": temp})
    trend_hum.append({"t": elapsed, "v": humidity})

    if motion:
        last_motion_time = now
    motion_absent = round(now - last_motion_time, 1)

    # 2. Analytics
    analytics = compute_analytics(gas, temp, humidity)

    # 3. Build eval state for rule engine
    eval_state = {
        **sensor_state,
        "gas": gas, "temp": temp, "humidity": humidity,
        "motion": motion, "motion_absent_seconds": motion_absent,
        "gas_rate": analytics["gas_rate"],
        "sustained": analytics["sustained"],
        "level": analytics["level"],
        "risk_score": analytics["risk_score"],
        "time_hour": datetime.datetime.now().hour,
    }

    # 4. Evaluate automation rules
    new_outs, triggered_names, ai_req = evaluate_rules(eval_state)

    # Clear outputs if SAFE and no rules fired
    if analytics["level"] == "SAFE" and not triggered_names:
        for k in new_outs:
            new_outs[k] = False

    # 5. Apply UI pending overrides (highest priority)
    with lock:
        for ch, state_val in pending_commands.items():
            if ch in new_outs:
                new_outs[ch] = state_val
        pending_commands.clear()

    # 6. Sync relay state → SmartHome device states
    _sync_relay_devices(new_outs)

    # 7. Update sensor device display values (every reading)
    _update_sensor_device_values(gas, temp, humidity, motion)

    # 8. Update global sensor state
    with lock:
        sensor_state.update({
            "gas": gas, "temp": temp, "humidity": humidity,
            "motion": motion, "rssi": rssi, "device_uptime": dev_uptime,
            "esp32_connected": True, "last_seen": now,
            "motion_absent_seconds": motion_absent,
            "gas_rate": analytics["gas_rate"],
            "gas_avg":  analytics["gas_avg"],
            "gas_peak": analytics["gas_peak"],
            "temp_avg": analytics["temp_avg"],
            "hum_avg":  analytics["hum_avg"],
            "sustained": analytics["sustained"],
            "level":     analytics["level"],
            "risk_score": analytics["risk_score"],
            "eta_critical": analytics["eta_critical"],
            "triggered_rules": triggered_names,
            **_fallback_ai_fields(analytics["level"], analytics["risk_score"]),
            "reading_count": sensor_state["reading_count"] + 1,
        })
        for k, v in new_outs.items():
            if k in outputs:
                outputs[k] = v

        # Trigger AI in background thread if needed and cooldown passed
        if ai_req and not sensor_state["ai_busy"]:
            since_last = now - sensor_state.get("last_alert_time", 0)
            if since_last > sentinel_cfg["ALERT_COOLDOWN"]:
                sensor_state["ai_busy"] = True
                _snap_state  = dict(sensor_state)
                _snap_ana    = dict(analytics)
                _snap_cfg    = dict(sentinel_cfg)
                threading.Thread(
                    target=_run_hazard_ai,
                    args=(_snap_state, _snap_ana, _snap_cfg),
                    daemon=True
                ).start()

    # 9. Persist to DB every 10 readings
    if sensor_state["reading_count"] % 10 == 0:
        threading.Thread(
            target=query,
            args=("INSERT INTO sensor_readings (gas,temp,humidity,motion,level,risk_score,rssi) VALUES (?,?,?,?,?,?,?)",
                  (gas, temp, humidity, motion, analytics["level"], analytics["risk_score"], rssi)),
            kwargs={"commit": True},
            daemon=True
        ).start()

    return analytics, dict(new_outs)


def _run_hazard_ai(state_snap, analytics_snap, cfg_snap):
    """Background thread: call AI engine and update sensor_state + alert ring."""
    from blueprints.ai_engine import analyze_hazard_async

    def on_done(parsed):
        now = time.time()
        with lock:
            sensor_state.update({
                "ai_classification": parsed.get("classification","—"),
                "ai_cause":          parsed.get("cause","—"),
                "ai_severity":       parsed.get("severity","—"),
                "ai_action":         parsed.get("action","—"),
                "ai_prediction":     parsed.get("prediction","—"),
                "ai_last_update":    now,
                "ai_busy":           False,
                "ai_error":          "",
                "last_alert_time":   now,
            })
            alert_ring.appendleft({
                "ts":     datetime.datetime.now().strftime("%H:%M:%S"),
                "level":  analytics_snap["level"],
                "gas":    state_snap["gas"],
                "temp":   state_snap["temp"],
                "hum":    state_snap["humidity"],
                "risk":   analytics_snap["risk_score"],
                "cause":  parsed.get("cause",""),
                "action": parsed.get("action",""),
            })
        # Persist to DB
        query(
            "INSERT INTO alert_history (level,gas,temp,humidity,risk_score,ai_cause,ai_action) VALUES (?,?,?,?,?,?,?)",
            (analytics_snap["level"], state_snap["gas"], state_snap["temp"],
             state_snap["humidity"], analytics_snap["risk_score"],
             parsed.get("cause",""), parsed.get("action","")),
            commit=True
        )
        # Add notification if CRITICAL/WARNING
        if analytics_snap["level"] in ("CRITICAL","WARNING"):
            query(
                "INSERT INTO notifications (title,message,type) VALUES (?,?,?)",
                (f"🚨 {analytics_snap['level']} Hazard",
                 parsed.get("cause","Elevated hazard detected"),
                 "danger"), commit=True
            )
        # Emit to dashboard
        try:
            from app import socketio
            socketio.emit("hazard_update", {
                "level":     analytics_snap["level"],
                "risk":      analytics_snap["risk_score"],
                "cause":     parsed.get("cause",""),
                "action":    parsed.get("action",""),
            })
        except Exception:
            pass

    analyze_hazard_async(state_snap, analytics_snap, cfg_snap, on_done)


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────────────────────────────────────

@hazard_bp.route("/ingest", methods=["POST"])
def ingest():
    """
    !! PRIMARY ESP32 ENDPOINT !!
    ESP32 POSTs JSON every 300ms:
      { gas, temp, humidity, motion, rssi, uptime }

    Server responds with hardware commands:
      { buzzer, led_red, led_yellow, led_green,
        relay_1, relay_2, level, risk,
        msg (optional human-readable status) }
    """
    data       = request.get_json(force=True, silent=True) or {}
    gas        = int(data.get("gas",    data.get("value", 0)))
    temp       = float(data.get("temp",       0.0))
    humidity   = float(data.get("humidity",  50.0))
    motion     = int(data.get("motion",       0))
    rssi       = int(data.get("rssi",         0))
    dev_uptime = int(data.get("uptime",       0))

    analytics, out = process_sensor_data(gas, temp, humidity, motion, rssi, dev_uptime)

    # !! Response to ESP32: all hardware commands !!
    return jsonify({
        "buzzer":     out["buzzer"],
        "led_red":    out["led_red"],
        "led_yellow": out["led_yellow"],
        "led_green":  out["led_green"],
        "relay_1":    out["relay_1"],   # → Kitchen Exhaust Fan
        "relay_2":    out["relay_2"],   # → Gas Alarm Relay
        "level":      analytics["level"],
        "risk":       analytics["risk_score"],
        "msg":        f"OK|{analytics['level']}|{analytics['risk_score']}",
    })


@hazard_bp.route("/reading")
def reading_get():
    """
    !! LEGACY GET ENDPOINT — backward compat with old ESP32 firmware !!
    Params: ?gas=&temp=&humidity=&motion=&rssi=&uptime=
    Returns: HAZARD,RELAY1,RELAY2 (comma-separated, old format)
    """
    gas        = int(float(request.args.get("gas",    request.args.get("value", 0))))
    temp       = float(request.args.get("temp",       0.0))
    humidity   = float(request.args.get("humidity",  50.0))
    motion     = int(float(request.args.get("motion", 0)))
    rssi       = int(request.args.get("rssi",         0))
    dev_uptime = int(request.args.get("uptime",       0))

    analytics, out = process_sensor_data(gas, temp, humidity, motion, rssi, dev_uptime)
    hazard = 1 if analytics["level"] in ("WARNING","CRITICAL") else 0
    return f"{hazard},{int(out['relay_1'])},{int(out['relay_2'])}"


@hazard_bp.route("/stream")
def stream():
    """
    Server-Sent Events stream — browser dashboard subscribes here.
    Emits full sensor state + trend buffers + alerts every 400ms.
    """
    def gen():
        while True:
            with lock:
                payload = {
                    **{k: v for k, v in sensor_state.items() if k != "last_alert_time"},
                    "outputs":        dict(outputs),
                    "server_uptime":  round(time.time() - server_start),
                    "trend_gas":      list(trend_gas)[-80:],
                    "trend_temp":     list(trend_temp)[-80:],
                    "trend_hum":      list(trend_hum)[-80:],
                    "alert_history":  list(alert_ring)[:20],
                    "sentinel_cfg":   {k: v for k, v in sentinel_cfg.items()},
                }
            yield f"data: {json.dumps(payload)}\n\n"
            time.sleep(0.4)
    return Response(
        gen(), mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@hazard_bp.route("/sentinel")
def sentinel_page():
    """Sentinel Watch live dashboard page."""
    from flask import render_template, session
    history = query("SELECT * FROM alert_history ORDER BY id DESC LIMIT 30", fetchall=True) or []
    rules   = query("SELECT * FROM automation_rules ORDER BY category,name", fetchall=True) or []
    return render_template("sentinel.html",
                           alert_history=history, rules=rules,
                           sentinel_cfg=sentinel_cfg)


@hazard_bp.route("/api/command", methods=["POST"])
def api_command():
    """
    !! UI-initiated relay command endpoint !!
    Used when user toggles a relay-linked device in the Control Panel.
    The command is queued and applied on the next ESP32 poll cycle.
    Body: { "relay": "relay_1"|"relay_2", "state": true|false }
    """
    data     = request.get_json(force=True, silent=True) or {}
    relay    = data.get("relay", "")
    state_v  = bool(data.get("state", False))
    if relay not in Config.ESP32_RELAY_CHANNELS:
        return jsonify({"ok": False, "error": "Unknown relay channel"}), 400
    with lock:
        pending_commands[relay] = state_v
    return jsonify({"ok": True, "relay": relay, "queued_state": state_v})


@hazard_bp.route("/api/config", methods=["GET","POST"])
def api_config():
    """Read or update Sentinel thresholds at runtime."""
    if request.method == "GET":
        return jsonify(sentinel_cfg)
    data = request.get_json(force=True, silent=True) or {}
    allowed = {"T_SAFE_MAX","T_WATCH_MAX","T_WARNING_MAX","RISE_THRESHOLD","SUSTAIN_COUNT","ALERT_COOLDOWN","MOTION_TIMEOUT"}
    with lock:
        for k, v in data.items():
            if k in allowed:
                try:
                    sentinel_cfg[k] = int(v)
                except Exception:
                    sentinel_cfg[k] = v
    return jsonify({"ok": True})


@hazard_bp.route("/api/status")
def api_status():
    with lock:
        return jsonify({
            **{k: v for k, v in sensor_state.items() if k != "last_alert_time"},
            "outputs": dict(outputs),
            "server_uptime": round(time.time() - server_start),
        })


@hazard_bp.route("/api/history")
def api_history():
    hist = query("SELECT * FROM alert_history ORDER BY id DESC LIMIT 50", fetchall=True) or []
    return jsonify(hist)


@hazard_bp.route("/api/console", methods=["POST"])
def api_console():
    """AI Console: free-text chat with live sensor context injected."""
    from blueprints.ai_engine import console_chat
    data = request.get_json(force=True, silent=True) or {}
    msg  = data.get("message","").strip()
    if not msg:
        return jsonify({"error": "Empty message"}), 400
    with lock:
        ctx = {
            "gas": sensor_state["gas"], "temp": sensor_state["temp"],
            "humidity": sensor_state["humidity"], "motion": sensor_state["motion"],
            "level": sensor_state["level"], "risk_score": sensor_state["risk_score"],
            "active_scene": sensor_state["active_scene"],
            "time": datetime.datetime.now().strftime("%H:%M:%S"),
        }
    # Add device counts from DB
    try:
        row = query("SELECT COUNT(*) as total, SUM(CASE WHEN status='ON' THEN 1 ELSE 0 END) as on_count FROM devices", fetchone=True)
        if row:
            ctx["devices_total"] = row["total"] or 0
            ctx["devices_on"]    = row["on_count"] or 0
    except Exception:
        pass

    reply = console_chat(msg, ctx)
    return jsonify({"reply": reply, "context": ctx})


@hazard_bp.route("/api/report")
def api_report():
    """Full JSON session report download."""
    import json as _json
    with lock:
        report = {
            "generated_at":    datetime.datetime.now().isoformat(),
            "server_uptime_s": round(time.time() - server_start),
            "total_readings":  sensor_state["reading_count"],
            "current_state":   {k: v for k, v in sensor_state.items() if k != "last_alert_time"},
            "outputs":         dict(outputs),
            "sentinel_cfg":    dict(sentinel_cfg),
        }
    report["alert_history"] = query("SELECT * FROM alert_history ORDER BY id DESC LIMIT 100", fetchall=True) or []
    resp = Response(_json.dumps(report, indent=2), mimetype="application/json")
    resp.headers["Content-Disposition"] = "attachment; filename=sentinel_report.json"
    return resp
