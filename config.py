import os

class Config:
    SECRET_KEY    = os.environ.get("SECRET_KEY", "sentinel_smarthome_default_secret_key")
    DB_PATH       = os.environ.get("DB_PATH", "sentinel_smarthome.db")
    COST_PER_KWH  = float(os.environ.get("COST_PER_KWH", 7.0))  # INR per kWh

    # ── AI Configuration ─────────────────────────────────────────────────────
    # !! PRIMARY: meta/llama-3.3-70b (NVIDIA NIM) — fast & free !!
    # !! Set NVIDIA_API_KEY via .env or system environment variables !!
    NVIDIA_API_KEY   = os.environ.get("NVIDIA_API_KEY", "")
    NVIDIA_API_URL   = "https://integrate.api.nvidia.com/v1/chat/completions"
    NVIDIA_MODEL_FAST  = "meta/llama-3.3-70b-instruct"       # ← Primary (fast)
    NVIDIA_MODEL_SMART = "minimaxai/minimax-m3"               # ← Secondary (smart but slow)
    AI_TIMEOUT       = int(os.environ.get("AI_TIMEOUT", 60))

    # !! FALLBACK: Google Gemini — set key via .env or Settings  !!
    GEMINI_API_KEY   = os.environ.get("GEMINI_API_KEY", "")

    # ── Socket.IO ────────────────────────────────────────────────────────────
    SOCKETIO_CORS    = "*"

    # ── Sentinel Watch Thresholds (runtime-adjustable) ───────────────────────
    SENTINEL = {
        "T_SAFE_MAX":     500,   # Gas ADC: ≤ this = SAFE
        "T_WATCH_MAX":    900,   # Gas ADC: ≤ this = WATCH
        "T_WARNING_MAX": 1300,   # Gas ADC: ≤ this = WARNING; above = CRITICAL
        "RISE_THRESHOLD": 150,   # ADC units / window = rapid rise
        "SUSTAIN_COUNT":    8,   # Readings above WATCH to confirm hazard
        "ALERT_COOLDOWN":  15,   # Seconds between AI analysis calls
        "MOTION_TIMEOUT":   8,   # Seconds no-motion → absent
    }

    # ── ESP32 Relay → Device Channel Mapping ─────────────────────────────────
    # !! Update device_id values after seeding the database      !!
    # !! relay_1 = cooling/fan, relay_2 = exhaust/alarm         !!
    ESP32_RELAY_CHANNELS = ["relay_1", "relay_2"]

    # ── Weather API (Open-Meteo — no key needed) ─────────────────────────────
    WEATHER_DEFAULT_LAT = 8.5241   # Trivandrum, Kerala
    WEATHER_DEFAULT_LON = 76.9366

    # ── Device Type Icons ────────────────────────────────────────────────────
    DEVICE_ICONS = {
        'light':     '💡',
        'fan':       '🌀',
        'ac':        '❄️',
        'tv':        '📺',
        'fridge':    '🧊',
        'washer':    '🫧',
        'microwave': '📡',
        'geyser':    '🔥',
        'camera':    '📷',
        'doorbell':  '🔔',
        'speaker':   '🔊',
        'router':    '📶',
        'curtain':   '🪟',
        'lock':      '🔒',
        'sensor':    '🌡️',
        'relay':     '⚡',
        'buzzer':    '🔊',
        'led':       '💫',
    }

    # ── Device Type Watt Usage (W) ────────────────────────────────────────────
    DEVICE_WATTS = {
        'light': 60, 'fan': 75, 'ac': 1500, 'tv': 120,
        'fridge': 150, 'washer': 500, 'microwave': 1200,
        'geyser': 2000, 'camera': 8, 'doorbell': 2,
        'speaker': 30, 'router': 10, 'curtain': 20,
        'lock': 5, 'sensor': 1, 'relay': 10, 'buzzer': 2, 'led': 5,
    }
