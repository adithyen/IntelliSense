# ============================================================
#  blueprints/notifications.py
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

from flask import Blueprint, jsonify, request
from database import query

notifications_bp = Blueprint("notifications", __name__)


@notifications_bp.route("/notifications/api")
def api_list():
    rows = query(
        "SELECT id,title,message,type,read,created_at FROM notifications ORDER BY id DESC LIMIT 30",
        fetchall=True
    ) or []
    return jsonify([{**r, "time": r["created_at"]} for r in rows])


@notifications_bp.route("/notifications/api/read/<int:nid>", methods=["POST"])
def api_read(nid):
    query("UPDATE notifications SET read=1 WHERE id=?", (nid,), commit=True)
    return jsonify({"ok": True})


@notifications_bp.route("/notifications/api/read_all", methods=["POST"])
def api_read_all():
    query("UPDATE notifications SET read=1", commit=True)
    return jsonify({"ok": True})


@notifications_bp.route("/notifications/api/clear", methods=["POST"])
def api_clear():
    query("DELETE FROM notifications", commit=True)
    return jsonify({"ok": True})
