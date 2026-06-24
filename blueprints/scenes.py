# ============================================================
#  blueprints/scenes.py — Scene Manager + Activation
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

import json
from flask import Blueprint, render_template, request, jsonify
from database import query, log_device_action

scenes_bp = Blueprint("scenes", __name__)


@scenes_bp.route("/scenes")
def scenes_page():
    scenes = query("SELECT * FROM scenes ORDER BY id", fetchall=True) or []
    devs   = query("SELECT id,name,status FROM devices ORDER BY name", fetchall=True) or []
    return render_template("scenes.html", scenes=scenes, devices=devs)


@scenes_bp.route("/scenes/activate/<int:scene_id>", methods=["POST"])
def activate_scene(scene_id):
    scene = query("SELECT * FROM scenes WHERE id=?", (scene_id,), fetchone=True)
    if not scene:
        return jsonify({"error": "Scene not found"}), 404

    changed = []
    try:
        devices = json.loads(scene["devices_json"] or "[]")
        for d in devices:
            did   = d.get("device_id")
            state = d.get("state","ON").upper()
            dev   = query("SELECT id,name,status FROM devices WHERE id=?", (did,), fetchone=True)
            if not dev:
                continue
            if dev["status"] != state:
                query("UPDATE devices SET status=? WHERE id=?", (state, did), commit=True)
                log_device_action(did, dev["name"], state, f"scene:{scene['name']}")
                changed.append({"id": did, "name": dev["name"], "status": state})
                try:
                    from app import socketio
                    socketio.emit("device_update", {
                        "device_id": did, "device_name": dev["name"],
                        "status": state, "triggered_by": f"scene:{scene['name']}"
                    })
                except Exception:
                    pass
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    # Apply Sentinel thresholds if defined
    try:
        thresh = json.loads(scene["thresholds_json"] or "{}")
        if thresh:
            from blueprints.hazard import sentinel_cfg, lock
            with lock:
                for k, v in thresh.items():
                    sentinel_cfg[k] = int(v)
            # Update active scene name
            from blueprints.hazard import sensor_state
            sensor_state["active_scene"] = scene["name"]
    except Exception:
        pass

    return jsonify({"success": True, "changed": changed, "scene": scene["name"]})


@scenes_bp.route("/api/scenes/add", methods=["POST"])
def api_add_scene():
    d    = request.get_json(force=True, silent=True) or {}
    name = d.get("name","").strip()
    if not name:
        return jsonify({"error": "Name required"}), 400
    sid = query(
        "INSERT INTO scenes (name,icon,description,devices_json,thresholds_json) VALUES (?,?,?,?,?)",
        (name, d.get("icon","✨"), d.get("description",""),
         json.dumps(d.get("devices",[])), json.dumps(d.get("thresholds",{}))),
        commit=True
    )
    return jsonify({"success": True, "scene_id": sid})


@scenes_bp.route("/api/scenes/update/<int:sid>", methods=["POST"])
def api_update_scene(sid):
    d = request.get_json(force=True, silent=True) or {}
    query(
        "UPDATE scenes SET name=?,icon=?,description=?,devices_json=?,thresholds_json=? WHERE id=?",
        (d.get("name",""), d.get("icon","✨"), d.get("description",""),
         json.dumps(d.get("devices",[])), json.dumps(d.get("thresholds",{})), sid),
        commit=True
    )
    return jsonify({"success": True})


@scenes_bp.route("/api/scenes/delete/<int:sid>", methods=["DELETE"])
def api_delete_scene(sid):
    query("DELETE FROM scenes WHERE id=?", (sid,), commit=True)
    return jsonify({"success": True})
