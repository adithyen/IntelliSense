# ============================================================
#  app.py — Flask Application Factory
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

from flask import Flask, session, redirect, url_for, request, render_template
from flask_socketio import SocketIO
import json

from config import Config

socketio = SocketIO(cors_allowed_origins=Config.SOCKETIO_CORS, async_mode="threading")


def create_app():
    app = Flask(__name__)
    app.secret_key = Config.SECRET_KEY

    # ── Database init ────────────────────────────────────────────────────────
    from database import init_db
    init_db()

    # ── Custom Jinja filters ─────────────────────────────────────────────────
    @app.template_filter('fromjson')
    def fromjson_filter(s):
        try: return json.loads(s)
        except Exception: return []

    # ── Register blueprints ──────────────────────────────────────────────────
    from blueprints.auth          import auth_bp
    from blueprints.devices       import devices_bp
    from blueprints.home_view     import home_view_bp
    from blueprints.hazard        import hazard_bp
    from blueprints.automation    import automation_bp
    from blueprints.scenes        import scenes_bp
    from blueprints.schedules     import schedules_bp
    from blueprints.analytics     import analytics_bp
    from blueprints.notifications import notifications_bp
    from blueprints.weather       import weather_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(devices_bp)
    app.register_blueprint(home_view_bp)
    app.register_blueprint(hazard_bp)
    app.register_blueprint(automation_bp)
    app.register_blueprint(scenes_bp)
    app.register_blueprint(schedules_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(notifications_bp)
    app.register_blueprint(weather_bp)

    # Pass socketio to ai_engine for async emit
    from blueprints.ai_engine import set_socketio
    set_socketio(socketio)

    # ── Global auth guard ────────────────────────────────────────────────────
    PUBLIC = {"auth.login", "auth.logout", "hazard.ingest", "hazard.reading_get",
              "hazard.stream", "hazard.api_status"}

    @app.before_request
    def require_login():
        if request.endpoint in PUBLIC:
            return
        if request.endpoint and request.endpoint.startswith("static"):
            return
        if "user_id" not in session:
            return redirect(url_for("auth.login"))

    # ── Error handlers ───────────────────────────────────────────────────────
    @app.errorhandler(404)
    def e404(e): return render_template("404.html"), 404

    @app.errorhandler(500)
    def e500(e): return render_template("500.html"), 500

    # ── Template context globals ─────────────────────────────────────────────
    @app.context_processor
    def inject_globals():
        from blueprints.hazard import sensor_state
        return {
            "theme":        session.get("theme", "light"),
            "user_name":    session.get("name", "Admin"),
            "ICONS":        Config.DEVICE_ICONS,
            "hazard_level": sensor_state.get("level", "SAFE"),
            "hazard_risk":  sensor_state.get("risk_score", 0),
        }

    # ── Root redirect ────────────────────────────────────────────────────────
    @app.route("/")
    def index():
        return redirect(url_for("devices.dashboard"))

    socketio.init_app(app)
    return app


# ─────────────────────────────────────────────────────────────────────────────
app = create_app()

if __name__ == "__main__":
    import os
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or True:
        from scheduler import start_scheduler
        start_scheduler(socketio)

    print("=" * 60)
    print("  SENTINEL WATCH x SMARTHOME -- Hackathon Edition v5.0")
    print("  http://localhost:5001   Login: admin / admin")
    print("  ESP32 -> POST http://<YOUR_IP>:5001/hazard/ingest")
    print("=" * 60)
    socketio.run(app, host="0.0.0.0", port=5001, debug=False,
                 allow_unsafe_werkzeug=True)
