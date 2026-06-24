# ============================================================
#  database.py — SQLite layer with auto schema + seed data
#  Thread-safe via connection-per-request pattern
#  Sentinel Watch × SmartHome — Hackathon Edition v5.0
# ============================================================

import sqlite3
import json
import os
from config import Config

DB = Config.DB_PATH

# ─────────────────────────────────────────────────────────────────────────────
def get_db():
    """Open a new per-request SQLite connection (thread-safe)."""
    conn = sqlite3.connect(DB, check_same_thread=False)
    conn.row_factory = sqlite3.Row          # rows behave like dicts
    conn.execute("PRAGMA journal_mode=WAL") # better concurrency
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def query(sql, params=(), fetchone=False, fetchall=False, commit=False):
    """Run any SQL. Returns scalar lastrowid on INSERT, else rows."""
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        result = None
        if fetchone:
            row = cur.fetchone()
            result = dict(row) if row else None
        elif fetchall:
            result = [dict(r) for r in cur.fetchall()]
        elif commit and sql.strip().upper().startswith("INSERT"):
            result = cur.lastrowid
        if commit:
            conn.commit()
        return result
    finally:
        conn.close()


def query_many(sql, param_list):
    """Execute same SQL for a list of param tuples (batch insert)."""
    conn = get_db()
    try:
        conn.executemany(sql, param_list)
        conn.commit()
    finally:
        conn.close()


# ─────────────────────────────────────────────────────────────────────────────
SCHEMA = """
CREATE TABLE IF NOT EXISTS floors (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    order_index INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS rooms (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    floor_id  INTEGER NOT NULL REFERENCES floors(id),
    name      TEXT    NOT NULL,
    width     INTEGER DEFAULT 800,
    height    INTEGER DEFAULT 520
);

CREATE TABLE IF NOT EXISTS device_types (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    type_name  TEXT NOT NULL,
    icon_key   TEXT NOT NULL DEFAULT 'sensor',
    watt_usage INTEGER DEFAULT 100,
    category   TEXT DEFAULT 'appliance'
);

CREATE TABLE IF NOT EXISTS devices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id         INTEGER NOT NULL REFERENCES rooms(id),
    device_type_id  INTEGER NOT NULL REFERENCES device_types(id),
    name            TEXT    NOT NULL,
    status          TEXT    DEFAULT 'OFF',
    pos_x           REAL    DEFAULT 50.0,
    pos_y           REAL    DEFAULT 50.0,
    relay_channel   TEXT    DEFAULT NULL,
    current_value   TEXT    DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS device_settings (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    key       TEXT    NOT NULL,
    value     TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS device_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id    INTEGER,
    device_name  TEXT    NOT NULL,
    action       TEXT    NOT NULL,
    triggered_by TEXT    DEFAULT 'user',
    log_time     DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS energy_usage (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id  INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    turned_on  DATETIME NOT NULL DEFAULT (datetime('now','localtime')),
    turned_off DATETIME DEFAULT NULL
);

CREATE TABLE IF NOT EXISTS sensor_readings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         DATETIME DEFAULT (datetime('now','localtime')),
    gas        INTEGER  DEFAULT 0,
    temp       REAL     DEFAULT 0,
    humidity   REAL     DEFAULT 50,
    motion     INTEGER  DEFAULT 0,
    level      TEXT     DEFAULT 'SAFE',
    risk_score INTEGER  DEFAULT 0,
    rssi       INTEGER  DEFAULT 0
);

CREATE TABLE IF NOT EXISTS automation_rules (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL,
    enabled         INTEGER DEFAULT 1,
    category        TEXT    DEFAULT 'custom',
    conditions_json TEXT    NOT NULL DEFAULT '[]',
    logic           TEXT    DEFAULT 'AND',
    actions_json    TEXT    NOT NULL DEFAULT '[]',
    cooldown        INTEGER DEFAULT 15,
    description     TEXT    DEFAULT '',
    last_triggered  REAL    DEFAULT 0,
    trigger_count   INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS scenes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL,
    icon            TEXT    DEFAULT '✨',
    description     TEXT    DEFAULT '',
    devices_json    TEXT    DEFAULT '[]',
    thresholds_json TEXT    DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS schedules (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id   INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    device_name TEXT    NOT NULL,
    action      TEXT    NOT NULL,
    hour        INTEGER NOT NULL,
    minute      INTEGER DEFAULT 0,
    days_json   TEXT    DEFAULT '[0,1,2,3,4,5,6]',
    enabled     INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT    NOT NULL,
    message    TEXT    NOT NULL,
    type       TEXT    DEFAULT 'info',
    read       INTEGER DEFAULT 0,
    created_at DATETIME DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS alert_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    ts         DATETIME DEFAULT (datetime('now','localtime')),
    level      TEXT    NOT NULL,
    gas        INTEGER DEFAULT 0,
    temp       REAL    DEFAULT 0,
    humidity   REAL    DEFAULT 50,
    risk_score INTEGER DEFAULT 0,
    ai_cause   TEXT    DEFAULT '',
    ai_action  TEXT    DEFAULT ''
);
"""

# ─────────────────────────────────────────────────────────────────────────────
SEED_SQL = [
    # ── Floors ───────────────────────────────────────────────────────────────
    ("INSERT OR IGNORE INTO floors (id,name,order_index) VALUES (1,'Ground Floor',0)", ()),
    ("INSERT OR IGNORE INTO floors (id,name,order_index) VALUES (2,'First Floor',1)", ()),

    # ── Rooms ────────────────────────────────────────────────────────────────
    ("INSERT OR IGNORE INTO rooms (id,floor_id,name) VALUES (1,1,'Kitchen')", ()),
    ("INSERT OR IGNORE INTO rooms (id,floor_id,name) VALUES (2,1,'Living Room')", ()),
    ("INSERT OR IGNORE INTO rooms (id,floor_id,name) VALUES (3,2,'Bedroom')", ()),
    ("INSERT OR IGNORE INTO rooms (id,floor_id,name) VALUES (4,2,'Bathroom')", ()),
    ("INSERT OR IGNORE INTO rooms (id,floor_id,name) VALUES (5,1,'Hallway')", ()),

    # ── Device Types ─────────────────────────────────────────────────────────
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (1,'Light','light',60,'lighting')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (2,'Fan','fan',75,'cooling')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (3,'AC','ac',1500,'cooling')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (4,'Smart TV','tv',120,'entertainment')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (5,'Fridge','fridge',150,'kitchen')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (6,'Washer','washer',500,'laundry')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (7,'Microwave','microwave',1200,'kitchen')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (8,'Geyser','geyser',2000,'bathroom')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (9,'Camera','camera',8,'security')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (10,'Speaker','speaker',30,'entertainment')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (11,'Sensor','sensor',1,'safety')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (12,'Relay/Switch','relay',10,'automation')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (13,'Lock','lock',5,'security')", ()),
    ("INSERT OR IGNORE INTO device_types (id,type_name,icon_key,watt_usage,category) VALUES (14,'Curtain','curtain',20,'comfort')", ()),

    # ── Devices (with ESP32 relay channel mappings) ───────────────────────────
    # Kitchen
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y,relay_channel) VALUES (1,1,5,'Fridge',20,30,NULL)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y,relay_channel) VALUES (2,1,1,'Kitchen Light',70,20,NULL)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y,relay_channel) VALUES (3,1,7,'Microwave',75,70,NULL)", ()),
    # !! relay_1 = Exhaust Fan (controlled by ESP32 relay_1 output) !!
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y,relay_channel) VALUES (4,1,2,'Kitchen Exhaust Fan',50,50,'relay_1')", ()),
    # !! relay_2 = Alarm/Buzzer device (controlled by ESP32 relay_2 output) !!
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y,relay_channel) VALUES (5,1,12,'Gas Alarm Relay',85,85,'relay_2')", ()),
    # Sentinel sensors appear as devices in Kitchen
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (6,1,11,'MQ-2 Gas Sensor',30,70)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (7,1,11,'DHT22 Temp/Humidity',50,80)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (8,1,11,'PIR Motion Sensor',15,50)", ()),
    # Living Room
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (9,2,2,'Ceiling Fan',50,50)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (10,2,4,'Smart TV',80,60)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (11,2,1,'Living Room Light',25,25)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (12,2,9,'Front Camera',15,15)", ()),
    # Bedroom
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (13,3,3,'Bedroom AC',50,20)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (14,3,1,'Bedroom Light',80,80)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (15,3,10,'Bedroom Speaker',30,70)", ()),
    # Bathroom
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (16,4,8,'Geyser',50,50)", ()),
    ("INSERT OR IGNORE INTO devices (id,room_id,device_type_id,name,pos_x,pos_y) VALUES (17,4,1,'Bathroom Light',80,20)", ()),

    # ── Default Automation Rules ──────────────────────────────────────────────
    ("""INSERT OR IGNORE INTO automation_rules
        (id,name,enabled,category,conditions_json,logic,actions_json,cooldown,description)
        VALUES (1,'Gas Critical — Full Alert',1,'safety',
        '[{"sensor":"level","op":"==","value":"CRITICAL"}]','AND',
        '[{"output":"buzzer","state":true},{"output":"led_red","state":true},{"output":"relay_2","state":true},{"output":"ai_alert","state":true}]',
        15,'Activates buzzer, red LED, exhaust relay and AI analysis on CRITICAL gas')""", ()),

    ("""INSERT OR IGNORE INTO automation_rules
        (id,name,enabled,category,conditions_json,logic,actions_json,cooldown,description)
        VALUES (2,'Gas Warning — Yellow Alert',1,'safety',
        '[{"sensor":"level","op":"in","value":["WARNING","CRITICAL"]}]','AND',
        '[{"output":"led_yellow","state":true},{"output":"ai_alert","state":true}]',
        20,'Yellow LED and AI analysis on WARNING gas level')""", ()),

    ("""INSERT OR IGNORE INTO automation_rules
        (id,name,enabled,category,conditions_json,logic,actions_json,cooldown,description)
        VALUES (3,'Fire Risk — Temp+Gas Fusion',1,'safety',
        '[{"sensor":"gas","op":">","value":500},{"sensor":"temp","op":">","value":35}]','AND',
        '[{"output":"buzzer","state":true},{"output":"led_red","state":true},{"output":"relay_1","state":true},{"output":"relay_2","state":true},{"output":"ai_alert","state":true}]',
        20,'Multi-sensor fire risk: gas+temp both elevated simultaneously')""", ()),

    ("""INSERT OR IGNORE INTO automation_rules
        (id,name,enabled,category,conditions_json,logic,actions_json,cooldown,description)
        VALUES (4,'Temp Cooling — Fan On',1,'automation',
        '[{"sensor":"temp","op":">","value":28}]','AND',
        '[{"output":"relay_1","state":true},{"output":"led_green","state":true}]',
        30,'Turn on exhaust fan when temperature exceeds 28°C')""", ()),

    ("""INSERT OR IGNORE INTO automation_rules
        (id,name,enabled,category,conditions_json,logic,actions_json,cooldown,description)
        VALUES (5,'Dry Air Fire Amplifier',1,'safety',
        '[{"sensor":"humidity","op":"<","value":30},{"sensor":"gas","op":">","value":300}]','AND',
        '[{"output":"led_red","state":true},{"output":"ai_alert","state":true}]',
        20,'Low humidity + gas = amplified fire hazard')""", ()),

    ("""INSERT OR IGNORE INTO automation_rules
        (id,name,enabled,category,conditions_json,logic,actions_json,cooldown,description)
        VALUES (6,'Rapid Gas Rise — Trend Alert',1,'safety',
        '[{"sensor":"gas_rate","op":">","value":150}]','AND',
        '[{"output":"led_yellow","state":true},{"output":"ai_alert","state":true}]',
        15,'Gas concentration rising faster than normal rate')""", ()),

    ("""INSERT OR IGNORE INTO automation_rules
        (id,name,enabled,category,conditions_json,logic,actions_json,cooldown,description)
        VALUES (7,'All Clear — Safe Indicator',1,'comfort',
        '[{"sensor":"level","op":"==","value":"SAFE"}]','AND',
        '[{"output":"led_green","state":true}]',
        10,'Steady green LED when all readings are safe')""", ()),

    # ── Default Scenes ────────────────────────────────────────────────────────
    ("""INSERT OR IGNORE INTO scenes (id,name,icon,description,thresholds_json)
        VALUES (1,'Away Mode','🚪','All devices off, max sensitivity',
        '{"T_SAFE_MAX":350,"T_WATCH_MAX":600,"T_WARNING_MAX":900}')""", ()),
    ("""INSERT OR IGNORE INTO scenes (id,name,icon,description,thresholds_json)
        VALUES (2,'Morning Mode','🌅','Lights on, gentle monitoring',
        '{"T_SAFE_MAX":500,"T_WATCH_MAX":900,"T_WARNING_MAX":1300}')""", ()),
    ("""INSERT OR IGNORE INTO scenes (id,name,icon,description,thresholds_json)
        VALUES (3,'Night Mode','🌙','Sensitive thresholds, minimal outputs',
        '{"T_SAFE_MAX":400,"T_WATCH_MAX":700,"T_WARNING_MAX":1000}')""", ()),
    ("""INSERT OR IGNORE INTO scenes (id,name,icon,description,thresholds_json)
        VALUES (4,'Demo Mode','🧪','Low thresholds for hackathon demo',
        '{"T_SAFE_MAX":100,"T_WATCH_MAX":200,"T_WARNING_MAX":350}')""", ()),

    # ── Notification ─────────────────────────────────────────────────────────
    ("""INSERT OR IGNORE INTO notifications (id,title,message,type)
        VALUES (1,'System Online','Sentinel Watch × SmartHome platform initialized successfully.','info')""", ()),
]


def init_db():
    """Create all tables and seed data if not already present."""
    conn = get_db()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
        # Seed (INSERT OR IGNORE = safe to re-run)
        for sql, params in SEED_SQL:
            try:
                conn.execute(sql, params)
            except Exception as e:
                print(f"[DB seed warning] {e}")
        conn.commit()
        print("[DB] SQLite schema ready ->", DB)
    finally:
        conn.close()


def log_device_action(device_id, device_name, action, triggered_by="user"):
    """Insert a device_logs row and open/close energy_usage record."""
    query(
        "INSERT INTO device_logs (device_id,device_name,action,triggered_by) VALUES (?,?,?,?)",
        (device_id, device_name, action, triggered_by), commit=True
    )
    if action == "ON":
        query(
            "INSERT INTO energy_usage (device_id) VALUES (?)",
            (device_id,), commit=True
        )
    elif action == "OFF":
        query(
            "UPDATE energy_usage SET turned_off=datetime('now','localtime') "
            "WHERE device_id=? AND turned_off IS NULL",
            (device_id,), commit=True
        )
