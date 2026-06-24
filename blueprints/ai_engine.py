# ============================================================
#  blueprints/ai_engine.py — Multi-model AI Module
#  Primary  : meta/llama-3.3-70b (NVIDIA NIM) — fast & free
#  Secondary: minimaxai/minimax-m3 (NVIDIA NIM) — smart
#  Fallback : Google Gemini Flash
#  Static   : Rule-based (if all APIs fail)
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================
# !! To swap AI provider: change NVIDIA_MODEL_FAST in config.py  !!
# !! To add Gemini: set GEMINI_API_KEY in config.py              !!

import requests
import threading
import json
from config import Config

# ── Optional Gemini import ────────────────────────────────────────────────────
try:
    from google import genai
    from google.genai import types as genai_types
    _GEMINI_AVAIL = True
except ImportError:
    _GEMINI_AVAIL = False

# ── Module-level socketio reference (set by app factory) ─────────────────────
_socketio = None
def set_socketio(sio): global _socketio; _socketio = sio


# ─────────────────────────────────────────────────────────────────────────────
# LOW-LEVEL API CALLS
# ─────────────────────────────────────────────────────────────────────────────

def _nvidia_call(messages, model, max_tokens=512, temperature=0.3):
    """
    !! PRIMARY AI CALL: NVIDIA NIM endpoint !!
    model: Config.NVIDIA_MODEL_FAST (llama-3.3-70b) or NVIDIA_MODEL_SMART (minimax-m3)
    Timeout: 60 seconds (raised from 20 to prevent timeout errors).
    """
    key = Config.NVIDIA_API_KEY
    if not key:
        raise RuntimeError("NVIDIA API key not set — add to config.py or Settings page")
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type":  "application/json",
        "Accept":        "application/json",
    }
    payload = {
        "model":       model,
        "messages":    messages,
        "max_tokens":  max_tokens,
        "temperature": temperature,
        "top_p":       0.95,
        "stream":      False,
    }
    # !! Timeout raised to 60s — MiniMax-M3 can be slow !!
    r = requests.post(Config.NVIDIA_API_URL, headers=headers, json=payload,
                      timeout=Config.AI_TIMEOUT)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()


def _gemini_call(prompt_text, max_tokens=400):
    """
    !! FALLBACK AI CALL: Google Gemini Flash !!
    Requires: pip install google-genai && GEMINI_API_KEY in config.py
    """
    if not _GEMINI_AVAIL:
        raise RuntimeError("google-genai not installed. Run: pip install google-genai")
    key = Config.GEMINI_API_KEY
    if not key:
        raise RuntimeError("GEMINI_API_KEY not set in config.py")
    client = genai.Client(api_key=key)
    r = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=prompt_text,
        config=genai_types.GenerateContentConfig(temperature=0.2, max_output_tokens=max_tokens),
    )
    return r.text.strip()


def call_ai(messages, max_tokens=512, temperature=0.3):
    """
    Unified AI call with 3-tier fallback:
    1. NVIDIA fast model (llama-3.3-70b)  — primary
    2. NVIDIA smart model (minimax-m3)    — secondary
    3. Google Gemini Flash                — tertiary
    4. Static rule-based response         — final fallback
    """
    errors = []

    # ── Tier 1: NVIDIA fast ──────────────────────────────────────────────────
    try:
        return _nvidia_call(messages, Config.NVIDIA_MODEL_FAST, max_tokens, temperature)
    except Exception as e:
        errors.append(f"NVIDIA fast: {e}")
        print(f"[AI] Tier-1 failed ({Config.NVIDIA_MODEL_FAST}): {e}")

    # ── Tier 2: NVIDIA smart (MiniMax-M3) ────────────────────────────────────
    try:
        return _nvidia_call(messages, Config.NVIDIA_MODEL_SMART, max_tokens, temperature)
    except Exception as e:
        errors.append(f"NVIDIA smart: {e}")
        print(f"[AI] Tier-2 failed ({Config.NVIDIA_MODEL_SMART}): {e}")

    # ── Tier 3: Google Gemini ────────────────────────────────────────────────
    try:
        prompt_text = "\n".join(m.get("content","") for m in messages)
        return _gemini_call(prompt_text, max_tokens)
    except Exception as e:
        errors.append(f"Gemini: {e}")
        print(f"[AI] Tier-3 failed (Gemini): {e}")

    # ── Tier 4: Static fallback ──────────────────────────────────────────────
    raise RuntimeError(f"All AI providers failed: {'; '.join(errors)}")


# ─────────────────────────────────────────────────────────────────────────────
# HAZARD ANALYSIS (for Sentinel Watch)
# ─────────────────────────────────────────────────────────────────────────────

HAZARD_SYSTEM_PROMPT = (
    "You are the AI core of Sentinel Watch, an IoT multi-sensor hazard detection platform. "
    "Analyze the sensor data and respond ONLY in this exact format (no markdown, no extra lines):\n"
    "CLASSIFICATION: [SAFE|WATCH|WARNING|CRITICAL]\n"
    "CAUSE: [One sentence — physical cause]\n"
    "SEVERITY: [One sentence — risk quantification]\n"
    "ACTION: [One imperative sentence — most important action now]\n"
    "PREDICTION: [One sentence — consequence if ignored 60 seconds]"
)

def build_hazard_prompt(state, analytics, cfg):
    rules_triggered = ", ".join(state.get("triggered_rules", [])) or "None"
    return (
        f"SENSOR READINGS:\n"
        f"  Gas/Smoke (MQ-2 ADC 0-4095): {state['gas']}\n"
        f"  Temperature (DHT22): {state['temp']:.1f}°C\n"
        f"  Humidity (DHT22): {state['humidity']:.1f}%\n"
        f"  Motion (PIR): {'Detected' if state['motion'] else 'Clear'} "
        f"(absent {state.get('motion_absent_seconds',0):.0f}s)\n\n"
        f"ANALYTICS (15-reading window):\n"
        f"  Rate of Rise: +{analytics['gas_rate']} ADC/window\n"
        f"  Window Avg: {analytics['gas_avg']} | Session Peak: {analytics['gas_peak']}\n"
        f"  Sustained readings above WATCH: {analytics['sustained']}/15\n"
        f"  Composite Risk Score: {analytics['risk_score']}/100\n"
        f"  ETA to CRITICAL: {str(analytics['eta_critical'])+'s' if analytics['eta_critical'] else 'N/A'}\n\n"
        f"THRESHOLDS: SAFE<{cfg['T_SAFE_MAX']} | WATCH<{cfg['T_WATCH_MAX']} | "
        f"WARNING<{cfg['T_WARNING_MAX']} | CRITICAL≥{cfg['T_WARNING_MAX']}\n"
        f"CURRENT LEVEL: {analytics['level']}\n"
        f"TRIGGERED RULES: {rules_triggered}"
    )

def parse_hazard_response(text):
    result = {"classification":"—","cause":"—","severity":"—","action":"—","prediction":"—"}
    for line in (text or "").split("\n"):
        idx = line.find(":")
        if idx > 0:
            k = line[:idx].strip().lower()
            v = line[idx+1:].strip()
            if k in result:
                result[k] = v
    return result

def analyze_hazard_async(state_snap, analytics_snap, cfg_snap, on_complete):
    """
    Run hazard AI analysis in a background thread.
    on_complete(parsed_dict) is called when done.
    """
    def _run():
        prompt = build_hazard_prompt(state_snap, analytics_snap, cfg_snap)
        messages = [
            {"role": "system", "content": HAZARD_SYSTEM_PROMPT},
            {"role": "user",   "content": prompt},
        ]
        try:
            raw    = call_ai(messages, max_tokens=300, temperature=0.2)
            parsed = parse_hazard_response(raw)
        except Exception as e:
            # Static fallback
            lv = analytics_snap.get("level","SAFE")
            parsed = {
                "classification": lv,
                "cause": f"Elevated sensor readings detected (AI temporarily unavailable: {str(e)[:60]})",
                "severity": f"Peak {analytics_snap.get('gas_peak',0)}, risk {analytics_snap.get('risk_score',0)}/100.",
                "action": "Inspect area immediately and ensure ventilation.",
                "prediction": "Continued exposure may lead to dangerous concentration buildup.",
            }
        on_complete(parsed)
    threading.Thread(target=_run, daemon=True).start()


# ─────────────────────────────────────────────────────────────────────────────
# NLP COMMAND BAR (SmartHome device control)
# ─────────────────────────────────────────────────────────────────────────────

NLP_SYSTEM = (
    "You are a smart home voice assistant. Extract device control commands from natural language. "
    "Return JSON only: {\"action\": \"ON|OFF|TOGGLE|STATUS\", \"device_hint\": \"fan|light|ac|tv|...\", "
    "\"room_hint\": \"kitchen|bedroom|living room|...\", \"value\": null}. "
    "If no device command found, return {\"action\": \"CHAT\", \"reply\": \"your response\"}."
)

def parse_nlp_command(user_input):
    """
    Parse natural language into structured device command or chat reply.
    Returns dict with action, device_hint, room_hint (or action=CHAT, reply=...).
    """
    messages = [
        {"role": "system", "content": NLP_SYSTEM},
        {"role": "user",   "content": user_input},
    ]
    try:
        raw = call_ai(messages, max_tokens=150, temperature=0.1)
        # Try to extract JSON from response
        start = raw.find("{")
        end   = raw.rfind("}") + 1
        if start >= 0 and end > start:
            return json.loads(raw[start:end])
        return {"action": "CHAT", "reply": raw}
    except Exception as e:
        return {"action": "CHAT", "reply": f"I couldn't process that command. ({e})"}


# ─────────────────────────────────────────────────────────────────────────────
# AI CONSOLE (free chat with sensor context)
# ─────────────────────────────────────────────────────────────────────────────

AI_CONSOLE_SYSTEM = (
    "You are the AI assistant of Sentinel Watch × SmartHome — an integrated IoT safety and "
    "smart home automation platform. You have access to live sensor readings and device states. "
    "Be concise, precise, and always reference actual sensor values when answering. "
    "When users ask about safety, prioritize actionable advice."
)

def console_chat(user_message, sensor_context):
    """Chat with AI using injected live sensor context."""
    ctx = (
        f"[LIVE SYSTEM STATE — {sensor_context.get('time','now')}]\n"
        f"Gas: {sensor_context.get('gas',0)} ADC | "
        f"Temp: {sensor_context.get('temp',0):.1f}°C | "
        f"Humidity: {sensor_context.get('humidity',0):.1f}% | "
        f"Motion: {'Yes' if sensor_context.get('motion') else 'No'}\n"
        f"Hazard Level: {sensor_context.get('level','SAFE')} | "
        f"Risk Score: {sensor_context.get('risk_score',0)}/100 | "
        f"Active Scene: {sensor_context.get('active_scene','home_mode')}\n"
        f"Devices ON: {sensor_context.get('devices_on',0)}/{sensor_context.get('devices_total',0)}\n"
    )
    messages = [
        {"role": "system", "content": AI_CONSOLE_SYSTEM},
        {"role": "user",   "content": ctx + "\nUser: " + user_message},
    ]
    try:
        return call_ai(messages, max_tokens=700, temperature=0.6)
    except Exception as e:
        return f"AI unavailable: {e}. Check your API key in Settings."
