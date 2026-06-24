# ============================================================
#  scheduler.py — APScheduler: device schedules + power meter
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

import datetime
import json
import threading
from apscheduler.schedulers.background import BackgroundScheduler

_scheduler = None


def start_scheduler(socketio):
    global _scheduler
    if _scheduler and _scheduler.running:
        return
    _scheduler = BackgroundScheduler(daemon=True)
    _scheduler.add_job(_run_schedules, "interval", seconds=60,
                       id="device_schedules", replace_existing=True)
    _scheduler.add_job(_power_meter_tick, "interval", seconds=5,
                       id="power_meter", replace_existing=True)
    _scheduler.add_job(_esp32_watchdog, "interval", seconds=10,
                       id="esp32_watchdog", replace_existing=True)
    _scheduler.start()
    print("[Scheduler] Started — schedules, power meter, ESP32 watchdog active")


def _run_schedules():
    """Check enabled schedules against current time and fire device actions."""
    from database import query, log_device_action
    now     = datetime.datetime.now()
    weekday = now.weekday()  # 0=Mon … 6=Sun
    hour    = now.hour
    minute  = now.minute

    scheds = query(
        "SELECT id,device_id,device_name,action,hour,minute,days_json FROM schedules WHERE enabled=1",
        fetchall=True
    ) or []

    for s in scheds:
        if s["hour"] != hour or s["minute"] != minute:
            continue
        try:
            days = json.loads(s["days_json"] or "[0,1,2,3,4,5,6]")
        except Exception:
            days = list(range(7))
        if weekday not in days:
            continue
        try:
            dev = query("SELECT id,name,status FROM devices WHERE id=?",
                        (s["device_id"],), fetchone=True)
            if not dev:
                continue
            action = s["action"].upper()
            if action == "TOGGLE":
                action = "OFF" if dev["status"] == "ON" else "ON"
            query("UPDATE devices SET status=? WHERE id=?",
                  (action, s["device_id"]), commit=True)
            log_device_action(s["device_id"], s["device_name"], action, "schedule")
            print(f"[Scheduler] {s['device_name']} → {action}")
        except Exception as e:
            print(f"[Scheduler] Error firing schedule {s['id']}: {e}")


def _power_meter_tick():
    """Compute live total wattage of all ON devices and broadcast."""
    try:
        from database import query
        from app import socketio
        rows = query("""
            SELECT dt.watt_usage
            FROM devices d
            JOIN device_types dt ON d.device_type_id = dt.device_type_id
            WHERE d.status = 'ON'
        """, fetchall=True)
        total_w = sum(r["watt_usage"] for r in (rows or []))
        socketio.emit("power_update", {"watts": total_w})
    except Exception:
        pass


def _esp32_watchdog():
    """Mark ESP32 as disconnected if no data in 15 seconds."""
    import time
    from blueprints.hazard import sensor_state, lock
    try:
        with lock:
            if sensor_state["esp32_connected"]:
                elapsed = time.time() - sensor_state.get("last_seen", 0)
                if elapsed > 15:
                    sensor_state["esp32_connected"] = False
                    print("[Watchdog] ESP32 disconnected (no data for 15s)")
    except Exception:
        pass
