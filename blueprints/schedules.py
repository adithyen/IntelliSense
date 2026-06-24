# ============================================================
#  blueprints/schedules.py — Time-Based Device Scheduling
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

import json
from flask import Blueprint, render_template, request, jsonify
from database import query

schedules_bp = Blueprint("schedules", __name__)

DAY_NAMES = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]


@schedules_bp.route("/schedules")
def schedules_page():
    scheds = query("SELECT * FROM schedules ORDER BY hour,minute", fetchall=True) or []
    devs   = query("SELECT id,name FROM devices ORDER BY name", fetchall=True) or []
    return render_template("schedules.html", schedules=scheds, devices=devs,
                           day_names=DAY_NAMES)


@schedules_bp.route("/api/schedules/add", methods=["POST"])
def api_add():
    d       = request.get_json(force=True, silent=True) or {}
    dev_id  = d.get("device_id")
    action  = d.get("action","ON").upper()
    hour    = int(d.get("hour",  0))
    minute  = int(d.get("minute",0))
    days    = json.dumps(d.get("days", list(range(7))))
    dev     = query("SELECT name FROM devices WHERE id=?", (dev_id,), fetchone=True)
    if not dev:
        return jsonify({"error": "Device not found"}), 404
    sid = query(
        "INSERT INTO schedules (device_id,device_name,action,hour,minute,days_json) VALUES (?,?,?,?,?,?)",
        (dev_id, dev["name"], action, hour, minute, days), commit=True
    )
    return jsonify({"success": True, "schedule_id": sid})


@schedules_bp.route("/api/schedules/toggle/<int:sid>", methods=["POST"])
def api_toggle(sid):
    s = query("SELECT enabled FROM schedules WHERE id=?", (sid,), fetchone=True)
    if not s:
        return jsonify({"error": "Not found"}), 404
    new_en = 0 if s["enabled"] else 1
    query("UPDATE schedules SET enabled=? WHERE id=?", (new_en, sid), commit=True)
    return jsonify({"enabled": bool(new_en)})


@schedules_bp.route("/api/schedules/delete/<int:sid>", methods=["DELETE"])
def api_delete(sid):
    query("DELETE FROM schedules WHERE id=?", (sid,), commit=True)
    return jsonify({"success": True})
