# ============================================================
#  blueprints/analytics.py — Energy Forecasting + Anomalies
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

from flask import Blueprint, render_template, jsonify, request
from database import query
from config import Config
import datetime

analytics_bp = Blueprint("analytics", __name__)


@analytics_bp.route("/analytics")
def analytics_page():
    # Daily energy last 14 days
    daily = query("""
        SELECT DATE(eu.turned_on) as date,
               ROUND(SUM(dt.watt_usage *
                     (JULIANDAY(COALESCE(eu.turned_off, datetime('now','localtime'))) -
                      JULIANDAY(eu.turned_on)) * 24) / 1000, 3) as kwh
        FROM energy_usage eu
        JOIN devices d  ON eu.device_id = d.id
        JOIN device_types dt ON d.device_type_id = dt.id
        WHERE eu.turned_on >= datetime('now','localtime','-14 day')
        GROUP BY DATE(eu.turned_on)
        ORDER BY date
    """, fetchall=True) or []

    # Per-device energy
    per_dev = query("""
        SELECT d.name, dt.type_name, dt.icon_key,
               ROUND(SUM(dt.watt_usage *
                     (JULIANDAY(COALESCE(eu.turned_off, datetime('now','localtime'))) -
                      JULIANDAY(eu.turned_on)) * 24) / 1000, 3) as kwh
        FROM energy_usage eu
        JOIN devices d ON eu.device_id = d.id
        JOIN device_types dt ON d.device_type_id = dt.id
        WHERE eu.turned_on >= datetime('now','localtime','-30 day')
        GROUP BY d.id
        ORDER BY kwh DESC
        LIMIT 10
    """, fetchall=True) or []

    # Total runtime per device
    runtime = query("""
        SELECT d.name, dt.icon_key,
               ROUND(SUM(JULIANDAY(COALESCE(eu.turned_off, datetime('now','localtime'))) -
                     JULIANDAY(eu.turned_on)) * 24 * 60) as mins
        FROM energy_usage eu
        JOIN devices d ON eu.device_id = d.id
        JOIN device_types dt ON d.device_type_id = dt.id
        WHERE eu.turned_on >= datetime('now','localtime','-7 day')
        GROUP BY d.id
        ORDER BY mins DESC
        LIMIT 8
    """, fetchall=True) or []

    return render_template("analytics.html",
                           daily=daily, per_dev=per_dev, runtime=runtime,
                           cost_per_kwh=Config.COST_PER_KWH)


@analytics_bp.route("/api/energy/daily")
def api_daily():
    days  = request.args.get("days", 14, type=int)
    daily = query(f"""
        SELECT DATE(eu.turned_on) as date,
               ROUND(SUM(dt.watt_usage *
                     (JULIANDAY(COALESCE(eu.turned_off, datetime('now','localtime'))) -
                      JULIANDAY(eu.turned_on)) * 24) / 1000, 3) as kwh
        FROM energy_usage eu
        JOIN devices d  ON eu.device_id = d.id
        JOIN device_types dt ON d.device_type_id = dt.id
        WHERE eu.turned_on >= datetime('now','localtime','-{days} day')
        GROUP BY DATE(eu.turned_on)
        ORDER BY date
    """, fetchall=True) or []
    return jsonify(daily)


@analytics_bp.route("/api/energy/forecast")
def api_forecast():
    """Simple linear trend forecast for next 7 days."""
    daily = query("""
        SELECT DATE(eu.turned_on) as date,
               SUM(dt.watt_usage *
                   (JULIANDAY(COALESCE(eu.turned_off, datetime('now','localtime'))) -
                    JULIANDAY(eu.turned_on)) * 24 / 1000) as kwh
        FROM energy_usage eu
        JOIN devices d ON eu.device_id = d.id
        JOIN device_types dt ON d.device_type_id = dt.id
        WHERE eu.turned_on >= datetime('now','localtime','-14 day')
        GROUP BY DATE(eu.turned_on)
        ORDER BY date
    """, fetchall=True) or []

    if len(daily) < 2:
        avg = 2.5
        vals = [round(avg * (1 + 0.05 * i), 3) for i in range(7)]
    else:
        kwh_list = [float(r["kwh"] or 0) for r in daily]
        avg      = sum(kwh_list) / len(kwh_list)
        slope    = (kwh_list[-1] - kwh_list[0]) / max(len(kwh_list)-1, 1)
        vals     = [round(max(0.1, avg + slope*(i+1)), 3) for i in range(7)]

    today  = datetime.date.today()
    labels = [(today + datetime.timedelta(days=i+1)).isoformat() for i in range(7)]
    return jsonify({"labels": labels, "forecast": vals,
                    "total_kwh": round(sum(vals), 2),
                    "total_cost": round(sum(vals) * Config.COST_PER_KWH, 2)})


@analytics_bp.route("/api/energy/per-device")
def api_per_device():
    rows = query("""
        SELECT d.name, dt.icon_key,
               ROUND(SUM(dt.watt_usage *
                     (JULIANDAY(COALESCE(eu.turned_off, datetime('now','localtime'))) -
                      JULIANDAY(eu.turned_on)) * 24) / 1000, 3) as kwh
        FROM energy_usage eu
        JOIN devices d ON eu.device_id = d.id
        JOIN device_types dt ON d.device_type_id = dt.id
        GROUP BY d.id ORDER BY kwh DESC LIMIT 10
    """, fetchall=True) or []
    return jsonify(rows)
