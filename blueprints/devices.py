# ============================================================
#  blueprints/devices.py — Device Management, Dashboard, Control
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

import json
from flask import Blueprint, render_template, request, jsonify, session
from database import query, log_device_action
from config import Config

devices_bp = Blueprint("devices", __name__)


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def get_floor_map():
    """Return full floor→room→device structure as nested dict."""
    floors = query("SELECT id,name,order_index FROM floors ORDER BY order_index", fetchall=True) or []
    rooms  = query("SELECT id,floor_id,name FROM rooms ORDER BY floor_id,name", fetchall=True) or []
    devs   = query("""
        SELECT d.id,d.name,d.status,d.room_id,dt.type_name,dt.icon_key,dt.watt_usage,
               COALESCE(d.pos_x,50.0) as pos_x, COALESCE(d.pos_y,50.0) as pos_y,
               d.relay_channel, COALESCE(d.current_value,'') as current_value
        FROM devices d
        JOIN device_types dt ON d.device_type_id = dt.id
        ORDER BY d.room_id, d.name
    """, fetchall=True) or []

    # Device settings
    settings_rows = query("SELECT device_id,key,value FROM device_settings", fetchall=True) or []
    settings_map  = {}
    for s in settings_rows:
        settings_map.setdefault(s["device_id"], {})[s["key"]] = s["value"]

    fm = {}
    for f in floors:
        fm[f["id"]] = {"id": f["id"], "name": f["name"], "rooms": {}}
    for r in rooms:
        fid = r["floor_id"]
        if fid in fm:
            fm[fid]["rooms"][r["id"]] = {"id": r["id"], "name": r["name"], "devices": []}
    for d in devs:
        rid = d["room_id"]
        for fid in fm:
            if rid in fm[fid]["rooms"]:
                fm[fid]["rooms"][rid]["devices"].append({
                    "id":            d["id"],
                    "name":          d["name"],
                    "status":        d["status"],
                    "type":          d["type_name"],
                    "icon_key":      d["icon_key"],
                    "watts":         d["watt_usage"],
                    "pos_x":         float(d["pos_x"]),
                    "pos_y":         float(d["pos_y"]),
                    "relay_channel": d["relay_channel"],
                    "current_value": d["current_value"],
                    "icon":          Config.DEVICE_ICONS.get(d["icon_key"], "💡"),
                    "settings":      settings_map.get(d["id"], {}),
                })
    return fm


# ─────────────────────────────────────────────────────────────────────────────
# PAGES
# ─────────────────────────────────────────────────────────────────────────────

@devices_bp.route("/dashboard")
def dashboard():
    from blueprints.hazard import sensor_state
    total = query("SELECT COUNT(*) as c FROM devices", fetchone=True)["c"]
    on_c  = query("SELECT COUNT(*) as c FROM devices WHERE status='ON'", fetchone=True)["c"]
    energy= query("""
        SELECT COALESCE(SUM(dt.watt_usage * (
            JULIANDAY(COALESCE(eu.turned_off, datetime('now','localtime'))) -
            JULIANDAY(eu.turned_on)
        ) * 24), 0) as kwh
        FROM energy_usage eu
        JOIN devices d ON eu.device_id = d.id
        JOIN device_types dt ON d.device_type_id = dt.id
        WHERE eu.turned_on >= datetime('now','localtime','-30 day')
    """, fetchone=True)
    kwh        = round((energy["kwh"] or 0) / 1000, 2)
    cost       = round(kwh * Config.COST_PER_KWH, 2)
    scenes     = query("SELECT id,name,icon FROM scenes ORDER BY id", fetchall=True) or []
    logs       = query("""
        SELECT device_name,action,triggered_by,log_time
        FROM device_logs ORDER BY id DESC LIMIT 12
    """, fetchall=True) or []
    return render_template("dashboard.html",
        total=total, on_count=on_c, energy_kwh=kwh, energy_cost=cost,
        scenes=scenes, logs=logs, sensor_state=sensor_state)


@devices_bp.route("/control")
def control():
    floor_map    = get_floor_map()
    all_rooms    = query("SELECT r.id,r.name,f.name as floor_name FROM rooms r JOIN floors f ON r.floor_id=f.id ORDER BY f.order_index,r.name", fetchall=True) or []
    all_floors   = query("SELECT id,name FROM floors ORDER BY order_index", fetchall=True) or []
    all_types    = query("SELECT id,type_name FROM device_types ORDER BY type_name", fetchall=True) or []
    total_dev    = query("SELECT COUNT(*) as c FROM devices", fetchone=True)["c"]
    on_dev       = query("SELECT COUNT(*) as c FROM devices WHERE status='ON'", fetchone=True)["c"]
    total_rooms  = query("SELECT COUNT(*) as c FROM rooms", fetchone=True)["c"]
    return render_template("control.html",
        floor_map=floor_map, all_rooms=all_rooms, all_floors=all_floors,
        all_types=all_types, total_devices=total_dev, on_devices=on_dev,
        total_rooms=total_rooms)


# ─────────────────────────────────────────────────────────────────────────────
# DEVICE API
# ─────────────────────────────────────────────────────────────────────────────

@devices_bp.route("/api/toggle/<int:dev_id>", methods=["POST"])
def api_toggle(dev_id):
    dev = query("SELECT id,name,status,relay_channel FROM devices WHERE id=?",
                (dev_id,), fetchone=True)
    if not dev:
        return jsonify({"error": "Device not found"}), 404
    new_status = "OFF" if dev["status"] == "ON" else "ON"
    query("UPDATE devices SET status=? WHERE id=?", (new_status, dev_id), commit=True)
    log_device_action(dev_id, dev["name"], new_status, "user")

    # !! If this device has a relay_channel, queue the command for ESP32 !!
    if dev["relay_channel"]:
        from blueprints.hazard import pending_commands, lock
        with lock:
            pending_commands[dev["relay_channel"]] = (new_status == "ON")

    # Emit via SocketIO
    try:
        from app import socketio
        socketio.emit("device_update", {
            "device_id":    dev_id,
            "device_name":  dev["name"],
            "status":       new_status,
            "triggered_by": "user",
        })
    except Exception:
        pass
    return jsonify({"device_id": dev_id, "device_name": dev["name"],
                    "status": new_status, "relay": dev["relay_channel"]})


@devices_bp.route("/api/device/add", methods=["POST"])
def api_add_device():
    d = request.get_json(force=True, silent=True) or {}
    name     = d.get("name","").strip()
    room_id  = d.get("room_id")
    type_id  = d.get("type_id")
    relay_ch = d.get("relay_channel","") or None
    if not name or not room_id or not type_id:
        return jsonify({"error": "Missing fields"}), 400
    new_id = query(
        "INSERT INTO devices (room_id,device_type_id,name,relay_channel) VALUES (?,?,?,?)",
        (room_id, type_id, name, relay_ch), commit=True
    )
    dev = query("SELECT d.id,d.name,dt.icon_key FROM devices d JOIN device_types dt ON d.device_type_id=dt.id WHERE d.id=?", (new_id,), fetchone=True)
    try:
        from app import socketio
        socketio.emit("device_added", {
            "device_id": new_id, "device_name": name,
            "room_id": room_id, "icon": Config.DEVICE_ICONS.get(dev["icon_key"],"💡"),
            "icon_key": dev["icon_key"],
        })
    except Exception:
        pass
    return jsonify({"success": True, "device_id": new_id})


@devices_bp.route("/api/device/update/<int:dev_id>", methods=["POST"])
def api_update_device(dev_id):
    d       = request.get_json(force=True, silent=True) or {}
    name    = d.get("name","").strip()
    room_id = d.get("room_id")
    type_id = d.get("device_type_id")
    relay   = d.get("relay_channel","") or None
    if not name:
        return jsonify({"error": "Name required"}), 400
    query("UPDATE devices SET name=?,room_id=?,device_type_id=?,relay_channel=? WHERE id=?",
          (name, room_id, type_id, relay, dev_id), commit=True)
    return jsonify({"success": True})


@devices_bp.route("/api/device/delete/<int:dev_id>", methods=["DELETE"])
def api_delete_device(dev_id):
    dev = query("SELECT name FROM devices WHERE id=?", (dev_id,), fetchone=True)
    if not dev:
        return jsonify({"error": "Not found"}), 404
    query("DELETE FROM devices WHERE id=?", (dev_id,), commit=True)
    try:
        from app import socketio
        socketio.emit("device_removed", {"device_id": dev_id})
    except Exception:
        pass
    return jsonify({"success": True})


@devices_bp.route("/api/device/settings/<int:dev_id>", methods=["POST"])
def api_save_settings(dev_id):
    d = request.get_json(force=True, silent=True) or {}
    for k, v in d.items():
        existing = query("SELECT id FROM device_settings WHERE device_id=? AND key=?",
                         (dev_id, k), fetchone=True)
        if existing:
            query("UPDATE device_settings SET value=? WHERE device_id=? AND key=?",
                  (str(v), dev_id, k), commit=True)
        else:
            query("INSERT INTO device_settings (device_id,key,value) VALUES (?,?,?)",
                  (dev_id, k, str(v)), commit=True)
    return jsonify({"success": True})


@devices_bp.route("/api/device/position/<int:dev_id>", methods=["POST"])
def api_save_position(dev_id):
    d = request.get_json(force=True, silent=True) or {}
    x = float(d.get("x", 50))
    y = float(d.get("y", 50))
    query("UPDATE devices SET pos_x=?,pos_y=? WHERE id=?", (x, y, dev_id), commit=True)
    try:
        from app import socketio
        socketio.emit("position_update", {"device_id": dev_id, "x": x, "y": y})
    except Exception:
        pass
    return jsonify({"ok": True})


@devices_bp.route("/api/floor/add", methods=["POST"])
def api_add_floor():
    d    = request.get_json(force=True, silent=True) or {}
    name = d.get("name","").strip()
    if not name:
        return jsonify({"error": "Name required"}), 400
    max_ord = query("SELECT COALESCE(MAX(order_index),0) as m FROM floors", fetchone=True)["m"]
    fid = query("INSERT INTO floors (name,order_index) VALUES (?,?)",
                (name, max_ord + 1), commit=True)
    return jsonify({"success": True, "floor_id": fid})


@devices_bp.route("/api/room/add", methods=["POST"])
def api_add_room():
    d        = request.get_json(force=True, silent=True) or {}
    name     = d.get("name","").strip()
    floor_id = d.get("floor_id")
    if not name or not floor_id:
        return jsonify({"error": "Missing fields"}), 400
    rid = query("INSERT INTO rooms (floor_id,name) VALUES (?,?)",
                (floor_id, name), commit=True)
    return jsonify({"success": True, "room_id": rid})


# ─────────────────────────────────────────────────────────────────────────────
# MISC API
# ─────────────────────────────────────────────────────────────────────────────

@devices_bp.route("/api/stats")
def api_stats():
    total  = query("SELECT COUNT(*) as c FROM devices", fetchone=True)["c"]
    on_c   = query("SELECT COUNT(*) as c FROM devices WHERE status='ON'", fetchone=True)["c"]
    return jsonify({"total": total, "on_count": on_c})


@devices_bp.route("/api/logs")
def api_logs():
    logs = query(
        "SELECT device_name,action,triggered_by,log_time FROM device_logs ORDER BY id DESC LIMIT 20",
        fetchall=True
    ) or []
    return jsonify(logs)


@devices_bp.route("/api/anomalies")
def api_anomalies():
    """Return devices that have been ON unusually long (Z-score)."""
    rows = query("""
        SELECT d.id, d.name, r.name as room,
               ROUND((JULIANDAY('now','localtime') - JULIANDAY(eu.turned_on))*24*60) as mins
        FROM energy_usage eu
        JOIN devices d ON eu.device_id = d.id
        JOIN rooms r ON d.room_id = r.id
        WHERE eu.turned_off IS NULL AND d.status='ON'
        ORDER BY mins DESC
    """, fetchall=True) or []
    anomalies = []
    for r in rows:
        mins = float(r["mins"] or 0)
        if mins > 480:
            anomalies.append({
                "device":        f"{r['room']} — {r['name']}",
                "duration_mins": round(mins, 1),
                "z_score":       round(mins / 120, 2),
                "reason":        f"Running {int(mins/60)}h continuously",
            })
    return jsonify(anomalies)


@devices_bp.route("/api/budget")
def api_budget():
    row = query("""
        SELECT COALESCE(SUM(dt.watt_usage *
               (JULIANDAY(COALESCE(eu.turned_off, datetime('now','localtime'))) -
                JULIANDAY(eu.turned_on)) * 24), 0) as kwh
        FROM energy_usage eu
        JOIN devices d ON eu.device_id = d.id
        JOIN device_types dt ON d.device_type_id = dt.id
        WHERE eu.turned_on >= datetime('now','localtime','-7 day')
    """, fetchone=True)
    week_kwh    = (row["kwh"] or 0) / 1000
    daily_avg   = week_kwh / 7
    month_est   = daily_avg * 30
    cost_est    = round(month_est * Config.COST_PER_KWH, 2)
    if cost_est < 300:
        advice, level = "Great energy habits! 🌱 Usage is well within efficient range.", "good"
    elif cost_est < 700:
        advice, level = "Moderate usage. Schedule high-watt devices to off-peak hours.", "medium"
    else:
        advice, level = "⚠️ High projected spend. Review always-on high-watt devices.", "high"
    return jsonify({"monthly_est_kwh": round(month_est, 2),
                    "monthly_est_cost": cost_est, "advice": advice, "level": level})
