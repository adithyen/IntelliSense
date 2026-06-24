# ============================================================
#  config.py — All application constants
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

class Config:
    SECRET_KEY    = "sentinel_smarthome_hack_x9k2_2024"
    DB_PATH       = "sentinel_smarthome.db"
    COST_PER_KWH  = 7.0          # INR per kWh

    # ── AI Configuration ─────────────────────────────────────────────────────
    # !! PRIMARY: meta/llama-3.3-70b (NVIDIA NIM) — fast & free !!
    # !! Replace NVIDIA_API_KEY below or via Settings page       !!
    NVIDIA_API_KEY   = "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"
    NVIDIA_API_URL   = "https://integrate.api.nvidia.com/v1/chat/completions"
    NVIDIA_MODEL_FAST  = "meta/llama-3.3-70b-instruct"       # ← Primary (fast)
    NVIDIA_MODEL_SMART = "minimaxai/minimax-m3"               # ← Secondary (smart but slow)
    AI_TIMEOUT       = 60        # seconds (raised from 20)

    # !! FALLBACK: Google Gemini — set key here or via Settings  !!
    GEMINI_API_KEY   = ""        # ← paste your Gemini key here (optional)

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
