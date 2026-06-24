# ============================================================
#  blueprints/home_view.py — Interactive Floor Plan
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

from flask import Blueprint, render_template, jsonify, request
from blueprints.devices import get_floor_map
from database import query

home_view_bp = Blueprint("home_view", __name__)


@home_view_bp.route("/home-view")
def home_view():
    floor_map  = get_floor_map()
    all_floors = query("SELECT id,name FROM floors ORDER BY order_index", fetchall=True) or []
    return render_template("home_view.html", floor_map=floor_map, all_floors=all_floors)


@home_view_bp.route("/api/floor-map")
def api_floor_map():
    return jsonify(get_floor_map())
