# SENTINEL WATCH — Hackathon Edition Quick Start

## Run the Server
```
pip install flask requests google-genai
python sentinel_server.py
```
Open: **http://localhost:5000**

## ESP32 Libraries (Arduino IDE → Manage Libraries)
- `DHT sensor library` by Adafruit → Install (also install Adafruit Unified Sensor)
- `ArduinoJson` by Benoit Blanchon → Install (v6.x)

## Update in `sentinel_esp32.ino`
```cpp
const char* WIFI_SSID     = "YOUR_WIFI";
const char* WIFI_PASSWORD = "YOUR_PASSWORD";
const char* SERVER_IP     = "YOUR_LAPTOP_IP";  // ipconfig → IPv4 Address
```

## Enable Relay (optional)
Uncomment line 38 in the `.ino`:
```cpp
#define HAS_RELAY
```

## Pin Map
| Component     | GPIO |
|---------------|------|
| MQ-2 (gas)    | 34   |
| LM35 (temp)   | 35   |
| DHT22 (data)  | 33   |
| PIR (motion)  | 32   |
| LED Red       | 25   |
| LED Yellow    | 26   |
| LED Green     | 27   |
| Buzzer        | 14   |
| Relay 1       | 12   |
| Relay 2       | 13   |

## API Endpoints
| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | 5-tab live dashboard |
| `/ingest` | POST JSON | ESP32 sensor data |
| `/stream` | GET (SSE) | Real-time event stream |
| `/api/status` | GET | Current state JSON |
| `/api/report` | GET | Full session download |
| `/api/rules/add` | POST | Add automation rule |
| `/api/scene/<id>` | POST | Activate scene |
| `/api/console` | POST | AI chat |

## Test Without Hardware (browser DevTools)
```js
fetch('/ingest',{method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({gas:850,temp:32,humidity:28,motion:1,rssi:-62,uptime:60})})
```
