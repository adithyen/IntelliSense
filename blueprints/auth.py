# ============================================================
#  blueprints/auth.py — Authentication (admin / admin)
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

from flask import Blueprint, render_template, request, session, redirect, url_for, jsonify

auth_bp = Blueprint("auth", __name__)

# !! Change credentials here for production !!
ADMIN_USER = "admin"
ADMIN_PASS = "admin"


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "").strip()
        if u == ADMIN_USER and p == ADMIN_PASS:
            session["user_id"] = 1
            session["name"]    = "Admin"
            session["role"]    = "admin"
            session["theme"]   = "light"
            return redirect(url_for("devices.dashboard"))
        error = "Invalid credentials"
    return render_template("login.html", error=error)


@auth_bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@auth_bp.route("/api/theme", methods=["POST"])
def toggle_theme():
    current = session.get("theme", "light")
    session["theme"] = "dark" if current == "light" else "light"
    return jsonify({"theme": session["theme"]})
