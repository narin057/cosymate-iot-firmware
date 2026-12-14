import time
import json
import ssl
import os
import network
import ntptime
import machine

from machine import Pin
from umqtt.simple import MQTTClient
import status_led as led


# ==========================================
# SYSTEM DEBUG LOGGER (prints + saves errors to flash)
# ==========================================

LOG_FILE = 'error.log'
LOG_MAX_BYTES = 8192


def _save_log(line):
    try:
        try:
            if os.stat(LOG_FILE)[6] > LOG_MAX_BYTES:
                os.remove(LOG_FILE)   # simple cap: start over when too big
        except OSError:
            pass
        with open(LOG_FILE, 'a') as f:
            f.write(line + "\n")
    except Exception:
        pass


def log_state(state, message=""):
    line = "[{:>6}s] [{:^12}] {}".format(
        time.ticks_ms() // 1000,
        state,
        message
    )
    print(line)
    if "ERROR" in state:
        _save_log(line)


# ==========================================
# BOOT BUTTON (GP0) - hold 3s to enter setup portal
# ==========================================

BOOT_BTN = Pin(0, Pin.IN, Pin.PULL_UP)


def check_setup_button(hold_ms=3000):
    if BOOT_BTN.value() != 0:
        return

    t0 = time.ticks_ms()

    while BOOT_BTN.value() == 0:

        if time.ticks_diff(time.ticks_ms(), t0) >= hold_ms:

            log_state("SETUP", "BOOT held - entering setup mode")

            try:
                with open('setup.flag', 'w') as f:
                    f.write('1')
            except OSError:
                pass

            led.blink(led.PURPLE, count=3, interval=0.15)

            # wait for release (max 5s) so GP0 is not held low during reset
            t1 = time.ticks_ms()
            while BOOT_BTN.value() == 0 and time.ticks_diff(time.ticks_ms(), t1) < 5000:
                time.sleep_ms(50)

            machine.reset()

        time.sleep_ms(50)


# ==========================================
# LOAD CONFIGURATION
# ==========================================

log_state("SYSTEM", "Loading configuration")

with open('config.json', 'r') as f:
    config = json.load(f)


# ==========================================
# MQTT CONFIGURATION
# ==========================================

MQTT_BROKER = config['mqtt_broker']
MQTT_PORT = config['mqtt_port']

MQTT_USER = config['mqtt_user'].encode() if config['mqtt_user'] else None
MQTT_PASS = config['mqtt_pass'].encode() if config['mqtt_pass'] else None

CLIENT_ID = config['client_id'].encode()
TOPIC_CMD = config['topic_cmd'].encode()
TOPIC_STATE = config['topic_state'].encode()


# ==========================================
# WIFI SETUP
# ==========================================

wlan = network.WLAN(network.STA_IF)


def ensure_wifi():

    if not wlan.active():
        log_state("WIFI", "Activating interface")
        wlan.active(True)

    if wlan.isconnected():
        ip = wlan.ifconfig()[0]
        if ip != "0.0.0.0":
            return True

    log_state("WIFI", "Disconnected - connecting")
    led.solid(led.BLUE)

    try:
        wlan.connect(config['wifi_ssid'], config['wifi_password'])
        log_state("WIFI", "Connection request sent")
    except Exception as e:
        log_state("WIFI ERROR", str(e))

    for attempt in range(20):

        check_setup_button()

        if wlan.isconnected():
            ip = wlan.ifconfig()[0]
            if ip != "0.0.0.0":
                log_state("WIFI", "Connected! IP: " + ip)
                led.solid(led.GREEN)
                return True

        led.solid(led.BLUE)
        time.sleep(0.25)

        led.off()
        time.sleep(0.25)

        if attempt % 4 == 0:
            log_state("WIFI", "Waiting... {}".format(attempt))

    log_state("WIFI ERROR", "Connection timeout")
    led.blink(led.RED, count=3)
    return False


# ==========================================
# NTP TIME SYNC (required for TLS cert validation)
# ==========================================

def clock_is_valid():
    return time.localtime()[0] >= 2024


def sync_time():
    led.solid(led.YELLOW)
    ntptime.timeout = 5
    for host in ("pool.ntp.org", "time.google.com", "time.cloudflare.com"):
        for i in range(2):
            try:
                ntptime.host = host
                ntptime.settime()   # sets RTC to UTC
                log_state("NTP", "Synced via {}: {}".format(host, time.localtime()))
                return True
            except Exception as e:
                log_state("NTP ERROR", "{} {} (try {})".format(host, e, i + 1))
                time.sleep(1)
    return False


# ==========================================
# RELAY SETUP
# ==========================================

log_state("RELAY", "Initializing 6 channels")

RELAY_PINS = [1, 2, 41, 42, 45, 46]

relays = [Pin(p, Pin.OUT, value=0) for p in RELAY_PINS]


def set_relay(ch, state):

    if 0 <= ch < 6:
        relays[ch].value(state)
        log_state("RELAY", "CH{} = {}".format(ch + 1, "ON" if state else "OFF"))
        return True

    log_state("RELAY ERROR", "Invalid channel")
    return False


def publish_state():
    s = ','.join(str(r.value()) for r in relays)
    client.publish(TOPIC_STATE, s, retain=True)
    log_state("MQTT", "Relay State: " + s)


# ==========================================
# MQTT MESSAGE CALLBACK
# ==========================================

def on_message(topic, msg):

    text = msg.decode()
    log_state("MQTT CMD", text)

    if ':' not in text:
        log_state("MQTT", "Ignored non-command message")
        return

    try:
        parts = text.split(':')
        ch = int(parts[0]) - 1
        state = 1 if parts[1].lower() in ('on', '1') else 0

        if set_relay(ch, state):
            publish_state()

    except Exception as e:
        log_state("CMD ERROR", str(e))


# ==========================================
# TLS CONFIGURATION
# ==========================================

USE_TLS = config.get('use_tls', False)
ssl_params = None

if USE_TLS:

    log_state("TLS", "Loading CA certificate")

    try:
        with open('ca.pem', 'rb') as f:
            cadata = f.read()

        ssl_params = {
            "cert_reqs": ssl.CERT_REQUIRED,
            "cadata": cadata,
            "server_hostname": MQTT_BROKER
        }

        log_state("TLS", "Certificate loaded")

    except OSError as e:
        log_state("TLS ERROR", str(e))


# ==========================================
# MQTT CONNECTION
# ==========================================

client = None


def connect_mqtt():

    global client

    attempt = 0

    while True:

        check_setup_button()

        log_state("MQTT", "Checking WiFi")

        if not ensure_wifi():
            log_state("MQTT", "Waiting for WiFi recovery")
            time.sleep(3)
            continue

        # TLS needs a valid clock (ESP32 boots at year 2000 after power cycle)
        if USE_TLS and not clock_is_valid():
            log_state("NTP", "Clock invalid, syncing")
            if not sync_time():
                log_state("NTP ERROR", "Sync failed, retrying in 3s")
                led.blink(led.YELLOW, count=3, interval=0.25)
                time.sleep(3)
                continue

        attempt += 1
        log_state("MQTT", "Connecting attempt #{}".format(attempt))

        led.solid(led.CYAN)

        try:

            client = MQTTClient(
                CLIENT_ID,
                MQTT_BROKER,
                port=MQTT_PORT,
                user=MQTT_USER,
                password=MQTT_PASS,
                keepalive=60,
                ssl=USE_TLS,
                ssl_params=ssl_params
            )

            client.set_callback(on_message)

            log_state("MQTT", "Opening broker connection")
            client.connect()
            log_state("MQTT", "Broker connection successful")

            client.subscribe(TOPIC_CMD)
            log_state("MQTT", "Subscribed: " + TOPIC_CMD.decode())

            publish_state()

            log_state("SYSTEM", "SYSTEM ONLINE")
            led.solid(led.WHITE)

            return

        except Exception as e:

            log_state("MQTT ERROR", "Attempt #{}: {}".format(attempt, e))
            log_state("MQTT", "Retrying in 3 seconds")

            led.blink(led.CYAN, count=3, interval=0.25)
            time.sleep(3)


# ==========================================
# APPLICATION START
# ==========================================

log_state("SYSTEM", "Starting Relay Application")

led.solid(led.PURPLE)

connect_mqtt()


# ==========================================
# MAIN LOOP
# ==========================================

log_state("SYSTEM", "Entering main loop")

PING_INTERVAL_MS = 30000
last_ping = time.ticks_ms()

while True:

    try:

        check_setup_button()

        # Monitor WiFi
        if not wlan.isconnected():
            log_state("WIFI ERROR", "Connection lost")
            led.solid(led.BLUE)
            connect_mqtt()
            last_ping = time.ticks_ms()
            continue

        # Process incoming MQTT messages
        client.check_msg()

        # MQTT keepalive (ticks_ms is immune to NTP clock jumps)
        if time.ticks_diff(time.ticks_ms(), last_ping) > PING_INTERVAL_MS:
            log_state("MQTT", "Sending keepalive ping")
            client.ping()
            last_ping = time.ticks_ms()
            log_state("MQTT", "Ping successful")

        time.sleep_ms(20)

    except Exception as e:

        log_state("MQTT ERROR", str(e))
        log_state("MQTT", "Starting reconnection")

        led.blink(led.CYAN, count=2)

        connect_mqtt()

        last_ping = time.ticks_ms()
