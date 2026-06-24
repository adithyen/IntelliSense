/* ============================================================
   sentinel_esp32.ino — ESP32 Firmware v5.0
   Sentinel Watch × SmartHome — Hackathon Edition
   ============================================================

   ── HARDWARE CONNECTIONS ─────────────────────────────────────

   MQ-2 Gas/Smoke Sensor:
     VCC  → 3.3V (or 5V via external regulator)
     GND  → GND
     AOUT → GPIO 34 (ANALOG_PIN)  [ADC1, 12-bit: 0–4095]
     DOUT → not used (analog mode)

   DHT22 Temp+Humidity Sensor:
     VCC → 3.3V
     GND → GND
     DATA → GPIO 4 (DHT_PIN)  [with 10kΩ pull-up to 3.3V]

   LM35 Temperature Sensor (backup/redundant):
     VCC → 3.3V
     GND → GND
     OUT → GPIO 35 (LM35_PIN) [ADC1 — 10mV/°C, 0–1.75V range]

   PIR Motion Sensor (HC-SR501):
     VCC → 5V
     GND → GND
     OUT → GPIO 14 (PIR_PIN) [HIGH = motion detected]

   LED Indicators:
     RED    → GPIO 25 (LED_RED_PIN)   + 220Ω resistor
     YELLOW → GPIO 26 (LED_YELLOW_PIN)+ 220Ω resistor
     GREEN  → GPIO 27 (LED_GREEN_PIN) + 220Ω resistor

   Active Buzzer:
     + → GPIO 32 (BUZZER_PIN)
     - → GND  [HIGH = beep ON]

   Relay Module 1 (Kitchen Exhaust Fan / Cooling):
     IN → GPIO 18 (RELAY1_PIN) [LOW = relay ON for most modules]
     VCC → 5V
     GND → GND
     COM → AC/DC load common
     NO  → Fan or load (+)

   Relay Module 2 (Gas Alarm / Siren):
     IN → GPIO 19 (RELAY2_PIN) [LOW = relay ON for most modules]
     VCC → 5V
     GND → GND
     COM → AC/DC load common
     NO  → Siren or alarm (+)

   ── SMARTHOME INTEGRATION ────────────────────────────────────

   relay_1 → mapped to SmartHome device_id=4 (Kitchen Exhaust Fan)
   relay_2 → mapped to SmartHome device_id=5 (Gas Alarm Relay)

   When Relay-1 turns ON:
     ✓ ESP32 physically energizes the fan
     ✓ Server updates device_id=4 status→ON in database
     ✓ Control Panel shows Fan as ON
     ✓ Floor Plan shows Fan icon glowing
     ✓ Live Feed records "Kitchen Exhaust Fan → ON (sentinel)"

   When you toggle the Fan in the SmartHome Control Panel:
     ✓ Server queues relay_1=true/false in pending_commands
     ✓ On next POST to /hazard/ingest, ESP32 gets relay_1 command
     ✓ ESP32 physically toggles the relay

   ── PROTOCOL (every 300ms) ───────────────────────────────────

   ESP32 → Server:
     POST /hazard/ingest
     Content-Type: application/json
     {
       "gas":      <int 0-4095>,
       "temp":     <float °C>,
       "humidity": <float %>,
       "motion":   <0 or 1>,
       "rssi":     <int dBm>,
       "uptime":   <int seconds>
     }

   Server → ESP32 Response:
     {
       "buzzer":     <bool>,
       "led_red":    <bool>,
       "led_yellow": <bool>,
       "led_green":  <bool>,
       "relay_1":    <bool>,   ← fan/cooling
       "relay_2":    <bool>,   ← alarm
       "level":      <"SAFE"|"WATCH"|"WARNING"|"CRITICAL">,
       "risk":       <int 0-100>,
       "msg":        <string>
     }

   ── INSTALL LIBRARIES (Arduino IDE) ──────────────────────────
     Board    : ESP32 (Espressif) — esp32 by Espressif Systems
     Libraries:
       - DHT sensor library (Adafruit)
       - ArduinoJson (Benoit Blanchon) ≥ v6
       - HTTPClient (built-in with ESP32)
       - WiFi (built-in with ESP32)

   !! CONFIG: Fill WiFi + Server IP below before flashing !!
   ============================================================ */

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include "DHT.h"

// ── CONFIGURATION ─────────────────────────────────────────────
// !! Change these before flashing !!
const char* SSID       = "YourWiFiSSID";
const char* PASSWORD   = "YourWiFiPassword";

// !! Replace with your PC's local IP (run: ipconfig / ifconfig) !!
const char* SERVER_IP  = "192.168.1.100";
const int   SERVER_PORT= 5001;

// Primary endpoint (POST JSON every 300ms)
String INGEST_URL;    // built in setup()

// ── PIN DEFINITIONS ───────────────────────────────────────────
#define ANALOG_PIN    34    // MQ-2 analog output
#define DHT_PIN        4    // DHT22 data line
#define LM35_PIN      35    // LM35 analog output (backup)
#define PIR_PIN       14    // PIR motion sensor

#define LED_RED_PIN   25    // Red LED
#define LED_YELLOW_PIN 26   // Yellow LED
#define LED_GREEN_PIN 27    // Green LED
#define BUZZER_PIN    32    // Active buzzer

// !! Relay ACTIVE_LOW: use false for HIGH-active modules !!
#define RELAY1_PIN    18    // Relay 1 → Kitchen Exhaust Fan (device_id=4)
#define RELAY2_PIN    19    // Relay 2 → Gas Alarm Relay    (device_id=5)
#define RELAY_ON      LOW   // Most relay modules activate on LOW
#define RELAY_OFF     HIGH

// ── DHT SETUP ─────────────────────────────────────────────────
#define DHTTYPE DHT22
DHT dht(DHT_PIN, DHTTYPE);

// ── TIMING ────────────────────────────────────────────────────
#define SEND_INTERVAL_MS   300    // Post to server every 300ms
#define BLINK_INTERVAL_MS  100    // LED blink period (CRITICAL)
#define HTTP_TIMEOUT_MS   3000    // HTTP request timeout

// ── RUNTIME STATE ─────────────────────────────────────────────
unsigned long lastSend      = 0;
unsigned long bootTime      = 0;
unsigned long lastDhtRead   = 0;
unsigned long lastMotionTime= 0;
unsigned long lastBlinkTime = 0;
bool          blinkState    = false;

float   currentTemp     = 25.0;
float   currentHumidity = 60.0;
bool    dhtOk           = false;
bool    serverConnected = false;

// Current output state (last received from server)
bool cmdBuzzer   = false;
bool cmdLedRed   = false;
bool cmdLedYellow= false;
bool cmdLedGreen = false;
bool cmdRelay1   = false;   // Kitchen Exhaust Fan
bool cmdRelay2   = false;   // Gas Alarm Relay
String cmdLevel  = "SAFE";
int    cmdRisk   = 0;

// Fail-safe: local thresholds if server unreachable
#define LOCAL_WATCH_THRESH    900
#define LOCAL_WARN_THRESH    1300
#define SERVER_OFFLINE_SECS    10

unsigned long lastSuccessfulPost = 0;


// ─────────────────────────────────────────────────────────────────────────────
// SETUP
// ─────────────────────────────────────────────────────────────────────────────
void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== Sentinel Watch × SmartHome ESP32 v5.0 ===");

  // Pin setup
  pinMode(PIR_PIN,       INPUT);
  pinMode(LED_RED_PIN,   OUTPUT);
  pinMode(LED_YELLOW_PIN,OUTPUT);
  pinMode(LED_GREEN_PIN, OUTPUT);
  pinMode(BUZZER_PIN,    OUTPUT);
  pinMode(RELAY1_PIN,    OUTPUT);
  pinMode(RELAY2_PIN,    OUTPUT);

  // Safe defaults
  digitalWrite(BUZZER_PIN,    LOW);
  digitalWrite(LED_RED_PIN,   LOW);
  digitalWrite(LED_YELLOW_PIN,LOW);
  digitalWrite(LED_GREEN_PIN, LOW);
  setRelay(1, false);
  setRelay(2, false);

  // DHT22 init
  dht.begin();
  delay(2000);
  Serial.println("[Sensors] DHT22 initialized on pin " + String(DHT_PIN));

  // Boot animation: sweep all LEDs
  bootAnimation();

  // WiFi connect
  connectWiFi();

  // Build URLs
  INGEST_URL = "http://" + String(SERVER_IP) + ":" + String(SERVER_PORT) + "/hazard/ingest";
  Serial.println("[Config] Ingest URL: " + INGEST_URL);

  bootTime = millis();
  Serial.println("[Ready] Sentinel Watch is LIVE");
}


// ─────────────────────────────────────────────────────────────────────────────
// MAIN LOOP
// ─────────────────────────────────────────────────────────────────────────────
void loop() {
  unsigned long now = millis();

  // ── Read DHT22 every 2s (sensor requires min 2s between reads) ──
  if(now - lastDhtRead >= 2000) {
    float h = dht.readHumidity();
    float t = dht.readTemperature();
    if(!isnan(h) && !isnan(t)) {
      currentTemp     = t;
      currentHumidity = h;
      dhtOk           = true;
    } else {
      // !! DHT read failed — use LM35 backup for temp, keep last humidity !!
      int lm35Raw = analogRead(LM35_PIN);
      float lm35V = (lm35Raw / 4095.0) * 3.3;   // 3.3V ADC ref
      currentTemp = lm35V * 100.0;               // LM35: 10mV/°C → 0.01V/°C = V*100
      dhtOk = false;
      Serial.println("[WARN] DHT22 read failed — using LM35 fallback: " + String(currentTemp) + "°C");
    }
    lastDhtRead = now;
  }

  // ── Send sensor data every SEND_INTERVAL_MS ──
  if(now - lastSend >= SEND_INTERVAL_MS) {
    lastSend = now;
    int    gas    = analogRead(ANALOG_PIN);
    bool   motion = (digitalRead(PIR_PIN) == HIGH);
    int    rssi   = WiFi.RSSI();
    int    uptime = (now - bootTime) / 1000;

    Serial.printf("[Sensor] Gas=%4d  T=%.1f°C  H=%.1f%%  Motion=%d  RSSI=%d  DHT=%s\n",
                  gas, currentTemp, currentHumidity, motion, rssi, dhtOk?"OK":"LM35");

    // Re-check WiFi
    if(WiFi.status() != WL_CONNECTED) {
      Serial.println("[WiFi] Connection lost — reconnecting...");
      connectWiFi();
    }

    // ── POST to SmartHome Server ─────────────────────────────
    bool postOk = sendToServer(gas, currentTemp, currentHumidity, motion, rssi, uptime);

    if(!postOk) {
      // !! FAIL-SAFE: Server unreachable — local threshold evaluation !!
      int offlineSecs = (now - lastSuccessfulPost) / 1000;
      Serial.printf("[FAILSAFE] Server offline %ds — evaluating locally\n", offlineSecs);
      localHazardEval(gas, currentTemp, currentHumidity, motion, offlineSecs);
    }

    applyOutputs();
  }
}


// ─────────────────────────────────────────────────────────────────────────────
// SERVER COMMUNICATION
// ─────────────────────────────────────────────────────────────────────────────
bool sendToServer(int gas, float temp, float humidity, bool motion, int rssi, int uptime) {
  if(WiFi.status() != WL_CONNECTED) return false;

  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.begin(INGEST_URL);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Sentinel-Key", "esp32_hw");

  // Build JSON payload
  StaticJsonDocument<256> doc;
  doc["gas"]      = gas;
  doc["temp"]     = round(temp * 10.0) / 10.0;
  doc["humidity"] = round(humidity * 10.0) / 10.0;
  doc["motion"]   = motion ? 1 : 0;
  doc["rssi"]     = rssi;
  doc["uptime"]   = uptime;
  doc["dht_ok"]   = dhtOk;

  String body;
  serializeJson(doc, body);
  int code = http.POST(body);

  if(code == 200) {
    // ── Parse response and apply hardware commands ──
    String resp = http.getString();
    http.end();
    serverConnected    = true;
    lastSuccessfulPost = millis();
    return parseServerResponse(resp);
  }

  Serial.printf("[HTTP] POST failed: code=%d\n", code);
  http.end();
  serverConnected = false;
  return false;
}


bool parseServerResponse(String json) {
  StaticJsonDocument<512> doc;
  DeserializationError err = deserializeJson(doc, json);
  if(err) {
    Serial.println("[JSON] Parse error: " + String(err.c_str()));
    return false;
  }

  // ── Apply server commands to hardware ──
  // !! These map directly to automation rules in blueprints/hazard.py !!
  cmdBuzzer    = doc["buzzer"]     | false;
  cmdLedRed    = doc["led_red"]    | false;
  cmdLedYellow = doc["led_yellow"] | false;
  cmdLedGreen  = doc["led_green"]  | false;
  cmdRelay1    = doc["relay_1"]    | false;  // !! SmartHome device_id=4 (Exhaust Fan) !!
  cmdRelay2    = doc["relay_2"]    | false;  // !! SmartHome device_id=5 (Gas Alarm)   !!
  cmdLevel     = doc["level"]      | String("SAFE");
  cmdRisk      = doc["risk"]       | 0;

  Serial.printf("[CMD] %s risk=%d buz=%d ledR=%d ledY=%d ledG=%d R1=%d R2=%d\n",
                cmdLevel.c_str(), cmdRisk,
                cmdBuzzer, cmdLedRed, cmdLedYellow, cmdLedGreen,
                cmdRelay1, cmdRelay2);
  return true;
}


// ─────────────────────────────────────────────────────────────────────────────
// FAIL-SAFE: LOCAL EVALUATION (when server is unreachable)
// ─────────────────────────────────────────────────────────────────────────────
void localHazardEval(int gas, float temp, float humidity, bool motion, int offlineSecs) {
  // Reset all
  cmdBuzzer = cmdLedRed = cmdLedYellow = cmdLedGreen = false;
  cmdRelay1 = cmdRelay2 = false;

  if(gas >= LOCAL_WARN_THRESH || (gas >= LOCAL_WATCH_THRESH && temp > 35.0)) {
    // HIGH HAZARD — act independently
    cmdBuzzer  = true;
    cmdLedRed  = true;
    cmdRelay1  = true;   // Turn on exhaust fan
    cmdRelay2  = true;   // Activate alarm relay
    cmdLevel   = "CRITICAL";
    cmdRisk    = 90;
    Serial.println("[FAILSAFE] CRITICAL: buzzer+relays activated locally");
  } else if(gas >= LOCAL_WATCH_THRESH) {
    cmdLedYellow = true;
    cmdRelay1    = true;  // Exhaust fan as precaution
    cmdLevel     = "WARNING";
    cmdRisk      = 60;
    Serial.println("[FAILSAFE] WARNING: fan+yellow LED activated locally");
  } else {
    cmdLedGreen = true;
    cmdLevel    = "SAFE";
    cmdRisk     = 0;
  }
}


// ─────────────────────────────────────────────────────────────────────────────
// APPLY OUTPUTS TO HARDWARE
// ─────────────────────────────────────────────────────────────────────────────
void applyOutputs() {
  // LEDs
  digitalWrite(LED_RED_PIN,    cmdLedRed    ? HIGH : LOW);
  digitalWrite(LED_YELLOW_PIN, cmdLedYellow ? HIGH : LOW);
  digitalWrite(LED_GREEN_PIN,  cmdLedGreen  ? HIGH : LOW);

  // Buzzer — CRITICAL level pulses, else steady
  if(cmdBuzzer) {
    if(cmdLevel == "CRITICAL") {
      unsigned long now = millis();
      if(now - lastBlinkTime >= BLINK_INTERVAL_MS) {
        lastBlinkTime = now; blinkState = !blinkState;
        digitalWrite(BUZZER_PIN, blinkState ? HIGH : LOW);
      }
    } else {
      digitalWrite(BUZZER_PIN, HIGH);
    }
  } else {
    digitalWrite(BUZZER_PIN, LOW);
  }

  // ── Relay outputs ──────────────────────────────────────────
  // !! relay_1: Kitchen Exhaust Fan — linked to SmartHome device_id=4 !!
  setRelay(1, cmdRelay1);
  // !! relay_2: Gas Alarm Relay — linked to SmartHome device_id=5 !!
  setRelay(2, cmdRelay2);
}


// ─────────────────────────────────────────────────────────────────────────────
// HELPERS
// ─────────────────────────────────────────────────────────────────────────────
void setRelay(int relay, bool state) {
  // Most relay modules: LOW = relay ON, HIGH = relay OFF
  int pin = (relay == 1) ? RELAY1_PIN : RELAY2_PIN;
  digitalWrite(pin, state ? RELAY_ON : RELAY_OFF);
}

void connectWiFi() {
  Serial.print("[WiFi] Connecting to: ");
  Serial.println(SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(SSID, PASSWORD);

  // Blink yellow LED while connecting
  int attempt = 0;
  while(WiFi.status() != WL_CONNECTED && attempt < 30) {
    delay(500);
    digitalWrite(LED_YELLOW_PIN, attempt % 2);
    Serial.print(".");
    attempt++;
  }
  digitalWrite(LED_YELLOW_PIN, LOW);

  if(WiFi.status() == WL_CONNECTED) {
    Serial.println("\n[WiFi] Connected! IP: " + WiFi.localIP().toString());
    // Flash green 3x = success
    for(int i=0;i<3;i++){digitalWrite(LED_GREEN_PIN,HIGH);delay(200);digitalWrite(LED_GREEN_PIN,LOW);delay(200);}
  } else {
    Serial.println("\n[WiFi] Connection FAILED — operating in offline mode");
    // Flash red 3x = fail
    for(int i=0;i<3;i++){digitalWrite(LED_RED_PIN,HIGH);delay(200);digitalWrite(LED_RED_PIN,LOW);delay(200);}
  }
}

void bootAnimation() {
  Serial.println("[Boot] Running LED self-test...");
  digitalWrite(LED_RED_PIN,    HIGH); delay(200); digitalWrite(LED_RED_PIN,    LOW);
  digitalWrite(LED_YELLOW_PIN, HIGH); delay(200); digitalWrite(LED_YELLOW_PIN, LOW);
  digitalWrite(LED_GREEN_PIN,  HIGH); delay(200); digitalWrite(LED_GREEN_PIN,  LOW);
  digitalWrite(BUZZER_PIN,     HIGH); delay(80);  digitalWrite(BUZZER_PIN,     LOW);
  setRelay(1, true);  delay(150); setRelay(1, false);
  setRelay(2, true);  delay(150); setRelay(2, false);
  digitalWrite(LED_GREEN_PIN,  HIGH); delay(500); digitalWrite(LED_GREEN_PIN,  LOW);
  Serial.println("[Boot] Self-test complete");
}
