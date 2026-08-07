<div align="center">

# 🛡️ IntelliSense — Sentinel Watch

### **AI-Powered Industrial & Domestic Hazard Detection, Edge IoT Telemetry & Automated Actuation System**

[![ESP32](https://img.shields.io/badge/ESP32-Espressif-red?style=for-the-badge&logo=espressif&logoColor=white)](https://www.espressif.com/en/products/socs/esp32)
[![Arduino](https://img.shields.io/badge/Arduino_C++-00979D?style=for-the-badge&logo=arduino&logoColor=white)](https://www.arduino.cc/)
[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/Flask-2.3+-000000?style=for-the-badge&logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![NVIDIA NIM](https://img.shields.io/badge/NVIDIA_NIM-LLaMA--3.3--70B-76B900?style=for-the-badge&logo=nvidia&logoColor=white)](https://build.nvidia.com/)
[![Google Gemini](https://img.shields.io/badge/Google_Gemini-1.5_Flash-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://aistudio.google.com/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg?style=for-the-badge)](LICENSE)

<p align="center">
  <b>IntelliSense (Sentinel Watch)</b> is a direct-cloud edge IoT and artificial intelligence safety platform designed to prevent domestic and industrial disasters (gas leaks, toxic smoke, thermal runaway, and unauthorized intrusions). Combining multi-sensor telemetry with NVIDIA NIM LLM reasoning and immediate sub-second relay actuation.
</p>

</div>

---

## 📑 Table of Contents
- [✨ Key Capabilities](#-key-capabilities)
- [🏗️ System Architecture](#️-system-architecture)
- [🔌 Hardware Pinout & Wiring Map](#-hardware-pinout--wiring-map)
- [🚨 Hazard Classification Matrix](#-hazard-classification-matrix)
- [🧠 Dual-Tier AI Reasoning Engine](#-dual-tier-ai-reasoning-engine)
- [📡 API & Ingestion Protocol](#-api--ingestion-protocol)
- [📂 Codebase Structure](#-codebase-structure)
- [🚀 Setup & Quick Start](#-setup--quick-start)
- [⚙️ Configuration & Environment Variables](#️-configuration--environment-variables)

---

## ✨ Key Capabilities

| Feature | Description |
| :--- | :--- |
| 🎛️ **Multi-Sensor Edge Ingestion** | Reads analog and digital sensor streams at 300ms intervals (MQ-2 combustible gas/smoke, DHT22 ambient temp/humidity, LM35 redundant analog probe, HC-SR501 PIR motion). |
| ⚡ **Sub-300ms Closed-Loop Relay Actuation** | Immediate physical intervention upon hazard confirmation: energizes Relay 1 (Exhaust Fan / Ventilation) and activates Relay 2 (Audible Siren / Gas Cut-off valve). |
| 🧠 **Dual-Tier AI Hazard Triage** | High-speed LLM reasoning via **NVIDIA NIM (`meta/llama-3.3-70b-instruct`)** with seamless automated fallback to **Google Gemini** for context-aware safety directives. |
| 📊 **5-Tab Glassmorphic Web Dashboard** | Unified command center featuring real-time gauge clusters, interactive 2D floor plans, automation rule creator, scene triggers, and an AI diagnostics chat console. |
| 🔄 **Dual Stream Architecture** | Real-time browser telemetry synchronization using Server-Sent Events (SSE) and Flask-SocketIO full-duplex communication. |
| 📈 **Rate-of-Rise & Sustained Windowing** | Eliminates false alarms through rolling differential analysis ($\Delta \text{ADC} \ge 150$) and 8-cycle sustained window validation. |

---

## 🏗️ System Architecture

```mermaid
flowchart TB
    subgraph EdgeLayer ["Edge Sensor & Actuator Layer (ESP32)"]
        MQ2["MQ-2 Gas / Smoke Sensor\n(GPIO 34 - ADC1)"]
        DHT["DHT22 Temp & Humidity\n(GPIO 4 - 1-Wire)"]
        LM35["LM35 Redundant Temp\n(GPIO 35 - ADC1)"]
        PIR["HC-SR501 PIR Motion\n(GPIO 14 - Digital)"]
        
        ESP32["ESP32 Microcontroller Core\n(Local Polling & Wi-Fi Client)"]
        
        LEDs["Status LEDs (R/Y/G)\n(GPIO 25 / 26 / 27)"]
        Buzzer["Active Buzzer Siren\n(GPIO 32)"]
        Relay1["Relay 1: Exhaust Fan\n(GPIO 18)"]
        Relay2["Relay 2: Alarm Cutoff\n(GPIO 19)"]
    end

    subgraph ServerLayer ["Sentinel Backend Server (Flask Application)"]
        Ingest["/hazard/ingest Endpoint\n(300ms POST Telemetry)"]
        FSM["Hazard State Engine\n(FSM & Sustained Windowing)"]
        SSEEngine["SSE & Socket.IO Streamer\n(/stream)"]
        
        subgraph AIInference ["Dual-Tier AI Hazard Triage"]
            NVIDIA["NVIDIA NIM Engine\n(meta/llama-3.3-70b-instruct)"]
            Gemini["Google Gemini Engine\n(Fallback LLM)"]
        end
    end

    subgraph PresentationLayer ["Command Center & Client UI"]
        Dashboard["Glassmorphic Web Dashboard\n(Gauges / 2D Floor Plan)"]
        RuleBuilder["Automation Rule Builder"]
        AIConsole["AI Hazard Chat Console"]
    end

    MQ2 --> ESP32
    DHT --> ESP32
    LM35 --> ESP32
    PIR --> ESP32
    
    ESP32 -->|"HTTP POST (300ms)"| Ingest
    Ingest --> FSM
    FSM -->|"Actuation Directives"| ESP32
    
    ESP32 --> LEDs
    ESP32 --> Buzzer
    ESP32 --> Relay1
    ESP32 --> Relay2
    
    FSM -->|"Anomaly Trigger"| NVIDIA
    NVIDIA -.->|"On Failover"| Gemini
    FSM --> SSEEngine
    SSEEngine --> Dashboard
    SSEEngine --> RuleBuilder
    SSEEngine --> AIConsole
```

---

## 🔌 Hardware Pinout & Wiring Map

| Component | Sensor Function | ESP32 GPIO | Electrical Specification / Pull-up |
| :--- | :--- | :---: | :--- |
| **MQ-2 Gas / Smoke** | Combustible gas & smoke detection | `GPIO 34` | ADC1 (Input only), 12-bit (0–4095 range) |
| **DHT22** | Digital temperature & relative humidity | `GPIO 4` | 1-Wire protocol with 10kΩ pull-up to 3.3V |
| **LM35 Precision Temp** | Analog redundant temperature probe | `GPIO 35` | ADC1 (Input only), 10mV/°C linear scale |
| **HC-SR501 PIR** | Motion & occupancy detection | `GPIO 14` | Digital Input (HIGH = motion detected) |
| **Red LED** | `CRITICAL` / `WARNING` indicator | `GPIO 25` | 220Ω current-limiting resistor |
| **Yellow LED** | `WATCH` state indicator | `GPIO 26` | 220Ω current-limiting resistor |
| **Green LED** | `SAFE` normal state indicator | `GPIO 27` | 220Ω current-limiting resistor |
| **Active Buzzer** | High-decibel acoustic warning | `GPIO 32` | NPN transistor driver / direct active HIGH |
| **Relay Module 1** | Kitchen exhaust / cooling ventilation | `GPIO 18` | Active LOW relay trigger |
| **Relay Module 2** | Master power / gas supply cut-off | `GPIO 19` | Active LOW relay trigger |

---

## 🚨 Hazard Classification Matrix

Sentinel Watch utilizes a deterministic **Finite State Machine (FSM)** with hysteresis and rate-of-rise validation:

```text
    ┌──────────┐    ADC > 500     ┌───────────┐    ADC > 900     ┌─────────────┐    ADC > 1300    ┌──────────────┐
    │   SAFE   ├─────────────────►│   WATCH   ├─────────────────►│   WARNING   ├─────────────────►│   CRITICAL   │
    │ (Green)  │◄─────────────────┤ (Yellow)  │◄─────────────────┤    (Red)    │◄─────────────────┤  (Buzzer+R1) │
    └──────────┘    ADC ≤ 500     └───────────┘    ADC ≤ 900     └─────────────┘    ADC ≤ 1300    └──────────────┘
```

| Threat Level | Gas Reading (ADC) | Actuator Directives | Automated Response |
| :---: | :---: | :--- | :--- |
| 🟢 **`SAFE`** | $0 - 500$ | Green LED ON; Relays OFF; Buzzer OFF | Normal baseline monitoring. |
| 🟡 **`WATCH`** | $501 - 900$ | Yellow LED ON; Green/Red OFF | Elevated readings detected. AI pre-warming triggered. |
| 🟠 **`WARNING`** | $901 - 1300$ | Red LED ON; Periodic chirp | Anomaly confirmed. AI safety briefing generated. |
| 🔴 **`CRITICAL`** | $> 1300$ or $\Delta \ge 150$ | Red LED FLASH; Buzzer SOLID; Relay 1 ON; Relay 2 ON | **Immediate emergency actuation**. Exhaust fan energized, cloud notifications dispatched. |

---

## 🧠 Dual-Tier AI Reasoning Engine

When gas readings enter `WARNING` or `CRITICAL`, or when rate-of-rise exceeds $\Delta 150$, Sentinel invokes an LLM safety briefing:

```json
{
  "hazard_detected": true,
  "gas_adc": 1420,
  "temperature_c": 38.4,
  "occupancy": true,
  "ai_assessment": {
    "severity": "CRITICAL",
    "primary_threat": "Combustible gas buildup with localized heat rise",
    "containment_action": "Relay 1 energized (Ventilation active). Evacuate room immediately.",
    "osha_guidance": "Extinguish open flames and isolate electrical breakers."
  }
}
```

- **Primary Provider**: NVIDIA NIM API (`meta/llama-3.3-70b-instruct`) providing sub-800ms streaming inference.
- **Failover Provider**: Google Gemini (`gemini-1.5-flash`) automatically engaged if latency or network disruption occurs.

---

## 📡 API & Ingestion Protocol

### 1. Ingestion Endpoint (`POST /hazard/ingest`)
The ESP32 firmware posts telemetry every 300ms:

```bash
curl -X POST http://localhost:5001/hazard/ingest \
  -H "Content-Type: application/json" \
  -d '{"gas": 1350, "temp": 34.2, "humidity": 45.0, "motion": 1, "rssi": -65, "uptime": 120}'
```

**Response Payload (Actuation Directives):**
```json
{
  "level": "CRITICAL",
  "risk": 95,
  "buzzer": true,
  "led_red": true,
  "led_yellow": false,
  "led_green": false,
  "relay_1": true,
  "relay_2": true,
  "msg": "CRITICAL GAS BUILDUP - VENTILATION ENERGIZED"
}
```

### 2. Live SSE Event Stream (`GET /stream`)
Browser clients subscribe to real-time telemetry over a persistent Server-Sent Events channel.

---

## 📂 Codebase Structure

```text
IntelliSense/
├── app.py                       # Application factory & Blueprint loader
├── config.py                    # Environment variable mappings & threshold constants
├── database.py                  # SQLite ORM & event log persistence
├── scheduler.py                 # Background telemetry & power audit worker
├── sentinel_server.py           # Standalone high-performance server entrypoint
├── sentinel_esp32/              # Embedded Arduino C++ firmware
│   └── sentinel_esp32.ino       # ESP32 Wi-Fi, sensor driver & actuator loop
├── blueprints/                  # Modular backend routes
│   ├── ai_engine.py             # NVIDIA NIM & Gemini inference client
│   ├── analytics.py             # Energy & incident analytics
│   ├── automation.py            # Custom rule execution engine
│   ├── devices.py               # Appliance & relay controller
│   ├── hazard.py                # Core Sentinel Watch ingestion & FSM
│   ├── scenes.py                # Preset mode execution
│   └── weather.py               # Open-Meteo ambient synchronization
├── static/                      # Frontend assets (CSS, JS, Icons)
│   ├── css/theme.css            # Glassmorphic dark design system
│   └── js/sentinel.js           # Real-time SSE subscriber & gauge renderer
├── templates/                   # Jinja2 HTML5 dashboard views
│   └── sentinel.html            # 5-tab Sentinel command console
├── .env.example                 # Environment configuration template
└── requirements.txt             # Python runtime dependencies
```

---

## 🚀 Setup & Quick Start

### 1. Backend Server Setup
```bash
# Clone the repository
git clone https://github.com/adithyen/IntelliSense.git
cd IntelliSense

# Create and activate Python virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Copy environment template
cp .env.example .env

# Start the Sentinel Server
python sentinel_server.py
```
Open **[http://localhost:5001](http://localhost:5001)** in your browser.

---

### 2. ESP32 Firmware Setup

1. Open **Arduino IDE**.
2. Install **ESP32 Board Support** (`Tools` → `Board Manager` → `esp32 by Espressif`).
3. Install required libraries (`Sketch` → `Include Library` → `Manage Libraries`):
   - `DHT sensor library` by Adafruit
   - `Adafruit Unified Sensor`
   - `ArduinoJson` by Benoit Blanchon (v6.x or v7.x)
4. Open [`sentinel_esp32/sentinel_esp32.ino`](sentinel_esp32/sentinel_esp32.ino).
5. Update your local Wi-Fi credentials and PC IP address:
   ```cpp
   const char* SSID        = "YOUR_WIFI_SSID";
   const char* PASSWORD    = "YOUR_WIFI_PASSWORD";
   const char* SERVER_IP   = "192.168.1.100";  // Run ipconfig to find your PC IPv4
   const int   SERVER_PORT = 5001;
   ```
6. Select your board (e.g. `DOIT ESP32 DEVKIT V1`) and COM port, then click **Upload**.

---

## ⚙️ Configuration & Environment Variables

```env
# Server Security
SECRET_KEY="your_secure_random_secret"

# Primary AI Model (NVIDIA NIM)
NVIDIA_API_KEY="nvapi-your_nvidia_api_key"

# Fallback AI Model (Google Gemini)
GEMINI_API_KEY="your_gemini_api_key"

# Server Host & Port
PORT=5001
HOST="0.0.0.0"
```

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).

<div align="center">
  <b>Built by <a href="https://github.com/adithyen">Adithyan H</a> & Team IntelliSense</b>
</div>
