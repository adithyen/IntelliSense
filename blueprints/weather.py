# ============================================================
#  blueprints/weather.py — Open-Meteo (no API key needed)
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

from flask import Blueprint, request, jsonify
import requests
from config import Config

weather_bp = Blueprint("weather", __name__)

AQI_LABELS = ["Good","Fair","Moderate","Poor","Very Poor"]
AQI_DOTS   = ["🟢","🟡","🟠","🔴","🔴"]
WX_ICONS   = {
    0:"☀️",1:"🌤️",2:"⛅",3:"☁️",
    45:"🌫️",48:"🌫️",51:"🌦️",53:"🌦️",55:"🌧️",
    61:"🌧️",63:"🌧️",65:"🌧️",71:"🌨️",80:"🌧️",
    95:"⛈️",96:"⛈️",99:"⛈️"
}
WX_DESC = {
    0:"Clear sky",1:"Mainly clear",2:"Partly cloudy",3:"Overcast",
    45:"Foggy",51:"Light drizzle",61:"Light rain",63:"Moderate rain",
    65:"Heavy rain",71:"Light snow",80:"Rain showers",95:"Thunderstorm"
}


@weather_bp.route("/api/weather")
def api_weather():
    lat = request.args.get("lat", Config.WEATHER_DEFAULT_LAT, type=float)
    lon = request.args.get("lon", Config.WEATHER_DEFAULT_LON, type=float)
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,relative_humidity_2m,weathercode,windspeed_10m,uv_index"
            f"&timezone=auto"
        )
        r = requests.get(url, timeout=5)
        r.raise_for_status()
        d   = r.json()["current"]
        code= int(d.get("weathercode", 0))
        aqi = 1  # fallback (no key AQI)
        return jsonify({
            "temp":        round(d.get("temperature_2m", 28), 1),
            "humidity":    d.get("relative_humidity_2m", 70),
            "wind_speed":  round(d.get("windspeed_10m",  0), 1),
            "uv_index":    round(d.get("uv_index",       0), 1),
            "weathercode": code,
            "icon":        WX_ICONS.get(code, "🌡️"),
            "description": WX_DESC.get(code, "Unknown"),
            "aqi":         aqi,
            "aqi_label":   AQI_LABELS[aqi - 1],
            "aqi_dot":     AQI_DOTS[aqi - 1],
            "location":    f"{lat:.2f}°N, {lon:.2f}°E",
        })
    except Exception as e:
        return jsonify({"error": str(e), "is_fallback": True,
                        "temp": 28, "humidity": 72, "wind_speed": 12, "uv_index": 5,
                        "icon": "🌤️", "description": "Partly cloudy",
                        "aqi": 1, "aqi_label": "Good", "aqi_dot": "🟢",
                        "location": "Trivandrum, KL"})
