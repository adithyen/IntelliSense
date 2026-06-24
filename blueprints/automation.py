# ============================================================
#  blueprints/automation.py — IF-THEN Rule Engine + CRUD
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

import json
from flask import Blueprint, render_template, request, jsonify
from database import query

automation_bp = Blueprint("automation", __name__)


@automation_bp.route("/automation")
def automation_page():
    rules = query("SELECT * FROM automation_rules ORDER BY category,name", fetchall=True) or []
    devs  = query("SELECT id,name FROM devices ORDER BY name", fetchall=True) or []
    return render_template("automation.html", rules=rules, devices=devs)


@automation_bp.route("/api/rules")
def api_rules():
    rules = query("SELECT * FROM automation_rules ORDER BY id", fetchall=True) or []
    return jsonify(rules)


@automation_bp.route("/api/rules/add", methods=["POST"])
def api_add_rule():
    d = request.get_json(force=True, silent=True) or {}
    name   = d.get("name","").strip()
    conds  = json.dumps(d.get("conditions", []))
    acts   = json.dumps(d.get("actions",    []))
    logic  = d.get("logic", "AND")
    cool   = int(d.get("cooldown", 15))
    cat    = d.get("category", "custom")
    desc   = d.get("description", "")
    if not name:
        return jsonify({"error": "Name required"}), 400
    rid = query(
        "INSERT INTO automation_rules (name,conditions_json,logic,actions_json,cooldown,category,description) VALUES (?,?,?,?,?,?,?)",
        (name, conds, logic, acts, cool, cat, desc), commit=True
    )
    return jsonify({"success": True, "rule_id": rid})


@automation_bp.route("/api/rules/toggle/<int:rid>", methods=["POST"])
def api_toggle_rule(rid):
    rule = query("SELECT enabled FROM automation_rules WHERE id=?", (rid,), fetchone=True)
    if not rule:
        return jsonify({"error": "Not found"}), 404
    new_enabled = 0 if rule["enabled"] else 1
    query("UPDATE automation_rules SET enabled=? WHERE id=?", (new_enabled, rid), commit=True)
    return jsonify({"success": True, "enabled": bool(new_enabled)})


@automation_bp.route("/api/rules/delete/<int:rid>", methods=["DELETE"])
def api_delete_rule(rid):
    query("DELETE FROM automation_rules WHERE id=?", (rid,), commit=True)
    return jsonify({"success": True})


@automation_bp.route("/api/rules/update/<int:rid>", methods=["POST"])
def api_update_rule(rid):
    d = request.get_json(force=True, silent=True) or {}
    name  = d.get("name","").strip()
    conds = json.dumps(d.get("conditions", []))
    acts  = json.dumps(d.get("actions",    []))
    logic = d.get("logic","AND")
    cool  = int(d.get("cooldown", 15))
    cat   = d.get("category","custom")
    desc  = d.get("description","")
    query(
        "UPDATE automation_rules SET name=?,conditions_json=?,logic=?,actions_json=?,cooldown=?,category=?,description=? WHERE id=?",
        (name, conds, logic, acts, cool, cat, desc, rid), commit=True
    )
    return jsonify({"success": True})


@automation_bp.route("/api/rules/test/<int:rid>", methods=["POST"])
def api_test_rule(rid):
    """Manually fire a rule's actions immediately (for testing)."""
    from blueprints.hazard import sensor_state, outputs, _toggle_device_by_id, lock
    rule = query("SELECT * FROM automation_rules WHERE id=?", (rid,), fetchone=True)
    if not rule:
        return jsonify({"error": "Not found"}), 404
    actions = json.loads(rule["actions_json"] or "[]")
    fired   = []
    for a in actions:
        out  = a.get("output","")
        st   = a.get("state", True)
        if out == "device_toggle":
            _toggle_device_by_id(a.get("device_id"), "test")
            fired.append(f"Toggled device {a.get('device_id')}")
        elif out in outputs:
            with lock:
                outputs[out] = st
            fired.append(f"{out}={st}")
        else:
            fired.append(f"{out}={st} (queued)")
    return jsonify({"fired": fired})
